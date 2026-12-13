"""Write packaging/version_info.txt (a PyInstaller version resource) from rotracker.__version__."""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from rotracker import __version__  # noqa: E402

OUT = Path(__file__).with_name("version_info.txt")


def render(version: str) -> str:
    parts = [int(p) for p in version.split(".")]
    parts = (parts + [0, 0, 0, 0])[:4]
    tup = tuple(parts)
    dotted = ".".join(str(p) for p in tup)
    return f"""# UTF-8
VSVersionInfo(
  ffi=FixedFileInfo(
    filevers={tup},
    prodvers={tup},
    mask=0x3f,
    flags=0x0,
    OS=0x40004,
    fileType=0x1,
    subtype=0x0,
    date=(0, 0)
  ),
  kids=[
    StringFileInfo([
      StringTable(
        '041104b0',
        [StringStruct('CompanyName', ''),
         StringStruct('FileDescription', 'RO Market Tracker'),
         StringStruct('FileVersion', '{dotted}'),
         StringStruct('InternalName', 'ROMarketTracker'),
         StringStruct('OriginalFilename', 'ROMarketTracker.exe'),
         StringStruct('ProductName', 'RO Market Tracker'),
         StringStruct('ProductVersion', '{version}')])
    ]),
    VarFileInfo([VarStruct('Translation', [1041, 1200])])
  ]
)
"""


def main() -> None:
    OUT.write_text(render(__version__), encoding="utf-8")
    print(f"wrote {OUT} ({__version__})")


if __name__ == "__main__":
    main()
