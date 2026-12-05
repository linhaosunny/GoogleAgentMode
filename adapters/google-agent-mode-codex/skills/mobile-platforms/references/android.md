# Android 平台参考（确认平台是 Android 再读这份）

## ① 识别信号

- 决定性：`settings.gradle(.kts)` + 模块 `build.gradle(.kts)`（应用模块含 `com.android.application` 插件）。
- 辅助：`AndroidManifest.xml`、`gradlew`、`*.kt` / `*.java`、`gradle.lockfile`、`gradle/libs.versions.toml`。
- 注意：Flutter/RN 仓也带 android/ 目录；判定要看用户任务目标，不要只看目录名。

## ② 典型工程结构与"去哪找"

| 找什么 | 去哪 |
|--------|------|
| 入口 | `app/src/main/AndroidManifest.xml` 里带 `LAUNCHER` intent-filter 的 Activity；代码在 `app/src/main/java/<包名>/` |
| 路由 | 单 Activity 架构：Jetpack Navigation（`nav_graph.xml` / `NavHost`）；多 Activity：每个都在 Manifest 注册；deep link 在 intent-filter |
| 资源 | `app/src/main/res/`（`layout/` `values/strings.xml` `drawable/`）、`app/src/main/assets/` |
| 权限声明 | `app/src/main/AndroidManifest.xml` 的 `<uses-permission>`；运行时权限还需代码动态申请 |
| 环境配置 | `local.properties`（`sdk.dir`，不入库）、`gradle.properties`、模块 `build.gradle(.kts)` 的 buildTypes/flavors、`gradle/libs.versions.toml`（版本目录） |
| 测试目录 | `app/src/test/`（JVM 单元测试）、`app/src/androidTest/`（instrumented） |

## ③ 构建 / 测试 / lint / 依赖锁（与 mobile-guard P0 对齐，实际关卡以 `gate list` 为准）

| 用途 | 命令 | 说明 |
|------|------|------|
| 构建 | `./gradlew assembleDebug` | 产物在 `app/build/outputs/apk/debug/` |
| 单元测试 | `./gradlew testDebugUnitTest` | 报告在 `app/build/reports/tests/`；单类：`--tests "com.x.Y"` |
| lint | `./gradlew lintDebug` | 报告在 `app/build/reports/lint/`；release 上架有 lint vital 检查 |
| 依赖锁 | `gradle.lockfile` | 需项目启用 dependencyLocking 才会生成（build 脚本 `dependencyLocking { lockAllConfigurations() }`，具体以项目脚本为准，拿不准需核实）；入库且不要手改 |

## ④ 设备与调试（命令行兜底；优先用 `android-dev` 技能）

```bash
adb devices                                          # 列设备（模拟器 emulator-5554 起，真机为序列号）
adb install -r app/build/outputs/apk/debug/app-debug.apk   # 装包（-r 保留数据）
adb shell am start -n <包名>/.<MainActivity>          # 启动
adb shell pm grant <包名> android.permission.CAMERA   # 调试免弹窗授权（仅 debug 包）
adb logcat -d --pid=$(adb shell pidof <包名>)         # 导应用日志；-d 是 dump 后退出
adb exec-out screencap -p > /tmp/shot.png            # 截屏
adb shell am force-stop <包名>                        # 停止应用
```

多设备并存时所有命令带 `-s <serial>`，避免误操作真机。

## ⑤ Agent 常见坑

1. **Gradle daemon 陈旧**：玄学失败先 `./gradlew --stop` 再跑；CI 建议加 `--no-daemon`。
2. **SDK 路径**：报 `SDK location not found` → 建 `local.properties` 写 `sdk.dir=<SDK 路径>`；`ANDROID_HOME` 只是兜底。
3. **JDK 版本不匹配**：AGP 8.x 需 JDK 17；报 `Unsupported class file major version` 先查 `JAVA_HOME`，不要升级 Gradle 硬试。
4. **minSdk 不匹配**：装到低版本设备报 `INSTALL_FAILED_OLDER_SDK`；调 minSdk 是产品决策，不要为了让某个设备装上而随手改。
5. **AndroidX 未启用**：`gradle.properties` 缺 `android.useAndroidX=true` → 依赖冲突；这是新项目标配。
6. **wrapper 缺失**：`./gradlew` 不存在或无执行权限 → `chmod +x gradlew`；连 wrapper 都没有时 `gradle wrapper --gradle-version <项目要求的版本>`（版本以项目为准）。
7. **单测误用 Android 依赖**：`app/src/test/` 是 JVM 测试，用不了真实 `Context`（除非 Robolectric）；需要设备的一律放 `androidTest`。
8. **lint 为 release 卡壳**：上架检查走 `lintVitalRelease`；报错要按 lint.xml 白名单逐条处理，禁止为变绿整体关 lint。
9. **KAPT/KSP 缓存**：生成代码（Room/Hilt）报找不到符号，先 `./gradlew clean` 再跑；KSP 版本必须与 Kotlin 版本配套。
10. **多设备误操作**：adb 命令不带 `-s` 会打到"唯一"设备上——接入真机+模拟器时没有"唯一"，务必显式 `-s`。

## ⑥ 安全/隐私声明位置

- `app/src/main/AndroidManifest.xml`：`<uses-permission>`；敏感权限（定位/相机/麦克风）还要运行时申请逻辑。
- 备份与数据提取：`android:dataExtractionRules`（API 31+）/ `android:fullBackupContent`。
- 网络安全：`network_security_config.xml`（明文流量白名单）；release 包严禁残留 debug 明文放行。
- debug 变体：`app/src/debug/AndroidManifest.xml` 可能多开权限（如 INTERNET），只进 debug 包——发布前确认 release 清单干净。
