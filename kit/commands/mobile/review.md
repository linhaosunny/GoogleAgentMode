---
description: 独立审查：code diff / visual 截图 / PR 拆分
argument-hint: [code|visual|pr] [参数]
---

按 `$ARGUMENTS` 指定模式执行 **mobile-review** 独立审查（缺省 `code`）：

1. `code`：委派 **mobile-reviewer** 子Agent 以全新上下文评审当前 diff，按 P0/P1/P2 输出可操作发现；审查者只读，不改动文件。
2. `visual`：先由你准备截图目录，再委派 **mobile-visual-qa** 子Agent 逐张按 checklist 评审，区分"确定 bug"与"需人确认"。
3. `pr`：运行 mobile-review 的 PR 拆分脚本，按平台/模块给出拆分建议与提交顺序。
4. 汇总报告后附"建议的下一步"（修复 → /mobile:guard 验证 → /mobile:score 评估）。
<!-- google-agent-mode:managed -->
