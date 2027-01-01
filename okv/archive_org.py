"""Zero-dependency Internet Archive (archive.org) public-domain subset sync engine.

Strictly filters out borrow-only / access-restricted / DRM items (`inlibrary`, `printdisabled`,
`access-restricted-item:true`, `private:true`, `_encrypted`, `.acsm`, `.lcp`), prioritizes the most
downloaded open PDF/EPUB/TXT files per collection, enforces per-collection GB caps and drive
headroom, verifies MD5/SHA-256 hashes, and persists resumable per-collection state.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import os
import re
import shutil
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Callable

from . import UA, find_root, human_bytes
from .catalog import get_ssl_context, load_catalog
from .downloader import file_hash, stream_download_resumable

IA_STATE_FILE = ".okv-ia-state.json"

# File formats & name patterns to skip (encrypted/DRM/raw scan dumps/metadata sidecars)
_SKIP_NAME_PATTERNS = (
    "_encrypted",
    "_meta.xml",
    "_files.xml",
    "_meta.sqlite",
    "_marc.xml",
    "_scandata.xml",
    "_djvu.xml",
    "_abbyy.gz",
    "_hocr.html",
    "_jp2.zip",
    "_raw_jp2.zip",
    "_orig_jp2.tar",
    "_bw.pdf",
    "__ia_thumb",
    ".acsm",
    ".lcp",
    ".torrent",
)

_FORMAT_EXT_MAP: dict[str, tuple[str, ...]] = {
    "pdf": (".pdf",),
    "epub": (".epub",),
    "txt": (".txt", ".md"),
    "djvu": (".djvu",),
    "zip": (".zip",),
}


def _ia_get_json(url: str, *, timeout: int = 25) -> dict[str, Any]:
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout, context=get_ssl_context()) as resp:
        return json.loads(resp.read().decode("utf-8", "replace"))


def _safe_filename(name: str, fallback: str, *, max_len: int = 120) -> str:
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


def _load_ia_state(col_dir: Path) -> dict[str, Any]:
    sf = col_dir / IA_STATE_FILE
    if not sf.exists():
        return {}
    try:
        data = json.loads(sf.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _save_ia_state(col_dir: Path, state: dict[str, Any]) -> None:
    col_dir.mkdir(parents=True, exist_ok=True)
    sf = col_dir / IA_STATE_FILE
    tmp = sf.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(state, indent=2, sort_keys=True), encoding="utf-8")
    os.replace(tmp, sf)


def list_archive_collections(
    catalog_file: Path | None = None,
    vault_dir: Path | None = None,
) -> list[dict[str, Any]]:
    """Return all catalogued Internet Archive public-domain subset collections with local vault status."""
    cf = catalog_file or (find_root() / "catalog.yaml")
    entries = load_catalog(cf)
    out: list[dict[str, Any]] = []
    for e in entries:
        ia = e.get("archive_org")
        if not isinstance(ia, dict) or not ia.get("collection"):
            continue
        col = str(ia["collection"]).strip()
        cat = str(e.get("category") or "books")
        max_gb = float(ia.get("max_gb") or e.get("size_gb") or 20.0)
        pref = list(ia.get("preferred_formats") or ["pdf", "epub", "txt"])
        local_items = 0
        local_bytes = 0
        col_dir: Path | None = None
        if vault_dir:
            col_dir = Path(vault_dir).expanduser() / cat / "archive-org" / col
            st = _load_ia_state(col_dir)
            for rec in st.values():
                rel = str(rec.get("file") or "")
                if rel and (col_dir / rel).is_file():
                    local_items += 1
                    local_bytes += int(rec.get("size_bytes") or 0)
        out.append({
            "id": e["id"],
            "name": e["name"],
            "category": cat,
            "collection": col,
            "url": e.get("url") or f"https://archive.org/details/{col}",
            "default_max_gb": max_gb,
            "preferred_formats": pref,
            "skip_borrow_only": bool(ia.get("skip_borrow_only", True)),
            "tiers": list(e.get("tiers") or []),
            "local_dir": str(col_dir) if col_dir else None,
            "local_items": local_items,
            "local_bytes": local_bytes,
            "local_human": human_bytes(local_bytes),
        })
    return out


def query_open_items(
    collection: str,
    *,
    max_items: int = 120,
    page: int = 1,
    timeout: int = 25,
) -> list[dict[str, Any]]:
    """Query Internet Archive for open-access/public-domain items in `collection` (excludes borrow-only DRM)."""
    q = (
        f"collection:{collection} "
        "AND NOT collection:inlibrary "
        "AND NOT collection:printdisabled "
        "AND NOT access-restricted-item:true"
    )
    params = urllib.parse.urlencode({
        "q": q,
        "fl[]": ["identifier", "title", "mediatype", "publicdate", "downloads", "item_size"],
        "sort[]": "downloads desc",
        "rows": str(max(1, min(500, int(max_items)))),
        "page": str(max(1, int(page))),
        "output": "json",
    }, doseq=True)
    url = f"https://archive.org/advancedsearch.php?{params}"
    data = _ia_get_json(url, timeout=timeout)
    docs = (data.get("response") or {}).get("docs") or []
    return [d for d in docs if isinstance(d, dict) and d.get("identifier")]


def pick_open_file(
    identifier: str,
    *,
    preferred_formats: tuple[str, ...] | list[str] = ("pdf", "epub", "txt"),
    max_single_file_bytes: int = 2 * 1024**3,
    timeout: int = 25,
) -> dict[str, Any] | None:
    """Select the cleanest unrestricted downloadable file (PDF/EPUB/TXT) for an Internet Archive item."""
    url = f"https://archive.org/metadata/{urllib.parse.quote(identifier)}/files"
    data = _ia_get_json(url, timeout=timeout)
    files = data.get("result") or []
    if not isinstance(files, list):
        return None

    candidates: list[tuple[int, int, int, dict[str, Any]]] = []
    pref_order = [str(p).lower().strip(".") for p in preferred_formats]

    for f in files:
        if not isinstance(f, dict):
            continue
        if str(f.get("private") or "").lower() == "true":
            continue
        name = str(f.get("name") or "")
        low = name.lower()
        if not name or "/" in name and low.startswith("__"):
            continue
        if any(pat in low for pat in _SKIP_NAME_PATTERNS):
            continue
        try:
            sz = int(f.get("size") or 0)
        except (TypeError, ValueError):
            sz = 0
        if sz <= 0 or sz > max_single_file_bytes:
            continue
        matched_rank: int | None = None
        for idx, fmt_key in enumerate(pref_order):
            exts = _FORMAT_EXT_MAP.get(fmt_key, (f".{fmt_key}",))
            if any(low.endswith(ext) for ext in exts):
                matched_rank = idx
                break
        if matched_rank is None:
            continue
        # Prefer text-searchable PDFs/original derivatives over huge raw image scans
        fmt_label = str(f.get("format") or "").lower()
        source_rank = 0 if "text pdf" in fmt_label or f.get("source") == "original" else 1
        candidates.append((matched_rank, source_rank, sz, f))

    if not candidates:
        return None
    candidates.sort(key=lambda x: (x[0], x[1], x[2]))
    best = candidates[0][3]
    raw_name = str(best["name"])
    dl_url = f"https://archive.org/download/{urllib.parse.quote(identifier)}/{urllib.parse.quote(raw_name)}"
    return {
        "identifier": identifier,
        "name": raw_name,
        "safe_name": _safe_filename(f"{identifier}__{Path(raw_name).name}", f"{identifier}.pdf"),
        "size_bytes": int(best.get("size") or 0),
        "md5": str(best.get("md5") or "").lower() or None,
        "sha1": str(best.get("sha1") or "").lower() or None,
        "format": str(best.get("format") or ""),
        "url": dl_url,
    }


def sync_archive_collection(
    collection_or_id: str,
    vault_dir: Path,
    *,
    catalog_file: Path | None = None,
    max_gb: float | None = None,
    max_items: int = 120,
    dry_run: bool = False,
    verify: bool = True,
    headroom_pct: float = 0.05,
    on_log: Callable[[str], None] | None = None,
) -> dict[str, Any]:
    """Download a curated, open-access public-domain subset from an Internet Archive collection."""
    def _log(msg: str) -> None:
        if on_log:
            on_log(msg)

    cols = list_archive_collections(catalog_file=catalog_file, vault_dir=vault_dir)
    spec = next((c for c in cols if c["id"] == collection_or_id or c["collection"] == collection_or_id), None)
    if spec:
        col = spec["collection"]
        cat = spec["category"]
        budget_gb = float(max_gb if max_gb is not None else spec["default_max_gb"])
        pref_formats = tuple(spec["preferred_formats"])
        entry_id = spec["id"]
    else:
        col = collection_or_id
        cat = "books"
        budget_gb = float(max_gb if max_gb is not None else 10.0)
        pref_formats = ("pdf", "epub", "txt")
        entry_id = f"ia-{col}"

    vp = Path(vault_dir).expanduser()
    col_dir = vp / cat / "archive-org" / col
    if not dry_run:
        col_dir.mkdir(parents=True, exist_ok=True)

    state = _load_ia_state(col_dir)
    used_bytes = sum(
        int(rec.get("size_bytes") or 0)
        for rec in state.values()
        if rec.get("file") and (col_dir / str(rec["file"])).is_file()
    )
    budget_bytes = int(max(0.05, budget_gb) * (1024**3))

    probe = col_dir if col_dir.exists() else vp
    while not probe.exists() and probe.parent != probe:
        probe = probe.parent
    usage = shutil.disk_usage(probe)
    min_free_floor = int(usage.total * max(0.0, min(0.5, headroom_pct)))

    _log(f"[archive.org] querying open public-domain items in '{col}' (budget={budget_gb:.1f} GiB, used={human_bytes(used_bytes)})")
    docs = query_open_items(col, max_items=max_items)

    downloaded = 0
    skipped = 0
    failed = 0
    planned_bytes = 0
    results: list[dict[str, Any]] = []

    for doc in docs:
        ident = str(doc["identifier"])
        title = str(doc.get("title") or ident)
        existing = state.get(ident)
        if existing and existing.get("file") and (col_dir / str(existing["file"])).is_file():
            skipped += 1
            results.append({"identifier": ident, "title": title, "status": "already_on_disk", "file": existing["file"]})
            continue

        if used_bytes + planned_bytes >= budget_bytes:
            _log(f"[budget] reached {budget_gb:.1f} GiB subset cap for '{col}'")
            break

        try:
            picked = pick_open_file(ident, preferred_formats=pref_formats)
        except Exception as ex:
            failed += 1
            results.append({"identifier": ident, "title": title, "status": "error", "error": str(ex)[:160]})
            continue

        if not picked:
            skipped += 1
            results.append({"identifier": ident, "title": title, "status": "no_open_file"})
            continue

        sz = int(picked["size_bytes"])
        if used_bytes + planned_bytes + sz > budget_bytes:
            continue

        cur_free = shutil.disk_usage(probe).free
        if cur_free - sz < min_free_floor:
            _log(f"[space] stopping '{col}' to preserve {headroom_pct*100:.0f}% drive headroom")
            break

        out_file = col_dir / picked["safe_name"]
        if dry_run:
            planned_bytes += sz
            results.append({
                "identifier": ident,
                "title": title,
                "status": "planned",
                "file": picked["safe_name"],
                "size_bytes": sz,
                "size_human": human_bytes(sz),
                "url": picked["url"],
            })
            _log(f"[dry-run] {ident} -> {picked['safe_name']} ({human_bytes(sz)})")
            continue

        try:
            _log(f"[get] {ident} ({human_bytes(sz)}) -> {picked['safe_name']}")
            actual = stream_download_resumable(
                picked["url"],
                out_file,
                expected_size=sz,
                min_speed_bps=0.0,  # archive.org single-origin rate limits vary; don't thrash
                defer_below_bps=0.0,
            )
            rec: dict[str, Any] = {
                "identifier": ident,
                "title": title,
                "file": picked["safe_name"],
                "url": picked["url"],
                "size_bytes": actual,
                "format": picked["format"],
                "downloaded": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
            }
            if verify:
                if picked.get("md5"):
                    got_md5 = file_hash(out_file, "md5")
                    rec["md5"] = got_md5
                    rec["verify"] = "ok" if got_md5 == picked["md5"] else "FAILED"
                else:
                    rec["sha256"] = file_hash(out_file, "sha256")
                    rec["verify"] = "recorded"
            else:
                rec["verify"] = "skipped"

            state[ident] = rec
            _save_ia_state(col_dir, state)
            used_bytes += actual
            downloaded += 1
            results.append({"identifier": ident, "title": title, "status": "done", "file": picked["safe_name"], "size_bytes": actual, "verify": rec["verify"]})
        except Exception as ex:
            failed += 1
            results.append({"identifier": ident, "title": title, "status": "error", "error": str(ex)[:180]})
            _log(f"[error] {ident}: {ex}")

    if not dry_run and downloaded > 0:
        try:
            from .vector_db import maybe_auto_reindex_vectors
            maybe_auto_reindex_vectors(vp, catalog_file=catalog_file, on_log=_log)
        except Exception:
            pass

    return {
        "ok": failed == 0,
        "id": entry_id,
        "collection": col,
        "vault_dir": str(vp),
        "dest_dir": str(col_dir),
        "budget_gb": budget_gb,
        "dry_run": dry_run,
        "queried_open_items": len(docs),
        "downloaded": downloaded,
        "skipped": skipped,
        "failed": failed,
        "total_bytes": used_bytes + planned_bytes,
        "total_human": human_bytes(used_bytes + planned_bytes),
        "items": results,
    }
