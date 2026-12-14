# -*- mode: python ; coding: utf-8 -*-
# PyInstaller spec: 打包 DIT 卡校验为 macOS .app
# 可执行名、CFBundleName、CFBundleDisplayName 及主窗口标题必须为纯 ASCII，
# 否则 Tk 在创建 macOS 菜单栏时会崩溃 (NSMenuItem initWithTitle)。

block_cipher = None

version_ns = {}
with open("version.py", "r", encoding="utf-8") as f:
    exec(f.read(), version_ns)

version = version_ns["VERSION"]

a = Analysis(
    ['gui.py'],
    pathex=[],
    binaries=[],
    datas=[],
    hiddenimports=['xxhash', 'hash_utils', 'log_parser', 'verify', 'config_store', 'drop_target', 'version'],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=['runtime_hook_tk_macos.py'],
    excludes=[],
    win_no_prefer_redirects=False,
    win_private_assemblies=False,
    cipher=block_cipher,
    noarchive=False,
)

pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name='DITCardVerify',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.zipfiles,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name='DITCardVerify',
)

app = BUNDLE(
    coll,
    name=f'DITCardVerify_v{version}.app',
    icon='icon_rounded.icns',
    bundle_identifier='com.dit.cardverify',
    info_plist={
        'CFBundleName': 'DITCardVerify',
        'CFBundleDisplayName': f'DIT Card Verify v{version}',
        'CFBundleVersion': version,
        'CFBundleShortVersionString': version,
        'NSHighResolutionCapable': True,
        'LSUIElement': False,
        'NSRemovableVolumesUsageDescription': '需要访问外置存储卡与磁盘以校验素材哈希',
        'NSNetworkVolumesUsageDescription': '需要访问网络存储以读取 MHL 清单或校验目标素材',
        # 进程启动前注入英文环境，避免 Tk 菜单栏 NSMenuItem 崩溃（系统中文时）
        'LSEnvironment': {
            'LANG': 'en_US.UTF-8',
            'LC_ALL': 'en_US.UTF-8',
            'LC_MESSAGES': 'en_US.UTF-8',
        },
    },
)
