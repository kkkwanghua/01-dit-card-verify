#!/bin/bash
# 在 macOS 下打包 DIT 卡校验为 .app
set -e
cd "$(dirname "$0")"

PY="${DIT_PYTHON:-}"
if [ -z "$PY" ]; then
    for cand in \
        "$HOME/.workbuddy/binaries/python/versions/3.13.12/bin/python3" \
        "/Library/Frameworks/Python.framework/Versions/Current/bin/python3" \
        "/opt/homebrew/bin/python3" \
        "/usr/local/bin/python3" \
        "$(command -v python3 2>/dev/null || true)"; do
        if [ -n "$cand" ] && [ -x "$cand" ] && "$cand" -c "import tkinter; assert tkinter.TkVersion >= 8.6" >/dev/null 2>&1; then
            PY="$cand"
            break
        fi
    done
fi
if [ -z "$PY" ]; then
    PY="$(command -v python3)"
fi
echo "使用 Python: $PY ($("$PY" --version))"

VERSION=$("$PY" -c 'from version import VERSION; print(VERSION)')

echo "检查依赖 (xxhash / PyInstaller)..."
if ! "$PY" -c "import xxhash" 2>/dev/null; then
    echo "安装 xxhash..."
    "$PY" -m pip install -r requirements.txt
fi
if ! "$PY" -c "import PyInstaller" 2>/dev/null; then
    echo "安装 PyInstaller..."
    "$PY" -m pip install pyinstaller
fi

echo "清理旧构建..."
rm -rf build "DITCardVerify.app" "DITCardVerify_v${VERSION}.app" "DIT拷卡校验工具_v${VERSION}.app" 2>/dev/null || true
rm -rf dist 2>/dev/null || true

echo "开始打包 (one-folder .app，使用 ASCII 应用名避免 Tk 菜单崩溃)..."
"$PY" -m PyInstaller --noconfirm build_app.spec

APP="dist/DITCardVerify_v${VERSION}.app"
echo "完成。输出: $APP"

# 重命名为中文名称
FINAL_NAME="DIT拷卡校验工具_v${VERSION}.app"
mv "$APP" "dist/$FINAL_NAME"
APP="dist/$FINAL_NAME"

echo "执行 ad-hoc 代码签名..."
codesign --force --deep --sign - "$APP"
codesign --verify --deep --strict "$APP"

ls -la "$APP" 2>/dev/null || ls -la dist/
