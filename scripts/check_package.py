"""Check that no utter module is missing from git or from a build.

    python scripts/check_package.py                               every module is tracked by git
    python scripts/check_package.py --bundle dist/Utter/Utter.exe  ... and is in the PyInstaller exe
    python scripts/check_package.py --wheel dist/utter-3.1.0-py3-none-any.whl

Tag v3.0.1 was missing src/utter/models because of a .gitignore rule, and nothing noticed.
"""

from __future__ import annotations

import argparse
import subprocess
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"


def source_files() -> set[str]:
    """All modules on disk, as paths relative to src/."""
    return {p.relative_to(SRC).as_posix() for p in (SRC / "utter").rglob("*.py")}


def module_name(path: str) -> str:
    return path.removesuffix(".py").removesuffix("/__init__").replace("/", ".")


def untracked() -> set[str]:
    out = subprocess.run(
        ["git", "-c", "core.quotepath=off", "ls-files", "--", "utter"],
        cwd=SRC, capture_output=True, text=True, encoding="utf-8", check=True,
    ).stdout
    return source_files() - set(out.splitlines())


def missing_in_bundle(exe: Path) -> set[str]:
    from PyInstaller.archive.readers import pkg_archive_contents

    contents = set(pkg_archive_contents(str(exe)))
    return {module_name(p) for p in source_files()} - contents


def missing_in_wheel(wheel: Path) -> set[str]:
    with zipfile.ZipFile(wheel) as zf:
        return source_files() - set(zf.namelist())


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--bundle", type=Path, help="Utter.exe built by PyInstaller")
    parser.add_argument("--wheel", type=Path)
    args = parser.parse_args()

    checks = []
    if (ROOT / ".git").exists():
        checks.append(("git", untracked()))
    else:
        print("not a git checkout, skipping the git check")
    if args.bundle:
        checks.append((str(args.bundle), missing_in_bundle(args.bundle)))
    if args.wheel:
        checks.append((str(args.wheel), missing_in_wheel(args.wheel)))
    for where, missing in checks:
        print(f"{where}: " + (f"MISSING {', '.join(sorted(missing))}" if missing else "complete"))
    return 1 if any(missing for _, missing in checks) else 0


if __name__ == "__main__":
    sys.exit(main())
