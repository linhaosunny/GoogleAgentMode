# iOS 平台参考（确认平台是 iOS 再读这份）

## ① 识别信号

- 决定性：`*.xcodeproj`、`*.xcworkspace`、`Podfile`。
- 辅助：`Package.swift`（纯 SPM 包也判 iOS 侧）、`*.swift`、`Info.plist`、`*.entitlements`、`Podfile.lock`、`Package.resolved`。
- 注意：`Package.swift` 也可能是 macOS/命令行工具包；看 Package.swift 的 platforms 声明与 target 类型（有 iOS app target 才会配 xcodeproj）。

## ② 典型工程结构与"去哪找"

| 找什么 | 去哪 |
|--------|------|
| 入口 | SwiftUI：`grep -rl "@main" --include="*.swift"` 命中的 `*App.swift`；UIKit：`AppDelegate`（`@UIApplicationMain` / `@main`） |
| 路由 | SwiftUI：`NavigationStack` + `navigationDestination`；UIKit：`UINavigationController` / Coordinator；URL Scheme 在 `Info.plist` 的 `CFBundleURLTypes` |
| 资源 | `Assets.xcassets`（图片/颜色/图标）、`*.strings` / `*.xcstrings`（文案）、Bundle 内其他资源 |
| 权限声明 | `Info.plist` 的 `NS*UsageDescription` 键；能力开关在 `*.entitlements` |
| 环境配置 | `xcodebuild -list` 看 scheme/configuration；`*.xcconfig` 文件；Build Settings（Debug/Release 区分） |
| 测试目录 | `<Target>Tests/`（单元）、`<Target>UITests/`（UI）；SPM 包：`Tests/<Package>Tests/` |

## ③ 构建 / 测试 / lint / 依赖锁（与 mobile-guard P0 对齐，实际关卡以 `gate list` 为准）

| 用途 | 命令 | 说明 |
|------|------|------|
| 构建 | `xcodebuild build -scheme <scheme> -destination 'platform=iOS Simulator,name=<设备名>'` | 先 `xcodebuild -list` 拿 scheme 与 configuration；设备名用 `xcrun simctl list devices available` 里的真实值 |
| 单元测试 | `xcodebuild test -scheme <scheme> -destination 'platform=iOS Simulator,name=<设备名>'` | 单测一个类：`-only-testing:<TestTarget>/<TestClass>` |
| lint | `swiftlint` | 配置在 `.swiftlint.yml`；自动修复用 `swiftlint --fix`（会改文件，注意 diff 变大） |
| 依赖锁 | `Package.resolved`（SPM）/ `Podfile.lock`（CocoaPods） | 两者都必须入库；更新依赖后 lock 文件要一起提交 |

## ④ 设备与调试（命令行兜底；优先用 `ios-dev` 技能）

```bash
xcrun simctl list devices available                 # 列可用模拟器（拿真实设备名/udid）
xcrun simctl boot "<设备名>"; open -a Simulator      # 启动（已 boot 会报错，忽略即可）
xcrun simctl install booted <路径/App.app>           # 安装 .app 产物
xcrun simctl launch booted <bundle.id>               # 启动应用
xcrun simctl io booted screenshot /tmp/shot.png      # 截屏
xcrun simctl spawn booted log show --last 5m --predicate 'process == "<进程名>"'   # 导日志
xcrun simctl terminate booted <bundle.id>            # 停止应用
```

真机构建需要签名与开发者账号；模拟器构建不需要签名。UI 自动化的 idb 后端能力以 `ios-dev` 技能说明为准。

## ⑤ Agent 常见坑

1. **destination 写错**：设备名不存在或运行时未装 → `Unable to find a device matching the provided destination`。先 `xcrun simctl list devices available` 拿真实名字，不要凭记忆写 "iPhone 15"。
2. **workspace vs project**：项目里有 `Podfile`（装过 CocoaPods）必须用 `-workspace *.xcworkspace`，用 `-project` 会报符号缺失。
3. **scheme 缺失/选错**：scheme 不在 `xcodebuild -list` 输出里就构建不了；共享 scheme 未勾选时 CI 看不到。
4. **签名**：模拟器构建无需签名；真机/导出包报 `No signing certificate` 先确认 destination 是不是误用了真机。
5. **DerivedData 脏缓存**：玄学编译错误先删 `~/Library/Developer/Xcode/DerivedData/<项目>*` 再试，不要先改代码。
6. **Podfile.lock 与 Podfile 不同步**：报 `The Podfile.lock is out of sync` 时跑 `pod install`，禁止手改 lock 文件。
7. **权限描述缺失是运行时炸**：`Info.plist` 少写 `NSCameraUsageDescription` 等，构建照样过，用户授权弹窗触发即 crash——模拟器上也一样炸。
8. **多设备歧义**：同名模拟器多台或多个 booted 时 destination 匹配到错误设备；加 `OS=<版本>` 或直接用 uid（`id=<udid>`）。
9. **SPM 解析走网络**：离线/CI 环境卡 resolve；先核对 `Package.resolved` 与新依赖声明是否一致。
10. **swiftlint 大面积格式问题**：不要手工逐行改格式污染 diff；用 `swiftlint --fix` 并把格式修复与逻辑修改分开提交。

## ⑥ 安全/隐私声明位置

- `Info.plist`：`NS*UsageDescription`（相机/定位/麦克风/相册等用途描述，缺失即 crash）、`CFBundleURLTypes`（URL Scheme）。
- `*.entitlements`：推送、Keychain、iCloud 等能力声明。
- 第三方 SDK：Apple 隐私清单 `PrivacyInfo.xcprivacy`（含 Required Reason API 声明）——SPM 依赖目录或 Pods 里逐个确认；上架前在 App Store Connect 还需填数据收集问卷（人工项）。
