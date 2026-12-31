<script setup lang="ts">
import { computed, onMounted, ref, watch, UiBadge, usePluginHost } from "@sakubot/ui";
import RulesTab from "./RulesTab.vue";
import LogsTab from "./LogsTab.vue";
import SettingsTab from "./SettingsTab.vue";
import type { PluginStateResponse, QqDirectory } from "./types";

const host = usePluginHost();

const savedTab = sessionStorage.getItem("keyword-reply-tab");
const tab = ref(savedTab && ["rules", "logs", "settings"].includes(savedTab) ? savedTab : "rules");
watch(tab, (val) => sessionStorage.setItem("keyword-reply-tab", val));

const loading = ref(false);
const togglingGlobal = ref(false);
const state = ref<PluginStateResponse | null>(null);
const directory = ref<QqDirectory>({ live: false, warning: "", groups: [], friends: [] });
const loadingDirectory = ref(false);

const tabItems = computed(() => [
  { value: "rules", label: "规则管理", count: state.value?.rules.length ?? 0 },
  { value: "logs", label: "触发记录", count: state.value?.stats.total_logs ?? 0 },
  { value: "settings", label: "设置与试跑" },
]);

const sessionNameMap = computed(() => {
  const map: Record<string, string> = {};
  for (const g of directory.value.groups) map[g.session_id] = `${g.name} (${g.id})`;
  for (const f of directory.value.friends) map[f.session_id] = `${f.name} (${f.id})`;
  return map;
});

async function loadState() {
  loading.value = true;
  try {
    state.value = await host.api<PluginStateResponse>("state");
  } catch (err) {
    host.toast(err instanceof Error ? err.message : "加载状态失败", true);
  } finally {
    loading.value = false;
  }
}

async function loadDirectory(refresh = false) {
  loadingDirectory.value = true;
  try {
    directory.value = await host.api<QqDirectory>(refresh ? "qq-directory?refresh=1" : "qq-directory");
  } catch (err) {
    host.toast(err instanceof Error ? err.message : "加载 QQ 目录失败", true);
  } finally {
    loadingDirectory.value = false;
  }
}

async function toggleGlobal(val: boolean) {
  if (!state.value || togglingGlobal.value) return;
  togglingGlobal.value = true;
  try {
    const next = { ...state.value.settings, enabled: val };
    const res = await host.api<{ settings: PluginStateResponse["settings"] }>("settings", next);
    state.value = { ...state.value, settings: res.settings };
    host.toast(val ? "已启用关键词回复" : "已暂停关键词回复");
  } catch (err) {
    host.toast(err instanceof Error ? err.message : "切换失败", true);
  } finally {
    togglingGlobal.value = false;
  }
}

onMounted(async () => {
  await Promise.all([loadState(), loadDirectory(false)]);
});
</script>

<template>
  <div class="kr-root">
    <SCard class="kr-summary-card">
      <div class="kr-summary-bar">
        <div class="kr-summary-left">
          <div class="kr-title-row">
            <strong class="kr-title">关键词回复</strong>
            <UiBadge
              v-if="state"
              :status="state.qq.online ? 'online' : 'offline'"
              :label="state.qq.online ? 'QQ 在线' : 'QQ 未连接'"
            />
            <UiBadge
              v-if="state"
              :status="state.settings.enabled ? 'done' : 'neutral'"
              :label="state.settings.enabled ? '监听中' : '已暂停'"
              :dot="false"
            />
          </div>
          <div v-if="state" class="kr-metrics">
            <span>启用规则 <strong class="mono">{{ state.stats.enabled_rules }}/{{ state.stats.total_rules }}</strong></span>
            <span class="kr-dot">·</span>
            <span>近 24h 触发 <strong class="mono">{{ state.stats.sent_24h }}</strong></span>
            <span class="kr-dot">·</span>
            <span>AI 择优 <strong class="mono">{{ state.stats.ai_24h }}</strong></span>
            <span v-if="!state.qq.online && state.qq.reason" class="kr-warn">{{ state.qq.reason }}</span>
          </div>
        </div>
        <div class="kr-summary-right">
          <SSwitch
            v-if="state"
            :model-value="state.settings.enabled"
            :loading="togglingGlobal"
            label="总开关"
            @update:model-value="toggleGlobal"
          />
          <SButton type="button" size="small" icon="refresh" :loading="loading" @click="loadState">刷新</SButton>
        </div>
      </div>
    </SCard>

    <STabs v-model="tab" :items="tabItems" />

    <RulesTab
      v-if="tab === 'rules' && state"
      :rules="state.rules"
      :media="state.media || {}"
      :faces="state.faces"
      :variables="state.variables"
      :directory="directory"
      :loading-directory="loadingDirectory"
      :session-name-map="sessionNameMap"
      @refresh-state="loadState"
      @refresh-directory="loadDirectory(true)"
    />
    <LogsTab
      v-if="tab === 'logs' && state"
      :rules="state.rules"
      :session-name-map="sessionNameMap"
      @logs-changed="loadState"
    />
    <SettingsTab
      v-if="tab === 'settings' && state"
      :settings="state.settings"
      :rules="state.rules"
      :text-models="state.text_models"
      :directory="directory"
      @settings-saved="loadState"
    />
  </div>
</template>

<style scoped>
.kr-root {
  display: flex;
  flex-direction: column;
  gap: 14px;
}
.kr-summary-bar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
  flex-wrap: wrap;
}
.kr-summary-left {
  display: flex;
  flex-direction: column;
  gap: 6px;
  min-width: 0;
}
.kr-title-row {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}
.kr-title {
  font-size: 16px;
  color: var(--ink);
}
.kr-metrics {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
  font-size: 12px;
  color: var(--muted);
}
.kr-metrics strong {
  color: var(--ink);
}
.kr-dot {
  opacity: 0.5;
}
.kr-warn {
  color: var(--negative);
}
.kr-summary-right {
  display: flex;
  align-items: center;
  gap: 12px;
}
</style>
