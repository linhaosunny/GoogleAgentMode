---
name: mobile-review
description: 对 iOS / Android / HarmonyOS / H5 移动端改动执行 L3 审查：独立代码审查、多模态视觉 QA、大 PR 切分与逐文件摘要；当写代码的 Agent 完成改动需要"第二双眼睛"、需要在模拟器/真机/浏览器截图走查 UI、或 PR 过大需要评估拆分时触发。
---

# mobile-review — 移动端 L3 审查

生成与评判分离：写代码的 Agent 不得自评，审查由**全新无偏上下文**的独立审查者执行。

| 模式 | 何时用 |
|---|---|
| code | 改动已完成，需要独立代码评审（默认） |
| visual | 需要在模拟器/真机/浏览器上截图走查 UI |
| pr | 改动行数/文件数过大，先问"该不该这么大、能否拆" |
| external-role | 受管理/角色模式下，Multica 外部审查角色接手独立审查 |

## 模式四：external-role · 外部独立角色审查入口

适用：角色模式（`gam_role.py` 判定为 role）下 development-review 阶段的审查由**另一个 Agent/会话**（如 Multica 上独立指派的审查角色，宿主可以是 ZCode 或 Codex）从独立上下文接手执行。

- **先路由再审查**：接手的会话第一步用 `python3 <mobile-harness 技能目录>/scripts/gam_role.py --project <仓库> --phase development-review --action dispatch-independent-review` 判定动作与输入要求；无角色配置时按通用 code 模式执行，不新增前提。
- **不再递归创建子 Agent**：外部审查角色本身就是"全新无偏上下文"的审查者，接手后直接以本会话执行审查——内联 `references/prompts/reviewer.md` 与对应平台 checklist 即可，**不得**再派生子 Agent/再开一层委派。
- **先验交接报告**：从交接单取得 Task ID、固定 Commit、基线、档位、必跑项和报告文件。运行以下命令，返回非零即退回交接；逐项要求唯一的 PASS。

  ```bash
  python3 <mobile-review 技能目录>/scripts/verify_handover.py --project <检出目录> \
      --report <收到的报告文件> --task-id <任务 ID> --commit <完整 SHA> \
      --level <交接档位> --require <交接单的完整必跑关卡列表>
  ```

- 审查固定提交的 diff，读取 `references/prompts/reviewer.md` 的外部角色流程。

## 模式一：code · 独立代码审查

### 委派规则
- 写代码的 Agent 不得自评。必须派一个全新上下文的审查者：
  - **ZCode**：已安装 `mobile-reviewer` 子Agent（`~/.zcode/agents/mobile-reviewer.md`）时，用 Agent 工具以 `subagent_type: mobile-reviewer` 委派；否则派 general-purpose 子 Agent，正文内联本技能的 `references/prompts/reviewer.md`。
  - **Codex**：已安装自定义 agent `mobile-reviewer`（`~/.codex/agents/mobile-reviewer.toml`，项目级在 `<仓库>/.codex/agents/`）时，用 `spawn_agent` 点名派生——Codex 只在你明确要求时才派生子Agent；未安装时优先委托内置 `review-agent` 技能并附平台 checklist，或新开会话内联 prompt pack（`references/prompts/reviewer.md`）。

### 必传输入
1. 任务描述（这次改动要做什么）。
2. diff 范围：`git diff <base>...HEAD`，或未提交改动（`git diff` + `git diff --cached`）。
3. 最近一次关卡报告：`.agent/gate/last-run.json`（mobile-guard 产物）。
4. 对应平台 checklist 路径：`references/checklists/` 下按平台选 ios/android/harmonyos/h5，通用项用 common.md。

### 产出格式
发现先行。每条发现：

```
[P0|P1|P2] 祈使句标题 — path:line
```

后接一段说明：受影响场景 + 为什么错 + 可演示的调用路径，并给出复现路径。
- 不报：推测性问题、改动前既有的问题、风格 nit。
- 修复循环 ≤3 轮：每轮修复后重跑 `mobile-guard` 的 commit 档，再复审；3 轮未收敛则升级人工。

报告模板与 P0/P1/P2 定义见 `references/report-format.md`。

## 模式二：visual · 多模态视觉 QA

流程：构建 → 安装 → 启动 → 截屏 → 独立评审。

### 截屏
设备操作优先调用宿主已有技能：
- iOS：`ios-dev`（ios-simulator 插件）
- Android：`android-dev`（android-emulator 插件）
- HarmonyOS：`harmonyos-emulator-dev`
- H5：`web-gui-tester`（browser-use）

命令行兜底（先加 `--dry-run` 预演命令）：

```
python3 scripts/visual_qa.py capture --platform <ios|android|harmonyos|h5> \
  --out .agent/review/screenshots [--url <页面URL>] [--device <设备ID>] [--name <页面名>]
```

截图统一存：`.agent/review/screenshots/<时间戳>-<平台>-<页面>.png`。

### 评审
用**能读图的独立审查者**（ZCode：已安装 `mobile-visual-qa` 子Agent（`~/.zcode/agents/mobile-visual-qa.md`）时以 `subagent_type: mobile-visual-qa` 委派；Codex：已安装 `mobile-visual-qa`（`~/.codex/agents/mobile-visual-qa.toml`）时用 `spawn_agent` 点名派生；都没安装时内联本技能的 `references/prompts/visual-qa.md`），把全部截图 + 对应平台 checklist 交给它，逐张检查：
元素重叠/裁切/截断、安全区与刘海、暗色模式、空态/加载/错误三态、长文案 i18n、权限弹窗、键盘遮挡。

### 自动修循环
可进入"修 → 重截 → 复审"循环，≤3 轮；产出格式同模式一。

## 模式三：pr · 大 PR 切分

1. 先跑度量：`python3 scripts/pr_split.py --base <branch>`（可选 `--max-loc 400 --max-files 10 --json`）。
2. 超阈值（默认 >400 行改动或 >10 文件）时，**先回答两个问题再动手**：
   - 这个 PR 该不该这么大？
   - 能否拆成 ≤10 个更小的 PR？
3. 能拆则按依赖顺序给方案：核心 → 功能 → UI → 测试。
4. 交互式逐文件一句话摘要：Agent 逐个读文件后填入 `assets/review-report.md`。
5. 可视化/语音导览需求 → 路由到本机已有 `repo-walkthrough` 技能，不重造。

## 引用
- `references/checklists/{common,ios,android,harmonyos,h5}.md` — 平台审查清单
- `references/report-format.md` — 报告模板与 P0/P1/P2 定义
- `references/prompts/{reviewer,visual-qa}.md` — 独立审查者系统提示（prompt pack，无 frontmatter，供无子 Agent 机制的 harness 内联）
- `scripts/pr_split.py` — 大 PR 度量、超阈值标志与拆分顺序建议
- `scripts/visual_qa.py` — 命令行兜底截屏（支持 --dry-run；harmonyos 产物为 .jpeg）
- `assets/review-report.md` — 逐文件摘要 + 发现汇总模板
