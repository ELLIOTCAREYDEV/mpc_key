# -*- mode: python ; coding: utf-8 -*-
"""
PyInstaller spec for the MPC1000 Key Mapper macOS app.

Build with: pyinstaller packaging/mpc_key.spec --noconfirm
(run via scripts/build_macos_app.sh, which both local and CI builds use).
"""

from pathlib import Path

spec_root = Path(SPECPATH).parent  # noqa: F821 -- SPECPATH is injected by PyInstaller

APP_NAME = "MPC1000 Key Mapper"

a = Analysis(
    [str(spec_root / "main.py")],
    pathex=[str(spec_root)],
    binaries=[],
    # default_template.pgm is loaded at runtime via importlib.resources, which
    # PyInstaller's static analysis can't discover on its own -- it has to be
    # declared explicitly or the frozen app crashes as soon as Build is clicked.
    datas=[(str(spec_root / "mpckey" / "resources" / "default_template.pgm"), "mpckey/resources")],
    hiddenimports=[],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name=APP_NAME,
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
    name=APP_NAME,
)

app = BUNDLE(
    coll,
    name=f"{APP_NAME}.app",
    icon=str(spec_root / "packaging" / "AppIcon.icns"),
    bundle_identifier="com.elliotcarey.mpc1000keymapper",
    info_plist={"NSHighResolutionCapable": True},
)
