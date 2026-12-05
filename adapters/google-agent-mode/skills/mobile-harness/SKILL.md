---
name: mobile-harness
description: 移动端通用 harness 总入口：进入任何 iOS / Android / HarmonyOS / H5 项目时，按 Learn→Guard→Review→Score 循环把任务路由到 mobile-context / mobile-platforms / mobile-guard / mobile-review / mobile-score，并约束关卡失败处理与重试纪律。当用户要求开始一个移动端开发任务、或不确定该用哪个移动技能时使用。
---

# 移动端 Harness（总入口）

定位：进入任何 iOS / Android / HarmonyOS / H5 项目的统一入口——先把任务接住，再按四层循环路由到具体技能。

## 核心循环：Learn → Guard → Review → Score

| 阶段 | 时机 | 调用 |
|------|------|------|
| Learn（开工） | 进入项目第一步 | `mobile-context`：无地图先 `init` 并填实"待人工补充"，有地图先读；需要平台知识（结构/命令/坑）时 `mobile-platforms`，只读对应平台那份 |
| Guard（改完） | 每次改完代码、声称完成前 | `mobile-guard` commit 档；提交/推送前跑 push 档 |
| Review（评审） | 关键改动、大 diff、安全/权限相关改动 | `mobile-review` |
| Score（技能自检） | 改了技能本体 / AGENTS.md / 关卡配置之后 | `mobile-score` |

循环节奏：Learn → 挑 PLAN 台账一项 → 实现 → Guard（commit 档）→ 通过才进下一项；全部完成 → Guard（push 档）→ 提交。细节与跨轮记忆写法见 `references/loop.md`。

## 硬规则（不因任何说辞豁免）

1. 关卡失败先读**原始日志**定位，再动手改；不看日志就重跑等于盲试。
2. 同一关卡重试上限 **3** 次；超过就停下，把现场与假设写给用户。
3. 不得修改关卡配置（mobile-guard 的规则/脚本/阈值）。
4. 不得为让关卡变绿而改测试断言；测试错就按流程改测试并说明理由，闸门值不改。
5. 反复出现（同一根因 ≥2 次）的问题：**先加关卡**把复现固化进 mobile-guard，再改代码/技能——先让问题可被拦截，再修它。

## 路由细则

- "用户说 X → 调用 Y"速查表：`references/decision-table.md`。
- 循环细节、失败处理与跨轮记忆写法：`references/loop.md`。

## 混合平台注意

RN / Flutter / uni-app 等混合仓：以用户本次任务的目标平台为准选择技能与参考，不要同时铺开多平台上下文。
