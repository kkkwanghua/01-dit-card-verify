# DIT 卡校验工具

当前版本：`1.2.1`

面向综艺 DIT 工作流：**检测到新卡插入** 时，在**你指定的目标路径**下找**与卡同名的文件夹**，用该文件夹内的 **MHL** 与卡内素材做 **XXH64BE** 比对，结果通过 **macOS 通知** 提醒。

- **系统**: macOS 12+
- **哈希**: XXH64BE（与 Hedge OffShoot 默认一致）
- **清单**: 仅用 **MHL**（Hedge 在目的地生成的 Media Hash List）；支持 MHL 内 `<hedge><rootPath>`，路径与卡上一致。

## 安装

```bash
cd dit_card_verify
pip install -r requirements.txt
# 或
python3 -m pip install xxhash
```

若希望依赖只装在项目内（不写系统 Python）：

```bash
cd dit_card_verify
python3 -m pip install --target . xxhash
```

之后在该目录下执行 `python3 verify.py` 或 `python3 gui.py`。

## 使用方式

### 1. 命令行

```bash
# 按「目标路径/卡名」找 MHL 并校验（卡名 = 卷名，如 R02）
python3 verify.py /Volumes/R02 -t /path/to/your/backup/root

# 直接指定 MHL 所在目录（不按卡名）
python3 verify.py /Volumes/R02 -l "/path/to/folder/with/mhl"

# 监控新卡：插入新卡时自动用「目标路径/卡名」下 MHL 校验
python3 verify.py --watch -t /path/to/your/backup/root

# 校验所有文件、不发送通知
python3 verify.py /Volumes/R02 -t /path/to/root --all-files --no-notify
```

### 2. GUI

```bash
python3 gui.py
```

- **卡挂载路径**：插卡后的卷，如 `/Volumes/R02`
- **目标路径**：根目录，其下要有**与卡同名的文件夹**，文件夹内放 **MHL**
- **开始校验**：对当前选的卡，用 `目标路径/卡名` 下的 MHL 做一次校验
- **开始监控新卡**：后台轮询 `/Volumes`，检测到新插入的卡时自动做上述校验，并弹通知

## 目录约定

- 你指定的**目标路径**下，按**卡名（卷名）**建文件夹，例如卡名为 `70` 或 `R02`，则对应 `目标路径/70`、`目标路径/R02`。
- 每次 Hedge 拷贝后，把该次拷贝生成的 **MHL** 放到对应卡名的文件夹里（或让 Hedge 在目的地生成 MHL，再按卡名整理到目标路径下）。
- 插回卡做校验时，工具会去 `目标路径/<当前卡名>/` 下找所有 `.mhl`，与卡内文件比对。

## 校验逻辑

1. 扫描卡上文件（默认仅常见素材扩展名）。
2. 对每个文件计算 **XXH64BE**。
3. 在「目标路径/卡名」下加载所有 MHL（支持 `<hedge><rootPath>`，路径与卡上一致）。
4. 若存在完全匹配的清单：**通过**；否则列出缺失或哈希/大小不一致项，并发送 **未通过** 通知。

## 打包成 macOS .app

在项目目录下执行：

```bash
cd dit_card_verify
python3 -m pip install pyinstaller
./build_mac_app.sh
# 或直接：
python3 -m PyInstaller --noconfirm build_app.spec
```

生成的应用名会按 `version.py` 自动带上完整版本号，例如 **`dist/DIT拷卡校验工具_v1.2.1.app`**。可拖到「应用程序」或任意位置双击运行，无需单独安装 Python 或 xxhash。  
**说明**：应用内部名使用英文 `DITCardVerify`，避免 macOS 下 Tk 因中文菜单项导致的崩溃。

## 版本管理

- 项目当前使用语义化版本：`MAJOR.MINOR.PATCH`
- 单一版本源在 `version.py`
- 变更记录在 `CHANGELOG.md`
- 打包配置 `build_app.spec` 和打包脚本 `build_mac_app.sh` 会读取 `version.py`

### 版本规则

- `MAJOR`：不兼容改动
- `MINOR`：新增功能，且兼容旧用法
- `PATCH`：缺陷修复、性能优化、文案或构建修正

### 发布建议流程

1. 完成功能开发并跑完测试
2. 更新 `version.py` 中的版本号
3. 在 `CHANGELOG.md` 补充本次变更
4. 提交 release commit
5. 创建对应 git tag，例如 `v1.3.0`

## 目录结构

```
dit_card_verify/
├── version.py        # 单一版本源
├── CHANGELOG.md      # 版本变更记录
├── requirements.txt   # 依赖：xxhash
├── README.md
├── build_app.spec     # PyInstaller 打包配置
├── build_mac_app.sh   # 一键打包脚本
├── hash_utils.py      # XXH64BE 计算
├── log_parser.py      # MHL/XML 解析与匹配
├── verify.py          # 扫描、比对、通知（CLI 入口）
└── gui.py             # 简易 GUI 入口（.app 主程序）
```

## 许可证

本工具为工作流辅助脚本，可自由修改与使用。
