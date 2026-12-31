<script setup lang="ts">
import { onMounted, ref, UiBadge, UiEmpty, UiIcon, UiModal, formatDate, usePluginHost } from "@sakubot/ui";
import { SELECTION_RESULT_LABELS, type KeywordRule, type TriggerLog } from "./types";

const props = defineProps<{
  rules: KeywordRule[];
  sessionNameMap: Record<string, string>;
}>();

const emit = defineEmits<{
  (e: "logs-changed"): void;
}>();

const host = usePluginHost();
const loading = ref(false);
const logs = ref<TriggerLog[]>([]);
const ruleFilter = ref("");
const statusFilter = ref("");
const selected = ref<TriggerLog | null>(null);
const clearOpen = ref(false);
const clearing = ref(false);

async function loadLogs() {
  loading.value = true;
  try {
    const params = new URLSearchParams({ limit: "150" });
    if (ruleFilter.value) params.set("rule_id", ruleFilter.value);
    if (statusFilter.value) params.set("status", statusFilter.value);
    const res = await host.api<{ items: TriggerLog[]; total: number }>("logs?" + params.toString());
    logs.value = res.items;
  } catch (err) {
    host.toast(err instanceof Error ? err.message : "加载记录失败", true);
  } finally {
    loading.value = false;
  }
}

async function clearLogs() {
  clearing.value = true;
  try {
    await host.api("logs/clear", {});
    logs.value = [];
    clearOpen.value = false;
    host.toast("已清空触发记录");
    emit("logs-changed");
  } catch (err) {
    host.toast(err instanceof Error ? err.message : "清空失败", true);
  } finally {
    clearing.value = false;
  }
}

function statusBadge(status: TriggerLog["status"]) {
  if (status === "sent") return { status: "done", label: "已发送" };
  if (status === "skipped") return { status: "neutral", label: "已跳过" };
  return { status: "failed", label: "发送失败" };
}

onMounted(loadLogs);
</script>

<template>
  <SCard title="近期触发记录">
    <template #actions>
      <div class="log-toolbar">
        <SSelect v-model="ruleFilter" aria-label="按规则筛选" class="filter-select" @change="loadLogs">
          <option value="">全部规则</option>
          <option v-for="r in rules" :key="r.id" :value="r.id">{{ r.name }}</option>
        </SSelect>
        <SSelect v-model="statusFilter" aria-label="按状态筛选" class="filter-select" @change="loadLogs">
          <option value="">全部状态</option>
          <option value="sent">已发送</option>
          <option value="skipped">已跳过</option>
          <option value="failed">发送失败</option>
        </SSelect>
        <SButton type="button" size="small" icon="refresh" :loading="loading" @click="loadLogs">刷新</SButton>
        <SButton v-if="logs.length" type="button" size="small" variant="danger" icon="trash" @click="clearOpen = true">清空</SButton>
      </div>
    </template>

    <div v-if="logs.length" class="table-scroll">
      <STable class="data-table">
        <thead>
          <tr>
            <th>时间</th>
            <th>规则 / 关键词</th>
            <th>会话 / 发言人</th>
            <th>挑选策略与回复</th>
            <th>状态</th>
            <th class="align-right">操作</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="row in logs" :key="row.id">
            <td class="mono nowrap">{{ formatDate(row.at) }}</td>
            <td>
              <div><strong>{{ row.rule_name }}</strong></div>
              <div class="sub-text">命中：{{ row.matched_keyword }}</div>
            </td>
            <td>
              <div>{{ sessionNameMap[row.session_id] || row.session_id }}</div>
              <div class="sub-text">{{ row.sender_name }} ({{ row.sender_id }})</div>
            </td>
            <td class="reply-col">
              <div class="mode-line">
                <UiBadge status="neutral" :label="SELECTION_RESULT_LABELS[row.selection_mode] || row.selection_mode" :dot="false" />
                <span v-if="row.reason" class="sub-text">{{ row.reason }}</span>
              </div>
              <div v-if="row.reply_text || row.image_id || row.voice_id || row.face_id" class="reply-preview">
                <img v-if="row.image_url" :src="row.image_url" class="log-thumb" alt="图片" />
                <span v-if="row.reply_text">{{ row.reply_text }}</span>
                <span v-if="row.image_id" class="face-tag">[{{ row.image_as_sticker ? '表情包' : '图片' }}]</span>
                <span v-if="row.voice_id" class="face-tag">[QQ语音]</span>
                <span v-if="row.face_id" class="face-tag">[{{ row.face_name || `#${row.face_id}` }}]</span>
              </div>
              <div v-if="row.error" class="err-text">{{ row.error }}</div>
            </td>
            <td>
              <UiBadge :status="statusBadge(row.status).status" :label="statusBadge(row.status).label" :dot="false" />
            </td>
            <td class="align-right">
              <SButton type="button" size="small" @click="selected = row">详情</SButton>
            </td>
          </tr>
        </tbody>
      </STable>
    </div>

    <UiEmpty v-else label="暂无触发记录" />
  </SCard>

  <UiModal :open="!!selected" title="触发详情" wide @close="selected = null">
    <div v-if="selected" class="detail-stack">
      <div class="detail-row"><span class="label">时间</span><span class="mono">{{ formatDate(selected.at) }}</span></div>
      <div class="detail-row"><span class="label">规则</span><span>{{ selected.rule_name }}（命中：{{ selected.matched_keyword }}）</span></div>
      <div class="detail-row"><span class="label">会话</span><span>{{ sessionNameMap[selected.session_id] || selected.session_id }}</span></div>
      <div class="detail-row"><span class="label">发言人</span><span>{{ selected.sender_name }} ({{ selected.sender_id }})</span></div>
      <div class="detail-row"><span class="label">触发原文</span><div class="box">{{ selected.trigger_text }}</div></div>
      <div class="detail-row">
        <span class="label">选择方式</span>
        <span>{{ SELECTION_RESULT_LABELS[selected.selection_mode] || selected.selection_mode }}<template v-if="selected.reason"> · {{ selected.reason }}</template></span>
      </div>
      <div v-if="selected.reply_text || selected.image_id || selected.voice_id || selected.face_id" class="detail-row">
        <span class="label">发送内容</span>
        <div class="box">
          <div v-if="selected.reply_text">
            {{ selected.reply_text }}
            <span v-if="selected.face_id" class="face-tag">[{{ selected.face_name || `#${selected.face_id}` }}]</span>
          </div>
          <div v-else-if="selected.face_id" class="face-tag">[{{ selected.face_name || `#${selected.face_id}` }}]</div>
          <img v-if="selected.image_url" :src="selected.image_url" class="detail-img" alt="已发图片" />
          <audio v-if="selected.voice_url" controls preload="metadata" :src="selected.voice_url" class="detail-audio" />
        </div>
      </div>
      <div v-if="selected.error" class="detail-row"><span class="label">错误</span><span class="err-text">{{ selected.error }}</span></div>
    </div>
    <template #footer>
      <SButton type="button" @click="selected = null">关闭</SButton>
    </template>
  </UiModal>

  <UiModal :open="clearOpen" title="清空记录" @close="clearOpen = false">
    <p>确认清空全部触发记录？</p>
    <template #footer>
      <SButton type="button" @click="clearOpen = false">取消</SButton>
      <SButton type="button" variant="danger" :loading="clearing" @click="clearLogs">确认清空</SButton>
    </template>
  </UiModal>
</template>

<style scoped>
.log-toolbar { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
.filter-select { width: 150px; }
.nowrap { white-space: nowrap; }
.sub-text { font-size: 12px; color: var(--muted); }
.reply-col { max-width: 380px; }
.mode-line { display: flex; align-items: center; gap: 6px; flex-wrap: wrap; margin-bottom: 4px; }
.reply-preview { display: flex; align-items: center; gap: 6px; flex-wrap: wrap; font-size: 13px; color: var(--ink); word-break: break-word; }
.log-thumb { width: 28px; height: 28px; object-fit: cover; border-radius: 4px; border: 1px solid var(--border); }
.detail-img { display: block; max-width: 180px; max-height: 180px; margin-top: 8px; border-radius: 6px; border: 1px solid var(--border); }
.detail-audio { display: block; width: 100%; max-width: 300px; height: 34px; margin-top: 8px; }
.face-tag { color: var(--accent); margin-left: 4px; font-size: 12px; }
.err-text { font-size: 12px; color: var(--negative); }
.detail-stack { display: flex; flex-direction: column; gap: 10px; }
.detail-row { display: flex; flex-direction: column; gap: 4px; font-size: 13px; }
.label { font-size: 12px; color: var(--muted); }
.box {
  padding: 10px 12px; border-radius: 8px;
  border: 1px solid var(--border); background: var(--surface-alt); white-space: pre-wrap;
}
</style>
