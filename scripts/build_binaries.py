#!/usr/bin/env python3
"""Build standalone single-file Windows (.exe), macOS, or Linux binaries using PyInstaller.

Outputs into `dist/`:
  Windows: okv-windows-x86_64.exe (CLI) and okv-app-windows-x86_64.exe (Desktop App)
  macOS:   okv-macos-arm64 (or x86_64) (CLI) and okv-app-macos-arm64 (Desktop App)
  Linux:   okv-linux-x86_64 (CLI) and okv-app-linux-x86_64 (Desktop App)
"""
from __future__ import annotations

import hashlib
import os
import platform
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DIST = ROOT / "dist"


def run_pyinstaller(entry: Path, name: str, *, windowed: bool = False) -> Path:
    sep = ";" if sys.platform == "win32" else ":"
    datas = [
        f"{ROOT / 'okv' / 'web'}{sep}okv/web",
        f"{ROOT / 'catalog.yaml'}{sep}.",
    ]
    for sf in ("status.json", "history.json", "metrics.json"):
        sp = ROOT / "status" / sf
        if sp.exists():
            datas.append(f"{sp}{sep}status")

    cmd = [
        sys.executable, "-m", "PyInstaller",
        "--noconfirm",
        "--clean",
        "--onefile",
        "--name", name,
        "--distpath", str(DIST),
        "--workpath", str(ROOT / "build" / name),
        "--specpath", str(ROOT / "build"),
        "--hidden-import", "yaml",
    ]
    if windowed and sys.platform == "win32":
        cmd.append("--windowed")
    for d in datas:
        cmd += ["--add-data", d]
    cmd.append(str(entry))

    print("$ " + " ".join(cmd))
    subprocess.run(cmd, check=True, cwd=str(ROOT))
    out = DIST / (name + (".exe" if sys.platform == "win32" else ""))
    if not out.exists():
        raise FileNotFoundError(f"Expected binary not produced: {out}")
    return out


def sha256_file(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def main() -> None:
    arch = platform.machine().lower()
    if arch in ("amd64", "x86_64"):
        arch = "x86_64"
    os_tag = "windows" if sys.platform == "win32" else ("macos" if sys.platform == "darwin" else "linux")

    DIST.mkdir(parents=True, exist_ok=True)
    cli_bin = run_pyinstaller(ROOT / "launchers" / "okv_cli_main.py", f"okv-{os_tag}-{arch}", windowed=False)
    app_bin = run_pyinstaller(ROOT / "launchers" / "okv_app_main.py", f"okv-app-{os_tag}-{arch}", windowed=True)

    # Also write checksums
    ck_lines = []
    for b in (cli_bin, app_bin):
        ck_lines.append(f"{sha256_file(b)}  {b.name}")
    ck_path = DIST / f"SHA256SUMS-{os_tag}-{arch}.txt"
    ck_path.write_text("\n".join(ck_lines) + "\n", encoding="utf-8")
    print("\nBuilt artifacts:")
    for b in (cli_bin, app_bin):
        print(f"  {b.name}  ({b.stat().st_size / 1e6:.2f} MB)")
    print(f"  {ck_path.name}")


if __name__ == "__main__":
    main()
