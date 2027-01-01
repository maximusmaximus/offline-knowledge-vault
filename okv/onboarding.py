"""Cross-Platform Connected-Drive Onboarding, System & Dependency Inspector,
Selectable Dependency Installer, Smart Agent Recommender & Installation Error Debugger.

Works across Windows (`win32`), macOS (`darwin` arm64/x86_64), and Linux (`linux` x86_64/aarch64)
using Python stdlib only. Never swallows installation errors: every step records exact command,
exit_code, stdout, stderr, fix_hint, and persists `install-diagnostics.json` for debugging.
"""
from __future__ import annotations

import datetime as dt
import importlib.util
import json
import os
import platform
import shutil
import sqlite3
import subprocess
import sys
import traceback
from pathlib import Path
from typing import Any

from . import DEFAULT_DB_NAME, __version__, config_dir, human_bytes
from .agent_registry import (
    AGENT_TEMPLATES,
    MODULAR_SKILLS,
    list_modular_skills,
    provision_agent_workspace,
    spawn_specialized_agent,
)
from .ai_harness import AIHarness
from .database import build_database
from .drives import generate_autostart_files, inspect_vault_dir, list_drives
from .hermes import hermes_status, setup_hermes_agent
from .image_search import detect_image_hardware, discover_image_gen_stack, find_sd_cli
from .skills import resolve_model_profile


# ----------------------------------------------------------------- System & Hardware Inspection

def inspect_host_system(
    *,
    platform_override: str | None = None,
    arch_override: str | None = None,
    hw_override: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Detect OS, CPU architecture, RAM, GPU backend, Python, and available browsers/tools."""
    plat = platform_override or sys.platform
    arch = (arch_override or platform.machine() or "unknown").lower()
    if plat == "win32":
        os_key, os_label = "windows", "Windows"
    elif plat == "darwin":
        os_key, os_label = "macos", "macOS"
    else:
        os_key, os_label = "linux", "Linux"

    hw = dict(hw_override) if hw_override is not None else detect_image_hardware()
    ram_gb = float(hw.get("ram_gb") or 8.0)
    vram_gb = float(hw.get("vram_gb") or 0.0)
    threads = int(hw.get("cpu_threads") or os.cpu_count() or 4)
    backend = str(hw.get("recommended_backend") or ("metal" if os_key == "macos" and "arm" in arch else "cpu"))
    gpu_name = str(hw.get("gpu_name") or ("Apple Silicon Metal" if backend == "metal" else "CPU-only"))

    if ram_gb >= 24.0:
        tier = "workstation"
        tier_label = "Workstation (24+ GB RAM — runs 12B–35B MoE LLMs & local image-gen)"
    elif ram_gb >= 12.0:
        tier = "laptop"
        tier_label = "Laptop / Desktop (12–24 GB RAM — ideal for 4B–12B LLMs & ZIM/image search)"
    elif ram_gb >= 6.0:
        tier = "mid"
        tier_label = "Standard (6–12 GB RAM — best with 2B–4B GGUF models)"
    else:
        tier = "compact"
        tier_label = "Compact (<6 GB RAM — best with 270M–2B ultra-light GGUF models)"

    return {
        "platform": plat,
        "os_key": os_key,
        "os_label": os_label,
        "os_release": platform.release(),
        "arch": arch,
        "python_version": platform.python_version(),
        "python_executable": sys.executable,
        "python_ok": sys.version_info >= (3, 10),
        "ram_gb": round(ram_gb, 1),
        "vram_gb": round(vram_gb, 1),
        "cpu_threads": threads,
        "gpu_name": gpu_name,
        "recommended_backend": backend,
        "hardware_tier": tier,
        "hardware_tier_label": tier_label,
    }


def _current_os_key() -> str:
    if sys.platform == "win32":
        return "windows"
    if sys.platform == "darwin":
        return "macos"
    return "linux"


def _find_kiwix_serve(vault_dir: Path | None, os_key: str) -> str | None:
    exe = "kiwix-serve.exe" if os_key == "windows" else "kiwix-serve"
    if vault_dir and vault_dir.exists():
        rt = vault_dir / "runtime" / os_key
        if rt.exists():
            for p in rt.rglob(exe):
                if p.is_file():
                    return str(p)
    if os_key == _current_os_key():
        found = shutil.which(exe) or shutil.which("kiwix-serve")
        if found:
            return found
        if os_key == "macos":
            for hb in ("/opt/homebrew/bin/kiwix-serve", "/usr/local/bin/kiwix-serve"):
                if os.path.isfile(hb):
                    return hb
    return None


def _find_kiwix_manage(vault_dir: Path | None, os_key: str) -> str | None:
    exe = "kiwix-manage.exe" if os_key == "windows" else "kiwix-manage"
    if vault_dir and vault_dir.exists():
        rt = vault_dir / "runtime" / os_key
        if rt.exists():
            for p in rt.rglob(exe):
                if p.is_file():
                    return str(p)
    if os_key == _current_os_key():
        return shutil.which(exe) or shutil.which("kiwix-manage")
    return None


def _build_kiwix_library_xml(vault_dir: Path, os_key: str) -> dict[str, Any]:
    """Generate `<vault>/library.xml` using `kiwix-manage` if present, or portable XML fallback."""
    zims = sorted(vault_dir.rglob("*.zim"))
    lib_path = vault_dir / "library.xml"
    if not zims:
        return {"ok": True, "zim_count": 0, "library_path": str(lib_path), "method": "none"}
    km = _find_kiwix_manage(vault_dir, os_key)
    if km and os_key == _current_os_key():
        if lib_path.exists():
            lib_path.unlink()
        for z in zims:
            subprocess.run([km, str(lib_path), "add", str(z)], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return {"ok": True, "zim_count": len(zims), "library_path": str(lib_path), "method": "kiwix-manage"}
    # Portable XML fallback (usable when kiwix-manage is absent or cross-staging)
    from xml.sax.saxutils import escape as xml_escape
    lines = ['<?xml version="1.0" encoding="UTF-8"?>', '<library version="1.0">']
    for idx, z in enumerate(zims, start=1):
        rel = z.relative_to(vault_dir).as_posix()
        sz = z.stat().st_size
        lines.append(
            f'  <book id="okv-zim-{idx}" path="{xml_escape(rel)}" title="{xml_escape(z.stem)}" size="{max(1, sz // 1024)}" />'
        )
    lines.append("</library>")
    lib_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return {"ok": True, "zim_count": len(zims), "library_path": str(lib_path), "method": "xml-fallback"}


def _find_llama_server(vault_dir: Path | None, os_key: str, arch: str = "") -> str | None:
    exe = "llama-server.exe" if os_key == "windows" else "llama-server"
    if vault_dir and vault_dir.exists():
        rt = vault_dir / "runtime" / os_key
        if rt.exists():
            is_arm = "arm" in arch.lower() or "aarch64" in arch.lower()
            search_dirs = [rt]
            if os_key == "macos":
                pref = rt / ("llama.cpp-arm64" if is_arm else "llama.cpp-x64")
                alt = rt / ("llama.cpp-x64" if is_arm else "llama.cpp-arm64")
                search_dirs = [pref, rt / "llama.cpp", alt, rt]
            for sdir in search_dirs:
                if not sdir.exists():
                    continue
                for p in sdir.rglob(exe):
                    if p.is_file():
                        return str(p)
    if os_key == _current_os_key():
        found = shutil.which(exe) or shutil.which("llama-server")
        if found:
            return found
        if os_key == "macos":
            for hb in ("/opt/homebrew/bin/llama-server", "/usr/local/bin/llama-server"):
                if os.path.isfile(hb):
                    return hb
    return None


def _find_sd_cli_for_os(vault_dir: Path | None, os_key: str) -> dict[str, Any]:
    if os_key == _current_os_key():
        return find_sd_cli(vault_dir)
    exe = "sd-cli.exe" if os_key == "windows" else "sd-cli"
    if vault_dir and vault_dir.exists():
        rt = vault_dir / "runtime" / os_key
        if rt.exists():
            for p in rt.rglob(exe):
                if p.is_file():
                    backend = "metal" if os_key == "macos" else ("vulkan" if "vulkan" in str(p).lower() else "cpu")
                    return {"installed": True, "primary": {"path": str(p), "backend": backend}}
    return {"installed": False, "primary": None}


def _try_offline_extract_runtime(vault_dir: Path, kind: str, os_key: str, arch: str = "") -> str | None:
    """If a runtime archive (.zip/.tar.gz) is already on the drive in software/, extract it offline."""
    from .downloader import extract_runtime_archive
    is_arm = "arm" in arch.lower() or "aarch64" in arch.lower()
    specs: list[tuple[str, str]] = []
    if kind == "kiwix":
        if os_key == "windows":
            specs = [("*kiwix*win*.zip", "kiwix-tools-windows")]
        elif os_key == "macos":
            specs = [("*kiwix*macos*.tar.gz", "kiwix-tools-macos"), ("*kiwix*darwin*.tar.gz", "kiwix-tools-macos")]
        else:
            specs = [("*kiwix*linux*.tar.gz", "kiwix-tools")]
    elif kind == "llama":
        if os_key == "windows":
            specs = [("*llama*win*.zip", "llama-cpp-windows")]
        elif os_key == "macos":
            specs = (
                [("*llama*macos*arm64*.tar.gz", "llama-cpp-macos-arm64"), ("*llama*macos*x64*.tar.gz", "llama-cpp-macos-x64")]
                if is_arm
                else [("*llama*macos*x64*.tar.gz", "llama-cpp-macos-x64")]
            )
        else:
            specs = [("*llama*ubuntu*.tar.gz", "llama-cpp-linux"), ("*llama*linux*.tar.gz", "llama-cpp-linux")]
    for sw_dir in (vault_dir / "software", vault_dir / "ai"):
        if not sw_dir.exists():
            continue
        for pat, eid in specs:
            for arch_file in sorted(sw_dir.glob(pat), reverse=True):
                if arch_file.is_file():
                    out = extract_runtime_archive(eid, arch_file, vault_dir)
                    if out:
                        return str(out)
    return None


_NON_ZIM_DIRS = {
    "runtime", "software", "ai", "app", "site", "data", "scripts", "status",
    "media", "parity", "lan", "maps", ".git", "__pycache__",
}
_NON_ZIM_SUBDIRS = {
    "archive-org", "pubmed-central-oa", "arxiv-stem-subset", "usgs-topo-quads",
    "copernicus-dem-30", "pypi-github-dev-vault", "openalex-snapshot",
    "debian-amd64-subset", "video", "3d-models", "polyhaven-visuals", "audio",
    "hesperian-health-guides", "openstax", "kolibri", "argos-models",
}


def _fast_list_zims(vault_dir: Path | None) -> list[Path]:
    """Quickly find `.zim` files on the vault without crawling tens of thousands of software/STL/skill/media files."""
    if not vault_dir or not vault_dir.exists():
        return []
    found: list[Path] = []
    try:
        for entry in vault_dir.iterdir():
            if entry.is_file() and entry.suffix.lower() == ".zim":
                found.append(entry)
            elif entry.is_dir() and entry.name.lower() not in _NON_ZIM_DIRS and not entry.name.startswith("."):
                for dirpath, dirnames, filenames in os.walk(entry):
                    depth = len(Path(dirpath).relative_to(entry).parts)
                    if depth >= 3:
                        dirnames[:] = []
                    else:
                        dirnames[:] = [
                            d for d in dirnames
                            if d.lower() not in _NON_ZIM_DIRS and d.lower() not in _NON_ZIM_SUBDIRS and not d.startswith(".")
                        ]
                    for fn in filenames:
                        if fn.lower().endswith(".zim"):
                            found.append(Path(dirpath) / fn)
    except OSError:
        pass
    found.sort()
    return found


def _norm_match_path(raw: str) -> str:
    if not raw:
        return ""
    try:
        resolved = str(Path(raw).expanduser().resolve()).lower()
    except Exception:
        resolved = str(raw).lower()
    if resolved == "/":
        return "/"
    return resolved.rstrip("\\/")


def _path_matches_mount(vp_str: str, dp: str) -> bool:
    if not dp:
        return False
    if dp == "/":
        return vp_str.startswith("/")
    return vp_str == dp or vp_str.startswith(dp + os.sep) or vp_str.startswith(dp + "/") or vp_str.startswith(dp + "\\")


def _fast_detect_fs(vp: Path, os_key: str, drives_override: list[dict[str, Any]] | None) -> dict[str, Any]:
    """Detect mount filesystem quickly (<1 ms via Win32 GetVolumeInformationW on Windows)."""
    if drives_override is not None:
        vp_str = _norm_match_path(str(vp))
        matched = None
        for d in drives_override:
            dp = _norm_match_path(str(d.get("path") or ""))
            if _path_matches_mount(vp_str, dp):
                if matched is None or len(dp) > len(_norm_match_path(str(matched.get("path") or ""))):
                    matched = d
        if matched:
            return {
                "filesystem": str(matched.get("filesystem") or "").upper(),
                "drive_name": matched.get("name"),
                "read_only": bool(matched.get("read_only")),
            }
        return {}
    if sys.platform == "win32" and os_key == "windows":
        try:
            import ctypes
            root_str = vp.anchor or (str(vp)[:3])
            if root_str and not root_str.endswith("\\"):
                root_str += "\\"
            vol_buf = ctypes.create_unicode_buffer(261)
            fs_buf = ctypes.create_unicode_buffer(261)
            ok = ctypes.windll.kernel32.GetVolumeInformationW(
                ctypes.c_wchar_p(root_str), vol_buf, 261, None, None, None, fs_buf, 261
            )
            if ok:
                lbl = vol_buf.value.strip()
                drv_tag = root_str.rstrip("\\")
                return {
                    "filesystem": fs_buf.value.strip().upper(),
                    "drive_name": f"{drv_tag} ({lbl})" if lbl else drv_tag,
                    "read_only": False,
                }
        except Exception:
            pass
    try:
        drvs = list_drives()
        vp_str = _norm_match_path(str(vp))
        matched = None
        for d in drvs:
            dp = _norm_match_path(str(d.get("path") or ""))
            if _path_matches_mount(vp_str, dp):
                if matched is None or len(dp) > len(_norm_match_path(str(matched.get("path") or ""))):
                    matched = d
        if matched:
            return {
                "filesystem": str(matched.get("filesystem") or "").upper(),
                "drive_name": matched.get("name"),
                "read_only": bool(matched.get("read_only")),
            }
    except Exception:
        pass
    return {}


def _list_local_ggufs(vault_dir: Path | None) -> list[dict[str, Any]]:
    if not vault_dir or not vault_dir.exists():
        return []
    found: list[dict[str, Any]] = []
    seen: set[str] = set()
    for sub in (vault_dir / "ai", vault_dir / "models", vault_dir):
        if not sub.exists():
            continue
        it = sub.glob("*.gguf") if sub == vault_dir else sub.rglob("*.gguf")
        for p in it:
            if not p.is_file():
                continue
            rp = str(p.resolve())
            if rp in seen:
                continue
            seen.add(rp)
            sz = p.stat().st_size
            found.append({
                "name": p.stem,
                "filename": p.name,
                "path": rp,
                "size_bytes": sz,
                "size_human": human_bytes(sz),
            })
    found.sort(key=lambda x: x["size_bytes"], reverse=True)
    return found


def _find_offline_installers_on_drive(vault_dir: Path | None, os_key: str) -> list[dict[str, Any]]:
    """Scan `<vault>/software/apps`, `home-assistant`, `linux`, `3d-models` for ready offline tools."""
    if not vault_dir or not vault_dir.exists():
        return []
    sw_root = vault_dir / "software"
    if not sw_root.exists():
        return []

    os_exts = {
        "windows": (".exe", ".msi", ".zip"),
        "macos": (".dmg", ".pkg", ".zip"),
        "linux": (".appimage", ".deb", ".tar.xz", ".tar.gz", ".txz", ".zip"),
    }.get(os_key, (".zip",))

    catalog_hints = [
        ("python", "Python 3.14 Offline Runtime", "runtime", "Installs Python 3.14 offline so full OKV CLI/Web/MCP runs natively."),
        ("git-", "Git for Windows + Bash", "dev", "Version control plus Bash/SSH/curl/grep UNIX tools."),
        ("7z", "7-Zip Universal Archiver", "utility", "Extracts .7z, .tar.xz, .img.xz, .iso & compressed archives."),
        ("vscodium", "VSCodium Offline Code Editor", "dev", "Telemetry-free IDE with MCP client integration."),
        ("libreoffice", "LibreOffice Full Office Suite", "office", "Offline documents, spreadsheets & presentations."),
        ("firefox", "Firefox ESR Browser", "browser", "Offline browser for Kiwix, OKV Web UI & local HTML."),
        ("keepassxc", "KeePassXC Password Vault", "security", "Zero-cloud encrypted password manager."),
        ("veracrypt", "VeraCrypt Disk Encryption", "security", "Encrypted containers & full-disk volumes."),
        ("vlc", "VLC Media Player", "media", "Plays virtually all offline video & audio formats."),
        ("orcaslicer", "OrcaSlicer 3D Printer Slicer", "3d", "Turns offline STL/STEP/3MF models into printer G-code."),
        ("prusaslicer", "PrusaSlicer 3D Printer Slicer", "3d", "FDM & SLA resin slicer for offline 3D printing."),
        ("rufus", "Rufus Portable USB Flasher", "sysadmin", "Flashes bundled Linux ISOs & Home Assistant OS images to USB/SD."),
        ("ventoy", "Ventoy Multi-Boot USB Creator", "sysadmin", "Creates a single USB stick that boots all Linux ISOs."),
        ("freecad", "FreeCAD 3D Parametric CAD", "engineering", "Design mechanical replacement parts offline."),
        ("kicad", "KiCad PCB & Electronics EDA", "engineering", "Electronic schematics, simulation & PCB layout."),
        ("openscad", "OpenSCAD Code-Driven CAD", "engineering", "Parametric STL/SCAD compiler (works with BOSL2 & Gridfinity)."),
        ("qgis", "QGIS Offline Mapping GIS", "maps", "Inspect GeoTIFF topos, elevation DEMs & OSM layers."),
        ("sqlite", "DB Browser for SQLite", "dev", "Visually browse & query vault.db tables."),
        ("multipar", "MultiPar PAR2 Integrity Repair", "recovery", "Verify & repair bit-rot parity blocks."),
        ("blender", "Blender 3D Modeling & Animation", "3d", "Full 3D sculpting, rendering, mesh repair & animation suite."),
        ("audacity", "Audacity Audio Editor", "media", "Offline multitrack audio recording & editing."),
        ("calibre", "Calibre Offline eBook Library", "office", "Read, convert & organize offline EPUB/PDF/MOBI libraries."),
        ("ffmpeg", "FFmpeg Media Transcoder", "media", "Convert, inspect & repair any audio/video stream offline."),
        ("gimp", "GIMP Image Editor", "media", "Full raster image editing & photo retouching."),
        ("inkscape", "Inkscape Vector Graphics", "media", "SVG illustration, diagrams & CAD laser-cut paths."),
        ("krita", "Krita Digital Painting", "media", "Offline digital illustration & texture painting."),
        ("handbrake", "HandBrake Video Transcoder", "media", "Batch offline video compression & conversion."),
        ("obs", "OBS Studio Screen & Capture", "media", "Offline screen recording & camera capture."),
        ("godot", "Godot Offline Engine", "dev", "Cross-platform 2D/3D engine & interactive simulation builder."),
        ("gpg4win", "Gpg4win OpenPGP Encryption", "security", "Verify detached PGP signatures & encrypt sensitive files."),
        ("syncthing", "Syncthing Peer-to-Peer Sync", "security", "LAN/local file sync across machines without cloud servers."),
        ("thunderbird", "Thunderbird Offline Mail", "office", "Offline email/archive reader & OpenPGP client."),
        ("wireshark", "Wireshark Network Analyzer", "sysadmin", "Offline packet capture & LAN diagnostics."),
        ("sumatrapdf", "SumatraPDF Fast Document Reader", "office", "Ultra-fast offline PDF, EPUB, DjVu & CHM viewer."),
        ("notepad", "Notepad++ / Text Editor", "dev", "Lightweight offline source code & log editor."),
        ("hugo", "Hugo Static Site Generator", "dev", "Build local HTML documentation sites offline."),
    ]

    found: list[dict[str, Any]] = []
    apps_dir = sw_root / "apps"
    if apps_dir.exists():
        for f in sorted(apps_dir.iterdir()):
            if not f.is_file():
                continue
            low = f.name.lower()
            if low.endswith(".apk"):
                continue
            if not any(low.endswith(ext) for ext in os_exts):
                continue
            # Filter out obvious other-OS binaries in zip/tar form
            if os_key == "windows" and any(x in low for x in ("linux", "macos", "darwin", "appimage", "debian")):
                continue
            if os_key == "linux" and any(x in low for x in ("win64", "win32", "windows", "macos", "darwin", ".exe", ".msi")):
                continue
            if os_key == "macos" and any(x in low for x in ("win64", "win32", "windows", "linux", ".exe", ".msi")):
                continue
            label = f.stem
            group = "app"
            desc = "Offline open-source installer bundled on the vault drive."
            for prefix, lbl, grp, dsc in catalog_hints:
                if prefix in low:
                    label, group, desc = lbl, grp, dsc
                    break
            found.append({
                "id": f"app:{f.name}",
                "name": label,
                "filename": f.name,
                "group": group,
                "description": desc,
                "path": str(f),
                "size_bytes": f.stat().st_size,
                "size_human": human_bytes(f.stat().st_size),
                "selectable": True,
                "default_selected": False,
            })
    return found


# ----------------------------------------------------------------- Full Dependency & Vault Check

def inspect_dependencies(
    root: Path,
    vault_dir: Path | None,
    *,
    host: dict[str, Any] | None = None,
    drives_override: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Check every runtime, Python package, DB, AI runtime, agent workspace & drive health item.

    Returns exact statuses (`ok`, `warning`, `missing`, `error`), actionable fix hints,
    and selectable install items so the walkthrough clearly explains what can be added or fixed.
    """
    h = host or inspect_host_system()
    os_key = h["os_key"]
    vp = Path(vault_dir).expanduser().resolve() if vault_dir else None
    vault_exists = bool(vp and vp.exists())

    deps: list[dict[str, Any]] = []
    warnings: list[dict[str, Any]] = []
    errors: list[dict[str, Any]] = []

    def add_dep(
        did: str,
        name: str,
        category: str,
        status: str,
        summary: str,
        *,
        required: bool = False,
        installable: bool = False,
        default_select: bool = False,
        path: str | None = None,
        version: str | None = None,
        error_detail: str | None = None,
        fix_hint: str = "",
        offline_installer: str | None = None,
    ) -> None:
        rec = {
            "id": did,
            "name": name,
            "category": category,
            "status": status,  # ok | warning | missing | error
            "required": required,
            "installable": installable,
            "default_selected": bool(default_select and installable and status != "ok"),
            "summary": summary,
            "path": path,
            "version": version,
            "error_detail": error_detail,
            "fix_hint": fix_hint,
            "offline_installer": offline_installer,
        }
        deps.append(rec)
        if status == "error":
            errors.append({"id": did, "name": name, "detail": error_detail or summary, "fix_hint": fix_hint})
        elif status in ("warning", "missing") and required:
            warnings.append({"id": did, "name": name, "detail": error_detail or summary, "fix_hint": fix_hint})

    # 1. Python 3.10+
    py_offline = None
    if vp and os_key == "windows":
        cands = list((vp / "software" / "apps").glob("python-*.exe")) if (vp / "software" / "apps").exists() else []
        if cands:
            py_offline = str(cands[0])
    if h["python_ok"]:
        add_dep(
            "python_runtime", "Python 3.10+ Runtime", "core", "ok",
            f"Python {h['python_version']} detected.",
            required=True, path=h["python_executable"], version=h["python_version"],
            offline_installer=py_offline,
        )
    else:
        add_dep(
            "python_runtime", "Python 3.10+ Runtime", "core", "error",
            f"Python {h['python_version']} is too old (3.10+ required).",
            required=True, installable=bool(py_offline), default_select=bool(py_offline),
            path=h["python_executable"], version=h["python_version"],
            error_detail=f"Detected Python {h['python_version']} < 3.10",
            fix_hint="Install Python 3.10+ (offline Windows installer is bundled in software/apps/).",
            offline_installer=py_offline,
        )

    # 2. PyYAML (sole external runtime dependency)
    has_yaml = importlib.util.find_spec("yaml") is not None
    yaml_ver = None
    if has_yaml:
        try:
            import yaml as _y
            yaml_ver = getattr(_y, "__version__", "installed")
        except Exception as ex:
            has_yaml = False
            yaml_ver = str(ex)
    if has_yaml:
        add_dep(
            "pyyaml", "PyYAML (catalog.yaml parser)", "core", "ok",
            f"PyYAML {yaml_ver} available (sole third-party dependency).",
            required=True, version=str(yaml_ver),
        )
    else:
        add_dep(
            "pyyaml", "PyYAML (catalog.yaml parser)", "core", "missing",
            "PyYAML is not installed in this Python environment.",
            required=True, installable=True, default_select=True,
            error_detail="ModuleNotFoundError: No module named 'yaml'",
            fix_hint="Select PyYAML here to run `python -m pip install pyyaml>=6`, or run OKV using the standalone okv-app executable.",
        )

    # 3. SQLite3 + FTS5 + vault.db
    fts5_ok = False
    fts5_err = None
    try:
        conn = sqlite3.connect(":memory:")
        conn.execute("CREATE VIRTUAL TABLE _t USING fts5(x)")
        conn.close()
        fts5_ok = True
    except Exception as ex:
        fts5_err = str(ex)

    db_path = (vp / DEFAULT_DB_NAME) if vault_exists else (root / DEFAULT_DB_NAME)
    if not fts5_ok:
        add_dep(
            "vault_db", "SQLite3 FTS5 Database (vault.db)", "core", "error",
            "Python sqlite3 lacks FTS5 extension.",
            required=True, error_detail=fts5_err,
            fix_hint="Upgrade to standard Python 3.10+ (includes SQLite FTS5 built in).",
        )
    elif db_path.exists() and db_path.stat().st_size > 4096:
        add_dep(
            "vault_db", "SQLite3 FTS5 Database (vault.db)", "core", "ok",
            f"Ready ({human_bytes(db_path.stat().st_size)}) with Porter-stemmed full-text search.",
            required=True, installable=True, default_select=False, path=str(db_path),
            version=sqlite3.sqlite_version,
        )
    else:
        add_dep(
            "vault_db", "SQLite3 FTS5 Database (vault.db)", "core", "missing",
            "vault.db has not been built for this drive yet.",
            required=True, installable=True, default_select=True, path=str(db_path),
            error_detail=f"Missing database file: {db_path}",
            fix_hint="Select this item to build vault.db automatically (takes ~5–15 seconds).",
        )

    # 4. Vault drive filesystem & free-space check (critical for macOS NTFS & FAT32!)
    drive_info: dict[str, Any] = {"connected": vault_exists, "path": str(vp) if vp else None}
    if vault_exists and vp:
        try:
            usage = shutil.disk_usage(vp)
            drive_info["total_bytes"] = usage.total
            drive_info["free_bytes"] = usage.free
            drive_info["free_human"] = human_bytes(usage.free)
            drive_info["total_human"] = human_bytes(usage.total)
        except Exception:
            pass
        # Detect filesystem quickly (sub-millisecond on Windows via Win32 API)
        fs_meta = _fast_detect_fs(vp, os_key, drives_override)
        fs_type = str(fs_meta.get("filesystem") or "").upper()
        if fs_type:
            drive_info["filesystem"] = fs_type
        if fs_meta.get("drive_name"):
            drive_info["drive_name"] = fs_meta["drive_name"]
        if "read_only" in fs_meta:
            drive_info["read_only"] = bool(fs_meta["read_only"])

        writable = os.access(vp, os.W_OK)
        if os_key == "macos" and fs_type == "NTFS":
            writable = False
        drive_info["writable"] = writable

        if os_key == "macos" and fs_type == "NTFS":
            add_dep(
                "drive_filesystem", "Vault Drive Filesystem & Permissions", "drive", "warning",
                f"NTFS drive detected on macOS (read-only by default — {drive_info.get('free_human', '?')} free).",
                path=str(vp),
                error_detail="macOS mounts NTFS volumes read-only; browsing ZIMs & AI read work, but saving new files/agent registry requires exFAT or a local macOS folder.",
                fix_hint="For cross-platform Windows/macOS/Linux write access, format portable drives as GPT + exFAT (128 KB clusters).",
            )
        elif fs_type == "FAT32":
            add_dep(
                "drive_filesystem", "Vault Drive Filesystem & Permissions", "drive", "warning",
                "FAT32 filesystem detected (strict 4 GiB max file size).",
                path=str(vp),
                error_detail="FAT32 cannot hold >4 GiB ZIMs, GGUF models, or Linux ISOs.",
                fix_hint="Reformat drive as GPT + exFAT (128 KB clusters) for full-size archives.",
            )
        elif not writable:
            add_dep(
                "drive_filesystem", "Vault Drive Filesystem & Permissions", "drive", "error",
                f"Vault folder is not writable: {vp}",
                required=True, path=str(vp),
                error_detail=f"PermissionError: Cannot write to {vp}",
                fix_hint="Check drive mount permissions or read-only switch before installing components onto the drive.",
            )
        else:
            free_b = drive_info.get("free_bytes", 0)
            st_fs = "warning" if (free_b and free_b < 2 * 1024**3) else "ok"
            add_dep(
                "drive_filesystem", "Vault Drive Filesystem & Permissions", "drive", st_fs,
                f"Mounted read/write ({fs_type or 'local'} · {drive_info.get('free_human', '?')} free).",
                path=str(vp),
                fix_hint="Keep at least 2–10 GB free for vault.db rebuilds and generated images." if st_fs == "warning" else "",
            )
    else:
        add_dep(
            "drive_filesystem", "Vault Drive Connection", "drive", "missing",
            "No portable vault drive selected yet.",
            required=True,
            error_detail="Vault directory not connected or path does not exist.",
            fix_hint="Plug in your OKV drive or choose a folder in the Drive Setup Wizard.",
        )

    # 5. Kiwix Serve & library.xml
    zim_files = _fast_list_zims(vp) if vault_exists and vp else []
    kiwix_bin = _find_kiwix_serve(vp, os_key)
    lib_xml = (vp / "library.xml") if vault_exists and vp else None
    if kiwix_bin and (not zim_files or (lib_xml and lib_xml.exists())):
        add_dep(
            "kiwix_runtime", f"Kiwix ZIM Server ({os_key})", "knowledge", "ok",
            f"kiwix-serve ready ({len(zim_files)} ZIM archive(s) indexed).",
            path=kiwix_bin,
        )
    elif kiwix_bin and zim_files and (not lib_xml or not lib_xml.exists()):
        add_dep(
            "kiwix_runtime", f"Kiwix Library Index (library.xml)", "knowledge", "missing",
            f"kiwix-serve found, but library.xml needs rebuilding for {len(zim_files)} ZIM(s).",
            installable=True, default_select=True, path=kiwix_bin,
            error_detail=f"Missing {lib_xml}",
            fix_hint="Select this item to auto-generate library.xml from your .zim files.",
        )
    else:
        add_dep(
            "kiwix_runtime", f"Kiwix ZIM Server ({os_key})", "knowledge", "missing",
            f"kiwix-serve binary for {os_key} not found ({len(zim_files)} ZIM(s) on drive).",
            installable=True, default_select=bool(zim_files),
            error_detail=f"No kiwix-serve found under runtime/{os_key}/ or PATH.",
            fix_hint=f"Select to download & extract kiwix-tools for {os_key} (requires internet), or install kiwix-tools via OS package manager.",
        )

    # 6. llama.cpp Local AI Server & GGUF Models
    llama_bin = _find_llama_server(vp, os_key, h["arch"]) if vault_exists else None
    ggufs = _list_local_ggufs(vp) if vault_exists and vp else []
    if llama_bin and ggufs:
        add_dep(
            "llama_runtime", f"Local AI Engine — llama.cpp ({os_key})", "ai", "ok",
            f"llama-server ready with {len(ggufs)} GGUF model(s) on drive.",
            path=str(llama_bin),
        )
    elif not llama_bin:
        add_dep(
            "llama_runtime", f"Local AI Engine — llama.cpp ({os_key})", "ai", "missing",
            f"llama-server binary for {os_key} not found ({len(ggufs)} GGUF model(s) on drive).",
            installable=True, default_select=True,
            error_detail=f"No llama-server binary found in runtime/{os_key}/ or PATH.",
            fix_hint=f"Select to download & extract the latest llama.cpp runtime for {os_key} ({h['arch']}).",
        )
    else:
        add_dep(
            "llama_runtime", "Local AI GGUF Models", "ai", "warning",
            "llama-server is installed, but no .gguf model files were found in ai/.",
            path=str(llama_bin),
            error_detail="0 .gguf model weights detected on vault drive.",
            fix_hint="Download a GGUF model (e.g., Gemma 3 270M, Qwen 3.5 2B, or Gemma 4 E4B) via Drive Setup Wizard.",
        )

    # 7. stable-diffusion.cpp (Offline Image Generation)
    sd_info = _find_sd_cli_for_os(vp, os_key) if vault_exists else {"installed": False}
    img_stack = discover_image_gen_stack(vp) if vault_exists else {"ready_count": 0, "models": []}
    if sd_info.get("installed"):
        add_dep(
            "sd_cpp_runtime", f"Offline Image-Gen Engine — sd.cpp ({os_key})", "visual", "ok",
            f"sd-cli ready ({(sd_info.get('primary') or {}).get('backend', 'cpu')}) · {img_stack.get('ready_count', 0)}/{len(img_stack.get('models') or [])} image models ready.",
            path=(sd_info.get("primary") or {}).get("path"),
        )
    else:
        add_dep(
            "sd_cpp_runtime", f"Offline Image-Gen Engine — sd.cpp ({os_key})", "visual", "missing",
            f"sd-cli binary for {os_key} not installed yet (optional for local image generation).",
            installable=True, default_select=False,
            error_detail=f"No sd-cli found under runtime/{os_key}/ or PATH.",
            fix_hint="Select to install stable-diffusion.cpp for local FLUX / Z-Image / Qwen-Image synthesis.",
        )

    # 8. Agent Souls (7 SOUL.md), Toggleable SKILL.md Packs (18) & MCP stdio Server
    soul_ok = bool(vp and (vp / "ai" / "agents" / "SOUL.md").exists())
    mcp_ok = bool(vp and (vp / "ai" / "agents" / "mcp" / "okv_mcp_server.py").exists() and (vp / "ai" / "agents" / "mcp" / "mcp-config.json").exists())
    if soul_ok and mcp_ok:
        sk = list_modular_skills(vp, agent_id="coordinator")
        add_dep(
            "agent_workspace", "Agent Souls (SOUL.md), Modular Skills & MCP Server", "agents", "ok",
            f"{len(AGENT_TEMPLATES)} SOUL.md personas · {sk['enabled_count']}/{sk['total']} SKILL.md packs ON · MCP stdio ready.",
            installable=True, default_select=False,
            path=str(vp / "ai" / "agents"),
        )
    else:
        add_dep(
            "agent_workspace", "Agent Souls (SOUL.md), Modular Skills & MCP Server", "agents", "missing",
            "Agent SOUL.md personas, 18 toggleable SKILL.md packs & MCP config need provisioning.",
            required=True, installable=True, default_select=True,
            error_detail="Missing ai/agents/SOUL.md or ai/agents/mcp/mcp-config.json on drive.",
            fix_hint="Select this item (100% offline, takes <1 second) to write all 7 SOUL.md personas, 18 SKILL.md packs & MCP server.",
        )

    # 9. Hermes Agent Config & Skills
    hst = hermes_status(vp) if vault_exists else {"configured": False, "bundled": False}
    if hst.get("configured"):
        add_dep(
            "hermes_config", "Hermes Agent Config & Tool Bridge", "agents", "ok",
            f"Configured ({len(hst.get('skills') or [])} Hermes skills · wired to MCP + llama-server).",
            installable=True, default_select=False,
            path=hst.get("config_path"),
        )
    else:
        add_dep(
            "hermes_config", "Hermes Agent Config & Tool Bridge", "agents", "missing",
            "Hermes Agent config.yaml is not provisioned for this machine yet.",
            installable=True, default_select=True,
            error_detail="Missing ai/hermes/config.yaml",
            fix_hint="Select this item (100% offline, <1 second) to wire Hermes Agent to your local llama-server & MCP tools.",
        )

    # 10. Fast Downloader (aria2c / curl)
    aria_path = None
    if vp and os_key == "windows" and (vp / "runtime" / "windows" / "aria2" / "aria2c.exe").exists():
        aria_path = str(vp / "runtime" / "windows" / "aria2" / "aria2c.exe")
    else:
        aria_path = shutil.which("aria2c") or shutil.which("curl")
    add_dep(
        "downloader_cli", "Fast Resumable Downloader (aria2c / curl)", "tools",
        "ok" if aria_path else "warning",
        f"Available at {aria_path}" if aria_path else "Built-in Python urllib downloader will be used (slower than aria2c).",
        path=aria_path,
        fix_hint="" if aria_path else "Optional: install aria2c or curl for faster multi-connection updates.",
    )

    # 10b. Optional Offline SigLIP2 ONNX Neural Vision Wheels (from local PyPI vault)
    wheels_dir = (vp / "tech" / "pypi-dev-vault" / "wheels") if vault_exists else None
    has_wheels_dir = bool(wheels_dir and wheels_dir.is_dir())
    s2_mods = {m: (importlib.util.find_spec(m) is not None) for m in ("onnxruntime", "numpy", "PIL")}
    s2_missing = [pkg for mod, pkg in (("onnxruntime", "onnxruntime"), ("numpy", "numpy"), ("PIL", "pillow")) if not s2_mods[mod]]
    if not s2_missing:
        add_dep(
            "siglip2_wheels", "SigLIP2 Neural Vision Wheels (onnxruntime / numpy / pillow)", "ai",
            "ok",
            "Installed — full pixel-level SigLIP2 ONNX visual search & numpy fast vector scoring active.",
            installable=False,
        )
    elif has_wheels_dir:
        add_dep(
            "siglip2_wheels", "SigLIP2 Neural Vision Wheels (onnxruntime / numpy / pillow)", "ai",
            "missing",
            f"Missing {', '.join(s2_missing)} (pure-Python okv-dense-256 works now; offline wheels staged in tech/pypi-dev-vault/wheels).",
            installable=True, default_select=False,
            path=str(wheels_dir),
            fix_hint=f"Run `okv onboard --vault \"{vp}\" --install siglip2_wheels` to install offline from tech/pypi-dev-vault/wheels.",
        )
    else:
        add_dep(
            "siglip2_wheels", "SigLIP2 Neural Vision Wheels (onnxruntime / numpy / pillow)", "ai",
            "warning",
            f"Optional: missing {', '.join(s2_missing)} for pixel-level SigLIP2 ONNX embeddings (pure-Python vectors work offline without them).",
            installable=False,
            fix_hint="Sync `pypi-github-dev-vault` to enable fully offline wheel installation.",
        )

    # 11. OS Login Auto-Update Watcher (optional host integration)
    exe_cmd = sys.executable if getattr(sys, "frozen", False) else f'"{sys.executable}" -m okv.cli'
    autostart_info = generate_autostart_files(exe_cmd, root_dir=root)
    autostart_exists = Path(autostart_info["target_path"]).exists()
    add_dep(
        "autostart_watcher", f"Plug-In Auto-Sync Watcher ({os_key} login)", "host",
        "ok" if autostart_exists else "missing",
        "Installed — automatically detects OKV drives on reconnect." if autostart_exists else "Optional: auto-detect & sync OKV drives whenever plugged in.",
        installable=True, default_select=False,
        path=autostart_info["target_path"],
        fix_hint=autostart_info["instructions"],
    )

    # 12. Android USB-C Companion APK & Termux Launcher readiness on the drive
    from .android_tools import inspect_android_vault
    and_info = inspect_android_vault(vp, root)
    if and_info["okv_android_apk_present"] and and_info["termux_launcher_present"]:
        add_dep(
            "android_companion", "Android USB-C Companion APK & Bundled Mobile Apps", "mobile", "ok",
            f"OKV-ANDROID.apk ({and_info['okv_android_apk_size']}) + Termux launcher + {and_info['companion_ready_count']}/{and_info['companion_total']} Android companion APKs ready.",
            path=and_info["okv_android_apk_path"],
        )
    elif and_info["bundled_apk_count"] > 0 or and_info["termux_launcher_present"]:
        add_dep(
            "android_companion", "Android USB-C Companion APK & Bundled Mobile Apps", "mobile", "warning",
            f"{and_info['bundled_apk_count']} companion APK(s) on drive; OKV-ANDROID.apk {'present' if and_info['okv_android_apk_present'] else 'not yet staged at drive root'}.",
            installable=True, default_select=False,
            path=and_info["okv_android_apk_path"] or and_info["termux_launcher_path"],
            fix_hint="Run `okv stage --dest <vault>` or download `okv-android-universal.apk` from GitHub Releases to place OKV-ANDROID.apk on the drive root.",
        )
    else:
        add_dep(
            "android_companion", "Android USB-C Companion APK & Bundled Mobile Apps", "mobile", "missing",
            "Optional: stage OKV-ANDROID.apk & okv-start-android-termux.sh to browse this drive from Android phones/tablets.",
            installable=True, default_select=False,
            fix_hint="Run `okv stage --dest <vault>` (or download `okv-android-apk` + `kiwix-android-apk`) for plug-and-play Android USB-C use.",
        )

    offline_apps = _find_offline_installers_on_drive(vp, os_key)
    vault_summary = (inspect_vault_dir(vp) or {}) if (vault_exists and vp) else {}
    return {
        "ok": True,
        "checked_at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
        "host": h,
        "drive": drive_info,
        "vault_summary": {
            "zim_count": len(zim_files),
            "gguf_count": len(ggufs),
            "image_models_ready": img_stack.get("ready_count", 0),
            "offline_apps_count": len(offline_apps),
            "kit": vault_summary.get("kit"),
            "installed_items": vault_summary.get("downloaded_count", 0),
        },
        "dependencies": deps,
        "offline_apps": offline_apps,
        "counts": {
            "ok": sum(1 for d in deps if d["status"] == "ok"),
            "warning": sum(1 for d in deps if d["status"] == "warning"),
            "missing": sum(1 for d in deps if d["status"] == "missing"),
            "error": sum(1 for d in deps if d["status"] == "error"),
            "total": len(deps),
        },
        "warnings": warnings,
        "errors": errors,
        "ready_for_launch": len(errors) == 0 and h["python_ok"] and has_yaml,
    }


# ----------------------------------------------------------------- Smart System-Aware Agent & Model Recommender

def recommend_agent_setup(
    vault_dir: Path | None,
    *,
    host: dict[str, Any] | None = None,
    zim_count: int | None = None,
    image_models_ready: int | None = None,
) -> dict[str, Any]:
    """Score all local GGUF models & specialized SOUL.md agents against host RAM/GPU and installed drive content."""
    h = host or inspect_host_system()
    ram_gb = float(h["ram_gb"])
    vram_gb = float(h["vram_gb"])
    effective_mem_gb = max(ram_gb, vram_gb)
    vp = Path(vault_dir).expanduser().resolve() if vault_dir else None

    ggufs = _list_local_ggufs(vp) if (vp and vp.exists()) else []
    scored_models: list[dict[str, Any]] = []
    for g in ggufs:
        fname = g["filename"]
        sz_bytes = int(g.get("size_bytes") or 0)
        sz_gb = sz_bytes / (1024**3)
        # Skip mmproj / vision adapters / image-gen diffusion weights from chat LLM recommendations
        low = fname.lower()
        if any(tok in low for tok in ("mmproj", "flux", "z-image", "qwen-image", "siglip", "-vision-", "vision-f16")):
            continue
        prof = resolve_model_profile(fname, size_bytes=sz_bytes or None)
        est_ram_gb = max(1.2, sz_gb * 1.45 + 0.8)
        fits = est_ram_gb <= effective_mem_gb * 0.85
        score = 50
        reasons: list[str] = []
        if fits:
            score += 35
            reasons.append(f"Fits comfortably in {ram_gb:.0f} GB RAM (~{est_ram_gb:.1f} GB needed)")
            # Prefer the strongest model that comfortably fits without swapping
            if 3.0 <= sz_gb <= effective_mem_gb * 0.45:
                score += 22
                reasons.append("Sweet-spot quality & speed balance for this system")
            elif sz_gb > effective_mem_gb * 0.45:
                score += 10
                reasons.append("High capability (uses larger share of RAM)")
            else:
                score += 6
                reasons.append("Ultra-fast low-RAM footprint")
        else:
            score -= 40
            reasons.append(f"Needs ~{est_ram_gb:.1f} GB RAM (may swap/OOM on {ram_gb:.0f} GB host)")
        if "gemma-4" in low or "qwen3.5" in low or "qwen4" in low:
            score += 10
            reasons.append("Modern tool-calling & reasoning architecture")
        if "uncensored" in low or "abliterated" in low:
            reasons.append("Uncensored / abliterated PirateFace track")
        scored_models.append({
            "filename": fname,
            "path": g["path"],
            "size_human": g["size_human"],
            "size_gb": round(sz_gb, 2),
            "est_ram_gb": round(est_ram_gb, 1),
            "fits_host": fits,
            "profile_id": prof.get("id"),
            "profile_label": prof.get("label"),
            "tier": prof.get("tier"),
            "score": score,
            "reasons": reasons,
        })
    scored_models.sort(key=lambda x: (-int(x["fits_host"]), -x["score"], x["size_gb"]))
    recommended_model = scored_models[0] if scored_models else None

    # Inspect what domain assets exist on the drive to highlight best-fit agents (fast targeted checks)
    has_ha = bool(vp and (vp / "software" / "home-assistant").exists() and any((vp / "software" / "home-assistant").iterdir()))
    has_linux = bool(vp and (vp / "software" / "linux").exists() and any((vp / "software" / "linux").iterdir()))
    has_3d = bool(vp and (vp / "software" / "3d-models").exists() and any((vp / "software" / "3d-models").iterdir()))
    has_hesperian = bool(vp and (vp / "medical" / "hesperian-health-guides").exists() and any((vp / "medical" / "hesperian-health-guides").iterdir()))
    has_who_eml = bool(vp and (vp / "medical").exists() and any((vp / "medical").glob("*WHO*EML*.pdf")))
    has_openstax = bool(vp and (vp / "education" / "openstax").exists() and any((vp / "education" / "openstax").iterdir()))
    has_fm = bool(vp and (
        (vp / "survival" / "field-manual-vault").exists()
        or ((vp / "survival").exists() and any((vp / "survival").glob("*field-manual*")))
    ))
    has_zims = (zim_count > 0) if zim_count is not None else bool(_fast_list_zims(vp))
    if image_models_ready is not None:
        ready_img_cnt = int(image_models_ready)
    else:
        img_stack = discover_image_gen_stack(vp) if (vp and vp.exists()) else {"ready_count": 0}
        ready_img_cnt = int(img_stack.get("ready_count", 0))
    has_img_gen = ready_img_cnt > 0

    agents_out: list[dict[str, Any]] = []
    for tid, tmpl in AGENT_TEMPLATES.items():
        readiness = "ready"
        highlights: list[str] = []
        best_for = tmpl["role"]
        if tid == "coordinator":
            highlights.append("Best default all-rounder — routes across all skills & can spawn specialists")
            if has_zims:
                highlights.append("Kiwix ZIMs + SQLite FTS5 ready")
        elif tid == "visual-analyst":
            highlights.append(f"Offline image search ready; {ready_img_cnt} local image-gen model(s) ready")
            if not has_img_gen:
                readiness = "partial"
                highlights.append("Image search works now; install sd-cli + GGUF models for synthesis")
        elif tid == "home-automation":
            highlights.append("HAOS x86-64/RPi5/RPi4/VM + FOSS APK bundled on drive" if has_ha else "Ready for offline Home Assistant YAML & local IoT guidance")
        elif tid == "sysadmin-linux":
            highlights.append("Ubuntu 26.04 LTS + lightweight Linux ISOs + Rufus/Ventoy ready" if has_linux else "Ready for Linux rescue, SQLite & PAR2 guidance")
        elif tid == "field-ops":
            highlights.append("6,472 T.REX ARMS Field Manuals + medical ZIMs + GIS/Radio tools ready" if has_fm else "Ready for offline maps, comms & survival lookup")
        elif tid == "creative-media":
            highlights.append("Thingi10K 10k STLs, BOSL2, OrcaSlicer, FreeCAD, KiCad & Blender ready" if has_3d else "Ready for CAD, 3D printing, media & eBook workflows")
        elif tid == "security-crypto":
            highlights.append("KeePassXC/DX, VeraCrypt, Gpg4win, Syncthing, Briar & Tails ready")
        elif tid == "village-health-worker":
            if has_hesperian or has_who_eml:
                parts = []
                if has_hesperian:
                    parts.append("Hesperian Health Guides")
                if has_who_eml:
                    parts.append("WHO Essential Medicines Lists")
                highlights.append(" + ".join(parts) + " installed on drive with austere safety guardrails")
            else:
                highlights.append("Ready for WikiMed/MedlinePlus; run `okv resilience-sync --id hesperian-health-guides` to mirror Hesperian offline")
        elif tid == "farmer-mentor":
            highlights.append("Appropedia, Gardenology, USDA 2015 Canning & OpenStax Biology ready" if has_openstax else "Ready for sustainable farming, seed saving & USDA home canning guidance")
        elif tid == "energy-advisor":
            highlights.append("Energypedia, Appropedia, Low-Tech Magazine, zimgit-water & iFixit ready")
        elif tid == "media-curator":
            highlights.append("Offline audio (LibriVox, Classical/78rpm, FSI, NASA, Birdsong), Art Museums CC0, Wikimedia & Whisper/Piper Voice AI ready")
        elif tid == "science-researcher":
            highlights.append("PubMed Central OA, arXiv STEM, MIT OCW, USGS Topo Quads, Copernicus DEM & Offline PyPI ready")

        agents_out.append({
            "id": tid,
            "name": tmpl["name"],
            "role": best_for,
            "recommended_default": tid == "coordinator",
            "readiness": readiness,
            "default_skills": list(tmpl["default_skills"]),
            "allowed_tools_count": len(tmpl["allowed_tools"]),
            "highlights": highlights,
            "soul_preview": "\n".join(tmpl["soul_md"].splitlines()[:6]),
        })

    return {
        "ok": True,
        "host": h,
        "recommended_model": recommended_model,
        "models": scored_models,
        "recommended_agent_id": "coordinator",
        "agents": agents_out,
        "skills_total": len(MODULAR_SKILLS),
    }


# ----------------------------------------------------------------- Selectable Dependency Installer & Error Debugger

def _diagnostics_log_path(vault_dir: Path | None) -> Path:
    if vault_dir and Path(vault_dir).exists() and os.access(vault_dir, os.W_OK):
        return Path(vault_dir) / "install-diagnostics.json"
    return config_dir() / "install-diagnostics.json"


def _save_diagnostics(vault_dir: Path | None, payload: dict[str, Any]) -> str:
    p = _diagnostics_log_path(vault_dir)
    try:
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, p)
    except Exception:
        pass
    return str(p)


def load_last_diagnostics(vault_dir: Path | None) -> dict[str, Any]:
    for cand in (_diagnostics_log_path(vault_dir), config_dir() / "install-diagnostics.json"):
        if cand.exists():
            try:
                return json.loads(cand.read_text(encoding="utf-8"))
            except Exception:
                pass
    return {"ok": True, "runs": [], "message": "No installation diagnostics recorded yet."}


def install_selected_dependencies(
    root: Path,
    vault_dir: Path | None,
    selected_ids: list[str],
    *,
    ai_port: int = 8089,
    kiwix_port: int = 8080,
    okv_port: int = 8765,
    dry_run: bool = False,
    allow_launch_gui_installers: bool = False,
    host_override: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Install/configure user-selected dependencies while capturing EVERY error with full debug context."""
    vp = Path(vault_dir).expanduser().resolve() if vault_dir else None
    host = host_override or inspect_host_system()
    results: list[dict[str, Any]] = []
    errors: list[dict[str, Any]] = []

    def record(
        item_id: str,
        name: str,
        status: str,
        message: str,
        *,
        command: str = "",
        exit_code: int = 0,
        stdout: str = "",
        stderr: str = "",
        fix_hint: str = "",
    ) -> None:
        rec = {
            "id": item_id,
            "name": name,
            "status": status,  # installed | skipped | dry_run | error
            "message": message,
            "command": command,
            "exit_code": exit_code,
            "stdout": stdout[-2000:],
            "stderr": stderr[-2000:],
            "fix_hint": fix_hint,
        }
        results.append(rec)
        if status == "error":
            errors.append(rec)

    for raw_id in selected_ids:
        did = str(raw_id).strip()
        if not did:
            continue
        try:
            if did == "pyyaml":
                cmd = [sys.executable, "-m", "pip", "install", "pyyaml>=6"]
                if dry_run:
                    record(did, "PyYAML", "dry_run", "Would install pyyaml>=6 via pip.", command=" ".join(cmd))
                    continue
                if importlib.util.find_spec("yaml") is not None:
                    record(did, "PyYAML", "skipped", "PyYAML is already installed.", command=" ".join(cmd))
                    continue
                proc = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
                if proc.returncode == 0:
                    record(did, "PyYAML", "installed", "Installed pyyaml>=6 cleanly.", command=" ".join(cmd), stdout=proc.stdout, stderr=proc.stderr)
                else:
                    record(
                        did, "PyYAML", "error", "Failed to install pyyaml via pip.",
                        command=" ".join(cmd), exit_code=proc.returncode, stdout=proc.stdout, stderr=proc.stderr,
                        fix_hint="If this machine is offline, run the standalone okv-app binary or install PyYAML once when online.",
                    )

            elif did == "vault_db":
                if not vp or not vp.exists():
                    record(did, "SQLite FTS5 vault.db", "error", "No valid vault directory connected.", exit_code=2, fix_hint="Connect your OKV drive and select its folder first.")
                    continue
                if dry_run:
                    record(did, "SQLite FTS5 vault.db", "dry_run", f"Would rebuild {vp / DEFAULT_DB_NAME}.")
                    continue
                cat_file = (vp / "catalog.yaml") if (vp / "catalog.yaml").exists() else (root / "catalog.yaml")
                st_file = (vp / "status" / "status.json") if (vp / "status" / "status.json").exists() else (root / "status" / "status.json")
                hist_file = (vp / "status" / "history.json") if (vp / "status" / "history.json").exists() else (root / "status" / "history.json")
                met_file = (vp / "status" / "metrics.json") if (vp / "status" / "metrics.json").exists() else (root / "status" / "metrics.json")
                stats = build_database(
                    vp / DEFAULT_DB_NAME,
                    catalog_file=cat_file,
                    status_file=st_file if st_file.exists() else None,
                    history_file=hist_file if hist_file.exists() else None,
                    metrics_file=met_file if met_file.exists() else None,
                    vault_dirs=[vp],
                )
                record(did, "SQLite FTS5 vault.db", "installed", f"Built vault.db ({stats.get('entries', 0)} entries, {stats.get('local_files', 0)} local files, {stats.get('skills', 0)} skills).")

            elif did == "agent_workspace":
                if not vp or not vp.exists():
                    record(did, "Agent Souls, Skills & MCP", "error", "No valid vault directory connected.", exit_code=2, fix_hint="Connect your OKV drive first.")
                    continue
                if dry_run:
                    record(did, "Agent Souls, Skills & MCP", "dry_run", f"Would provision {len(AGENT_TEMPLATES)} SOUL.md personas, {len(MODULAR_SKILLS)} SKILL.md packs & MCP server into {vp / 'ai' / 'agents'}.")
                    continue
                res = provision_agent_workspace(vp, ai_port=ai_port, kiwix_port=kiwix_port, okv_port=okv_port)
                record(did, "Agent Souls, Skills & MCP", "installed", f"Provisioned {res['souls_count']} SOUL.md personas, {res['skills_count']} SKILL.md packs & MCP stdio server.")

            elif did == "hermes_config":
                if not vp or not vp.exists():
                    record(did, "Hermes Agent Config", "error", "No valid vault directory connected.", exit_code=2, fix_hint="Connect your OKV drive first.")
                    continue
                if dry_run:
                    record(did, "Hermes Agent Config", "dry_run", f"Would configure Hermes Agent at {vp / 'ai' / 'hermes' / 'config.yaml'}.")
                    continue
                res = setup_hermes_agent(vp, ai_port=ai_port, kiwix_port=kiwix_port)
                record(did, "Hermes Agent Config", "installed", f"Configured Hermes Agent ({len(res.get('skills') or [])} skills, wired to MCP + llama-server).")

            elif did == "kiwix_runtime":
                if not vp or not vp.exists():
                    record(did, "Kiwix Server & library.xml", "error", "No valid vault directory connected.", exit_code=2, fix_hint="Connect your OKV drive first.")
                    continue
                zims = list(vp.rglob("*.zim"))
                kbin = _find_kiwix_serve(vp, host["os_key"])
                if not kbin and not dry_run:
                    _try_offline_extract_runtime(vp, "kiwix", host["os_key"], host["arch"])
                    kbin = _find_kiwix_serve(vp, host["os_key"])
                if dry_run:
                    record(did, "Kiwix Server & library.xml", "dry_run", f"Would build library.xml for {len(zims)} ZIM(s) (kiwix-serve={'present' if kbin else 'missing'}).")
                    continue
                if zims:
                    _build_kiwix_library_xml(vp, host["os_key"])
                if kbin:
                    record(did, "Kiwix Server & library.xml", "installed", f"kiwix-serve verified at {kbin}; indexed {len(zims)} ZIM(s) into library.xml.")
                else:
                    record(
                        did, "Kiwix Server & library.xml", "error",
                        f"kiwix-serve binary for {host['os_key']} is not present on the drive yet.",
                        exit_code=127,
                        stderr=f"Not found under {vp / 'runtime' / host['os_key']} or system PATH",
                        fix_hint=f"When online, run `okv download --ids kiwix-tools{'-windows' if host['os_key']=='windows' else ('-macos' if host['os_key']=='macos' else '')} --dest \"{vp}\"` (or install kiwix-tools via brew/apt).",
                    )

            elif did == "llama_runtime":
                if not vp or not vp.exists():
                    record(did, "llama.cpp AI Engine", "error", "No valid vault directory connected.", exit_code=2, fix_hint="Connect your OKV drive first.")
                    continue
                lbin = _find_llama_server(vp, host["os_key"], host["arch"])
                extracted_path = None
                if not lbin and not dry_run:
                    extracted_path = _try_offline_extract_runtime(vp, "llama", host["os_key"], host["arch"])
                    lbin = _find_llama_server(vp, host["os_key"], host["arch"])
                if lbin:
                    st_l = "installed" if extracted_path else "skipped"
                    msg_l = f"Extracted llama-server offline to {lbin}." if extracted_path else f"llama-server already ready at {lbin}."
                    record(did, "llama.cpp AI Engine", st_l, msg_l)
                elif dry_run:
                    record(did, "llama.cpp AI Engine", "dry_run", f"Would check/extract llama.cpp binary for {host['os_key']}.")
                else:
                    pkg_id = "llama-cpp-windows" if host["os_key"] == "windows" else ("llama-cpp-macos-arm64" if host["os_key"] == "macos" and "arm" in host["arch"] else ("llama-cpp-macos-x64" if host["os_key"] == "macos" else "llama-cpp-linux"))
                    record(
                        did, "llama.cpp AI Engine", "error",
                        f"llama-server binary for {host['os_key']} ({host['arch']}) is missing from runtime/{host['os_key']}/.",
                        exit_code=127,
                        stderr=f"Missing llama-server in {vp / 'runtime' / host['os_key']}",
                        fix_hint=f"Connect to internet once and run `okv download --ids {pkg_id} --dest \"{vp}\"` (or install Ollama / llama.cpp via winget/brew/apt).",
                    )

            elif did == "sd_cpp_runtime":
                if not vp or not vp.exists():
                    record(did, "stable-diffusion.cpp Engine", "error", "No valid vault directory connected.", exit_code=2, fix_hint="Connect your OKV drive first.")
                    continue
                sd = _find_sd_cli_for_os(vp, host["os_key"])
                if sd.get("installed"):
                    record(did, "stable-diffusion.cpp Engine", "skipped", f"sd-cli already ready at {(sd.get('primary') or {}).get('path')}.")
                elif dry_run:
                    record(did, "stable-diffusion.cpp Engine", "dry_run", f"Would check/download sd-cli for {host['os_key']}.")
                else:
                    pkg_id = "sd-cpp-windows-vulkan" if host["os_key"] == "windows" else ("sd-cpp-macos-arm64" if host["os_key"] == "macos" else "sd-cpp-linux-vulkan")
                    record(
                        did, "stable-diffusion.cpp Engine", "error",
                        f"sd-cli binary for {host['os_key']} is not installed yet.",
                        exit_code=127,
                        stderr=f"Missing sd-cli in {vp / 'runtime' / host['os_key']}",
                        fix_hint=f"When online, run `okv download --ids {pkg_id} --dest \"{vp}\"` to enable offline FLUX/Z-Image/Qwen-Image generation.",
                    )

            elif did == "siglip2_wheels":
                wheels_dir = (vp / "tech" / "pypi-dev-vault" / "wheels") if (vp and vp.exists()) else None
                pkgs = ["onnxruntime", "numpy", "pillow"]
                if not wheels_dir or not wheels_dir.is_dir():
                    record(
                        did, "SigLIP2 ONNX Wheels", "error",
                        "Local wheelhouse tech/pypi-dev-vault/wheels not found on vault.",
                        exit_code=2,
                        fix_hint="Sync `pypi-github-dev-vault` onto this drive first.",
                    )
                    continue
                cmd = [sys.executable, "-m", "pip", "install", "--no-index", "--find-links", str(wheels_dir), *pkgs]
                if dry_run:
                    record(did, "SigLIP2 ONNX Wheels", "dry_run", f"Would install {', '.join(pkgs)} offline from {wheels_dir}.", command=" ".join(cmd))
                    continue
                missing_now = [pkg for mod, pkg in (("onnxruntime", "onnxruntime"), ("numpy", "numpy"), ("PIL", "pillow")) if importlib.util.find_spec(mod) is None]
                if not missing_now:
                    record(did, "SigLIP2 ONNX Wheels", "skipped", "onnxruntime, numpy, and pillow are already installed.", command=" ".join(cmd))
                    continue
                cmd_m = [sys.executable, "-m", "pip", "install", "--no-index", "--find-links", str(wheels_dir), *missing_now]
                proc = subprocess.run(cmd_m, capture_output=True, text=True, timeout=180)
                if proc.returncode == 0:
                    record(did, "SigLIP2 ONNX Wheels", "installed", f"Installed {', '.join(missing_now)} offline from local PyPI wheelhouse.", command=" ".join(cmd_m), stdout=proc.stdout, stderr=proc.stderr)
                else:
                    record(
                        did, "SigLIP2 ONNX Wheels", "error",
                        f"Offline wheel install failed for {', '.join(missing_now)} (check platform/Python ABI wheel availability in tech/pypi-dev-vault/wheels).",
                        command=" ".join(cmd_m), exit_code=proc.returncode, stdout=proc.stdout, stderr=proc.stderr,
                        fix_hint="Ensure matching OS/Python wheel files (e.g. cp312 win_amd64) are cached inside tech/pypi-dev-vault/wheels.",
                    )

            elif did == "autostart_watcher":
                exe_cmd = sys.executable if getattr(sys, "frozen", False) else f'"{sys.executable}" -m okv.cli'
                info = generate_autostart_files(exe_cmd, root_dir=root)
                target = Path(info["target_path"])
                if dry_run:
                    record(did, "Plug-In Auto-Sync Watcher", "dry_run", f"Would write login watcher to {target}.")
                    continue
                target.parent.mkdir(parents=True, exist_ok=True)
                with open(target, "w", encoding="utf-8", newline="\n") as fh:
                    fh.write(info["content"])
                record(did, "Plug-In Auto-Sync Watcher", "installed", f"Installed login watcher at {target}. {info['instructions']}")

            elif did == "android_companion":
                if not vp or not vp.exists():
                    record(did, "Android Companion & Termux", "error", "No valid vault directory connected.", exit_code=2, fix_hint="Connect your OKV drive first.")
                    continue
                from .android_tools import find_okv_android_apk, generate_termux_launcher_script
                if dry_run:
                    record(did, "Android Companion & Termux", "dry_run", f"Would write {vp / 'okv-start-android-termux.sh'} and stage OKV-ANDROID.apk if available.")
                    continue
                tsh = vp / "okv-start-android-termux.sh"
                with open(tsh, "w", encoding="utf-8", newline="\n") as fh:
                    fh.write(generate_termux_launcher_script())
                apk_src = find_okv_android_apk(vp, root)
                if apk_src and apk_src.exists():
                    rt_and = vp / "runtime" / "android"
                    rt_and.mkdir(parents=True, exist_ok=True)
                    if apk_src.resolve() != (rt_and / "okv-android-universal.apk").resolve():
                        shutil.copy2(apk_src, rt_and / "okv-android-universal.apk")
                    if apk_src.resolve() != (vp / "OKV-ANDROID.apk").resolve():
                        shutil.copy2(apk_src, vp / "OKV-ANDROID.apk")
                    record(did, "Android Companion & Termux", "installed", f"Staged OKV-ANDROID.apk ({human_bytes(apk_src.stat().st_size)}) and okv-start-android-termux.sh onto drive.")
                else:
                    record(
                        did, "Android Companion & Termux", "installed",
                        f"Wrote {tsh.name}. Download okv-android-universal.apk from GitHub Releases (or build via `python android/build_apk.py`) to add OKV-ANDROID.apk to the drive root.",
                        fix_hint=f"Run `okv download --id okv-android-apk --dest \"{vp}\"` when online.",
                    )

            elif did.startswith("app:"):
                fname = did[len("app:"):]
                fpath = (vp / "software" / "apps" / fname) if vp else None
                if not fpath or not fpath.exists():
                    record(
                        did, f"Offline App: {fname}", "error",
                        f"Installer file not found on drive: {fpath}",
                        exit_code=2,
                        stderr=f"FileNotFoundError: {fpath}",
                        fix_hint="Verify this installer was downloaded to software/apps/ on the drive.",
                    )
                    continue
                if dry_run or not allow_launch_gui_installers:
                    record(
                        did, f"Offline App: {fname}", "installed" if not dry_run else "dry_run",
                        f"Verified offline installer ready on drive ({human_bytes(fpath.stat().st_size)}): {fpath}",
                        command=str(fpath),
                        fix_hint=f"Double-click or run `{fpath}` to complete interactive OS installation.",
                    )
                else:
                    if sys.platform == "win32":
                        os.startfile(str(fpath))  # type: ignore[attr-defined]
                    elif sys.platform == "darwin":
                        subprocess.Popen(["open", str(fpath)])
                    else:
                        subprocess.Popen(["xdg-open", str(fpath)])
                    record(did, f"Offline App: {fname}", "installed", f"Launched installer from drive: {fpath}", command=str(fpath))

            else:
                record(
                    did, did, "error", f"Unknown dependency/package ID '{did}'.",
                    exit_code=22,
                    stderr=f"Unrecognized dependency id: {did}",
                    fix_hint="Refresh the dependency inspector to see valid selectable IDs.",
                )
        except Exception as ex:
            record(
                did, did, "error", f"Unexpected error while installing '{did}': {ex}",
                exit_code=1,
                stderr=traceback.format_exc(),
                fix_hint="Inspect the traceback above and verify drive write permissions & Python environment.",
            )

    summary = {
        "ok": len(errors) == 0,
        "timestamp": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
        "host": host,
        "vault_dir": str(vp) if vp else None,
        "dry_run": dry_run,
        "installed_count": sum(1 for r in results if r["status"] == "installed"),
        "skipped_count": sum(1 for r in results if r["status"] == "skipped"),
        "error_count": len(errors),
        "results": results,
        "errors": errors,
    }
    log_path = _save_diagnostics(vp, summary)
    summary["diagnostics_path"] = log_path
    return summary


# ----------------------------------------------------------------- Guided 1-Click Agent Startup

def launch_onboarding_session(
    root: Path,
    vault_dir: Path | None,
    *,
    selected_deps: list[str] | None = None,
    agent_template: str = "coordinator",
    agent_name: str | None = None,
    model_path: str | None = None,
    start_kiwix: bool = True,
    start_ai: bool = True,
    ai_harness: AIHarness | None = None,
    kiwix_mgr: Any = None,
    ai_port: int = 8089,
    kiwix_port: int = 8080,
    okv_port: int = 8765,
) -> dict[str, Any]:
    """End-to-end guided setup: install selected deps, start Kiwix & best local AI model,
    provision/spawn the chosen agent, and report every error clearly for debugging.
    """
    vp = Path(vault_dir).expanduser().resolve() if vault_dir else None
    step_errors: list[dict[str, Any]] = []

    # 1. Install selected dependencies
    install_res = install_selected_dependencies(
        root, vp, selected_deps or ["agent_workspace", "hermes_config"],
        ai_port=ai_port, kiwix_port=kiwix_port, okv_port=okv_port,
    )
    step_errors.extend(install_res.get("errors") or [])

    # 2. Ensure agent workspace exists & optionally spawn chosen specialist
    agent_info: dict[str, Any] = {"agent_id": "coordinator", "template": "coordinator", "name": AGENT_TEMPLATES["coordinator"]["name"]}
    if vp and vp.exists():
        try:
            provision_agent_workspace(vp, ai_port=ai_port, kiwix_port=kiwix_port, okv_port=okv_port)
            if agent_template and agent_template != "coordinator" and agent_template in AGENT_TEMPLATES:
                sp = spawn_specialized_agent(
                    vp,
                    template=agent_template,
                    name=agent_name or f"{AGENT_TEMPLATES[agent_template]['name']} (Starter)",
                    task="Initial connected-drive session",
                )
                if sp.get("ok"):
                    agent_info = sp
                else:
                    step_errors.append({
                        "id": "spawn_agent",
                        "name": f"Spawn {agent_template} agent",
                        "message": sp.get("error") or "Failed to spawn agent",
                        "fix_hint": "Verify drive write permissions to ai/agents/subagents/.",
                    })
        except Exception as ex:
            step_errors.append({
                "id": "agent_provision",
                "name": "Agent Workspace",
                "message": str(ex),
                "stderr": traceback.format_exc(),
                "fix_hint": "Verify write access to <vault>/ai/agents/.",
            })

    # 3. Start Kiwix if requested & ZIMs exist
    kiwix_out: dict[str, Any] = {"started": False, "skipped": True}
    if start_kiwix and kiwix_mgr is not None and vp and any(vp.rglob("*.zim")):
        try:
            kr = kiwix_mgr.start(vp)
            kiwix_out = {"started": True, **kr}
        except Exception as ex:
            kiwix_out = {"started": False, "error": str(ex)}
            step_errors.append({
                "id": "kiwix_start",
                "name": "Start Kiwix ZIM Server",
                "message": str(ex),
                "stderr": traceback.format_exc(),
                "fix_hint": "Check that runtime/<os>/kiwix-serve exists, is executable (`chmod +x`), and port 8080 is free.",
            })

    # 4. Start local llama-server with selected (or best recommended) GGUF model
    ai_out: dict[str, Any] = {"started": False, "skipped": True}
    if start_ai and ai_harness is not None and vp and vp.exists():
        chosen_model = model_path
        if not chosen_model:
            rec = recommend_agent_setup(vp)
            if rec.get("recommended_model"):
                chosen_model = rec["recommended_model"]["path"]
        if chosen_model:
            try:
                ar = ai_harness.start(str(chosen_model))
                ai_out = {"started": True, "model_path": str(chosen_model), **ar}
            except Exception as ex:
                ai_out = {"started": False, "model_path": chosen_model, "error": str(ex)}
                step_errors.append({
                    "id": "ai_start",
                    "name": "Start Local AI (llama-server)",
                    "message": str(ex),
                    "stderr": traceback.format_exc(),
                    "fix_hint": "Try a smaller GGUF model for your system RAM, confirm runtime/<os>/llama-server is executable, or use the built-in Zero-LLM Images & Vector DB tab (`#vectors` / `okv vector-search`) which needs no AI model.",
                })
        else:
            ai_out = {"started": False, "skipped": False, "error": "No local .gguf model found on drive."}
            step_errors.append({
                "id": "ai_model_missing",
                "name": "Local AI Model Selection",
                "message": "No .gguf AI model files found under ai/ on this drive.",
                "fix_hint": "Download a GGUF model via the Drive Setup Wizard, or use the built-in Zero-LLM Images & Vector DB tab (`#vectors` / `okv vector-search`) to find images + paired text + audio without any AI model.",
            })

    out = {
        "ok": len(step_errors) == 0,
        "timestamp": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
        "install": install_res,
        "agent": agent_info,
        "kiwix": kiwix_out,
        "ai": ai_out,
        "errors": step_errors,
        "error_count": len(step_errors),
    }
    out["diagnostics_path"] = _save_diagnostics(vp, out)
    return out
