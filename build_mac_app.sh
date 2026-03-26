#!/bin/bash
# 在 macOS 下打包 DIT 卡校验为 .app
set -e
cd "$(dirname "$0")"

VERSION=$(python3 -c 'from version import VERSION; print(VERSION)')

echo "检查 PyInstaller..."
if ! python3 -c "import PyInstaller" 2>/dev/null; then
    echo "安装 PyInstaller..."
    python3 -m pip install pyinstaller
fi

echo "清理旧构建..."
rm -rf build "DITCardVerify.app" "DITCardVerify_v${VERSION}.app" "DIT拷卡校验工具_v${VERSION}.app" 2>/dev/null || true
rm -rf dist 2>/dev/null || true

echo "开始打包 (one-folder .app，使用 ASCII 应用名避免 Tk 菜单崩溃)..."
python3 -m PyInstaller --noconfirm build_app.spec

APP="dist/DITCardVerify_v${VERSION}.app"
echo "完成。输出: $APP"

# 重命名为中文名称
FINAL_NAME="DIT拷卡校验工具_v${VERSION}.app"
mv "$APP" "dist/$FINAL_NAME"
APP="dist/$FINAL_NAME"

ls -la "$APP" 2>/dev/null || ls -la dist/
