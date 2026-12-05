# iOS 审查清单（Swift / SwiftUI / UIKit）

| 检查什么 | 为什么 | 怎么查 |
|---|---|---|
| 闭包强捕获 self 造成循环引用（无 `[weak self]`） | VC/VM 泄漏，页面反复进出内存涨 | 找逃逸闭包、网络回调、动画块中的 `self.`，确认捕获列表 |
| delegate 属性必须是 `weak` | delegate 回指持有者是最常见环 | 找 `protocol` 声明旁的属性，确认 `weak var` 且协议限定 AnyObject |
| Timer / NotificationCenter / KVO / DispatchSource 未注销 | 挂在 runloop/notification center 上永不释放 | 找 add/schedule 调用，配对 invalidate/removeObserver |
| 主线程阻塞：同步网络、大文件磁盘 IO、长循环 | 卡死主线程掉帧/ watchdog 杀进程 | 找 `Data(contentsOf:)`、同步 URLSession、信号量 wait；确认在后台队列 |
| UI 操作是否都在主线程（UIKit/SwiftUI 刷新） | 后台刷 UI 崩溃或 undefined behavior | 追网络回调线程 → UI 赋值路径，确认 DispatchQueue.main |
| Info.plist 用途声明与实际申请权限一致（相机/相册/定位/麦克风/蓝牙等） | 缺声明直接崩溃、审核被拒 | 对照代码里请求的权限 API 与 `NS*UsageDescription` 键逐条匹配 |
| 新增后台能力是否声明且必要（`UIBackgroundModes`） | 多余声明审核被拒，误用电耗 | 看 Info.plist diff 与后台任务代码是否对应 |
| 部署目标与 `#available`/`@available` 门控一致 | 低版本系统调用新 API 直接崩溃 | 找新 API 调用点，向上追是否被 `if #available` 包裹 |
| Auto Layout 约束冲突或歧义（缺失 anchor、冲突优先级） | 运行时 breaking constraint 日志、布局跳动 | 静态读约束组合：垂直/水平链是否闭合、ambiguous 即报 |
| 安全区处理：刘海、底部 home indicator、键盘 | 内容被刘海/键盘遮挡 | 找硬编码 20/44/34 边距，确认用 `safeAreaLayoutGuide`/`safeAreaInsets` |
| SwiftUI 状态属性用对：`@State`/`@StateObject`/`@ObservedObject`/`@EnvironmentObject` | 用错导致状态丢失或重复创建（`@ObservedObject` 存引用、`@StateObject` 建实例） | 看属性初始化方式：`StateObject(wrappedValue:)` 里建实例，其余只传引用 |
| SwiftUI body 内不得有副作用（打印、写入、改状态） | 视图重算次数不可控，可能死循环 | 读 body 体，出现赋值/网络/文件操作即报 |
| NotificationCenter observer 在 deinit 移除（iOS 9 前必须，block 形式必须） | block observer 手动移除否则泄漏 | 找 `addObserver(forObject:...)` 配对 remove |
| 大图解码与缓存（UIImage 直接解码原图、无降采样） | 一张 4000px 图可占几十 MB 内存 | 找 `UIImage(named:/contentsOfFile:)` 加载大资源，确认 downsample |
| `@objc`/KVO/反射成员的 R8 之外的 strip 风险（Swift 符号、ObjC category） | 混淆/裁剪后运行时找不到方法 | 确认反射调用的成员有保留配置 |
| App 生命周期处理：`scenePhase`/`willResignActive` 时暂停网络与计时 | 后台继续跑被系统统计为异常耗电 | 找计时器/轮询启动点，确认有生命周期挂钩 |
| 键盘遮挡处理（TextField/TextView 是否监听 keyboard notifications） | 键盘弹起盖住输入框 | 找输入控件所在布局，确认 `keyboardLayoutGuide` 或通知调整 |
