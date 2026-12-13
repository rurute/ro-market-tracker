# PyInstaller spec. Run from anywhere: pyinstaller packaging/rotracker.spec --noconfirm
# SPECPATH is the packaging/ folder; every input is built from ROOT (the repository root).
from pathlib import Path

ROOT = Path(SPECPATH).parent
PKG = ROOT / "packaging"

a = Analysis(
    [str(PKG / "launcher.py")],
    pathex=[str(ROOT)],
    binaries=[],
    datas=[
        # server.ASSETS = Path(__file__).parent / "report_assets"
        (str(ROOT / "rotracker" / "report_assets"), "rotracker/report_assets"),
        # app.py reads it from sys._MEIPASS
        (str(PKG / "icon.ico"), "."),
    ],
    hiddenimports=["tzdata", "pystray._win32"],
    hookspath=[],
    runtime_hooks=[],
    excludes=["yaml"],
    noarchive=False,
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="ROMarketTracker",
    console=False,
    icon=str(PKG / "icon.ico"),
    version=str(PKG / "version_info.txt"),
    upx=False,
)
coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    upx=False,
    name="ROMarketTracker",
)
