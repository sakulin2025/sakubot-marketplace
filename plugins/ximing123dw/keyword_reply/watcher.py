"""QQ incoming message watcher, rule execution pipeline, and dry-run simulator."""
from __future__ import annotations

import asyncio
from collections import deque
import json
import random
import sqlite3
import time
import uuid
from typing import Any

from .faces import FACE_NAME_BY_ID
from .matcher import CooldownTracker, extract_plain_text, match_rule
from .models import (
    CandidateReply,
    KeywordRule,
    build_template_variables,
    normalize_session_id,
    render_reply_text,
)
from .selector import ReplySelector


def _build_qq_send_payloads(
    *,
    session_id: str,
    rendered_text: str,
    reply: CandidateReply,
    rule: KeywordRule,
    sender_id: str,
    message_id: str,
    media: Any,
) -> list[dict[str, Any]]:
    """Build one or two qq_send payloads (text/face/image combined, plus separate record for QQ voice)."""
    target = session_id.lower()
    is_group = target.startswith("group:")
    want_reply = bool(rule.reply_to_message and message_id and str(message_id).lstrip("-").isdigit())
    want_at = bool(rule.at_sender and is_group and sender_id and str(sender_id).isdigit())
    want_face = bool(reply.face_id and reply.face_id.isdigit())
    want_image = bool(reply.image_id)
    want_voice = bool(reply.voice_id)

    payloads: list[dict[str, Any]] = []

    has_primary = bool(rendered_text or want_face or want_image)
    if has_primary:
        if not (want_reply or want_at or want_face or want_image):
            payloads.append({"target": target, "text": rendered_text})
        else:
            segments: list[dict[str, Any]] = []
            if want_reply:
                segments.append({"type": "reply", "data": {"id": str(message_id)}})
            if want_at:
                segments.append({"type": "at", "data": {"qq": str(sender_id)}})
            body_text = (
                (" " + rendered_text)
                if (want_at and rendered_text and not rendered_text.startswith(" "))
                else rendered_text
            )
            if body_text:
                segments.append({"type": "text", "data": {"text": body_text}})
            if want_face:
                segments.append({"type": "face", "data": {"id": str(reply.face_id)}})
            if want_image:
                image_url = media.qq_url(reply.image_id)
                img_data: dict[str, Any] = {"file": image_url}
                if reply.image_as_sticker:
                    img_data["sub_type"] = 1
                    img_data["summary"] = "[动画表情]"
                segments.append({"type": "image", "data": img_data})
            fallback_preview = rendered_text or ("[表情包]" if (want_image and reply.image_as_sticker) else "[图片]" if want_image else f"[表情#{reply.face_id}]")
            payloads.append({"target": target, "text": fallback_preview, "segments": segments})

    if want_voice:
        voice_url = media.qq_url(reply.voice_id)
        payloads.append({
            "target": target,
            "text": "[语音消息]",
            "segments": [{"type": "record", "data": {"file": voice_url}}],
        })

    return payloads


class MessageWatcher:
    """Watches QQ processed_messages with optional instant qq.messages wakeup signals."""

    def __init__(self, plugin: Any) -> None:
        self.plugin = plugin
        self.runtime = plugin.runtime
        self.cooldowns = CooldownTracker()
        self.selector = ReplySelector(plugin)

        self._wakeup = asyncio.Event()
        self._last_id: int = 0
        self._cursor_ready: bool = False
        self._seen_uids: deque[str] = deque(maxlen=600)
        self._seen_uid_set: set[str] = set()

        self._session_locks: dict[str, asyncio.Lock] = {}
        self._concurrency = asyncio.Semaphore(8)

        self._qq_plugin_obj_id: int | None = None
        self._qq_unsub: Any = None
        self._subscribed_sessions: frozenset[str] = frozenset()

    def _init_cursor(self) -> None:
        try:
            row = self.runtime.store.one("SELECT COALESCE(MAX(id), 0) AS max_id FROM processed_messages")
            self._last_id = int(row["max_id"]) if row and row["max_id"] is not None else 0
            self._cursor_ready = True
        except sqlite3.OperationalError:
            self._cursor_ready = False

    def _remember_uid(self, uid: str) -> bool:
        """Return True if uid is new, False if already seen."""
        if not uid:
            return True
        if uid in self._seen_uid_set:
            return False
        if len(self._seen_uids) == self._seen_uids.maxlen:
            oldest = self._seen_uids.popleft()
            self._seen_uid_set.discard(oldest)
        self._seen_uids.append(uid)
        self._seen_uid_set.add(uid)
        return True

    def _find_qq_plugin(self) -> Any:
        return next(
            (
                p
                for p in self.runtime.registry.plugins
                if p.id == "qq" or str(p.id).split("@", 1)[0] == "qq" or getattr(p, "name", "") == "qq"
            ),
            None,
        )

    def _desired_wakeup_sessions(self) -> frozenset[str]:
        if not self.plugin.storage.settings.enabled:
            return frozenset()
        sessions: set[str] = set()
        for rule in self.plugin.storage.rules:
            if rule.enabled and rule.target_mode == "selected":
                sessions.update(rule.targets)
        return frozenset(sessions)

    def _detach_qq_wakeup(self) -> None:
        unsub = self._qq_unsub
        self._qq_unsub = None
        self._subscribed_sessions = frozenset()
        self._qq_plugin_obj_id = None
        if callable(unsub):
            try:
                unsub()
            except Exception:
                pass

    def sync_wakeup_subscription(self) -> None:
        qq = self._find_qq_plugin()
        if qq is None or not hasattr(qq, "messages") or not hasattr(qq.messages, "subscribe"):
            self._detach_qq_wakeup()
            return
        desired = self._desired_wakeup_sessions()
        if id(qq) == self._qq_plugin_obj_id and desired == self._subscribed_sessions:
            return
        self._detach_qq_wakeup()
        self._qq_plugin_obj_id = id(qq)
        if not desired:
            return

        async def _on_wakeup(_message: dict[str, Any]) -> None:
            self._wakeup.set()

        try:
            self._qq_unsub = qq.messages.subscribe(self.plugin.id, list(desired), _on_wakeup)
            self._subscribed_sessions = desired
        except Exception:
            self._qq_unsub = None
            self._subscribed_sessions = frozenset()

    def stop_sync(self) -> None:
        qq = self._find_qq_plugin()
        self._detach_qq_wakeup()
        if qq is not None and hasattr(qq, "messages") and hasattr(qq.messages, "remove_owner"):
            try:
                qq.messages.remove_owner(self.plugin.id)
            except Exception:
                pass

    def _lock_for(self, session_id: str) -> asyncio.Lock:
        lock = self._session_locks.get(session_id)
        if lock is None:
            if len(self._session_locks) > 512:
                self._session_locks = {k: v for k, v in self._session_locks.items() if v.locked()}
            lock = asyncio.Lock()
            self._session_locks[session_id] = lock
        return lock

    def _fetch_recent_history(self, session_id: str, limit: int, before_id: int | None = None) -> list[dict[str, Any]]:
        if limit <= 0:
            return []
        try:
            if before_id is not None:
                rows = self.runtime.store.rows(
                    "SELECT data FROM processed_messages WHERE session_id=? AND id<? ORDER BY id DESC LIMIT ?",
                    (session_id, before_id, limit),
                )
            else:
                rows = self.runtime.store.rows(
                    "SELECT data FROM processed_messages WHERE session_id=? ORDER BY id DESC LIMIT ?",
                    (session_id, limit),
                )
        except sqlite3.OperationalError:
            return []
        records: list[dict[str, Any]] = []
        for row in reversed(rows):
            try:
                parsed = json.loads(row["data"])
            except ValueError:
                continue
            if not parsed.get("is_notice"):
                records.append(parsed)
        return records

    async def run(self) -> None:
        self._init_cursor()
        self.sync_wakeup_subscription()
        while True:
            try:
                self.sync_wakeup_subscription()
                if not self._cursor_ready:
                    self._init_cursor()
                else:
                    self._poll_once()
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                self.runtime.store.log(
                    "warning",
                    self.plugin.id,
                    "watcher.poll.failed",
                    data={"error": type(exc).__name__},
                )
            self._wakeup.clear()
            try:
                await asyncio.wait_for(self._wakeup.wait(), timeout=0.35)
            except asyncio.TimeoutError:
                pass

    def _poll_once(self) -> None:
        try:
            rows = self.runtime.store.rows(
                "SELECT id, uid, at, session_id, data FROM processed_messages WHERE id>? ORDER BY id ASC LIMIT 50",
                (self._last_id,),
            )
        except sqlite3.OperationalError:
            self._cursor_ready = False
            return

        if not rows:
            return

        now = time.time()
        settings = self.plugin.storage.settings
        for row in rows:
            row_id = int(row["id"])
            if row_id > self._last_id:
                self._last_id = row_id
            if not settings.enabled:
                continue
            uid = str(row["uid"] or "")
            if not self._remember_uid(uid):
                continue
            try:
                record = json.loads(row["data"])
            except ValueError:
                continue
            if not isinstance(record, dict):
                continue
            if record.get("is_self") or record.get("is_notice"):
                continue
            msg_at = float(record.get("at") or row["at"] or 0)
            if msg_at and (now - msg_at) > 60:
                continue
            record.setdefault("id", row_id)
            record.setdefault("uid", uid)
            record.setdefault("session_id", row["session_id"])
            self.plugin.background(self.handle_message(record))

    async def handle_message(self, record: dict[str, Any]) -> None:
        settings = self.plugin.storage.settings
        if not settings.enabled:
            return

        session_id = str(record.get("session_id") or "")
        plain_text = extract_plain_text(record)
        if not session_id or not plain_text:
            return

        ordered_rules = sorted(
            self.plugin.storage.rules,
            key=lambda r: (-r.priority, r.created_at),
        )
        matched_pairs: list[tuple[KeywordRule, str]] = []
        for rule in ordered_rules:
            kw = match_rule(rule, record, plain_text)
            if kw is not None:
                matched_pairs.append((rule, kw))
                if not settings.allow_multi_rule_match:
                    break

        if not matched_pairs:
            return

        async with self._concurrency:
            async with self._lock_for(session_id):
                for rule, kw in matched_pairs:
                    await self._execute_rule(rule, kw, record, plain_text)

    async def _execute_rule(
        self,
        rule: KeywordRule,
        matched_keyword: str,
        record: dict[str, Any],
        plain_text: str,
    ) -> None:
        settings = self.plugin.storage.settings
        session_id = str(record.get("session_id") or "")
        sender_id = str(record.get("sender_id") or "")
        sender_name = str(record.get("sender_name") or sender_id)
        message_id = str(record.get("message_id") or "")

        if self.cooldowns.remaining(rule, session_id, sender_id) > 0:
            return
        if rule.probability < 1.0 and random.random() > rule.probability:
            return

        # Reserve cooldown before async AI selection to prevent rapid burst double-triggers
        self.cooldowns.mark(rule, session_id, sender_id)

        recent_history = (
            self._fetch_recent_history(session_id, settings.ai_context_messages, before_id=record.get("id"))
            if rule.selection_mode == "ai"
            else []
        )
        selection = await self.selector.select(
            rule,
            session_id=session_id,
            sender_name=sender_name,
            sender_id=sender_id,
            message_text=plain_text,
            matched_keyword=matched_keyword,
            recent_history=recent_history,
            settings=settings,
            dry_run=False,
        )

        if selection.reply is None:
            self.plugin.append_log({
                "id": uuid.uuid4().hex[:12],
                "at": time.time(),
                "status": "skipped",
                "rule_id": rule.id,
                "rule_name": rule.name,
                "session_id": session_id,
                "sender_id": sender_id,
                "sender_name": sender_name,
                "matched_keyword": matched_keyword,
                "trigger_text": plain_text[:200],
                "selection_mode": selection.mode_used,
                "reason": selection.reason,
                "reply_text": "",
                "face_id": "",
                "error": "",
            })
            return

        variables = build_template_variables(
            sender_name=sender_name,
            sender_id=sender_id,
            keyword=matched_keyword,
            message_text=plain_text,
        )
        rendered_text = render_reply_text(selection.reply.text, variables) if selection.reply.text else ""
        media = self.plugin.media

        status = "sent"
        error_text = ""
        try:
            payloads = _build_qq_send_payloads(
                session_id=session_id,
                rendered_text=rendered_text,
                reply=selection.reply,
                rule=rule,
                sender_id=sender_id,
                message_id=message_id,
                media=media,
            )
            if not payloads:
                raise ValueError("候选回复没有可发送的内容")
            for payload in payloads:
                await self.plugin.call_tool("qq_send", payload)
            self.runtime.store.log(
                "info",
                self.plugin.id,
                "keyword.replied",
                data={
                    "rule_id": rule.id,
                    "session_id": session_id,
                    "mode": selection.mode_used,
                    "has_image": bool(selection.reply.image_id),
                    "has_voice": bool(selection.reply.voice_id),
                },
            )
        except Exception as exc:
            status = "failed"
            error_text = str(exc)[:240] or type(exc).__name__
            self.runtime.store.log(
                "warning",
                self.plugin.id,
                "keyword.send.failed",
                data={
                    "rule_id": rule.id,
                    "session_id": session_id,
                    "error": type(exc).__name__,
                },
            )

        voice_asset = media.get(selection.reply.voice_id) if selection.reply.voice_id else None
        self.plugin.append_log({
            "id": uuid.uuid4().hex[:12],
            "at": time.time(),
            "status": status,
            "rule_id": rule.id,
            "rule_name": rule.name,
            "session_id": session_id,
            "sender_id": sender_id,
            "sender_name": sender_name,
            "matched_keyword": matched_keyword,
            "trigger_text": plain_text[:200],
            "selection_mode": selection.mode_used,
            "reason": selection.reason,
            "reply_text": rendered_text[:500],
            "face_id": selection.reply.face_id,
            "face_name": FACE_NAME_BY_ID.get(selection.reply.face_id, ""),
            "image_id": selection.reply.image_id,
            "image_as_sticker": selection.reply.image_as_sticker,
            "voice_id": selection.reply.voice_id,
            "voice_duration": float(voice_asset.get("duration") or 0) if voice_asset else 0.0,
            "error": error_text,
        })

    def _is_qq_main_session(self, session_id: str) -> bool:
        qq = self._find_qq_plugin()
        if qq is None:
            return False
        targets = getattr(qq, "declared_main_targets", None)
        if not targets:
            return False
        return session_id.lower() in targets

    async def simulate(
        self,
        *,
        session_id: str,
        text: str,
        sender_id: str = "10001",
        sender_name: str = "测试用户",
        mentions_self: bool = False,
        is_owner: bool = False,
        rule_id: str = "",
        use_ai: bool = True,
    ) -> dict[str, Any]:
        """Dry-run matching & reply selection without sending any QQ message."""
        normalized_session = normalize_session_id(session_id)
        plain_text = text.strip()
        if not plain_text:
            raise ValueError("测试消息不能为空")

        is_main = self._is_qq_main_session(normalized_session)
        record = {
            "session_id": normalized_session,
            "sender_id": str(sender_id or "10001").strip(),
            "sender_name": str(sender_name or "测试用户").strip(),
            "mentions_self": bool(mentions_self),
            "is_owner": bool(is_owner),
            "is_main_source": is_main,
            "text": plain_text,
            "parts": [{"type": "text", "text": plain_text}],
        }

        if rule_id:
            rules = [r for r in self.plugin.storage.rules if r.id == rule_id]
            if not rules:
                raise ValueError("指定测试规则不存在")
        else:
            rules = sorted(self.plugin.storage.rules, key=lambda r: (-r.priority, r.created_at))

        settings = self.plugin.storage.settings
        matches: list[dict[str, Any]] = []
        skipped_hints: list[str] = []
        for rule in rules:
            kw = match_rule(rule, record, plain_text)
            if kw is None:
                if rule.enabled and rule.skip_main_sessions and is_main:
                    from .matcher import match_keyword
                    if match_keyword(rule, plain_text) is not None:
                        skipped_hints.append(f"规则「{rule.name}」关键词已命中，但因勾选了「跳过 QQ 主会话」而未触发")
                continue
            recent = (
                self._fetch_recent_history(normalized_session, settings.ai_context_messages)
                if (rule.selection_mode == "ai" and use_ai)
                else []
            )
            selection = await self.selector.select(
                rule,
                session_id=normalized_session,
                sender_name=record["sender_name"],
                sender_id=record["sender_id"],
                message_text=plain_text,
                matched_keyword=kw,
                recent_history=recent,
                settings=settings,
                dry_run=True,
                force_ai=use_ai,
            )
            rendered = ""
            face_id = ""
            face_name = ""
            image_id = ""
            image_url = ""
            image_as_sticker = True
            voice_id = ""
            voice_url = ""
            voice_duration = 0.0
            if selection.reply is not None:
                variables = build_template_variables(
                    sender_name=record["sender_name"],
                    sender_id=record["sender_id"],
                    keyword=kw,
                    message_text=plain_text,
                )
                rendered = render_reply_text(selection.reply.text, variables) if selection.reply.text else ""
                face_id = selection.reply.face_id
                face_name = FACE_NAME_BY_ID.get(face_id, "")
                image_id = selection.reply.image_id
                image_as_sticker = selection.reply.image_as_sticker
                if image_id:
                    image_url = self.plugin.media.preview_url(image_id)
                voice_id = selection.reply.voice_id
                if voice_id:
                    voice_url = self.plugin.media.preview_url(voice_id)
                    v_asset = self.plugin.media.get(voice_id)
                    voice_duration = float(v_asset.get("duration") or 0) if v_asset else 0.0
            matches.append({
                "rule_id": rule.id,
                "rule_name": rule.name,
                "matched_keyword": kw,
                "selection_mode": selection.mode_used,
                "reason": selection.reason,
                "reply_id": selection.reply.id if selection.reply else "",
                "reply_text": rendered,
                "face_id": face_id,
                "face_name": face_name,
                "image_id": image_id,
                "image_url": image_url,
                "image_as_sticker": image_as_sticker,
                "voice_id": voice_id,
                "voice_url": voice_url,
                "voice_duration": voice_duration,
                "reply_to_message": rule.reply_to_message,
                "at_sender": rule.at_sender and normalized_session.startswith("Group:"),
                "cooldown_remaining": round(self.cooldowns.remaining(rule, normalized_session, record["sender_id"]), 1),
                "probability": rule.probability,
            })
            if not rule_id and not settings.allow_multi_rule_match:
                break

        return {
            "matched": bool(matches),
            "session_id": normalized_session,
            "is_main_session": is_main,
            "matches": matches,
            "skipped_hints": skipped_hints,
        }
