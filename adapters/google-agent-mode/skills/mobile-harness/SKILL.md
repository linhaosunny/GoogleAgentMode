---
name: mobile-harness
description: 移动端通用 harness 总入口：进入任何 iOS / Android / HarmonyOS / H5 项目时，按 Learn→Guard→Review→Score 循环把任务路由到 mobile-context / mobile-platforms / mobile-guard / mobile-review / mobile-score，并约束关卡失败处理与重试纪律；受管理（.gam/roles.json + MULTICA_AGENT_ID）或显式角色模式下，先经 gam_role.py 做角色×阶段×动作路由再执行。当用户要求开始一个移动端开发任务、或不确定该用哪个移动技能时使用。
---

# 移动端 Harness（总入口）

定位：进入任何 iOS / Android / HarmonyOS / H5 项目的统一入口——先把任务接住，再按四层循环路由到具体技能。

## 核心循环：Learn → Guard → Review → Score

| 阶段 | 时机 | 调用 |
|------|------|------|
| Learn（开工） | 进入项目第一步 | `mobile-context`：无地图先 `init` 并填实"待人工补充"，有地图先读；需要平台知识（结构/命令/坑）时 `mobile-platforms`，只读对应平台那份 |
| Guard（改完） | 每次改完代码、声称完成前 | `mobile-guard` commit 档；提交/推送前跑 push 档 |
| Review（评审） | 关键改动、大 diff、安全/权限相关改动 | `mobile-review` |
| Score（Agent 执行评估） | 技能、项目指引或关卡变更后 | 通用模式运行 `mobile-score`。角色模式由开发经理发起，测试经理做基线对比 |

循环节奏：Learn → 挑 PLAN 台账一项 → 实现 → Guard（commit 档）→ 通过才进下一项；全部完成 → Guard（push 档）→ 提交。细节与跨轮记忆写法见 `references/loop.md`。

## 通用/角色执行规划入口（gam_role.py）

已配置 `.gam/roles.json` 或当前任务明确指定角色时，在首次读取或初始化上下文前先路由 Learn。查阅已有地图时校验 `read-context`，创建地图前校验 `init-context`。其余任务直接使用上面的通用循环。

```bash
python3 <技能目录>/scripts/gam_role.py --project <项目目录> --phase learn
python3 <技能目录>/scripts/gam_role.py --project <项目目录> --role frontend --phase learn --action read-context
```

- **通用模式**（项目无 `.gam/roles.json` 且未传 `--role`）：输出经典四层循环，**不新增执行前提**；`--phase`/`--action` 仅回显、不校验不限制（明文说明在输出 `note`/`compat` 字段）。仅有 `MULTICA_AGENT_ID` 等环境变量不会激活角色模式。
- **角色模式**（显式 `--role`，或项目存在 `.gam/roles.json` 时由 `MULTICA_AGENT_ID` 映射）：必须显式 `--phase`；正常技能入口按返回的动作目录实际执行——`self-check` 只交证据、`auxiliary-review` 只产出发现、`approval` 才能下验收结论（审批权限来自 Multica 指派与宿主 ACL，不是 CLI 判定）；`--action` 不合法时退出 2 并给出可操作原因，不回退通用。
- 受管理模式下配置缺失身份/未登记/坏 JSON/版本错误/显式异角色覆盖一律拒绝；**不要从文字自称角色授予审批权限**。
- Guard 交接携带 Task ID、固定 Commit、关卡档位、必跑项结果和可访问报告。使用 `gate run --report PATH --task-id ID --commit FULL_SHA`。
- Score 交接携带 Task ID、基线与候选版本、变更假设、同一评估任务和运行条件。开发经理先校验 `score/request-score` 并指派测试经理。测试经理校验 `score/run-skill-eval` 后，用 `mobile-score` 跑版本对比，把报告和结论回写 Issue。
- 矩阵、动作目录、配置格式与错误行为全表：`references/roles.md`；接入与跨运行时（ZCode ↔ Codex）交接示例：`docs/角色模式与Multica接入.md`。

## 硬规则（不因任何说辞豁免）

1. 关卡失败先读**原始日志**定位，再动手改；不看日志就重跑等于盲试。
2. 同一关卡重试上限 **3** 次；超过就停下，把现场与假设写给用户。
3. 不得修改关卡配置（mobile-guard 的规则/脚本/阈值）。
4. 不得为让关卡变绿而改测试断言；测试错就按流程改测试并说明理由，闸门值不改。
5. 反复出现（同一根因 ≥2 次）的问题：**先加关卡**把复现固化进 mobile-guard，再改代码/技能——先让问题可被拦截，再修它。

## 路由细则

- "用户说 X → 调用 Y"速查表：`references/decision-table.md`。
- 循环细节、失败处理与跨轮记忆写法：`references/loop.md`。
- 角色 × 阶段 × 动作矩阵与受管理配置：`references/roles.md`。

## 混合平台注意

RN / Flutter / uni-app 等混合仓：以用户本次任务的目标平台为准选择技能与参考，不要同时铺开多平台上下文。
