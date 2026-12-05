---
name: mobile-guard
description: 对 iOS / Android / HarmonyOS / H5 项目执行确定性 L2 护栏关卡（compile、固定输入单测、lint、依赖锁完整性、密钥扫描、配置防篡改），在 Agent 改完代码、声称"构建通过"或提交/推送之前触发，用可复现命令输出 PASS/FAIL/SKIP 与原始日志。
---

# mobile-guard — 通用移动开发确定性关卡（L2 Guard）

L2 Guard 只做**确定性判定**：编译、固定输入测试、lint、依赖锁、密钥扫描、配置防篡改。
关卡失败时回传原始日志末尾 40 行；Agent 绝不修改关卡配置。

## 何时用

- 改完任何 iOS / Android / HarmonyOS / H5 代码之后、声称"构建通过"**之前**；
- 提交前（commit 档）；推送 / 合并前（push 档）;
- 怀疑密钥泄漏、依赖漂移、测试被跳过时，随时跑 fast 档复核。

## 运行方式

下文 `<本技能目录>` 指本 SKILL.md 所在目录（安装后通常为
`~/.agents/skills/mobile-guard/` 或项目内 `.agents/skills/mobile-guard/`）。

```bash
<本技能目录>/scripts/gate detect --project <项目目录> [--json]
<本技能目录>/scripts/gate list   --project <项目目录>
<本技能目录>/scripts/gate run    --project <项目目录> --level fast
```

`--project` 缺省取 `$ZCODE_PROJECT_DIR`，否则当前目录。

## 档位（fast ⊂ commit ⊂ push，`full` 是 `push` 的别名）

| 档位 | 包含关卡 | 耗时预期 | 何时跑 |
|---|---|---|---|
| fast | protected-config-integrity、secrets-scan、lockfile-integrity、test-modification | 秒级 | 每次改完代码 |
| commit | fast + compile + lint | 分钟级 | 提交前 |
| push / full | commit + unit-test | 数分钟 | 推送/合并前，声称"测试通过"前 |

平台专属关卡（iOS/Android/HarmonyOS/H5 各 5 项 P0：compile、unit-test、lint、
lockfile-integrity、secrets-scan）按 `gate.config.json` 的 cmd 执行；工具链缺失记
`SKIP(TOOLCHAIN_MISSING: <tool>)`，不算失败。每个关卡有超时（timeouts 配置），
超时 kill 进程树并记 `FAIL(TIMEOUT)`。

## 如何读结果

1. 先看 FAIL 关卡下面打印的**原始日志末尾 40 行**，定位真实原因；
2. 修代码，不修关卡、不绕关卡；重跑同一档位验证；
3. **同一关卡重试上限 3 次**：第 3 次仍 FAIL 就停下，如实上报失败日志，
   不得再猜着改（输出里会出现"已连续失败 N 次"警告）；
4. SKIP 是合法状态（工具链缺失/无配置/非 git 仓库），不要为了消掉 SKIP 而装工具；
5. JSON 报告固定写在 `<项目>/.agent/gate/last-run.json`，可作上报依据。

## 硬规则

- **不得修改** `gate.config.json`、`rules/**`、`scripts/**`、`.gam-protected.sha256`；
  `gate protect check --path <路径>` 可用于改文件前自查（命中受保护集合退出码 1）。
- **不得为了让关卡变绿而改测试或加 skip**：`test-modification` 关卡会对新增行中的
  `XCTSkip`、`@Ignore`、`@Disabled`、`it.skip(`、`.only(`、`@focus` 等标记直接 FAIL。
- 关卡失败不许用"改关卡"来解：反复出现的问题先**加关卡**固化复现，再改技能；
  关卡配置确需变更时，交由人类评审后执行 `gate protect init` 重建清单。
- 项目级唯一合法的定制点：`<项目>/.gam/gate.override.json`，只允许覆盖平台 cmd
  参数，不允许关闭 secrets-scan 与 protected-config-integrity（写了 levels 直接报错）。

## 与钩子的关系

钩子（commit/push 前自动跑关卡）**默认关闭**，手动运行 `gate run` 是主用法；
钩子脚本安装后位于 `gam-hooks/scripts/`，说明见其目录内 README；源码仓库内为
`kit/hooks/README.md`。

## 详细关卡说明

每个关卡做什么、为什么存在、失败怎么修：见 `references/gates.md`。
