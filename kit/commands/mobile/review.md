---
description: 独立审查：code diff / visual 截图 / PR 拆分
argument-hint: [code|visual|pr] [参数]
---

按 `$ARGUMENTS` 指定模式执行 **mobile-review** 独立审查（缺省 `code`）：

已配置角色或当前任务指定角色时，先按 **mobile-harness** 路由。独立的 `code` 审查者使用 `development-review/dispatch-independent-review` 和 **mobile-review** 的 `external-role` 入口。视觉走查用 `qa-execution/run-visual-qa`，PR 拆分建议用 `development-review/review-findings`。对应动作获准后输出证据或发现。 路由拒绝时报告原因并结束。 角色模式按接手阶段结束，以下步骤用于通用模式。

1. `code`：委派 **mobile-reviewer** 子Agent 以全新上下文评审当前 diff，按 P0/P1/P2 输出可操作发现；审查者只读，不改动文件。
2. `visual`：先由你准备截图目录，再委派 **mobile-visual-qa** 子Agent 逐张按 checklist 评审，区分"确定 bug"与"需人确认"。
3. `pr`：运行 mobile-review 的 PR 拆分脚本，按平台/模块给出拆分建议与提交顺序。
4. 汇总报告后附"建议的下一步"（修复 → /mobile:guard 验证 → /mobile:score 评估）。
<!-- google-agent-mode:managed -->
