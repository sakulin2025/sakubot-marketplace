export interface MediaAsset {
  id: string;
  kind: "image" | "voice";
  filename: string;
  original_name: string;
  mime: string;
  size: number;
  width?: number;
  height?: number;
  animated?: boolean;
  duration?: number;
  converted_from?: string;
  preview_url: string;
}

export interface CandidateReply {
  id: string;
  text: string;
  weight: number;
  hint: string;
  face_id: string;
  image_id: string;
  image_as_sticker: boolean;
  voice_id: string;
  enabled: boolean;
}

export type MatchMode = "contains" | "exact" | "prefix" | "suffix" | "regex";
export type TargetMode = "selected" | "all_groups" | "all_privates" | "all";
export type SenderMode = "all" | "owner_only" | "whitelist" | "blacklist";
export type SelectionMode = "ai" | "random" | "sequential";
export type CooldownScope = "session" | "user" | "global";

export interface KeywordRule {
  id: string;
  name: string;
  enabled: boolean;
  keywords: string[];
  match_mode: MatchMode;
  case_sensitive: boolean;
  require_mention: boolean;
  target_mode: TargetMode;
  targets: string[];
  exclude_targets: string[];
  sender_mode: SenderMode;
  sender_ids: string[];
  selection_mode: SelectionMode;
  avoid_repeat: boolean;
  ai_instruction: string;
  ai_allow_skip: boolean;
  replies: CandidateReply[];
  reply_to_message: boolean;
  at_sender: boolean;
  cooldown_seconds: number;
  cooldown_scope: CooldownScope;
  probability: number;
  priority: number;
  skip_main_sessions: boolean;
  created_at?: number;
  updated_at?: number;
}

export interface PluginSettings {
  enabled: boolean;
  ai_model_id: string;
  ai_context_messages: number;
  ai_timeout_seconds: number;
  ai_fallback_to_random: boolean;
  allow_multi_rule_match: boolean;
  max_logs: number;
}

export interface QqStatus {
  installed: boolean;
  online: boolean;
  reason: string;
}

export interface PluginStats {
  total_rules: number;
  enabled_rules: number;
  sent_24h: number;
  ai_24h: number;
  total_logs: number;
}

export interface FaceOption {
  id: string;
  name: string;
}

export interface TemplateVariable {
  name: string;
  label: string;
}

export interface ModelOption {
  id: string;
  name: string;
}

export interface PluginStateResponse {
  settings: PluginSettings;
  rules: KeywordRule[];
  media: Record<string, MediaAsset>;
  stats: PluginStats;
  qq: QqStatus;
  text_models: ModelOption[];
  faces: FaceOption[];
  variables: TemplateVariable[];
}

export interface QqGroupEntry {
  session_id: string;
  id: string;
  name: string;
  member_count: number;
  source: "live" | "archive";
}

export interface QqFriendEntry {
  session_id: string;
  id: string;
  name: string;
  nickname: string;
  source: "live" | "archive";
}

export interface QqDirectory {
  live: boolean;
  warning: string;
  groups: QqGroupEntry[];
  friends: QqFriendEntry[];
}

export interface TriggerLog {
  id: string;
  at: number;
  status: "sent" | "skipped" | "failed";
  rule_id: string;
  rule_name: string;
  session_id: string;
  sender_id: string;
  sender_name: string;
  matched_keyword: string;
  trigger_text: string;
  selection_mode: string;
  reason: string;
  reply_text: string;
  face_id: string;
  face_name?: string;
  image_id?: string;
  image_url?: string;
  image_as_sticker?: boolean;
  voice_id?: string;
  voice_url?: string;
  voice_duration?: number;
  error: string;
}

export interface SimulateMatch {
  rule_id: string;
  rule_name: string;
  matched_keyword: string;
  selection_mode: string;
  reason: string;
  reply_id: string;
  reply_text: string;
  face_id: string;
  face_name: string;
  image_id: string;
  image_url: string;
  image_as_sticker: boolean;
  voice_id: string;
  voice_url: string;
  voice_duration: number;
  reply_to_message: boolean;
  at_sender: boolean;
  cooldown_remaining: number;
  probability: number;
}

export interface SimulateResponse {
  matched: boolean;
  session_id: string;
  is_main_session?: boolean;
  matches: SimulateMatch[];
  skipped_hints?: string[];
}

export const MATCH_MODE_LABELS: Record<MatchMode, string> = {
  contains: "包含匹配",
  exact: "精确匹配",
  prefix: "前缀匹配",
  suffix: "后缀匹配",
  regex: "正则匹配",
};

export const TARGET_MODE_LABELS: Record<TargetMode, string> = {
  selected: "指定群聊 / 私聊",
  all_groups: "全部群聊",
  all_privates: "全部私聊",
  all: "全部 QQ 会话",
};

export const SENDER_MODE_LABELS: Record<SenderMode, string> = {
  all: "所有人",
  owner_only: "仅主人",
  whitelist: "仅指定 QQ",
  blacklist: "排除指定 QQ",
};

export const SELECTION_MODE_LABELS: Record<SelectionMode, string> = {
  ai: "AI 语境择优",
  random: "随机 / 加权随机",
  sequential: "顺序轮播",
};

export const SELECTION_RESULT_LABELS: Record<string, string> = {
  ai: "AI 择优",
  random: "随机",
  sequential: "轮播",
  single: "唯一候选",
  ai_fallback: "AI 回退随机",
  ai_skipped: "AI 跳过",
};
