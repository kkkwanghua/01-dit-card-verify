#!/bin/bash
# 在 macOS 下打包 DIT 卡校验为 .app
set -e
cd "$(dirname "$0")"

VERSION=$(python3 -c 'from version import VERSION; print(VERSION)')
VERSION_SHORT=$(python3 -c 'from version import short_version; print(short_version())')

echo "检查 PyInstaller..."
if ! python3 -c "import PyInstaller" 2>/dev/null; then
    echo "安装 PyInstaller..."
    python3 -m pip install pyinstaller
fi

echo "清理旧构建..."
rm -rf build "DITCardVerify.app" "DITCardVerify_v${VERSION_SHORT}.app" "DIT拷卡校验工具_v${VERSION_SHORT}.app" 2>/dev/null || true
rm -rf dist 2>/dev/null || true

echo "开始打包 (one-folder .app，使用 ASCII 应用名避免 Tk 菜单崩溃)..."
python3 -m PyInstaller --noconfirm build_app.spec

APP="dist/DITCardVerify_v${VERSION_SHORT}.app"
BIN="$APP/Contents/MacOS/DITCardVerify"
echo "完成。输出: $APP"

# 重命名为中文名称
FINAL_NAME="DIT拷卡校验工具_v${VERSION_SHORT}.app"
mv "$APP" "dist/$FINAL_NAME"
APP="dist/$FINAL_NAME"

ls -la "$APP" 2>/dev/null || ls -la dist/

echo ""
echo "启动自测（通过 open 命令模拟 Finder 双击，运行 5 秒检查是否崩溃）..."
open "$APP"
sleep 5
PID=$(pgrep -f "DITCardVerify_v${VERSION_SHORT}.app/Contents/MacOS/DITCardVerify" || true)
if [ -n "$PID" ]; then
  echo "自测通过: 应用通过 Finder 方式启动 5 秒，无崩溃。"
  kill "$PID" 2>/dev/null || true
else
  echo "自测失败: 进程未运行（可能崩溃）。"
  exit 1
fi
