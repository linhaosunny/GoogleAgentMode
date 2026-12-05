# Android 审查清单（Java / Kotlin）

| 检查什么 | 为什么 | 怎么查 |
|---|---|---|
| Activity/Fragment Context 被静态字段、单例、长命对象持有 | Context 泄漏是最常见 Android 内存泄漏 | 找 `companion object`/`static`/单例构造参数中的 Context，确认用 applicationContext |
| 匿名 Handler/Runnable/Thread 隐式持有外部类 | 延迟消息期间 Activity 无法回收 | 找 `Handler()`、`postDelayed`，确认静态内部类 + WeakReference 或及时 removeCallbacks |
| 广播/ContentObserver/Listener 注册后注销（onDestroy/onStop 配对） | 残留 receiver 导致泄漏与重复回调 | 找 registerXxx 与 unregisterXxx 配对，且放对生命周期方法 |
| 主线程网络/磁盘 IO（`NetworkOnMainThreadException`、StrictMode 违规） | ANR 与掉帧 | 找 OkHttp 同步 execute、SharedPreferences 大量写入、ROOM 主线程查询 |
| 运行时权限流程：API 23+ 用 `checkSelfPermission`/`requestPermissions`，不做编译期假设 | 危险权限必须动态申请，漏了直接拒绝执行 | 找 Manifest 中 dangerous 权限，对照代码申请调用点 |
| 权限被拒后的降级路径存在 | 只处理"同意"分支会在拒绝时白屏/崩溃 | 追 onRequestPermissionsResult 的 denied 分支 |
| minSdk 门控：新 API 调用点用 `Build.VERSION.SDK_INT` 判断 | 低版本设备崩溃（Call requires API level） | 对照 minSdk 与调用 API 的 @RequiresApi；lint NewApi 报警即 P1 |
| R8/ProGuard：反射、序列化、JNI、WebView JS 桥类的 keep 规则 | release 混淆后 NoSuchMethod/字段名错乱 | 找 `Class.forName`、Gson/JSON 字段映射、@JavascriptInterface，确认 keep |
| 布局嵌套深度与过度绘制（深层 LinearLayout、多余背景） | 低端机 measure/layout 耗时、掉帧 | 读新布局 XML，嵌套 >4 层或双重背景即提示 |
| 资源限定符完整（-zh/-night/-hdpi 等缺失导致默认值外溢） | 缺语言/夜间资源在对应设备显示错误 | 对照新增 string/drawable 与 values-* 目录 |
| WorkManager 任务在用户退出后的预期行为（应取消的没取消） | 周期任务在登出后继续跑，耗电与数据错乱 | 找 enqueue 调用点，确认登出/退出路径有 cancel |
| Service：前台服务类型声明（`foregroundServiceType`）、`onTaskRemoved` 清理 | targetSdk 31+ 前台服务必须声明类型；滑动清除后任务残留 | 对照 Manifest service 声明与 startForeground 调用 |
| Activity 重建（旋转/进程恢复）状态保存（ViewModel + onSaveInstanceState） | 旋转丢状态是高频用户可见 bug | 找 mutable UI 状态字段，确认 ViewModel/instanceState 覆盖 |
| Intent extra 类型不匹配与空 extra 防御（`getSerializableExtra` 强转） | 第三方/深链传入异常 extra 直接崩溃 | 找 intent 解析点，确认 null 检查与类型安全 |
| WebView 安全：`setJavaScriptEnabled` 最小化、addJavascriptInterface 暴露面、文件访问 | JS 桥可被加载页面注入调用 | 读 WebSettings 配置与 JS 桥方法列表 |
| Bitmap 内存：大图降采样、及时 recycle（或交由 Glide/Coil 生命周期） | 手动管理不当积累 OOM | 找 BitmapFactory.decode 与 ImageView 绑定，确认走图片库或降采样 |
| targetSdk 升级的行为变更适配（精准闹钟、前台服务、照片权限等） | 每次升 targetSdk 都有强制行为变化 | diff 中 targetSdk 变更必须附行为变更核对说明 |
