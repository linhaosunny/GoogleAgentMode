---
name: mobile-platforms
description: 移动端四平台（iOS / Android / HarmonyOS / H5）知识库：按仓库文件信号识别平台，再只加载对应平台参考——工程结构与"去哪找"、构建/测试/lint/依赖锁命令、设备调试兜底、Agent 常见坑、安全隐私声明位置。当进入的移动项目需要判断平台、定位入口/路由/权限/配置文件、确认构建测试命令或排查平台特有问题时使用。
---

# 移动端平台知识库（按需渐进披露）

本技能是四平台知识的**索引与守门人**：先判平台，再只读一份参考文件，不要把四份全读进上下文。

## 用法（三步）

1. 按《识别信号表》判断项目平台；拿不准就列出手头信号问用户，不要猜。
2. 只 Read 对应的 `references/<platform>.md`（ios / android / harmonyos / h5 四选一中的这一个）。
3. 混合平台（RN / Flutter / uni-app 等）以**用户本次任务的目标平台**为准，只加载那一份。

## 识别信号表

| 平台 | 决定性信号（命中即定） | 辅助信号 |
|------|------------------------|----------|
| iOS | `*.xcodeproj`、`*.xcworkspace`、`Podfile` | `Package.swift`（纯 SPM 包也算）、`*.swift`、`Info.plist`、`Podfile.lock`、`Package.resolved` |
| Android | `settings.gradle(.kts)` + `build.gradle(.kts)` | `AndroidManifest.xml`、`gradlew`、`*.kt` / `*.java`、`gradle.lockfile` |
| HarmonyOS | `build-profile.json5`、`oh-package.json5`、`hvigorfile.ts` | `module.json5`、`*.ets`、`hvigorw`、`oh-package-lock.json5` |
| H5 | `package.json` + `index.html`（或 vite/webpack 配置） | `tsconfig.json`、`src/router/`、`*.vue` / `*.jsx` / `*.tsx`、`public/` |

判断顺序：iOS → Android → HarmonyOS → H5（前面平台的决定性信号优先于 H5 的 `package.json`，避免 RN 等混合仓被误判为 H5）。

## 设备与模拟器：优先宿主已有技能，命令行只兜底

设备/模拟器操作**优先调用宿主已有技能**：`ios-dev`（ios-simulator 插件）、`android-dev`（android-emulator 插件）、`harmonyos-emulator-dev`、`web-gui-tester`（browser-use，H5）；本技能 references 里的命令行仅作兜底。

| 平台 | 首选（宿主技能） | 命令行兜底（仅在技能不可用时） |
|------|------------------|--------------------------------|
| iOS | `ios-dev`（MCP 工具 `mcp__ios_simulator__*`） | `references/ios.md` 第④节 `xcrun simctl` |
| Android | `android-dev`（MCP 工具 `mcp__android_emulator__*`） | `references/android.md` 第④节 `adb` |
| HarmonyOS | `harmonyos-emulator-dev` | `references/harmonyos.md` 第④节 `hdc` |
| H5 | `web-gui-tester`（browser-use） | `references/h5.md` 第④节 本地起服务 + curl 探活 |

## 每份参考文件的固定章节

`references/<platform>.md` 均含六节：① 识别信号 ② 工程结构与"去哪找" ③ 构建/测试/lint/依赖锁命令表（与 mobile-guard 的 P0 五项对齐）④ 设备与调试（命令行兜底）⑤ Agent 常见坑 ⑥ 安全/隐私声明位置。

## 与其他技能的关系

- `mobile-context`：进项目先建/读 AGENTS.md 上下文地图（本技能只答"平台是什么、去哪找"）。
- `mobile-guard`：改完代码后跑关卡；命令以 `gate list` 输出为准，references 第③节仅对照。
- `mobile-harness`：总入口路由；不确定先去那里。
