"""Cross-platform drive discovery, strict fit verification, plug-in auto-sync watcher & OS notifications."""
from __future__ import annotations

import datetime as dt
import json
import os
import plistlib
import shlex
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any, Callable

from . import MANIFEST_FILE, STATE_FILE, entry_bytes, human_bytes, load_user_config, save_user_config

FAT32_MAX_FILE_BYTES = (4 * 1024**3) - 1  # 4,294,967,295 bytes
PORTABLE_OVERHEAD_BYTES = 8 * 1024 * 1024  # ~8 MB for vault.db, fallback index.html, scripts, manifests
DEFAULT_HEADROOM_PCT = 0.05  # 5% reserved free headroom on each drive
MIN_HEADROOM_LARGE_BYTES = 2 * 1000**3  # 2 GB minimum free reserve on drives > 8 GB
MIN_HEADROOM_SMALL_BYTES = 100 * 1000**2  # 100 MB minimum free reserve on <= 8 GB sticks
SMALL_DRIVE_THRESHOLD_BYTES = 8 * 1000**3

# Redundant smaller subsets we avoid auto-adding if the drive already holds the larger superset
REDUNDANT_IF_SUPERSET_PRESENT: dict[str, tuple[str, ...]] = {
    "wikipedia-en-mini": ("wikipedia-en-maxi", "wikipedia-en-nopic"),
    "wikipedia-en-top-mini": ("wikipedia-en-maxi", "wikipedia-en-nopic", "wikipedia-en-mini"),
    "wikipedia-en-top-maxi": ("wikipedia-en-maxi",),
    "wikipedia-en-top1m-nopic": ("wikipedia-en-maxi", "wikipedia-en-nopic"),
    "wikipedia-en-nopic": ("wikipedia-en-maxi",),
    "wikipedia-en-medicine-mini": ("wikipedia-en-medicine",),
    "wikibooks-en-nopic": ("wikibooks-en-maxi",),
    "wikisource-en": ("wikisource-maxi-en",),
    "wikidata-truthy-nt": ("wikidata-json",),
    "geofabrik-europe": ("osm-planet-pbf",),
    "geofabrik-asia": ("osm-planet-pbf",),
    "geofabrik-africa": ("osm-planet-pbf",),
    "geofabrik-south-america": ("osm-planet-pbf",),
    "geofabrik-central-america": ("osm-planet-pbf",),
    "geofabrik-australia-oceania": ("osm-planet-pbf",),
    "geofabrik-antarctica": ("osm-planet-pbf",),
}

# Ordered newest/most-capable direct-download GGUF models for tier-aware AI upgrades
MODEL_UPGRADE_TIERS: dict[str, tuple[int, float, int]] = {
    # id -> (capability_rank_higher_is_better, approx_params_b, default_kit)
    "llm-gemma3-270m-gguf": (10, 0.27, 2),
    "llm-smollm2-360m-gguf": (12, 0.36, 2),
    "llm-qwen35-0.8b-gguf": (20, 0.8, 64),
    "llm-qwen35-2b-gguf": (30, 2.0, 64),
    "llm-pf-llama32-3b-uncensored-gguf": (36, 3.0, 256),
    "llm-qwen35-4b-gguf": (40, 4.0, 256),
    "llm-qwen3-4b-2507-gguf": (42, 4.0, 256),
    "llm-qwen3-vl-4b-gguf": (44, 4.0, 256),
    "llm-gemma4-e2b-gguf": (45, 2.5, 256),
    "llm-gemma4-e4b-gguf": (55, 4.5, 1000),
    "llm-pf-minicpm-o-45-gguf": (62, 8.0, 1000),
    "llm-qwen35-9b-gguf": (65, 9.0, 1000),
    "llm-gemma4-12b-gguf": (75, 12.0, 1000),
    "llm-pf-gemma4-12b-heretic-abliterated-gguf": (78, 12.0, 4000),
    "llm-gpt-oss-20b-gguf": (85, 20.0, 1000),
    "llm-pf-inkling2-mini-uncensored-gguf": (90, 24.0, 8000),
    "llm-pf-inkling2-mini-gguf": (91, 24.0, 8000),
    "llm-qwen35-27b-gguf": (92, 27.0, 4000),
    "llm-pf-qwen38-27b-gguf": (94, 27.0, 8000),
    "llm-gemma4-26b-a4b-gguf": (95, 26.0, 4000),
    "llm-pf-gemma4-26b-abliterated-gguf": (96, 26.0, 8000),
    "llm-pf-muse-glimmer-30b-gguf": (97, 30.0, 8000),
    "llm-pf-ornith15-35b-abliterated-gguf": (98, 35.0, 8000),
    "llm-pf-qwen4-35b-a3b-gguf": (100, 35.0, 8000),
}


def _win_list_drives() -> list[dict[str, Any]]:
    import ctypes
    from ctypes import wintypes

    kernel32 = ctypes.windll.kernel32  # type: ignore[attr-defined]
    bitmask = kernel32.GetLogicalDrives()
    drive_types = {
        0: "unknown",
        1: "no_root",
        2: "removable",
        3: "fixed",
        4: "network",
        5: "cdrom",
        6: "ramdisk",
    }
    drives: list[dict[str, Any]] = []
    for i in range(26):
        if not (bitmask & (1 << i)):
            continue
        letter = chr(ord("A") + i)
        root = f"{letter}:\\"
        dtype_id = kernel32.GetDriveTypeW(ctypes.c_wchar_p(root))
        dtype = drive_types.get(dtype_id, "unknown")
        if dtype in ("no_root", "cdrom"):
            continue
        try:
            usage = shutil.disk_usage(root)
        except OSError:
            continue
        vol_buf = ctypes.create_unicode_buffer(261)
        fs_buf = ctypes.create_unicode_buffer(261)
        serial = wintypes.DWORD(0)
        max_comp = wintypes.DWORD(0)
        flags = wintypes.DWORD(0)
        ok = kernel32.GetVolumeInformationW(
            ctypes.c_wchar_p(root),
            vol_buf, 261,
            ctypes.byref(serial),
            ctypes.byref(max_comp),
            ctypes.byref(flags),
            fs_buf, 261,
        )
        label = vol_buf.value if ok else ""
        fstype = fs_buf.value.upper() if ok else "UNKNOWN"
        serial_hex = f"{serial.value:08X}" if ok else ""
        p = Path(root)
        vault_info = inspect_vault_dir(p) or inspect_vault_dir(p / "OfflineKnowledgeVault")
        drives.append({
            "id": serial_hex or root,
            "path": root,
            "suggested_vault_path": str(p / "OfflineKnowledgeVault") if dtype == "fixed" else root,
            "name": f"{letter}: ({label})" if label else f"{letter}: Local Drive",
            "label": label,
            "drive_type": dtype,
            "removable": dtype == "removable",
            "filesystem": fstype,
            "fat32_warning": fstype in ("FAT32", "FAT", "VFAT"),
            "serial": serial_hex,
            "total_bytes": usage.total,
            "used_bytes": usage.used,
            "free_bytes": usage.free,
            "total_human": human_bytes(usage.total),
            "free_human": human_bytes(usage.free),
            "used_pct": round((usage.used / usage.total) * 100.0, 1) if usage.total else 0.0,
            "is_system": letter.upper() == os.environ.get("SystemDrive", "C:")[0].upper(),
            "existing_vault": vault_info,
        })
    # Sort removable drives first, then non-system fixed drives, then system drive
    drives.sort(key=lambda d: (0 if d["removable"] else (2 if d["is_system"] else 1), d["path"]))
    return drives


def _linux_list_drives() -> list[dict[str, Any]]:
    drives: list[dict[str, Any]] = []
    seen_mounts: set[str] = set()
    lsblk_meta: dict[str, dict] = {}
    if shutil.which("lsblk"):
        try:
            raw = subprocess.check_output(
                ["lsblk", "-J", "-o", "NAME,MOUNTPOINT,LABEL,FSTYPE,RM,UUID,TRAN"],
                text=True,
                stderr=subprocess.DEVNULL,
                timeout=5,
            )
            data = json.loads(raw)

            def walk(nodes: list[dict], parent_rm: bool = False) -> None:
                for n in nodes:
                    rm = bool(n.get("rm")) or parent_rm or (n.get("tran") in ("usb", "mmc"))
                    mp = n.get("mountpoint")
                    if mp:
                        lsblk_meta[mp] = {
                            "label": n.get("label") or "",
                            "fstype": (n.get("fstype") or "").upper(),
                            "removable": rm,
                            "uuid": n.get("uuid") or "",
                            "tran": n.get("tran") or "",
                        }
                    if n.get("children"):
                        walk(n["children"], rm)

            walk(data.get("blockdevices", []))
        except Exception:
            pass

    skip_fs = {
        "proc", "sysfs", "devtmpfs", "devpts", "tmpfs", "cgroup", "cgroup2",
        "squashfs", "overlay", "autofs", "securityfs", "debugfs", "tracefs",
        "pstore", "bpf", "fusectl", "configfs", "mqueue", "hugetlbfs", "efivarfs",
    }
    mounts_file = Path("/proc/mounts")
    lines = mounts_file.read_text(encoding="utf-8", errors="replace").splitlines() if mounts_file.exists() else []
    for line in lines:
        parts = line.split()
        if len(parts) < 3:
            continue
        dev, mp, fs = parts[0], parts[1].replace("\\040", " "), parts[2]
        if fs in skip_fs or mp in seen_mounts:
            continue
        if mp.startswith(("/snap", "/boot", "/sys", "/proc", "/run/snapd", "/var/snap")):
            continue
        if not (dev.startswith("/dev/") or mp in ("/", "/home") or mp.startswith(("/media/", "/mnt/", "/run/media/"))):
            continue
        try:
            usage = shutil.disk_usage(mp)
        except OSError:
            continue
        if usage.total < 64 * 1024 * 1024:
            continue
        seen_mounts.add(mp)
        meta = lsblk_meta.get(mp, {})
        fstype = meta.get("fstype") or fs.upper()
        removable = bool(meta.get("removable")) or mp.startswith(("/media/", "/run/media/"))
        label = meta.get("label") or Path(mp).name or "Root"
        p = Path(mp)
        vault_info = inspect_vault_dir(p) or inspect_vault_dir(p / "OfflineKnowledgeVault")
        drives.append({
            "id": meta.get("uuid") or dev,
            "path": mp,
            "suggested_vault_path": str(p / "OfflineKnowledgeVault") if mp in ("/", "/home") else mp,
            "name": f"{mp} ({label})" if mp != "/" else "/ (System Root)",
            "label": label,
            "drive_type": "removable" if removable else "fixed",
            "removable": removable,
            "filesystem": fstype,
            "fat32_warning": fstype in ("VFAT", "FAT32", "FAT", "MSDOS"),
            "serial": meta.get("uuid") or "",
            "total_bytes": usage.total,
            "used_bytes": usage.used,
            "free_bytes": usage.free,
            "total_human": human_bytes(usage.total),
            "free_human": human_bytes(usage.free),
            "used_pct": round((usage.used / usage.total) * 100.0, 1) if usage.total else 0.0,
            "is_system": mp == "/",
            "existing_vault": vault_info,
        })
    if not drives:
        home = str(Path.home())
        usage = shutil.disk_usage(home)
        drives.append({
            "id": "home",
            "path": home,
            "suggested_vault_path": str(Path.home() / "OfflineKnowledgeVault"),
            "name": f"{home} (Home)",
            "label": "Home",
            "drive_type": "fixed",
            "removable": False,
            "filesystem": "UNKNOWN",
            "fat32_warning": False,
            "serial": "",
            "total_bytes": usage.total,
            "used_bytes": usage.used,
            "free_bytes": usage.free,
            "total_human": human_bytes(usage.total),
            "free_human": human_bytes(usage.free),
            "used_pct": round((usage.used / usage.total) * 100.0, 1) if usage.total else 0.0,
            "is_system": True,
            "existing_vault": inspect_vault_dir(Path.home() / "OfflineKnowledgeVault"),
        })
    drives.sort(key=lambda d: (0 if d["removable"] else (2 if d["is_system"] else 1), d["path"]))
    return drives


def _darwin_diskutil_info(mount_path: str) -> dict[str, Any]:
    """Query macOS `diskutil info -plist` for a mounted volume (returns {} on failure)."""
    if not shutil.which("diskutil"):
        return {}
    try:
        raw = subprocess.check_output(
            ["diskutil", "info", "-plist", mount_path],
            stderr=subprocess.DEVNULL,
            timeout=5,
        )
        data = plistlib.loads(raw)
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _darwin_list_drives(volumes_root: Path = Path("/Volumes")) -> list[dict[str, Any]]:
    """Enumerate mounted volumes on macOS (external USB/Thunderbolt SSDs + system volume)."""
    drives: list[dict[str, Any]] = []
    seen_real: set[str] = set()
    candidates: list[str] = []
    if volumes_root.exists():
        try:
            for child in sorted(volumes_root.iterdir()):
                if child.name.startswith("."):
                    continue
                candidates.append(str(child))
        except OSError:
            pass
    if "/" not in candidates:
        candidates.append("/")

    for mp in candidates:
        p = Path(mp)
        try:
            real_mp = str(p.resolve())
        except OSError:
            continue
        is_sys = real_mp == "/"
        if real_mp in seen_real:
            continue
        try:
            usage = shutil.disk_usage(mp)
        except OSError:
            continue
        if usage.total < 64 * 1024 * 1024:
            continue
        seen_real.add(real_mp)

        info = _darwin_diskutil_info(mp)
        fs_raw = str(
            info.get("FilesystemType")
            or info.get("FilesystemName")
            or info.get("FilesystemUserVisibleName")
            or "APFS"
        )
        fs_up = fs_raw.upper()
        if "EXFAT" in fs_up:
            fstype = "EXFAT"
        elif "MSDOS" in fs_up or "FAT32" in fs_up or "MS-DOS" in fs_up or fs_up == "FAT":
            fstype = "FAT32"
        elif "NTFS" in fs_up:
            fstype = "NTFS"
        elif "APFS" in fs_up:
            fstype = "APFS"
        elif "HFS" in fs_up:
            fstype = "HFS+"
        else:
            fstype = fs_up

        # External USB/Thunderbolt NVMe drives often report Internal=False even if Removable=False
        is_internal = info.get("Internal")
        bus = str(info.get("BusProtocol") or "").lower()
        removable = (
            not is_sys
            and (
                bool(info.get("Removable"))
                or bool(info.get("RemovableMedia"))
                or bool(info.get("Ejectable"))
                or (is_internal is False)
                or any(k in bus for k in ("usb", "thunderbolt", "sd", "card"))
            )
        )
        label = str(info.get("VolumeName") or (p.name if p.name else "Macintosh HD"))
        serial = str(info.get("VolumeUUID") or info.get("DiskUUID") or "")
        dev_node = str(info.get("DeviceNode") or mp)
        display_path = "/" if is_sys else mp
        dp = Path(display_path)
        vault_info = inspect_vault_dir(dp) or inspect_vault_dir(dp / "OfflineKnowledgeVault")
        suggested = str(Path.home() / "OfflineKnowledgeVault") if is_sys else str(dp / "OfflineKnowledgeVault")
        drives.append({
            "id": serial or dev_node,
            "path": display_path,
            "suggested_vault_path": suggested,
            "name": f"{label} ({display_path})" if not is_sys else f"{label} (System Root)",
            "label": label,
            "drive_type": "removable" if removable else "fixed",
            "removable": removable,
            "filesystem": fstype,
            "fat32_warning": fstype in ("FAT32", "FAT", "VFAT", "MSDOS"),
            "ntfs_readonly_warning": fstype == "NTFS",
            "serial": serial,
            "total_bytes": usage.total,
            "used_bytes": usage.used,
            "free_bytes": usage.free,
            "total_human": human_bytes(usage.total),
            "free_human": human_bytes(usage.free),
            "used_pct": round((usage.used / usage.total) * 100.0, 1) if usage.total else 0.0,
            "is_system": is_sys,
            "existing_vault": vault_info,
        })
    drives.sort(key=lambda d: (0 if d["removable"] else (2 if d["is_system"] else 1), d["path"]))
    return drives


def list_drives() -> list[dict[str, Any]]:
    """Return available mounted filesystem drives on Windows, macOS, or Linux."""
    if sys.platform == "win32":
        return _win_list_drives()
    if sys.platform == "darwin":
        return _darwin_list_drives()
    return _linux_list_drives()


def inspect_vault_dir(path: Path) -> dict[str, Any] | None:
    """Return metadata if `path` contains an existing OKV vault manifest or state file."""
    mf = path / MANIFEST_FILE
    sf = path / STATE_FILE
    if not mf.exists() and not sf.exists():
        return None
    manifest: dict[str, Any] = {}
    state: dict[str, Any] = {}
    if mf.exists():
        try:
            manifest = json.loads(mf.read_text(encoding="utf-8"))
        except Exception:
            pass
    if sf.exists():
        try:
            state = json.loads(sf.read_text(encoding="utf-8"))
        except Exception:
            pass
    return {
        "vault_path": str(path),
        "vault_id": manifest.get("vault_id") or "",
        "kit": manifest.get("kit"),
        "selected_ids": manifest.get("selected_ids") or sorted(state.keys()),
        "known_catalog_ids": manifest.get("known_catalog_ids") or [],
        "excluded_ids": manifest.get("excluded_ids") or [],
        "downloaded_count": len(state),
        "auto_update": manifest.get("auto_update", True),
        "auto_pull_new_items": manifest.get("auto_pull_new_items", True),
        "auto_upgrade_models": manifest.get("auto_upgrade_models", True),
        "headroom_pct": manifest.get("headroom_pct", DEFAULT_HEADROOM_PCT),
        "max_allocation_gb": manifest.get("max_allocation_gb"),
        "last_synced_at": manifest.get("last_synced_at"),
        "include_win_linux_runtimes": manifest.get("include_win_linux_runtimes", True),
        "include_macos_runtimes": manifest.get("include_macos_runtimes", False),
    }


def save_manifest(dest: Path, manifest: dict[str, Any]) -> Path:
    dest.mkdir(parents=True, exist_ok=True)
    mf = dest / MANIFEST_FILE
    manifest.setdefault("schema_version", 1)
    manifest["updated_at"] = dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")
    tmp = mf.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(manifest, indent=2, sort_keys=True), encoding="utf-8")
    os.replace(tmp, mf)
    return mf


def register_known_vault(vault_path: Path, *, drive_serial: str = "", label: str = "") -> dict:
    """Remember a vault drive in user config so reconnect auto-sync recognizes it."""
    cfg = load_user_config()
    vp = str(vault_path.resolve())
    known = [k for k in cfg.get("known_vaults", []) if k.get("path") != vp]
    known.insert(0, {
        "path": vp,
        "drive_serial": drive_serial,
        "label": label or vault_path.name,
        "last_seen": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
    })
    cfg["known_vaults"] = known[:20]
    cfg["active_vault"] = vp
    cfg["first_run_complete"] = True
    save_user_config(cfg)
    return cfg


def path_disk_info(dest_path: str | Path) -> dict[str, Any]:
    """Return exact disk capacity & filesystem info for any destination path (creating not required)."""
    p = Path(dest_path).expanduser()
    probe = p
    while not probe.exists() and probe.parent != probe:
        probe = probe.parent
    usage = shutil.disk_usage(probe)
    drives = list_drives()
    p_str = str(probe.resolve())
    matched = None
    for d in sorted(drives, key=lambda x: -len(x["path"])):
        if p_str.lower().startswith(d["path"].lower()):
            matched = d
            break
    fstype = matched["filesystem"] if matched else "UNKNOWN"
    return {
        "dest_path": str(p),
        "probe_path": str(probe),
        "total_bytes": usage.total,
        "free_bytes": usage.free,
        "used_bytes": usage.used,
        "total_human": human_bytes(usage.total),
        "free_human": human_bytes(usage.free),
        "filesystem": fstype,
        "fat32_warning": fstype in ("FAT32", "FAT", "VFAT", "MSDOS"),
        "drive_serial": matched["serial"] if matched else "",
        "drive_label": matched["label"] if matched else "",
        "removable": matched["removable"] if matched else False,
    }


def check_fit(
    entries: list[dict],
    dest_path: str | Path,
    *,
    existing_state: dict[str, dict] | None = None,
    headroom_pct: float = 0.02,
    include_portable_bundle: bool = True,
    override_free_bytes: int | None = None,
    override_filesystem: str | None = None,
) -> dict[str, Any]:
    """Strictly verify whether selected entries fit on `dest_path` before allowing transfer."""
    if override_free_bytes is not None:
        free_bytes = int(override_free_bytes)
        total_bytes = free_bytes
        fstype = (override_filesystem or "EXFAT").upper()
        fat32 = fstype in ("FAT32", "FAT", "VFAT", "MSDOS")
    else:
        di = path_disk_info(dest_path)
        free_bytes = int(di["free_bytes"])
        total_bytes = int(di["total_bytes"])
        fstype = di["filesystem"]
        fat32 = di["fat32_warning"]

    state = existing_state or {}
    content_bytes = 0
    already_on_disk_bytes = 0
    ai_bytes = 0
    runtime_bytes = 0
    unknown_ids: list[str] = []
    fat32_too_large: list[dict[str, Any]] = []
    by_category: dict[str, int] = {}

    dest_p = Path(dest_path).expanduser()
    for e in entries:
        b = entry_bytes(e)
        if b is None:
            unknown_ids.append(e["id"])
            continue
        bi = int(b)
        rec = state.get(e["id"])
        if rec and rec.get("file") and (dest_p / rec["file"]).exists():
            already_on_disk_bytes += bi
        else:
            content_bytes += bi
        cat = e["category"]
        by_category[cat] = by_category.get(cat, 0) + bi
        if cat == "ai":
            ai_bytes += bi
        elif cat == "software":
            runtime_bytes += bi
        if fat32 and bi > FAT32_MAX_FILE_BYTES:
            fat32_too_large.append({"id": e["id"], "name": e["name"], "size_bytes": bi, "size_human": human_bytes(bi)})

    bundle_bytes = PORTABLE_OVERHEAD_BYTES if include_portable_bundle else 0
    # Copy-overhead if running from PyInstaller single-file exe
    if include_portable_bundle and getattr(sys, "frozen", False):
        try:
            bundle_bytes += Path(sys.executable).stat().st_size
        except OSError:
            pass

    net_transfer_bytes = content_bytes + bundle_bytes
    headroom_bytes = int(net_transfer_bytes * max(0.0, headroom_pct))
    required_bytes = net_transfer_bytes + headroom_bytes
    remaining_after = free_bytes - required_bytes
    fits_space = required_bytes <= free_bytes
    fits_fat32 = len(fat32_too_large) == 0
    can_proceed = fits_space and fits_fat32 and len(entries) > 0

    reasons: list[str] = []
    if len(entries) == 0:
        reasons.append("Select at least one item to transfer.")
    if not fits_space:
        short_b = required_bytes - free_bytes
        reasons.append(
            f"Needs {human_bytes(short_b)} more free space ({human_bytes(required_bytes)} required incl. "
            f"{headroom_pct*100:.0f}% headroom vs {human_bytes(free_bytes)} available)."
        )
    if not fits_fat32:
        names = ", ".join(x["id"] for x in fat32_too_large[:4])
        reasons.append(
            f"FAT32 filesystem cannot store files larger than 4 GiB: {names}. "
            "Reformat the drive to exFAT (works on Windows, macOS & Linux) or uncheck those items."
        )

    return {
        "can_proceed": can_proceed,
        "fits_space": fits_space,
        "fits_fat32": fits_fat32,
        "reasons": reasons,
        "item_count": len(entries),
        "filesystem": fstype,
        "fat32_warning": fat32,
        "fat32_too_large": fat32_too_large,
        "drive_total_bytes": total_bytes,
        "drive_free_bytes": free_bytes,
        "drive_free_human": human_bytes(free_bytes),
        "selected_total_bytes": content_bytes + already_on_disk_bytes,
        "selected_total_human": human_bytes(content_bytes + already_on_disk_bytes),
        "already_on_disk_bytes": already_on_disk_bytes,
        "already_on_disk_human": human_bytes(already_on_disk_bytes),
        "net_transfer_bytes": net_transfer_bytes,
        "net_transfer_human": human_bytes(net_transfer_bytes),
        "bundle_overhead_bytes": bundle_bytes,
        "headroom_bytes": headroom_bytes,
        "required_bytes": required_bytes,
        "required_human": human_bytes(required_bytes),
        "remaining_after_bytes": remaining_after,
        "remaining_after_human": human_bytes(max(0, remaining_after)),
        "shortfall_bytes": max(0, required_bytes - free_bytes),
        "shortfall_human": human_bytes(max(0, required_bytes - free_bytes)),
        "ai_bytes": ai_bytes,
        "runtime_bytes": runtime_bytes,
        "usage_pct": round((required_bytes / free_bytes) * 100.0, 1) if free_bytes > 0 else 100.0,
        "unknown_size_ids": unknown_ids,
        "by_category": by_category,
    }


def _natural_ver_key(s: str) -> list[tuple[int, Any]]:
    import re as _re
    parts = _re.split(r"(\d+)", str(s or "").strip())
    return [(0, int(p)) if p.isdigit() else (1, p.lower()) for p in parts if p]


def _is_newer_snapshot(
    ctype: str,
    latest_ver: str,
    have_ver: str,
    latest_date: str,
    have_date: str,
) -> bool:
    """Return True strictly when upstream catalog/status is NEWER than what is already on the drive (never downgrade)."""
    if latest_ver and have_ver and latest_ver == have_ver:
        return False
    iso_re = lambda d: len(d) >= 10 and d[4:5] == "-" and d[7:8] == "-" and d[:4].isdigit()
    if iso_re(latest_date) and iso_re(have_date):
        if latest_date[:10] < have_date[:10]:
            return False
        if latest_date[:10] > have_date[:10]:
            return True
    if latest_ver and have_ver:
        if ctype == "huggingface" and latest_ver[:10] == have_ver[:10] and latest_ver != have_ver:
            return True
        return _natural_ver_key(latest_ver) > _natural_ver_key(have_ver)
    return False


def compute_vault_updates(
    vault_path: Path,
    entries: list[dict],
    status_rows: list[dict],
) -> dict[str, Any]:
    """Compare a vault drive's installed files against latest catalog/status metadata."""
    info = inspect_vault_dir(vault_path)
    state_file = vault_path / STATE_FILE
    state = json.loads(state_file.read_text(encoding="utf-8")) if state_file.exists() else {}
    entry_map = {e["id"]: e for e in entries}
    row_map = {r["id"]: r for r in status_rows}

    tracked_ids = list(dict.fromkeys((info or {}).get("selected_ids", []) + list(state.keys())))
    updates: list[dict[str, Any]] = []
    missing: list[dict[str, Any]] = []
    up_to_date = 0

    for eid in tracked_ids:
        e = entry_map.get(eid)
        if not e:
            continue
        r = row_map.get(eid, {})
        rec = state.get(eid)
        latest_ver = str(r.get("latest") or e.get("snapshot_seen") or "")
        latest_date = str(r.get("date") or "")
        latest_size = r.get("size") or entry_bytes(e)

        if not rec or str(rec.get("verify") or "").upper() == "FAILED" or not (vault_path / str(rec.get("file") or "")).exists():
            ctype = (e.get("check") or {}).get("type", "none")
            if ctype != "none" and eid != "protomaps-region-extract":
                reason = (
                    "checksum_failed"
                    if (rec and str(rec.get("verify") or "").upper() == "FAILED")
                    else ("missing_on_disk" if rec else "not_downloaded")
                )
                missing.append({
                    "id": eid,
                    "name": e["name"],
                    "category": e["category"],
                    "latest_version": latest_ver,
                    "size_bytes": int(latest_size) if latest_size else None,
                    "size_human": human_bytes(latest_size),
                    "reason": reason,
                })
            continue

        have_ver = str(rec.get("version") or "")
        have_date = str(rec.get("date") or "")
        ctype = (e.get("check") or {}).get("type", "none")
        is_stale = False
        if r.get("status") == "ok" or latest_ver:
            is_stale = _is_newer_snapshot(ctype, latest_ver, have_ver, latest_date, have_date)

        if is_stale:
            updates.append({
                "id": eid,
                "name": e["name"],
                "category": e["category"],
                "have_version": have_ver,
                "have_date": have_date,
                "latest_version": latest_ver,
                "latest_date": latest_date,
                "size_bytes": int(latest_size) if latest_size else None,
                "size_human": human_bytes(latest_size),
            })
        else:
            up_to_date += 1

    return {
        "vault_path": str(vault_path),
        "tracked_count": len(tracked_ids),
        "up_to_date_count": up_to_date,
        "updates_count": len(updates),
        "missing_count": len(missing),
        "updates": updates,
        "missing": missing,
        "total_update_bytes": sum(u.get("size_bytes") or 0 for u in updates),
        "total_update_human": human_bytes(sum(u.get("size_bytes") or 0 for u in updates)),
        "auto_update": (info or {}).get("auto_update", True),
        "checked_at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
    }


def _is_direct_downloadable(e: dict) -> bool:
    ctype = (e.get("check") or {}).get("type", "none")
    return ctype != "none" and e.get("id") != "protomaps-region-extract"


def _is_gguf_model_entry(e: dict, *, downloadable_only: bool = True, include_image_models: bool = True) -> bool:
    if e.get("category") != "ai":
        return False
    eid = str(e.get("id") or "").lower()
    # Skip auxiliary adapters / shared VAEs / vision projectors / embeddings so they are never evicted as standalone models
    if any(tok in eid for tok in ("mmproj", "vae", "siglip", "embed", "-vision-")):
        return False
    if not include_image_models and eid.startswith("img-"):
        return False
    if downloadable_only and not _is_direct_downloadable(e):
        return False
    fmt = str(e.get("format") or "").lower()
    url = str(e.get("url") or "").lower()
    return "gguf" in fmt or url.endswith(".gguf") or eid.endswith("-gguf")


def _model_family(entry: dict) -> tuple[str, tuple[int, ...], str]:
    """Classify an AI model into `(family_key, generation_tuple, track)`.

    Keeps `stock`, `uncensored`, and `image` tracks distinct so newer generations of a
    registered model family replace older generations of that same family when drive space is tight.
    """
    import re as _re

    eid = str(entry.get("id") or "").lower()
    name = str(entry.get("name") or "").lower()
    blob = f"{eid} {name}"

    if entry.get("model_family"):
        fam_explicit = str(entry["model_family"]).strip().lower()
    else:
        fam_explicit = ""

    if eid.startswith("img-"):
        track = "image"
    elif any(t in blob for t in ("uncensored", "abliterated", "heretic", "dolphin")):
        track = "uncensored"
    else:
        track = "stock"

    # Parse family + generation version cleanly (supports gemma3/4/5, qwen3/3.5/3.8/4, flux2/3, llama3.2/4, etc.)
    patterns: list[tuple[str, str]] = [
        ("qwen-image", r"qwen[-_ ]?image[-_ ]?(\d+(?:\.\d+)?)"),
        ("z-image", r"z[-_ ]?image(?:[-_ ]?(\d+(?:\.\d+)?))?"),
        ("flux", r"flux[-_ .]?(\d+(?:\.\d+)?)"),
        ("gemma", r"gemma[-_ .]?(\d+(?:\.\d+)?)"),
        ("qwen", r"qwen[-_ .]?(\d+(?:\.\d+)?)"),
        ("llama", r"llama[-_ .]?(\d+(?:\.\d+)?)"),
        ("deepseek", r"deepseek[-_ .]?(?:v|r)?(\d+(?:\.\d+)?)"),
        ("mistral", r"mistral[-_ .]?(\d+(?:\.\d+)?)"),
        ("phi", r"\bphi[-_ .]?(\d+(?:\.\d+)?)"),
        ("smollm", r"smollm[-_ .]?(\d+(?:\.\d+)?)"),
        ("minicpm", r"minicpm[-_ .a-z]*(\d+(?:[._]\d+)?)"),
        ("gpt-oss", r"gpt[-_ ]?oss(?:[-_ ]?(\d+(?:\.\d+)?))?"),
        ("inkling", r"inkling[-_ .]?(\d+(?:\.\d+)?)"),
        ("ornith", r"ornith[-_ .]?(\d+(?:\.\d+)?)"),
        ("muse", r"muse[-_ .a-z]*(\d+(?:\.\d+)?)?"),
    ]
    fam = fam_explicit
    ver_str = ""
    for fam_name, pat in patterns:
        m = _re.search(pat, blob)
        if m:
            if not fam:
                fam = fam_name
            ver_str = (m.group(1) or "") if m.lastindex else ""
            break
    if not fam:
        # Fallback: strip prefixes/suffixes like `llm-`, `llm-pf-`, `-gguf`
        base = _re.sub(r"^(?:llm-pf-|llm-|img-)", "", eid)
        base = _re.sub(r"-gguf$", "", base)
        fam = base.split("-")[0] if base else eid

    # Normalize compact multi-digit versions like `35` -> `(3, 5)`, `38` -> `(3, 8)`, `32` -> `(3, 2)`, `21` -> `(2, 1)`
    gen: tuple[int, ...] = (1, 0)
    if ver_str:
        clean_v = ver_str.replace("_", ".")
        if "." in clean_v:
            parts = [int(p) for p in clean_v.split(".") if p.isdigit()]
            gen = tuple(parts) if parts else (1, 0)
        elif len(clean_v) == 2 and clean_v.isdigit() and fam in ("qwen", "llama", "minicpm", "qwen-image", "ornith", "deepseek"):
            gen = (int(clean_v[0]), int(clean_v[1]))
        elif clean_v.isdigit():
            gen = (int(clean_v), 0)
    return (fam, gen, track)


def _model_rank(entry: dict) -> tuple[int, str, int]:
    """Return comparable (capability_rank, verified_on_or_snapshot, size_bytes) for a GGUF/image model."""
    eid = entry["id"]
    if eid in MODEL_UPGRADE_TIERS:
        rank = MODEL_UPGRADE_TIERS[eid][0]
    else:
        # Infer rank for newly added repo GGUF/image models from generation + parameter size token or byte size
        import re as _re
        _, gen, _ = _model_family(entry)
        gen_bonus = gen[0] * 10 + (gen[1] if len(gen) > 1 else 0)
        m = _re.search(r"(\d+(?:\.\d+)?)b\b", f"{eid} {entry.get('name', '')}".lower())
        if m:
            params = float(m.group(1))
            rank = int(min(180, 15 + gen_bonus + params * 3.5))
        else:
            sz_gb = (entry_bytes(entry) or 0) / 1e9
            rank = int(min(180, 15 + gen_bonus + sz_gb * 4))
    freshness = str(entry.get("verified_on") or entry.get("snapshot_seen") or "")
    return (rank, freshness, int(entry_bytes(entry) or 0))


def compute_drive_budget(
    vault_path: Path,
    *,
    manifest: dict[str, Any] | None = None,
    state: dict[str, dict] | None = None,
    headroom_pct: float | None = None,
    max_allocation_gb: float | None = None,
    override_free_bytes: int | None = None,
    override_total_bytes: int | None = None,
    override_filesystem: str | None = None,
) -> dict[str, Any]:
    """Compute usable free storage on a vault drive respecting 5% headroom (min 2 GB / 100 MB) and optional GB cap."""
    mf = manifest if manifest is not None else (inspect_vault_dir(vault_path) or {})
    if override_free_bytes is not None:
        free_bytes = int(override_free_bytes)
        total_bytes = int(override_total_bytes if override_total_bytes is not None else max(free_bytes, 1))
        fstype = (override_filesystem or "EXFAT").upper()
        fat32 = fstype in ("FAT32", "FAT", "VFAT", "MSDOS")
    else:
        di = path_disk_info(vault_path)
        free_bytes = int(di["free_bytes"])
        total_bytes = int(di["total_bytes"])
        fstype = di["filesystem"]
        fat32 = di["fat32_warning"]

    hp = float(headroom_pct if headroom_pct is not None else mf.get("headroom_pct", DEFAULT_HEADROOM_PCT))
    hp = max(0.0, min(0.5, hp))
    pct_reserve = int(total_bytes * hp)
    min_floor = MIN_HEADROOM_SMALL_BYTES if total_bytes <= SMALL_DRIVE_THRESHOLD_BYTES else MIN_HEADROOM_LARGE_BYTES
    # Cap minimum floor at 15% of disk so tiny test volumes remain usable
    effective_floor = min(min_floor, int(total_bytes * 0.15)) if hp > 0 else 0
    reserved_headroom_bytes = max(pct_reserve, effective_floor)
    usable_from_disk = max(0, free_bytes - reserved_headroom_bytes)

    cap_gb = max_allocation_gb if max_allocation_gb is not None else mf.get("max_allocation_gb")
    cap_bytes: int | None = int(float(cap_gb) * 1_000_000_000) if cap_gb not in (None, "", 0, 0.0) else None
    st = state if state is not None else {}
    vault_used_bytes = sum(int(v.get("size_bytes") or 0) for v in st.values()) + PORTABLE_OVERHEAD_BYTES
    cap_remaining_bytes: int | None = None
    if cap_bytes is not None:
        cap_remaining_bytes = max(0, cap_bytes - vault_used_bytes)
        usable_free_bytes = min(usable_from_disk, cap_remaining_bytes)
    else:
        usable_free_bytes = usable_from_disk

    return {
        "total_bytes": total_bytes,
        "total_human": human_bytes(total_bytes),
        "free_bytes": free_bytes,
        "free_human": human_bytes(free_bytes),
        "headroom_pct": hp,
        "reserved_headroom_bytes": reserved_headroom_bytes,
        "reserved_headroom_human": human_bytes(reserved_headroom_bytes),
        "max_allocation_gb": float(cap_gb) if cap_bytes is not None else None,
        "max_allocation_bytes": cap_bytes,
        "vault_used_bytes": vault_used_bytes,
        "vault_used_human": human_bytes(vault_used_bytes),
        "cap_remaining_bytes": cap_remaining_bytes,
        "usable_free_bytes": usable_free_bytes,
        "usable_free_human": human_bytes(usable_free_bytes),
        "filesystem": fstype,
        "fat32_warning": fat32,
    }


def plan_drive_sync(
    vault_path: Path,
    entries: list[dict],
    status_rows: list[dict],
    *,
    headroom_pct: float | None = None,
    max_allocation_gb: float | None = None,
    include_new_items: bool | None = None,
    upgrade_models: bool | None = None,
    models_only: bool = False,
    override_free_bytes: int | None = None,
    override_total_bytes: int | None = None,
    override_filesystem: str | None = None,
) -> dict[str, Any]:
    """Build a prioritized, capacity-aware reconciliation plan for any connected OKV vault drive.

    Strict priority order (within 5% reserved headroom / optional per-drive GB allocation cap):
      1. Repair missing files & update outdated existing items already belonging to the drive
      2. Upgrade/replace AI models & cross-platform runtimes — automatically grabbing latest
         versions of registered model families and removing previous versions when space is tight
      3. Pull newly added repo items matching the drive's kit tier or existing categories

    Swap strategy (atomic-first):
      - `atomic`: enough raw free space to download & verify replacement alongside old file, then prune old
      - `prune_before_download`: tight drive where old file(s) are freed ONLY after live URL/size verification succeeds
    """
    vp = Path(vault_path).expanduser()
    info = inspect_vault_dir(vp) or {}
    state_file = vp / STATE_FILE
    state: dict[str, dict] = {}
    if state_file.exists():
        try:
            state = json.loads(state_file.read_text(encoding="utf-8"))
        except Exception:
            state = {}

    budget = compute_drive_budget(
        vp,
        manifest=info,
        state=state,
        headroom_pct=headroom_pct,
        max_allocation_gb=max_allocation_gb,
        override_free_bytes=override_free_bytes,
        override_total_bytes=override_total_bytes,
        override_filesystem=override_filesystem,
    )
    fat32 = budget["fat32_warning"]
    remaining_budget = int(budget["usable_free_bytes"])
    raw_free = int(budget["free_bytes"])
    total_bytes = int(budget["total_bytes"])
    reserved_headroom = int(budget["reserved_headroom_bytes"])
    atomic_buffer = min(reserved_headroom // 2, 512 * 1024 * 1024)
    # Safe swap floor for updating/replacing registered models on tight (>95% full) drives:
    # keeps >= 512 MB..2 GB safety margin on large drives (or <=5% on tiny sticks) while letting
    # model replacements succeed even when usable_free_bytes under the 5% new-item reserve is 0.
    safe_swap_floor = (
        min(2 * 1000**3, max(512 * 1000**2, int(total_bytes * 0.01)))
        if total_bytes > SMALL_DRIVE_THRESHOLD_BYTES
        else min(reserved_headroom, int(total_bytes * 0.05))
    )
    cap_remaining: int | None = budget["cap_remaining_bytes"]

    def _can_fit_model_swap(new_sz: int, reclaimed_bytes: int) -> bool:
        net_delta = max(0, new_sz - reclaimed_bytes)
        if cap_remaining is not None and net_delta > cap_remaining:
            return False
        return (raw_free + reclaimed_bytes - safe_swap_floor) >= new_sz

    def _consume_swap(new_sz: int, reclaimed_bytes: int) -> None:
        nonlocal remaining_budget, raw_free, cap_remaining
        delta = new_sz - reclaimed_bytes
        remaining_budget = max(0, remaining_budget - delta)
        raw_free = max(0, raw_free - delta)
        if cap_remaining is not None:
            cap_remaining = max(0, cap_remaining - delta)

    entry_map = {e["id"]: e for e in entries}
    row_map = {r["id"]: r for r in status_rows}
    selected_ids = list(dict.fromkeys((info.get("selected_ids") or []) + list(state.keys())))
    selected_set = set(selected_ids)
    excluded_set = set(info.get("excluded_ids") or [])
    known_catalog_set = set(info.get("known_catalog_ids") or [])
    kit = info.get("kit")
    allow_new = False if models_only else (info.get("auto_pull_new_items", True) if include_new_items is None else bool(include_new_items))
    allow_models = info.get("auto_upgrade_models", True) if upgrade_models is None else bool(upgrade_models)

    categories_present = {
        entry_map[eid]["category"]
        for eid in selected_ids
        if eid in entry_map and entry_map[eid].get("category")
    }

    def _entry_size(e: dict) -> int:
        r = row_map.get(e["id"], {})
        sz = r.get("size") or entry_bytes(e) or 0
        return int(sz)

    def _entry_latest(e: dict) -> tuple[str, str]:
        r = row_map.get(e["id"], {})
        return str(r.get("latest") or e.get("snapshot_seen") or ""), str(r.get("date") or "")

    def _rec_size(eid: str, e: dict) -> int:
        rec = state.get(eid) or {}
        rel = str(rec.get("file") or "")
        if rec.get("size_bytes"):
            return int(rec["size_bytes"])
        if rec.get("size"):
            return int(rec["size"])
        if rel and (vp / rel).exists():
            try:
                return int((vp / rel).stat().st_size)
            except OSError:
                pass
        return _entry_size(e)

    repairs: list[dict[str, Any]] = []
    updates: list[dict[str, Any]] = []
    model_upgrades: list[dict[str, Any]] = []
    runtime_additions: list[dict[str, Any]] = []
    new_items: list[dict[str, Any]] = []
    skipped_over_budget: list[dict[str, Any]] = []
    planned_ids: set[str] = set()
    up_to_date_count = 0

    # --- PRIORITY 1: Repair missing files & update existing items ---
    missing_candidates: list[tuple[int, dict, str]] = []
    update_candidates: list[tuple[int, dict, dict, int, int, str, str]] = []

    for eid in selected_ids:
        e = entry_map.get(eid)
        if not e or not _is_direct_downloadable(e):
            continue
        is_model = _is_gguf_model_entry(e, downloadable_only=True)
        if models_only and not is_model:
            continue
        rec = state.get(eid)
        latest_ver, latest_date = _entry_latest(e)
        new_sz = _entry_size(e)
        rel = str((rec or {}).get("file") or "")
        exists_on_disk = bool(rec and rel and (vp / rel).exists())
        verify_failed = bool(rec and str(rec.get("verify") or "").upper() == "FAILED")

        if not exists_on_disk or verify_failed:
            reason = "checksum_failed" if verify_failed else ("missing_on_disk" if rec else "not_downloaded")
            missing_candidates.append((new_sz, e, reason))
            continue

        have_ver = str(rec.get("version") or rec.get("snapshot") or "")
        have_date = str(rec.get("date") or "")
        ctype = (e.get("check") or {}).get("type", "none")
        r = row_map.get(eid, {})
        is_stale = False
        if r.get("status") == "ok" or latest_ver:
            is_stale = _is_newer_snapshot(ctype, latest_ver, have_ver, latest_date, have_date)
        # For Hugging Face / direct model weights, also detect refreshed LFS sha256 even when version label is unchanged
        if not is_stale and is_model and r.get("sha256") and rec.get("sha256"):
            if str(r["sha256"]).lower() != str(rec["sha256"]).lower():
                is_stale = True
        if is_stale:
            old_sz = _rec_size(eid, e)
            update_candidates.append((max(0, new_sz - old_sz), e, rec, old_sz, new_sz, latest_ver, latest_date))
        else:
            up_to_date_count += 1

    # 1a. Repair missing files (smallest first so maximum items get restored)
    missing_candidates.sort(key=lambda x: (x[0], x[1]["id"]))
    for sz, e, reason in missing_candidates:
        eid = e["id"]
        if fat32 and sz > FAT32_MAX_FILE_BYTES:
            skipped_over_budget.append({"id": eid, "name": e["name"], "priority": 1, "action": "repair_missing", "size_bytes": sz, "size_human": human_bytes(sz), "reason": "Exceeds FAT32 4 GiB limit"})
            continue
        if sz <= remaining_budget:
            _consume_swap(sz, 0)
            planned_ids.add(eid)
            lv, ld = _entry_latest(e)
            repairs.append({
                "id": eid,
                "name": e["name"],
                "category": e["category"],
                "priority": 1,
                "action": "repair_missing",
                "reason": reason,
                "latest_version": lv,
                "latest_date": ld,
                "size_bytes": sz,
                "size_human": human_bytes(sz),
                "net_bytes": sz,
                "swap_mode": "atomic",
            })
        else:
            skipped_over_budget.append({
                "id": eid, "name": e["name"], "priority": 1, "action": "repair_missing",
                "size_bytes": sz, "size_human": human_bytes(sz),
                "reason": f"Needs {human_bytes(sz)} but only {human_bytes(remaining_budget)} usable allocation left",
            })

    # 1b. Update outdated existing items (smallest net growth first; atomic-first or tight-space swap)
    update_candidates.sort(key=lambda x: (x[0], x[4], x[1]["id"]))
    for net_delta, e, rec, old_sz, new_sz, latest_ver, latest_date in update_candidates:
        eid = e["id"]
        is_model = _is_gguf_model_entry(e, downloadable_only=True)
        if fat32 and new_sz > FAT32_MAX_FILE_BYTES:
            skipped_over_budget.append({"id": eid, "name": e["name"], "priority": 1, "action": "update_existing", "size_bytes": new_sz, "size_human": human_bytes(new_sz), "reason": "Exceeds FAT32 4 GiB limit"})
            continue
        fits_update = (net_delta <= remaining_budget) or (is_model and _can_fit_model_swap(new_sz, old_sz))
        if fits_update:
            swap_floor = safe_swap_floor if is_model else atomic_buffer
            swap_mode = "atomic" if (new_sz <= max(0, raw_free - swap_floor)) else "prune_before_download"
            _consume_swap(new_sz, old_sz)
            planned_ids.add(eid)
            updates.append({
                "id": eid,
                "name": e["name"],
                "category": e["category"],
                "priority": 1,
                "action": "update_existing",
                "have_version": str(rec.get("version") or rec.get("snapshot") or ""),
                "latest_version": latest_ver,
                "latest_date": latest_date,
                "old_size_bytes": old_sz,
                "size_bytes": new_sz,
                "size_human": human_bytes(new_sz),
                "net_bytes": new_sz - old_sz,
                "swap_mode": swap_mode,
                "replaces_previous_version": True,
            })
        else:
            skipped_over_budget.append({
                "id": eid, "name": e["name"], "priority": 1, "action": "update_existing",
                "size_bytes": new_sz, "size_human": human_bytes(new_sz),
                "reason": f"Net growth +{human_bytes(net_delta)} exceeds usable allocation ({human_bytes(remaining_budget)})",
            })

    # --- PRIORITY 2: Upgrade / replace AI models & cross-platform runtimes ---
    # 2a. Ensure missing cross-platform runtimes (when enabled on this drive) are pulled
    want_rt_ids: list[str] = []
    if not models_only:
        if info.get("include_win_linux_runtimes", True):
            want_rt_ids.extend(["kiwix-tools", "kiwix-tools-windows", "llama-cpp-linux", "llama-cpp-windows"])
        if info.get("include_macos_runtimes", False) or any(m in selected_set for m in ("kiwix-tools-macos", "llama-cpp-macos-arm64")):
            want_rt_ids.extend(["kiwix-tools-macos", "llama-cpp-macos-arm64", "llama-cpp-macos-x64", "pmtiles-cli-macos-arm64", "pmtiles-cli-macos-x64"])
    for rid in want_rt_ids:
        if rid in selected_set or rid in planned_ids or rid in excluded_set or rid not in entry_map:
            continue
        e = entry_map[rid]
        sz = _entry_size(e)
        if fat32 and sz > FAT32_MAX_FILE_BYTES:
            continue
        if sz <= remaining_budget:
            _consume_swap(sz, 0)
            planned_ids.add(rid)
            lv, ld = _entry_latest(e)
            runtime_additions.append({
                "id": rid, "name": e["name"], "category": e["category"],
                "priority": 2, "action": "upgrade_runtime",
                "latest_version": lv, "latest_date": ld,
                "size_bytes": sz, "size_human": human_bytes(sz),
                "net_bytes": sz, "swap_mode": "atomic",
            })

    # 2b. Grab latest models for registered drives — removing previous versions of those models when space is tight
    if allow_models:
        installed_models = [
            entry_map[eid] for eid in selected_ids
            if eid in entry_map and _is_gguf_model_entry(entry_map[eid], downloadable_only=False)
        ]
        installed_model_ids = {m["id"] for m in installed_models}
        candidate_models = [
            e for e in entries
            if _is_gguf_model_entry(e, downloadable_only=True)
            and e["id"] not in installed_model_ids
            and e["id"] not in planned_ids
            and e["id"] not in excluded_set
        ]
        replaced_old_ids: set[str] = set()

        def _plan_model_replacement(cand: dict, old_list: list[dict], reason_prefix: str) -> bool:
            cid = cand["id"]
            new_sz = _entry_size(cand)
            if fat32 and new_sz > FAT32_MAX_FILE_BYTES:
                return False
            # Accumulate minimum previous version(s) of this model needed so the latest version fits cleanly
            chosen_old: list[dict] = []
            reclaimed = 0
            for om in old_list:
                if om["id"] in replaced_old_ids:
                    continue
                chosen_old.append(om)
                reclaimed += _rec_size(om["id"], om)
                if _can_fit_model_swap(new_sz, reclaimed):
                    break
            if not chosen_old or not _can_fit_model_swap(new_sz, reclaimed):
                return False
            swap_mode = "atomic" if (new_sz <= max(0, raw_free - safe_swap_floor)) else "prune_before_download"
            _consume_swap(new_sz, reclaimed)
            for om in chosen_old:
                replaced_old_ids.add(om["id"])
            planned_ids.add(cid)
            lv, ld = _entry_latest(cand)
            old_ids = [om["id"] for om in chosen_old]
            old_names = ", ".join(om["id"] for om in chosen_old)
            model_upgrades.append({
                "id": cid, "name": cand["name"], "category": "ai",
                "priority": 2, "action": "replace_model",
                "replaces_id": old_ids[0],
                "replaces_ids": old_ids,
                "replaces_name": chosen_old[0]["name"] if len(chosen_old) == 1 else f"{len(chosen_old)} previous versions ({old_names})",
                "old_size_bytes": reclaimed,
                "reclaimed_bytes": reclaimed,
                "reclaimed_human": human_bytes(reclaimed),
                "size_bytes": new_sz, "size_human": human_bytes(new_sz),
                "net_bytes": new_sz - reclaimed,
                "latest_version": lv, "latest_date": ld,
                "swap_mode": swap_mode,
                "reason": f"{reason_prefix} ({old_names}; frees {human_bytes(reclaimed)})",
            })
            return True

        # Pass A: explicit `supersedes` list declared on a newer catalog model
        for cand in sorted(candidate_models, key=_model_rank, reverse=True):
            sup = set(cand.get("supersedes") or [])
            matches = [m for m in installed_models if m["id"] in sup and m["id"] not in replaced_old_ids]
            if not matches:
                continue
            matches.sort(key=_model_rank)
            if not _plan_model_replacement(cand, matches, "Explicitly supersedes previous model"):
                new_sz = _entry_size(cand)
                old_sz = sum(_rec_size(m["id"], m) for m in matches)
                skipped_over_budget.append({
                    "id": cand["id"], "name": cand["name"], "priority": 2, "action": "replace_model",
                    "size_bytes": new_sz, "size_human": human_bytes(new_sz),
                    "reason": f"Replacing {', '.join(m['id'] for m in matches)} needs +{human_bytes(max(0, new_sz - old_sz))} net space",
                })

        # Pass A2: Same-family newer-generation upgrade on ANY registered drive (single OR multi-model drives!).
        # Prefers replacing the closest size-class previous generation of that same family first so compact
        # phone/laptop models stay intact when a flagship model upgrades (and vice versa).
        for cand in sorted(candidate_models, key=_model_rank, reverse=True):
            cid = cand["id"]
            if cid in planned_ids:
                continue
            c_fam, c_gen, c_track = _model_family(cand)
            older_same_family = [
                m for m in installed_models
                if m["id"] not in replaced_old_ids
                and _model_family(m)[0] == c_fam
                and _model_family(m)[2] == c_track
                and _model_family(m)[1] < c_gen
            ]
            if not older_same_family:
                continue
            new_sz = _entry_size(cand)
            if fat32 and new_sz > FAT32_MAX_FILE_BYTES:
                continue
            matches_kit = bool(kit and kit in (cand.get("tiers") or []))
            is_brand_new = bool(known_catalog_set and cid not in known_catalog_set)
            # Only pull an out-of-kit much-larger flagship model if the drive already carries a comparable
            # size-class previous version (or enough older versions of that family to swap cleanly).
            old_total_sz = sum(_rec_size(m["id"], m) for m in older_same_family)
            if not (matches_kit or is_brand_new) and old_total_sz < int(new_sz * 0.45):
                continue
            # Sort closest size-class match first (then oldest generation first) so upgrading a 27B -> 35B
            # replaces the 27B model rather than wiping out smaller 0.8B/2B/4B phone/laptop models!
            older_same_family.sort(
                key=lambda m: (abs(_rec_size(m["id"], m) - new_sz), _model_family(m)[1], _model_rank(m))
            )
            space_is_tight = (new_sz > remaining_budget) or (raw_free - new_sz < reserved_headroom)
            if not space_is_tight and (cap_remaining is None or new_sz <= cap_remaining):
                _consume_swap(new_sz, 0)
                planned_ids.add(cid)
                lv, ld = _entry_latest(cand)
                model_upgrades.append({
                    "id": cid, "name": cand["name"], "category": "ai",
                    "priority": 2, "action": "add_model",
                    "size_bytes": new_sz, "size_human": human_bytes(new_sz),
                    "net_bytes": new_sz, "latest_version": lv, "latest_date": ld,
                    "swap_mode": "atomic",
                    "reason": f"Newer {c_fam} ({c_track}) generation fits with ample free space",
                })
                continue
            if not _plan_model_replacement(cand, older_same_family, f"Latest {c_fam} ({c_track}) generation removing previous version(s) for space"):
                skipped_over_budget.append({
                    "id": cid, "name": cand["name"], "priority": 2, "action": "replace_model",
                    "size_bytes": new_sz, "size_human": human_bytes(new_sz),
                    "reason": f"Latest {c_fam} needs {human_bytes(new_sz)}; removing previous {c_fam} model(s) only frees {human_bytes(old_total_sz)}",
                })

        # Pass B: single/compact-model drive upgrade OR newly added repo GGUF model
        for cand in sorted(candidate_models, key=_model_rank, reverse=True):
            cid = cand["id"]
            if cid in planned_ids:
                continue
            is_brand_new = bool(known_catalog_set and cid not in known_catalog_set)
            matches_kit = bool(kit and kit in (cand.get("tiers") or []))
            if not (is_brand_new or matches_kit):
                continue
            new_sz = _entry_size(cand)
            if fat32 and new_sz > FAT32_MAX_FILE_BYTES:
                continue
            cand_rank = _model_rank(cand)
            # If the drive holds 1-2 models (typical portable USB/SSD) and a strictly better model fits via swap, replace the weakest model
            replaceable = [
                m for m in installed_models
                if m["id"] not in replaced_old_ids and _model_rank(m) < cand_rank
            ]
            replaceable.sort(key=_model_rank)
            if replaceable and len(installed_models) <= 2 and (new_sz > remaining_budget or matches_kit):
                if _plan_model_replacement(cand, replaceable, "Newer/higher-tier model replacing"):
                    continue
            # Multi-model vault or ample free space: add the new catalog model directly if it fits
            if new_sz <= remaining_budget and ("ai" in categories_present or matches_kit or not installed_models):
                _consume_swap(new_sz, 0)
                planned_ids.add(cid)
                lv, ld = _entry_latest(cand)
                model_upgrades.append({
                    "id": cid, "name": cand["name"], "category": "ai",
                    "priority": 2, "action": "add_model",
                    "size_bytes": new_sz, "size_human": human_bytes(new_sz),
                    "net_bytes": new_sz, "latest_version": lv, "latest_date": ld,
                    "swap_mode": "atomic",
                    "reason": "New catalog AI model fits available drive allocation",
                })
            elif is_brand_new or matches_kit:
                skipped_over_budget.append({
                    "id": cid, "name": cand["name"], "priority": 2, "action": "add_model",
                    "size_bytes": new_sz, "size_human": human_bytes(new_sz),
                    "reason": f"Needs {human_bytes(new_sz)} ({human_bytes(remaining_budget)} usable left)",
                })

    # --- PRIORITY 3: Pull newly added repo items matching drive's kit tier or existing categories ---
    if allow_new:
        new_candidates: list[tuple[int, int, dict, str]] = []
        for e in entries:
            eid = e["id"]
            if eid in selected_set or eid in planned_ids or eid in excluded_set or not _is_direct_downloadable(e):
                continue
            if _is_gguf_model_entry(e, downloadable_only=True):
                continue  # already handled in Priority 2
            supersets = REDUNDANT_IF_SUPERSET_PRESENT.get(eid, ())
            if any(s in selected_set or s in planned_ids for s in supersets):
                continue
            in_kit = bool(kit and kit in (e.get("tiers") or []))
            in_cat = e.get("category") in categories_present
            if known_catalog_set:
                # Drive has a baseline catalog snapshot: pull genuinely new repo additions in matching kit or categories
                is_new_in_repo = eid not in known_catalog_set
                if not is_new_in_repo:
                    continue
                if not (in_kit or in_cat):
                    continue
                reason = f"New repo addition matching {'kit ' + str(kit) if in_kit else 'category ' + e['category']}"
            else:
                # Legacy drive without known_catalog_ids: only pull missing kit-tier items to avoid re-adding unchecked extras
                if not in_kit:
                    continue
                reason = f"New kit {kit} catalog addition"
            sz = _entry_size(e)
            new_candidates.append((0 if in_kit else 1, sz, e, reason))

        # Pack kit-tier matches first, then smallest-first while capacity remains
        new_candidates.sort(key=lambda x: (x[0], x[1], x[2]["id"]))
        for _, sz, e, reason in new_candidates:
            eid = e["id"]
            if fat32 and sz > FAT32_MAX_FILE_BYTES:
                skipped_over_budget.append({
                    "id": eid, "name": e["name"], "priority": 3, "action": "add_new_item",
                    "size_bytes": sz, "size_human": human_bytes(sz), "reason": "Exceeds FAT32 4 GiB limit",
                })
                continue
            if sz <= remaining_budget:
                remaining_budget -= sz
                raw_free = max(0, raw_free - sz)
                planned_ids.add(eid)
                lv, ld = _entry_latest(e)
                new_items.append({
                    "id": eid, "name": e["name"], "category": e["category"],
                    "priority": 3, "action": "add_new_item",
                    "latest_version": lv, "latest_date": ld,
                    "size_bytes": sz, "size_human": human_bytes(sz),
                    "net_bytes": sz, "swap_mode": "atomic",
                    "reason": reason,
                })
            else:
                skipped_over_budget.append({
                    "id": eid, "name": e["name"], "priority": 3, "action": "add_new_item",
                    "size_bytes": sz, "size_human": human_bytes(sz),
                    "reason": f"Needs {human_bytes(sz)} ({human_bytes(remaining_budget)} usable left)",
                })

    actions = repairs + updates + runtime_additions + model_upgrades + new_items
    total_dl_bytes = sum(int(a["size_bytes"]) for a in actions)
    total_net_bytes = sum(int(a["net_bytes"]) for a in actions)
    replaces_map = {a["id"]: a["replaces_id"] for a in model_upgrades if a.get("replaces_id")}
    replaces_multi_map = {
        a["id"]: list(a.get("replaces_ids") or ([a["replaces_id"]] if a.get("replaces_id") else []))
        for a in model_upgrades
        if a.get("replaces_ids") or a.get("replaces_id")
    }
    models_removed_count = sum(len(v) for v in replaces_multi_map.values())
    reclaimed_model_bytes = sum(int(a.get("reclaimed_bytes") or a.get("old_size_bytes") or 0) for a in model_upgrades if a.get("replaces_id"))
    swap_modes = {a["id"]: a.get("swap_mode", "atomic") for a in actions}

    supported_3d: list[dict[str, Any]] = []
    skipped_3d: list[dict[str, Any]] = []
    try:
        from .models_3d import check_3d_drive_support
        for e in entries:
            cfg3d = e.get("sync_3d")
            if not isinstance(cfg3d, dict) or not cfg3d.get("provider"):
                continue
            sup = check_3d_drive_support(
                vp,
                requested_max_gb=float(cfg3d.get("max_gb") or e.get("size_gb") or 20.0),
                min_free_gb=float(cfg3d.get("min_free_gb") or 3.0),
                headroom_pct=budget["headroom_pct"],
                max_allocation_gb=budget.get("max_allocation_gb"),
                override_free_bytes=override_free_bytes,
                override_total_bytes=override_total_bytes,
                override_filesystem=override_filesystem,
            )
            rec3d = {
                "id": e["id"],
                "name": e["name"],
                "provider": cfg3d["provider"],
                "effective_max_gb": sup["effective_max_gb"],
                "reason": sup["reason"],
            }
            if sup["supported"]:
                supported_3d.append(rec3d)
            else:
                skipped_3d.append(rec3d)
    except Exception:
        pass

    supported_resilience: list[dict[str, Any]] = []
    skipped_resilience: list[dict[str, Any]] = []
    try:
        for e in entries:
            cfgr = e.get("sync_resilience")
            if not isinstance(cfgr, dict) or not cfgr.get("provider"):
                continue
            min_free_gb = float(cfgr.get("min_free_gb") or 0.5)
            usable_gb = int(budget["usable_free_bytes"]) / (1024**3)
            recr = {
                "id": e["id"],
                "name": e["name"],
                "provider": cfgr["provider"],
                "default_max_gb": float(cfgr.get("max_gb") or e.get("size_gb") or 5.0),
                "min_free_gb": min_free_gb,
                "reason": "drive has sufficient usable headroom" if usable_gb >= min_free_gb else f"needs {min_free_gb:.1f} GiB usable free space",
            }
            if usable_gb >= min_free_gb:
                supported_resilience.append(recr)
            else:
                skipped_resilience.append(recr)
    except Exception:
        pass

    supported_media: list[dict[str, Any]] = []
    skipped_media: list[dict[str, Any]] = []
    supported_bulk: list[dict[str, Any]] = []
    skipped_bulk: list[dict[str, Any]] = []
    try:
        usable_gb = int(budget["usable_free_bytes"]) / (1024**3)
        for e in entries:
            cfgm = e.get("sync_media")
            if isinstance(cfgm, dict) and cfgm.get("provider"):
                min_gb = float(cfgm.get("min_free_gb") or 2.0)
                recm = {
                    "id": e["id"], "name": e["name"], "media_kind": cfgm.get("media_kind", "audio"),
                    "provider": cfgm["provider"], "default_max_gb": float(cfgm.get("max_gb") or e.get("size_gb") or 50.0),
                    "min_free_gb": min_gb,
                }
                (supported_media if usable_gb >= min_gb else skipped_media).append(recm)
            cfgb = e.get("sync_bulk")
            if isinstance(cfgb, dict) and cfgb.get("provider"):
                min_gb = float(cfgb.get("min_free_gb") or 5.0)
                recb = {
                    "id": e["id"], "name": e["name"], "provider": cfgb["provider"],
                    "default_max_gb": float(cfgb.get("max_gb") or e.get("size_gb") or 100.0),
                    "min_free_gb": min_gb,
                }
                (supported_bulk if usable_gb >= min_gb else skipped_bulk).append(recb)
    except Exception:
        pass

    return {
        "vault_path": str(vp),
        "kit": kit,
        "budget": budget,
        "remaining_budget_after_bytes": remaining_budget,
        "remaining_budget_after_human": human_bytes(remaining_budget),
        "up_to_date_count": up_to_date_count,
        "repairs": repairs,
        "updates": updates,
        "runtime_additions": runtime_additions,
        "model_upgrades": model_upgrades,
        "new_items": new_items,
        "supported_3d_collections": supported_3d,
        "skipped_3d_collections": skipped_3d,
        "supported_resilience_collections": supported_resilience,
        "skipped_resilience_collections": skipped_resilience,
        "supported_media_collections": supported_media,
        "skipped_media_collections": skipped_media,
        "supported_bulk_collections": supported_bulk,
        "skipped_bulk_collections": skipped_bulk,
        "actions": actions,
        "action_ids": [a["id"] for a in actions],
        "replaces_map": replaces_map,
        "replaces_multi_map": replaces_multi_map,
        "reclaimed_model_bytes": reclaimed_model_bytes,
        "reclaimed_model_human": human_bytes(reclaimed_model_bytes),
        "swap_modes": swap_modes,
        "skipped_over_budget": skipped_over_budget,
        "counts": {
            "total_actions": len(actions),
            "repairs": len(repairs),
            "updates": len(updates),
            "runtimes": len(runtime_additions),
            "model_upgrades": len(model_upgrades),
            "models_removed": models_removed_count,
            "new_items": len(new_items),
            "skipped_over_budget": len(skipped_over_budget),
            "up_to_date": up_to_date_count,
        },
        "total_download_bytes": total_dl_bytes,
        "total_download_human": human_bytes(total_dl_bytes),
        "total_net_bytes": total_net_bytes,
        "total_net_human": human_bytes(max(0, total_net_bytes)),
        "auto_update": info.get("auto_update", True),
        "auto_pull_new_items": allow_new,
        "auto_upgrade_models": allow_models,
        "checked_at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
    }


def send_os_notification(title: str, message: str) -> bool:
    """Show a native desktop notification on Windows, Linux, or macOS (best-effort, never raises)."""
    try:
        if sys.platform == "win32":
            t_esc = title.replace("'", "''")
            m_esc = message.replace("'", "''")
            ps = (
                "Add-Type -AssemblyName System.Windows.Forms; "
                "$n = New-Object System.Windows.Forms.NotifyIcon; "
                "$n.Icon = [System.Drawing.SystemIcons]::Information; "
                "$n.BalloonTipTitle = '" + t_esc + "'; "
                "$n.BalloonTipText = '" + m_esc + "'; "
                "$n.Visible = $true; "
                "$n.ShowBalloonTip(7000); "
                "Start-Sleep -Milliseconds 1200; "
                "$n.Dispose()"
            )
            shell = shutil.which("powershell") or shutil.which("pwsh")
            if shell:
                subprocess.Popen(
                    [shell, "-NoProfile", "-WindowStyle", "Hidden", "-Command", ps],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                )
                return True
        elif sys.platform.startswith("linux"):
            if shutil.which("notify-send"):
                subprocess.Popen(
                    ["notify-send", "-a", "Offline Knowledge Vault", title, message],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
                return True
        elif sys.platform == "darwin":
            if shutil.which("osascript"):
                t_esc = title.replace("\\", "\\\\").replace('"', '\\"')
                m_esc = message.replace("\\", "\\\\").replace('"', '\\"')
                script = f'display notification "{m_esc}" with title "{t_esc}"'
                subprocess.Popen(["osascript", "-e", script], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                return True
    except Exception:
        pass
    return False


class DriveWatcher:
    """Background daemon that detects OKV vault drives (auto-sync) and new blank drives (Setup Wizard invite)."""

    def __init__(
        self,
        on_vault_connected: Callable[[dict[str, Any]], None],
        *,
        on_vault_disconnected: Callable[[str], None] | None = None,
        on_blank_drive_connected: Callable[[dict[str, Any]], None] | None = None,
        on_periodic_refresh: Callable[[dict[str, Any]], None] | None = None,
        poll_interval: float = 4.0,
        periodic_refresh_seconds: float = 0.0,
    ):
        self._on_connect = on_vault_connected
        self._on_disconnect = on_vault_disconnected
        self._on_blank_connect = on_blank_drive_connected
        self._on_periodic_refresh = on_periodic_refresh
        self.poll_interval = poll_interval
        self.periodic_refresh_seconds = max(0.0, float(periodic_refresh_seconds or 0.0))
        self._last_periodic_refresh = time.monotonic()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._present: dict[str, dict[str, Any]] = {}
        self._present_blank: dict[str, dict[str, Any]] = {}
        self.last_events: list[dict[str, Any]] = []
        self._lock = threading.Lock()

    def scan_once(self, *, fire_initial: bool = False) -> list[dict[str, Any]]:
        found: dict[str, dict[str, Any]] = {}
        found_blank: dict[str, dict[str, Any]] = {}
        for d in list_drives():
            ev = d.get("existing_vault")
            if ev:
                vp = ev["vault_path"]
                found[vp] = {**ev, "drive_name": d["name"], "drive_serial": d["serial"], "free_bytes": d["free_bytes"], "removable": d["removable"]}
            elif d.get("removable") and not d.get("is_system"):
                bkey = d.get("id") or d["path"]
                found_blank[bkey] = d

        # Also check registered custom vault paths
        cfg = load_user_config()
        for kv in cfg.get("known_vaults", []):
            vp = kv.get("path")
            if vp and vp not in found and Path(vp).exists():
                ev = inspect_vault_dir(Path(vp))
                if ev:
                    found[vp] = {**ev, "drive_name": kv.get("label") or Path(vp).name, "drive_serial": kv.get("drive_serial", "")}

        events: list[dict[str, Any]] = []
        with self._lock:
            prev_keys = set(self._present.keys())
            prev_blank = set(self._present_blank.keys())
            is_first = not prev_keys and not prev_blank and not self.last_events
            for vp, info in found.items():
                if vp not in prev_keys and (not is_first or fire_initial):
                    evt = {
                        "type": "vault_connected",
                        "vault_path": vp,
                        "info": info,
                        "timestamp": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
                    }
                    events.append(evt)
                    self.last_events.append(evt)
            for vp in prev_keys - set(found.keys()):
                evt = {
                    "type": "vault_disconnected",
                    "vault_path": vp,
                    "timestamp": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
                }
                events.append(evt)
                self.last_events.append(evt)
            for bkey, drv in found_blank.items():
                if bkey not in prev_blank and (not is_first or fire_initial):
                    evt = {
                        "type": "blank_drive_connected",
                        "drive": drv,
                        "timestamp": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
                    }
                    events.append(evt)
                    self.last_events.append(evt)
            self.last_events = self.last_events[-50:]
            self._present = found
            self._present_blank = found_blank

        for evt in events:
            if evt["type"] == "vault_connected":
                try:
                    self._on_connect(evt["info"])
                except Exception:
                    pass
            elif evt["type"] == "vault_disconnected" and self._on_disconnect:
                try:
                    self._on_disconnect(evt["vault_path"])
                except Exception:
                    pass
            elif evt["type"] == "blank_drive_connected" and self._on_blank_connect:
                try:
                    self._on_blank_connect(evt["drive"])
                except Exception:
                    pass
        return list(found.values())

    def connected_vaults(self) -> list[dict[str, Any]]:
        with self._lock:
            return list(self._present.values())

    def connected_blank_drives(self) -> list[dict[str, Any]]:
        with self._lock:
            return list(self._present_blank.values())

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._loop, name="okv-drive-watcher", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=3)

    def refresh_connected_vaults(self) -> list[dict[str, Any]]:
        """Re-evaluate all currently connected registered vaults (e.g. periodic model/catalog updates)."""
        with self._lock:
            present = list(self._present.values())
        cb = self._on_periodic_refresh or self._on_connect
        refreshed: list[dict[str, Any]] = []
        for info in present:
            vp = Path(info["vault_path"])
            fresh = inspect_vault_dir(vp)
            if not fresh:
                continue
            merged = {**info, **fresh}
            refreshed.append(merged)
            try:
                cb(merged)
            except Exception:
                pass
        return refreshed

    def _loop(self) -> None:
        try:
            self.scan_once(fire_initial=False)
        except Exception:
            pass
        self._last_periodic_refresh = time.monotonic()
        while not self._stop.wait(self.poll_interval):
            try:
                self.scan_once(fire_initial=True)
            except Exception:
                pass
            if (
                self.periodic_refresh_seconds > 0
                and (time.monotonic() - self._last_periodic_refresh) >= self.periodic_refresh_seconds
            ):
                self._last_periodic_refresh = time.monotonic()
                try:
                    self.refresh_connected_vaults()
                except Exception:
                    pass


def generate_autostart_files(exe_cmd: str, *, root_dir: Path | None = None) -> dict[str, Any]:
    """Generate/install optional OS background drive-watcher startup helpers (Windows, macOS & Linux)."""
    root = root_dir or Path(__file__).resolve().parent.parent
    if not getattr(sys, "frozen", False) and (root / "scripts" / "okv.py").exists():
        py_exe = sys.executable
        script = str(root / "scripts" / "okv.py")
        cmd_raw = f'"{py_exe}" "{script}" watch --auto-update --sync-remote'
        prog_args = [py_exe, script, "watch", "--auto-update", "--sync-remote"]
    else:
        cmd_raw = f'{exe_cmd} watch --auto-update --sync-remote'
        prog_args = shlex.split(exe_cmd, posix=(sys.platform != "win32")) + ["watch", "--auto-update", "--sync-remote"]

    if sys.platform == "win32":
        startup_dir = Path(os.environ.get("APPDATA", str(Path.home()))) / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "Startup"
        vbs = startup_dir / "OfflineKnowledgeVault-AutoSync.vbs"
        vbs_escaped = cmd_raw.replace('"', '""')
        script_content = (
            'Set WshShell = CreateObject("WScript.Shell")\n'
            f'WshShell.CurrentDirectory = "{str(root)}"\n'
            f'WshShell.Run "{vbs_escaped}", 0, False\n'
        )
        return {
            "platform": "windows",
            "target_path": str(vbs),
            "content": script_content,
            "instructions": f"Installed at {vbs} — automatically detects and updates OKV USB/SSD drives on plug-in after login.",
        }
    if sys.platform == "darwin":
        agents_dir = Path.home() / "Library" / "LaunchAgents"
        label = "io.offlineknowledgevault.autosync"
        plist_path = agents_dir / f"{label}.plist"
        logs_dir = Path.home() / "Library" / "Logs"
        plist_obj = {
            "Label": label,
            "ProgramArguments": prog_args,
            "WorkingDirectory": str(root),
            "RunAtLoad": True,
            "KeepAlive": {"SuccessfulExit": False},
            "StandardOutPath": str(logs_dir / "okv-autosync.out.log"),
            "StandardErrorPath": str(logs_dir / "okv-autosync.err.log"),
        }
        content = plistlib.dumps(plist_obj, fmt=plistlib.FMT_XML, sort_keys=True).decode("utf-8")
        return {
            "platform": "macos",
            "target_path": str(plist_path),
            "content": content,
            "instructions": f"Run `launchctl bootstrap gui/$(id -u) \"{plist_path}\"` (or log out & back in) to enable plug-in auto-sync.",
        }
    unit_dir = Path.home() / ".config" / "systemd" / "user"
    unit_path = unit_dir / "okv-watch.service"
    content = (
        "[Unit]\n"
        "Description=Offline Knowledge Vault USB Drive Auto-Sync Watcher\n"
        "After=network-online.target\n\n"
        "[Service]\n"
        f"WorkingDirectory={str(root)}\n"
        f"ExecStart={cmd_raw}\n"
        "Restart=on-failure\n"
        "RestartSec=10\n\n"
        "[Install]\n"
        "WantedBy=default.target\n"
    )
    return {
        "platform": "linux",
        "target_path": str(unit_path),
        "content": content,
        "instructions": "Run `systemctl --user daemon-reload && systemctl --user enable --now okv-watch.service`.",
    }
