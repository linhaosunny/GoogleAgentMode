---
name: mobile-context
description: 移动项目（iOS / Android / HarmonyOS / H5）的 L1 上下文管理：一键生成 AGENTS.md 上下文地图与 .agent/memory 任务台账（PLAN/DECISIONS/BUGS），把"改前读什么、改后跑什么"固化到磁盘做跨轮持久记忆。当进入一个移动项目开工、需要恢复上次任务上下文、或要维护任务台账与决策记录时使用。
---

# 上下文地图与磁盘记忆（L1）

目标：进入项目第一步就建好"简洁上下文地图 + 磁盘记忆"，让任何一轮 agent 都能在 1 分钟内知道去哪找什么、改完跑什么、上次做到哪。

## 角色任务

项目配置了角色或本轮明确指定角色时，先通过 `mobile-harness` 校验 `learn` 阶段。读取已有地图用 `read-context` 和 `read-memory`。建立地图、记忆目录或修改地图前校验 `init-context`，维护共享台账前校验 `update-task-plan`。开发和 QA 角色缺少共享上下文时，请开发经理补齐，并在 Multica Issue 记录本轮进度和证据。

以下初始化和台账规则适用于通用任务。角色任务按上面的动作判定执行。

## 进项目第一步

1. 项目根目录**没有** `AGENTS.md` → 跑初始化，然后**读关键文件把 `## 待人工补充` 填实**（这是硬要求，模板兜底值不算完成）：

   ```bash
   python3 <本技能目录>/scripts/gam_ctx.py init [--project <项目根>] [--force]
   ```

   平台识别优先调用 mobile-guard 的 `gate detect --project <项目根> --json`（gate 是 bash 包装脚本，本脚本会自动选择直接执行或交 bash 解释），gate 不存在或失败时自动回退内置信号识别；gate 路径默认取同级 mobile-guard 技能，可用环境变量 `GAM_GATE` 覆盖（安装器/钩子注入用）。

2. **已有** `AGENTS.md` → 先完整读它（它指路，不要跳过直接翻仓库）。
3. 想核对地图与记忆是否齐全合规：

   ```bash
   python3 <本技能目录>/scripts/gam_ctx.py check [--project <项目根>]
   ```

## 任务中的台账维护（.agent/memory/）

- **PLAN.md（任务台账）**：任务开始/推进时维护；同时只挂 3–5 项，每项必须有一句**可验证**的完成判据（如"`testDebugUnitTest` 全绿"）；每完成一项就把状态改为"已完成"并补下一项，不要攒到最后一起改。
- **DECISIONS.md（决策记录）**：凡有取舍的决定（选型、方案、范围）当场记一条：背景/决定/理由/影响；倒序追加，不改旧条目。
- **BUGS.md（只记不修）**：已确认存在但本次不修的风险与假设，写现象/复现路径/影响；不写修复方案。修了的 bug 不进这里，进 DECISIONS 或直接删假设。

## 地图（AGENTS.md）何时更新

- **更新**：目录结构变化、构建/测试/lint 命令变化、关键文件增删时——只改对应小节。
- **不要**每轮重写全文；不要把代码细节、长文档抄进地图（地图是"指路不写手册"）。
- 更新后跑一次 `check` 确认不超 150 行、无残留占位符。

## 退出码约定（gam_ctx.py）

| 退出码 | 含义 |
|--------|------|
| 0 | init 成功 / check 齐全 |
| 1 | check 发现问题（缺失/超行/残留占位符） |
| 2 | 项目目录不存在等参数错误 |
| 3 | init：AGENTS.md 已存在且未加 `--force`（未做任何修改） |

## 与其他技能的关系

- 平台层面的"去哪找/命令/坑"：`mobile-platforms`（地图只留指针）。
- 改完代码后的关卡：`mobile-guard`，以 `gate list` 输出为准（地图"构建/测试/lint"节已标注）。
- 总入口路由：`mobile-harness`。
