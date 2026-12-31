"""Data models, validation, and reply template rendering for keyword_reply."""
from __future__ import annotations

from datetime import datetime
import re
import time
import uuid
from typing import Literal
from zoneinfo import ZoneInfo

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

BEIJING = ZoneInfo("Asia/Shanghai")

TEMPLATE_VARIABLES: tuple[dict[str, str], ...] = (
    {"name": "sender", "label": "发言人昵称"},
    {"name": "sender_id", "label": "发言人 QQ"},
    {"name": "keyword", "label": "命中的关键词"},
    {"name": "message", "label": "触发消息正文"},
    {"name": "time", "label": "当前时间 (HH:MM)"},
    {"name": "date", "label": "当前日期 (YYYY-MM-DD)"},
    {"name": "period", "label": "当前时段 (如早上/深夜)"},
)

_VAR_PATTERN = re.compile(r"\{([a-z_]+)\}")


def normalize_session_id(value: str) -> str:
    if not isinstance(value, str):
        raise ValueError("会话标识无效")
    raw = value.strip()
    match = re.fullmatch(r"(group|private)\s*:\s*([1-9][0-9]{0,19})", raw, flags=re.IGNORECASE)
    if not match:
        raise ValueError("会话须为 Group:群号 或 Private:QQ号")
    kind = "Group" if match.group(1).lower() == "group" else "Private"
    return f"{kind}:{int(match.group(2))}"


def normalize_qq_id(value: str) -> str:
    raw = str(value).strip()
    if not raw.isascii() or not raw.isdigit() or not 1 <= len(raw) <= 20 or int(raw) <= 0:
        raise ValueError(f"QQ 号无效：{raw}")
    return str(int(raw))


def time_period(dt: datetime) -> str:
    hour = dt.hour
    if hour < 5:
        return "凌晨"
    if hour < 8:
        return "清晨"
    if hour < 11:
        return "上午"
    if hour < 13:
        return "中午"
    if hour < 18:
        return "下午"
    if hour < 20:
        return "傍晚"
    if hour < 23:
        return "晚上"
    return "深夜"


def render_reply_text(template: str, variables: dict[str, str]) -> str:
    """Safely substitute known {var} placeholders without failing on literal braces."""
    def replace(match: re.Match[str]) -> str:
        key = match.group(1)
        if key in variables:
            return str(variables[key])
        return match.group(0)

    return _VAR_PATTERN.sub(replace, template)


def build_template_variables(
    *,
    sender_name: str,
    sender_id: str,
    keyword: str,
    message_text: str,
    now: datetime | None = None,
) -> dict[str, str]:
    current = now or datetime.now(BEIJING)
    return {
        "sender": sender_name or sender_id,
        "sender_id": str(sender_id or ""),
        "keyword": str(keyword or ""),
        "message": str(message_text or ""),
        "time": current.strftime("%H:%M"),
        "date": current.strftime("%Y-%m-%d"),
        "period": time_period(current),
    }


class CandidateReply(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str = ""
    text: str = Field("", max_length=2000)
    weight: int = Field(1, ge=1, le=100)
    hint: str = Field("", max_length=200)
    face_id: str = Field("", max_length=16)
    image_id: str = Field("", max_length=32)
    image_as_sticker: bool = True
    voice_id: str = Field("", max_length=32)
    enabled: bool = True

    @field_validator("text")
    @classmethod
    def check_text(cls, value: str) -> str:
        return str(value or "").strip()

    @field_validator("hint")
    @classmethod
    def clean_hint(cls, value: str) -> str:
        return value.strip()

    @field_validator("face_id")
    @classmethod
    def check_face_id(cls, value: str) -> str:
        cleaned = str(value or "").strip()
        if not cleaned:
            return ""
        if not cleaned.isascii() or not cleaned.isdigit() or len(cleaned) > 10:
            raise ValueError(f"QQ 表情 ID 必须为数字：{cleaned}")
        return str(int(cleaned))

    @field_validator("image_id", "voice_id")
    @classmethod
    def check_media_id(cls, value: str) -> str:
        cleaned = str(value or "").strip().lower()
        if not cleaned:
            return ""
        if not re.fullmatch(r"[0-9a-f]{12,32}", cleaned):
            raise ValueError(f"媒体附件 ID 无效：{cleaned}")
        return cleaned

    @model_validator(mode="after")
    def ensure_id_and_content(self) -> "CandidateReply":
        if not (self.text or self.image_id or self.voice_id or self.face_id):
            raise ValueError("每条候选回复至少需要包含文字、表情、图片/表情包或语音中的一项")
        if not self.id.strip():
            self.id = uuid.uuid4().hex[:10]
        return self


class KeywordRule(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str = ""
    name: str = Field(min_length=1, max_length=80)
    enabled: bool = True
    keywords: list[str] = Field(default_factory=list)
    match_mode: Literal["contains", "exact", "prefix", "suffix", "regex"] = "contains"
    case_sensitive: bool = False
    require_mention: bool = False

    target_mode: Literal["selected", "all_groups", "all_privates", "all"] = "selected"
    targets: list[str] = Field(default_factory=list)
    exclude_targets: list[str] = Field(default_factory=list)

    sender_mode: Literal["all", "owner_only", "whitelist", "blacklist"] = "all"
    sender_ids: list[str] = Field(default_factory=list)

    selection_mode: Literal["ai", "random", "sequential"] = "ai"
    avoid_repeat: bool = True
    ai_instruction: str = Field("", max_length=500)
    ai_allow_skip: bool = False

    replies: list[CandidateReply] = Field(default_factory=list)

    reply_to_message: bool = False
    at_sender: bool = False
    cooldown_seconds: int = Field(10, ge=0, le=86400)
    cooldown_scope: Literal["session", "user", "global"] = "session"
    probability: float = Field(1.0, ge=0.0, le=1.0)
    priority: int = Field(0, ge=-1000, le=1000)
    skip_main_sessions: bool = False

    created_at: float = 0.0
    updated_at: float = 0.0

    @field_validator("name")
    @classmethod
    def clean_name(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("规则名称不能为空")
        return cleaned

    @field_validator("ai_instruction")
    @classmethod
    def clean_instruction(cls, value: str) -> str:
        return value.strip()

    @field_validator("keywords")
    @classmethod
    def clean_keywords(cls, values: list[str]) -> list[str]:
        if len(values) > 100:
            raise ValueError("单条规则最多设置 100 个关键词")
        cleaned: list[str] = []
        for raw in values:
            item = str(raw).strip()
            if not item:
                continue
            if len(item) > 200 or "\n" in item or "\r" in item:
                raise ValueError("每个关键词必须是 1～200 字的单行文本")
            if item not in cleaned:
                cleaned.append(item)
        if not cleaned:
            raise ValueError("请至少填写一个关键词")
        return cleaned

    @field_validator("targets", "exclude_targets")
    @classmethod
    def clean_targets(cls, values: list[str]) -> list[str]:
        if len(values) > 500:
            raise ValueError("会话列表最多 500 项")
        result: list[str] = []
        for raw in values:
            if not str(raw).strip():
                continue
            norm = normalize_session_id(str(raw))
            if norm not in result:
                result.append(norm)
        return result

    @field_validator("sender_ids")
    @classmethod
    def clean_senders(cls, values: list[str]) -> list[str]:
        if len(values) > 500:
            raise ValueError("发言人列表最多 500 项")
        result: list[str] = []
        for raw in values:
            if not str(raw).strip():
                continue
            norm = normalize_qq_id(str(raw))
            if norm not in result:
                result.append(norm)
        return result

    @model_validator(mode="after")
    def validate_rule(self) -> "KeywordRule":
        if self.match_mode == "regex":
            flags = 0 if self.case_sensitive else re.IGNORECASE
            for pattern in self.keywords:
                try:
                    re.compile(pattern, flags)
                except re.error as exc:
                    raise ValueError(f"正则表达式无效（{pattern}）：{exc}") from None

        if self.target_mode == "selected" and not self.targets:
            raise ValueError("指定会话模式下请至少选择一个群聊或私聊对象")

        if self.sender_mode in ("whitelist", "blacklist") and not self.sender_ids:
            raise ValueError("指定发言人名单时请至少添加一个 QQ 号")

        if not self.replies:
            raise ValueError("请至少添加一条候选回复")
        if len(self.replies) > 50:
            raise ValueError("单条规则最多设置 50 条候选回复")
        if not any(item.enabled for item in self.replies):
            raise ValueError("至少需要保留一条已启用的候选回复")

        seen_ids: set[str] = set()
        for item in self.replies:
            while item.id in seen_ids:
                item.id = uuid.uuid4().hex[:10]
            seen_ids.add(item.id)

        now = time.time()
        if not self.id.strip():
            self.id = uuid.uuid4().hex[:12]
        if not self.created_at:
            self.created_at = now
        self.updated_at = now
        return self


class PluginSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")

    enabled: bool = True
    ai_model_id: str = Field("", max_length=120)
    ai_context_messages: int = Field(8, ge=0, le=30)
    ai_timeout_seconds: int = Field(25, ge=5, le=120)
    ai_fallback_to_random: bool = True
    allow_multi_rule_match: bool = False
    max_logs: int = Field(200, ge=20, le=1000)


class PluginStorage(BaseModel):
    model_config = ConfigDict(extra="forbid")

    settings: PluginSettings = Field(default_factory=PluginSettings)
    rules: list[KeywordRule] = Field(default_factory=list)
