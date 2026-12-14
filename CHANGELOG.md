# 更新日志

本项目的重要变更都会记录在此文件中。

记录格式参考 Keep a Changelog。
本项目遵循语义化版本规范。

## [1.3.1] - 2026-12-14

### 新增
- 新增 macOS 原生文件/文件夹拖放模块（`drop_target.py`，纯标准库 `ctypes + Objective-C Runtime`），支持将文件夹直接拖入路径栏，并支持分页切换自动同步热区显隐。
- 新增「自动监控」与「手动校验」双分页（`ttk.Notebook`）及底部共享「校验任务」和「日志」面板，启动默认进入「自动监控」分页。

### 变更
- 统一 macOS 原生 `aqua` 界面风格与 `systemWindowBackgroundColor` 底色，消除任务区色差。
- 「手动校验」分页路径栏调整为第 1 行「素材卡路径」、第 2 行「目标路径」。
- 「无 MHL 时检查目标目录对应文件」默认改为勾选，并支持旧配置平滑迁移（`config_version: 2`）。
- 精简操作按钮栏：移除「清空日志」按钮，将「清除已完成」置于末尾。
- `build_mac_app.sh` 自动优先选择带 Tk ≥ 8.6 的 Python 环境；`build_app.spec` 补齐外置盘与网络卷访问权限说明。

## [1.3.0] - 2026-12-11

### 修复
- 【P0】严格校验 MHL 哈希：读卡失败（`xxh64be` 为 `None`）或 MHL 缺少 `XXH64BE` 一律判定未通过并明确标注原因，绝不因大小一致误判通过；`_compare_card_to_entries` 默认改为 `require_hash=True`。
- 修复手动模式添加卡时无视设置中「无 MHL 时检查目标目录对应文件」开关的问题。
- 重构 GUI 自动监控线程：改用 `queue.Queue` + `threading.Event` 实现线程安全与秒停，增加新卷挂载防抖等待，避免跨线程调用 `root.after()` 及重复监控线程竞争；CLI 监控透传 `stop_check`。
- 统一 MHL XML 解析（兼容 MHL 1.x、无命名空间与 ASC MHL 2.0），明确区分大端 `xxhash64be`/`xxh64` 与小端 `xxhash64`，并在多 MHL 未完全匹配时选择最接近的清单生成失败报告。
- 修复滚轮全局绑定导致详情/设置弹窗滚动时误滚主窗口卡片列表的问题。
- 报告写入桌面权限失败时自动回退至 `~/Library/Logs/DITCardVerify/reports/`，避免推翻已通过的校验结果。

### 新增
- 进度显示增加阶段提示（扫描卡内文件 / 比对 MHL 清单 / 校验目标目录 / 正在安全卸载）、实时读写速度与预计剩余时间（ETA）。
- 补齐 macOS 通知实现（`osascript display notification`）并尊重 `--no-notify` / `send_notification` 开关。
- 新增 GUI 配置持久化（`~/Library/Application Support/DITCardVerify/config.json`）、详情弹窗「打开报告所在目录」按钮与窗口关闭优雅退出。
- 自动监控自动排除包含当前目标路径的目标盘卷以及 `Recovery`/`Preboot`/`Update`/`VM` 等系统卷。
- 补充标准库 `unittest` 自动化测试套件（`tests/test_dit_verify.py`）。

### 变更与清理
- 保持默认仅扫描 5 种素材格式（`.mov`/`.mp4`/`.mxf`/`.wav`/`.mp3`）。
- 移除仓库内提交的 `xxhash/`、`xxhash-3.6.0.dist-info/` 及未使用的 `icon_brick.icns`，完善 `.gitignore`。
- `build_mac_app.sh` 末尾新增 ad-hoc `codesign` 签名与验签步骤。

## [1.2.2] - 2026-04-03

### 新增
- 新增无 `MHL` 时按 `目标路径/卡名` 对应文件现算哈希的兜底校验能力。
- 新增自动监控模式下校验通过后可选自动退卡功能。

### 变更
- 统一过滤 macOS 隐藏文件和隐藏目录，目录扫描与清单解析规则保持一致。
- 校验报告和 GUI 详情现在会明确标注当前结果来自 `MHL` 还是目标目录现算哈希。
- 重构 GUI 顶部工具栏：默认模式改为自动监控，设置项集中到独立弹窗，自动退卡默认开启，无 `MHL` 时的目标目录兜底校验改为由开关控制。

## [1.2.1] - 2026-03-26

### 变更
- 将圆角应用图标背景更新为与 `PRRelink` 一致的更深蓝色。
- 简化 macOS 打包脚本，移除自动启动自检步骤。
- macOS `.app` 文件名现在会包含完整的补丁版本号。

## [1.2.0] - 2026-03-25

### 修复
- 修复 Xsan 环境下的路径匹配问题。

## [1.1.0] - 2026-03-25

### 变更
- 优化校验逻辑。
- 更新应用图标和应用名称。

## [1.0.0] - 2026-03-25

### 新增
- 发布 DIT 卡校验工具初始版本。
