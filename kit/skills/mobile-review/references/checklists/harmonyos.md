# HarmonyOS 审查清单（ArkTS / ArkUI）

| 检查什么 | 为什么 | 怎么查 |
|---|---|---|
| `@State` 只观察第一层：嵌套对象属性变更不触发刷新（需 `@Observed`+`@ObjectLink`） | 改了值 UI 不更新，是最常见 ArkUI bug | 找 `@State` 复杂类型，改深层字段即报 |
| `@Prop`（单向）与 `@Link`（双向）用反 | 该回传的没回传，或父组件被意外覆盖 | 对照数据流意图与装饰器方向 |
| `@Watch` 回调里再修改被监听状态 | 死循环或刷新风暴 | 找 @Watch 装饰的属性，追回调中的赋值 |
| 组件资源释放：`aboutToDisappear` 中注销事件/关闭定时器 | 页面销毁后回调仍触发崩溃 | 找 aboutToAppear 中的注册，配对 aboutToDisappear |
| UIAbility 生命周期：`onCreate`/`onForeground`/`onBackground`/`onDestroy` 中资源申请与释放对位 | 后台驻留资源被系统回收或耗电 | 读 Ability 入口，列资源表逐项核对 |
| UIAbility 与 ExtensionAbility 的选择合理（别把后台逻辑塞进 UIAbility） | 类型选错导致进程模型与预期不符 | 看新建 Ability 的 type 与用途 |
| `module.json5` 的 `requestPermissions` 与代码实际调用的权限 API 匹配 | 多声明审核被拒，少声明运行失败 | 对照权限表与 `requestPermissionsFromUser` 调用点 |
| 权限级别匹配：system_basic/ACL 权限普通应用不可用 | 签名不满足时安装/运行失败 | 查每个权限的 grantMode 与可用级别 |
| hvigor 构建：签名配置（debug/release 证书、Profile）、buildModeHelper 参数 | 签名错导致真机安装失败 | 看 build-profile.json5 diff 与签名文件引用 |
| API 版本门控：`canIUse` / compatibleSdkVersion 与新 API 调用匹配 | 低 API 设备运行崩溃 | 找新 API 调用点，确认 canIUse 包裹 |
| 资源引用正确：`$r('app.xxx')`/`$rawfile` 与 base/zh_CN 目录覆盖 | 缺语言资源显示 key 或英文兜底 | 对照新增 string 资源与 i18n 目录 |
| 深色模式资源（dark 目录）与硬编码颜色 | 深色下白底黑字不可读 | grep 十六进制颜色硬编码，确认走 resource |
| 页面路由参数：router/NavPathStack 传参与取参类型一致、未知参数防御 | 取参强转失败崩溃 | 找 pushUrl/router 调用与目标页解析配对 |
| Worker/TaskPool 线程与 UI 线程的通信（消息序列化、线程销毁） | 跨线程传不可序列化对象崩溃 | 找 ThreadWorker 使用点，确认 postMessage 内容与 terminate |
| ArkTS 语法约束：不允许 any/unknown 滥用、禁运行时动态改对象结构 | ArkTS 编译约束比 TS 严，直接编译失败 | 看 .ets 新增代码是否绕过类型系统 |
| 卡顿与渲染：for 循环里频繁 setState 风格的逐项刷新、超长列表未用 LazyForEach | 全量刷新导致掉帧 | 找 ForEach 渲染长列表，确认 LazyForEach + 键值生成 |
