---
name: rules
description: 查询、开关和测试 QQ 关键词自动回复插件的触发规则。
functions:
  keyword_rule_list:
    backend: keyword_rule_list
    label: 查看关键词回复规则
  keyword_rule_toggle:
    backend: keyword_rule_toggle
    label: 切换关键词规则状态
  keyword_rule_test:
    backend: keyword_rule_test
    label: 试跑关键词回复规则
---

# QQ 关键词自动回复（rules）

当用户询问已配置的关键词自动回复规则、需要临时开关某条规则，或希望模拟测试一条消息是否会命中关键词时，调用本技能的以下函数：

- `keyword_rule_list(enabled_only=false)`：列出规则 ID、名称、关键词、目标范围与选择策略。
- `keyword_rule_toggle(rule_id, enabled)`：按规则 ID 启用或停用指定规则。
- `keyword_rule_test(session_id, text, use_ai=false)`：在不发送真实消息的情况下模拟匹配结果（含主会话跳过提示）。

详细规则编辑（添加候选话术、选择 QQ 群/好友、贴图表情包、上传音频转 QQ 语音、配置 AI 挑选提示与冷却时间等）在 SakuBot 侧边栏「关键词回复」页面完成。
