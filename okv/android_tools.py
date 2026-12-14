"""Android Companion APK tooling, USB-C drive readiness inspector, Termux launcher generator,
and ADB sideloading helper for Offline Knowledge Vault.
"""
from __future__ import annotations

import datetime as dt
import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

from . import human_bytes

ANDROID_COMPANION_APPS: list[dict[str, Any]] = [
    {
        "id": "okv-android-apk",
        "name": "Offline Knowledge Vault Companion (OKV-ANDROID.apk)",
        "package": "io.offlineknowledgevault.app",
        "role": "Auto-detects USB-C vault drives, runs native SQLite FTS5 search, serves Web UI & LAN hotspot, opens ZIMs/PDFs/images & 1-tap installs bundled APKs.",
        "hints": ["okv-android"],
        "required": True,
    },
    {
        "id": "kiwix-android-apk",
        "name": "Kiwix Offline Reader",
        "package": "org.kiwix.kiwixmobile",
        "role": "Reads all 124+ offline .zim encyclopedias (Wikipedia, WikiMed, iFixit, Field Manuals).",
        "hints": ["kiwix"],
        "required": True,
    },
    {
        "id": "pocketpal-ai-apk",
        "name": "PocketPal AI (Local GGUF Runner)",
        "package": "com.pocketpalai",
        "role": "Runs local .gguf AI models (Gemma 3/4, Qwen 3.5) 100% offline directly from the USB-C drive.",
        "hints": ["pocketpal", "app-prod-release"],
        "required": False,
    },
    {
        "id": "maid-ai-apk",
        "name": "Maid AI (llama.cpp + Hexagon NPU)",
        "package": "com.danemadsen.maid",
        "role": "Compact open-source llama.cpp Android chat runner for phone-sized GGUF models.",
        "hints": ["maid-android"],
        "required": False,
    },
    {
        "id": "organic-maps-apk",
        "name": "Organic Maps (Offline GPS Navigation)",
        "package": "app.organicmaps",
        "role": "Offline turn-by-turn maps & GPS search using .mwm map packs.",
        "hints": ["organicmaps"],
        "required": False,
    },
    {
        "id": "sw-termux-android",
        "name": "Termux (Full OKV CLI, Python Server & MCP)",
        "package": "com.termux",
        "role": "Runs full Python OKV server, okv doctor, MCP stdio & Hermes Agent via okv-start-android-termux.sh.",
        "hints": ["termux"],
        "required": False,
    },
    {
        "id": "sw-librera-android",
        "name": "Librera Pro (PDF / EPUB Reader)",
        "package": "com.foobnix.pro.pdf.reader",
        "role": "Reads 6,472 Field Manuals, survival PDFs & Project Gutenberg EPUB books.",
        "hints": ["librera"],
        "required": False,
    },
    {
        "id": "sw-keepassdx-android",
        "name": "KeePassDX Password Vault",
        "package": "com.kunzisoft.keepass.libre",
        "role": "Zero-cloud encrypted KeePass password manager.",
        "hints": ["keepassdx"],
        "required": False,
    },
    {
        "id": "sw-briar-android",
        "name": "Briar Off-Grid Messenger",
        "package": "org.briarproject.briar.android",
        "role": "Encrypted P2P messaging over Bluetooth, Wi-Fi & Tor without internet.",
        "hints": ["briar"],
        "required": False,
    },
    {
        "id": "sw-meshtastic-android",
        "name": "Meshtastic LoRa Mesh",
        "package": "com.geeksville.mesh",
        "role": "Off-grid long-range LoRa radio text & GPS mesh networking.",
        "hints": ["meshtastic", "androidapp-fdroid"],
        "required": False,
    },
    {
        "id": "ha-android-foss-apk",
        "name": "Home Assistant FOSS Companion",
        "package": "io.homeassistant.companion.android.minimal",
        "role": "Zero-Google-Play local smart-home & solar energy control.",
        "hints": ["app-minimal-release", "home-assistant"],
        "required": False,
    },
    {
        "id": "sw-sdrpp-android",
        "name": "SDR++ USB-OTG Radio",
        "package": "org.sdrpp.sdrpp",
        "role": "Software-defined radio receiver over USB-OTG for NOAA/weather/amateur bands.",
        "hints": ["sdrpp"],
        "required": False,
    },
    {
        "id": "sw-vlc-android",
        "name": "VLC Offline Media Player",
        "package": "org.videolan.vlc",
        "role": "Offline video, Khan Academy & LibriVox audiobook player.",
        "hints": ["vlc-android"],
        "required": False,
    },
    {
        "id": "sw-fdroid-android",
        "name": "F-Droid Open-Source App Store",
        "package": "org.fdroid.fdroid",
        "role": "Open-source Android app store & offline repo manager.",
        "hints": ["f-droid"],
        "required": False,
    },
]


def generate_termux_launcher_script() -> str:
    """Return an LF-only Android Termux startup script with pre-flight dependency & error diagnostics."""
    return (
        "#!/usr/bin/env bash\n"
        "# Offline Knowledge Vault — Android Termux Launcher with Dependency & Error Diagnostics\n"
        "set -uo pipefail\n"
        "VAULT=\"$(cd \"$(dirname \"$0\")\" && pwd)\"\n"
        "export OKV_ROOT=\"$VAULT\"\n"
        "echo '============================================================'\n"
        "echo '  Offline Knowledge Vault — Android Termux Launcher'\n"
        "echo \"  Vault: $VAULT\"\n"
        "echo '============================================================'\n"
        "if [[ ! -d \"$HOME/storage\" ]]; then\n"
        "  echo '[TIP] If Termux cannot read your USB-C drive, run: termux-setup-storage'\n"
        "fi\n"
        "if ! command -v python3 >/dev/null 2>&1; then\n"
        "  echo '[MISSING] python3 is not installed in Termux.'\n"
        "  echo 'Fix (when online once): pkg update && pkg install -y python python-pip'\n"
        "  echo 'Or install OKV-ANDROID.apk from the root of this drive for zero-Termux native Android use!'\n"
        "  exit 1\n"
        "fi\n"
        "if ! python3 -c 'import sys; assert sys.version_info >= (3,10)' 2>/dev/null; then\n"
        "  echo \"[ERROR] Python 3.10+ required; found: $(python3 --version 2>&1)\"\n"
        "  exit 1\n"
        "fi\n"
        "if ! python3 -c 'import yaml' 2>/dev/null; then\n"
        "  echo '[WARN] PyYAML (yaml) not installed in Termux. Attempting pip install pyyaml>=6...'\n"
        "  python3 -m pip install 'pyyaml>=6' || {\n"
        "    echo '[ERROR] Could not install PyYAML (offline or missing compiler).'\n"
        "    echo 'Fix: Run `pkg install python-yaml` or `pip install pyyaml` when online once.'\n"
        "    exit 1\n"
        "  }\n"
        "fi\n"
        "export PYTHONPATH=\"$VAULT/app:${PYTHONPATH:-}\"\n"
        "echo '[OK] Termux Python + PyYAML verified. Starting OKV Server on http://127.0.0.1:8765/#onboarding'\n"
        "echo '[TIP] Add --lan to share this drive over your Android Wi-Fi hotspot to nearby devices.'\n"
        "python3 -m okv.cli serve --vault \"$VAULT\" --onboarding --no-open \"$@\"\n"
        "RC=$?\n"
        "if [[ $RC -ne 0 ]]; then\n"
        "  echo \"[ERROR] OKV exited with code $RC. Inspect errors with:\"\n"
        "  echo \"  PYTHONPATH=\\\"$VAULT/app\\\" python3 -m okv.cli doctor --vault \\\"$VAULT\\\"\"\n"
        "fi\n"
        "exit $RC\n"
    )


def find_okv_android_apk(vault_dir: Path | None, root: Path | None = None) -> Path | None:
    """Locate the native OKV Android Companion APK on the drive or repo build directory."""
    cands: list[Path] = []
    if vault_dir and vault_dir.exists():
        cands.extend([
            vault_dir / "OKV-ANDROID.apk",
            vault_dir / "runtime" / "android" / "okv-android-universal.apk",
            vault_dir / "software" / "okv-android-universal.apk",
            vault_dir / "software" / "apps" / "okv-android-universal.apk",
        ])
    if root and root.exists():
        cands.extend([
            root / "dist" / "okv-android-universal.apk",
            root / "dist" / "OKV-ANDROID.apk",
            root / "android" / "dist" / "okv-android-universal.apk",
        ])
    for c in cands:
        if c.exists() and c.is_file() and c.stat().st_size > 1024:
            return c
    return None


def _collect_vault_apks(vault_dir: Path | None) -> list[Path]:
    if not vault_dir or not vault_dir.exists():
        return []
    found: list[Path] = []
    seen: set[str] = set()
    for base in (vault_dir, vault_dir / "runtime" / "android", vault_dir / "software"):
        if not base.exists():
            continue
        it = base.glob("*.apk") if base == vault_dir else base.rglob("*.apk")
        for p in it:
            if not p.is_file():
                continue
            rp = str(p.resolve())
            if rp not in seen:
                seen.add(rp)
                found.append(p)
    found.sort(key=lambda x: x.name.lower())
    return found


def list_adb_devices() -> dict[str, Any]:
    """Detect Android phones/tablets attached over USB debugging (`adb devices`), if `adb` is available."""
    adb = shutil.which("adb")
    if not adb:
        return {"adb_available": False, "adb_path": None, "devices": []}
    try:
        cp = subprocess.run([adb, "devices", "-l"], capture_output=True, text=True, timeout=6)
        devices: list[dict[str, str]] = []
        for line in cp.stdout.splitlines()[1:]:
            line = line.strip()
            if not line or line.startswith("*"):
                continue
            parts = line.split()
            if len(parts) >= 2:
                devices.append({"serial": parts[0], "state": parts[1], "detail": " ".join(parts[2:])})
        return {"adb_available": True, "adb_path": adb, "devices": devices}
    except Exception as ex:
        return {"adb_available": True, "adb_path": adb, "devices": [], "error": str(ex)}


def inspect_android_vault(vault_dir: Path | None, root: Path | None = None) -> dict[str, Any]:
    """Inspect complete Android readiness of a connected OKV drive (APK, companion APKs, Termux, phone GGUFs, ADB)."""
    vp = Path(vault_dir).expanduser().resolve() if vault_dir else None
    vault_ok = bool(vp and vp.exists())
    apks = _collect_vault_apks(vp)
    okv_apk = find_okv_android_apk(vp, root)
    termux_sh = (vp / "okv-start-android-termux.sh") if vp else None

    companions: list[dict[str, Any]] = []
    bundled_count = 0
    for spec in ANDROID_COMPANION_APPS:
        matched: Path | None = None
        if spec["id"] == "okv-android-apk" and okv_apk:
            matched = okv_apk
        else:
            for a in apks:
                low = a.name.lower()
                if spec["id"] != "okv-android-apk" and "okv-android" in low:
                    continue
                if any(h in low for h in spec["hints"]):
                    matched = a
                    break
        if matched:
            bundled_count += 1
        companions.append({
            "id": spec["id"],
            "name": spec["name"],
            "package": spec["package"],
            "role": spec["role"],
            "required": spec["required"],
            "bundled": matched is not None,
            "apk_file": matched.name if matched else None,
            "apk_path": str(matched) if matched else None,
            "size_bytes": matched.stat().st_size if matched else 0,
            "size_human": human_bytes(matched.stat().st_size) if matched else None,
        })

    # Phone-friendly GGUFs (<= 5.5 GB on disk fits 8-12 GB Android devices smoothly)
    phone_ggufs: list[dict[str, Any]] = []
    if vault_ok and vp and (vp / "ai").exists():
        for g in sorted((vp / "ai").rglob("*.gguf"), key=lambda p: p.stat().st_size):
            low = g.name.lower()
            if any(tok in low for tok in ("mmproj", "flux", "z-image", "qwen-image", "siglip", "-vision-", "vision-f16")):
                continue
            sz = g.stat().st_size
            sz_gb = sz / (1024**3)
            if sz_gb <= 5.5:
                tier = "4 GB+ phone" if sz_gb <= 1.5 else ("8 GB+ phone" if sz_gb <= 3.5 else "12 GB+ phone")
                phone_ggufs.append({
                    "filename": g.name,
                    "path": str(g),
                    "size_human": human_bytes(sz),
                    "size_gb": round(sz_gb, 2),
                    "phone_ram_tier": tier,
                })

    adb_info = list_adb_devices()
    return {
        "ok": True,
        "checked_at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
        "vault_dir": str(vp) if vp else None,
        "okv_android_apk_present": okv_apk is not None,
        "okv_android_apk_path": str(okv_apk) if okv_apk else None,
        "okv_android_apk_size": human_bytes(okv_apk.stat().st_size) if okv_apk else None,
        "termux_launcher_present": bool(termux_sh and termux_sh.exists()),
        "termux_launcher_path": str(termux_sh) if termux_sh else None,
        "bundled_apk_count": len(apks),
        "companion_ready_count": bundled_count,
        "companion_total": len(companions),
        "companions": companions,
        "phone_friendly_ggufs": phone_ggufs,
        "adb": adb_info,
        "android_usb_note": "Format portable USB-C drives as GPT + exFAT (128 KB clusters) so stock Android mounts them natively without root or NTFS helpers.",
    }


def install_apks_via_adb(
    apk_paths: list[str | Path],
    *,
    serial: str | None = None,
    dry_run: bool = False,
) -> dict[str, Any]:
    """Install one or more `.apk` files from the drive onto a USB-connected Android device via `adb`."""
    adb = shutil.which("adb")
    results: list[dict[str, Any]] = []
    errors: list[dict[str, Any]] = []
    if not adb and not dry_run:
        err = {
            "id": "adb",
            "status": "error",
            "exit_code": 127,
            "message": "Android Platform-Tools (`adb`) not found on PATH.",
            "fix_hint": "Install Android Platform-Tools or plug the USB-C drive directly into your Android phone and tap OKV-ANDROID.apk in Android Files.",
        }
        return {"ok": False, "installed_count": 0, "error_count": 1, "results": [err], "errors": [err]}

    for raw in apk_paths:
        p = Path(raw).expanduser()
        if not p.exists() or not p.is_file():
            rec = {
                "id": p.name,
                "path": str(p),
                "status": "error",
                "exit_code": 2,
                "message": f"APK file not found: {p}",
                "fix_hint": "Verify the APK exists on your vault drive.",
            }
            results.append(rec)
            errors.append(rec)
            continue
        cmd = [adb or "adb"]
        if serial:
            cmd += ["-s", serial]
        cmd += ["install", "-r", str(p)]
        if dry_run:
            results.append({"id": p.name, "path": str(p), "status": "dry_run", "command": " ".join(cmd), "message": f"Would install {p.name} via adb."})
            continue
        try:
            cp = subprocess.run(cmd, capture_output=True, text=True, timeout=180)
            if cp.returncode == 0 and "Success" in (cp.stdout + cp.stderr):
                results.append({"id": p.name, "path": str(p), "status": "installed", "command": " ".join(cmd), "stdout": cp.stdout.strip(), "message": f"Installed {p.name} onto Android device."})
            else:
                rec = {
                    "id": p.name,
                    "path": str(p),
                    "status": "error",
                    "exit_code": cp.returncode or 1,
                    "command": " ".join(cmd),
                    "stdout": cp.stdout[-1500:],
                    "stderr": cp.stderr[-1500:],
                    "message": f"adb install failed for {p.name}",
                    "fix_hint": "Unlock your Android screen, enable USB Debugging, accept the RSA prompt, or sideload the APK directly off the USB-C drive.",
                }
                results.append(rec)
                errors.append(rec)
        except Exception as ex:
            rec = {
                "id": p.name,
                "path": str(p),
                "status": "error",
                "exit_code": 1,
                "command": " ".join(cmd),
                "stderr": str(ex),
                "message": f"adb execution error for {p.name}: {ex}",
                "fix_hint": "Check USB cable & `adb devices` output.",
            }
            results.append(rec)
            errors.append(rec)

    return {
        "ok": len(errors) == 0,
        "installed_count": sum(1 for r in results if r["status"] == "installed"),
        "error_count": len(errors),
        "results": results,
        "errors": errors,
    }
