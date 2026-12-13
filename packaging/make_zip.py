"""Zip the built app folder (run on Windows by scripts/build-windows.ps1).

usage: python packaging/make_zip.py <app dir> <zip path>

The zip holds one top folder named like <app dir> (as Compress-Archive -Path <dir> did).
zipfile marks non-ASCII entry names as UTF-8, so はじめに.txt comes out right on any
Windows, whatever code page the build machine used.
"""
import sys
import zipfile
from pathlib import Path


def make_zip(app_dir: Path, zip_path: Path) -> int:
    """Write zip_path from app_dir; returns the number of files written."""
    app_dir = Path(app_dir)
    zip_path = Path(zip_path)
    if not app_dir.is_dir():
        raise SystemExit(f"not a folder: {app_dir}")
    if zip_path.resolve().is_relative_to(app_dir.resolve()):
        raise SystemExit(f"the zip must be outside the folder: {zip_path}")
    files = sorted(p for p in app_dir.rglob("*") if p.is_file())
    tmp = zip_path.with_name(zip_path.name + ".tmp")
    try:
        with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as zf:
            for path in files:
                zf.write(path, (Path(app_dir.name) / path.relative_to(app_dir)).as_posix())
        tmp.replace(zip_path)
    finally:
        tmp.unlink(missing_ok=True)
    return len(files)


def main(argv: list) -> int:
    if len(argv) != 2:
        print(__doc__.strip().splitlines()[2], file=sys.stderr)
        return 2
    n = make_zip(Path(argv[0]), Path(argv[1]))
    print(f"zipped {n} files into {argv[1]}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
