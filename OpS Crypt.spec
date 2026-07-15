# -*- mode: python ; coding: utf-8 -*-

a = Analysis(
    ['main.py'],
    pathex=[],
    binaries=[],
    datas=[
        ('app\\index.html', 'app'),
        ('app\\app.js', 'app'),
        ('app\\styles.css', 'app'),
        ('app\\logo.png', 'app'),
        ('icon.ico', '.'),
    ],
    hiddenimports=[
        'webview', 'webview.platforms.edgechromium',
        'cryptography', 'eth_account', 'web3', 'mnemonic', 'pycoin',
    ],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name='OpS Crypt',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=['icon.ico'],
)