"""Keyword matching, scope filtering, and cooldown tracking."""
from __future__ import annotations

import re
import time
from typing import Any

from .models import KeywordRule, normalize_session_id


def extract_plain_text(record: dict[str, Any]) -> str:
    """Extract only the user's own typed text parts, avoiding false matches on quotes or image tags."""
    parts = record.get("parts")
    if isinstance(parts, list) and parts:
        text_chunks = [
            str(part.get("text", ""))
            for part in parts
            if isinstance(part, dict) and part.get("type") == "text"
        ]
        joined = "".join(text_chunks).strip()
        if joined:
            return joined
    return str(record.get("text") or "").strip()


def rule_matches_target(rule: KeywordRule, session_id: str, *, is_main_source: bool = False) -> bool:
    if rule.skip_main_sessions and is_main_source:
        return False
    try:
        normalized = normalize_session_id(session_id)
    except ValueError:
        return False

    is_group = normalized.startswith("Group:")
    if rule.target_mode == "selected":
        return normalized in rule.targets
    if normalized in rule.exclude_targets:
        return False
    if rule.target_mode == "all_groups":
        return is_group
    if rule.target_mode == "all_privates":
        return not is_group
    return True


def rule_matches_sender(rule: KeywordRule, sender_id: str, *, is_owner: bool = False) -> bool:
    sid = str(sender_id or "").strip()
    if rule.sender_mode == "all":
        return True
    if rule.sender_mode == "owner_only":
        return bool(is_owner)
    if rule.sender_mode == "whitelist":
        return sid in rule.sender_ids
    if rule.sender_mode == "blacklist":
        return sid not in rule.sender_ids
    return True


def match_keyword(rule: KeywordRule, text: str) -> str | None:
    """Return the matched keyword/text if the rule matches, otherwise None."""
    if not text:
        return None

    if rule.match_mode == "regex":
        flags = 0 if rule.case_sensitive else re.IGNORECASE
        for pattern in rule.keywords:
            try:
                found = re.search(pattern, text, flags)
            except re.error:
                continue
            if found:
                return found.group(0) or pattern
        return None

    haystack = text if rule.case_sensitive else text.casefold()
    for keyword in rule.keywords:
        needle = keyword if rule.case_sensitive else keyword.casefold()
        if not needle:
            continue
        if rule.match_mode == "contains" and needle in haystack:
            return keyword
        if rule.match_mode == "exact" and haystack == needle:
            return keyword
        if rule.match_mode == "prefix" and haystack.startswith(needle):
            return keyword
        if rule.match_mode == "suffix" and haystack.endswith(needle):
            return keyword
    return None


def match_rule(rule: KeywordRule, record: dict[str, Any], plain_text: str) -> str | None:
    """Evaluate all non-cooldown conditions of a rule against an incoming message record."""
    if not rule.enabled:
        return None
    session = str(record.get("session_id") or "")
    if not rule_matches_target(rule, session, is_main_source=bool(record.get("is_main_source"))):
        return None
    if rule.require_mention and session.startswith("Group:") and not record.get("mentions_self"):
        return None
    if not rule_matches_sender(rule, str(record.get("sender_id") or ""), is_owner=bool(record.get("is_owner"))):
        return None
    return match_keyword(rule, plain_text)


class CooldownTracker:
    """In-memory monotonic cooldown tracker per (rule_id, scope_key)."""

    def __init__(self) -> None:
        self._last_fired: dict[tuple[str, str], float] = {}

    @staticmethod
    def _scope_key(rule: KeywordRule, session_id: str, sender_id: str) -> str:
        if rule.cooldown_scope == "global":
            return "*"
        if rule.cooldown_scope == "user":
            return f"user:{sender_id}"
        return f"session:{session_id}"

    def remaining(self, rule: KeywordRule, session_id: str, sender_id: str) -> float:
        if rule.cooldown_seconds <= 0:
            return 0.0
        key = (rule.id, self._scope_key(rule, session_id, sender_id))
        last = self._last_fired.get(key)
        if last is None:
            return 0.0
        elapsed = time.monotonic() - last
        return max(0.0, rule.cooldown_seconds - elapsed)

    def mark(self, rule: KeywordRule, session_id: str, sender_id: str) -> None:
        if rule.cooldown_seconds <= 0:
            return
        key = (rule.id, self._scope_key(rule, session_id, sender_id))
        self._last_fired[key] = time.monotonic()
        if len(self._last_fired) > 4096:
            cutoff = time.monotonic() - 86400
            self._last_fired = {k: v for k, v in self._last_fired.items() if v > cutoff}

    def clear_rule(self, rule_id: str) -> None:
        self._last_fired = {k: v for k, v in self._last_fired.items() if k[0] != rule_id}
