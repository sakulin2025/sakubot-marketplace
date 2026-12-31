---
name: SakuBot 市场发布助手
description: 向 sakulin2025/sakubot-marketplace 投稿插件、更新同一投稿 PR、查询审核与 CI 状态。
functions:
  account: {backend: account}
  prepare: {backend: prepare, timeout: 300}
  submit: {backend: submit, timeout: 600}
  status: {backend: status, timeout: 120}
---

使用 skill_tool(skill="sbp_devtool@root.publish", func="函数名", args={...})。仅用于本市场，不自动合并。

1. 令牌仅由用户在插件设置填写。不要索取、读取、转述令牌或将它放入命令。account() 检查账号和仓库权限。
2. 确认用户要投稿的独立 Git 仓库位于当前容器内，使用绝对路径。prepare(path) 只读检查干净 HEAD、市场 main、版本和变更文件。管理员明确发布市场自有插件时传 market_owned=true。
3. 展示账号、插件完整 ID、目标、版本、提交号、文件增删改、依赖、页面模式与自定义图标状态。检查敏感文件。预检不能替代 CI。只有用户确认本次预览后才调用 submit(preview_id, confirm=true)。快照变动时重新预览。
4. 返回 PR 链接。status(number) 查看审核和 CI。修复后提交本地代码，用原路径再次 prepare，再确认并提交，复用打开的 PR。网络中断先查状态，重复提交同一预览可恢复。不要自动合并。
