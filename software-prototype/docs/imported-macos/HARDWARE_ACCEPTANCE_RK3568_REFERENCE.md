# RK3568 工程样机验收手册

## 1. 适用范围

本手册用于供应商集成的 RK3568、8 GB RAM、128 GB 存储、Android 13 / API 33、
800×1280 竖屏工程样机。验收 App 的包名是 `com.ai3dcompanion.acceptance`，它是
内部工程工具，不是生产设备 App。样机没有 HDMI 不阻塞本机显示验收；正式安装和
报告带出路径是 U 盘。

验收分为三层，结论不可互相替代：

1. Android smoke 验证 APK 构建、安装、启动和 Debug 诊断读取。
2. App 自动报告验证可由 Android API 观测的检查和指标。
3. 操作员审核物理画面、麦克风、左右声道、BLE、温升和稳定性，并作出独立记录。

任何 smoke 输出都固定为 `physical_acceptance=false`。自动 `pass` 也不是采购决定，
不能据此批准量产或硬件冻结。

## 2. 前置条件与数据记录

每次正式样机测试前记录：

- 供应商名称；
- 唯一样机 ID；
- 板卡型号与固件版本；
- APK commit 与版本；
- 操作员、地点、开始时间和测试目的；
- 主机、样机和测试网络条件。

报告和备注不得包含 API Key、Token、Cookie、Wi-Fi 密码、完整对话或原始录音。
开发后端只能运行在隔离的工程网络中，不得直接暴露到公网。

App 的正式目标门禁同时检查：操作员板卡型号为 RK3568、运行时 board/product
包含 RK3568、Android 13 / API 33、8 GB 内存档、128 GB 存储档，以及 800×1280
或旋转后的 1280×800 物理显示模式。缺少运行时证据应为 `not_run`，明确不匹配应为
`failed`；说明书、包装文字或供应商口头承诺不能自动产生通过结果。

现有供应商接口资料目录名称和部分文档标题仍写有 RK3588。它们只能作为待验证线索，
不能默认与 RK3568 固件兼容。本任务不启用 OTA、重启/关机、静默安装、ADB 开关、
GPIO 输出或网络修改等高风险厂商接口；需要时应在真实 RK3568 上逐项做权限和回滚评审。

## 3. 构建 Debug APK

macOS/Linux：

```bash
cd "/path/to/ai-companion/software-prototype/device-android"
export JAVA_HOME="/Applications/Android Studio.app/Contents/jbr/Contents/Home"
export ANDROID_HOME="$HOME/Library/Android/sdk"
export ANDROID_SDK_ROOT="$ANDROID_HOME"
./gradlew --no-daemon testDebugUnitTest lintDebug assembleDebug
```

Windows：

```powershell
cd "C:\path\to\ai-companion\software-prototype\device-android"
.\gradlew.bat --no-daemon testDebugUnitTest lintDebug assembleDebug
```

APK 生成位置：

```text
device-android/app/build/outputs/apk/debug/app-debug.apk
```

## 4. 制作与使用 U 盘离线安装包

macOS/Linux：

```bash
cd "/path/to/ai-companion/software-prototype"
PYTHON=/path/to/python3.12 ./scripts/Build-Rk3568UsbBundle.sh
```

Windows：

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File ".\scripts\Build-Rk3568UsbBundle.ps1"
```

脚本先运行 `testDebugUnitTest`、`lintDebug` 和 `assembleDebug`，再在
`device-android/app/build/distributions/rk3568-acceptance-usb/` 生成：

- `RK3568-Acceptance-debug.apk`；
- `SHA256SUMS.txt`；
- `安装说明.txt`；
- `reports/README.txt`。

同目录还会生成 `rk3568-acceptance-usb.zip`。复制到 U 盘前必须核对 SHA-256，
复制时保留完整目录结构。样机文件管理器首次侧载时，只对该文件管理器临时允许
“安装未知应用”，安装后立即关闭。该产物是 Debug APK，不是生产签名发布包，包内
固定声明 `physical_acceptance=false`。打包器会通过 SDK `aapt2` 拒绝旧的
0.1.0/RK3588 APK，只接受包名 `com.ai3dcompanion.acceptance`、versionCode 2、
versionName 0.2.0、标签 `RK3568 Acceptance` 且可调试的 APK。

## 5. 启动本地后端

后端必须先在工程电脑的 `127.0.0.1:8787` 就绪。macOS/Linux 推荐：

```bash
cd "/path/to/ai-companion/software-prototype"
PYTHON=/path/to/python3.12 ./scripts/Start-Prototype.sh
```

模拟器访问主机后端时使用：

```text
http://10.0.2.2:8787
```

真实 RK3568 不能使用 `10.0.2.2`。当前开发后端只监听 `127.0.0.1:8787`，U 盘
离线包不包含后端，也不会自动开放局域网访问。因此真实样机的后端连通性检查应保持
`blocked`/失败并如实记录；若后续需要局域网后端，必须单独设计认证、访问控制和
防火墙边界，不能仅把监听地址改为 `0.0.0.0`。

## 6. 一键 smoke

保持后端和一台 Android 模拟器/设备在线。未指定 serial 时必须恰好一台设备处于
`device` 状态；多设备环境必须显式指定。

macOS/Linux：

```bash
cd "/path/to/ai-companion/software-prototype"
PYTHON=/path/to/python3.12 ./scripts/Run-AndroidAcceptanceSmoke.sh
```

指定设备：

```bash
PYTHON=/path/to/python3.12 ./scripts/Run-AndroidAcceptanceSmoke.sh --serial emulator-5554
```

Windows：

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File ".\scripts\Run-AndroidAcceptanceSmoke.ps1"
```

指定设备：

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File ".\scripts\Run-AndroidAcceptanceSmoke.ps1" -Serial "RK3568-01"
```

脚本依次检查工具链和后端、运行 `assembleDebug`、执行 `adb install -r`、启动
`MainActivity`，并在最多 30 秒内通过 Debug `run-as` 读取
`files/diagnostics/latest.json`。成功结果必须包含：

```json
{
  "schema_version": "android.acceptance.smoke.v1",
  "ok": true,
  "physical_acceptance": false
}
```

smoke 只证明软件安装和首帧诊断通路，不证明物理显示、音频、BLE 或散热通过。

## 7. 手动安装与启动

当一键脚本失败时，用以下命令定位阶段：

```bash
adb devices -l
adb -s SERIAL install -r device-android/app/build/outputs/apk/debug/app-debug.apk
adb -s SERIAL shell am force-stop com.ai3dcompanion.acceptance
adb -s SERIAL shell am start -W -n com.ai3dcompanion.acceptance/.MainActivity
adb -s SERIAL shell run-as com.ai3dcompanion.acceptance cat files/diagnostics/latest.json
```

不要在多设备环境中省略 `-s SERIAL`。

## 8. App 配置与权限

在全屏测试画面上保持手指不移动并长按五秒，打开工程验收面板：

1. 选择“配置”。
2. 填写后端地址、设备 ID、供应商、样机 ID、板卡型号和固件版本。
3. 选择“请求麦克风与蓝牙权限”，确认 Android 权限结果。
4. 缺少权限时不要手工改写报告；对应检查应保持 `blocked`。

报告导出使用系统 `ACTION_CREATE_DOCUMENT` 文件选择器，只复制操作员明确选择的
JSON。无 ADB 的正式样机应在文件选择器中进入 U 盘的 `reports` 目录，保留唯一
run ID 文件名后保存。Debug 环境也可读取报告目录：

```bash
adb -s SERIAL shell run-as com.ai3dcompanion.acceptance ls files/reports
adb -s SERIAL shell run-as com.ai3dcompanion.acceptance cat files/reports/RUN_ID.json > RUN_ID.json
```

## 9. 快速验收

在操作面板选择“开始快速验收”。显示阶段持续 30 分钟，期间不要切换 App、熄屏或
人为调整系统时间。检查以下内容：

- 冷启动到首帧不超过 45 秒，且不需要触摸或遥控器；
- 实际分辨率、刷新率、FPS、帧停顿和全屏状态有证据；
- 动画无黑屏、破图、持续撕裂或退出全屏；
- 正常说话有非零输入且不持续削波；
- 左右声道可独立辨识，音量调节有效且无爆音、卡顿；
- Wi-Fi 可到达工程后端，恢复网络后 60 秒内重连；
- BLE 权限、适配器和要求的扫描/广播操作有真实结果；
- `avatar_state` 和 mock `audio_tts` 命令只执行一次并在完成后确认；
- 报告中的设备、板卡、固件、Android、内存、存储、显示和 APK 标识完整。

物理画面和音质必须由操作员单独记录。模拟器上的对应项只能是 `blocked` 或
`not_run`。

## 10. 8 小时稳定性验收

快速验收及人工画面/音频检查通过后，选择“开始 8 小时稳定性验收”：

- 保持正式供电、显示、网络和规定环境温度；
- 十分钟预热后建立内存基线；
- App 不得崩溃、无响应、退出全屏或要求人工恢复；
- Android thermal status 不得达到 `SEVERE` 或更高；
- 结束时内存不得超过预热基线 20%，也不得持续无界增长；
- 热状态严重时必须先保存报告，再停止压力负载；
- 网络、权限、音频、命令和温升错误必须出现在报告中。

中途取消会生成停止报告，不能当作通过结果。断电或进程死亡后必须保留崩溃和开机
证据，不能用随后一次手动启动覆盖正式结果。

## 11. 72 小时硬件冻结门槛

快速验收和 8 小时稳定性验收均通过后，才可安排 72 小时耐久测试。72 小时内使用
与目标产品一致的显示、动画、周期音频和网络负载，持续保留电源、环境温度和异常
时间点。未完成 72 小时测试不得冻结硬件设计。

## 12. 失败解释与处置

- `failed`：已执行且观察值不满足标准，修复后必须新建一次运行；
- `blocked`：权限、固件策略、环境或模拟器使检查无法成立；
- `not_run`：未执行或公共 Android API 无法提供可信证据；
- `boot_activity_start_blocked`：固件/Android 阻止后台启动 Activity；
- `command_runtime_unavailable`：命令服务在 30 秒内没有获得渲染执行目标；
- `thermal_severe`：严重温升安全停止；
- `emulator_physical_acceptance_blocked`：模拟器禁止产生物理通过结论。

失败后保存原始报告、APK commit、样机/固件 ID 和必要的脱敏日志。禁止编辑原报告
伪造通过；修复后创建新的 run ID。自动通过只是一项工程证据，最终采购决定必须由
授权人员结合供应商资料、物理检查、成本和可靠性独立作出。
