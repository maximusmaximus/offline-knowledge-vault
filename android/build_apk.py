#!/usr/bin/env python3
"""Deterministic native Android APK builder for Offline Knowledge Vault.

Compiles `android/` directly using standard Android SDK build-tools
(`aapt2`, `javac`, `d8`, `zipalign`, `apksigner`) with zero Gradle bloat,
producing a universal signed APK (`okv-android-universal.apk`) compatible with
Android 8.0–16+ (ARM64, ARMv7, x86_64).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

ANDROID_DIR = Path(__file__).resolve().parent
REPO_ROOT = ANDROID_DIR.parent


def _ver_key(name: str) -> tuple[int, ...]:
    nums = [int(x) for x in re.findall(r"\d+", name)]
    return tuple(nums) if nums else (0,)


def find_android_sdk() -> Path | None:
    candidates = [
        os.environ.get("ANDROID_HOME"),
        os.environ.get("ANDROID_SDK_ROOT"),
        "/usr/local/lib/android/sdk",
        str(Path.home() / "Android" / "Sdk"),
        str(Path.home() / "Library" / "Android" / "sdk"),
        os.path.join(os.environ.get("LOCALAPPDATA", ""), "Android", "Sdk"),
    ]
    for c in candidates:
        if c and Path(c).exists() and (Path(c) / "build-tools").exists():
            return Path(c)
    return None


def find_tool(build_tools_dir: Path, name: str) -> Path:
    exts = (".exe", ".bat", "") if sys.platform == "win32" else ("",)
    for ext in exts:
        p = build_tools_dir / f"{name}{ext}"
        if p.exists():
            return p
    w = shutil.which(name)
    if w:
        return Path(w)
    raise FileNotFoundError(f"Required Android SDK tool '{name}' not found under {build_tools_dir}")


def _run(cmd: list[str], step: str) -> subprocess.CompletedProcess[str]:
    print(f"[{step}] {' '.join(cmd)}")
    cp = subprocess.run(cmd, capture_output=True, text=True)
    if cp.returncode != 0:
        raise RuntimeError(
            f"Step '{step}' failed (exit {cp.returncode}):\n"
            f"CMD: {' '.join(cmd)}\n"
            f"STDOUT:\n{cp.stdout}\n"
            f"STDERR:\n{cp.stderr}"
        )
    if cp.stdout.strip():
        print(cp.stdout.strip()[:1200])
    return cp


def build_apk(
    out_path: Path,
    *,
    keystore: Path | None = None,
    ks_pass: str = "offlineknowledgevault",
    key_alias: str = "okv-android",
) -> dict:
    sdk = find_android_sdk()
    if not sdk:
        raise RuntimeError(
            "Android SDK not found. Set ANDROID_HOME / ANDROID_SDK_ROOT or build via GitHub Actions "
            "(`.github/workflows/android-apk.yml`), which ships with JDK + Android SDK pre-installed."
        )
    javac = shutil.which("javac")
    keytool = shutil.which("keytool")
    if not javac or not keytool:
        raise RuntimeError("JDK (`javac` and `keytool`) is required to compile the Android APK.")

    bt_dirs = sorted([d for d in (sdk / "build-tools").iterdir() if d.is_dir()], key=lambda d: _ver_key(d.name), reverse=True)
    if not bt_dirs:
        raise RuntimeError(f"No Android build-tools versions found under {sdk / 'build-tools'}")
    bt = bt_dirs[0]

    plat_dirs = sorted(
        [d for d in (sdk / "platforms").iterdir() if d.is_dir() and (d / "android.jar").exists()],
        key=lambda d: _ver_key(d.name),
        reverse=True,
    )
    if not plat_dirs:
        raise RuntimeError(f"No Android platform android.jar found under {sdk / 'platforms'}")
    android_jar = plat_dirs[0] / "android.jar"

    aapt2 = find_tool(bt, "aapt2")
    d8 = find_tool(bt, "d8")
    zipalign = find_tool(bt, "zipalign")
    apksigner = find_tool(bt, "apksigner")

    out_path = Path(out_path).resolve()
    out_path.parent.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory(prefix="okv_apk_build_") as td:
        work = Path(td)
        res_zip = work / "res.zip"
        gen_dir = work / "gen"
        cls_dir = work / "classes"
        dex_dir = work / "dex"
        gen_dir.mkdir()
        cls_dir.mkdir()
        dex_dir.mkdir()

        # 1. Compile Android XML/drawable resources
        _run([str(aapt2), "compile", "--dir", str(ANDROID_DIR / "res"), "-o", str(res_zip)], "aapt2 compile")

        # 2. Link resources, AndroidManifest.xml & fallback assets into base APK + generate R.java
        unsigned_raw = work / "unsigned-raw.apk"
        _run([
            str(aapt2), "link",
            "-I", str(android_jar),
            "--manifest", str(ANDROID_DIR / "AndroidManifest.xml"),
            "-A", str(ANDROID_DIR / "assets"),
            "--java", str(gen_dir),
            "-o", str(unsigned_raw),
            str(res_zip),
        ], "aapt2 link")

        # 3. Compile Java sources + generated R.java targeting Java 11 bytecode
        java_files = [str(p) for p in sorted((ANDROID_DIR / "src").rglob("*.java"))] + [
            str(p) for p in sorted(gen_dir.rglob("*.java"))
        ]
        _run([
            javac,
            "-source", "11",
            "-target", "11",
            "-encoding", "UTF-8",
            "-classpath", str(android_jar),
            "-d", str(cls_dir),
            *java_files,
        ], "javac")

        # 4. Translate .class files to Android DEX bytecode (minSdk 26)
        class_files = [str(p) for p in sorted(cls_dir.rglob("*.class"))]
        _run([
            str(d8),
            "--release",
            "--min-api", "26",
            "--lib", str(android_jar),
            "--output", str(dex_dir),
            *class_files,
        ], "d8")
        dex_file = dex_dir / "classes.dex"
        if not dex_file.exists():
            raise RuntimeError("d8 did not emit classes.dex")

        # 5. Merge classes.dex into unsigned APK while preserving uncompressed alignment of resources.arsc
        unsigned_dex = work / "unsigned-dex.apk"
        shutil.copy2(unsigned_raw, unsigned_dex)
        with zipfile.ZipFile(unsigned_dex, "a", compression=zipfile.ZIP_DEFLATED) as zf:
            zf.write(dex_file, "classes.dex")

        # 6. Zipalign on 4-byte boundaries (required for Android 11+ / R+)
        aligned_apk = work / "aligned.apk"
        _run([str(zipalign), "-p", "-f", "4", str(unsigned_dex), str(aligned_apk)], "zipalign")

        # 7. Sign APK (APK Signature Scheme v2 + v3 + v1)
        ks_path = Path(keystore).resolve() if keystore else (work / "okv-ephemeral.jks")
        if not ks_path.exists():
            _run([
                keytool, "-genkeypair", "-v",
                "-keystore", str(ks_path),
                "-alias", key_alias,
                "-keyalg", "RSA", "-keysize", "2048", "-validity", "10000",
                "-storepass", ks_pass, "-keypass", ks_pass,
                "-dname", "CN=Offline Knowledge Vault, OU=Open Source, O=OKV, L=Earth, S=Offline, C=US",
            ], "keytool")

        _run([
            str(apksigner), "sign",
            "--ks", str(ks_path),
            "--ks-pass", f"pass:{ks_pass}",
            "--ks-key-alias", key_alias,
            "--key-pass", f"pass:{ks_pass}",
            "--out", str(out_path),
            str(aligned_apk),
        ], "apksigner sign")

        # 8. Strict verification via apksigner verify & aapt2 dump badging
        _run([str(apksigner), "verify", "--verbose", "--print-certs", str(out_path)], "apksigner verify")
        badging = _run([str(aapt2), "dump", "badging", str(out_path)], "aapt2 badging").stdout

    sha = hashlib.sha256(out_path.read_bytes()).hexdigest()
    meta = {
        "ok": True,
        "apk_path": str(out_path),
        "size_bytes": out_path.stat().st_size,
        "sha256": sha,
        "sdk": str(sdk),
        "build_tools": bt.name,
        "platform": plat_dirs[0].name,
        "badging_summary": badging.splitlines()[:6],
    }
    print(json.dumps(meta, indent=2))
    return meta


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(description="Build signed universal Android APK for Offline Knowledge Vault.")
    p.add_argument("--out", default=str(REPO_ROOT / "dist" / "okv-android-universal.apk"))
    p.add_argument("--keystore", help="Optional persistent .jks/.keystore file")
    p.add_argument("--ks-pass", default=os.environ.get("OKV_ANDROID_KS_PASS", "offlineknowledgevault"))
    p.add_argument("--key-alias", default=os.environ.get("OKV_ANDROID_KEY_ALIAS", "okv-android"))
    a = p.parse_args(argv)
    build_apk(Path(a.out), keystore=Path(a.keystore) if a.keystore else None, ks_pass=a.ks_pass, key_alias=a.key_alias)


if __name__ == "__main__":
    main()
