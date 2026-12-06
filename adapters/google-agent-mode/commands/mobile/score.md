---
description: 用 mobile-score 评估套件给当前改动/项目打分
argument-hint: [套件]
---

执行 **mobile-score** 评估（套件参数：`$ARGUMENTS`，缺省为全部适用套件）：

已配置角色或当前任务指定角色时，先按 **mobile-harness** 查询 `score` 阶段动作。开发经理校验 `request-score` 后指派测试经理，随后用 `record-improvements` 记录对比结论。测试经理校验 `run-skill-eval` 后按 **mobile-score** 的版本对比步骤执行，并通过 `judge-eval-results` 回报原 Issue。角色模式以 Issue 承接评估和证据。

以下步骤适用于通用模式。

1. 读取 `.agent/memory/PLAN.md` 与最近一次 guard/报告记录，确定评估对象与平台。
2. 调用 **mobile-score** 技能的对应套件逐项评估，给出维度分与总分。
3. 每个失分点注明：证据（文件/日志位置）、所属层级（Learn/Guard/Review/Score）、建议动作。
4. 把评估结果追加到 `.agent/memory/PLAN.md` 的对应任务小节，便于跨会话追踪。
<!-- google-agent-mode:managed -->
