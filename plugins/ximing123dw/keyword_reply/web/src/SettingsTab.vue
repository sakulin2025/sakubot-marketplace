<script setup lang="ts">
import { computed, reactive, ref, watch, UiBadge, usePluginHost } from "@sakubot/ui";
import {
  SELECTION_RESULT_LABELS,
  type KeywordRule,
  type ModelOption,
  type PluginSettings,
  type QqDirectory,
  type SimulateResponse,
} from "./types";

const props = defineProps<{
  settings: PluginSettings;
  rules: KeywordRule[];
  textModels: ModelOption[];
  directory: QqDirectory;
}>();

const emit = defineEmits<{
  (e: "settings-saved"): void;
}>();

const host = usePluginHost();
const saving = ref(false);
const draft = reactive<PluginSettings>({ ...props.settings });

watch(
  () => props.settings,
  (val) => Object.assign(draft, val),
  { deep: true },
);

const dirty = computed(() => JSON.stringify(draft) !== JSON.stringify(props.settings));

const modelOptions = computed(() => [
  { value: "", label: "使用 SakuBot 默认文本模型（或 Agent 管理指定）" },
  ...props.textModels.map((m) => ({ value: m.id, label: m.name })),
]);

async function saveSettings() {
  if (saving.value || !dirty.value) return;
  saving.value = true;
  try {
    await host.api("settings", { ...draft });
    host.toast("设置已保存");
    emit("settings-saved");
  } catch (err) {
    host.toast(err instanceof Error ? err.message : "保存失败", true);
  } finally {
    saving.value = false;
  }
}

// --- Dry-run Simulator ---
const sim = reactive({
  session_id: props.directory.groups[0]?.session_id || props.directory.friends[0]?.session_id || "Group:100001",
  sender_id: "10001",
  sender_name: "小明",
  text: "",
  mentions_self: false,
  is_owner: false,
  rule_id: "",
  use_ai: true,
});

const simRunning = ref(false);
const simResult = ref<SimulateResponse | null>(null);
const simError = ref("");

const sessionSelectOptions = computed(() => {
  const opts: { value: string; label: string; group?: string }[] = [];
  for (const g of props.directory.groups) {
    opts.push({ value: g.session_id, label: `${g.name} (${g.id})`, group: "QQ 群聊" });
  }
  for (const f of props.directory.friends) {
    opts.push({ value: f.session_id, label: `${f.name} (${f.id})`, group: "QQ 私聊" });
  }
  return opts;
});

function pickDirectorySession(val: string) {
  if (val) sim.session_id = val;
}

async function runSimulation() {
  if (simRunning.value) return;
  simError.value = "";
  simResult.value = null;
  simRunning.value = true;
  try {
    simResult.value = await host.api<SimulateResponse>("test", { ...sim });
  } catch (err) {
    simError.value = err instanceof Error ? err.message : "试跑失败";
  } finally {
    simRunning.value = false;
  }
}
</script>

<template>
  <div class="settings-stack">
    <SCard title="全局与 AI 择优设置">
      <div class="form-grid">
        <SFormItem label="AI 择优模型">
          <SSelect v-model="draft.ai_model_id" :options="modelOptions" filterable />
        </SFormItem>
        <SFormItem label="AI 参考近期消息条数">
          <SInput v-model.number="draft.ai_context_messages" type="number" min="0" max="30" />
        </SFormItem>
        <SFormItem label="AI 选择超时 (秒)">
          <SInput v-model.number="draft.ai_timeout_seconds" type="number" min="5" max="120" />
        </SFormItem>
        <SFormItem label="保留触发记录上限">
          <SInput v-model.number="draft.max_logs" type="number" min="20" max="1000" />
        </SFormItem>
      </div>

      <div class="switch-row">
        <label class="checkbox-field"><SCheckbox v-model="draft.enabled" /><span>启用关键词回复监听</span></label>
        <label class="checkbox-field"><SCheckbox v-model="draft.ai_fallback_to_random" /><span>AI 超时或失败时回退随机发送</span></label>
        <label class="checkbox-field"><SCheckbox v-model="draft.allow_multi_rule_match" /><span>单条消息允许同时触发多条规则</span></label>
      </div>

      <div class="card-footer">
        <SButton
          type="button"
          icon="check"
          :variant="dirty ? 'primary' : 'default'"
          :disabled="!dirty"
          :loading="saving"
          @click="saveSettings"
        >
          保存设置
        </SButton>
      </div>
    </SCard>

    <SCard title="模拟试跑（不发真实 QQ 消息）">
      <div class="form-grid">
        <SFormItem v-if="sessionSelectOptions.length" label="快速选择会话">
          <SSelect
            :model-value="sim.session_id"
            :options="sessionSelectOptions"
            filterable
            placeholder="从群/好友列表选择"
            @update:model-value="pickDirectorySession"
          />
        </SFormItem>
        <SFormItem label="目标会话 ID" required>
          <SInput v-model="sim.session_id" placeholder="Group:群号 或 Private:QQ号" />
        </SFormItem>
        <SFormItem label="指定规则（可选）">
          <SSelect v-model="sim.rule_id">
            <option value="">按全部已启用规则匹配</option>
            <option v-for="r in rules" :key="r.id" :value="r.id">{{ r.name }}</option>
          </SSelect>
        </SFormItem>
        <SFormItem label="模拟发言人昵称">
          <SInput v-model="sim.sender_name" />
        </SFormItem>
        <SFormItem label="模拟发言人 QQ">
          <SInput v-model="sim.sender_id" />
        </SFormItem>
      </div>

      <SFormItem label="模拟发言内容" required class="sim-msg-field">
        <SInput
          v-model="sim.text"
          placeholder="输入一条模拟聊天消息，例如：太困了晚安"
          @keydown.enter.prevent="runSimulation"
        />
      </SFormItem>

      <div class="switch-row">
        <label class="checkbox-field"><SCheckbox v-model="sim.use_ai" /><span>调用真实 AI 语境择优</span></label>
        <label class="checkbox-field"><SCheckbox v-model="sim.mentions_self" /><span>模拟 @ 了机器人</span></label>
        <label class="checkbox-field"><SCheckbox v-model="sim.is_owner" /><span>模拟主人身份</span></label>
      </div>

      <div class="card-footer">
        <SButton type="button" variant="primary" icon="play" :loading="simRunning" @click="runSimulation">开始试跑</SButton>
      </div>

      <div v-if="simError" class="sim-error">{{ simError }}</div>

      <div v-if="simResult" class="sim-result">
        <div class="sim-head">
          <UiBadge :status="simResult.matched ? 'done' : 'neutral'" :label="simResult.matched ? '命中规则' : '未命中任何规则'" :dot="false" />
          <span class="mono sub-text">{{ simResult.session_id }}</span>
          <UiBadge v-if="simResult.is_main_session" status="warning" label="QQ 主会话" :dot="false" />
        </div>

        <div v-if="simResult.skipped_hints?.length" class="sim-hints">
          <div v-for="(hint, i) in simResult.skipped_hints" :key="i" class="sim-hint-item">{{ hint }}</div>
        </div>

        <div v-for="m in simResult.matches" :key="m.rule_id" class="sim-match-card">
          <div class="sim-match-top">
            <strong>{{ m.rule_name }}</strong>
            <UiBadge status="neutral" :label="`命中：${m.matched_keyword}`" :dot="false" />
            <UiBadge
              :status="m.selection_mode === 'ai' ? 'running' : 'neutral'"
              :label="SELECTION_RESULT_LABELS[m.selection_mode] || m.selection_mode"
              :dot="false"
            />
          </div>
          <div v-if="m.reason" class="sub-text">选择理由：{{ m.reason }}</div>
          <div class="sim-bubble">
            <div class="sim-bubble-line">
              <span v-if="m.reply_to_message" class="tag">[引用原消息]</span>
              <span v-if="m.at_sender" class="tag">@{{ sim.sender_name }}</span>
              <span v-if="m.reply_text">{{ m.reply_text }}</span>
              <span v-else-if="!m.image_id && !m.voice_id && !m.face_id">（本条已跳过，不发送）</span>
              <span v-if="m.face_id" class="tag">[{{ m.face_name || `#${m.face_id}` }}]</span>
              <span v-if="m.image_id" class="tag">[{{ m.image_as_sticker ? '表情包' : '图片' }}]</span>
              <span v-if="m.voice_id" class="tag">[QQ语音]</span>
            </div>
            <img v-if="m.image_url" :src="m.image_url" class="sim-img" alt="试跑图片预览" />
            <audio v-if="m.voice_url" controls preload="metadata" :src="m.voice_url" class="sim-audio" />
          </div>
        </div>
      </div>
    </SCard>
  </div>
</template>

<style scoped>
.settings-stack { display: flex; flex-direction: column; gap: 16px; }
.form-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(220px, 1fr)); gap: 12px; }
.sim-msg-field { margin-top: 12px; }
.switch-row { display: flex; flex-wrap: wrap; gap: 10px 18px; margin-top: 12px; }
.card-footer { display: flex; justify-content: flex-end; margin-top: 14px; }
.sim-error {
  margin-top: 12px; padding: 10px 12px; border-radius: 8px; font-size: 13px;
  background: var(--negative-soft); border: 1px solid var(--negative-border); color: var(--negative);
}
.sim-result { display: flex; flex-direction: column; gap: 10px; margin-top: 14px; padding-top: 14px; border-top: 1px solid var(--border); }
.sim-head { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
.sim-hints { display: flex; flex-direction: column; gap: 4px; }
.sim-hint-item {
  padding: 8px 10px; border-radius: 8px; font-size: 12px;
  background: var(--surface-alt); border: 1px solid var(--border); color: var(--muted);
}
.sub-text { font-size: 12px; color: var(--muted); }
.sim-match-card {
  display: flex; flex-direction: column; gap: 6px;
  padding: 12px; border-radius: 10px;
  border: 1px solid var(--border); background: var(--surface-alt);
}
.sim-match-top { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
.sim-bubble {
  display: flex; flex-direction: column; gap: 8px;
  padding: 10px 12px; border-radius: 8px;
  background: var(--surface); border: 1px solid var(--border);
  font-size: 13px; color: var(--ink); white-space: pre-wrap;
}
.sim-bubble-line { display: flex; flex-wrap: wrap; align-items: center; gap: 4px; }
.sim-img { max-width: 160px; max-height: 160px; border-radius: 6px; border: 1px solid var(--border); object-fit: contain; }
.sim-audio { width: 100%; max-width: 300px; height: 34px; }
.tag { color: var(--accent); margin-right: 4px; font-size: 12px; }
</style>
