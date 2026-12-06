# mobile-guard 关卡说明（做什么 / 为什么 / 失败怎么修）

通用规则：

- 退出码：`0` 无 FAIL（SKIP 允许）；`1` 有 FAIL；`2` 用法/内部错误。
- 外部命令一律有超时（`gate.config.json` 的 `timeouts`），超时按进程树 kill 并记
  `FAIL(TIMEOUT)`；工具链缺失记 `SKIP(TOOLCHAIN_MISSING: <tool>)`，不算失败。
- FAIL 时在关卡下直接打印原始日志末尾 40 行；JSON 报告写
  `<项目>/.agent/gate/last-run.json`。
- `protected-config-integrity` FAIL（关卡配置被篡改）时，本次 run 的其余关卡一律
  SKIP 中止——篡改后的配置可能执行任意命令，先恢复文件再说。
- 项目定制：`<项目>/.gam/gate.override.json` 可覆盖各平台关卡的 `cmd`（以及 iOS
  `scheme` / HarmonyOS `module` 参数），**不允许**出现 `levels` 键（即不得关闭
  `secrets-scan` 与 `protected-config-integrity`）。

## 通用关卡（fast 档，四平台一致）

### secrets-scan

- 做什么：按 `rules/secrets.patterns.json` 的正则逐行扫源码（AWS `AKIA`、OpenAI
  `sk-`、Google `AIza`、GitHub `ghp_`/`github_pat_`、Slack `xox[baprs]-`、PEM 私钥
  头、Bearer token 字面量）。另加三条文件级规则：出现 `*.jks *.keystore *.p12
  *.mobileprovision` 文件、`gradle.properties` 中非空 `storePassword=`/`keyPassword=`、
  `.env*` 中名为 KEY/SECRET/TOKEN 的非空值。行内含 `gam-allow` 注释则该行豁免。
  排除 `node_modules/ build/ dist/ DerivedData/ Pods/ .gradle/ oh_modules/ .git/`
  与 `*.lock` 文件。
- 为什么：密钥一旦进 git 历史就等于泄漏；这是 L2 里最便宜、最高收益的关卡。
- 失败怎么修：把密钥移到环境变量/密钥管理服务并轮换泄漏值；确认是测试占位符的
  行可加 `gam-allow` 注释（该注释本身不能是密钥）。**不许**改正则来"消"命中。

### protected-config-integrity

- 做什么：逐条校验 `.gam-protected.sha256` 清单（覆盖 `gate.config.json`、
  `rules/**`、`scripts/**`）的 sha256；任何不符 → FAIL「关卡配置被篡改」并中止
  本次其余关卡。清单不存在 → SKIP 并提示运行 `gate protect init`。
- 为什么：防止 Agent（或注入的指令）改关卡配置给自己放行——这是护栏的护栏。
- 失败怎么修：用 git 恢复被篡改的受保护文件；确需变更关卡配置的，走人类评审，
  评审通过后**由人类**执行 `gate protect init` 重建清单（Agent 不得自行执行 init
  来"修复"校验失败）。

### lockfile-integrity

- 做什么（按平台）：
  - iOS：声明了外部依赖（`.package(url:`）却无 `Package.resolved` → FAIL；
    `Podfile.lock` 与 `Pods/Manifest.lock` 都存在但内容不同 → FAIL；有 Podfile 无
    `Podfile.lock` → FAIL；无外部依赖 → PASS(无外部依赖)。
  - Android：存在 `gradle.lockfile`（根目录或模块目录）或
    `gradle/verification-metadata.xml` → PASS；都没有 → FAIL（提示启用
    dependencyLocking）。
  - HarmonyOS：`oh-package-lock.json5` 的 dependencies 键集合必须 ⊇
    `oh-package.json5`（含 entry 模块同规则）；缺文件 → FAIL；JSON5 用自写去注释
    函数解析。
  - H5：有 `package-lock.json` 时 `packages[""]` 的依赖键集合须与 `package.json`
    一致（漂移 → FAIL）；有 node_modules 依赖但无 lock → FAIL；零依赖且无 lock →
    PASS(无依赖)。
- 为什么：不可复现的依赖 = 不可复现的构建；漂移先于构建暴露。
- 失败怎么修：iOS 提交 `Package.resolved` / 重跑 `pod install` 保持两把锁一致；
  Android 启用 `dependencyLocking { lockAllConfigurations() }` 并提交锁文件；
  HarmonyOS `ohpm install` 后提交 lock；H5 `npm install` 后提交 lock。

### test-modification

- 做什么：git 仓库内取 `git diff --name-only HEAD` 与暂存区的并集；测试文件被改
  时打印提示；**仅当新增行**含跳过/禁用标记（`XCTSkip`、`@Ignore`、`@Disabled`、
  `it.skip(`、`xit(`、`describe.skip(`、`test.skip(`、`.only(`、`@focus`）时 FAIL。
  非 git 仓库 → SKIP。
- 为什么：Agent 最容易犯的作弊就是"让测试闭嘴"；把作弊变成确定性 FAIL。
- 失败怎么修：删掉 skip/.only/@focus，让测试真实跑，在产品代码上修到通过。
  确需临时跳过环境相关测试的，说明理由并交人类评审（不要塞进本关卡范围内提交）。

## 平台关卡（每平台 compile / unit-test / lint / lockfile-integrity / secrets-scan）

| 平台 | compile | unit-test | lint | 说明 |
|---|---|---|---|---|
| iOS | `xcodebuild -scheme <SCHEME> -destination 'generic/platform=iOS Simulator' -quiet build`；SCHEME 可在 `platforms.ios.scheme` 配置，默认取 `xcodebuild -list` 第一个 scheme（SwiftPM 包在新版 Xcode 下通常为 `<包名>-Package`），-list 失败时兜底用包名/目录名 | `xcodebuild test -destination 'platform=iOS Simulator,name=<DEVICE>'`；DEVICE=已 booted 的 iPhone，否则 `xcrun simctl list devices available` 第一台 iPhone；新版 xcodebuild 会给 `name=` 目标注入 `OS:latest`，因此实现优先选**最新运行时**上的 iPhone（booted 优先） | `swiftlint lint --strict`；仅当存在 `.swiftlint.yml` 且 swiftlint 可用，否则 SKIP | Xcode 工具链缺失 → SKIP |
| Android | `./gradlew assembleDebug --no-daemon`（无 wrapper 时回退 PATH 上的 `gradle`） | `./gradlew testDebugUnitTest --no-daemon` | `./gradlew lintDebug --no-daemon` | gradlew/gradle 都没有 → SKIP |
| HarmonyOS | `hvigorw assembleHap --mode module -p product=default --no-daemon`（PATH 或 DevEco 内置 hvigorw） | `hvigorw test -p module=<entry模块>@default --no-daemon`（`platforms.harmonyos.module` 可配置，默认 entry） | DevEco `codelinter`（在 `/Applications/DevEco-Studio.app` 下查找一次并缓存到 `<项目>/.agent/gate/codelinter.path`；找不到 SKIP） | hvigorw 缺失 → SKIP |
| H5 | `package.json` 有 `scripts.build` → `npm run build`；否则本地 `node_modules/.bin/tsc --noEmit`；否则对入口 js/mjs 逐个 `node --check` | devDependencies 含 vitest → `npx --no-install vitest run`；含 jest → `npx --no-install jest`；否则存在 `*.test.js` → `node --test <文件>` | 存在 eslint 配置且本地有 eslint → `npx --no-install eslint .`，否则 SKIP | 无可编译入口/无测试 → SKIP |

- 失败怎么修（compile）：看原始日志末尾 40 行里的第一条 error；依赖问题先回到
  lockfile-integrity 关卡解决，再重跑 compile。
- 失败怎么修（unit-test）：日志里 `Test Case ... failed` / `FAIL` 行是起点；修产品
  代码而不是测试断言。同一关卡重试上限 3 次。
- 失败怎么修（lint）：按 linter 输出逐条修代码；不通过降级规则或加忽略注释来"变绿"
  （那属于改关卡行为，走人类评审）。

## 显式交接报告（--report/--task-id/--commit）

供角色 / 跨运行时交接用的独立、机器可读报告；与默认报告互不影响。

```bash
gate run --project <DIR> --level push \
         --report <PATH> --task-id <ID> --commit <完整 HEAD SHA> [--json]
```

规则：

- **三项必须齐全**。只给其中一两项 → 退出 2，不生成任何报告（也不写默认
  `last-run.json`）。
- **绑定 Git 根工作区**：`--commit` 必须等于 `--project` 所在 Git 根工作区
  （子目录 / worktree 自动归一）当前检出的**完整** SHA（40/64 位十六进制，
  短 SHA 拒绝）。关卡执行**前后**都复核 HEAD 一致与跟踪文件无未提交改动
  （含暂存区；普通未跟踪文件不计，仍由平台 Guard 检查）；中途 HEAD 变化或
  关卡弄脏跟踪文件 → 退出 2，拒绝发布。
- **路径契约**：相对 `--report` 路径以**当前命令工作目录**为准（不是
  `--project`）。目标已存在（含悬空符号链接）、并发冲突、指向 `.git/` 内、
  Git 已跟踪文件、或默认报告 `last-run.json` → 退出 2。
- **原子发布**：先写同目录临时文件（`.gam-report-*.tmp`）再硬链接到目标，
  排他且不会让半截报告在最终路径可见；发布失败宁可不产报告。
- **失败也有报告**：关卡真实 FAIL（退出 1）时报告照常发布并如实记录结果，
  便于交接失败证据；只有用法 / 绑定校验失败（退出 2）才不发布。
- **与默认报告隔离**：显式运行不写、不覆盖 `<项目>/.agent/gate/last-run.json`，
  也不更新失败计数；不带这三项的运行行为与旧版完全一致。
- **不含凭据**：报告只记录关卡结果与 Git/任务身份，不记录环境变量或凭据。

报告 JSON（version 2）在默认字段之上增加：

```json
{
  "version": 2,
  "kind": "mobile-guard-handover",
  "task_id": "<--task-id 原样>",
  "commit": "<绑定的完整 HEAD SHA>",
  "git_root": "<--project 的 Git 根工作区>",
  "workspace_verification": {
    "commit_matches_head": true,
    "tracked_clean_before": true,
    "tracked_clean_after": true
  }
}
```

后续运行（Review / QA 等）核对证据时，应校验报告中的 `commit` 与自己检出的
完整 HEAD 一致，再采信关卡结果。

## CLI 速查

```bash
gate detect --project <DIR> --json      # 平台/signals/toolchain，退出码恒 0
gate list   --project <DIR>             # 关卡 | 档位 | 说明
gate run    --project <DIR> --level fast|commit|push|full [--only N1,N2] [--json]
gate run    --project <DIR> --report <PATH> --task-id <ID> --commit <FULL_SHA> [--level ...]
                                        # 显式交接报告，见上一节
gate protect check --path <PATH>        # 受保护集合内 → exit 1
gate protect init                       # 重建 .gam-protected.sha256（仅人类在评审后执行）
```

受保护集合 = 本技能目录下 `gate.config.json`、`rules/**`、`scripts/**`、
`.gam-protected.sha256`，以及任一路径段为 `kit/hooks` 的文件。

交接报告要求项目的 `.gam/gate.override.json` 已纳入被验证的提交，并省略关卡命令、原因和原始输出。通用 Guard 可用于本地诊断。
