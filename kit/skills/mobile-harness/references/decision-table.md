# 路由速查：用户说 X → 调用 Y

| # | 用户说 / 场景 | 调用 |
|---|---------------|------|
| 1 | "开始这个移动项目 / 接手这个任务" | 本技能接收 → 第一步转 `mobile-context`（建/读 AGENTS.md） |
| 2 | "这个项目什么结构 / 入口在哪 / 怎么跑起来" | `mobile-context`（读地图）；地图没有 → `mobile-platforms` 对应平台第②节 |
| 3 | "这是 iOS / Android / 鸿蒙 / H5 项目吗" | `mobile-platforms`（识别信号表判平台） |
| 4 | "打包 / 构建 / 测试 / lint 命令是什么" | `mobile-platforms` 第③节对照；**最终以 mobile-guard `gate list` 为准** |
| 5 | "装到模拟器/设备上跑一下 / 截个图" | 宿主技能优先：`ios-dev` / `android-dev` / `harmonyos-emulator-dev` / `web-gui-tester`；均不可用才用 `mobile-platforms` 第④节命令行兜底 |
| 6 | "帮我改这个 bug / 加个小功能" | `mobile-context` 读地图 → PLAN 台账立项 → 实现 → `mobile-guard` commit 档 |
| 7 | "改完了，可以提交吗" | `mobile-guard` commit 档通过后提交；提交前有推送要求则再跑 push 档 |
| 8 | "发布 / 推送前帮我检查" | `mobile-guard` push 档 |
| 9 | "这次改动比较大 / 核心逻辑，帮我审一下" | `mobile-review` |
| 10 | "我改了技能 / AGENTS.md / 关卡" | `mobile-score`（技能自检） |
| 11 | "这个问题上次也遇到过" | 硬规则 5：先在 mobile-guard 加关卡固化复现，再改 |
| 12 | "关卡又红了" | 硬规则 1+2：读原始日志 → 修根因 → 重跑（≤3 次），超限停下报告 |
| 13 | "帮我做个完整新功能" | PLAN 台账拆 3–5 项 → 逐项实现并过 commit 档 → 全绿后 push 档 |
| 14 | "项目跑不起来 / 环境有问题" | `mobile-platforms` 对应平台第②③④节排查（SDK 路径、依赖锁、模拟器前提） |
| 15 | "上次做到哪了" | `mobile-context`：读 AGENTS.md + `.agent/memory/PLAN.md` 的"进行中"项 |
| 16 | "这个决定当时为什么这么定" | `mobile-context`：读 `.agent/memory/DECISIONS.md` |
