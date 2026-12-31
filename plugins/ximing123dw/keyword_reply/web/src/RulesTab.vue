<script setup lang="ts">
import { computed, reactive, ref, UiBadge, UiEmpty, UiModal, usePluginHost } from "@sakubot/ui";
import {
  MATCH_MODE_LABELS,
  SELECTION_MODE_LABELS,
  SENDER_MODE_LABELS,
  TARGET_MODE_LABELS,
  type CandidateReply,
  type FaceOption,
  type KeywordRule,
  type MediaAsset,
  type QqDirectory,
  type TemplateVariable,
} from "./types";

const props = defineProps<{
  rules: KeywordRule[];
  media: Record<string, MediaAsset>;
  faces: FaceOption[];
  variables: TemplateVariable[];
  directory: QqDirectory;
  loadingDirectory: boolean;
  sessionNameMap: Record<string, string>;
}>();

const emit = defineEmits<{
  (e: "refresh-state"): void;
  (e: "refresh-directory"): void;
}>();

const host = usePluginHost();
const searchQuery = ref("");
const editorOpen = ref(false);
const saving = ref(false);
const formError = ref("");
const deleting = ref<KeywordRule | null>(null);
const deletingBusy = ref(false);

const keywordInput = ref("");
const targetSearch = ref("");
const targetPickerTab = ref<"groups" | "friends">("groups");
const manualTargetType = ref<"Group" | "Private">("Group");
const manualTargetNumber = ref("");
const excludeManualType = ref<"Group" | "Private">("Group");
const excludeManualNumber = ref("");
const senderSearch = ref("");
const manualSenderId = ref("");
const activeReplyIndex = ref(0);

// Newly uploaded assets in the current editing session (merged with props.media)
const localAssets = reactive<Record<string, MediaAsset>>({});
const uploadingState = reactive<Record<string, boolean>>({});
const dragOverIndex = ref<number | null>(null);
const hiddenImageInput = ref<HTMLInputElement | null>(null);
const hiddenAudioInput = ref<HTMLInputElement | null>(null);
const pendingUploadIndex = ref(0);

const mediaMap = computed<Record<string, MediaAsset>>(() => ({
  ...props.media,
  ...localAssets,
}));

function blankReply(): CandidateReply {
  return {
    id: "",
    text: "",
    weight: 1,
    hint: "",
    face_id: "",
    image_id: "",
    image_as_sticker: true,
    voice_id: "",
    enabled: true,
  };
}

function blankRule(): KeywordRule {
  return {
    id: "",
    name: "",
    enabled: true,
    keywords: [],
    match_mode: "contains",
    case_sensitive: false,
    require_mention: false,
    target_mode: "selected",
    targets: [],
    exclude_targets: [],
    sender_mode: "all",
    sender_ids: [],
    selection_mode: "ai",
    avoid_repeat: true,
    ai_instruction: "",
    ai_allow_skip: false,
    replies: [blankReply(), blankReply()],
    reply_to_message: false,
    at_sender: false,
    cooldown_seconds: 10,
    cooldown_scope: "session",
    probability: 1,
    priority: 0,
    skip_main_sessions: false,
  };
}

const draft = reactive<KeywordRule>(blankRule());

const filteredRules = computed(() => {
  const q = searchQuery.value.trim().toLowerCase();
  if (!q) return props.rules;
  return props.rules.filter((rule) => {
    if (rule.name.toLowerCase().includes(q)) return true;
    if (rule.keywords.some((k) => k.toLowerCase().includes(q))) return true;
    if (rule.replies.some((r) => r.text.toLowerCase().includes(q))) return true;
    if (rule.targets.some((t) => (props.sessionNameMap[t] || t).toLowerCase().includes(q))) return true;
    return false;
  });
});

const faceSelectOptions = computed(() => [
  { value: "", label: "无系统表情" },
  ...props.faces.map((f) => ({ value: f.id, label: `${f.name} (#${f.id})` })),
]);

const faceNameMap = computed(() => {
  const m: Record<string, string> = {};
  for (const f of props.faces) m[f.id] = f.name;
  return m;
});

const filteredGroups = computed(() => {
  const q = targetSearch.value.trim().toLowerCase();
  if (!q) return props.directory.groups;
  return props.directory.groups.filter((g) => g.name.toLowerCase().includes(q) || g.id.includes(q));
});

const filteredFriends = computed(() => {
  const q = targetSearch.value.trim().toLowerCase();
  if (!q) return props.directory.friends;
  return props.directory.friends.filter((f) => f.name.toLowerCase().includes(q) || f.id.includes(q));
});

const filteredSenders = computed(() => {
  const q = senderSearch.value.trim().toLowerCase();
  if (!q) return props.directory.friends;
  return props.directory.friends.filter((f) => f.name.toLowerCase().includes(q) || f.id.includes(q));
});

function formatDuration(sec?: number): string {
  if (!sec || sec <= 0) return "";
  const total = Math.round(sec);
  const mins = Math.floor(total / 60);
  const rem = total % 60;
  return `${mins}:${rem < 10 ? "0" : ""}${rem}`;
}

function assignDraft(source: KeywordRule) {
  const cloned = JSON.parse(JSON.stringify(source)) as KeywordRule;
  cloned.replies = (cloned.replies || []).map((r) => ({
    ...blankReply(),
    ...r,
  }));
  Object.assign(draft, cloned);
  if (!draft.replies.length) draft.replies.push(blankReply());
  keywordInput.value = "";
  targetSearch.value = "";
  manualTargetNumber.value = "";
  excludeManualNumber.value = "";
  senderSearch.value = "";
  manualSenderId.value = "";
  activeReplyIndex.value = 0;
  formError.value = "";
}

function openCreate() {
  assignDraft(blankRule());
  editorOpen.value = true;
}

function openEdit(rule: KeywordRule) {
  assignDraft(rule);
  editorOpen.value = true;
}

function addKeywordsFromInput() {
  const raw = keywordInput.value.trim();
  if (!raw) return;
  const parts = raw
    .split(/[\n,，]+/)
    .map((s) => s.trim())
    .filter(Boolean);
  for (const item of parts) {
    if (!draft.keywords.includes(item)) draft.keywords.push(item);
  }
  keywordInput.value = "";
}

function removeKeyword(idx: number) {
  draft.keywords.splice(idx, 1);
}

function toggleSessionInList(list: string[], sessionId: string) {
  const idx = list.indexOf(sessionId);
  if (idx >= 0) list.splice(idx, 1);
  else list.push(sessionId);
}

function addManualTarget(list: string[], kind: "Group" | "Private", rawNum: string): boolean {
  const cleaned = rawNum.trim();
  if (!/^[1-9][0-9]{0,19}$/.test(cleaned)) {
    host.toast("请输入有效的纯数字群号或 QQ 号", true);
    return false;
  }
  const sid = `${kind}:${cleaned}`;
  if (!list.includes(sid)) list.push(sid);
  return true;
}

function handleAddManualTarget() {
  if (addManualTarget(draft.targets, manualTargetType.value, manualTargetNumber.value)) {
    manualTargetNumber.value = "";
  }
}

function handleAddManualExclude() {
  if (addManualTarget(draft.exclude_targets, excludeManualType.value, excludeManualNumber.value)) {
    excludeManualNumber.value = "";
  }
}

function toggleSender(qqId: string) {
  const idx = draft.sender_ids.indexOf(qqId);
  if (idx >= 0) draft.sender_ids.splice(idx, 1);
  else draft.sender_ids.push(qqId);
}

function handleAddManualSender() {
  const cleaned = manualSenderId.value.trim();
  if (!/^[1-9][0-9]{0,19}$/.test(cleaned)) {
    host.toast("请输入有效的纯数字 QQ 号", true);
    return;
  }
  if (!draft.sender_ids.includes(cleaned)) draft.sender_ids.push(cleaned);
  manualSenderId.value = "";
}

function addReply() {
  draft.replies.push(blankReply());
  activeReplyIndex.value = draft.replies.length - 1;
}

function removeReply(idx: number) {
  if (draft.replies.length <= 1) {
    host.toast("至少需要保留一条候选回复", true);
    return;
  }
  draft.replies.splice(idx, 1);
  if (activeReplyIndex.value >= draft.replies.length) {
    activeReplyIndex.value = draft.replies.length - 1;
  }
}

function moveReply(idx: number, delta: number) {
  const target = idx + delta;
  if (target < 0 || target >= draft.replies.length) return;
  const [item] = draft.replies.splice(idx, 1);
  draft.replies.splice(target, 0, item);
  activeReplyIndex.value = target;
}

function insertVariable(varName: string) {
  const idx = Math.min(Math.max(activeReplyIndex.value, 0), draft.replies.length - 1);
  const item = draft.replies[idx];
  if (!item) return;
  item.text = `${item.text}{${varName}}`;
}

// --- Media Upload (Clipboard Paste / Drag-and-Drop / File Picker) ---

function isAudioFile(file: File): boolean {
  if (file.type.startsWith("audio/")) return true;
  return /\.(mp3|wav|m4a|ogg|opus|flac|aac|amr|wma|webm|silk)$/i.test(file.name);
}

function isImageFile(file: File): boolean {
  if (file.type.startsWith("image/")) return true;
  return /\.(png|jpe?g|gif|webp|bmp)$/i.test(file.name);
}

async function uploadMediaFile(idx: number, file: File, kind: "image" | "voice") {
  const reply = draft.replies[idx];
  if (!reply) return;
  const key = `${idx}:${kind}`;
  if (uploadingState[key]) return;
  uploadingState[key] = true;
  try {
    const ext = file.type === "image/gif" ? "gif" : file.type === "image/webp" ? "webp" : file.type === "image/jpeg" ? "jpg" : "png";
    const fallbackName = kind === "image" ? `sticker.${ext}` : "voice.mp3";
    const name = file.name && file.name !== "image.png" ? file.name : fallbackName;
    const res = await host.upload<{ asset: MediaAsset }>(
      `media?kind=${kind}&name=${encodeURIComponent(name)}`,
      file,
    );
    const asset = res.asset;
    localAssets[asset.id] = asset;
    if (kind === "image") {
      reply.image_id = asset.id;
      host.toast(asset.animated ? "已添加动图表情包" : "已添加图片/表情包");
    } else {
      reply.voice_id = asset.id;
      const dur = formatDuration(asset.duration);
      host.toast(dur ? `音频已转为 QQ 语音（${dur}）` : "音频已转为 QQ 语音");
    }
  } catch (err) {
    host.toast(err instanceof Error ? err.message : "上传失败", true);
  } finally {
    uploadingState[key] = false;
  }
}

function triggerImagePicker(idx: number) {
  pendingUploadIndex.value = idx;
  activeReplyIndex.value = idx;
  hiddenImageInput.value?.click();
}

function triggerAudioPicker(idx: number) {
  pendingUploadIndex.value = idx;
  activeReplyIndex.value = idx;
  hiddenAudioInput.value?.click();
}

async function onImageFileChosen(event: Event) {
  const input = event.target as HTMLInputElement;
  const file = input.files?.[0];
  input.value = "";
  if (file) await uploadMediaFile(pendingUploadIndex.value, file, "image");
}

async function onAudioFileChosen(event: Event) {
  const input = event.target as HTMLInputElement;
  const file = input.files?.[0];
  input.value = "";
  if (file) await uploadMediaFile(pendingUploadIndex.value, file, "voice");
}

async function onReplyPaste(idx: number, event: ClipboardEvent) {
  const items = event.clipboardData?.items;
  if (!items || !items.length) return;
  for (let i = 0; i < items.length; i++) {
    const entry = items[i];
    if (entry.kind === "file") {
      const file = entry.getAsFile();
      if (!file) continue;
      if (isImageFile(file)) {
        event.preventDefault();
        await uploadMediaFile(idx, file, "image");
        return;
      }
      if (isAudioFile(file)) {
        event.preventDefault();
        await uploadMediaFile(idx, file, "voice");
        return;
      }
    }
  }
}

async function onReplyDrop(idx: number, event: DragEvent) {
  dragOverIndex.value = null;
  const file = event.dataTransfer?.files?.[0];
  if (!file) return;
  if (isImageFile(file)) {
    await uploadMediaFile(idx, file, "image");
  } else if (isAudioFile(file)) {
    await uploadMediaFile(idx, file, "voice");
  } else {
    host.toast("仅支持拖入图片/表情包或音频文件", true);
  }
}

function clearReplyImage(idx: number) {
  const item = draft.replies[idx];
  if (item) item.image_id = "";
}

function clearReplyVoice(idx: number) {
  const item = draft.replies[idx];
  if (item) item.voice_id = "";
}

function sessionLabel(sid: string): string {
  return props.sessionNameMap[sid] || sid;
}

function targetSummary(rule: KeywordRule): string {
  if (rule.target_mode !== "selected") {
    const base = TARGET_MODE_LABELS[rule.target_mode];
    return rule.exclude_targets.length ? `${base}（排除 ${rule.exclude_targets.length}）` : base;
  }
  if (!rule.targets.length) return "未选对象";
  const firstTwo = rule.targets.slice(0, 2).map(sessionLabel);
  return rule.targets.length > 2
    ? `${firstTwo.join("、")} 等 ${rule.targets.length} 个会话`
    : firstTwo.join("、");
}

function senderSummary(rule: KeywordRule): string {
  if (rule.sender_mode === "all") return "所有人";
  if (rule.sender_mode === "owner_only") return "仅主人";
  return `${SENDER_MODE_LABELS[rule.sender_mode]} (${rule.sender_ids.length})`;
}

async function saveRule() {
  if (saving.value) return;
  addKeywordsFromInput();
  formError.value = "";
  const cleanedReplies = draft.replies.filter(
    (r) => r.text.trim() !== "" || !!r.image_id || !!r.voice_id || !!r.face_id,
  );
  const payload = {
    ...JSON.parse(JSON.stringify(draft)),
    replies: cleanedReplies,
    probability: Math.max(0, Math.min(1, Number(draft.probability) || 0)),
    cooldown_seconds: Math.max(0, Number(draft.cooldown_seconds) || 0),
    priority: Number(draft.priority) || 0,
  };
  saving.value = true;
  try {
    await host.api("rules", payload);
    editorOpen.value = false;
    host.toast(draft.id ? "规则已更新" : "规则已创建");
    emit("refresh-state");
  } catch (err) {
    formError.value = err instanceof Error ? err.message : "保存失败";
  } finally {
    saving.value = false;
  }
}

async function toggleRule(rule: KeywordRule, val: boolean) {
  try {
    await host.api(`rules/${encodeURIComponent(rule.id)}/toggle`, { enabled: val });
    emit("refresh-state");
  } catch (err) {
    host.toast(err instanceof Error ? err.message : "切换失败", true);
  }
}

async function duplicateRule(rule: KeywordRule) {
  try {
    await host.api(`rules/${encodeURIComponent(rule.id)}/duplicate`, {});
    host.toast("已复制规则");
    emit("refresh-state");
  } catch (err) {
    host.toast(err instanceof Error ? err.message : "复制失败", true);
  }
}

async function confirmDelete() {
  if (!deleting.value || deletingBusy.value) return;
  deletingBusy.value = true;
  try {
    await host.api(`rules/${encodeURIComponent(deleting.value.id)}`, undefined, "DELETE");
    deleting.value = null;
    host.toast("已删除规则");
    emit("refresh-state");
  } catch (err) {
    host.toast(err instanceof Error ? err.message : "删除失败", true);
  } finally {
    deletingBusy.value = false;
  }
}
</script>

<template>
  <div class="rules-wrap">
    <div class="toolbar">
      <SInput v-model="searchQuery" placeholder="搜索规则名、关键词、会话或回复内容" class="search-input" />
      <span class="spacer" />
      <SButton type="button" variant="primary" icon="plus" @click="openCreate">新建规则</SButton>
    </div>

    <div v-if="filteredRules.length" class="rule-list">
      <SCard v-for="rule in filteredRules" :key="rule.id" class="rule-card">
        <div class="rule-head">
          <div class="rule-head-main">
            <strong class="rule-name">{{ rule.name }}</strong>
            <UiBadge
              :status="rule.selection_mode === 'ai' ? 'running' : 'neutral'"
              :label="SELECTION_MODE_LABELS[rule.selection_mode]"
              :dot="false"
            />
            <UiBadge status="neutral" :label="MATCH_MODE_LABELS[rule.match_mode]" :dot="false" />
            <UiBadge v-if="rule.priority !== 0" status="neutral" :label="`优先级 ${rule.priority}`" :dot="false" />
          </div>
          <div class="rule-head-actions">
            <SSwitch :model-value="rule.enabled" @update:model-value="(v: boolean) => toggleRule(rule, v)" />
            <SButton type="button" size="small" icon="edit" @click="openEdit(rule)">编辑</SButton>
            <SButton type="button" size="small" icon="copy" @click="duplicateRule(rule)">复制</SButton>
            <SButton type="button" size="small" variant="danger" icon="trash" @click="deleting = rule">删除</SButton>
          </div>
        </div>

        <div class="kw-row">
          <span class="row-label">关键词</span>
          <div class="chip-group">
            <span v-for="kw in rule.keywords" :key="kw" class="kw-chip">{{ kw }}</span>
          </div>
        </div>

        <div class="meta-row">
          <span><strong>对象：</strong>{{ targetSummary(rule) }}</span>
          <span><strong>发言人：</strong>{{ senderSummary(rule) }}</span>
          <span><strong>候选：</strong>{{ rule.replies.filter((r) => r.enabled).length }}/{{ rule.replies.length }} 条</span>
          <span><strong>冷却：</strong>{{ rule.cooldown_seconds }}s</span>
          <span v-if="rule.probability < 1"><strong>概率：</strong>{{ Math.round(rule.probability * 100) }}%</span>
          <span v-if="rule.reply_to_message">引用回复</span>
          <span v-if="rule.at_sender">@发送者</span>
        </div>

        <div class="preview-replies">
          <div v-for="(item, i) in rule.replies.slice(0, 3)" :key="item.id || i" class="preview-line" :class="{ muted: !item.enabled }">
            <span class="idx mono">{{ i + 1 }}.</span>
            <img
              v-if="item.image_id && mediaMap[item.image_id]?.preview_url"
              :src="mediaMap[item.image_id].preview_url"
              class="mini-thumb"
              alt="表情包预览"
            />
            <span v-if="item.text" class="preview-text">{{ item.text }}</span>
            <span v-if="item.image_id" class="mini-tag">[{{ item.image_as_sticker ? '表情包' : '图片' }}]</span>
            <span v-if="item.voice_id" class="mini-tag">
              [QQ语音{{ formatDuration(mediaMap[item.voice_id]?.duration) ? ' ' + formatDuration(mediaMap[item.voice_id]?.duration) : '' }}]
            </span>
            <span v-if="item.face_id" class="mini-tag">[{{ faceNameMap[item.face_id] || `#${item.face_id}` }}]</span>
            <span v-if="item.hint" class="mini-hint">{{ item.hint }}</span>
          </div>
          <div v-if="rule.replies.length > 3" class="more-hint">另有 {{ rule.replies.length - 3 }} 条候选回复</div>
        </div>
      </SCard>
    </div>

    <UiEmpty v-else :label="rules.length ? '没有匹配的规则' : '暂无关键词规则'">
      <SButton v-if="!rules.length" type="button" variant="primary" icon="plus" @click="openCreate">新建第一条规则</SButton>
    </UiEmpty>
  </div>

  <!-- Hidden file inputs for image/sticker and audio uploads -->
  <input ref="hiddenImageInput" type="file" accept="image/*" class="hidden-file" @change="onImageFileChosen" />
  <input
    ref="hiddenAudioInput"
    type="file"
    accept="audio/*,.mp3,.wav,.m4a,.ogg,.opus,.flac,.aac,.amr,.wma,.webm,.silk"
    class="hidden-file"
    @change="onAudioFileChosen"
  />

  <!-- Rule Editor Modal -->
  <UiModal :open="editorOpen" :title="draft.id ? '编辑关键词规则' : '新建关键词规则'" wide @close="editorOpen = false">
    <div class="editor-stack">
      <div v-if="formError" class="error-banner">{{ formError }}</div>

      <!-- Section 1: Basic & Keywords -->
      <section class="editor-section">
        <h3 class="section-title">1. 基本与关键词</h3>
        <div class="grid-2">
          <SFormItem label="规则名称" required>
            <SInput v-model="draft.name" placeholder="例如：早安问候 / 表情包斗图" />
          </SFormItem>
          <SFormItem label="匹配方式">
            <SSelect v-model="draft.match_mode">
              <option value="contains">包含匹配</option>
              <option value="exact">精确匹配</option>
              <option value="prefix">前缀匹配</option>
              <option value="suffix">后缀匹配</option>
              <option value="regex">正则匹配</option>
            </SSelect>
          </SFormItem>
        </div>

        <SFormItem label="关键词列表" required>
          <div class="inline-add">
            <SInput
              v-model="keywordInput"
              placeholder="输入关键词按回车添加（支持逗号或换行批量粘贴）"
              @keydown.enter.prevent="addKeywordsFromInput"
            />
            <SButton type="button" @click="addKeywordsFromInput">添加</SButton>
          </div>
          <div v-if="draft.keywords.length" class="chip-group editable-chips">
            <span v-for="(kw, idx) in draft.keywords" :key="kw" class="kw-chip">
              {{ kw }}
              <button type="button" class="chip-x" aria-label="移除" @click="removeKeyword(idx)">×</button>
            </span>
          </div>
        </SFormItem>

        <div class="grid-4">
          <SFormItem label="冷却时间 (秒)">
            <SInput v-model.number="draft.cooldown_seconds" type="number" min="0" max="86400" />
          </SFormItem>
          <SFormItem label="冷却范围">
            <SSelect v-model="draft.cooldown_scope">
              <option value="session">按会话独立</option>
              <option value="user">按发言人独立</option>
              <option value="global">全局共享</option>
            </SSelect>
          </SFormItem>
          <SFormItem label="触发概率 (0~1)">
            <SInput v-model.number="draft.probability" type="number" min="0" max="1" step="0.05" />
          </SFormItem>
          <SFormItem label="优先级">
            <SInput v-model.number="draft.priority" type="number" min="-1000" max="1000" />
          </SFormItem>
        </div>

        <div class="switch-row">
          <label class="checkbox-field"><SCheckbox v-model="draft.enabled" /><span>启用规则</span></label>
          <label class="checkbox-field"><SCheckbox v-model="draft.case_sensitive" /><span>区分大小写</span></label>
          <label class="checkbox-field"><SCheckbox v-model="draft.require_mention" /><span>群聊仅 @ 机器人时触发</span></label>
          <label class="checkbox-field"><SCheckbox v-model="draft.skip_main_sessions" /><span>跳过 QQ 主会话</span></label>
        </div>
      </section>

      <!-- Section 2: Target Scope & Sender -->
      <section class="editor-section">
        <div class="section-head">
          <h3 class="section-title">2. 对话对象与发言人</h3>
          <SButton type="button" size="small" icon="refresh" :loading="loadingDirectory" @click="emit('refresh-directory')">
            刷新群/好友列表
          </SButton>
        </div>

        <div class="grid-2">
          <SFormItem label="生效会话范围">
            <SSelect v-model="draft.target_mode">
              <option value="selected">指定群聊 / 私聊</option>
              <option value="all_groups">全部群聊</option>
              <option value="all_privates">全部私聊</option>
              <option value="all">全部 QQ 会话</option>
            </SSelect>
          </SFormItem>
          <SFormItem label="触发发言人">
            <SSelect v-model="draft.sender_mode">
              <option value="all">所有人</option>
              <option value="owner_only">仅主人 QQ</option>
              <option value="whitelist">仅指定 QQ 号</option>
              <option value="blacklist">排除指定 QQ 号</option>
            </SSelect>
          </SFormItem>
        </div>

        <div v-if="directory.warning" class="warn-note">{{ directory.warning }}</div>

        <div v-if="draft.target_mode === 'selected'" class="picker-box">
          <div class="picker-top">
            <div class="picker-tabs">
              <SButton
                type="button"
                size="small"
                :variant="targetPickerTab === 'groups' ? 'primary' : 'default'"
                @click="targetPickerTab = 'groups'"
              >
                群聊 ({{ directory.groups.length }})
              </SButton>
              <SButton
                type="button"
                size="small"
                :variant="targetPickerTab === 'friends' ? 'primary' : 'default'"
                @click="targetPickerTab = 'friends'"
              >
                好友 / 私聊 ({{ directory.friends.length }})
              </SButton>
            </div>
            <SInput v-model="targetSearch" placeholder="搜索名称或号码" class="picker-search" />
          </div>

          <div class="picker-list">
            <template v-if="targetPickerTab === 'groups'">
              <label v-for="g in filteredGroups" :key="g.session_id" class="picker-item">
                <SCheckbox
                  :model-value="draft.targets.includes(g.session_id)"
                  @update:model-value="toggleSessionInList(draft.targets, g.session_id)"
                />
                <span class="picker-name">{{ g.name }}</span>
                <span class="picker-id mono">{{ g.id }}</span>
              </label>
              <div v-if="!filteredGroups.length" class="picker-empty">暂无可选群聊，可在下方手动添加群号</div>
            </template>
            <template v-else>
              <label v-for="f in filteredFriends" :key="f.session_id" class="picker-item">
                <SCheckbox
                  :model-value="draft.targets.includes(f.session_id)"
                  @update:model-value="toggleSessionInList(draft.targets, f.session_id)"
                />
                <span class="picker-name">{{ f.name }}</span>
                <span class="picker-id mono">{{ f.id }}</span>
              </label>
              <div v-if="!filteredFriends.length" class="picker-empty">暂无可选好友，可在下方手动添加 QQ 号</div>
            </template>
          </div>

          <div class="inline-add">
            <SSelect v-model="manualTargetType" class="narrow-select">
              <option value="Group">群聊</option>
              <option value="Private">私聊</option>
            </SSelect>
            <SInput
              v-model="manualTargetNumber"
              placeholder="手动输入群号或 QQ 号"
              @keydown.enter.prevent="handleAddManualTarget"
            />
            <SButton type="button" @click="handleAddManualTarget">添加对象</SButton>
          </div>

          <div v-if="draft.targets.length" class="chip-group editable-chips">
            <span v-for="sid in draft.targets" :key="sid" class="target-chip">
              {{ sessionLabel(sid) }}
              <button type="button" class="chip-x" @click="toggleSessionInList(draft.targets, sid)">×</button>
            </span>
          </div>
        </div>

        <div v-else class="picker-box">
          <div class="sub-label">排除会话（可选）</div>
          <div class="inline-add">
            <SSelect v-model="excludeManualType" class="narrow-select">
              <option value="Group">群聊</option>
              <option value="Private">私聊</option>
            </SSelect>
            <SInput
              v-model="excludeManualNumber"
              placeholder="输入需要排除的群号或 QQ 号"
              @keydown.enter.prevent="handleAddManualExclude"
            />
            <SButton type="button" @click="handleAddManualExclude">加入排除</SButton>
          </div>
          <div v-if="draft.exclude_targets.length" class="chip-group editable-chips">
            <span v-for="sid in draft.exclude_targets" :key="sid" class="target-chip">
              {{ sessionLabel(sid) }}
              <button type="button" class="chip-x" @click="toggleSessionInList(draft.exclude_targets, sid)">×</button>
            </span>
          </div>
        </div>

        <div v-if="draft.sender_mode === 'whitelist' || draft.sender_mode === 'blacklist'" class="picker-box">
          <div class="picker-top">
            <span class="sub-label">{{ draft.sender_mode === 'whitelist' ? '允许触发的 QQ 号' : '禁止触发的 QQ 号' }}</span>
            <SInput v-model="senderSearch" placeholder="筛选好友/已知人物" class="picker-search" />
          </div>
          <div v-if="filteredSenders.length" class="picker-list compact-list">
            <label v-for="f in filteredSenders.slice(0, 40)" :key="f.id" class="picker-item">
              <SCheckbox :model-value="draft.sender_ids.includes(f.id)" @update:model-value="toggleSender(f.id)" />
              <span class="picker-name">{{ f.name }}</span>
              <span class="picker-id mono">{{ f.id }}</span>
            </label>
          </div>
          <div class="inline-add">
            <SInput
              v-model="manualSenderId"
              placeholder="手动输入 QQ 号"
              @keydown.enter.prevent="handleAddManualSender"
            />
            <SButton type="button" @click="handleAddManualSender">添加 QQ</SButton>
          </div>
          <div v-if="draft.sender_ids.length" class="chip-group editable-chips">
            <span v-for="uid in draft.sender_ids" :key="uid" class="target-chip mono">
              {{ uid }}
              <button type="button" class="chip-x" @click="toggleSender(uid)">×</button>
            </span>
          </div>
        </div>
      </section>

      <!-- Section 3: Selection Strategy & Candidate Replies -->
      <section class="editor-section">
        <div class="section-head">
          <h3 class="section-title">3. 候选回复与选择策略</h3>
          <SButton type="button" size="small" icon="plus" @click="addReply">添加一条回复</SButton>
        </div>

        <div class="grid-2">
          <SFormItem label="多段回复挑选策略">
            <SSelect v-model="draft.selection_mode">
              <option value="ai">AI 结合聊天语境择优</option>
              <option value="random">随机 / 加权随机</option>
              <option value="sequential">顺序轮播</option>
            </SSelect>
          </SFormItem>
          <SFormItem v-if="draft.selection_mode === 'ai'" label="AI 挑选偏好（可选）">
            <SInput v-model="draft.ai_instruction" placeholder="例如：优先幽默轻松的语气，深夜倾向关心休息" />
          </SFormItem>
        </div>

        <div class="switch-row">
          <label class="checkbox-field"><SCheckbox v-model="draft.avoid_repeat" /><span>同会话避免连续重复</span></label>
          <label class="checkbox-field"><SCheckbox v-model="draft.reply_to_message" /><span>引用触发消息</span></label>
          <label class="checkbox-field"><SCheckbox v-model="draft.at_sender" /><span>群聊中 @ 发送者</span></label>
          <label v-if="draft.selection_mode === 'ai'" class="checkbox-field">
            <SCheckbox v-model="draft.ai_allow_skip" /><span>语境明显不符时允许 AI 跳过</span>
          </label>
        </div>

        <div class="var-bar">
          <span class="row-label">插入变量</span>
          <button
            v-for="v in variables"
            :key="v.name"
            type="button"
            class="var-chip"
            :title="v.label"
            @click="insertVariable(v.name)"
          >
            {{ '{' + v.name + '}' }} · {{ v.label }}
          </button>
        </div>

        <div class="reply-editor-list">
          <div
            v-for="(item, idx) in draft.replies"
            :key="item.id || idx"
            class="reply-card"
            :class="{ active: activeReplyIndex === idx, disabled: !item.enabled, dragover: dragOverIndex === idx }"
            tabindex="-1"
            @focusin="activeReplyIndex = idx"
            @paste="onReplyPaste(idx, $event)"
            @dragover.prevent="dragOverIndex = idx"
            @dragleave="dragOverIndex = null"
            @drop.prevent="onReplyDrop(idx, $event)"
          >
            <div class="reply-card-top">
              <span class="reply-index mono">#{{ idx + 1 }}</span>
              <label class="checkbox-field"><SCheckbox v-model="item.enabled" /><span>启用</span></label>
              <span class="spacer" />
              <SButton type="button" size="small" :disabled="idx === 0" @click="moveReply(idx, -1)">上移</SButton>
              <SButton type="button" size="small" :disabled="idx === draft.replies.length - 1" @click="moveReply(idx, 1)">下移</SButton>
              <SButton type="button" size="small" variant="danger" @click="removeReply(idx)">移除</SButton>
            </div>

            <STextarea
              v-model="item.text"
              :rows="2"
              autosize
              placeholder="输入文字（留空可纯发表情包或语音），直接 Ctrl+V 可粘贴图片/表情包"
            />

            <!-- Media toolbar -->
            <div class="media-bar">
              <SButton
                type="button"
                size="small"
                icon="upload"
                :loading="!!uploadingState[`${idx}:image`]"
                @click="triggerImagePicker(idx)"
              >
                {{ item.image_id ? '更换图片/表情包' : '粘贴 / 选表情包' }}
              </SButton>
              <SButton
                type="button"
                size="small"
                icon="upload"
                :loading="!!uploadingState[`${idx}:voice`]"
                @click="triggerAudioPicker(idx)"
              >
                {{ item.voice_id ? '更换音频' : '上传音频转语音' }}
              </SButton>
              <span class="paste-tip">卡片内支持 Ctrl+V 贴图或拖入图片/音频</span>
            </div>

            <!-- Attached image / sticker preview -->
            <div v-if="item.image_id" class="attachment-box">
              <img
                v-if="mediaMap[item.image_id]?.preview_url"
                :src="mediaMap[item.image_id].preview_url"
                class="sticker-preview"
                alt="已附加图片"
              />
              <div class="attachment-info">
                <div class="attachment-title">
                  <span>{{ mediaMap[item.image_id]?.original_name || '已上传图片' }}</span>
                  <UiBadge
                    v-if="mediaMap[item.image_id]?.animated"
                    status="done"
                    label="动图"
                    :dot="false"
                  />
                  <span v-if="mediaMap[item.image_id]?.width" class="mono sub-muted">
                    {{ mediaMap[item.image_id].width }}×{{ mediaMap[item.image_id].height }}
                  </span>
                </div>
                <div class="attachment-controls">
                  <label class="checkbox-field">
                    <SCheckbox v-model="item.image_as_sticker" />
                    <span>以表情包形式发送</span>
                  </label>
                  <SButton type="button" size="small" variant="danger" @click="clearReplyImage(idx)">移除图片</SButton>
                </div>
              </div>
            </div>

            <!-- Attached audio -> QQ voice preview -->
            <div v-if="item.voice_id" class="attachment-box voice-box">
              <div class="attachment-info">
                <div class="attachment-title">
                  <UiBadge status="running" label="QQ 语音" :dot="false" />
                  <span>{{ mediaMap[item.voice_id]?.original_name || '已转换语音' }}</span>
                  <span v-if="mediaMap[item.voice_id]?.duration" class="mono sub-muted">
                    {{ formatDuration(mediaMap[item.voice_id].duration) }}
                  </span>
                  <span v-if="mediaMap[item.voice_id]?.converted_from" class="sub-muted">
                    ({{ mediaMap[item.voice_id].converted_from.toUpperCase() }} → MP3)
                  </span>
                </div>
                <div class="attachment-controls">
                  <audio
                    v-if="mediaMap[item.voice_id]?.preview_url && mediaMap[item.voice_id]?.mime !== 'audio/silk'"
                    controls
                    preload="metadata"
                    :src="mediaMap[item.voice_id].preview_url"
                    class="voice-player"
                  />
                  <span v-else-if="mediaMap[item.voice_id]?.mime === 'audio/silk'" class="sub-muted">原始 SILK 语音文件</span>
                  <SButton type="button" size="small" variant="danger" @click="clearReplyVoice(idx)">移除语音</SButton>
                </div>
              </div>
            </div>

            <div class="reply-card-meta">
              <SInput
                v-if="draft.selection_mode === 'ai'"
                v-model="item.hint"
                placeholder="适用场景提示（给 AI 参考，如：无语翻白眼 / 撒娇语音）"
                class="hint-input"
              />
              <SSelect
                v-model="item.face_id"
                :options="faceSelectOptions"
                filterable
                placeholder="附带 QQ 表情"
                class="face-select"
              />
              <div v-if="draft.selection_mode === 'random'" class="weight-box">
                <span class="row-label">权重</span>
                <SInput v-model.number="item.weight" type="number" min="1" max="100" class="weight-input" />
              </div>
            </div>
          </div>
        </div>
      </section>
    </div>

    <template #footer>
      <SButton type="button" @click="editorOpen = false">取消</SButton>
      <SButton type="button" variant="primary" icon="check" :loading="saving" @click="saveRule">保存规则</SButton>
    </template>
  </UiModal>

  <!-- Delete confirmation -->
  <UiModal :open="!!deleting" title="删除规则" @close="deleting = null">
    <p v-if="deleting">确认删除规则「<strong>{{ deleting.name }}</strong>」？</p>
    <template #footer>
      <SButton type="button" @click="deleting = null">取消</SButton>
      <SButton type="button" variant="danger" :loading="deletingBusy" @click="confirmDelete">确认删除</SButton>
    </template>
  </UiModal>
</template>

<style scoped>
.hidden-file { display: none; }
.rules-wrap { display: flex; flex-direction: column; gap: 14px; }
.toolbar { display: flex; align-items: center; gap: 10px; flex-wrap: wrap; }
.search-input { max-width: 340px; flex: 1; }
.spacer { flex: 1; }
.rule-list { display: flex; flex-direction: column; gap: 12px; }
.rule-card { display: flex; flex-direction: column; gap: 10px; }
.rule-head { display: flex; align-items: center; justify-content: space-between; gap: 12px; flex-wrap: wrap; }
.rule-head-main { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; min-width: 0; }
.rule-name { font-size: 15px; color: var(--ink); }
.rule-head-actions { display: flex; align-items: center; gap: 6px; flex-wrap: wrap; }
.kw-row { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; margin-top: 8px; }
.row-label { font-size: 12px; color: var(--muted); white-space: nowrap; }
.chip-group { display: flex; flex-wrap: wrap; gap: 6px; }
.editable-chips { margin-top: 8px; }
.kw-chip, .target-chip {
  display: inline-flex; align-items: center; gap: 5px;
  padding: 2px 8px; border-radius: 6px; font-size: 12px;
  background: var(--surface-alt); border: 1px solid var(--border); color: var(--ink);
}
.chip-x {
  border: 0; background: transparent; color: var(--muted); cursor: pointer;
  padding: 0 2px; font-size: 14px; line-height: 1;
}
.chip-x:hover { color: var(--negative); }
.meta-row {
  display: flex; flex-wrap: wrap; gap: 10px 16px;
  font-size: 12px; color: var(--muted); margin-top: 8px;
}
.meta-row strong { color: var(--ink); font-weight: 500; }
.preview-replies {
  display: flex; flex-direction: column; gap: 6px;
  margin-top: 10px; padding: 10px 12px; border-radius: 8px;
  background: var(--surface-alt); border: 1px solid var(--border);
}
.preview-line { display: flex; align-items: center; gap: 6px; font-size: 12px; color: var(--ink); flex-wrap: wrap; }
.preview-line.muted { opacity: 0.5; text-decoration: line-through; }
.mini-thumb {
  width: 28px; height: 28px; object-fit: cover; border-radius: 4px;
  border: 1px solid var(--border); background: var(--surface);
}
.idx { color: var(--muted); min-width: 18px; }
.preview-text { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; max-width: 420px; }
.mini-tag { color: var(--accent); font-size: 11px; white-space: nowrap; }
.mini-hint { color: var(--muted); font-size: 11px; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.more-hint { font-size: 11px; color: var(--muted); margin-top: 2px; }

.editor-stack { display: flex; flex-direction: column; gap: 18px; }
.error-banner {
  padding: 10px 12px; border-radius: 8px; font-size: 13px;
  background: var(--negative-soft); border: 1px solid var(--negative-border); color: var(--negative);
}
.editor-section {
  display: flex; flex-direction: column; gap: 12px;
  padding-bottom: 14px; border-bottom: 1px solid var(--border);
}
.editor-section:last-child { border-bottom: 0; padding-bottom: 0; }
.section-head { display: flex; align-items: center; justify-content: space-between; gap: 10px; }
.section-title { margin: 0; font-size: 14px; color: var(--ink); }
.grid-2 { display: grid; grid-template-columns: repeat(auto-fit, minmax(220px, 1fr)); gap: 12px; }
.grid-4 { display: grid; grid-template-columns: repeat(auto-fit, minmax(140px, 1fr)); gap: 12px; }
.inline-add { display: flex; align-items: center; gap: 8px; }
.narrow-select { width: 110px; flex: none; }
.switch-row { display: flex; flex-wrap: wrap; gap: 10px 18px; }
.warn-note { font-size: 12px; color: var(--muted); }

.picker-box {
  display: flex; flex-direction: column; gap: 10px;
  padding: 12px; border-radius: 10px;
  border: 1px solid var(--border); background: var(--surface-alt);
}
.picker-top { display: flex; align-items: center; justify-content: space-between; gap: 10px; flex-wrap: wrap; }
.picker-tabs { display: flex; gap: 6px; }
.picker-search { max-width: 240px; flex: 1; }
.picker-list {
  display: grid; grid-template-columns: repeat(auto-fill, minmax(210px, 1fr)); gap: 6px;
  max-height: 180px; overflow-y: auto; padding: 4px 2px;
}
.compact-list { max-height: 130px; }
.picker-item {
  display: flex; align-items: center; gap: 8px;
  padding: 6px 8px; border-radius: 6px; cursor: pointer;
  background: var(--surface); border: 1px solid var(--border); font-size: 12px;
}
.picker-name { flex: 1; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; color: var(--ink); }
.picker-id { font-size: 11px; color: var(--muted); }
.picker-empty { grid-column: 1 / -1; text-align: center; font-size: 12px; color: var(--muted); padding: 14px 0; }
.sub-label { font-size: 12px; color: var(--muted); font-weight: 500; }

.var-bar { display: flex; align-items: center; flex-wrap: wrap; gap: 6px; }
.var-chip {
  border: 1px solid var(--border); background: var(--surface-alt); color: var(--ink);
  border-radius: 6px; padding: 3px 8px; font-size: 11px; cursor: pointer;
}
.var-chip:hover { border-color: var(--accent); color: var(--accent); }

.reply-editor-list { display: flex; flex-direction: column; gap: 10px; }
.reply-card {
  display: flex; flex-direction: column; gap: 8px;
  padding: 12px; border-radius: 10px;
  border: 1px solid var(--border); background: var(--surface-alt);
  outline: none;
}
.reply-card.active { border-color: var(--accent); }
.reply-card.dragover { border-color: var(--accent); border-style: dashed; }
.reply-card.disabled { opacity: 0.65; }
.reply-card-top { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
.reply-index { font-weight: 600; font-size: 12px; color: var(--accent); }

.media-bar { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
.paste-tip { font-size: 11px; color: var(--muted); }

.attachment-box {
  display: flex; align-items: center; gap: 12px; flex-wrap: wrap;
  padding: 8px 10px; border-radius: 8px;
  border: 1px solid var(--border); background: var(--surface);
}
.sticker-preview {
  max-width: 96px; max-height: 96px; border-radius: 6px;
  object-fit: contain; border: 1px solid var(--border); background: var(--surface-alt);
}
.attachment-info { display: flex; flex-direction: column; gap: 6px; flex: 1; min-width: 200px; }
.attachment-title { display: flex; align-items: center; gap: 6px; flex-wrap: wrap; font-size: 12px; color: var(--ink); }
.sub-muted { font-size: 11px; color: var(--muted); }
.attachment-controls { display: flex; align-items: center; gap: 10px; flex-wrap: wrap; }
.voice-player { height: 32px; max-width: 280px; flex: 1; }

.reply-card-meta { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
.hint-input { flex: 1; min-width: 200px; }
.face-select { width: 175px; flex: none; }
.weight-box { display: flex; align-items: center; gap: 6px; }
.weight-input { width: 76px; }
</style>
