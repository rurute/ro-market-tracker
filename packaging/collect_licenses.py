"""Collect licence texts of everything shipped in the app into a folder (run in the build venv).

usage: python packaging/collect_licenses.py <output dir>

Writes <package>.txt for each runtime package (and its dependencies), plus python.txt,
pyinstaller.txt (bootloader exception), chartjs.txt and ro-market-tracker.txt (this app's own LICENSE). Exits 1 if a shipped package has
no licence file.
"""
import re
import sys
from importlib import metadata
from pathlib import Path

from packaging.requirements import Requirement

HERE = Path(__file__).resolve().parent

# Keep in step with requirements-windows.txt ("RUNTIME" block).
RUNTIME = ["pywebview", "pystray", "Pillow", "tzdata"]
# Never shipped (BUILD-ONLY block of requirements-windows.txt, plus pip itself).
BUILD_ONLY = {
    "pyinstaller", "pyinstaller-hooks-contrib", "altgraph", "packaging", "pefile",
    "pywin32-ctypes", "setuptools", "pip", "wheel",
}
# Packages whose distribution carries no licence file: a hand-written notice kept in the repo.
MANUAL = {"proxy-tools": HERE / "extra-licenses" / "proxy_tools.txt"}

NAME_RE = re.compile(r"^(LICEN[CS]E|COPYING|NOTICE)", re.IGNORECASE)


def norm(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def shipped_distributions() -> dict:
    """Runtime packages and their (non-extra, marker-matching) dependencies, minus build-only ones."""
    found = {}
    todo = list(RUNTIME)
    while todo:
        name = todo.pop()
        key = norm(name)
        if key in found or key in BUILD_ONLY:
            continue
        dist = metadata.distribution(name)
        found[key] = dist
        for req_str in dist.requires or []:
            req = Requirement(req_str)
            if req.marker is not None and not req.marker.evaluate({"extra": ""}):
                continue
            todo.append(req.name)
    return found


def licence_files(dist) -> list:
    """Files in the dist-info folder that look like licence texts, as (relative name, path)."""
    out = []
    for f in dist.files or []:
        parts = f.parts
        if len(parts) < 2 or not parts[0].endswith(".dist-info"):
            continue
        inner = parts[1:]
        if NAME_RE.match(inner[-1]) or "licenses" in inner[:-1]:
            out.append(("/".join(inner), Path(dist.locate_file(f))))
    return sorted(out)


def bundle(files: list) -> str:
    chunks = []
    for rel, path in files:
        text = path.read_text(encoding="utf-8", errors="replace")
        chunks.append(f"===== {rel} =====\n{text.rstrip()}\n")
    return "\n".join(chunks)


def main(argv: list) -> int:
    if len(argv) != 2:
        print(__doc__)
        return 2
    out = Path(argv[1])
    out.mkdir(parents=True, exist_ok=True)

    missing = []
    for key, dist in sorted(shipped_distributions().items()):
        name = dist.metadata["Name"]
        files = licence_files(dist)
        if not files and key in MANUAL:
            files = [(MANUAL[key].name, MANUAL[key])]
            print(f"note: {name}: no licence file in the package, using {MANUAL[key]}")
        if not files:
            missing.append(name)
            continue
        (out / f"{name}.txt").write_text(bundle(files), encoding="utf-8")
        print(f"{name} {dist.version}: {len(files)} file(s)")

    extras = {
        "python.txt": Path(sys.base_prefix) / "LICENSE.txt",
        "chartjs.txt": HERE / "chartjs-LICENSE.txt",
        "ro-market-tracker.txt": HERE.parent / "LICENSE",
    }
    pyi = [(rel, p) for rel, p in licence_files(metadata.distribution("pyinstaller")) if rel.endswith("COPYING.txt")]
    if pyi:
        extras["pyinstaller.txt"] = pyi[0][1]
    else:
        missing.append("pyinstaller (COPYING.txt)")
    for name, src in extras.items():
        if not src.is_file():
            missing.append(f"{name} ({src})")
            continue
        (out / name).write_text(src.read_text(encoding="utf-8", errors="replace"), encoding="utf-8")
        print(f"{name}: {src}")

    if missing:
        print("ERROR: no licence text found for: " + ", ".join(missing), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
