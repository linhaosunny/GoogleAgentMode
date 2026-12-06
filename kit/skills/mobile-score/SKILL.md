---
name: mobile-score
description: 移动端 L4 评估层：对 iOS / Android / HarmonyOS / H5 会话轨迹做 facts 二值判分与 baseline vs kit 的 A/B 对比（五类诊断 + 休眠运行审计），语义类事实按需委派 mobile-judge。当改动了技能/AGENTS.md/关卡配置、怀疑某个技能没用或拖累、或接入新 harness 需要回归时使用。
---

# mobile-score — L4 评估层

评估 harness 本身：这个套件到底有没有用、值不值它的上下文代价。方法：baseline vs 技能 A/B、facts 正负分解（must/never 同权）、二值判分、五类诊断、休眠运行审计标志、裁判 `status∈{pass,fail}` 结构化协议。

## 何时跑

- 技能、项目指引（如 `AGENTS.md` 或其模板）或关卡变更后，用 P0 套件比较改动前后的 Agent 执行。
- 怀疑"技能没用 / 技能在拖累"：跑 A/B 对比，按五类诊断定位。
- 接入新 harness（zcode / codex / other）之后：验证轨迹采集与套件兼容。
- 不在普通开发任务中跑——它是离线评估工具，别让被评会话自己调用。

## 角色模式下的版本对比

1. **开发经理**校验 `score/request-score`，在 Multica Issue 或子任务指定基线版本和候选版本、变更假设、评估任务与 P0 套件，指派测试经理。
2. **测试经理**校验 `score/run-skill-eval`，收集同一任务、平台、模型、运行时和输入条件下的两次独立执行轨迹。改动前标为 `baseline`，候选标为 `kit`，两侧均记录 `meta.model` 和 `meta.revision`。用同一个评分器、套件和模式分别运行 `run --json`。`run` 退出 1 时，保留已产出的报告参与比较。
3. 用 `compare BASELINE.json CANDIDATE.json --revision --json score-comparison.json` 验证并比较。测试经理通过 `score/judge-eval-results` 回报执行得分差、tokens、耗时、五类诊断和证据链接。两侧条件不一致、轨迹不完整或候选缺少技能激活证据时，记录证据不足并重测。缺少成本数据时只报告已知维度。
4. **开发经理**通过 `score/record-improvements` 记录处置和后续事项。

## 三步用法

### 1. 拿轨迹

从待评会话导出 JSONL 轨迹（首行 `meta`、末行 `meta_end`、中间事件流）。事件格式、字段说明与
ZCode / Codex 手工导出步骤见 `references/eval-design.md`（自动采集适配器在路线图上，当前一律手工导出）。

### 2. 判分（确定性 runner，零模型调用）

```bash
python3 <本技能目录>/scripts/run_evals.py run --trajectory <traj.jsonl> \
  [--suite <本技能目录>/suites/mobile-p0.json] [--mode tool-use|trajectory|multi-turn|handoff] \
  [--json /tmp/out.json]
```

每条 fact 二值判定并给证据（命中事件行号 + 片段）；case PASS/FAIL，平台或模式不适用则 SKIP。
汇总 `pass_rate` 与曲线上分 `curved_score = floor(100 × mean_fact²)`，及审计标志 `completed`、`skill_activated`。
退出码：`0`=无 FAIL；`1`=有 FAIL；`2`=用法错误。

### 3. A/B 对比

在同一任务上运行基线和候选会话，导出并独立评分后对比。评估启用套件的效果时，以未启用套件的会话作为基线。评估版本变更时，以改动前版本作为基线，按上面的版本对比流程运行。

```bash
python3 <本技能目录>/scripts/run_evals.py compare BASELINE.json KIT.json [--json /tmp/cmp.json]
```

按 accuracy / tokens / latency 三维差值输出五类诊断之一 + 一句话处置建议，并列出两侧休眠标志。

## 五类诊断怎么读

| 诊断 | 看到 | 处置（一句话） |
|------|------|----------------|
| 1 高效率能力提升 | 准确率实质升、成本降 | 绿灯；抽查防套件过拟合 |
| 2 能力提升（成本可接受） | 准确率实质升、成本温和升 | 扩大任务面复测成本收益比 |
| 3 代价虚高的惨胜 | 准确率仅小升、成本爆炸 | 翻轨迹找重复失败命令与低效循环 |
| 4 等效多余 | 准确率与成本几乎不变 | 查休眠标志：技能被无视或重复内置知识，考虑精简或撤下 |
| 5 上下文过载与技能倒退 | 准确率不升、成本飙升 | 瘦身 SKILL.md、消解与基础指令的冲突 |

休眠运行：`variant=kit` 却无 `skill_load mobile-*` / `gate_run` 证据 → "技能挂了但没被用"，成绩按基线理解；
它与"技能有害"（诊断 5）是两回事，先分辨再动手。

## 自测（failed-first）

```bash
python3 <本技能目录>/scripts/run_evals.py selftest
```

两条断言同时成立才 exit 0：`trajectories/bad.jsonl` 必须恰好让 `suites/mobile-p0.json` 的
`selftest.bad_must_fail` 列出的 case 失败（多一个少一个都算挂）；`trajectories/good.jsonl` 必须全过。

## 裁判使用纪律

1. **先跑确定性 runner**：facts 全部由 `run_evals.py` 判，零模型调用。
2. 只有语义类事实（runner 正则表达不了的，如"解释是否正确"）才委派 `mobile-judge` 子 Agent。
3. 裁判严格只读：输出只有一个 JSON（`status∈{pass,fail}`），不委派、不改文件、不执行命令。
   提示词见 `references/prompts/judge.md`，子 Agent 定义见已安装的 `mobile-judge` 子Agent（`~/.zcode/agents/mobile-judge.md`）；源码仓库内为 `kit/agents/zcode/mobile-judge.md`。
   Codex：已安装自定义 agent `mobile-judge`（`~/.codex/agents/mobile-judge.toml`）时用 `spawn_agent` 点名派生（只读沙箱）；未安装时新开会话内联 `references/prompts/judge.md`，裁决仍只输出那一个 JSON。
4. 裁判 `status` 直接决定循环继续/退出；fail 时 feedback 必须给具体可执行的下一步。

## 目录

- `suites/mobile-p0.json`：16 条用例，四类模式全覆盖，每条 tool-use case ≥1 条 never 负事实。
- `scripts/run_evals.py`：`run` / `compare` / `selftest`，仅 Python 标准库。
- `trajectories/good.jsonl` / `trajectories/bad.jsonl`：自测样例轨迹（iOS 小改动任务，2 轮）。
- `references/eval-design.md`：四类评估定义、轨迹格式、手工导出、判分与诊断手册。
- `references/prompts/judge.md`：裁判提示词（harness 无关）。
