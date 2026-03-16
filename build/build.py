"""
PyInstaller build script for BondFlow.

Usage:
    python build/build.py

Output:
    dist/BondFlow.exe  (single-file executable, no console window)
"""

import os
import sys
import subprocess
from pathlib import Path

ROOT = Path(__file__).parent.parent


def main() -> None:
    icon = ROOT / "assets" / "icon.ico"
    icon_arg = f"--icon={icon}" if icon.exists() else ""

    cmd = [
        sys.executable, "-m", "PyInstaller",
        "--onefile",
        "--windowed",                       # no console window
        "--name", "BondFlow",
        "--hidden-import", "customtkinter",
        "--hidden-import", "PIL",
        "--hidden-import", "PIL._tkinter_finder",
        "--hidden-import", "psutil",
        "--hidden-import", "icmplib",
        "--collect-all", "customtkinter",
        "--distpath", str(ROOT / "dist"),
        "--workpath", str(ROOT / "build" / "work"),
        "--specpath", str(ROOT / "build"),
    ]

    assets_dir = ROOT / "assets"
    has_assets = assets_dir.exists() and any(
        f for f in assets_dir.iterdir() if f.name != ".gitkeep"
    )
    if has_assets:
        cmd += ["--add-data", f"{assets_dir}{os.pathsep}assets"]

    if icon_arg:
        cmd.append(icon_arg)

    cmd.append(str(ROOT / "main.py"))

    print("Running PyInstaller...")
    print(" ".join(cmd))
    result = subprocess.run(cmd, cwd=ROOT)
    if result.returncode != 0:
        print("Build FAILED", file=sys.stderr)
        sys.exit(result.returncode)

    exe = ROOT / "dist" / "BondFlow.exe"
    size_mb = exe.stat().st_size / 1024 / 1024
    print(f"\nBuild successful: {exe}  ({size_mb:.1f} MB)")


if __name__ == "__main__":
    main()
