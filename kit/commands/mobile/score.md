---
description: 用 mobile-score 评估套件给当前改动/项目打分
argument-hint: [套件]
---

执行 **mobile-score** 评估（套件参数：`$ARGUMENTS`，缺省为全部适用套件）：

1. 读取 `.agent/memory/PLAN.md` 与最近一次 guard/报告记录，确定评估对象与平台。
2. 调用 **mobile-score** 技能的对应套件逐项评估，给出维度分与总分。
3. 每个失分点注明：证据（文件/日志位置）、所属层级（Learn/Guard/Review/Score）、建议动作。
4. 把评估结果追加到 `.agent/memory/PLAN.md` 的对应任务小节，便于跨会话追踪。
<!-- google-agent-mode:managed -->
