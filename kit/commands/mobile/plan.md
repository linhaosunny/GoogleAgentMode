---
description: 把任务拆成 3–5 项执行台账并写入 .agent/memory/PLAN.md
argument-hint: [任务描述]
---

针对任务"$ARGUMENTS"制定移动端执行计划：

已配置角色或当前任务指定角色时，先按 **mobile-harness** 校验 `learn/update-task-plan`，通过后再写任务台账。 路由拒绝时报告原因并结束。

1. 读取 `AGENTS.md` 上下文地图与 `.agent/memory/`（存在时），确认涉及平台。
2. 拆解为 **3–5 项**可独立验证的台账条目，每项含：编号、平台、动作、验收方式。
3. 写入/更新 `.agent/memory/PLAN.md`（保留未完成旧项，追加新任务小节）。
4. 涉及改动受保护配置（`gate.config.json`、`rules/` 等）时在台账中标注"需人工评审"。
5. 输出台账全文，等待确认后再执行；后续用 /mobile:guard 在每个节点跑关。
<!-- google-agent-mode:managed -->
