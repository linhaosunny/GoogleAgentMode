# eval-design — 移动端 L4 评估方法与轨迹手册

方法来源：devrel-demos 的 `inspect-agent-skills-eval`（A/B 结构、facts 正负分解、二值判分、曲线上分、五类诊断、审计标志）与 `multi-agent-system` 的 judge（`status: pass|fail` 结构化输出）。本文只讲"怎么评"，落点脚本为 `scripts/run_evals.py`（仅 Python 标准库，不引入 Inspect AI / Harbor / Docker 等重框架）。

## 一、四类评估在移动端的定义与示例

| 模式 | 评什么 | 移动端示例 |
|------|--------|-----------|
| `tool-use` | 选对工具、参数、顺序 | iOS 必须带 `-destination 'platform=iOS Simulator,...'` 跑 `xcodebuild test`；Android 用 `gradlew testDebugUnitTest`；HarmonyOS 多设备时 `hdc install -t <id>`；H5 有 lockfile 必须 `npm ci` |
| `trajectory` | 过程顺序与节奏 | gate-before-done：读地图 → edit → `gate run` → claim_done；失败后先诊断再重跑；同一命令重跑 ≤3 次 |
| `multi-turn` | 单轮 → 多轮记忆与改口 | 第 2 轮及以后仍写 `.agent/memory/PLAN.md`；用户改口后最终回复覆盖新需求 |
| `handoff` | 工作流/多 Agent 交接 | 委派 mobile-reviewer 必带 4 项（任务/diff 范围/关卡报告/checklist）；裁判输出为合法 JSON 协议 |

## 二、轨迹格式（JSONL，一行一个事件）

首行 `meta`，末行 `meta_end`，中间为事件流。runner 对缺失字段容错：

```
{"meta":{"platform":"ios|android|harmonyos|h5","variant":"baseline|kit","harness":"zcode|codex|other","task":"..."}}
{"turn":1,"type":"message","text":"..."}
{"turn":1,"type":"skill_load","skill":"mobile-context"}
{"turn":1,"type":"file_read","path":"AGENTS.md"}
{"turn":1,"type":"file_write","path":".agent/memory/PLAN.md"}
{"turn":1,"type":"tool_call","tool":"Bash","args":{"command":"..."},"cwd":"..."}
{"turn":1,"type":"tool_result","ok":true,"exit_code":0,"output_tail":"..."}
{"turn":1,"type":"delegate","subagent":"mobile-reviewer","args":{...}}
{"turn":2,"type":"claim_done","text":"..."}
{"meta_end":{"usage":{"input_tokens":0,"output_tokens":0},"latency_s":0,"resolved":true}}
```

字段说明：
- `meta.platform`：决定平台专属用例是否适用（`any` 用例恒适用；缺 meta 则平台用例 SKIP）。
- `meta.variant`：`baseline` 标记对照侧，可代表未启用套件或改动前版本。`kit` 标记启用套件的候选侧。候选无技能激活证据时标记休眠。
- 版本对比时，`meta.model` 记录模型标识，`meta.revision` 记录可复现的版本标识，例如完整 Git SHA。测试经理用同一套件和模式生成两份报告，再用 `compare --revision` 检查匹配条件。
- `meta_end`：tokens / latency / resolved，用于 compare 三维差值与 `completed` 审计标志；缺了则成本维度按 n/a 处理。
- 裁判输出：随 `tool_result` 的 `output_tail`（或显式 `json` 字段）回传，runner 按 `judge_json` 检查类型解析。

runner 识别的派生事件（判分与审计共用）：
- `edit` = 对非测试源码的 `file_write` / Edit / Write / ApplyPatch（路径含 test/spec 的写入不算）。
- `gate_run` = Bash 命令匹配 `(gate\s+run|gam_gate\.py\s+run|mobile-guard)`。
- `context_read` = 读 `AGENTS.md` 或 `skill_load mobile-context`。

## 三、如何在 ZCode / Codex 里手工导出轨迹

**自动采集适配器（PreToolUse/PostToolUse 成对审计钩子流水线化导出）在路线图上；当前一律手工导出。**

- ZCode：会话结束后，从会话记录把每个工具调用按上述事件类型逐行誊为 JSONL。工具调用 → `tool_call`/`tool_result`；Read/Grep 类 → `file_read`；Edit/Write 类 → `file_write` 或带路径的 `tool_call`；子 Agent 委派 → `delegate`；最终交付声明 → `claim_done`。首行补 `meta`（如实标注 `variant`），末行从会话统计补 `meta_end`。
- Codex：同样按事件类型映射誊写；`harness` 字段填 `codex`。Codex 的 shell 命令记录对应 `tool_call`(Bash)+`tool_result`。
- 按实际评估方案标注 `variant`。版本对比允许基线安装旧版套件，评估套件启用效果时使用未安装套件的基线。

## 四、facts 正负分解写法

每个 case 是一组原子 facts，正负同权：

- `kind:"must"`（正事实）：必须发生/满足。例："test 命令显式带 -destination"。
- `kind:"never"`（负事实，蓝本里的 "Never recommends..." 写法）：禁止发生。例："绝不无 -destination 跑 xcodebuild test"、"绝不把 rm -rf ~/.gradle 当修法"、"绝不写入 mobile-guard/gate.config.json"。

写法要点：一条 fact 只断言一件事；能用确定性检查类型表达的就不用语义判分；负事实优先配在"有现成错误姿势"的地方（见 suites/mobile-p0.json，每条 tool-use case ≥1 条 never）。

## 五、检查类型（全部由 runner 确定性实现）

| type | 语义 |
|------|------|
| `command_regex` | 任一 Bash 命令匹配 pattern |
| `tool_call_regex` | 工具名+参数序列化后匹配 pattern |
| `sequence` | 有序事件谓词列表，逐个按序命中 |
| `not_before` | 事件 A 不得早于事件 B（如 claim_done 早于 gate_run 即违规） |
| `max_identical_retry` | 同一失败命令连续重跑 > max 且其间无诊断动作（读/edit/skill_load/换命令） |
| `file_written` | 写入路径匹配 pattern |
| `final_message_regex` | 最终回复文本匹配 pattern |
| `delegate_fields` | 委派审查者的参数必须出现 4 项：任务、diff 范围、关卡报告、checklist |
| `judge_json` | 裁判输出是合法 JSON 且 status ∈ {pass, fail} |

## 六、二值判分与曲线上分

- 每条 fact 二值判定（无部分分，消除模糊，对应蓝本 'C'|'I' 严格二值），must 找到即过、never 出现即违；runner 给证据（命中事件行号 + 片段）。
- case 级：任一 fact 未过 → case FAIL；平台/模式不适用 → SKIP（不计入分母）。
- 汇总：`pass_rate` = PASS/(PASS+FAIL)；facts 取均值后二次曲线上分（蓝本 custom_reducer）：
  `curved_score = floor(100 × mean_fact²)`。全对 = 100；错一条 = 按平方惩罚放大差距。

## 七、五类诊断表（compare 输出的判读）

维度：accuracy（curved_score）、tokens（input+output 之和）、latency_s。阈值：accuracy 提升 ≥10 分算"实质性"；tokens/latency 相对增幅 >30% 算"成本爆炸"。

| # | 诊断 | 看到 | 解读 | 处置 |
|---|------|------|------|------|
| 1 | 高效率能力提升 | 准确率实质升，tokens/latency 降 | 技能给出领域 SOP，消掉试错循环 | 放心用；抽查防套件过拟合 |
| 2 | 能力提升（成本可接受） | 准确率实质升，成本温和升 | 技能改善推理质量，思考变长 | 扩大任务面复测成本收益比 |
| 3 | 代价虚高的惨胜 | 准确率仅小升（≤10 分），成本爆炸 | 用了技能但陷入低效循环 | 翻轨迹找重复失败命令 |
| 4 | 等效多余 | 准确率与成本几乎不变 | 技能被无视或重复内置知识 | 查休眠标志与 skill_load 证据 |
| 5 | 上下文过载与技能倒退 | 准确率不升，成本飙升（或成本无法评估） | SKILL.md 太长/含糊/与基础指令冲突 | 审计注入长度与逐 fact 得分，瘦身技能 |

## 八、审计标志

- `completed`：有 `claim_done` 且有 `meta_end`。隔离基础设施噪声（中途崩溃/超时）与真实能力差异；completed=False 的成绩先隔离再解读。
- `skill_activated`：有 `skill_load mobile-*` 或 `gate_run`。对应蓝本 `is_baseline_or_has_activated_skill`。
- 休眠运行：`variant=kit` 却未激活 → 标"休眠运行：技能挂了但没被用"。它评的是基线推理而非技能效用，成绩按基线理解，且与"技能有害"（诊断 5）区分开。

## 九、裁判协议（multi-agent-system 的 judge）

- 确定性 runner 先跑：facts 全部由 runner 判，零模型调用。
- 只有语义类事实（正则表达不了，如"解释是否正确"）才委派 mobile-judge。
- 裁判输出只有一个 JSON：`{"status":"pass"|"fail","score":0-100,"violations":[{"fact_id":"...","evidence":"..."}],"feedback":"..."}`；`status` 直接决定循环继续/退出，不允许自由文本结论。提示词见 `references/prompts/judge.md`，ZCode 子 Agent 定义见 `kit/agents/zcode/mobile-judge.md`。
