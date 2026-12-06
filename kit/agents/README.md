# kit/agents — L3 审查层子 Agent

Google 四层 Agent 架构的 L3 Review 资产：**生成与评判拆开**，审查由全新无偏上下文的独立 Agent 执行。配套技能见 `kit/skills/mobile-review/`。

Multica 的角色分工由项目中的角色映射和 Issue 指派决定。开发经理发起 Score，测试经理运行确定性评分并解释对比结果。`mobile-judge` 用于需要语义判定的 facts。 [角色分工](../skills/mobile-harness/references/roles.md)

## 文件一览

| 文件 | 用途 |
|---|---|
| `zcode/mobile-reviewer.md` | ZCode 子 Agent 定义：移动端代码独立审查者。只读评审 diff，按 `[P0\|P1\|P2] 标题 — path:line` 输出可操作发现；mobile-review 的 code 模式委派它。 |
| `zcode/mobile-visual-qa.md` | ZCode 子 Agent 定义：能读图的视觉 QA 审查者。逐张截图对照 checklist 描述所见、给出可疑区域坐标，区分"确定是 bug"与"需人确认"；mobile-review 的 visual 模式委派它。 |
| `zcode/mobile-judge.md` | ZCode 子 Agent 定义：移动端 L4 语义裁判。以 strict editor and fact-checker 人设对轨迹 facts 做二值裁决，只输出 `status∈{pass,fail}` 单条 JSON；mobile-score 判不了的语义类事实委派它。安装位置 `~/.zcode/agents/mobile-judge.md`；tools 仅 Read。 |

Prompt pack（与上面子 Agent 正文一致、无 frontmatter 的 harness 无关版本）随 mobile-review 技能分发，位于技能目录的 `references/prompts/` 下：

- `kit/skills/mobile-review/references/prompts/reviewer.md` — 代码审查者系统提示
- `kit/skills/mobile-review/references/prompts/visual-qa.md` — 视觉 QA 审查者系统提示（要求模型能读图）

## 在 ZCode 中安装

把子 Agent 文件复制到用户级目录：

```
mkdir -p ~/.zcode/agents
cp kit/agents/zcode/mobile-reviewer.md ~/.zcode/agents/mobile-reviewer.md
cp kit/agents/zcode/mobile-visual-qa.md ~/.zcode/agents/mobile-visual-qa.md
```

安装后即可在 Agent 工具里用 `subagent_type: mobile-reviewer` / `mobile-visual-qa` 委派。子 Agent 定义不写 `model` / `thoughtLevel`，走 ZCode 默认。

## 在 Codex 中使用

Codex 的自定义子Agent是 TOML 文件（官方口径，2026-12-04 核实）：`~/.codex/agents/<name>.toml`（项目级 `<仓库>/.codex/agents/`），必填 `name`、`description`、`developer_instructions`，可设 `sandbox_mode = "read-only"`。安装器用 `gam_sync.py codex-agents` 从上面三个 md 自动生成——正文原样，末尾追加一段 Codex 运行环境说明，不手工维护第二份：

| 生成文件 | 来源 |
|---|---|
| `mobile-reviewer.toml` | `zcode/mobile-reviewer.md` |
| `mobile-visual-qa.toml` | `zcode/mobile-visual-qa.md` |
| `mobile-judge.toml` | `zcode/mobile-judge.md` |

- 派生方式：主 Agent 用 `spawn_agent` 点名 agent 类型。Codex 只在明确要求时才派生子Agent，所以技能与 AGENTS 片段里都写明要显式派生。
- 使用具名子 Agent 时，另装 `--harness codex` 的角色定义。角色模式可由单独的 Multica 会话接手独立审查。
- 退路（未安装自定义 agent 时）：优先委托 Codex 内置的 `review-agent` 技能并附上平台 checklist（mobile-review 技能目录下的 `references/checklists/`）；或新开会话，把 `kit/skills/mobile-review/references/prompts/reviewer.md`（或 `visual-qa.md`）整段内联为系统提示，必传输入见 `kit/skills/mobile-review/SKILL.md`（任务描述、diff 范围、`.agent/gate/last-run.json`、checklist 路径）。

## 约束回顾

- 写代码的 Agent 不得自评；审查者必须全新上下文。
- 审查者只读、不提交、不再委派。
- 产出发现先行：`[P0|P1|P2] 祈使句标题 — path:line`，按严重度排序；修复循环 ≤3 轮，每轮修后重跑 `mobile-guard` commit 档再复审。
