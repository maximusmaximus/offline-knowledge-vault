"""Zero-dependency offline Audio & Visual Archive sync + instant SQLite FTS5 search engine.

Supports drive-capacity-aware, resumable, MD5/ETag-verified sync for open-licensed media:
  Audio providers (`media_kind: audio`):
    - `ia_audio`: Internet Archive public-domain audio collections (LibriVox 22k+ audiobooks,
      PD Classical/Musopen, Great 78 Project 187k recordings, FSI Language Courses,
      NASA Apollo/Mission Audio, Historical News/Speeches, Old Time Radio, Birdsong/Nature)
  Visual providers (`media_kind: image`):
    - `wikimedia_commons`: Wikimedia Commons Featured, Quality, Medical, Botanical & Technical images
    - `museum_cc0`: World Art Museums CC0 (Cleveland Museum of Art + Art Institute of Chicago IIIF)
    - `nasa_images`: NASA Image Library (`images-api.nasa.gov` — Apollo, Hubble, JWST, Mars, Earth)
    - `smithsonian_2d_s3`: Smithsonian Open Access CC0 2D specimens & artifacts (unsigned AWS S3)
    - `polyhaven_visual`: Poly Haven CC0 HDRIs (1,005) & PBR Textures (877)

Every synced collection writes `.okv-media-state.json`, `index.json`, and a pre-built SQLite FTS5
index (`media_fts.sqlite`) for <15 ms offline search via `search_audio_library()` and
`search_visual_archives()` (also wired directly into `search_offline_images()`).
"""
from __future__ import annotations

import csv
import datetime as dt
import hashlib
import io
import json
import os
import re
import shutil
import sqlite3
import time
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any, Callable

from . import UA, find_root, human_bytes
from .catalog import get_ssl_context, load_catalog
from .downloader import file_hash, stream_download_resumable
from .drives import DEFAULT_HEADROOM_PCT, compute_drive_budget, inspect_vault_dir

MEDIA_STATE_FILE = ".okv-media-state.json"
MEDIA_INDEX_FILE = "index.json"
MEDIA_FTS_FILE = "media_fts.sqlite"

IA_ADV_SEARCH = "https://archive.org/advancedsearch.php"
IA_META_BASE = "https://archive.org/metadata"
IA_DL_BASE = "https://archive.org/download"
WIKIMEDIA_API = "https://commons.wikimedia.org/w/api.php"
CLEVELAND_API = "https://openaccess-api.clevelandart.org/api/artworks/"
ARTIC_API = "https://api.artic.edu/api/v1/artworks/search"
ARTIC_IIIF = "https://www.artic.edu/iiif/2"
NGA_OPENDATA_CSV = "https://raw.githubusercontent.com/NationalGalleryOfArt/opendata/main/data/published_images.csv"
BROWSER_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)
NASA_IMG_API = "https://images-api.nasa.gov/search"
SMITHSONIAN_S3_BASE = "https://smithsonian-open-access.s3.amazonaws.com"
POLYHAVEN_API = "https://api.polyhaven.com"

_AUDIO_EXTS = (".mp3", ".ogg", ".flac", ".m4a", ".wav", ".opus")
_IMAGE_EXTS = (".jpg", ".jpeg", ".png", ".webp", ".tif", ".tiff", ".hdr", ".exr")
_DRM_COLLECTIONS = {"inlibrary", "printdisabled", "lending", "borrowable", "internetarchivebooks"}


def _http_get_json(url: str, *, timeout: int = 30) -> Any:
    if any(ord(ch) <= 0x20 or ord(ch) >= 0x7F for ch in url):
        sp = urllib.parse.urlsplit(url.strip())
        url = urllib.parse.urlunsplit((
            sp.scheme,
            sp.netloc,
            urllib.parse.quote(sp.path, safe="/:@!$&'()*+,;=-._~%"),
            urllib.parse.quote(sp.query, safe="=&/:@!$'()*+,;?-._~%"),
            sp.fragment,
        ))
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout, context=get_ssl_context()) as resp:
        return json.loads(resp.read().decode("utf-8", "replace"))


def _http_get_text(url: str, *, timeout: int = 30) -> str:
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=timeout, context=get_ssl_context()) as resp:
        return resp.read().decode("utf-8", "replace")


def _safe_name(name: str, fallback: str, *, max_len: int = 104) -> str:
    clean = re.sub(r'[<>:"/\\|?*\x00-\x1f]+', "_", str(name or "")).strip(" .")
    if not clean or clean in (".", ".."):
        clean = fallback
    if len(clean) > max_len:
        p = Path(clean)
        ext = p.suffix if len(p.suffix) <= 10 else ""
        stem = p.stem if ext else clean
        digest = hashlib.sha1(str(name).encode("utf-8", "replace")).hexdigest()[:8]
        keep = max(16, max_len - len(ext) - len(digest) - 1)
        clean = f"{stem[:keep].rstrip(' ._')}_{digest}{ext}"
    return clean


def _load_state(col_dir: Path) -> dict[str, Any]:
    sf = col_dir / MEDIA_STATE_FILE
    if not sf.exists():
        return {}
    try:
        data = json.loads(sf.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _save_state(col_dir: Path, state: dict[str, Any]) -> None:
    col_dir.mkdir(parents=True, exist_ok=True)
    sf = col_dir / MEDIA_STATE_FILE
    tmp = sf.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(state, indent=2, sort_keys=True), encoding="utf-8")
    os.replace(tmp, sf)


def _save_index(col_dir: Path, provider: str, entry_id: str, media_kind: str, state: dict[str, Any]) -> None:
    col_dir.mkdir(parents=True, exist_ok=True)
    items = []
    tot = 0
    for k, rec in sorted(state.items()):
        sz = int(rec.get("size_bytes") or 0)
        tot += sz
        items.append({"id": k, **rec})
    doc = {
        "entry_id": entry_id,
        "provider": provider,
        "media_kind": media_kind,
        "updated_at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
        "count": len(items),
        "total_bytes": tot,
        "total_human": human_bytes(tot),
        "items": items,
    }
    idx = col_dir / MEDIA_INDEX_FILE
    tmp = idx.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(doc, indent=2), encoding="utf-8")
    os.replace(tmp, idx)


def _build_media_fts(col_dir: Path, state: dict[str, Any] | None = None) -> Path | None:
    """Build compact SQLite FTS5 index (`media_fts.sqlite`) for <15 ms offline audio/visual lookup."""
    st = state if state is not None else _load_state(col_dir)
    if not st:
        return None
    fts_path = col_dir / MEDIA_FTS_FILE
    tmp_path = col_dir / (MEDIA_FTS_FILE + ".tmp")
    try:
        tmp_path.unlink(missing_ok=True)
        con = sqlite3.connect(str(tmp_path))
        try:
            con.execute("PRAGMA journal_mode=OFF")
            con.execute("PRAGMA synchronous=OFF")
            con.execute(
                "CREATE VIRTUAL TABLE media_fts USING fts5("
                "item_key UNINDEXED, title, creator, tags, description, rel_path UNINDEXED, "
                "media_kind UNINDEXED, size_bytes UNINDEXED, license UNINDEXED, "
                "tokenize='porter unicode61')"
            )
            rows = []
            for k, rec in st.items():
                rel = str(rec.get("file") or "")
                if not rel:
                    continue
                tags = rec.get("tags") or rec.get("subjects") or []
                tag_str = ", ".join(str(x) for x in tags) if isinstance(tags, list) else str(tags)
                rows.append((
                    k,
                    str(rec.get("title") or Path(rel).stem),
                    str(rec.get("creator") or rec.get("artist") or ""),
                    tag_str,
                    str(rec.get("description") or "")[:600],
                    rel,
                    str(rec.get("media_kind") or "media"),
                    str(int(rec.get("size_bytes") or 0)),
                    str(rec.get("license") or ""),
                ))
            con.executemany(
                "INSERT INTO media_fts(item_key, title, creator, tags, description, rel_path, media_kind, size_bytes, license) "
                "VALUES (?,?,?,?,?,?,?,?,?)",
                rows,
            )
            con.commit()
        finally:
            con.close()
        os.replace(tmp_path, fts_path)
        return fts_path
    except Exception:
        tmp_path.unlink(missing_ok=True)
        return None


def _collection_dir(vault_dir: Path, category: str, folder: str) -> Path:
    return Path(vault_dir).expanduser() / category / folder


def _has_headroom(col_dir: Path, min_free_floor: int, extra_mb: int = 128) -> bool:
    probe = col_dir if col_dir.exists() else col_dir.parent
    while not probe.exists() and probe.parent != probe:
        probe = probe.parent
    return shutil.disk_usage(probe).free >= (min_free_floor + extra_mb * 1024 * 1024)


def check_media_drive_support(
    vault_dir: Path,
    *,
    requested_max_gb: float,
    min_free_gb: float = 2.0,
    headroom_pct: float = DEFAULT_HEADROOM_PCT,
    override_free_bytes: int | None = None,
    override_total_bytes: int | None = None,
) -> dict[str, Any]:
    """Verify whether `vault_dir` has enough usable free space above safety headroom."""
    vp = Path(vault_dir).expanduser()
    info = inspect_vault_dir(vp) if vp.exists() else {}
    budget = compute_drive_budget(
        vp,
        manifest=info,
        headroom_pct=headroom_pct,
        override_free_bytes=override_free_bytes,
        override_total_bytes=override_total_bytes,
    )
    usable = int(budget["usable_free_bytes"])
    min_bytes = int(float(min_free_gb) * 1024**3)
    req_bytes = int(float(requested_max_gb) * 1024**3)
    supported = usable >= min_bytes
    eff_bytes = min(req_bytes, usable) if supported else 0
    return {
        "supported": supported,
        "usable_free_bytes": usable,
        "usable_free_human": human_bytes(usable),
        "reserved_headroom_bytes": int(budget["reserved_headroom_bytes"]),
        "effective_max_bytes": eff_bytes,
        "effective_max_gb": round(eff_bytes / (1024**3), 2),
        "reason": "supported" if supported else f"needs {min_free_gb:.1f} GiB usable free space (have {human_bytes(usable)})",
    }


def list_media_collections(
    catalog_file: Path | None = None,
    vault_dir: Path | None = None,
    *,
    media_kind: str | None = None,
    headroom_pct: float = DEFAULT_HEADROOM_PCT,
) -> list[dict[str, Any]]:
    """Return all cataloged `sync_media` audio & visual collections with live drive status."""
    cf = catalog_file or (find_root() / "catalog.yaml")
    entries = load_catalog(cf)
    out: list[dict[str, Any]] = []
    for e in entries:
        cfg = e.get("sync_media")
        if not isinstance(cfg, dict) or not cfg.get("provider"):
            continue
        mk = str(cfg.get("media_kind") or "audio").lower()
        if media_kind and mk != media_kind.lower():
            continue
        provider = str(cfg["provider"]).strip()
        folder = str(cfg.get("folder") or e["id"]).strip()
        cat = str(e.get("category") or ("books" if mk == "audio" else "reference"))
        max_gb = float(cfg.get("max_gb") or e.get("size_gb") or 50.0)
        min_free_gb = float(cfg.get("min_free_gb") or 2.0)

        local_items = 0
        local_bytes = 0
        col_dir: Path | None = None
        drive_supports: bool | None = None
        effective_max_gb = max_gb
        if vault_dir:
            vp = Path(vault_dir).expanduser()
            col_dir = _collection_dir(vp, cat, folder)
            st = _load_state(col_dir)
            for rec in st.values():
                rel = str(rec.get("file") or "")
                if rel and (col_dir / rel).is_file():
                    local_items += 1
                    local_bytes += int(rec.get("size_bytes") or 0)
            sup = check_media_drive_support(vp, requested_max_gb=max_gb, min_free_gb=min_free_gb, headroom_pct=headroom_pct)
            drive_supports = bool(sup["supported"] or local_items > 0)
            effective_max_gb = max(float(sup["effective_max_gb"]), round(local_bytes / (1024**3), 2))

        out.append({
            "id": e["id"],
            "name": e["name"],
            "category": cat,
            "media_kind": mk,
            "provider": provider,
            "folder": folder,
            "url": e.get("url") or "",
            "license": e.get("license") or "",
            "default_max_gb": max_gb,
            "effective_max_gb": effective_max_gb,
            "min_free_gb": min_free_gb,
            "default_max_items": int(cfg.get("default_max_items") or 500),
            "config": cfg,
            "local_dir": str(col_dir) if col_dir else None,
            "local_items": local_items,
            "local_bytes": local_bytes,
            "local_human": human_bytes(local_bytes),
            "drive_supports": drive_supports,
        })
    return out


# ── Provider 1: Internet Archive Public-Domain Audio (`ia_audio`) ────────────

def _sync_ia_audio(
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
    cfg = spec["config"]
    queries = cfg.get("queries") or [cfg.get("query") or "collection:librivoxaudio AND mediatype:audio"]
    max_files_per_item = int(cfg.get("max_files_per_item") or 40)
    include_pdf = bool(cfg.get("include_pdf", False))
    max_file_bytes = int(float(cfg.get("max_file_mb") or 250.0) * 1024 * 1024)

    state = _load_state(col_dir)
    used_bytes = sum(int(r.get("size_bytes") or 0) for r in state.values() if r.get("file") and (col_dir / str(r["file"])).is_file())
    on_log(f"[ia_audio] {spec['id']} cap={human_bytes(budget_bytes)}, used={human_bytes(used_bytes)}, max_items={max_items}")

    downloaded = skipped = failed = 0
    items_out: list[dict[str, Any]] = []
    seen_idents: set[str] = set()
    per_query_lim = max(10, (max_items // max(1, len(queries))) + 5)

    for q_str in queries:
        if used_bytes >= budget_bytes or len(seen_idents) >= max_items:
            break
        page = 1
        fetched_q = 0
        while fetched_q < per_query_lim and len(seen_idents) < max_items and used_bytes < budget_bytes:
            rows = min(100, per_query_lim - fetched_q)
            params = [
                ("q", q_str),
                ("fl[]", "identifier"),
                ("fl[]", "title"),
                ("fl[]", "creator"),
                ("fl[]", "subject"),
                ("fl[]", "description"),
                ("fl[]", "collection"),
                ("fl[]", "licenseurl"),
                ("sort[]", "downloads desc"),
                ("rows", str(rows)),
                ("page", str(page)),
                ("output", "json"),
            ]
            data = _http_get_json(f"{IA_ADV_SEARCH}?{urllib.parse.urlencode(params)}", timeout=30)
            docs = (data.get("response") or {}).get("docs") or []
            if not docs:
                break
            page += 1
            page_new = 0

            for doc in docs:
                ident = str(doc.get("identifier") or "").strip()
                if not ident or ident in seen_idents:
                    continue
                cols = doc.get("collection") or []
                if isinstance(cols, str):
                    cols = [cols]
                if any(str(c).lower() in _DRM_COLLECTIONS for c in cols):
                    continue
                seen_idents.add(ident)
                fetched_q += 1
                page_new += 1

                if used_bytes >= budget_bytes:
                    break
                if not _has_headroom(col_dir, min_free_floor):
                    on_log("[headroom] stopping audio sync to preserve drive headroom")
                    used_bytes = budget_bytes
                    break

                title = str(doc.get("title") or ident)
                creator = doc.get("creator") or ""
                if isinstance(creator, list):
                    creator = ", ".join(str(x) for x in creator[:3])
                subj = doc.get("subject") or []
                if isinstance(subj, str):
                    subj = [subj]
                desc = doc.get("description") or ""
                if isinstance(desc, list):
                    desc = " ".join(str(x) for x in desc[:2])
                lic = str(doc.get("licenseurl") or spec.get("license") or "Public Domain / Open")

                try:
                    meta = _http_get_json(f"{IA_META_BASE}/{urllib.parse.quote(ident)}/files", timeout=30)
                    files = meta.get("result") or []
                except Exception as ex:
                    failed += 1
                    on_log(f"[error] IA metadata {ident}: {ex}")
                    continue

                # Prefer 64kb/128kb MP3 (compact, universal playback), then original MP3/OGG; optionally PDF for FSI courses
                picked: list[dict[str, Any]] = []
                mp3_64 = [f for f in files if str(f.get("name") or "").lower().endswith("_64kb.mp3")]
                mp3_128 = [f for f in files if str(f.get("name") or "").lower().endswith("_128kb.mp3")]
                orig_mp3 = [
                    f for f in files
                    if str(f.get("name") or "").lower().endswith((".mp3", ".ogg", ".m4a"))
                    and not str(f.get("name") or "").lower().endswith(("_64kb.mp3", "_128kb.mp3", "_vbr.mp3"))
                ]
                chosen_audio = mp3_64 or mp3_128 or orig_mp3
                chosen_audio.sort(key=lambda x: str(x.get("name") or ""))
                picked.extend(chosen_audio[:max_files_per_item])
                if include_pdf:
                    pdfs = [f for f in files if str(f.get("name") or "").lower().endswith(".pdf")]
                    picked.extend(pdfs[:8])

                if not picked:
                    continue

                item_folder = _safe_name(f"{ident}__{title}", ident, max_len=72)
                for f in picked:
                    if used_bytes >= budget_bytes:
                        break
                    fname = str(f.get("name") or "")
                    fsize = int(f.get("size") or 0)
                    if fsize <= 0 or fsize > max_file_bytes:
                        continue
                    if str(f.get("private") or "").lower() == "true":
                        continue
                    fkey = f"{ident}/{fname}"
                    safe_f = _safe_name(Path(fname).name, "track.mp3", max_len=84)
                    rel = f"{item_folder}/{safe_f}"
                    existing = state.get(fkey)
                    if existing and existing.get("file") and (col_dir / str(existing["file"])).is_file():
                        skipped += 1
                        continue
                    if used_bytes + fsize > budget_bytes:
                        continue

                    dl_url = f"{IA_DL_BASE}/{urllib.parse.quote(ident)}/{urllib.parse.quote(fname)}"
                    if dry_run:
                        items_out.append({"id": fkey, "title": title, "status": "planned", "size_bytes": fsize})
                        used_bytes += fsize
                        continue

                    out_path = col_dir / item_folder / safe_f
                    try:
                        sz_got = stream_download_resumable(dl_url, out_path, min_speed_bps=0, retries=3)
                        exp_md5 = str(f.get("md5") or "").strip().lower()
                        v_status = "skipped"
                        if verify and exp_md5:
                            got_md5 = file_hash(out_path, "md5")
                            if got_md5 != exp_md5:
                                out_path.unlink(missing_ok=True)
                                raise ValueError(f"MD5 mismatch ({got_md5} != {exp_md5})")
                            v_status = "ok"
                        state[fkey] = {
                            "identifier": ident,
                            "title": f"{title} — {Path(fname).stem}",
                            "album": title,
                            "creator": str(creator)[:160],
                            "subjects": [str(s)[:60] for s in subj[:8]],
                            "description": str(desc)[:400],
                            "license": lic,
                            "media_kind": "audio",
                            "url": dl_url,
                            "file": rel,
                            "size_bytes": sz_got,
                            "md5": exp_md5 or None,
                            "verify": v_status,
                            "downloaded": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
                        }
                        used_bytes += sz_got
                        downloaded += 1
                        items_out.append({"id": fkey, "title": title, "status": "done", "file": rel, "size_bytes": sz_got})
                        if downloaded % 25 == 0 or downloaded <= 3:
                            _save_state(col_dir, state)
                            on_log(f"[ia_audio] {spec['id']}: {downloaded} files synced ({skipped} skipped, {human_bytes(used_bytes)})")
                    except Exception as ex:
                        failed += 1
                        on_log(f"[error] {fkey}: {ex}")
            if page_new == 0:
                break

    if not dry_run:
        _save_state(col_dir, state)
        _save_index(col_dir, "ia_audio", spec["id"], "audio", state)
        _build_media_fts(col_dir, state)
    return {"downloaded": downloaded, "skipped": skipped, "failed": failed, "total_bytes": used_bytes, "items": items_out}


# ── Provider 2: Wikimedia Commons Curated Visual Pack (`wikimedia_commons`) ──

_DEFAULT_COMMONS_CATS = [
    "Category:Featured_pictures_on_Wikimedia_Commons",
    "Category:Quality_images",
    "Category:Botanical_illustrations",
    "Category:Medicinal_plants",
    "Category:Herbs",
    "Category:Edible_mushrooms",
    "Category:Poisonous_fungi",
    "Category:Fungi_of_North_America",
    "Category:Illustrations_of_birds",
    "Category:Birds_of_North_America",
    "Category:Trees_of_North_America",
    "Category:Meat_cuts",
    "Category:Medical_illustrations",
    "Category:Technical_drawings",
]


def _sync_wikimedia_commons(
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
    cfg = spec["config"]
    categories = cfg.get("categories") or _DEFAULT_COMMONS_CATS
    thumb_width = int(cfg.get("thumb_width") or 1600)
    max_file_bytes = int(float(cfg.get("max_file_mb") or 25.0) * 1024 * 1024)

    state = _load_state(col_dir)
    used_bytes = sum(int(r.get("size_bytes") or 0) for r in state.values() if r.get("file") and (col_dir / str(r["file"])).is_file())
    on_log(f"[wikimedia] syncing {len(categories)} Commons categories (cap={human_bytes(budget_bytes)}, used={human_bytes(used_bytes)})")

    downloaded = skipped = failed = 0
    items_out: list[dict[str, Any]] = []
    processed = 0
    per_cat = max(10, max_items // max(1, len(categories)))

    for cat_title in categories:
        if processed >= max_items or used_bytes >= budget_bytes:
            break
        cat_slug = _safe_name(cat_title.replace("Category:", ""), "commons", max_len=48)
        cont: dict[str, str] = {}
        cat_seen = 0
        while cat_seen < per_cat and processed < max_items and used_bytes < budget_bytes:
            qs = {
                "action": "query",
                "generator": "categorymembers",
                "gcmtitle": cat_title,
                "gcmtype": "file",
                "gcmlimit": str(min(50, per_cat - cat_seen)),
                "prop": "imageinfo",
                "iiprop": "url|size|mime|sha1|extmetadata",
                "iiurlwidth": str(thumb_width),
                "format": "json",
            }
            qs.update(cont)
            try:
                if not dry_run:
                    time.sleep(0.25)
                data = _http_get_json(f"{WIKIMEDIA_API}?{urllib.parse.urlencode(qs)}", timeout=30)
            except Exception as ex:
                failed += 1
                on_log(f"[error] Commons query {cat_title}: {ex}")
                break
            pages = (data.get("query") or {}).get("pages") or {}
            if not pages:
                break

            for pid, pg in sorted(pages.items(), key=lambda kv: str(kv[1].get("title") or "")):
                if processed >= max_items or used_bytes >= budget_bytes:
                    break
                if not _has_headroom(col_dir, min_free_floor):
                    on_log("[headroom] stopping Wikimedia sync to preserve headroom")
                    used_bytes = budget_bytes
                    break
                iinfo = (pg.get("imageinfo") or [{}])[0]
                mime = str(iinfo.get("mime") or "").lower()
                if not mime.startswith("image/"):
                    continue
                img_url = str(iinfo.get("thumburl") or iinfo.get("url") or "").strip()
                if not img_url:
                    continue
                sz_est = int(iinfo.get("size") or 0)
                if sz_est > max_file_bytes and not iinfo.get("thumburl"):
                    continue

                cat_seen += 1
                processed += 1
                title = str(pg.get("title") or f"file_{pid}").replace("File:", "", 1)
                ikey = f"commons:{pid}"
                existing = state.get(ikey)
                if existing and existing.get("file") and (col_dir / str(existing["file"])).is_file():
                    skipped += 1
                    continue

                extm = iinfo.get("extmetadata") or {}
                desc = re.sub(r"<[^>]+>", " ", str((extm.get("ImageDescription") or {}).get("value") or "")).strip()[:400]
                artist = re.sub(r"<[^>]+>", " ", str((extm.get("Artist") or {}).get("value") or "")).strip()[:160]
                lic = str((extm.get("LicenseShortName") or {}).get("value") or "Wikimedia Commons Open")
                ext = Path(urllib.parse.urlparse(img_url).path).suffix.lower()
                if ext not in (".jpg", ".jpeg", ".png", ".webp"):
                    ext = ".jpg"
                safe_f = _safe_name(f"{Path(title).stem}{ext}", f"img_{pid}{ext}", max_len=88)
                rel = f"{cat_slug}/{safe_f}"

                if dry_run:
                    items_out.append({"id": ikey, "title": title, "status": "planned", "file": rel})
                    continue

                out_path = col_dir / cat_slug / safe_f
                try:
                    sz_got = stream_download_resumable(img_url, out_path, min_speed_bps=0, retries=3)
                    if sz_got < 1024:
                        out_path.unlink(missing_ok=True)
                        raise ValueError("Image file too small")
                    state[ikey] = {
                        "title": title,
                        "creator": artist,
                        "tags": [cat_slug],
                        "description": desc,
                        "license": lic,
                        "media_kind": "image",
                        "url": img_url,
                        "file": rel,
                        "size_bytes": sz_got,
                        "sha256": file_hash(out_path, "sha256") if verify else None,
                        "downloaded": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
                    }
                    used_bytes += sz_got
                    downloaded += 1
                    items_out.append({"id": ikey, "title": title, "status": "done", "file": rel, "size_bytes": sz_got})
                    if downloaded % 50 == 0 or downloaded <= 3:
                        _save_state(col_dir, state)
                        on_log(f"[wikimedia] {downloaded} images synced ({skipped} skipped, {human_bytes(used_bytes)})")
                except Exception as ex:
                    failed += 1
                    on_log(f"[error] Commons {title}: {ex}")

            cont = {k: str(v) for k, v in (data.get("continue") or {}).items()}
            if not cont:
                break

    if not dry_run:
        _save_state(col_dir, state)
        _save_index(col_dir, "wikimedia_commons", spec["id"], "image", state)
        _build_media_fts(col_dir, state)
    return {"downloaded": downloaded, "skipped": skipped, "failed": failed, "total_bytes": used_bytes, "items": items_out}


# ── Provider 3: World Art Museums CC0 (`museum_cc0`: Cleveland + NGA + Art Institute)

def _sync_museum_cc0(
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
    state = _load_state(col_dir)
    used_bytes = sum(int(r.get("size_bytes") or 0) for r in state.values() if r.get("file") and (col_dir / str(r["file"])).is_file())
    on_log(
        f"[museum_cc0] syncing Cleveland Museum, National Gallery of Art (NGA) & Art Institute of Chicago "
        f"CC0 artworks (cap={human_bytes(budget_bytes)}, used={human_bytes(used_bytes)})"
    )

    downloaded = skipped = failed = 0
    items_out: list[dict[str, Any]] = []
    third = max(2, max_items // 3)

    # Part A: Cleveland Museum of Art CC0 Open Access API (fast timeout; skips gracefully if offline)
    cma_skip = 0
    cma_seen = 0
    while cma_seen < third and used_bytes < budget_bytes:
        lim = min(100, third - cma_seen)
        try:
            doc = _http_get_json(f"{CLEVELAND_API}?cc0=1&has_image=1&limit={lim}&skip={cma_skip}", timeout=15)
        except Exception as ex:
            failed += 1
            on_log(f"[error] Cleveland API (skipping to NGA/ARTIC): {ex}")
            break
        rows = doc.get("data") or []
        if not rows:
            break
        cma_skip += len(rows)
        for aw in rows:
            if cma_seen >= third or used_bytes >= budget_bytes:
                break
            if not _has_headroom(col_dir, min_free_floor):
                used_bytes = budget_bytes
                break
            img_url = str(((aw.get("images") or {}).get("web") or {}).get("url") or "").strip()
            if not img_url:
                continue
            cma_seen += 1
            aid = str(aw.get("id") or cma_seen)
            ikey = f"cma:{aid}"
            existing = state.get(ikey)
            if existing and existing.get("file") and (col_dir / str(existing["file"])).is_file():
                skipped += 1
                continue
            title = str(aw.get("title") or f"CMA_{aid}")
            creators = ", ".join(str(c.get("description") or "") for c in (aw.get("creators") or []) if isinstance(c, dict))[:160]
            dept = str(aw.get("department") or "")
            culture = ", ".join(str(x) for x in (aw.get("culture") or [])[:3]) if isinstance(aw.get("culture"), list) else str(aw.get("culture") or "")
            safe_f = _safe_name(f"cma_{aid}_{title}.jpg", f"cma_{aid}.jpg", max_len=90)
            rel = f"cleveland/{safe_f}"
            if dry_run:
                items_out.append({"id": ikey, "title": title, "status": "planned", "file": rel})
                continue
            out_path = col_dir / "cleveland" / safe_f
            try:
                sz_got = stream_download_resumable(img_url, out_path, min_speed_bps=0, retries=3)
                if sz_got < 1024:
                    out_path.unlink(missing_ok=True)
                    raise ValueError("Invalid image size")
                state[ikey] = {
                    "title": title,
                    "creator": creators,
                    "tags": [x for x in ("Cleveland Museum of Art", dept, culture) if x],
                    "description": str(aw.get("tombstone") or aw.get("technique") or "")[:400],
                    "license": "CC0 1.0 (Cleveland Museum of Art)",
                    "media_kind": "image",
                    "url": img_url,
                    "file": rel,
                    "size_bytes": sz_got,
                    "sha256": file_hash(out_path, "sha256") if verify else None,
                    "downloaded": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
                }
                used_bytes += sz_got
                downloaded += 1
                items_out.append({"id": ikey, "title": title, "status": "done", "file": rel, "size_bytes": sz_got})
                if downloaded % 50 == 0 or downloaded <= 3:
                    _save_state(col_dir, state)
                    on_log(f"[museum_cc0] {downloaded} artworks synced ({skipped} skipped, {human_bytes(used_bytes)})")
            except Exception as ex:
                failed += 1
                on_log(f"[error] CMA {aid}: {ex}")

    # Part B: Art Institute of Chicago CC0 IIIF API (browser UA + Referer; Elasticsearch cap <= 10,000 hits)
    artic_cap = min(9500, max(2, (max_items - cma_seen) // 2))
    artic_headers = {
        "User-Agent": BROWSER_UA,
        "Referer": "https://www.artic.edu/",
        "Accept": "image/avif,image/webp,image/apng,image/*,*/*;q=0.8",
    }
    aic_page = 1
    aic_seen = 0
    aic_consec_err = 0
    while aic_seen < artic_cap and aic_page <= 95 and used_bytes < budget_bytes and aic_consec_err < 15:
        lim = min(100, artic_cap - aic_seen)
        qs = urllib.parse.urlencode({
            "query[term][is_public_domain]": "true",
            "fields": "id,title,artist_display,date_display,medium_display,department_title,image_id",
            "limit": str(lim),
            "page": str(aic_page),
        })
        try:
            doc = _http_get_json(f"{ARTIC_API}?{qs}", timeout=30)
        except Exception as ex:
            failed += 1
            on_log(f"[error] Art Institute Chicago API: {ex}")
            break
        rows = doc.get("data") or []
        if not rows:
            break
        aic_page += 1
        for aw in rows:
            if aic_seen >= artic_cap or used_bytes >= budget_bytes or aic_consec_err >= 15:
                break
            if not _has_headroom(col_dir, min_free_floor):
                used_bytes = budget_bytes
                break
            image_id = str(aw.get("image_id") or "").strip()
            if not image_id:
                continue
            aic_seen += 1
            aid = str(aw.get("id") or aic_seen)
            ikey = f"artic:{aid}"
            existing = state.get(ikey)
            if existing and existing.get("file") and (col_dir / str(existing["file"])).is_file():
                skipped += 1
                continue
            title = str(aw.get("title") or f"ARTIC_{aid}")
            img_url = f"{ARTIC_IIIF}/{image_id}/full/1200,/0/default.jpg"
            alt_url = f"{ARTIC_IIIF}/{image_id}/full/843,/0/default.jpg"
            safe_f = _safe_name(f"artic_{aid}_{title}.jpg", f"artic_{aid}.jpg", max_len=90)
            rel = f"artic/{safe_f}"
            if dry_run:
                items_out.append({"id": ikey, "title": title, "status": "planned", "file": rel})
                continue
            out_path = col_dir / "artic" / safe_f
            try:
                sz_got = stream_download_resumable(
                    img_url,
                    out_path,
                    mirror_urls=[alt_url],
                    min_speed_bps=0,
                    retries=2,
                    extra_headers=artic_headers,
                )
                if sz_got < 1024:
                    out_path.unlink(missing_ok=True)
                    raise ValueError("Invalid image size")
                aic_consec_err = 0
                state[ikey] = {
                    "title": title,
                    "creator": str(aw.get("artist_display") or "")[:160],
                    "tags": [x for x in ("Art Institute of Chicago", str(aw.get("department_title") or "")) if x],
                    "description": f"{aw.get('date_display') or ''} — {aw.get('medium_display') or ''}".strip(" —")[:400],
                    "license": "CC0 1.0 (Art Institute of Chicago)",
                    "media_kind": "image",
                    "url": img_url,
                    "file": rel,
                    "size_bytes": sz_got,
                    "sha256": file_hash(out_path, "sha256") if verify else None,
                    "downloaded": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
                }
                used_bytes += sz_got
                downloaded += 1
                items_out.append({"id": ikey, "title": title, "status": "done", "file": rel, "size_bytes": sz_got})
                if downloaded % 50 == 0 or downloaded <= 3:
                    _save_state(col_dir, state)
                    on_log(f"[museum_cc0] {downloaded} artworks synced ({skipped} skipped, {human_bytes(used_bytes)})")
            except Exception as ex:
                failed += 1
                aic_consec_err += 1
                on_log(f"[error] ARTIC {aid}: {ex}")

    # Part C: National Gallery of Art (Washington, D.C.) CC0 Open Data CSV + IIIF (50k+ artworks with rich alt-text)
    nga_cap = max(0, max_items - cma_seen - aic_seen)
    nga_seen = 0
    if nga_cap > 0 and used_bytes < budget_bytes:
        try:
            req = urllib.request.Request(NGA_OPENDATA_CSV, headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=45, context=get_ssl_context()) as resp:
                reader = csv.DictReader(io.TextIOWrapper(resp, encoding="utf-8", errors="replace"))
                for row in reader:
                    if nga_seen >= nga_cap or used_bytes >= budget_bytes:
                        break
                    if not _has_headroom(col_dir, min_free_floor):
                        used_bytes = budget_bytes
                        break
                    if str(row.get("openaccess") or "").strip() != "1":
                        continue
                    if str(row.get("viewtype") or "").strip().lower() not in ("primary", ""):
                        continue
                    iiif_base = str(row.get("iiifurl") or "").strip().rstrip("/")
                    uuid_s = str(row.get("uuid") or "").strip()
                    if not iiif_base.startswith("http") or not uuid_s:
                        continue
                    nga_seen += 1
                    obj_id = str(row.get("depictstmsobjectid") or uuid_s[:12]).strip()
                    ikey = f"nga:{uuid_s}"
                    existing = state.get(ikey)
                    if existing and existing.get("file") and (col_dir / str(existing["file"])).is_file():
                        skipped += 1
                        continue
                    alt_txt = str(row.get("assistivetext") or "").strip()
                    short_title = alt_txt.split(".")[0][:72].strip() if alt_txt else f"NGA Artwork {obj_id}"
                    title = short_title or f"NGA Artwork {obj_id}"
                    img_url = f"{iiif_base}/full/!1200,1200/0/default.jpg"
                    safe_f = _safe_name(f"nga_{obj_id}_{uuid_s[:8]}.jpg", f"nga_{uuid_s[:12]}.jpg", max_len=90)
                    rel = f"nga/{safe_f}"
                    if dry_run:
                        items_out.append({"id": ikey, "title": title, "status": "planned", "file": rel})
                        continue
                    out_path = col_dir / "nga" / safe_f
                    try:
                        sz_got = stream_download_resumable(img_url, out_path, min_speed_bps=0, retries=3)
                        if sz_got < 1024:
                            out_path.unlink(missing_ok=True)
                            raise ValueError("Invalid image size")
                        state[ikey] = {
                            "title": title,
                            "creator": "National Gallery of Art, Washington",
                            "tags": ["National Gallery of Art", "CC0 Open Access", "Fine Art"],
                            "description": alt_txt[:400],
                            "license": "CC0 1.0 (National Gallery of Art)",
                            "media_kind": "image",
                            "url": img_url,
                            "file": rel,
                            "size_bytes": sz_got,
                            "sha256": file_hash(out_path, "sha256") if verify else None,
                            "downloaded": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
                        }
                        used_bytes += sz_got
                        downloaded += 1
                        items_out.append({"id": ikey, "title": title, "status": "done", "file": rel, "size_bytes": sz_got})
                        if downloaded % 50 == 0 or downloaded <= 3:
                            _save_state(col_dir, state)
                            on_log(f"[museum_cc0] {downloaded} artworks synced ({skipped} skipped, {human_bytes(used_bytes)})")
                    except Exception as ex:
                        failed += 1
                        on_log(f"[error] NGA {obj_id}: {ex}")
        except Exception as ex:
            failed += 1
            on_log(f"[error] NGA OpenData CSV: {ex}")

    if not dry_run:
        _save_state(col_dir, state)
        _save_index(col_dir, "museum_cc0", spec["id"], "image", state)
        _build_media_fts(col_dir, state)
    return {"downloaded": downloaded, "skipped": skipped, "failed": failed, "total_bytes": used_bytes, "items": items_out}


# ── Provider 4: NASA Image Library (`nasa_images`) ───────────────────────────

_DEFAULT_NASA_TOPICS = [
    "apollo", "james webb", "hubble", "mars rover", "earth from space",
    "saturn cassini", "jupiter juno", "nebula", "international space station", "moon surface",
]


def _sync_nasa_images(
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
    topics = spec["config"].get("topics") or _DEFAULT_NASA_TOPICS
    state = _load_state(col_dir)
    used_bytes = sum(int(r.get("size_bytes") or 0) for r in state.values() if r.get("file") and (col_dir / str(r["file"])).is_file())
    on_log(f"[nasa_images] syncing NASA PD photography across {len(topics)} topics (cap={human_bytes(budget_bytes)}, used={human_bytes(used_bytes)})")

    downloaded = skipped = failed = 0
    items_out: list[dict[str, Any]] = []
    seen_nasa: set[str] = set()
    per_topic = max(10, max_items // max(1, len(topics)))

    for topic in topics:
        if len(seen_nasa) >= max_items or used_bytes >= budget_bytes:
            break
        t_slug = _safe_name(topic, "nasa", max_len=36)
        page = 1
        t_seen = 0
        while t_seen < per_topic and len(seen_nasa) < max_items and used_bytes < budget_bytes:
            qs = urllib.parse.urlencode({"q": topic, "media_type": "image", "page_size": str(min(100, per_topic - t_seen)), "page": str(page)})
            try:
                doc = _http_get_json(f"{NASA_IMG_API}?{qs}", timeout=30)
            except Exception as ex:
                failed += 1
                on_log(f"[error] NASA search '{topic}': {ex}")
                break
            rows = (doc.get("collection") or {}).get("items") or []
            if not rows:
                break
            page += 1
            page_new = 0
            for it in rows:
                if t_seen >= per_topic or len(seen_nasa) >= max_items or used_bytes >= budget_bytes:
                    break
                if not _has_headroom(col_dir, min_free_floor):
                    used_bytes = budget_bytes
                    break
                d0 = (it.get("data") or [{}])[0]
                nid = str(d0.get("nasa_id") or "").strip()
                if not nid or nid in seen_nasa:
                    continue
                seen_nasa.add(nid)
                t_seen += 1
                page_new += 1
                ikey = f"nasa:{nid}"
                existing = state.get(ikey)
                if existing and existing.get("file") and (col_dir / str(existing["file"])).is_file():
                    skipped += 1
                    continue

                # Use thumbnail/medium link directly or resolve asset manifest for high-res ~large/~medium JPEG
                img_url = ""
                for lk in (it.get("links") or []):
                    if lk.get("render") == "image" and lk.get("href"):
                        img_url = str(lk["href"]).replace("~thumb.jpg", "~medium.jpg")
                        break
                if not img_url and it.get("href"):
                    try:
                        manifest = _http_get_json(str(it["href"]), timeout=20)
                        for u in manifest:
                            if isinstance(u, str) and u.lower().endswith(("~large.jpg", "~medium.jpg", ".jpg")):
                                img_url = u
                                break
                    except Exception:
                        pass
                if not img_url:
                    continue

                title = str(d0.get("title") or nid)
                safe_f = _safe_name(f"{nid}_{title}.jpg", f"{nid}.jpg", max_len=92)
                rel = f"{t_slug}/{safe_f}"
                if dry_run:
                    items_out.append({"id": ikey, "title": title, "status": "planned", "file": rel})
                    continue

                out_path = col_dir / t_slug / safe_f
                try:
                    sz_got = stream_download_resumable(img_url, out_path, min_speed_bps=0, retries=3)
                    if sz_got < 1024:
                        out_path.unlink(missing_ok=True)
                        raise ValueError("Invalid NASA JPEG")
                    state[ikey] = {
                        "title": title,
                        "creator": str(d0.get("center") or "NASA"),
                        "tags": [t_slug] + [str(k) for k in (d0.get("keywords") or [])[:8]],
                        "description": str(d0.get("description") or "")[:400],
                        "license": "Public Domain (NASA)",
                        "media_kind": "image",
                        "url": img_url,
                        "file": rel,
                        "size_bytes": sz_got,
                        "sha256": file_hash(out_path, "sha256") if verify else None,
                        "downloaded": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
                    }
                    used_bytes += sz_got
                    downloaded += 1
                    items_out.append({"id": ikey, "title": title, "status": "done", "file": rel, "size_bytes": sz_got})
                    if downloaded % 50 == 0 or downloaded <= 3:
                        _save_state(col_dir, state)
                        on_log(f"[nasa_images] {downloaded} photos synced ({skipped} skipped, {human_bytes(used_bytes)})")
                except Exception as ex:
                    failed += 1
                    on_log(f"[error] NASA {nid}: {ex}")
            if page_new == 0:
                break

    if not dry_run:
        _save_state(col_dir, state)
        _save_index(col_dir, "nasa_images", spec["id"], "image", state)
        _build_media_fts(col_dir, state)
    return {"downloaded": downloaded, "skipped": skipped, "failed": failed, "total_bytes": used_bytes, "items": items_out}


# ── Provider 5: Smithsonian Open Access 2D Specimens (Unsigned AWS S3) ───────

_DEFAULT_SI_2D_PREFIXES = ["media/nmnh/", "media/nasm/", "media/nmah/", "media/saam/", "media/aaa/"]


def _sync_smithsonian_2d_s3(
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
    prefixes = spec["config"].get("prefixes") or _DEFAULT_SI_2D_PREFIXES
    max_file_bytes = int(float(spec["config"].get("max_file_mb") or 30.0) * 1024 * 1024)
    state = _load_state(col_dir)
    used_bytes = sum(int(r.get("size_bytes") or 0) for r in state.values() if r.get("file") and (col_dir / str(r["file"])).is_file())
    on_log(f"[smithsonian_2d] syncing CC0 museum/natural-history 2D images (cap={human_bytes(budget_bytes)}, used={human_bytes(used_bytes)})")

    downloaded = skipped = failed = 0
    items_out: list[dict[str, Any]] = []
    processed = 0
    per_pfx = max(10, max_items // max(1, len(prefixes)))

    for pfx in prefixes:
        if processed >= max_items or used_bytes >= budget_bytes:
            break
        unit = pfx.strip("/").split("/")[-1]
        token: str | None = None
        pfx_seen = 0
        while pfx_seen < per_pfx and processed < max_items and used_bytes < budget_bytes:
            qs = {"list-type": "2", "prefix": pfx, "max-keys": "500"}
            if token:
                qs["continuation-token"] = token
            try:
                xml_txt = _http_get_text(f"{SMITHSONIAN_S3_BASE}/?{urllib.parse.urlencode(qs)}", timeout=30)
                root = ET.fromstring(xml_txt)
            except Exception as ex:
                failed += 1
                on_log(f"[error] Smithsonian 2D list {pfx}: {ex}")
                break

            entries_s3 = []
            next_tok = None
            for el in root:
                tag = el.tag.split("}")[-1]
                if tag == "Contents":
                    k = s = etag = ""
                    for ch in el:
                        ct = ch.tag.split("}")[-1]
                        if ct == "Key":
                            k = ch.text or ""
                        elif ct == "Size":
                            s = ch.text or "0"
                        elif ct == "ETag":
                            etag = (ch.text or "").strip('"')
                    if k.lower().endswith((".jpg", ".jpeg", ".png")):
                        entries_s3.append((k, int(s or 0), etag))
                elif tag == "NextContinuationToken":
                    next_tok = el.text

            for key, fsize, etag in entries_s3:
                if pfx_seen >= per_pfx or processed >= max_items or used_bytes >= budget_bytes:
                    break
                if fsize < 2048 or fsize > max_file_bytes or used_bytes + fsize > budget_bytes:
                    continue
                if not _has_headroom(col_dir, min_free_floor):
                    used_bytes = budget_bytes
                    break
                pfx_seen += 1
                processed += 1
                existing = state.get(key)
                if existing and existing.get("file") and (col_dir / str(existing["file"])).is_file():
                    skipped += 1
                    continue
                safe_f = _safe_name(Path(key).name, f"si_{processed}.jpg", max_len=92)
                rel = f"{unit}/{safe_f}"
                dl_url = f"{SMITHSONIAN_S3_BASE}/{urllib.parse.quote(key)}"
                if dry_run:
                    items_out.append({"id": key, "status": "planned", "file": rel, "size_bytes": fsize})
                    used_bytes += fsize
                    continue
                out_path = col_dir / unit / safe_f
                try:
                    sz_got = stream_download_resumable(dl_url, out_path, min_speed_bps=0, retries=3)
                    v_status = "skipped"
                    if verify and etag and "-" not in etag and len(etag) == 32:
                        if file_hash(out_path, "md5") != etag.lower():
                            out_path.unlink(missing_ok=True)
                            raise ValueError("ETag MD5 mismatch")
                        v_status = "ok"
                    state[key] = {
                        "title": Path(key).stem.replace("_", " ").replace("-", " "),
                        "creator": f"Smithsonian Institution ({unit.upper()})",
                        "tags": ["smithsonian", unit],
                        "description": f"Smithsonian Open Access CC0 2D image ({unit.upper()})",
                        "license": "CC0 1.0 (Smithsonian Open Access)",
                        "media_kind": "image",
                        "url": dl_url,
                        "file": rel,
                        "size_bytes": sz_got,
                        "md5": etag if (etag and "-" not in etag) else None,
                        "verify": v_status,
                        "downloaded": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
                    }
                    used_bytes += sz_got
                    downloaded += 1
                    items_out.append({"id": key, "status": "done", "file": rel, "size_bytes": sz_got})
                    if downloaded % 50 == 0 or downloaded <= 3:
                        _save_state(col_dir, state)
                        on_log(f"[smithsonian_2d] {downloaded} images synced ({skipped} skipped, {human_bytes(used_bytes)})")
                except Exception as ex:
                    failed += 1
                    on_log(f"[error] Smithsonian 2D {key}: {ex}")

            if not next_tok:
                break
            token = next_tok

    if not dry_run:
        _save_state(col_dir, state)
        _save_index(col_dir, "smithsonian_2d_s3", spec["id"], "image", state)
        _build_media_fts(col_dir, state)
    return {"downloaded": downloaded, "skipped": skipped, "failed": failed, "total_bytes": used_bytes, "items": items_out}


# ── Provider 6: Poly Haven CC0 HDRIs & PBR Textures (`polyhaven_visual`) ─────

def _sync_polyhaven_visual(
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
    asset_types = spec["config"].get("asset_types") or ["hdris", "textures"]
    res_tier = str(spec["config"].get("resolution") or "2k")
    state = _load_state(col_dir)
    used_bytes = sum(int(r.get("size_bytes") or 0) for r in state.values() if r.get("file") and (col_dir / str(r["file"])).is_file())
    on_log(f"[polyhaven_visual] syncing CC0 {asset_types} at {res_tier} (cap={human_bytes(budget_bytes)}, used={human_bytes(used_bytes)})")

    downloaded = skipped = failed = 0
    items_out: list[dict[str, Any]] = []
    processed = 0

    for atype in asset_types:
        if processed >= max_items or used_bytes >= budget_bytes:
            break
        try:
            assets = _http_get_json(f"{POLYHAVEN_API}/assets?t={urllib.parse.quote(atype)}", timeout=30)
        except Exception as ex:
            failed += 1
            on_log(f"[error] Poly Haven list {atype}: {ex}")
            continue
        ranked = sorted(assets.items(), key=lambda kv: -int((kv[1] or {}).get("download_count") or 0))
        for slug, info in ranked:
            if processed >= max_items or used_bytes >= budget_bytes:
                break
            if not _has_headroom(col_dir, min_free_floor):
                used_bytes = budget_bytes
                break
            processed += 1
            ikey = f"{atype}:{slug}"
            existing = state.get(ikey)
            if existing and existing.get("file") and (col_dir / str(existing["file"])).is_file():
                skipped += 1
                continue

            try:
                fdoc = _http_get_json(f"{POLYHAVEN_API}/files/{urllib.parse.quote(slug)}", timeout=30)
            except Exception as ex:
                failed += 1
                on_log(f"[error] Poly Haven files {slug}: {ex}")
                continue

            dl_url = ""
            exp_md5 = ""
            fsize = 0
            if atype == "hdris":
                hdri = (fdoc.get("hdri") or {}).get(res_tier) or (fdoc.get("hdri") or {}).get("1k") or {}
                pick = hdri.get("hdr") or hdri.get("exr") or {}
                dl_url = str(pick.get("url") or "")
                exp_md5 = str(pick.get("md5") or "").lower()
                fsize = int(pick.get("size") or 0)
            else:
                for map_k in ("Diffuse", "diff", "col", "albedo"):
                    m_obj = ((fdoc.get(map_k) or {}).get(res_tier) or (fdoc.get(map_k) or {}).get("1k") or {})
                    pick = m_obj.get("jpg") or m_obj.get("png") or {}
                    if pick.get("url"):
                        dl_url = str(pick["url"])
                        exp_md5 = str(pick.get("md5") or "").lower()
                        fsize = int(pick.get("size") or 0)
                        break

            if not dl_url or (fsize and used_bytes + fsize > budget_bytes):
                continue

            ext = Path(urllib.parse.urlparse(dl_url).path).suffix or (".hdr" if atype == "hdris" else ".jpg")
            safe_f = _safe_name(f"{slug}_{res_tier}{ext}", f"{slug}{ext}", max_len=92)
            rel = f"{atype}/{safe_f}"
            if dry_run:
                items_out.append({"id": ikey, "status": "planned", "file": rel, "size_bytes": fsize})
                used_bytes += fsize
                continue

            out_path = col_dir / atype / safe_f
            try:
                sz_got = stream_download_resumable(dl_url, out_path, min_speed_bps=0, retries=3)
                v_status = "skipped"
                if verify and exp_md5:
                    if file_hash(out_path, "md5") != exp_md5:
                        out_path.unlink(missing_ok=True)
                        raise ValueError("MD5 mismatch")
                    v_status = "ok"
                state[ikey] = {
                    "title": str((info or {}).get("name") or slug),
                    "creator": "Poly Haven (CC0)",
                    "tags": list((info or {}).get("categories") or []) + list((info or {}).get("tags") or [])[:8],
                    "description": f"Poly Haven CC0 {atype[:-1]} ({res_tier})",
                    "license": "CC0 1.0 (Poly Haven)",
                    "media_kind": "image",
                    "url": dl_url,
                    "file": rel,
                    "size_bytes": sz_got,
                    "md5": exp_md5 or None,
                    "verify": v_status,
                    "downloaded": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
                }
                used_bytes += sz_got
                downloaded += 1
                items_out.append({"id": ikey, "status": "done", "file": rel, "size_bytes": sz_got})
                if downloaded % 25 == 0 or downloaded <= 3:
                    _save_state(col_dir, state)
                    on_log(f"[polyhaven_visual] {downloaded} assets synced ({skipped} skipped, {human_bytes(used_bytes)})")
            except Exception as ex:
                failed += 1
                on_log(f"[error] Poly Haven {slug}: {ex}")

    if not dry_run:
        _save_state(col_dir, state)
        _save_index(col_dir, "polyhaven_visual", spec["id"], "image", state)
        _build_media_fts(col_dir, state)
    return {"downloaded": downloaded, "skipped": skipped, "failed": failed, "total_bytes": used_bytes, "items": items_out}


# ── Unified Dispatcher ───────────────────────────────────────────────────────

def sync_media_collection(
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
    """Sync any cataloged audio or visual archive with strict drive headroom gating."""
    def _log(msg: str) -> None:
        if on_log:
            on_log(msg)

    vp = Path(vault_dir).expanduser()
    cols = list_media_collections(catalog_file=catalog_file, vault_dir=vp, headroom_pct=headroom_pct)
    spec = next((c for c in cols if c["id"] == collection_or_id or c["provider"] == collection_or_id), None)
    if not spec:
        return {"ok": False, "error": f"Unknown media collection: {collection_or_id}"}

    sup = check_media_drive_support(
        vp,
        requested_max_gb=float(max_gb if max_gb is not None else spec["default_max_gb"]),
        min_free_gb=float(spec["min_free_gb"]),
        headroom_pct=headroom_pct,
    )
    if not sup["supported"] and spec["local_items"] == 0:
        _log(f"[skip] {spec['id']}: {sup['reason']}")
        return {"ok": False, "skipped_capacity": True, "id": spec["id"], "reason": sup["reason"], "downloaded": 0, "skipped": 0, "failed": 0}

    cap_bytes = min(
        int(float(max_gb if max_gb is not None else spec["default_max_gb"]) * 1024**3),
        int(sup["usable_free_bytes"]) + int(spec["local_bytes"]),
    )
    min_floor = int(sup["reserved_headroom_bytes"])
    lim = int(max_items if max_items is not None else spec["default_max_items"])
    col_dir = _collection_dir(vp, spec["category"], spec["folder"])
    provider = spec["provider"]

    dispatch = {
        "ia_audio": _sync_ia_audio,
        "wikimedia_commons": _sync_wikimedia_commons,
        "museum_cc0": _sync_museum_cc0,
        "nasa_images": _sync_nasa_images,
        "smithsonian_2d_s3": _sync_smithsonian_2d_s3,
        "polyhaven_visual": _sync_polyhaven_visual,
    }
    fn = dispatch.get(provider)
    if not fn:
        return {"ok": False, "error": f"Unsupported media provider: {provider}"}

    res = fn(
        spec, col_dir,
        budget_bytes=cap_bytes, min_free_floor=min_floor,
        max_items=lim, dry_run=dry_run, verify=verify, on_log=_log,
    )
    if not dry_run and int(res.get("downloaded") or 0) > 0:
        try:
            from .vector_db import maybe_auto_reindex_vectors
            maybe_auto_reindex_vectors(vp, catalog_file=catalog_file, on_log=_log)
        except Exception:
            pass
    return {
        "ok": True,
        "id": spec["id"],
        "media_kind": spec["media_kind"],
        "provider": provider,
        "dest_dir": str(col_dir),
        "dry_run": dry_run,
        "downloaded": res["downloaded"],
        "skipped": res["skipped"],
        "failed": res["failed"],
        "total_bytes": res["total_bytes"],
        "total_human": human_bytes(res["total_bytes"]),
        "items": res["items"],
    }


# ── Instant SQLite FTS5 Search Across All Synced Audio & Visual Archives ─────

def _search_media_kind(
    query: str,
    vault_dir: Path | None,
    *,
    media_kind: str,
    collection: str = "all",
    limit: int = 12,
    catalog_file: Path | None = None,
) -> dict[str, Any]:
    q = (query or "").strip()
    if not q:
        return {"query": "", "media_kind": media_kind, "total_matches": 0, "collections_present": {}, "results": []}
    vp = Path(vault_dir).expanduser() if vault_dir else None
    if not vp or not vp.exists():
        return {"query": q, "media_kind": media_kind, "total_matches": 0, "collections_present": {}, "results": [], "note": "Vault not mounted"}

    safe_toks = [re.sub(r"[^a-z0-9_]", "", t.lower()) for t in re.findall(r"[a-zA-Z0-9_-]{2,}", q)]
    safe_toks = [t for t in safe_toks if len(t) >= 2][:8]
    if not safe_toks:
        safe_toks = [re.sub(r"[^a-z0-9_]", "", q.lower()) or "a"]
    fts_q = " OR ".join(f'"{t}"' for t in dict.fromkeys(safe_toks))

    cols = list_media_collections(catalog_file=catalog_file, vault_dir=vp, media_kind=media_kind)
    col_filter = (collection or "all").lower().strip()
    lim = max(1, min(40, int(limit)))
    hits: list[tuple[float, dict[str, Any]]] = []
    present: dict[str, int] = {}

    for c in cols:
        col_dir = Path(c["local_dir"]) if c.get("local_dir") else None
        if not col_dir or not col_dir.is_dir():
            continue
        if c["local_items"] > 0:
            present[c["id"]] = c["local_items"]
        if col_filter != "all" and col_filter not in (c["id"].lower(), c["provider"].lower(), c["folder"].lower()):
            continue

        fts_path = col_dir / MEDIA_FTS_FILE
        used_fts = False
        if fts_path.is_file():
            try:
                con = sqlite3.connect(f"file:{fts_path}?mode=ro", uri=True, timeout=2.0)
                try:
                    cur = con.execute(
                        "SELECT title, creator, tags, description, rel_path, size_bytes, license, "
                        "bm25(media_fts, 0.0, 5.0, 2.0, 2.0, 1.0, 0.0, 0.0, 0.0, 0.0) AS rank "
                        "FROM media_fts WHERE media_fts MATCH ? ORDER BY rank ASC LIMIT ?",
                        (fts_q, lim),
                    )
                    for title, creator, tags, desc, rel, sz_b, lic, rank in cur.fetchall():
                        score = round(max(1.0, 30.0 - float(rank or 0.0)), 2)
                        hits.append((score, {
                            "collection": c["id"],
                            "media_kind": media_kind,
                            "title": title,
                            "creator": creator,
                            "tags": tags,
                            "description": desc,
                            "license": lic,
                            "path": str(col_dir / rel),
                            "rel_path": f"{c['category']}/{c['folder']}/{rel}",
                            "size_human": human_bytes(int(sz_b or 0)),
                            "score": score,
                        }))
                    used_fts = True
                finally:
                    con.close()
            except Exception:
                used_fts = False

        if not used_fts:
            st = _load_state(col_dir)
            for k, rec in st.items():
                rel = str(rec.get("file") or "")
                hay = f"{rec.get('title', '')} {rec.get('creator', '')} {rec.get('tags', '')} {rec.get('description', '')} {rel}".lower()
                sc = float(sum(4 for t in safe_toks if t in hay))
                if sc > 0 and (col_dir / rel).is_file():
                    hits.append((sc, {
                        "collection": c["id"],
                        "media_kind": media_kind,
                        "title": str(rec.get("title") or Path(rel).stem),
                        "creator": str(rec.get("creator") or ""),
                        "tags": str(rec.get("tags") or ""),
                        "description": str(rec.get("description") or "")[:300],
                        "license": str(rec.get("license") or ""),
                        "path": str(col_dir / rel),
                        "rel_path": f"{c['category']}/{c['folder']}/{rel}",
                        "size_human": human_bytes(int(rec.get("size_bytes") or 0)),
                        "score": sc,
                    }))

    hits.sort(key=lambda x: (-x[0], x[1].get("title", "")))
    return {
        "query": q,
        "media_kind": media_kind,
        "collection": col_filter,
        "total_matches": len(hits),
        "collections_present": present,
        "results": [h[1] for h in hits[:lim]],
    }


def search_audio_library(
    query: str,
    vault_dir: Path | None,
    *,
    collection: str = "all",
    limit: int = 12,
    catalog_file: Path | None = None,
) -> dict[str, Any]:
    """Search offline synced audiobooks, classical/historical music, FSI language audio, NASA/OTR & birdsong."""
    return _search_media_kind(query, vault_dir, media_kind="audio", collection=collection, limit=limit, catalog_file=catalog_file)


def search_visual_archives(
    query: str,
    vault_dir: Path | None,
    *,
    collection: str = "all",
    limit: int = 12,
    catalog_file: Path | None = None,
) -> dict[str, Any]:
    """Search offline synced Wikimedia Commons, World Art Museums CC0, NASA Images, Smithsonian 2D & Poly Haven."""
    return _search_media_kind(query, vault_dir, media_kind="image", collection=collection, limit=limit, catalog_file=catalog_file)
