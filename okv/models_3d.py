"""Zero-dependency 3D model collection sync engine with strict drive-capacity & headroom gating.

Supports native resumable offline sync for cataloged 3D asset collections:
  - `polyhaven`: Poly Haven CC0 3D Models (522+ studio glTF + PBR texture bundles with MD5 verification)
  - `smithsonian_3d`: Smithsonian Open Access 3D Digitization (2,360+ CC0 museum GLB scans via public S3 XML)
  - `objaverse_lvis`: AllenAI Objaverse Curated LVIS Subset (round-robin across 1,156 labeled CC GLB categories)

Every sync enforces the target drive's free space, 5% reserved headroom floor, optional per-drive
GB cap, and Windows MAX_PATH-safe filenames, while persisting resumable `.okv-3d-state.json` state
and an offline-searchable `index.json` inside each collection folder.
"""
from __future__ import annotations

import datetime as dt
import gzip
import hashlib
import json
import os
import re
import shutil
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any, Callable

from . import UA, find_root, human_bytes
from .catalog import get_ssl_context, load_catalog
from .downloader import file_hash, stream_download_resumable
from .drives import DEFAULT_HEADROOM_PCT, compute_drive_budget, inspect_vault_dir

STATE_3D_FILE = ".okv-3d-state.json"
INDEX_3D_FILE = "index.json"

POLYHAVEN_API_BASE = "https://api.polyhaven.com"
SMITHSONIAN_S3_BASE = "https://smithsonian-open-access.s3-us-west-2.amazonaws.com"
OBJAVERSE_HF_BASE = "https://huggingface.co/datasets/allenai/objaverse/resolve/main"


def _http_get_bytes(url: str, *, timeout: int = 30, max_bytes: int = 64 * 1024 * 1024) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    chunks: list[bytes] = []
    total = 0
    with urllib.request.urlopen(req, timeout=timeout, context=get_ssl_context()) as resp:
        while total < max_bytes:
            buf = resp.read(min(262144, max_bytes - total))
            if not buf:
                break
            chunks.append(buf)
            total += len(buf)
    return b"".join(chunks)


def _http_get_json(url: str, *, timeout: int = 30) -> Any:
    raw = _http_get_bytes(url, timeout=timeout)
    return json.loads(raw.decode("utf-8", "replace"))


def _safe_name(name: str, fallback: str, *, max_len: int = 110) -> str:
    clean = re.sub(r'[<>:"/\\|?*\x00-\x1f]+', "_", Path(name).name).strip(" .")
    if not clean or clean in (".", ".."):
        clean = fallback
    if len(clean) > max_len:
        p = Path(clean)
        ext = p.suffix if len(p.suffix) <= 12 else ""
        stem = p.stem if ext else clean
        digest = hashlib.sha1(name.encode("utf-8", "replace")).hexdigest()[:8]
        keep = max(16, max_len - len(ext) - len(digest) - 1)
        clean = f"{stem[:keep].rstrip(' ._')}_{digest}{ext}"
    return clean


def _safe_rel_path(rel: str) -> Path:
    parts = [p for p in re.split(r"[\\/]+", str(rel or "").strip()) if p and p not in (".", "..")]
    safe_parts = [_safe_name(p, "file", max_len=96) for p in parts]
    return Path(*safe_parts) if safe_parts else Path("asset.bin")


def _load_3d_state(col_dir: Path) -> dict[str, Any]:
    sf = col_dir / STATE_3D_FILE
    if not sf.exists():
        return {}
    try:
        data = json.loads(sf.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _save_3d_state(col_dir: Path, state: dict[str, Any]) -> None:
    col_dir.mkdir(parents=True, exist_ok=True)
    sf = col_dir / STATE_3D_FILE
    tmp = sf.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(state, indent=2, sort_keys=True), encoding="utf-8")
    os.replace(tmp, sf)


def _save_3d_index(col_dir: Path, provider: str, entry_id: str, state: dict[str, Any]) -> None:
    col_dir.mkdir(parents=True, exist_ok=True)
    items = []
    tot_bytes = 0
    for k, rec in sorted(state.items()):
        sz = int(rec.get("size_bytes") or 0)
        tot_bytes += sz
        items.append({"id": k, **rec})
    doc = {
        "entry_id": entry_id,
        "provider": provider,
        "updated_at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
        "count": len(items),
        "total_bytes": tot_bytes,
        "total_human": human_bytes(tot_bytes),
        "items": items,
    }
    idx_file = col_dir / INDEX_3D_FILE
    tmp = idx_file.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(doc, indent=2), encoding="utf-8")
    os.replace(tmp, idx_file)


def _collection_dir(vault_dir: Path, category: str, folder: str) -> Path:
    return Path(vault_dir).expanduser() / category / "3d-models" / folder


def _local_stats(col_dir: Path) -> tuple[int, int]:
    st = _load_3d_state(col_dir)
    count = 0
    total = 0
    for rec in st.values():
        main_rel = str(rec.get("file") or rec.get("main_file") or "")
        if main_rel and (col_dir / main_rel).is_file():
            count += 1
            total += int(rec.get("size_bytes") or 0)
    return count, total


def check_3d_drive_support(
    vault_dir: Path,
    *,
    requested_max_gb: float,
    min_free_gb: float = 2.0,
    already_used_bytes: int = 0,
    headroom_pct: float = DEFAULT_HEADROOM_PCT,
    max_allocation_gb: float | None = None,
    override_free_bytes: int | None = None,
    override_total_bytes: int | None = None,
    override_filesystem: str | None = None,
) -> dict[str, Any]:
    """Check whether `vault_dir` has enough capacity & headroom to store a 3D collection cleanly."""
    vp = Path(vault_dir).expanduser()
    info = inspect_vault_dir(vp) if vp.exists() else {}
    budget = compute_drive_budget(
        vp,
        manifest=info,
        headroom_pct=headroom_pct,
        max_allocation_gb=max_allocation_gb,
        override_free_bytes=override_free_bytes,
        override_total_bytes=override_total_bytes,
        override_filesystem=override_filesystem,
    )
    usable_bytes = int(budget["usable_free_bytes"])
    min_free_bytes = int(max(0.1, float(min_free_gb)) * (1024**3))
    req_bytes = int(max(0.1, float(requested_max_gb)) * (1024**3))
    remaining_needed = max(0, req_bytes - int(already_used_bytes))

    # Effective cap automatically adapts if drive has >= min_free_gb usable space (never violating 5% headroom)
    usable_with_existing = usable_bytes + int(already_used_bytes)
    effective_cap_bytes = min(req_bytes, usable_with_existing)
    if already_used_bytes > 0 and remaining_needed == 0:
        supported = True
        reason = f"Already synced to cap ({human_bytes(already_used_bytes)} on disk)"
    elif usable_bytes < min_free_bytes and already_used_bytes == 0:
        supported = False
        reason = (
            f"Needs at least {min_free_gb:.1f} GiB usable space above {int(budget['headroom_pct']*100)}% headroom "
            f"(drive has {human_bytes(usable_bytes)} usable of {human_bytes(budget['free_bytes'])} free)"
        )
    elif usable_bytes <= 128 * 1024 * 1024 and remaining_needed > 0:
        supported = False
        reason = f"Drive is at its {int(budget['headroom_pct']*100)}% safety headroom limit ({human_bytes(usable_bytes)} usable)"
    else:
        supported = True
        if effective_cap_bytes < req_bytes:
            reason = (
                f"Supported (auto-capped to {human_bytes(effective_cap_bytes)} to preserve "
                f"{int(budget['headroom_pct']*100)}% drive headroom)"
            )
        else:
            reason = f"Full collection supported ({human_bytes(usable_bytes)} usable free)"

    return {
        "supported": supported,
        "reason": reason,
        "requested_max_gb": round(float(requested_max_gb), 2),
        "effective_max_gb": round(effective_cap_bytes / (1024**3), 2),
        "effective_cap_bytes": effective_cap_bytes,
        "min_free_gb": round(float(min_free_gb), 2),
        "usable_free_bytes": usable_bytes,
        "usable_free_human": human_bytes(usable_bytes),
        "free_bytes": int(budget["free_bytes"]),
        "total_bytes": int(budget["total_bytes"]),
        "reserved_headroom_bytes": int(budget["reserved_headroom_bytes"]),
        "headroom_pct": float(budget["headroom_pct"]),
        "filesystem": budget["filesystem"],
    }


def list_3d_collections(
    catalog_file: Path | None = None,
    vault_dir: Path | None = None,
    *,
    headroom_pct: float = DEFAULT_HEADROOM_PCT,
    override_free_bytes: int | None = None,
    override_total_bytes: int | None = None,
    override_filesystem: str | None = None,
) -> list[dict[str, Any]]:
    """Return all cataloged syncable 3D model collections with live local status & drive-support checks."""
    cf = catalog_file or (find_root() / "catalog.yaml")
    entries = load_catalog(cf)
    out: list[dict[str, Any]] = []
    for e in entries:
        cfg = e.get("sync_3d")
        if not isinstance(cfg, dict) or not cfg.get("provider"):
            continue
        provider = str(cfg["provider"]).strip()
        folder = str(cfg.get("folder") or provider).strip()
        cat = str(e.get("category") or "software")
        max_gb = float(cfg.get("max_gb") or e.get("size_gb") or 20.0)
        min_free_gb = float(cfg.get("min_free_gb") or min(max_gb, 3.0))
        default_max_items = int(cfg.get("default_max_items") or 500)
        resolution = str(cfg.get("resolution") or "2k")
        quality = str(cfg.get("quality") or "high")

        local_items = 0
        local_bytes = 0
        col_dir: Path | None = None
        support: dict[str, Any] | None = None
        if vault_dir:
            col_dir = _collection_dir(Path(vault_dir), cat, folder)
            local_items, local_bytes = _local_stats(col_dir)
            support = check_3d_drive_support(
                Path(vault_dir),
                requested_max_gb=max_gb,
                min_free_gb=min_free_gb,
                already_used_bytes=local_bytes,
                headroom_pct=headroom_pct,
                override_free_bytes=override_free_bytes,
                override_total_bytes=override_total_bytes,
                override_filesystem=override_filesystem,
            )

        out.append({
            "id": e["id"],
            "name": e["name"],
            "category": cat,
            "provider": provider,
            "folder": folder,
            "url": e.get("url") or "",
            "license": e.get("license") or "",
            "default_max_gb": max_gb,
            "min_free_gb": min_free_gb,
            "default_max_items": default_max_items,
            "resolution": resolution,
            "quality": quality,
            "tiers": list(e.get("tiers") or []),
            "local_dir": str(col_dir) if col_dir else None,
            "local_items": local_items,
            "local_bytes": local_bytes,
            "local_human": human_bytes(local_bytes),
            "drive_supports": support["supported"] if support else None,
            "effective_max_gb": support["effective_max_gb"] if support else max_gb,
            "fit_reason": support["reason"] if support else None,
        })
    return out


# ── Provider 1: Poly Haven CC0 3D Models ─────────────────────────────────────

def _polyhaven_pick_bundle(files_doc: dict[str, Any], preferred_res: str = "2k") -> tuple[str, list[tuple[str, str, int, str | None]]] | None:
    """Return `(resolution, [(rel_path, url, size, md5), ...])` for a Poly Haven glTF 3D model."""
    gltf_map = files_doc.get("gltf")
    if not isinstance(gltf_map, dict):
        return None
    res_order = [preferred_res, "2k", "1k", "4k"]
    chosen_res = next((r for r in res_order if isinstance(gltf_map.get(r), dict)), None)
    if not chosen_res:
        chosen_res = next((k for k, v in gltf_map.items() if isinstance(v, dict)), None)
    if not chosen_res:
        return None
    inner = gltf_map[chosen_res].get("gltf") if isinstance(gltf_map[chosen_res], dict) else None
    if not isinstance(inner, dict) or not inner.get("url"):
        return None

    main_url = str(inner["url"])
    main_name = _safe_name(Path(urllib.parse.urlparse(main_url).path).name, "model.gltf")
    bundle: list[tuple[str, str, int, str | None]] = [
        (main_name, main_url, int(inner.get("size") or 0), str(inner.get("md5") or "").lower() or None)
    ]
    inc = inner.get("include") or {}
    if isinstance(inc, dict):
        for rel_k, meta in sorted(inc.items()):
            if isinstance(meta, dict) and meta.get("url"):
                bundle.append((
                    str(rel_k),
                    str(meta["url"]),
                    int(meta.get("size") or 0),
                    str(meta.get("md5") or "").lower() or None,
                ))
    return chosen_res, bundle


def _sync_polyhaven(
    spec: dict[str, Any],
    col_dir: Path,
    *,
    budget_bytes: int,
    min_free_floor: int,
    max_items: int,
    dry_run: bool,
    verify: bool,
    on_log: Callable[[str], None],
) -> dict[str, Any]:
    state = _load_3d_state(col_dir)
    used_bytes = sum(
        int(rec.get("size_bytes") or 0)
        for rec in state.values()
        if rec.get("main_file") and (col_dir / str(rec["main_file"])).is_file()
    )
    pref_res = str(spec.get("resolution") or "2k")
    on_log(f"[polyhaven] fetching CC0 3D models catalog (res={pref_res}, cap={human_bytes(budget_bytes)}, used={human_bytes(used_bytes)})")
    catalog_doc = _http_get_json(f"{POLYHAVEN_API_BASE}/assets?t=models", timeout=30)
    if not isinstance(catalog_doc, dict):
        raise RuntimeError("Unexpected Poly Haven catalog response")

    # Sort by download_count descending so most useful tools/props/structures sync first
    ordered_assets = sorted(
        catalog_doc.items(),
        key=lambda kv: (-int((kv[1] or {}).get("download_count") or 0), kv[0]),
    )[:max_items]

    downloaded = skipped = failed = 0
    planned_bytes = 0
    items_out: list[dict[str, Any]] = []

    for aid, ameta in ordered_assets:
        ameta = ameta if isinstance(ameta, dict) else {}
        existing = state.get(aid)
        if existing and existing.get("main_file") and (col_dir / str(existing["main_file"])).is_file():
            skipped += 1
            items_out.append({"id": aid, "status": "already_on_disk", "file": existing["main_file"]})
            continue

        if used_bytes + planned_bytes >= budget_bytes:
            on_log(f"[budget] reached {human_bytes(budget_bytes)} cap for Poly Haven")
            break

        try:
            fdoc = _http_get_json(f"{POLYHAVEN_API_BASE}/files/{urllib.parse.quote(aid)}", timeout=25)
            picked = _polyhaven_pick_bundle(fdoc, preferred_res=pref_res)
        except Exception as ex:
            failed += 1
            on_log(f"[error] {aid} metadata failed: {ex}")
            items_out.append({"id": aid, "status": "error", "error": str(ex)[:140]})
            continue

        if not picked:
            skipped += 1
            items_out.append({"id": aid, "status": "no_gltf"})
            continue

        res_used, bundle = picked
        bundle_sz = sum(sz for _, _, sz, _ in bundle)
        if used_bytes + planned_bytes + bundle_sz > budget_bytes:
            on_log(f"[budget] skipping {aid} ({human_bytes(bundle_sz)}) — exceeds remaining cap")
            continue

        probe = col_dir if col_dir.exists() else col_dir.parent
        while not probe.exists() and probe.parent != probe:
            probe = probe.parent
        free_now = shutil.disk_usage(probe).free
        if free_now - bundle_sz < min_free_floor:
            on_log(f"[headroom] stopping Poly Haven sync to preserve drive headroom ({human_bytes(free_now)} free)")
            break

        if dry_run:
            planned_bytes += bundle_sz
            items_out.append({"id": aid, "status": "planned", "size_bytes": bundle_sz, "resolution": res_used, "files": len(bundle)})
            on_log(f"[dry-run] {aid} ({res_used}, {len(bundle)} files, {human_bytes(bundle_sz)})")
            continue

        asset_folder = _safe_name(aid, "asset", max_len=64)
        asset_dir = col_dir / asset_folder
        on_log(f"[get] {aid} ({res_used}, {len(bundle)} files, {human_bytes(bundle_sz)})")
        saved_files: list[str] = []
        actual_bundle_bytes = 0
        ok_bundle = True
        err_msg = ""

        for rel_str, dl_url, exp_sz, want_md5 in bundle:
            rel_p = _safe_rel_path(rel_str)
            out_path = asset_dir / rel_p
            try:
                sz_got = stream_download_resumable(
                    dl_url,
                    out_path,
                    expected_size=exp_sz or None,
                    min_speed_bps=0,
                    retries=4,
                )
                if verify and want_md5:
                    got_md5 = file_hash(out_path, "md5")
                    if got_md5 != want_md5:
                        out_path.unlink(missing_ok=True)
                        raise ValueError(f"MD5 mismatch on {rel_str} ({got_md5[:10]} != {want_md5[:10]})")
                saved_files.append((Path(asset_folder) / rel_p).as_posix())
                actual_bundle_bytes += sz_got
            except Exception as ex:
                ok_bundle = False
                err_msg = str(ex)[:160]
                on_log(f"[error] {aid}/{rel_str}: {err_msg}")
                break

        if not ok_bundle or not saved_files:
            failed += 1
            items_out.append({"id": aid, "status": "error", "error": err_msg or "incomplete bundle"})
            continue

        state[aid] = {
            "name": str(ameta.get("name") or aid),
            "categories": list(ameta.get("categories") or []),
            "tags": list(ameta.get("tags") or [])[:12],
            "download_count": int(ameta.get("download_count") or 0),
            "resolution": res_used,
            "main_file": saved_files[0],
            "file": saved_files[0],
            "files": saved_files,
            "size_bytes": actual_bundle_bytes,
            "verify": "ok" if verify else "skipped",
            "downloaded": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
        }
        _save_3d_state(col_dir, state)
        used_bytes += actual_bundle_bytes
        downloaded += 1
        items_out.append({"id": aid, "status": "done", "file": saved_files[0], "size_bytes": actual_bundle_bytes})

    if not dry_run:
        _save_3d_index(col_dir, "polyhaven", spec["id"], state)
    return {
        "downloaded": downloaded,
        "skipped": skipped,
        "failed": failed,
        "total_bytes": used_bytes + (planned_bytes if dry_run else 0),
        "items": items_out,
    }


# ── Provider 2: Smithsonian Open Access 3D Digitization (Public S3 XML) ──────

def _s3_list_xml(prefix: str, *, delimiter: str = "", max_keys: int = 1000, token: str | None = None, base_url: str | None = None) -> tuple[list[str], list[dict[str, Any]], str | None]:
    qs: dict[str, str] = {"list-type": "2", "prefix": prefix, "max-keys": str(max_keys)}
    if delimiter:
        qs["delimiter"] = delimiter
    if token:
        qs["continuation-token"] = token
    eff_base = (base_url or SMITHSONIAN_S3_BASE).rstrip("/")
    raw = _http_get_bytes(f"{eff_base}/?{urllib.parse.urlencode(qs)}", timeout=30)
    root = ET.fromstring(raw.decode("utf-8", "replace"))
    ns = ""
    if root.tag.startswith("{"):
        ns = root.tag.split("}", 1)[0] + "}"

    prefixes: list[str] = []
    for cp in root.findall(f"{ns}CommonPrefixes"):
        p_el = cp.find(f"{ns}Prefix")
        if p_el is not None and p_el.text and p_el.text != prefix:
            prefixes.append(p_el.text)

    objs: list[dict[str, Any]] = []
    for c in root.findall(f"{ns}Contents"):
        k_el = c.find(f"{ns}Key")
        s_el = c.find(f"{ns}Size")
        e_el = c.find(f"{ns}ETag")
        if k_el is not None and k_el.text:
            etag = (e_el.text or "").strip().strip('"') if e_el is not None else ""
            objs.append({
                "key": k_el.text,
                "size": int(s_el.text or 0) if s_el is not None else 0,
                "etag": etag,
            })

    nt_el = root.find(f"{ns}NextContinuationToken")
    next_tok = nt_el.text.strip() if (nt_el is not None and nt_el.text) else None
    return prefixes, objs, next_tok


def _pick_smithsonian_glb(objs: list[dict[str, Any]], quality: str = "high") -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
    """Select the cleanest self-contained GLB (preferring non-Draco high/medium) and optional JSON metadata."""
    glbs = [o for o in objs if o["key"].lower().endswith(".glb") and o["size"] > 0]
    if not glbs:
        return None, None

    def _rank(o: dict[str, Any]) -> tuple[int, int]:
        low = o["key"].lower()
        is_nondraco = "nondraco" in low
        is_high = "-high" in low or "4096" in low
        is_med = "-medium" in low or "2048" in low
        if quality == "medium":
            if is_med and is_nondraco:
                r = 0
            elif is_med:
                r = 1
            elif is_high and is_nondraco:
                r = 2
            elif is_nondraco:
                r = 3
            else:
                r = 4
        else:
            if is_high and is_nondraco:
                r = 0
            elif is_med and is_nondraco:
                r = 1
            elif is_high:
                r = 2
            elif is_nondraco:
                r = 3
            else:
                r = 4
        return (r, o["size"])

    glbs.sort(key=_rank)
    best_glb = glbs[0]
    meta_jsons = [
        o for o in objs
        if o["key"].lower().endswith(".json") and 0 < o["size"] <= 512 * 1024
    ]
    meta_jsons.sort(key=lambda o: (0 if "document" in o["key"].lower() or "meta" in o["key"].lower() else 1, o["size"]))
    return best_glb, (meta_jsons[0] if meta_jsons else None)


def _sync_smithsonian_3d(
    spec: dict[str, Any],
    col_dir: Path,
    *,
    budget_bytes: int,
    min_free_floor: int,
    max_items: int,
    dry_run: bool,
    verify: bool,
    on_log: Callable[[str], None],
) -> dict[str, Any]:
    state = _load_3d_state(col_dir)
    used_bytes = sum(
        int(rec.get("size_bytes") or 0)
        for rec in state.values()
        if rec.get("file") and (col_dir / str(rec["file"])).is_file()
    )
    quality = str(spec.get("quality") or "high")
    on_log(f"[smithsonian-3d] listing public S3 3d/ artifacts (quality={quality}, cap={human_bytes(budget_bytes)}, used={human_bytes(used_bytes)})")

    folders: list[str] = []
    token: str | None = None
    while len(folders) < max_items:
        pfxs, _, token = _s3_list_xml("3d/", delimiter="/", token=token)
        folders.extend(pfxs)
        if not token:
            break
    folders = folders[:max_items]
    on_log(f"[smithsonian-3d] discovered {len(folders)} artifact folder(s)")

    downloaded = skipped = failed = 0
    planned_bytes = 0
    items_out: list[dict[str, Any]] = []

    for folder in folders:
        uuid_key = folder.rstrip("/").split("/")[-1]
        existing = state.get(uuid_key)
        if existing and existing.get("file") and (col_dir / str(existing["file"])).is_file():
            skipped += 1
            items_out.append({"id": uuid_key, "status": "already_on_disk", "file": existing["file"]})
            continue

        if used_bytes + planned_bytes >= budget_bytes:
            on_log(f"[budget] reached {human_bytes(budget_bytes)} cap for Smithsonian 3D")
            break

        try:
            _, objs, _ = _s3_list_xml(folder, max_keys=200)
        except Exception as ex:
            failed += 1
            on_log(f"[error] {uuid_key} S3 listing failed: {ex}")
            items_out.append({"id": uuid_key, "status": "error", "error": str(ex)[:140]})
            continue

        best_glb, meta_json = _pick_smithsonian_glb(objs, quality=quality)
        if not best_glb:
            skipped += 1
            items_out.append({"id": uuid_key, "status": "no_glb"})
            continue

        need_sz = int(best_glb["size"]) + (int(meta_json["size"]) if meta_json else 0)
        if need_sz > 2 * 1024**3 or used_bytes + planned_bytes + need_sz > budget_bytes:
            continue

        probe = col_dir if col_dir.exists() else col_dir.parent
        while not probe.exists() and probe.parent != probe:
            probe = probe.parent
        free_now = shutil.disk_usage(probe).free
        if free_now - need_sz < min_free_floor:
            on_log(f"[headroom] stopping Smithsonian 3D sync to preserve drive headroom ({human_bytes(free_now)} free)")
            break

        raw_fname = best_glb["key"].split("/")[-1]
        safe_glb = _safe_name(f"{uuid_key[:8]}__{raw_fname}", f"{uuid_key}.glb", max_len=110)

        if dry_run:
            planned_bytes += need_sz
            items_out.append({"id": uuid_key, "status": "planned", "file": safe_glb, "size_bytes": need_sz})
            on_log(f"[dry-run] {uuid_key[:8]} -> {safe_glb} ({human_bytes(need_sz)})")
            continue

        dl_url = f"{SMITHSONIAN_S3_BASE}/{urllib.parse.quote(best_glb['key'], safe='/')}"
        out_path = col_dir / safe_glb
        on_log(f"[get] {safe_glb} ({human_bytes(best_glb['size'])})")
        try:
            actual_sz = stream_download_resumable(
                dl_url,
                out_path,
                expected_size=best_glb["size"] or None,
                min_speed_bps=0,
                retries=4,
            )
            verify_status = "recorded"
            etag = str(best_glb.get("etag") or "").lower()
            if verify and re.fullmatch(r"[0-9a-f]{32}", etag):
                got_md5 = file_hash(out_path, "md5")
                if got_md5 != etag:
                    out_path.unlink(missing_ok=True)
                    raise ValueError(f"S3 ETag MD5 mismatch ({got_md5[:10]} != {etag[:10]})")
                verify_status = "ok"

            meta_rel: str | None = None
            if meta_json:
                m_safe = _safe_name(f"{uuid_key[:8]}__meta.json", f"{uuid_key}.json", max_len=96)
                m_out = col_dir / "_meta" / m_safe
                try:
                    m_url = f"{SMITHSONIAN_S3_BASE}/{urllib.parse.quote(meta_json['key'], safe='/')}"
                    m_bytes = _http_get_bytes(m_url, timeout=20, max_bytes=1024 * 1024)
                    m_out.parent.mkdir(parents=True, exist_ok=True)
                    m_out.write_bytes(m_bytes)
                    meta_rel = f"_meta/{m_safe}"
                    actual_sz += len(m_bytes)
                except Exception:
                    pass

            state[uuid_key] = {
                "title_hint": raw_fname.rsplit(".", 1)[0],
                "file": safe_glb,
                "meta_file": meta_rel,
                "s3_key": best_glb["key"],
                "size_bytes": actual_sz,
                "etag": etag,
                "verify": verify_status,
                "downloaded": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
            }
            _save_3d_state(col_dir, state)
            used_bytes += actual_sz
            downloaded += 1
            items_out.append({"id": uuid_key, "status": "done", "file": safe_glb, "size_bytes": actual_sz})
        except Exception as ex:
            failed += 1
            on_log(f"[error] {uuid_key}: {ex}")
            items_out.append({"id": uuid_key, "status": "error", "error": str(ex)[:140]})

    if not dry_run:
        _save_3d_index(col_dir, "smithsonian_3d", spec["id"], state)
    return {
        "downloaded": downloaded,
        "skipped": skipped,
        "failed": failed,
        "total_bytes": used_bytes + (planned_bytes if dry_run else 0),
        "items": items_out,
    }


# ── Provider 3: AllenAI Objaverse Curated LVIS Subset (Hugging Face GLB) ─────

def _interleave_lvis_uids(lvis_map: dict[str, list[str]], object_paths: dict[str, str], *, max_items: int) -> list[tuple[str, str, str]]:
    """Round-robin across all LVIS categories so a capped subset maximizes category diversity."""
    cats = sorted(lvis_map.keys())
    cursors = {c: 0 for c in cats}
    seen: set[str] = set()
    picked: list[tuple[str, str, str]] = []
    active = True
    while active and len(picked) < max_items:
        active = False
        for c in cats:
            lst = lvis_map.get(c) or []
            idx = cursors[c]
            while idx < len(lst):
                uid = str(lst[idx])
                idx += 1
                if uid in seen:
                    continue
                rel_path = object_paths.get(uid)
                if not rel_path:
                    continue
                seen.add(uid)
                picked.append((uid, c, str(rel_path)))
                active = True
                break
            cursors[c] = idx
            if len(picked) >= max_items:
                break
    return picked


def _load_or_fetch_gz_json(url: str, cache_path: Path, *, dry_run: bool, on_log: Callable[[str], None]) -> dict[str, Any]:
    if cache_path.is_file() and cache_path.stat().st_size > 100:
        return json.loads(gzip.decompress(cache_path.read_bytes()).decode("utf-8", "replace"))
    on_log(f"[objaverse] downloading index {cache_path.name}...")
    raw = _http_get_bytes(url, timeout=60, max_bytes=64 * 1024 * 1024)
    if not dry_run:
        cache_path.parent.mkdir(parents=True, exist_ok=True)
        cache_path.write_bytes(raw)
    return json.loads(gzip.decompress(raw).decode("utf-8", "replace"))


def _sync_objaverse_lvis(
    spec: dict[str, Any],
    col_dir: Path,
    *,
    budget_bytes: int,
    min_free_floor: int,
    max_items: int,
    dry_run: bool,
    verify: bool,
    on_log: Callable[[str], None],
) -> dict[str, Any]:
    state = _load_3d_state(col_dir)
    used_bytes = sum(
        int(rec.get("size_bytes") or 0)
        for rec in state.values()
        if rec.get("file") and (col_dir / str(rec["file"])).is_file()
    )
    on_log(f"[objaverse] loading LVIS category index (cap={human_bytes(budget_bytes)}, used={human_bytes(used_bytes)}, max_items={max_items})")
    meta_dir = col_dir / "_meta"
    lvis_map = _load_or_fetch_gz_json(f"{OBJAVERSE_HF_BASE}/lvis-annotations.json.gz", meta_dir / "lvis-annotations.json.gz", dry_run=dry_run, on_log=on_log)
    obj_paths = _load_or_fetch_gz_json(f"{OBJAVERSE_HF_BASE}/object-paths.json.gz", meta_dir / "object-paths.json.gz", dry_run=dry_run, on_log=on_log)

    candidates = _interleave_lvis_uids(lvis_map, obj_paths, max_items=max_items)
    on_log(f"[objaverse] queued {len(candidates)} round-robin LVIS-labeled GLB objects across {len(lvis_map)} categories")

    downloaded = skipped = failed = 0
    planned_count = 0
    items_out: list[dict[str, Any]] = []

    for uid, category, rel_path in candidates:
        existing = state.get(uid)
        if existing and existing.get("file") and (col_dir / str(existing["file"])).is_file():
            skipped += 1
            items_out.append({"id": uid, "category": category, "status": "already_on_disk", "file": existing["file"]})
            continue

        if used_bytes >= budget_bytes:
            on_log(f"[budget] reached {human_bytes(budget_bytes)} cap for Objaverse LVIS")
            break

        probe = col_dir if col_dir.exists() else col_dir.parent
        while not probe.exists() and probe.parent != probe:
            probe = probe.parent
        free_now = shutil.disk_usage(probe).free
        if free_now < min_free_floor + 64 * 1024 * 1024:
            on_log(f"[headroom] stopping Objaverse sync to preserve drive headroom ({human_bytes(free_now)} free)")
            break

        cat_dir = _safe_name(category, "misc", max_len=48)
        fname = _safe_name(f"{uid}.glb", f"{uid[:16]}.glb", max_len=64)
        rel_out = f"{cat_dir}/{fname}"
        dl_url = f"{OBJAVERSE_HF_BASE}/{urllib.parse.quote(rel_path, safe='/')}?download=true"

        if dry_run:
            planned_count += 1
            items_out.append({"id": uid, "category": category, "status": "planned", "file": rel_out, "hf_path": rel_path})
            if planned_count <= 15:
                on_log(f"[dry-run] {category}/{fname} <- {rel_path}")
            continue

        out_path = col_dir / cat_dir / fname
        try:
            actual_sz = stream_download_resumable(
                dl_url,
                out_path,
                min_speed_bps=0,
                retries=4,
            )
            # Reject corrupt or non-GLB zero-byte responses
            if actual_sz < 16:
                out_path.unlink(missing_ok=True)
                raise ValueError(f"Empty/invalid GLB ({actual_sz} bytes)")
            sha = file_hash(out_path, "sha256") if verify else None
            state[uid] = {
                "category": category,
                "file": rel_out,
                "hf_path": rel_path,
                "size_bytes": actual_sz,
                "sha256": sha,
                "verify": "recorded" if verify else "skipped",
                "downloaded": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
            }
            used_bytes += actual_sz
            downloaded += 1
            if downloaded % 10 == 0 or downloaded <= 5:
                _save_3d_state(col_dir, state)
                on_log(f"[ok] {downloaded} synced ({human_bytes(used_bytes)} / {human_bytes(budget_bytes)}) — latest: {rel_out} ({human_bytes(actual_sz)})")
            items_out.append({"id": uid, "category": category, "status": "done", "file": rel_out, "size_bytes": actual_sz})
        except Exception as ex:
            failed += 1
            on_log(f"[error] {category}/{uid}: {ex}")
            items_out.append({"id": uid, "category": category, "status": "error", "error": str(ex)[:140]})

    if not dry_run:
        _save_3d_state(col_dir, state)
        _save_3d_index(col_dir, "objaverse_lvis", spec["id"], state)
    return {
        "downloaded": downloaded,
        "skipped": skipped,
        "failed": failed,
        "total_bytes": used_bytes,
        "items": items_out,
    }


def sync_3d_collection(
    collection_or_id: str,
    vault_dir: Path,
    *,
    catalog_file: Path | None = None,
    max_gb: float | None = None,
    max_items: int | None = None,
    dry_run: bool = False,
    verify: bool = True,
    headroom_pct: float = DEFAULT_HEADROOM_PCT,
    on_log: Callable[[str], None] | None = None,
) -> dict[str, Any]:
    """Sync a cataloged 3D collection into `vault_dir` ONLY if the drive has capacity & headroom."""
    def _log(msg: str) -> None:
        if on_log:
            on_log(msg)

    vp = Path(vault_dir).expanduser()
    cols = list_3d_collections(catalog_file=catalog_file, vault_dir=vp, headroom_pct=headroom_pct)
    spec = next((c for c in cols if c["id"] == collection_or_id or c["provider"] == collection_or_id), None)
    if not spec:
        return {"ok": False, "error": f"Unknown 3D collection: {collection_or_id}"}

    requested_gb = float(max_gb if max_gb is not None else spec["default_max_gb"])
    item_limit = int(max_items if max_items is not None else spec["default_max_items"])
    col_dir = _collection_dir(vp, spec["category"], spec["folder"])
    _, already_bytes = _local_stats(col_dir)

    support = check_3d_drive_support(
        vp,
        requested_max_gb=requested_gb,
        min_free_gb=float(spec["min_free_gb"]),
        already_used_bytes=already_bytes,
        headroom_pct=headroom_pct,
    )
    if not support["supported"]:
        _log(f"[skip] {spec['id']}: {support['reason']}")
        return {
            "ok": False,
            "skipped_capacity": True,
            "id": spec["id"],
            "provider": spec["provider"],
            "dest_dir": str(col_dir),
            "reason": support["reason"],
            "support": support,
            "downloaded": 0,
            "skipped": 0,
            "failed": 0,
            "total_bytes": already_bytes,
            "total_human": human_bytes(already_bytes),
            "items": [],
        }

    budget_bytes = int(support["effective_cap_bytes"])
    min_free_floor = int(support["reserved_headroom_bytes"])
    provider = spec["provider"]

    if provider == "polyhaven":
        res = _sync_polyhaven(
            spec, col_dir,
            budget_bytes=budget_bytes, min_free_floor=min_free_floor,
            max_items=item_limit, dry_run=dry_run, verify=verify, on_log=_log,
        )
    elif provider == "smithsonian_3d":
        res = _sync_smithsonian_3d(
            spec, col_dir,
            budget_bytes=budget_bytes, min_free_floor=min_free_floor,
            max_items=item_limit, dry_run=dry_run, verify=verify, on_log=_log,
        )
    elif provider == "objaverse_lvis":
        res = _sync_objaverse_lvis(
            spec, col_dir,
            budget_bytes=budget_bytes, min_free_floor=min_free_floor,
            max_items=item_limit, dry_run=dry_run, verify=verify, on_log=_log,
        )
    else:
        return {"ok": False, "error": f"Unsupported 3D provider: {provider}"}

    if not dry_run and int(res.get("downloaded") or 0) > 0:
        try:
            from .vector_db import maybe_auto_reindex_vectors
            maybe_auto_reindex_vectors(vp, catalog_file=catalog_file, on_log=_log)
        except Exception:
            pass

    return {
        "ok": True,
        "id": spec["id"],
        "provider": provider,
        "dest_dir": str(col_dir),
        "support": support,
        "dry_run": dry_run,
        "downloaded": res["downloaded"],
        "skipped": res["skipped"],
        "failed": res["failed"],
        "total_bytes": res["total_bytes"],
        "total_human": human_bytes(res["total_bytes"]),
        "items": res["items"],
    }
