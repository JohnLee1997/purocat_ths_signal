# -*- mode: python ; coding: utf-8 -*-


a = Analysis(
    ['E:/pycharmProject/thsPrj/pet.py'],
    pathex=[],
    binaries=[('C:/ProgramData/anaconda3/Library/bin/ffi-8.dll', '.'), ('C:/ProgramData/anaconda3/Library/bin/ffi-7.dll', '.'), ('C:/ProgramData/anaconda3/Library/bin/ffi.dll', '.')],
    datas=[('E:/pycharmProject/thsPrj/web', 'web')],
    hiddenimports=[],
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
    [],
    exclude_binaries=True,
    name='信号助手',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=['E:/pycharmProject/thsPrj/packaging/信号助手.ico'],
)
coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=True,
    upx_exclude=[],
    name='信号助手',
)
