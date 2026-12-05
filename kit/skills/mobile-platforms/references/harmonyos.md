# HarmonyOS 平台参考（确认平台是 HarmonyOS 再读这份）

> 设备/模拟器操作（Emulator CLI 启动、登录物料、端口漂移、3D 渲染限制、自动化验收脚本）优先用 `harmonyos-emulator-dev` 技能，本文件不重复其细节。

## ① 识别信号

- 决定性：根目录 `build-profile.json5`、`oh-package.json5`、`hvigorfile.ts`。
- 辅助：`entry/src/main/module.json5`、`*.ets`（ArkTS 源码）、`hvigorw` 包装脚本、`oh-package-lock.json5`。

## ② 典型工程结构与"去哪找"

| 找什么 | 去哪 |
|--------|------|
| 入口 | `entry/src/main/ets/entryability/EntryAbility.ets`（UIAbility 生命周期入口） |
| 路由 | 页面清单 `entry/src/main/resources/base/profile/main_pages.json`；页面在 `entry/src/main/ets/pages/`；应用内跳转用 `router` / `Navigation` |
| 资源 | `entry/src/main/resources/`（`base/element/string.json` 等）、`rawfile/`（原样打包文件） |
| 权限声明 | `entry/src/main/module.json5` 的 `requestPermissions` |
| 环境配置 | 根 `build-profile.json5`（签名 signingConfigs / 产品配置）、`AppScope/app.json5`（bundleName/versionCode）、`oh-package.json5`（依赖）、DevEco 生成的本地路径配置文件（字段名需核实） |
| 测试目录 | `entry/src/test/`（本地单元测试）、`entry/src/ohosTest/`（设备侧 instrumentation） |

## ③ 构建 / 测试 / lint / 依赖锁（与 mobile-guard P0 对齐，实际关卡以 `gate list` 为准）

| 用途 | 命令 | 说明 |
|------|------|------|
| 构建 | `./hvigorw assembleHap` | HAP 产物默认在 `entry/build/<产品>/outputs/` 下； hvigor 参数随版本变化，拿不准先 `./hvigorw tasks` 列实际可用 task 核实，不要照抄网上命令 |
| 测试 | `./hvigorw test` | task 名以项目实际配置为准（`./hvigorw tasks` 核实）；设备侧测试走 ohosTest，具体命令需核实 |
| lint | `codelinter` | DevEco 命令行工具链自带；具体参数与调用方式需核实（IDE 内 Code Linter 亦可出报告） |
| 依赖锁 | `oh-package-lock.json5` | ohpm 生成，入库且不要手改；依赖变更后由工具更新 |

## ④ 设备与调试（命令行兜底；模拟器整体流程优先用 `harmonyos-emulator-dev` 技能）

```bash
HDC=/Applications/DevEco-Studio.app/Contents/sdk/default/openharmony/toolchains/hdc   # DevEco 自带，机器无独立安装时用这个路径
"$HDC" list targets                                    # 列设备；模拟器形如 127.0.0.1:<port>，真机为序列号
"$HDC" -t <target> install -r <路径/app-signed.hap>    # 装 HAP（-r 覆盖装；报 9568322 是签名被拒，见坑 6）
"$HDC" -t <target> shell "aa start -a EntryAbility -b <bundle名>"   # 启动 Ability
"$HDC" -t <target> hilog > /tmp/hilog.log              # 日志整段导出后本地 grep（不要依赖终端实时滚屏）
"$HDC" -t <target> shell "snapshot_display -f /data/local/tmp/shot.jpeg"
"$HDC" -t <target> file recv /data/local/tmp/shot.jpeg ./shot.jpeg  # 截屏拉回本机
"$HDC" -t <target> shell "aa force-stop <bundle名>"    # 强停
```

多设备（模拟器 + 真机）并存时所有写操作务必带 `-t <target>`。

## ⑤ Agent 常见坑

1. **hvigor 参数随版本变**：构建/测试 task 名先 `./hvigorw tasks` 核实；参考 Emulator 6.0→6.1 CLI 大改的教训，旧参数可能静默退出 exit 0 而不报错。
2. **模拟器命令行启动被 SN 校验挂死**：日志见 `can not read uuid file` 即缺华为账号登录物料（需在 DevEco Device Manager 登录一次），无法绕过——先确认再排查，别在伪造物料上浪费时间。
3. **Emulator CLI 参数形态敏感**：6.1.x 是 `-start/-instancePath/-imageRoot/-hdcPort`（驼峰大小写敏感）；旧参数组合静默退出，`Emulator -help` 看实际接受参数。
4. **崩溃自愈端口漂移**：宿主崩溃约 20 秒后自动重启实例，hdc 端口会变（如 15556→5555）；复用逻辑要写"接受任意 `127.0.0.1:*`"，不要写死端口。
5. **console.log 不回传 hilog**：JSVM worker（Cocos 等引擎）里 `console.log` 不进 hilog，`console.error` 才会——排查"应用日志没有输出"先想到这条。
6. **HAP 安装失败 `9568322`**：签名校验被拒，本地自签不被接受，用 DevEco 自动签名（华为账号）重出包；引导刚完成时 bm 服务未就绪会装失败，隔 5 秒重试（最多 6 次）。
7. **非 ASCII 路径**：hdc/hvigor 对含中文/空格路径不友好，HAP 先拷到纯 ASCII 路径再装。
8. **模拟器 3D 渲染缺陷**：express_gpu 无法正确跑 3D 着色器（崩溃签名 `egl_context real share context is NULL`，或黑底白色无纹理形状）；应用 hilog 显示逻辑已执行完即应用无罪。模拟器适用面 = 安装/启动/生命周期/权限/2D 验证；画面结论以真机或 web 载体为终审。
9. **权限声明了但没生效**：`module.json5` 写了 `requestPermissions` 只是第一步，敏感权限还需应用内动态请求；ACL 级权限与证书配置的关系需核实，不要假设声明即授权。
10. **qemu.log 轮转**：express_gpu 刷 `gl error` 会让 qemu.log 按 10MB 轮转（旧内容进 `qemu.1.log`），按行号差统计"新增错误数"会得到反常小值。

## ⑥ 安全/隐私声明位置

- `entry/src/main/module.json5`：`requestPermissions`（权限名 + reason + usedScene）。
- `AppScope/app.json5`：bundleName、版本、图标标签。
- 签名材料：根 `build-profile.json5` 的 `signingConfigs`（含证书路径/密码，**不入库**，本地生成）。
- 第三方 SDK：`oh-package.json5` 依赖清单 + `entry/oh-package.json5` 模块级依赖，逐个确认是否带数据收集能力。
