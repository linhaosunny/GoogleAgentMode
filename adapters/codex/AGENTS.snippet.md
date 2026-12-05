<!-- google-agent-mode:start -->
<!-- google-agent-mode v0.1.0（本片段由安装器幂等维护，勿手工改标记之间的内容） -->
# Google Agent Mode（移动端 harness）

- 移动任务先读项目根 `AGENTS.md` 上下文地图与 `.agent/memory/`（PLAN/DECISIONS/BUGS）再动手；缺失时先运行 mobile-context 的 `gam_ctx.py init`。
- 平台覆盖 iOS / Android / HarmonyOS / H5，细节查 mobile-platforms 技能。
- 任何代码改动前后必须跑 mobile-guard 关卡：改动前 `gate run --level fast`，提交前 `commit`，推送前 `push`；FAIL 日志原文贴给用户。装了钩子时 PreToolUse 与 Stop 会自动把关；没装钩子时这一条靠你自觉执行。
- 审查用 mobile-review（code/visual/pr），评估用 mobile-score；审查者必须独立上下文、只读。Codex 只在你明确要求时才派生子Agent：需要独立审查或裁决时，用 `spawn_agent` 点名派生 `mobile-reviewer`、`mobile-visual-qa` 或 `mobile-judge`（定义在 `~/.codex/agents/*.toml`，只读沙箱）。
- `gate.config.json`、`rules/`、钩子脚本为受保护文件：Agent 不得修改，需人工评审后 `gate protect init`。
- 技能安装根：用户级 `~/.agents/skills/`（与 ZCode 共用），项目级 `<仓库>/.agents/skills/`；用 `$mobile-<名>` 显式调用。`~/.codex/prompts/` 里的提示词属于官方已弃用的机制，入口以技能为准。
<!-- google-agent-mode:end -->
