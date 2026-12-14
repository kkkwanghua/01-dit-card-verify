# 01-DIT Card Verify

DIT 拷卡校验工具（macOS），当前版本 **v1.3.1**。

面向影视/综艺 DIT 工作流：检测到新素材卡插入（或手动指定素材卡路径）时，按「目标路径/卡名」优先匹配 **MHL** 清单做 **XXH64BE** 严格哈希校验，无 MHL 时默认回退至目标目录现算哈希比对；界面与 `02-mediascan` / `03-Premiere Packager` / `04-Video Remux` 统一采用 macOS 原生 `aqua` 主题，提供「自动监控 / 手动校验」双分页并支持 macOS 原生文件夹拖放。

## 主要功能

- **严格 XXH64BE 哈希校验（兼容 Hedge OffShoot）**：
  - 统一解析 MHL 1.x（带命名空间及无命名空间）、ASC MHL 2.0（`<path size="...">` + `<xxh64>`）以及 Hedge `.txt` 日志，明确区分大端 `xxhash64be`/`xxh64` 与小端 `xxhash64`。
  - 读卡 I/O 失败或 MHL 缺少 `XXH64BE` 一律判定未通过并明确标注原因，绝不因文件大小一致误判通过；多 MHL 未完全匹配时自动挑选匹配度最高的清单生成报告。
  - 统一过滤 macOS 隐藏文件与隐藏目录（`.DS_Store`、`._*`、`.Spotlight-V100` 等），默认校验 5 种常见素材格式（`.mov` / `.mp4` / `.mxf` / `.wav` / `.mp3`）。
- **无 MHL 自动兜底比对**：默认勾选「无 MHL 时检查目标目录对应文件」，目标路径下无 MHL 清单时自动对 `目标路径/卡名` 现算 XXH64BE 比对；关闭该开关后无 MHL 将直接判未通过。
- **自动监控与手动校验双分页**：
  - 启动默认进入「自动监控」分页，后台轮询 `/Volumes` 自动排除系统卷（`Macintosh HD`、`Recovery`、`Preboot`、`Update`、`VM`、TimeMachine 等）及目标路径所在盘卷，新卡挂载防抖后自动校验，通过后支持自动安全退卡（`diskutil unmount`）。
  - 「手动校验」分页第 1 行为「素材卡路径」、第 2 行为「目标路径」，支持多卡并行校验，底部共享「校验任务」与「日志」区。
- **macOS 原生拖放与原生界面**：采用纯标准库 `drop_target.py`（`ctypes` + AppKit），支持将文件夹直接拖入路径栏并在分页切换/窗口缩放时自动同步热区显隐；界面统一使用 macOS 原生 `aqua` 与 `systemWindowBackgroundColor` 底色。
- **实时进度、报告与配置持久化**：
  - 实时显示校验阶段（扫描卡内文件 / 比对 MHL 清单 / 校验目标目录 / 正在安全卸载）、读写速度与预计剩余时间（ETA），关闭窗口时优雅中止任务。
  - 校验报告默认写入 `~/Desktop/YYYY-MM-DD/`，权限受限时自动回退至 `~/Library/Logs/DITCardVerify/reports/`，不推翻已通过的校验结果；详情弹窗支持一键「打开报告所在目录」。
  - 自动持久化目标路径与选项至 `~/Library/Application Support/DITCardVerify/config.json`；CLI 支持 macOS 系统通知（`--no-notify` 可关闭）。

## 目录结构

```text
01-dit-card-verify/
├── README.md
├── CHANGELOG.md                 # 完整版本变更记录
├── .gitignore
├── requirements.txt             # 依赖：xxhash
├── version.py                   # 单一版本源
├── gui.py                       # 图形界面主程序（macOS 原生 aqua 主题）
├── verify.py                    # 扫描、比对、报告、监控与通知（CLI 入口）
├── log_parser.py                # MHL 1.x / ASC MHL 2.0 / Hedge 日志解析与匹配
├── hash_utils.py                # XXH64BE 流式哈希计算
├── config_store.py              # GUI 配置持久化
├── drop_target.py               # macOS 原生拖放（ctypes + AppKit）
├── runtime_hook_tk_macos.py     # PyInstaller macOS Tk 环境钩子
├── build_app.spec               # PyInstaller 打包配置
├── build_mac_app.sh             # 一键构建与 ad-hoc 签名脚本
├── icon_rounded.icns            # 应用图标
├── create_rounded_icon.py       # 图标生成脚本
├── icon_assets/                 # 图标源素材
├── tests/
│   └── test_dit_verify.py       # 单元测试（纯标准库 unittest）
└── dist/                        # 构建产物（DIT拷卡校验工具_v*.app），未纳入版本库
```

## 使用

### 使用已构建 .app

构建产物 `DIT拷卡校验工具_v1.3.1.app` 及压缩包未提交到版本库，可在本地用 `./build_mac_app.sh` 重建，或从发布包获取。首次打开如遇 macOS 隔离提示，右键选择「打开」即可。

### 源码方式

1. 安装依赖（建议使用带 `Tk >= 8.6` 的 Python 3.9+）：
   ```bash
   python3 -m pip install -r requirements.txt
   ```
2. 启动图形界面：
   ```bash
   python3 gui.py
   ```
3. 命令行用法：
   ```bash
   # 按「目标路径/卡名」找 MHL 并校验（无 MHL 时自动回退到目标目录现算哈希）
   python3 verify.py /Volumes/R02 -t /path/to/your/backup/root

   # 直接指定 MHL 所在目录
   python3 verify.py /Volumes/R02 -l "/path/to/folder/with/mhl"

   # 监控新卡插入并自动校验，通过后自动安全卸载
   python3 verify.py --watch -t /path/to/your/backup/root --auto-unmount

   # 校验全部文件、不发送 macOS 通知
   python3 verify.py /Volumes/R02 -t /path/to/root --all-files --no-notify
   ```

## 构建 .app

执行一键打包脚本（自动探测带 `Tk >= 8.6` 的 Python，调用 PyInstaller 打包并执行 ad-hoc 签名与验签）：

```bash
./build_mac_app.sh

# 或显式指定 Python 路径
DIT_PYTHON=/path/to/python3 ./build_mac_app.sh
```

生成的 App 位于 `dist/DIT拷卡校验工具_v1.3.1.app`。

## 运行测试

```bash
python3 -m unittest discover -s tests -v
```

## 版本记录

完整变更记录见 [CHANGELOG.md](CHANGELOG.md)。

- **v1.3.1**：
  - 新增纯标准库 macOS 原生拖放（`drop_target.py`），支持文件夹拖入路径栏及切页自动同步热区显隐。
  - 重构为「自动监控 / 手动校验」双分页界面（默认自动模式），手动页路径栏调整为第 1 行「素材卡路径」、第 2 行「目标路径」，默认勾选「无 MHL 时检查目标目录对应文件」。
  - 统一 macOS 原生 `aqua` 风格与 `systemWindowBackgroundColor` 底色，精简按钮栏（移除「清空日志」，将「清除已完成」置于末尾）。
  - `build_mac_app.sh` 自动优先选择 `Tk >= 8.6` 的 Python；`build_app.spec` 补齐外置盘与网络卷访问权限说明。
- **v1.3.0**：
  - 【P0】严格校验 MHL 哈希：读卡失败或 MHL 缺少 `XXH64BE` 一律判未通过并明确标注原因；`_compare_card_to_entries` 默认 `require_hash=True`。
  - 统一 MHL XML 解析（兼容 MHL 1.x、无命名空间与 ASC MHL 2.0），区分大端与小端 `xxhash64`，多 MHL 失败时选用最接近的清单生成报告。
  - 修复手动模式无视兜底开关、GUI 自动监控线程跨线程调 `root.after()` 及滚轮全局绑定污染；监控自动排除目标盘卷与系统卷并增加挂载防抖。
  - 新增阶段提示、实时速度与 ETA、配置持久化、报告写入权限失败自动回退、macOS 系统通知、ad-hoc 签名及标准库 `unittest` 自动化测试套件；清理仓库内残留二进制依赖与旧图标。
- **v1.2.2**：新增无 MHL 时目标目录现算哈希兜底校验与自动模式校验通过后自动退卡；统一过滤 macOS 隐藏文件。
- **v1.2.1**：更新圆角应用图标，`.app` 文件名包含完整补丁版本号。
- **v1.2.0**：修复 Xsan 环境下的路径匹配问题。
- **v1.1.0**：优化校验逻辑，更新应用图标与名称。
- **v1.0.0**：首个版本发布，支持 DIT 卡 XXH64BE 校验与 MHL 比对。
