# PyInstaller runtime hook: 在 main 脚本之前执行，强制英文环境，避免 Tk 在 macOS 上创建菜单栏时 NSMenuItem 崩溃
import os
import sys
if sys.platform == "darwin":
    for _k in ("LC_ALL", "LANG", "LC_MESSAGES", "LC_CTYPE"):
        os.environ.setdefault(_k, "en_US.UTF-8")
