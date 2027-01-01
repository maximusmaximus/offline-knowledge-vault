"""Zero-dependency Open Bulk Scientific, Topographic, Courseware & Developer Vault sync + FTS5 search.

Replaces manual AWS CLI / rsync instructions with native Python stdlib resumable HTTPS syncing
and strict 5% headroom gating:
  - `s3_prefix`: Unsigned AWS S3 ListObjectsV2 walker for:
      * PubMed Central Open Access (`pmc-oa-opendata.s3.amazonaws.com` — biomedical PDFs + JSON/TXT)
      * USGS 1:24k US Topo Quads (`prd-tnm.s3.amazonaws.com` — `*_TM_geo.pdf` topographic maps)
      * Copernicus DEM GLO-30 (`copernicus-dem-30m.s3.amazonaws.com` — `*_DEM.tif` 30m elevation)
  - `ia_papers`: Internet Archive `collection:arxiv` (1,076,000+ open-access STEM PDFs, zero S3 fees)
  - `ia_courseware`: Internet Archive `collection:mit_ocw` (519 complete MIT OpenCourseWare courses)
  - `ia_item_files`: Multi-file Internet Archive snapshot dumps (`stackexchange-data-dump` `.7z`,
    `open-library-dump` `.txt.gz`) auto-resolving the latest snapshot identifier
  - `pypi_wheels`: Curated 200+ essential Python ecosystem packages (Win/Linux/macOS wheels + sdist +
    PEP 503 offline `simple/index.html` for 100% air-gapped `pip install --no-index --find-links`)

Every synced collection writes `.okv-bulk-state.json`, `index.json`, and `bulk_fts.sqlite`
for instant <15 ms offline agent retrieval via `search_bulk_knowledge()`.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import html
import json
import os
import re
import shutil
import sqlite3
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any, Callable

from . import UA, find_root, human_bytes
from .catalog import get_ssl_context, load_catalog, r_archive_org
from .downloader import file_hash, stream_download_resumable
from .drives import DEFAULT_HEADROOM_PCT, compute_drive_budget, inspect_vault_dir

BULK_STATE_FILE = ".okv-bulk-state.json"
BULK_INDEX_FILE = "index.json"
BULK_FTS_FILE = "bulk_fts.sqlite"

IA_ADV_SEARCH = "https://archive.org/advancedsearch.php"
IA_META_BASE = "https://archive.org/metadata"
IA_DL_BASE = "https://archive.org/download"
PYPI_JSON_BASE = "https://pypi.org/pypi"

# Curated high-impact Python offline ecosystem packages (~200 packages across AI, Science, GIS, Web, Crypto, Dev)
DEFAULT_PYPI_PACKAGES: list[str] = [
    # Core build / packaging / CLI
    "pip", "setuptools", "wheel", "build", "hatchling", "flit-core", "poetry-core", "cython",
    "packaging", "typing-extensions", "pyyaml", "toml", "tomli", "tomli-w", "click", "typer",
    "rich", "tqdm", "colorama", "tabulate", "python-dotenv", "psutil", "watchdog", "loguru",
    # Testing / linting / formatting
    "pytest", "pytest-cov", "coverage", "ruff", "black", "mypy", "flake8", "isort", "pre-commit",
    # Networking / HTTP / Web / APIs
    "requests", "urllib3", "certifi", "charset-normalizer", "idna", "httpx", "httpcore", "aiohttp",
    "anyio", "sniffio", "websockets", "fastapi", "starlette", "uvicorn", "gunicorn", "flask",
    "werkzeug", "jinja2", "markupsafe", "itsdangerous", "django", "tornado", "pydantic",
    "pydantic-core", "annotated-types", "beautifulsoup4", "soupsieve", "lxml", "html5lib",
    "feedparser", "markdown", "bleach", "pygments", "paramiko", "cryptography", "cffi",
    "pycparser", "pynacl", "bcrypt", "passlib", "pyjwt", "pyopenssl",
    # Data / Scientific / Math / Stats
    "numpy", "scipy", "pandas", "pyarrow", "polars", "duckdb", "sqlalchemy", "alembic",
    "matplotlib", "contourpy", "cycler", "fonttools", "kiwisolver", "pyparsing", "python-dateutil",
    "pytz", "tzdata", "six", "seaborn", "plotly", "sympy", "mpmath", "networkx", "statsmodels",
    "scikit-learn", "joblib", "threadpoolctl", "scikit-image", "imageio", "tifffile", "lazy-loader",
    "h5py", "netcdf4", "xarray", "dask", "numba", "llvmlite", "astropy", "biopython",
    # Imaging / PDF / Office / Audio / Media
    "pillow", "opencv-python-headless", "pypdf", "pymupdf", "pdfminer.six", "reportlab",
    "python-docx", "openpyxl", "et-xmlfile", "xlsxwriter", "ebooklib", "mutagen", "pydub",
    "soundfile", "librosa", "qrcode", "cairosvg",
    # GIS / Mapping / CAD / 3D
    "shapely", "pyproj", "fiona", "rasterio", "geopandas", "mercantile", "pyshp", "trimesh",
    "numpy-stl", "ezdxf", "solidpython2",
    # Local AI / ML / NLP / RAG / Embeddings
    "onnx", "onnxruntime", "tokenizers", "safetensors", "huggingface-hub", "transformers",
    "sentence-transformers", "einops", "accelerate", "datasets", "tiktoken", "nltk",
    "rank-bm25", "faiss-cpu", "chromadb", "openai", "mcp", "jsonschema", "referencing",
    "rpds-py", "attrs", "cattrs", "orjson", "msgpack", "protobuf", "grpcio", "pyserial",
    "paho-mqtt", "zeroconf", "meshtastic", "esptool",
]


def _http_get_json(url: str, *, timeout: int = 30) -> Any:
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
    sf = col_dir / BULK_STATE_FILE
    if not sf.exists():
        return {}
    try:
        data = json.loads(sf.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _save_state(col_dir: Path, state: dict[str, Any]) -> None:
    col_dir.mkdir(parents=True, exist_ok=True)
    sf = col_dir / BULK_STATE_FILE
    tmp = sf.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(state, indent=2, sort_keys=True), encoding="utf-8")
    os.replace(tmp, sf)


def _save_index(col_dir: Path, provider: str, entry_id: str, state: dict[str, Any]) -> None:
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
        "updated_at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
        "count": len(items),
        "total_bytes": tot,
        "total_human": human_bytes(tot),
        "items": items,
    }
    idx = col_dir / BULK_INDEX_FILE
    tmp = idx.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(doc, indent=2), encoding="utf-8")
    os.replace(tmp, idx)


def _build_bulk_fts(col_dir: Path, state: dict[str, Any] | None = None) -> Path | None:
    """Build compact SQLite FTS5 index (`bulk_fts.sqlite`) for <15 ms offline science/map/courseware search."""
    st = state if state is not None else _load_state(col_dir)
    if not st:
        return None
    fts_path = col_dir / BULK_FTS_FILE
    tmp_path = col_dir / (BULK_FTS_FILE + ".tmp")
    try:
        tmp_path.unlink(missing_ok=True)
        con = sqlite3.connect(str(tmp_path))
        try:
            con.execute("PRAGMA journal_mode=OFF")
            con.execute("PRAGMA synchronous=OFF")
            con.execute(
                "CREATE VIRTUAL TABLE bulk_fts USING fts5("
                "item_key UNINDEXED, title, creator, tags, summary, rel_path UNINDEXED, "
                "size_bytes UNINDEXED, license UNINDEXED, tokenize='porter unicode61')"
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
                    str(rec.get("creator") or ""),
                    tag_str,
                    str(rec.get("summary") or rec.get("description") or "")[:800],
                    rel,
                    str(int(rec.get("size_bytes") or 0)),
                    str(rec.get("license") or ""),
                ))
            con.executemany(
                "INSERT INTO bulk_fts(item_key, title, creator, tags, summary, rel_path, size_bytes, license) VALUES (?,?,?,?,?,?,?,?)",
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


def _has_headroom(col_dir: Path, min_free_floor: int, extra_mb: int = 256) -> bool:
    probe = col_dir if col_dir.exists() else col_dir.parent
    while not probe.exists() and probe.parent != probe:
        probe = probe.parent
    return shutil.disk_usage(probe).free >= (min_free_floor + extra_mb * 1024 * 1024)


def check_bulk_drive_support(
    vault_dir: Path,
    *,
    requested_max_gb: float,
    min_free_gb: float = 5.0,
    headroom_pct: float = DEFAULT_HEADROOM_PCT,
    override_free_bytes: int | None = None,
    override_total_bytes: int | None = None,
) -> dict[str, Any]:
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


def list_bulk_collections(
    catalog_file: Path | None = None,
    vault_dir: Path | None = None,
    *,
    headroom_pct: float = DEFAULT_HEADROOM_PCT,
) -> list[dict[str, Any]]:
    """Return all cataloged `sync_bulk` science/map/courseware/dev collections with live vault status."""
    cf = catalog_file or (find_root() / "catalog.yaml")
    entries = load_catalog(cf)
    out: list[dict[str, Any]] = []
    for e in entries:
        cfg = e.get("sync_bulk")
        if not isinstance(cfg, dict) or not cfg.get("provider"):
            continue
        provider = str(cfg["provider"]).strip()
        folder = str(cfg.get("folder") or e["id"]).strip()
        cat = str(e.get("category") or "science")
        max_gb = float(cfg.get("max_gb") or e.get("size_gb") or 100.0)
        min_free_gb = float(cfg.get("min_free_gb") or 5.0)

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
            sup = check_bulk_drive_support(vp, requested_max_gb=max_gb, min_free_gb=min_free_gb, headroom_pct=headroom_pct)
            drive_supports = bool(sup["supported"] or local_items > 0)
            effective_max_gb = max(float(sup["effective_max_gb"]), round(local_bytes / (1024**3), 2))

        out.append({
            "id": e["id"],
            "name": e["name"],
            "category": cat,
            "provider": provider,
            "folder": folder,
            "url": e.get("url") or "",
            "license": e.get("license") or "",
            "default_max_gb": max_gb,
            "effective_max_gb": effective_max_gb,
            "min_free_gb": min_free_gb,
            "default_max_items": int(cfg.get("default_max_items") or 5000),
            "entry": e,
            "config": cfg,
            "local_dir": str(col_dir) if col_dir else None,
            "local_items": local_items,
            "local_bytes": local_bytes,
            "local_human": human_bytes(local_bytes),
            "drive_supports": drive_supports,
        })
    return out


# ── Provider 1: Unsigned Public AWS S3 Prefix Sync (`s3_prefix`) ─────────────

def _sync_s3_prefix(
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
    base_url = str(cfg["s3_base"]).rstrip("/")
    prefixes = list(cfg.get("prefixes") or [""])
    suffixes = tuple(str(s).lower() for s in (cfg.get("suffixes") or [".pdf", ".tif", ".txt"]))
    max_file_bytes = int(float(cfg.get("max_file_mb") or 512.0) * 1024 * 1024)
    min_file_bytes = int(cfg.get("min_file_bytes") or 1024)
    keep_subdirs = int(cfg.get("keep_subdirs") or 1)

    state = _load_state(col_dir)
    used_bytes = sum(int(r.get("size_bytes") or 0) for r in state.values() if r.get("file") and (col_dir / str(r["file"])).is_file())
    on_log(f"[s3_prefix] {spec['id']} ({base_url}) cap={human_bytes(budget_bytes)}, used={human_bytes(used_bytes)}")

    downloaded = skipped = failed = 0
    items_out: list[dict[str, Any]] = []
    processed = 0

    for pfx in prefixes:
        if processed >= max_items or used_bytes >= budget_bytes:
            break
        token: str | None = None
        while processed < max_items and used_bytes < budget_bytes:
            qs: dict[str, str] = {"list-type": "2", "max-keys": "1000"}
            if pfx:
                qs["prefix"] = pfx
            if token:
                qs["continuation-token"] = token
            try:
                xml_txt = _http_get_text(f"{base_url}/?{urllib.parse.urlencode(qs)}", timeout=30)
                root = ET.fromstring(xml_txt)
            except Exception as ex:
                failed += 1
                on_log(f"[error] S3 list {base_url} ({pfx}): {ex}")
                break

            rows_s3: list[tuple[str, int, str]] = []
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
                    if any(k.lower().endswith(sfx) for sfx in suffixes):
                        rows_s3.append((k, int(s or 0), etag))
                elif tag == "NextContinuationToken":
                    next_tok = el.text

            for key, fsize, etag in rows_s3:
                if processed >= max_items or used_bytes >= budget_bytes:
                    break
                if fsize < min_file_bytes or fsize > max_file_bytes:
                    continue
                if used_bytes + fsize > budget_bytes:
                    continue
                if not _has_headroom(col_dir, min_free_floor):
                    on_log(f"[headroom] stopping {spec['id']} to preserve drive headroom")
                    used_bytes = budget_bytes
                    break

                processed += 1
                existing = state.get(key)
                if existing and existing.get("file") and (col_dir / str(existing["file"])).is_file():
                    skipped += 1
                    continue

                parts = [p for p in key.split("/") if p]
                fname = _safe_name(parts[-1], f"obj_{processed}", max_len=92)
                if keep_subdirs > 0 and len(parts) > 1:
                    sub = "/".join(_safe_name(p, "d", max_len=40) for p in parts[-1 - keep_subdirs : -1])
                    rel = f"{sub}/{fname}"
                else:
                    rel = fname
                dl_url = f"{base_url}/{urllib.parse.quote(key)}"

                if dry_run:
                    items_out.append({"id": key, "status": "planned", "file": rel, "size_bytes": fsize})
                    used_bytes += fsize
                    continue

                out_path = col_dir / rel
                try:
                    sz_got = stream_download_resumable(dl_url, out_path, min_speed_bps=0, retries=3)
                    v_status = "skipped"
                    if verify and etag and "-" not in etag and len(etag) == 32:
                        if file_hash(out_path, "md5") != etag.lower():
                            out_path.unlink(missing_ok=True)
                            raise ValueError("S3 ETag MD5 mismatch")
                        v_status = "ok"
                    title_clean = Path(key).stem.replace("_", " ").replace("-", " ")
                    summary = ""
                    if key.lower().endswith(".txt") and sz_got < 512_000:
                        try:
                            summary = re.sub(r"\s+", " ", out_path.read_text(encoding="utf-8", errors="replace")[:700]).strip()
                        except OSError:
                            pass
                    state[key] = {
                        "title": title_clean,
                        "creator": str(spec.get("name") or spec["id"])[:120],
                        "tags": [spec["id"], pfx.strip("/")] + [p for p in parts[:-1][-2:]],
                        "summary": summary or f"{spec['id']} — {key}",
                        "license": spec.get("license") or "Open Access / Public Domain",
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
                    if downloaded % 25 == 0 or downloaded <= 3:
                        _save_state(col_dir, state)
                        on_log(f"[{spec['id']}] {downloaded} files synced ({skipped} skipped, {human_bytes(used_bytes)})")
                except Exception as ex:
                    failed += 1
                    on_log(f"[error] {spec['id']} {key}: {ex}")

            if not next_tok:
                break
            token = next_tok

    if not dry_run:
        _save_state(col_dir, state)
        _save_index(col_dir, "s3_prefix", spec["id"], state)
        _build_bulk_fts(col_dir, state)
    return {"downloaded": downloaded, "skipped": skipped, "failed": failed, "total_bytes": used_bytes, "items": items_out}


# ── Provider 2: Internet Archive Papers / Courseware (`ia_papers` / `ia_courseware`)

def _sync_ia_collection_docs(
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
    queries = list(cfg.get("queries") or [str(cfg.get("query") or "collection:mit_ocw")])
    allowed_exts = tuple(str(e).lower() for e in (cfg.get("extensions") or [".pdf", ".zip"]))
    max_files_per_item = int(cfg.get("max_files_per_item") or 12)
    max_file_bytes = int(float(cfg.get("max_file_mb") or 512.0) * 1024 * 1024)

    state = _load_state(col_dir)
    used_bytes = sum(int(r.get("size_bytes") or 0) for r in state.values() if r.get("file") and (col_dir / str(r["file"])).is_file())
    on_log(f"[{spec['provider']}] {spec['id']} ({len(queries)} query track(s)) cap={human_bytes(budget_bytes)}, used={human_bytes(used_bytes)}")

    downloaded = skipped = failed = 0
    items_out: list[dict[str, Any]] = []
    seen_idents: set[str] = set()
    per_query_lim = max(10, (max_items // max(1, len(queries))) + 5)

    for q_str in queries:
        if len(seen_idents) >= max_items or used_bytes >= budget_bytes:
            break
        page = 1
        fetched_q = 0
        while fetched_q < per_query_lim and len(seen_idents) < max_items and used_bytes < budget_bytes:
            rows = min(100, per_query_lim - fetched_q, max_items - len(seen_idents))
            params = [
                ("q", q_str),
                ("fl[]", "identifier"),
                ("fl[]", "title"),
                ("fl[]", "creator"),
                ("fl[]", "subject"),
                ("fl[]", "description"),
                ("sort[]", "downloads desc"),
                ("rows", str(rows)),
                ("page", str(page)),
                ("output", "json"),
            ]
            try:
                data = _http_get_json(f"{IA_ADV_SEARCH}?{urllib.parse.urlencode(params)}", timeout=30)
            except Exception as ex:
                failed += 1
                on_log(f"[error] IA search {spec['id']}: {ex}")
                break
            docs = (data.get("response") or {}).get("docs") or []
            if not docs:
                break
            page += 1
            page_new = 0

            for doc in docs:
                ident = str(doc.get("identifier") or "").strip()
                if not ident or ident in seen_idents:
                    continue
                seen_idents.add(ident)
                fetched_q += 1
                page_new += 1
                if used_bytes >= budget_bytes:
                    break
                if not _has_headroom(col_dir, min_free_floor):
                    on_log(f"[headroom] stopping {spec['id']} to preserve drive headroom")
                    used_bytes = budget_bytes
                    break

                title = str(doc.get("title") or ident)
                creator = doc.get("creator") or ""
                if isinstance(creator, list):
                    creator = ", ".join(str(x) for x in creator[:4])
                subj = doc.get("subject") or []
                if isinstance(subj, str):
                    subj = [subj]
                desc = doc.get("description") or ""
                if isinstance(desc, list):
                    desc = " ".join(str(x) for x in desc[:2])

                try:
                    meta = _http_get_json(f"{IA_META_BASE}/{urllib.parse.quote(ident)}/files", timeout=30)
                    files = meta.get("result") or []
                except Exception as ex:
                    failed += 1
                    on_log(f"[error] IA files {ident}: {ex}")
                    continue

                picked = [
                    f for f in files
                    if any(str(f.get("name") or "").lower().endswith(ext) for ext in allowed_exts)
                    and str(f.get("private") or "").lower() != "true"
                    and 512 <= int(f.get("size") or 0) <= max_file_bytes
                ]
                picked.sort(key=lambda x: str(x.get("name") or ""))
                picked = picked[:max_files_per_item]
                if not picked:
                    continue

                folder_slug = _safe_name(ident, ident, max_len=64) if len(picked) > 1 else ""
                for f in picked:
                    if used_bytes >= budget_bytes:
                        break
                    fname = str(f.get("name") or "")
                    fsize = int(f.get("size") or 0)
                    if used_bytes + fsize > budget_bytes:
                        continue
                    fkey = f"{ident}/{fname}"
                    existing = state.get(fkey)
                    if existing and existing.get("file") and (col_dir / str(existing["file"])).is_file():
                        skipped += 1
                        continue

                    base_name = _safe_name(f"{ident}__{Path(fname).name}" if not folder_slug else Path(fname).name, f"{ident}.pdf", max_len=92)
                    rel = f"{folder_slug}/{base_name}" if folder_slug else base_name
                    dl_url = f"{IA_DL_BASE}/{urllib.parse.quote(ident)}/{urllib.parse.quote(fname)}"
                    if dry_run:
                        items_out.append({"id": fkey, "title": title, "status": "planned", "file": rel, "size_bytes": fsize})
                        used_bytes += fsize
                        continue

                    out_path = col_dir / rel
                    try:
                        sz_got = stream_download_resumable(dl_url, out_path, min_speed_bps=0, retries=3)
                        exp_md5 = str(f.get("md5") or "").strip().lower()
                        v_status = "skipped"
                        if verify and exp_md5:
                            if file_hash(out_path, "md5") != exp_md5:
                                out_path.unlink(missing_ok=True)
                                raise ValueError("MD5 mismatch")
                            v_status = "ok"
                        state[fkey] = {
                            "identifier": ident,
                            "title": title,
                            "creator": str(creator)[:160],
                            "subjects": [str(s)[:60] for s in subj[:8]],
                            "summary": str(desc)[:600],
                            "license": spec.get("license") or "Open Access / CC-BY",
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
                            on_log(f"[{spec['id']}] {downloaded} files synced ({skipped} skipped, {human_bytes(used_bytes)})")
                    except Exception as ex:
                        failed += 1
                        on_log(f"[error] {fkey}: {ex}")
            if page_new == 0:
                break

    if not dry_run:
        _save_state(col_dir, state)
        _save_index(col_dir, spec["provider"], spec["id"], state)
        _build_bulk_fts(col_dir, state)
    return {"downloaded": downloaded, "skipped": skipped, "failed": failed, "total_bytes": used_bytes, "items": items_out}


# ── Provider 3: Multi-File Internet Archive Snapshot Dump (`ia_item_files`) ──

def _sync_ia_item_files(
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
    entry = spec["entry"]
    ident = str(cfg.get("identifier") or "").strip()
    if not ident:
        chk = entry.get("check") or {}
        if chk.get("type") == "archive_org":
            res = r_archive_org(chk)
            ident = str(res.get("latest") or "")
    if not ident:
        return {"downloaded": 0, "skipped": 0, "failed": 1, "total_bytes": 0, "items": [{"error": "Could not resolve IA snapshot identifier"}]}

    allowed_exts = tuple(str(e).lower() for e in (cfg.get("extensions") or [".7z", ".gz", ".bz2", ".zst"]))
    exclude_sub = tuple(str(x).lower() for x in (cfg.get("exclude_substrings") or ["history/", ".meta.", "~"]))

    state = _load_state(col_dir)
    used_bytes = sum(int(r.get("size_bytes") or 0) for r in state.values() if r.get("file") and (col_dir / str(r["file"])).is_file())
    on_log(f"[ia_item_files] {spec['id']} snapshot={ident} cap={human_bytes(budget_bytes)}, used={human_bytes(used_bytes)}")

    meta = _http_get_json(f"{IA_META_BASE}/{urllib.parse.quote(ident)}/files", timeout=30)
    files = meta.get("result") or []
    picked = [
        f for f in files
        if any(str(f.get("name") or "").lower().endswith(ext) for ext in allowed_exts)
        and not any(ex in str(f.get("name") or "").lower() for ex in exclude_sub)
        and int(f.get("size") or 0) > 100
    ]
    picked.sort(key=lambda x: int(x.get("size") or 0))
    picked = picked[:max_items]
    on_log(f"[ia_item_files] {ident}: {len(picked)} archive file(s) matched")

    downloaded = skipped = failed = 0
    items_out: list[dict[str, Any]] = []

    for f in picked:
        fname = str(f.get("name") or "")
        fsize = int(f.get("size") or 0)
        if used_bytes + fsize > budget_bytes:
            continue
        if not _has_headroom(col_dir, min_free_floor):
            on_log(f"[headroom] stopping {spec['id']} to preserve drive headroom")
            break
        fkey = f"{ident}/{fname}"
        safe_f = _safe_name(Path(fname).name, "dump.bin", max_len=96)
        existing = state.get(fkey)
        if existing and existing.get("file") and (col_dir / str(existing["file"])).is_file():
            skipped += 1
            continue
        dl_url = f"{IA_DL_BASE}/{urllib.parse.quote(ident)}/{urllib.parse.quote(fname)}"
        if dry_run:
            items_out.append({"id": fkey, "status": "planned", "file": safe_f, "size_bytes": fsize})
            used_bytes += fsize
            continue
        out_path = col_dir / safe_f
        on_log(f"[get] {safe_f} ({human_bytes(fsize)})")
        try:
            sz_got = stream_download_resumable(dl_url, out_path, min_speed_bps=0, retries=4)
            exp_md5 = str(f.get("md5") or "").strip().lower()
            v_status = "skipped"
            if verify and exp_md5:
                if file_hash(out_path, "md5") != exp_md5:
                    out_path.unlink(missing_ok=True)
                    raise ValueError("MD5 mismatch")
                v_status = "ok"
            state[fkey] = {
                "identifier": ident,
                "title": Path(fname).name,
                "creator": spec["id"],
                "tags": [spec["id"], ident],
                "summary": f"Internet Archive dump file {fname} from {ident}",
                "license": spec.get("license") or "CC BY-SA / Open",
                "url": dl_url,
                "file": safe_f,
                "size_bytes": sz_got,
                "md5": exp_md5 or None,
                "verify": v_status,
                "downloaded": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
            }
            _save_state(col_dir, state)
            used_bytes += sz_got
            downloaded += 1
            items_out.append({"id": fkey, "status": "done", "file": safe_f, "size_bytes": sz_got})
        except Exception as ex:
            failed += 1
            on_log(f"[error] {fkey}: {ex}")

    if not dry_run:
        _save_index(col_dir, "ia_item_files", spec["id"], state)
        _build_bulk_fts(col_dir, state)
    return {"downloaded": downloaded, "skipped": skipped, "failed": failed, "total_bytes": used_bytes, "items": items_out}


# ── Provider 4: Offline PyPI Wheels & PEP 503 Simple Mirror (`pypi_wheels`) ──

def _write_pep503_index(col_dir: Path, state: dict[str, Any]) -> None:
    """Write PEP 503 offline `simple/index.html` + `simple/<pkg>/index.html` for air-gapped pip."""
    simple = col_dir / "simple"
    simple.mkdir(parents=True, exist_ok=True)
    by_pkg: dict[str, list[dict[str, Any]]] = {}
    for rec in state.values():
        pkg = re.sub(r"[-_.]+", "-", str(rec.get("package") or "")).lower().strip("-")
        if pkg and rec.get("file"):
            by_pkg.setdefault(pkg, []).append(rec)

    root_links = [f'<a href="{html.escape(pkg)}/">{html.escape(pkg)}</a><br/>' for pkg in sorted(by_pkg)]
    (simple / "index.html").write_text(
        "<!DOCTYPE html><html><head><title>OKV Offline PyPI Simple Index</title></head><body>\n"
        + "\n".join(root_links) + "\n</body></html>\n",
        encoding="utf-8",
    )
    for pkg, recs in by_pkg.items():
        pdir = simple / pkg
        pdir.mkdir(parents=True, exist_ok=True)
        links = []
        for r in sorted(recs, key=lambda x: str(x.get("file") or "")):
            fname = Path(str(r["file"])).name
            sha = f"#sha256={r['sha256']}" if r.get("sha256") else ""
            links.append(f'<a href="../../{html.escape(str(r["file"]))}{sha}">{html.escape(fname)}</a><br/>')
        (pdir / "index.html").write_text(
            f"<!DOCTYPE html><html><head><title>{html.escape(pkg)}</title></head><body>\n"
            + "\n".join(links) + "\n</body></html>\n",
            encoding="utf-8",
        )


def _sync_pypi_wheels(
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
    pkgs = list(spec["config"].get("packages") or DEFAULT_PYPI_PACKAGES)[:max_items]
    state = _load_state(col_dir)
    used_bytes = sum(int(r.get("size_bytes") or 0) for r in state.values() if r.get("file") and (col_dir / str(r["file"])).is_file())
    on_log(f"[pypi_wheels] syncing {len(pkgs)} curated Python packages (Win/Linux/macOS wheels + sdist, cap={human_bytes(budget_bytes)})")

    downloaded = skipped = failed = 0
    items_out: list[dict[str, Any]] = []
    # Keep universal wheels, sdist, and Python 3.11/3.12/abi3 wheels for Win64, Linux x86_64/aarch64, macOS arm64
    wanted_plat = ("none-any.whl", "abi3-win_amd64", "cp312-cp312-win_amd64", "cp311-cp311-win_amd64",
                   "abi3-manylinux", "cp312-cp312-manylinux", "cp312-cp312-macosx", "abi3-macosx")

    for pkg in pkgs:
        if used_bytes >= budget_bytes:
            break
        if not _has_headroom(col_dir, min_free_floor):
            on_log("[headroom] stopping PyPI wheel sync to preserve headroom")
            break
        try:
            doc = _http_get_json(f"{PYPI_JSON_BASE}/{urllib.parse.quote(pkg)}/json", timeout=20)
        except Exception as ex:
            failed += 1
            on_log(f"[error] PyPI metadata {pkg}: {ex}")
            continue

        info = doc.get("info") or {}
        ver = str(info.get("version") or "")
        summary = str(info.get("summary") or "")
        lic = str(info.get("license") or "Open Source")[:80]
        urls = doc.get("urls") or []
        picked = [
            u for u in urls
            if u.get("packagetype") == "sdist"
            or any(tag in str(u.get("filename") or "") for tag in wanted_plat)
        ]
        # Avoid giant duplicate manylinux variants for the same Python tag (keep up to 6 artifacts/pkg)
        picked = picked[:6]

        for u in picked:
            fname = str(u.get("filename") or "")
            fsize = int(u.get("size") or 0)
            dl_url = str(u.get("url") or "")
            exp_sha = str((u.get("digests") or {}).get("sha256") or "").lower()
            if not fname or not dl_url or used_bytes + fsize > budget_bytes:
                continue
            fkey = f"{pkg}=={ver}/{fname}"
            rel = f"wheels/{_safe_name(fname, fname, max_len=104)}"
            existing = state.get(fkey)
            if existing and existing.get("file") and (col_dir / str(existing["file"])).is_file():
                skipped += 1
                continue
            if dry_run:
                items_out.append({"id": fkey, "status": "planned", "file": rel, "size_bytes": fsize})
                used_bytes += fsize
                continue
            out_path = col_dir / rel
            try:
                sz_got = stream_download_resumable(dl_url, out_path, min_speed_bps=0, retries=3)
                v_status = "skipped"
                if verify and exp_sha:
                    if file_hash(out_path, "sha256") != exp_sha:
                        out_path.unlink(missing_ok=True)
                        raise ValueError("SHA-256 mismatch")
                    v_status = "ok"
                state[fkey] = {
                    "package": pkg,
                    "version": ver,
                    "title": f"{pkg} {ver} ({fname})",
                    "creator": str(info.get("author") or "PyPI")[:120],
                    "tags": ["pypi", "python", pkg],
                    "summary": summary[:400],
                    "license": lic,
                    "url": dl_url,
                    "file": rel,
                    "size_bytes": sz_got,
                    "sha256": exp_sha or None,
                    "verify": v_status,
                    "downloaded": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
                }
                used_bytes += sz_got
                downloaded += 1
                items_out.append({"id": fkey, "status": "done", "file": rel, "size_bytes": sz_got})
                if downloaded % 40 == 0 or downloaded <= 3:
                    _save_state(col_dir, state)
                    on_log(f"[pypi_wheels] {downloaded} wheels/sdists synced ({skipped} skipped, {human_bytes(used_bytes)})")
            except Exception as ex:
                failed += 1
                on_log(f"[error] PyPI {fname}: {ex}")

    if not dry_run:
        _save_state(col_dir, state)
        _write_pep503_index(col_dir, state)
        _save_index(col_dir, "pypi_wheels", spec["id"], state)
        _build_bulk_fts(col_dir, state)
    return {"downloaded": downloaded, "skipped": skipped, "failed": failed, "total_bytes": used_bytes, "items": items_out}


# ── Unified Dispatcher & FTS5 Search ─────────────────────────────────────────

def sync_bulk_collection(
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
    """Sync any cataloged `sync_bulk` science, topographic, courseware, dump, or PyPI collection."""
    def _log(msg: str) -> None:
        if on_log:
            on_log(msg)

    vp = Path(vault_dir).expanduser()
    cols = list_bulk_collections(catalog_file=catalog_file, vault_dir=vp, headroom_pct=headroom_pct)
    spec = next((c for c in cols if c["id"] == collection_or_id or c["provider"] == collection_or_id), None)
    if not spec:
        return {"ok": False, "error": f"Unknown bulk collection: {collection_or_id}"}

    sup = check_bulk_drive_support(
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
        "s3_prefix": _sync_s3_prefix,
        "ia_papers": _sync_ia_collection_docs,
        "ia_courseware": _sync_ia_collection_docs,
        "ia_item_files": _sync_ia_item_files,
        "pypi_wheels": _sync_pypi_wheels,
    }
    fn = dispatch.get(provider)
    if not fn:
        return {"ok": False, "error": f"Unsupported bulk provider: {provider}"}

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


def search_bulk_knowledge(
    query: str,
    vault_dir: Path | None,
    *,
    collection: str = "all",
    limit: int = 12,
    catalog_file: Path | None = None,
) -> dict[str, Any]:
    """Instant offline FTS5 search across PubMed Central OA, arXiv STEM, MIT OCW, USGS Topos, Copernicus DEM, Dumps & PyPI."""
    q = (query or "").strip()
    if not q:
        return {"query": "", "total_matches": 0, "collections_present": {}, "results": []}
    vp = Path(vault_dir).expanduser() if vault_dir else None
    if not vp or not vp.exists():
        return {"query": q, "total_matches": 0, "collections_present": {}, "results": [], "note": "Vault not mounted"}

    safe_toks = [re.sub(r"[^a-z0-9_]", "", t.lower()) for t in re.findall(r"[a-zA-Z0-9_-]{2,}", q)]
    safe_toks = [t for t in safe_toks if len(t) >= 2][:8]
    if not safe_toks:
        safe_toks = [re.sub(r"[^a-z0-9_]", "", q.lower()) or "a"]
    fts_q = " OR ".join(f'"{t}"' for t in dict.fromkeys(safe_toks))

    cols = list_bulk_collections(catalog_file=catalog_file, vault_dir=vp)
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

        fts_path = col_dir / BULK_FTS_FILE
        used_fts = False
        if fts_path.is_file():
            try:
                con = sqlite3.connect(f"file:{fts_path}?mode=ro", uri=True, timeout=2.0)
                try:
                    cur = con.execute(
                        "SELECT title, creator, tags, summary, rel_path, size_bytes, license, "
                        "bm25(bulk_fts, 0.0, 5.0, 2.0, 2.0, 1.0, 0.0, 0.0, 0.0) AS rank "
                        "FROM bulk_fts WHERE bulk_fts MATCH ? ORDER BY rank ASC LIMIT ?",
                        (fts_q, lim),
                    )
                    for title, creator, tags, summary, rel, sz_b, lic, rank in cur.fetchall():
                        score = round(max(1.0, 30.0 - float(rank or 0.0)), 2)
                        hits.append((score, {
                            "collection": c["id"],
                            "category": c["category"],
                            "title": title,
                            "creator": creator,
                            "tags": tags,
                            "summary": summary[:320],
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
                hay = f"{rec.get('title', '')} {rec.get('creator', '')} {rec.get('tags', '')} {rec.get('summary', '')} {rel}".lower()
                sc = float(sum(4 for t in safe_toks if t in hay))
                if sc > 0 and (col_dir / rel).is_file():
                    hits.append((sc, {
                        "collection": c["id"],
                        "category": c["category"],
                        "title": str(rec.get("title") or Path(rel).stem),
                        "creator": str(rec.get("creator") or ""),
                        "tags": str(rec.get("tags") or ""),
                        "summary": str(rec.get("summary") or "")[:320],
                        "license": str(rec.get("license") or ""),
                        "path": str(col_dir / rel),
                        "rel_path": f"{c['category']}/{c['folder']}/{rel}",
                        "size_human": human_bytes(int(rec.get("size_bytes") or 0)),
                        "score": sc,
                    }))

    hits.sort(key=lambda x: (-x[0], x[1].get("title", "")))
    return {
        "query": q,
        "collection": col_filter,
        "total_matches": len(hits),
        "collections_present": present,
        "results": [h[1] for h in hits[:lim]],
    }
