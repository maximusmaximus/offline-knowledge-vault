"""Sophisticated SQLite3 + FTS5 relational vault database & direct no-DB search engine.

Supports two search modes seamlessly:
  1. Installed SQLite database (`vault.db`): normalized schema with FTS5 Porter-stemmed
     BM25 search, extracted & typed links, topic tags, cross-item relationship graph,
     snapshot history, update cadence metrics, local file state, local document text index,
     and user collections/bookmarks.
  2. Direct search (`direct_search`): searches `catalog.yaml`, `status/status.json`, and
     optional local files purely in memory with zero database installation required.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import os
import re
import sqlite3
import urllib.parse
from pathlib import Path
from typing import Any

from . import CATEGORY_TITLES, DEFAULT_DB_NAME, TIERS, entry_bytes, human_bytes
from .catalog import is_entry_downloadable, load_catalog, load_state, short_cadence
from .metrics import compute_metrics, load_history, load_metrics, update_history

SCHEMA_VERSION = 3
URL_RX = re.compile(r"https?://[^\s<>\"'\)\],;]+")

SCHEMA_SQL = """
PRAGMA journal_mode=WAL;
PRAGMA foreign_keys=ON;

CREATE TABLE IF NOT EXISTS meta (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS entries (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    category TEXT NOT NULL,
    category_title TEXT NOT NULL,
    publisher TEXT,
    format TEXT,
    format_norm TEXT,
    url TEXT,
    latest_url TEXT,
    snapshot_seen TEXT,
    latest_snapshot TEXT,
    latest_date TEXT,
    size_gb REAL,
    size_bytes INTEGER,
    resolved_size_bytes INTEGER,
    effective_bytes INTEGER,
    cadence TEXT,
    cadence_bucket TEXT,
    expected_interval_days REAL,
    avg_update_days REAL,
    median_update_days REAL,
    update_interval_source TEXT,
    observed_snapshots INTEGER DEFAULT 0,
    observed_intervals INTEGER DEFAULT 0,
    next_expected_date TEXT,
    cycle_pct REAL,
    avg_label TEXT,
    refresh TEXT,
    checksum_desc TEXT,
    checksum_url TEXT,
    sha256_published TEXT,
    meta4_url TEXT,
    license TEXT,
    license_family TEXT,
    verified_on TEXT,
    status TEXT DEFAULT 'unknown',
    age_days INTEGER,
    flag TEXT,
    notes TEXT,
    size_note TEXT,
    check_type TEXT,
    check_json TEXT,
    is_downloadable INTEGER DEFAULT 0,
    tiers_csv TEXT,
    tags_csv TEXT
);

CREATE INDEX IF NOT EXISTS idx_entries_category ON entries(category);
CREATE INDEX IF NOT EXISTS idx_entries_format ON entries(format_norm);
CREATE INDEX IF NOT EXISTS idx_entries_license ON entries(license_family);
CREATE INDEX IF NOT EXISTS idx_entries_status ON entries(status);
CREATE INDEX IF NOT EXISTS idx_entries_cadence ON entries(cadence_bucket);
CREATE INDEX IF NOT EXISTS idx_entries_bytes ON entries(effective_bytes);

CREATE TABLE IF NOT EXISTS entry_tiers (
    entry_id TEXT NOT NULL REFERENCES entries(id) ON DELETE CASCADE,
    tier INTEGER NOT NULL,
    PRIMARY KEY (entry_id, tier)
);
CREATE INDEX IF NOT EXISTS idx_entry_tiers_tier ON entry_tiers(tier);

CREATE TABLE IF NOT EXISTS entry_links (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    entry_id TEXT NOT NULL REFERENCES entries(id) ON DELETE CASCADE,
    link_type TEXT NOT NULL,
    label TEXT NOT NULL,
    url TEXT NOT NULL,
    domain TEXT,
    UNIQUE(entry_id, link_type, url)
);
CREATE INDEX IF NOT EXISTS idx_entry_links_entry ON entry_links(entry_id);
CREATE INDEX IF NOT EXISTS idx_entry_links_type ON entry_links(link_type);
CREATE INDEX IF NOT EXISTS idx_entry_links_domain ON entry_links(domain);

CREATE TABLE IF NOT EXISTS entry_tags (
    entry_id TEXT NOT NULL REFERENCES entries(id) ON DELETE CASCADE,
    tag TEXT NOT NULL,
    PRIMARY KEY (entry_id, tag)
);
CREATE INDEX IF NOT EXISTS idx_entry_tags_tag ON entry_tags(tag);

CREATE TABLE IF NOT EXISTS entry_relations (
    source_id TEXT NOT NULL REFERENCES entries(id) ON DELETE CASCADE,
    target_id TEXT NOT NULL REFERENCES entries(id) ON DELETE CASCADE,
    relation_type TEXT NOT NULL,
    weight REAL NOT NULL DEFAULT 1.0,
    reason TEXT,
    PRIMARY KEY (source_id, target_id, relation_type)
);
CREATE INDEX IF NOT EXISTS idx_rel_source ON entry_relations(source_id);
CREATE INDEX IF NOT EXISTS idx_rel_target ON entry_relations(target_id);

CREATE TABLE IF NOT EXISTS snapshot_history (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    entry_id TEXT NOT NULL REFERENCES entries(id) ON DELETE CASCADE,
    version TEXT NOT NULL,
    observed_date TEXT,
    exact_date INTEGER DEFAULT 0,
    size_bytes INTEGER,
    source TEXT,
    UNIQUE(entry_id, version)
);
CREATE INDEX IF NOT EXISTS idx_hist_entry ON snapshot_history(entry_id);

CREATE TABLE IF NOT EXISTS local_files (
    entry_id TEXT NOT NULL REFERENCES entries(id) ON DELETE CASCADE,
    vault_path TEXT NOT NULL,
    rel_path TEXT,
    version TEXT,
    file_date TEXT,
    size_bytes INTEGER,
    hash_algo TEXT,
    hash_value TEXT,
    verify_status TEXT,
    downloaded_at TEXT,
    is_stale INTEGER DEFAULT 0,
    exists_on_disk INTEGER DEFAULT 1,
    PRIMARY KEY (entry_id, vault_path)
);

CREATE TABLE IF NOT EXISTS local_documents (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    vault_path TEXT NOT NULL,
    entry_id TEXT,
    rel_path TEXT NOT NULL,
    title TEXT NOT NULL,
    doc_type TEXT NOT NULL,
    size_bytes INTEGER DEFAULT 0,
    modified_at TEXT,
    excerpt TEXT,
    content TEXT,
    UNIQUE(vault_path, rel_path)
);

CREATE TABLE IF NOT EXISTS saved_collections (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL UNIQUE,
    description TEXT,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS collection_items (
    collection_id INTEGER NOT NULL REFERENCES saved_collections(id) ON DELETE CASCADE,
    entry_id TEXT NOT NULL REFERENCES entries(id) ON DELETE CASCADE,
    added_at TEXT NOT NULL,
    note TEXT,
    PRIMARY KEY (collection_id, entry_id)
);

CREATE VIRTUAL TABLE IF NOT EXISTS entries_fts USING fts5(
    id UNINDEXED,
    name,
    category_title,
    publisher,
    format,
    license,
    cadence,
    refresh,
    notes,
    tags,
    urls,
    tokenize='porter unicode61'
);

CREATE TABLE IF NOT EXISTS agent_skills (
    skill_id TEXT PRIMARY KEY,
    kind TEXT NOT NULL,
    entry_id TEXT,
    name TEXT NOT NULL,
    category TEXT NOT NULL,
    format TEXT,
    book_prefix TEXT,
    safety_level TEXT NOT NULL DEFAULT 'standard',
    safety_note TEXT,
    installed INTEGER DEFAULT 0,
    local_path TEXT,
    triggers_csv TEXT,
    tool_recipes_json TEXT,
    sql_recipe TEXT,
    prompt_tiny TEXT,
    prompt_compact TEXT,
    prompt_full TEXT,
    tiers_csv TEXT
);
CREATE INDEX IF NOT EXISTS idx_skills_kind ON agent_skills(kind);
CREATE INDEX IF NOT EXISTS idx_skills_cat ON agent_skills(category);
CREATE INDEX IF NOT EXISTS idx_skills_entry ON agent_skills(entry_id);

CREATE VIRTUAL TABLE IF NOT EXISTS skills_fts USING fts5(
    skill_id UNINDEXED,
    kind UNINDEXED,
    entry_id UNINDEXED,
    name,
    category,
    triggers,
    prompt_text,
    tokenize='porter unicode61'
);

CREATE VIRTUAL TABLE IF NOT EXISTS documents_fts USING fts5(
    doc_id UNINDEXED,
    entry_id UNINDEXED,
    title,
    rel_path,
    doc_type,
    content,
    tokenize='porter unicode61'
);
"""


def _norm_format(fmt: str | None) -> str:
    if not fmt:
        return "other"
    f = fmt.lower().strip()
    if "zim" in f:
        return "zim"
    if "gguf" in f:
        return "gguf"
    if "pmtiles" in f:
        return "pmtiles"
    if "osm.pbf" in f or f == "pbf":
        return "osm.pbf"
    if "mwm" in f:
        return "mwm"
    if "obf" in f:
        return "obf"
    if "apk" in f:
        return "apk"
    if "pdf" in f:
        return "pdf"
    if "epub" in f:
        return "epub"
    if "iso" in f:
        return "iso"
    if "xml" in f:
        return "xml"
    if "json" in f:
        return "json"
    if "tar" in f or "zip" in f or "7z" in f or "gz" in f or "bz2" in f:
        return "archive"
    if "binary" in f or "installer" in f or "software" in f:
        return "software"
    return f.split()[0][:20]


def _norm_license(lic: str | None) -> str:
    if not lic:
        return "Other"
    l = lic.lower()
    if "public domain" in l or "cc0" in l or "unlicense" in l:
        return "Public Domain / CC0"
    if "cc by-sa" in l:
        return "CC BY-SA"
    if "cc by" in l:
        return "CC BY"
    if "odbl" in l:
        return "ODbL"
    if "apache" in l:
        return "Apache-2.0"
    if "mit" in l:
        return "MIT"
    if "gpl" in l or "agpl" in l or "lgpl" in l:
        return "GPL/LGPL"
    if "gemma" in l or "llama" in l:
        return "Model Terms"
    if "bsd" in l:
        return "BSD"
    return "Other / Mixed"


def _domain(url: str) -> str:
    try:
        return urllib.parse.urlparse(url).netloc.lower()
    except Exception:
        return ""


def extract_entry_links(e: dict, row: dict | None = None) -> list[dict[str, str]]:
    """Extract every typed, deduplicated URL associated with a catalog entry."""
    links: list[dict[str, str]] = []
    seen: set[tuple[str, str]] = set()
    r = row or {}
    chk = e.get("check") or {}
    ctype = chk.get("type", "none")

    def add(link_type: str, label: str, url: str | None) -> None:
        if not url:
            return
        u = str(url).strip().rstrip(".,;)")
        if not u.startswith(("http://", "https://")):
            return
        key = (link_type, u)
        if key in seen:
            return
        seen.add(key)
        links.append({"link_type": link_type, "label": label, "url": u, "domain": _domain(u)})

    primary = e.get("url")
    live_url = r.get("url")
    if live_url and live_url != primary:
        add("latest_download", "Latest Live URL", live_url)
    add("primary", "Catalog URL", primary)

    if r.get("checksum_url"):
        add("checksum", "Checksum Sidecar", r["checksum_url"])
    if r.get("meta4"):
        add("metalink", "Kiwix Metalink (.meta4)", r["meta4"])
    if ctype == "kiwix":
        dir_url = f"https://download.kiwix.org/zim/{chk['dir']}/"
        add("directory", f"Kiwix Directory ({chk['dir']})", dir_url)
        target_zim = live_url or (primary if str(primary).endswith(".zim") else None)
        if target_zim:
            add("checksum", "SHA-256 Sidecar", target_zim + ".sha256")
            add("checksum_md5", "MD5 Sidecar", target_zim + ".md5")
            add("metalink", "Metalink (.meta4)", target_zim + ".meta4")
            add("torrent", "BitTorrent (.torrent)", target_zim + ".torrent")
    elif ctype in ("github_release", "github_release_asset") and chk.get("repo"):
        add("repository", f"GitHub Repo ({chk['repo']})", f"https://github.com/{chk['repo']}")
        add("releases", "GitHub Releases", f"https://github.com/{chk['repo']}/releases")
        if r.get("release_url"):
            add("release_page", "Latest Release Page", r["release_url"])
    elif ctype == "huggingface" and chk.get("repo"):
        add("repository", f"Hugging Face Model ({chk['repo']})", f"https://huggingface.co/{chk['repo']}")
        add("files", "Model Files Tree", f"https://huggingface.co/{chk['repo']}/tree/main")
    elif ctype == "dirlist" and chk.get("url"):
        add("directory", "Upstream Directory Listing", chk["url"])
    elif ctype == "omaps":
        add("directory", "Organic Maps Mirror", "https://omaps.webfreak.org/maps/")
    elif ctype == "geofabrik":
        add("directory", "Geofabrik Index", "https://download.geofabrik.de/")
    elif ctype == "protomaps":
        add("directory", "Protomaps Builds JSON", "https://build-metadata.protomaps.dev/builds.json")

    if chk.get("checksum_suffix") and primary and str(primary).startswith("http"):
        add("checksum", f"Checksum ({chk['checksum_suffix']})", str(primary) + str(chk["checksum_suffix"]))

    # Inline URLs mentioned in notes, cadence, cadence_source, refresh, checksum
    for field in ("cadence_source", "notes", "refresh", "cadence", "checksum", "size_note"):
        val = e.get(field)
        if isinstance(val, str) and "http" in val:
            for m in URL_RX.findall(val):
                add("reference", f"Mentioned in {field}", m)

    return links


def extract_entry_tags(e: dict) -> list[str]:
    """Generate clean, deterministic faceted tags for an entry."""
    tags: set[str] = {e["category"], _norm_format(e.get("format"))}
    for t in (e.get("tiers") or []):
        tags.add(f"kit-{t}gb" if t < 1000 else f"kit-{t // 1000}tb")
    blob = " ".join(
        str(e.get(k) or "") for k in ("id", "name", "publisher", "notes", "format")
    ).lower()
    keywords = {
        "wikipedia": "wikipedia",
        "wiktionary": "dictionary",
        "wikivoyage": "travel",
        "medicine": "medicine",
        "medical": "medicine",
        "first-aid": "first-aid",
        "first aid": "first-aid",
        "water": "water",
        "food": "food",
        "canning": "food",
        "survival": "survival",
        "disaster": "emergency",
        "emergency": "emergency",
        "repair": "repair",
        "ifixit": "repair",
        "stackexchange": "qa",
        "stack exchange": "qa",
        "stack overflow": "programming",
        "python": "programming",
        "linux": "linux",
        "windows": "windows",
        "android": "android",
        "debian": "linux",
        "map": "maps",
        "osm": "openstreetmap",
        "openstreetmap": "openstreetmap",
        "gutenberg": "books",
        "textbook": "textbooks",
        "khan": "education",
        "kiwix": "kiwix",
        "llama": "llm",
        "gemma": "llm",
        "qwen": "llm",
        "smollm": "llm",
        "ollama": "llm",
        "gguf": "llm",
        "nopic": "no-images",
        "mini": "compact",
        "maxi": "with-images",
        "military": "field-manual",
        "radio": "radio",
        "solar": "energy",
        "agriculture": "agriculture",
        "garden": "agriculture",
    }
    for needle, tag in keywords.items():
        if needle in blob:
            tags.add(tag)
    if is_entry_downloadable(e):
        tags.add("auto-download")
    else:
        tags.add("manual")
    return sorted(tags)


def _variant_stem(eid: str) -> str:
    stem = re.sub(r"-(maxi|nopic|mini|top\d*m?|top|100|simple|windows|linux|apk|gguf)$", "", eid)
    stem = re.sub(r"-(maxi|nopic|mini|top\d*m?|top)$", "", stem)
    return stem


def compute_relations(entries: list[dict]) -> list[tuple[str, str, str, float, str]]:
    """Build cross-item relationships (variants, required runtimes/readers, topic peers)."""
    rels: list[tuple[str, str, str, float, str]] = []
    seen: set[tuple[str, str, str]] = set()
    ids = {e["id"] for e in entries}

    def add(src: str, dst: str, rtype: str, weight: float, reason: str) -> None:
        if src == dst or src not in ids or dst not in ids:
            return
        k = (src, dst, rtype)
        if k not in seen:
            seen.add(k)
            rels.append((src, dst, rtype, weight, reason))

    # 1. Size/format variants sharing a stem (e.g. wikipedia-en-maxi <-> wikipedia-en-mini)
    by_stem: dict[str, list[dict]] = {}
    for e in entries:
        st = _variant_stem(e["id"])
        if len(st) >= 4:
            by_stem.setdefault(st, []).append(e)
    for st, group in by_stem.items():
        if 2 <= len(group) <= 10:
            for a in group:
                for b in group:
                    if a["id"] != b["id"]:
                        add(a["id"], b["id"], "variant", 3.0, f"Alternate variant of {st}")

    # 2. Reader / runtime tool links
    for e in entries:
        fn = _norm_format(e.get("format"))
        eid = e["id"]
        if fn == "zim":
            for tool in ("kiwix-tools", "kiwix-tools-windows", "kiwix-apps", "kiwix-android-apk"):
                if tool in ids:
                    add(eid, tool, "requires_tool", 2.5, "Opened / served by Kiwix")
        elif fn == "gguf":
            for tool in ("llama-cpp-windows", "llama-cpp-linux"):
                if tool in ids:
                    add(eid, tool, "requires_tool", 2.8, "Executed offline by llama.cpp harness")
        elif fn == "pmtiles":
            for tool in ("pmtiles-cli", "pmtiles-cli-windows"):
                if tool in ids:
                    add(eid, tool, "requires_tool", 2.5, "Served / extracted by go-pmtiles")
        elif fn == "mwm":
            if "organic-maps-apk" in ids:
                add(eid, "organic-maps-apk", "requires_tool", 2.5, "Navigated offline with Organic Maps")

    # 3. Topic siblings within category (top 5 by shared tags/tokens, kept compact)
    tags_map = {e["id"]: set(extract_entry_tags(e)) - {"auto-download", "manual", "zim", "with-images"} for e in entries}
    by_cat: dict[str, list[dict]] = {}
    for e in entries:
        by_cat.setdefault(e["category"], []).append(e)
    for cat, group in by_cat.items():
        for a in group:
            ta = tags_map[a["id"]]
            scored: list[tuple[float, str, str]] = []
            for b in group:
                if a["id"] == b["id"]:
                    continue
                shared = sorted((ta & tags_map[b["id"]]) - {cat})
                if len(shared) >= 2:
                    scored.append((float(len(shared)), b["id"], ", ".join(shared[:4])))
            scored.sort(key=lambda x: (-x[0], x[1]))
            for w, bid, reason in scored[:5]:
                add(a["id"], bid, "related", min(2.0, 0.5 * w), f"Shared topics: {reason}")

    return rels


def _read_local_excerpt(path: Path, max_chars: int = 12000) -> tuple[str, str]:
    """Extract lightweight searchable text from local text/md/html/pdf/zim files."""
    ext = path.suffix.lower()
    if ext in (".md", ".txt", ".csv", ".tsv", ".json", ".yaml", ".yml", ".xml", ".log"):
        try:
            text = path.read_text(encoding="utf-8", errors="replace")[:max_chars]
            excerpt = re.sub(r"\s+", " ", text[:300]).strip()
            return excerpt, text
        except Exception:
            return "", ""
    if ext in (".html", ".htm"):
        try:
            raw = path.read_text(encoding="utf-8", errors="replace")[: max_chars * 2]
            raw = re.sub(r"<(script|style)[^>]*>.*?</\1>", " ", raw, flags=re.S | re.I)
            text = re.sub(r"<[^>]+>", " ", raw)
            text = re.sub(r"\s+", " ", text).strip()[:max_chars]
            return text[:300], text
        except Exception:
            return "", ""
    if ext == ".pdf":
        # Extract printable ASCII / literal strings heuristically without heavy deps
        try:
            raw_b = path.read_bytes()[:256_000]
            strings = re.findall(rb"\(([\x20-\x7e]{4,120})\)", raw_b)
            text = " ".join(s.decode("latin-1", "ignore") for s in strings[:400])[:max_chars]
            return text[:280] or f"PDF document ({human_bytes(path.stat().st_size)})", text
        except Exception:
            return "", ""
    return f"{ext.lstrip('.').upper()} archive ({human_bytes(path.stat().st_size)})", path.stem.replace("_", " ").replace("-", " ")


def build_database(
    db_path: Path,
    *,
    catalog_file: Path,
    status_file: Path | None = None,
    history_file: Path | None = None,
    metrics_file: Path | None = None,
    vault_dirs: list[Path] | None = None,
    index_local_docs: bool = True,
    max_local_docs: int = 100000,
) -> dict[str, Any]:
    """Build or atomically rebuild the SQLite FTS5 vault database."""
    entries = load_catalog(catalog_file)
    status_data: dict[str, Any] = {}
    if status_file and status_file.exists():
        try:
            status_data = json.loads(status_file.read_text(encoding="utf-8"))
        except Exception:
            status_data = {}
    status_rows = status_data.get("rows") or []
    row_map = {r["id"]: r for r in status_rows}

    hist = load_history(history_file) if (history_file and history_file.exists()) else {}
    hist = update_history(hist, entries, status_rows)

    metrics = load_metrics(metrics_file) if (metrics_file and metrics_file.exists()) else {}
    if not metrics.get("entries"):
        metrics = compute_metrics(entries, status_rows, hist)
    em_map = metrics.get("entries", {})

    db_path.parent.mkdir(parents=True, exist_ok=True)
    # Preserve existing user collections across rebuilds
    preserved_cols: list[tuple[str, str, str, list[tuple[str, str, str]]]] = []
    if db_path.exists():
        try:
            old_conn = sqlite3.connect(str(db_path))
            for cid, cname, cdesc, ccreated in old_conn.execute(
                "SELECT id, name, description, created_at FROM saved_collections"
            ):
                items = list(
                    old_conn.execute(
                        "SELECT entry_id, added_at, note FROM collection_items WHERE collection_id=?",
                        (cid,),
                    )
                )
                preserved_cols.append((cname, cdesc or "", ccreated, items))
            old_conn.close()
        except Exception:
            pass

    tmp_db = db_path.with_suffix(".db.tmp")
    if tmp_db.exists():
        tmp_db.unlink()

    conn = sqlite3.connect(str(tmp_db))
    conn.executescript(SCHEMA_SQL)

    cat_sha = hashlib.sha256(catalog_file.read_bytes()).hexdigest()[:16]
    built_at = dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")

    link_count = 0
    tag_count = 0
    hist_count = 0

    with conn:
        for e in entries:
            eid = e["id"]
            r = row_map.get(eid, {})
            em = em_map.get(eid, {})
            cat = e["category"]
            cat_title = CATEGORY_TITLES.get(cat, cat)
            fmt = e.get("format") or ""
            fmt_norm = _norm_format(fmt)
            lic = e.get("license") or ""
            lic_fam = _norm_license(lic)
            chk = e.get("check") or {}
            tiers = sorted(set(e.get("tiers") or []))
            tags = extract_entry_tags(e)
            links = extract_entry_links(e, r)

            eb = entry_bytes(e)
            res_b = r.get("size")
            eff_b = int(e["size_bytes"]) if e.get("size_bytes") else (int(res_b) if res_b else (int(eb) if eb else None))

            conn.execute(
                """
                INSERT INTO entries (
                    id, name, category, category_title, publisher, format, format_norm,
                    url, latest_url, snapshot_seen, latest_snapshot, latest_date,
                    size_gb, size_bytes, resolved_size_bytes, effective_bytes,
                    cadence, cadence_bucket, expected_interval_days, avg_update_days,
                    median_update_days, update_interval_source, observed_snapshots,
                    observed_intervals, next_expected_date, cycle_pct, avg_label,
                    refresh, checksum_desc, checksum_url, sha256_published, meta4_url,
                    license, license_family, verified_on, status, age_days, flag,
                    notes, size_note, check_type, check_json, is_downloadable,
                    tiers_csv, tags_csv
                ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                """,
                (
                    eid,
                    e["name"],
                    cat,
                    cat_title,
                    e.get("publisher"),
                    fmt,
                    fmt_norm,
                    e.get("url"),
                    r.get("url") or e.get("url"),
                    str(e.get("snapshot_seen") or ""),
                    str(r.get("latest") or e.get("snapshot_seen") or ""),
                    r.get("date") or em.get("latest_date"),
                    e.get("size_gb"),
                    int(e["size_bytes"]) if e.get("size_bytes") is not None else None,
                    int(res_b) if res_b is not None else None,
                    eff_b,
                    e.get("cadence"),
                    em.get("cadence_bucket") or short_cadence(e.get("cadence")),
                    em.get("expected_interval_days"),
                    em.get("avg_update_days"),
                    em.get("median_update_days"),
                    em.get("source") or "unknown",
                    em.get("observed_snapshots", 0),
                    em.get("observed_intervals", 0),
                    em.get("next_expected_date"),
                    em.get("cycle_pct"),
                    em.get("avg_label") or short_cadence(e.get("cadence")),
                    e.get("refresh"),
                    e.get("checksum"),
                    r.get("checksum_url"),
                    r.get("sha256"),
                    r.get("meta4"),
                    lic,
                    lic_fam,
                    str(e.get("verified_on") or ""),
                    r.get("status") or ("manual" if chk.get("type") == "none" else "unknown"),
                    em.get("age_days") if em.get("age_days") is not None else r.get("age_days"),
                    r.get("flag") or "",
                    e.get("notes") or "",
                    e.get("size_note") or "",
                    chk.get("type", "none"),
                    json.dumps(chk, sort_keys=True),
                    1 if is_entry_downloadable(e) else 0,
                    ",".join(str(t) for t in tiers),
                    ",".join(tags),
                ),
            )
            for t in tiers:
                conn.execute("INSERT OR IGNORE INTO entry_tiers (entry_id, tier) VALUES (?,?)", (eid, int(t)))
            for lk in links:
                conn.execute(
                    "INSERT OR IGNORE INTO entry_links (entry_id, link_type, label, url, domain) VALUES (?,?,?,?,?)",
                    (eid, lk["link_type"], lk["label"], lk["url"], lk["domain"]),
                )
                link_count += 1
            for tg in tags:
                conn.execute("INSERT OR IGNORE INTO entry_tags (entry_id, tag) VALUES (?,?)", (eid, tg))
                tag_count += 1
            for ev in hist.get(eid, []):
                conn.execute(
                    """
                    INSERT OR IGNORE INTO snapshot_history (entry_id, version, observed_date, exact_date, size_bytes, source)
                    VALUES (?,?,?,?,?,?)
                    """,
                    (
                        eid,
                        str(ev.get("version") or ""),
                        ev.get("date"),
                        1 if ev.get("exact_date") else 0,
                        ev.get("size"),
                        ev.get("source"),
                    ),
                )
                hist_count += 1

            all_urls_text = " ".join(lk["url"] for lk in links)
            conn.execute(
                """
                INSERT INTO entries_fts (id, name, category_title, publisher, format, license, cadence, refresh, notes, tags, urls)
                VALUES (?,?,?,?,?,?,?,?,?,?,?)
                """,
                (
                    eid,
                    e["name"],
                    cat_title,
                    e.get("publisher") or "",
                    fmt,
                    lic,
                    e.get("cadence") or "",
                    e.get("refresh") or "",
                    f"{e.get('notes') or ''} {e.get('size_note') or ''}".strip(),
                    " ".join(tags + [eid.replace("-", " ").replace("_", " ")]),
                    all_urls_text,
                ),
            )

        relations = compute_relations(entries)
        conn.executemany(
            "INSERT OR IGNORE INTO entry_relations (source_id, target_id, relation_type, weight, reason) VALUES (?,?,?,?,?)",
            relations,
        )

        # Index local vault state & readable local documents
        local_count = 0
        doc_count = 0
        valid_ids = {e["id"] for e in entries}
        for vdir in (vault_dirs or []):
            vp = Path(vdir).expanduser().resolve()
            if not vp.exists():
                continue
            st = load_state(vp)
            rel_to_entry: dict[str, str] = {}
            for eid, rec in st.items():
                if eid not in valid_ids:
                    continue
                rel = str(rec.get("file") or "").replace("\\", "/")
                full = vp / rel if rel else None
                exists = bool(full and full.exists())
                fsize = full.stat().st_size if exists and full and full.is_file() else rec.get("size_bytes")
                algo = "sha256" if "sha256" in rec else ("md5" if "md5" in rec else None)
                hval = rec.get(algo) if algo else None
                live_r = row_map.get(eid, {})
                stale = 0
                if live_r.get("status") == "ok":
                    if live_r.get("latest") and rec.get("version") and str(live_r["latest"]) != str(rec["version"]):
                        stale = 1
                    elif live_r.get("date") and rec.get("date") and str(rec["date"]) < str(live_r["date"]):
                        stale = 1
                conn.execute(
                    """
                    INSERT OR REPLACE INTO local_files
                    (entry_id, vault_path, rel_path, version, file_date, size_bytes, hash_algo, hash_value, verify_status, downloaded_at, is_stale, exists_on_disk)
                    VALUES (?,?,?,?,?,?,?,?,?,?,?,?)
                    """,
                    (
                        eid, str(vp), rel, str(rec.get("version") or ""), rec.get("date"),
                        fsize, algo, hval, rec.get("verify") or "unknown", rec.get("downloaded"),
                        stale, 1 if exists else 0,
                    ),
                )
                local_count += 1
                if rel:
                    rel_to_entry[rel] = eid

            if index_local_docs:
                indexable = {".md", ".txt", ".html", ".htm", ".pdf", ".zim", ".epub", ".gguf", ".pmtiles", ".mwm"}
                skip_dirs = {".git", "__pycache__", "node_modules", "runtime", "site", "assets"}
                for dirpath, dirnames, filenames in os.walk(vp):
                    dirnames[:] = [d for d in dirnames if d not in skip_dirs and not d.startswith(".")]
                    for fn in filenames:
                        fp = Path(dirpath) / fn
                        if fp.suffix.lower() not in indexable or fp.name.startswith("."):
                            continue
                        if doc_count >= max(1, int(max_local_docs)):
                            break
                        try:
                            rel = fp.relative_to(vp).as_posix()
                            stat = fp.stat()
                            mtime = dt.datetime.fromtimestamp(stat.st_mtime, tz=dt.timezone.utc).isoformat(timespec="seconds")
                            excerpt, content = _read_local_excerpt(fp)
                            cur = conn.execute(
                                """
                                INSERT OR IGNORE INTO local_documents
                                (vault_path, entry_id, rel_path, title, doc_type, size_bytes, modified_at, excerpt, content)
                                VALUES (?,?,?,?,?,?,?,?,?)
                                """,
                                (str(vp), rel_to_entry.get(rel), rel, fp.stem, fp.suffix.lower().lstrip("."), stat.st_size, mtime, excerpt, content),
                            )
                            doc_id = cur.lastrowid
                            if doc_id:
                                conn.execute(
                                    "INSERT INTO documents_fts (doc_id, entry_id, title, rel_path, doc_type, content) VALUES (?,?,?,?,?,?)",
                                    (doc_id, rel_to_entry.get(rel) or "", fp.stem, rel, fp.suffix.lower().lstrip("."), content),
                                )
                                doc_count += 1
                        except Exception:
                            continue

        # Restore preserved user collections
        for cname, cdesc, ccreated, items in preserved_cols:
            cur = conn.execute(
                "INSERT OR IGNORE INTO saved_collections (name, description, created_at) VALUES (?,?,?)",
                (cname, cdesc, ccreated),
            )
            cid = cur.lastrowid
            if cid:
                for eid, added_at, note in items:
                    if eid in valid_ids:
                        conn.execute(
                            "INSERT OR IGNORE INTO collection_items (collection_id, entry_id, added_at, note) VALUES (?,?,?,?)",
                            (cid, eid, added_at, note),
                        )

        # Index custom agent skills (item + domain + database) into agent_skills + skills_fts
        from .skills import build_skill_pack
        primary_vault = next((Path(d).expanduser().resolve() for d in (vault_dirs or []) if Path(d).expanduser().exists()), None)
        tiers_by_entry = {e["id"]: ",".join(str(t) for t in sorted(set(e.get("tiers") or []))) for e in entries}
        full_pack = build_skill_pack(
            entries,
            model_ref="all-catalog",
            kit=None,
            vault_dir=primary_vault,
            entry_ids=[e["id"] for e in entries],
            status_rows=status_rows,
            metrics=metrics,
        )
        skill_count = 0
        for sk in full_pack["skills"]:
            tcsv = tiers_by_entry.get(sk.get("entry_id") or "", "2,64,256,1000,4000")
            tr_csv = ",".join(sk.get("triggers") or [])
            conn.execute(
                """
                INSERT OR REPLACE INTO agent_skills (
                    skill_id, kind, entry_id, name, category, format, book_prefix,
                    safety_level, safety_note, installed, local_path, triggers_csv,
                    tool_recipes_json, sql_recipe, prompt_tiny, prompt_compact, prompt_full, tiers_csv
                ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                """,
                (
                    sk["skill_id"], sk["kind"], sk.get("entry_id"), sk["name"], sk["category"],
                    sk.get("format"), sk.get("book_prefix"), sk.get("safety_level", "standard"),
                    sk.get("safety_note") or "", 1 if sk.get("installed") else 0, sk.get("local_path"),
                    tr_csv, json.dumps(sk.get("tool_recipes") or []), sk.get("sql_recipe") or "",
                    sk.get("prompt_tiny") or "", sk.get("prompt_compact") or "", sk.get("prompt_full") or "",
                    tcsv,
                ),
            )
            conn.execute(
                "INSERT INTO skills_fts (skill_id, kind, entry_id, name, category, triggers, prompt_text) VALUES (?,?,?,?,?,?,?)",
                (
                    sk["skill_id"], sk["kind"], sk.get("entry_id") or "", sk["name"],
                    sk["category"], " ".join(sk.get("triggers") or []), sk.get("prompt_full") or "",
                ),
            )
            skill_count += 1

        # Summarize multi-file state manifests (.okv-bulk/media/3d/ia-state.json) without crawling 400k+ files
        synced_asset_count = 0
        synced_asset_bytes = 0
        synced_collections: dict[str, dict[str, int]] = {}
        state_filenames = (
            ".okv-bulk-state.json",
            ".okv-media-state.json",
            ".okv-3d-state.json",
            ".okv-ia-state.json",
        )
        state_skip = {".git", "__pycache__", "node_modules", "runtime", "app", "site", "lan"}
        for vdir in (vault_dirs or []):
            vp = Path(vdir).expanduser().resolve()
            if not vp.exists():
                continue
            for dirpath, dirnames, filenames in os.walk(vp):
                # Limit recursion depth to 4 levels so exFAT walks finish in milliseconds
                rel_depth = len(Path(dirpath).relative_to(vp).parts)
                if rel_depth >= 4:
                    dirnames[:] = []
                else:
                    dirnames[:] = [d for d in dirnames if d not in state_skip and not d.startswith(".")]
                for sf in filenames:
                    if sf not in state_filenames:
                        continue
                    sfp = Path(dirpath) / sf
                    try:
                        sdata = json.loads(sfp.read_text(encoding="utf-8"))
                    except Exception:
                        continue
                    if not isinstance(sdata, dict):
                        continue
                    col_key = sfp.parent.relative_to(vp).as_posix()
                    n_ok = 0
                    b_ok = 0
                    for rec in sdata.values():
                        if isinstance(rec, dict) and (rec.get("file") or rec.get("rel_path") or rec.get("path")):
                            n_ok += 1
                            b_ok += int(rec.get("size_bytes") or 0)
                    if n_ok > 0:
                        synced_asset_count += n_ok
                        synced_asset_bytes += b_ok
                        synced_collections[col_key] = {"items": n_ok, "bytes": b_ok}

        meta_items = {
            "schema_version": str(SCHEMA_VERSION),
            "built_at": built_at,
            "catalog_sha": cat_sha,
            "checked_at": str(status_data.get("checked_at") or ""),
            "entry_count": str(len(entries)),
            "link_count": str(link_count),
            "tag_count": str(tag_count),
            "relation_count": str(len(relations)),
            "history_count": str(hist_count),
            "local_file_count": str(local_count),
            "local_doc_count": str(doc_count),
            "synced_asset_count": str(synced_asset_count),
            "synced_asset_bytes": str(synced_asset_bytes),
            "synced_collections_json": json.dumps(synced_collections),
            "skill_count": str(skill_count),
            "metrics_summary_json": json.dumps(metrics.get("summary", {})),
            "metrics_categories_json": json.dumps(metrics.get("categories", {})),
        }
        conn.executemany("INSERT OR REPLACE INTO meta (key, value) VALUES (?,?)", list(meta_items.items()))

    # Belt-and-suspenders: carry over any legacy vector/image tables if present inside `db_path`
    # (new vaults store vectors persistently in `vault_vectors.sqlite`, separate from `vault.db`).
    if db_path.exists():
        legacy_tables = (
            "vault_images",
            "vault_images_fts",
            "vault_images_vec",
            "vault_text_vec",
            "vault_text_vec_fts",
            "vault_vector_meta",
        )
        try:
            probe_c = sqlite3.connect(str(db_path))
            existing_t = {
                str(r[0])
                for r in probe_c.execute("SELECT name FROM sqlite_master WHERE type IN ('table')")
            }
            probe_c.close()
            to_copy = [t for t in legacy_tables if t in existing_t]
            if to_copy:
                from .image_search import IMAGE_INDEX_SCHEMA
                from .vector_db import VECTOR_SCHEMA
                conn.executescript(IMAGE_INDEX_SCHEMA)
                conn.executescript(VECTOR_SCHEMA)
                conn.execute("ATTACH DATABASE ? AS _old_vec_db", (str(db_path),))
                try:
                    with conn:
                        for t in to_copy:
                            cols = [str(r[1]) for r in conn.execute(f"PRAGMA _old_vec_db.table_info({t})").fetchall()]
                            if not cols:
                                continue
                            col_csv = ", ".join(cols)
                            conn.execute(f"INSERT OR REPLACE INTO main.{t} ({col_csv}) SELECT {col_csv} FROM _old_vec_db.{t}")
                finally:
                    conn.execute("DETACH DATABASE _old_vec_db")
        except Exception:
            pass

    conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    conn.execute("PRAGMA journal_mode=DELETE")
    conn.close()
    os.replace(tmp_db, db_path)
    return {
        "db_path": str(db_path),
        "db_size_bytes": db_path.stat().st_size,
        "built_at": built_at,
        "entries": len(entries),
        "links": link_count,
        "tags": tag_count,
        "relations": len(relations),
        "history": hist_count,
        "local_files": local_count,
        "local_docs": doc_count,
        "synced_assets": synced_asset_count,
        "synced_asset_bytes": synced_asset_bytes,
        "skills": skill_count,
    }


def _safe_fts_query(q: str) -> str:
    """Convert a user query into safe SQLite FTS5 syntax while preserving quoted phrases and AND/OR/NOT."""
    q = q.strip()
    if not q:
        return ""
    # Allow explicit boolean/phrase queries when balanced quotes exist
    if '"' in q and q.count('"') % 2 == 0:
        tokens = re.findall(r'"[^"]+"|\S+', q)
    else:
        tokens = re.findall(r"[A-Za-z0-9_.-]+", q)
    parts: list[str] = []
    for tok in tokens:
        if tok.upper() in ("AND", "OR", "NOT") and parts:
            parts.append(tok.upper())
        elif tok.startswith('"') and tok.endswith('"'):
            parts.append(tok)
        else:
            # Split hyphenated/dotted tokens (`zimgit-water`, `llama.cpp`, `first-aid`)
            # to match SQLite FTS5 unicode61 tokenization instead of concatenating them.
            for sub in re.findall(r"[A-Za-z0-9_]+", tok):
                if sub:
                    parts.append(f"{sub}*")
    while parts and parts[-1] in ("AND", "OR", "NOT"):
        parts.pop()
    return " ".join(parts)


class VaultDatabase:
    """Read/write query layer for `vault.db`."""

    def __init__(self, db_path: Path):
        self.db_path = Path(db_path)

    def exists(self) -> bool:
        return self.db_path.exists() and self.db_path.stat().st_size > 0

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path), timeout=15)
        conn.row_factory = sqlite3.Row
        return conn

    def get_meta(self) -> dict[str, Any]:
        with self._connect() as conn:
            rows = dict(conn.execute("SELECT key, value FROM meta").fetchall())
        out: dict[str, Any] = dict(rows)
        for k in ("entry_count", "link_count", "tag_count", "relation_count", "history_count", "local_file_count", "local_doc_count", "skill_count"):
            if k in out:
                out[k] = int(out[k])
        if "metrics_summary_json" in out:
            out["metrics_summary"] = json.loads(out.pop("metrics_summary_json"))
        if "metrics_categories_json" in out:
            out["metrics_categories"] = json.loads(out.pop("metrics_categories_json"))
        out["db_path"] = str(self.db_path)
        out["db_size_bytes"] = self.db_path.stat().st_size
        return out

    def get_facets(self) -> dict[str, Any]:
        with self._connect() as conn:
            cats = [
                dict(r)
                for r in conn.execute(
                    "SELECT category AS key, category_title AS label, COUNT(*) AS count, "
                    "COALESCE(SUM(effective_bytes), 0) AS total_bytes, "
                    "ROUND(AVG(CASE WHEN update_interval_source='observed' THEN avg_update_days END), 1) AS avg_obs_days "
                    "FROM entries GROUP BY category ORDER BY count DESC"
                )
            ]
            fmts = [
                dict(r)
                for r in conn.execute(
                    "SELECT format_norm AS key, COUNT(*) AS count FROM entries GROUP BY format_norm ORDER BY count DESC"
                )
            ]
            lics = [
                dict(r)
                for r in conn.execute(
                    "SELECT license_family AS key, COUNT(*) AS count FROM entries GROUP BY license_family ORDER BY count DESC"
                )
            ]
            cads = [
                dict(r)
                for r in conn.execute(
                    "SELECT cadence_bucket AS key, COUNT(*) AS count FROM entries GROUP BY cadence_bucket ORDER BY count DESC"
                )
            ]
            statuses = [
                dict(r)
                for r in conn.execute(
                    "SELECT status AS key, COUNT(*) AS count FROM entries GROUP BY status ORDER BY count DESC"
                )
            ]
            tiers = [
                dict(r)
                for r in conn.execute(
                    "SELECT et.tier AS key, COUNT(*) AS count, COALESCE(SUM(e.effective_bytes), 0) AS total_bytes "
                    "FROM entry_tiers et JOIN entries e ON e.id = et.entry_id GROUP BY et.tier ORDER BY et.tier"
                )
            ]
            tags = [
                dict(r)
                for r in conn.execute(
                    "SELECT tag AS key, COUNT(*) AS count FROM entry_tags GROUP BY tag ORDER BY count DESC LIMIT 40"
                )
            ]
        return {
            "categories": cats,
            "formats": fmts,
            "licenses": lics,
            "cadences": cads,
            "statuses": statuses,
            "tiers": tiers,
            "tags": tags,
        }

    def search(
        self,
        query: str = "",
        *,
        category: str | None = None,
        tier: int | None = None,
        format_norm: str | None = None,
        license_family: str | None = None,
        cadence: str | None = None,
        status: str | None = None,
        tag: str | None = None,
        max_gb: float | None = None,
        min_gb: float | None = None,
        downloadable_only: bool = False,
        local_only: bool = False,
        stale_only: bool = False,
        sort: str = "relevance",
        limit: int = 200,
        offset: int = 0,
        include_links: bool = True,
        include_relations: bool = False,
        ids: list[str] | None = None,
    ) -> dict[str, Any]:
        where: list[str] = []
        params: list[Any] = []
        joins: list[str] = []
        select_extra = "0.0 AS rank, '' AS snippet"

        fts_q = _safe_fts_query(query) if query else ""
        if fts_q:
            joins.append("JOIN entries_fts f ON f.id = e.id")
            where.append("entries_fts MATCH ?")
            params.append(fts_q)
            select_extra = (
                "bm25(entries_fts, 0.0, 10.0, 4.0, 3.0, 2.0, 1.5, 1.0, 1.0, 4.0, 5.0, 1.0) AS rank, "
                "snippet(entries_fts, 8, '[', ']', '...', 24) AS snippet"
            )

        if ids:
            placeholders = ",".join("?" for _ in ids)
            where.append(f"e.id IN ({placeholders})")
            params.extend(ids)
        if category:
            where.append("e.category = ?")
            params.append(category)
        if tier is not None:
            joins.append("JOIN entry_tiers et ON et.entry_id = e.id")
            where.append("et.tier = ?")
            params.append(int(tier))
        if format_norm:
            where.append("e.format_norm = ?")
            params.append(format_norm)
        if license_family:
            where.append("e.license_family = ?")
            params.append(license_family)
        if cadence:
            where.append("e.cadence_bucket = ?")
            params.append(cadence)
        if status:
            where.append("e.status = ?")
            params.append(status)
        if tag:
            joins.append("JOIN entry_tags tg ON tg.entry_id = e.id")
            where.append("tg.tag = ?")
            params.append(tag)
        if max_gb is not None:
            where.append("e.effective_bytes IS NOT NULL AND e.effective_bytes <= ?")
            params.append(int(max_gb * 1e9))
        if min_gb is not None:
            where.append("e.effective_bytes IS NOT NULL AND e.effective_bytes >= ?")
            params.append(int(min_gb * 1e9))
        if downloadable_only:
            where.append("e.is_downloadable = 1")
        if local_only:
            where.append("EXISTS (SELECT 1 FROM local_files lf WHERE lf.entry_id = e.id AND lf.exists_on_disk = 1)")
        if stale_only:
            where.append("EXISTS (SELECT 1 FROM local_files lf WHERE lf.entry_id = e.id AND lf.is_stale = 1)")

        where_sql = ("WHERE " + " AND ".join(where)) if where else ""
        join_sql = " ".join(joins)

        order_map = {
            "relevance": "rank ASC, e.name ASC" if fts_q else "e.category ASC, e.name ASC",
            "name": "e.name ASC",
            "size_asc": "CASE WHEN e.effective_bytes IS NULL THEN 1 ELSE 0 END, e.effective_bytes ASC",
            "size_desc": "CASE WHEN e.effective_bytes IS NULL THEN 1 ELSE 0 END, e.effective_bytes DESC",
            "newest": "CASE WHEN e.age_days IS NULL THEN 1 ELSE 0 END, e.age_days ASC",
            "oldest": "CASE WHEN e.age_days IS NULL THEN 1 ELSE 0 END, e.age_days DESC",
            "fastest": "CASE WHEN e.avg_update_days IS NULL THEN 1 ELSE 0 END, e.avg_update_days ASC",
            "due": "CASE WHEN e.cycle_pct IS NULL THEN 1 ELSE 0 END, e.cycle_pct DESC",
        }
        order_sql = order_map.get(sort, order_map["relevance"])

        with self._connect() as conn:
            try:
                total = conn.execute(
                    f"SELECT COUNT(DISTINCT e.id) FROM entries e {join_sql} {where_sql}",
                    params,
                ).fetchone()[0]
                sql = (
                    f"SELECT DISTINCT e.*, {select_extra} "
                    f"FROM entries e {join_sql} {where_sql} "
                    f"ORDER BY {order_sql} LIMIT ? OFFSET ?"
                )
                rows = [dict(r) for r in conn.execute(sql, params + [int(limit), int(offset)]).fetchall()]
            except sqlite3.OperationalError:
                # Fallback LIKE match if unusual FTS punctuation caused syntax error
                if query:
                    like = f"%{query}%"
                    rows = [
                        dict(r)
                        for r in conn.execute(
                            "SELECT e.*, 0.0 AS rank, '' AS snippet FROM entries e "
                            "WHERE e.id LIKE ? OR e.name LIKE ? OR e.notes LIKE ? OR e.tags_csv LIKE ? "
                            "ORDER BY e.name ASC LIMIT ? OFFSET ?",
                            (like, like, like, like, int(limit), int(offset)),
                        ).fetchall()
                    ]
                    total = len(rows)
                else:
                    raise

            hit_ids = [r["id"] for r in rows]
            links_by_id: dict[str, list[dict]] = {}
            rels_by_id: dict[str, list[dict]] = {}
            local_by_id: dict[str, list[dict]] = {}
            if hit_ids:
                ph = ",".join("?" for _ in hit_ids)
                if include_links:
                    for lk in conn.execute(
                        f"SELECT entry_id, link_type, label, url, domain FROM entry_links WHERE entry_id IN ({ph}) ORDER BY id",
                        hit_ids,
                    ):
                        links_by_id.setdefault(lk["entry_id"], []).append(dict(lk))
                if include_relations:
                    for rl in conn.execute(
                        f"SELECT r.source_id, r.target_id, r.relation_type, r.weight, r.reason, e2.name AS target_name, e2.effective_bytes AS target_bytes, e2.category AS target_category "
                        f"FROM entry_relations r JOIN entries e2 ON e2.id = r.target_id "
                        f"WHERE r.source_id IN ({ph}) ORDER BY r.weight DESC",
                        hit_ids,
                    ):
                        rels_by_id.setdefault(rl["source_id"], []).append(dict(rl))
                for lf in conn.execute(
                    f"SELECT * FROM local_files WHERE entry_id IN ({ph})",
                    hit_ids,
                ):
                    local_by_id.setdefault(lf["entry_id"], []).append(dict(lf))

            for r in rows:
                r["tiers"] = [int(x) for x in r["tiers_csv"].split(",") if x]
                r["tags"] = [x for x in r["tags_csv"].split(",") if x]
                r["size_human"] = human_bytes(r.get("effective_bytes"))
                r["is_downloadable"] = bool(r.get("is_downloadable"))
                if include_links:
                    r["links"] = links_by_id.get(r["id"], [])
                if include_relations:
                    r["relations"] = rels_by_id.get(r["id"], [])
                r["local"] = local_by_id.get(r["id"], [])

            # Also search local documents when query is present
            doc_hits: list[dict] = []
            if fts_q:
                try:
                    doc_hits = [
                        dict(d)
                        for d in conn.execute(
                            "SELECT ld.id, ld.vault_path, ld.entry_id, ld.rel_path, ld.title, ld.doc_type, ld.size_bytes, ld.excerpt, "
                            "snippet(documents_fts, 5, '[', ']', '...', 24) AS snippet "
                            "FROM documents_fts JOIN local_documents ld ON ld.id = documents_fts.doc_id "
                            "WHERE documents_fts MATCH ? LIMIT 25",
                            (fts_q,),
                        ).fetchall()
                    ]
                except sqlite3.OperationalError:
                    doc_hits = []

        return {
            "mode": "sqlite-fts5",
            "query": query,
            "total": total,
            "returned": len(rows),
            "offset": offset,
            "limit": limit,
            "items": rows,
            "local_documents": doc_hits,
            "total_bytes": sum(r.get("effective_bytes") or 0 for r in rows),
        }

    def get_entry_detail(self, entry_id: str) -> dict[str, Any] | None:
        res = self.search(ids=[entry_id], limit=1, include_links=True, include_relations=True)
        if not res["items"]:
            return None
        item = res["items"][0]
        with self._connect() as conn:
            item["history"] = [
                dict(h)
                for h in conn.execute(
                    "SELECT version, observed_date, exact_date, size_bytes, source "
                    "FROM snapshot_history WHERE entry_id=? ORDER BY COALESCE(observed_date,''), version",
                    (entry_id,),
                ).fetchall()
            ]
            item["backlinks"] = [
                dict(b)
                for b in conn.execute(
                    "SELECT r.source_id AS id, e.name, r.relation_type, r.reason "
                    "FROM entry_relations r JOIN entries e ON e.id = r.source_id "
                    "WHERE r.target_id=? ORDER BY r.weight DESC LIMIT 20",
                    (entry_id,),
                ).fetchall()
            ]
        return item

    def pull_links(
        self,
        *,
        query: str = "",
        category: str | None = None,
        tier: int | None = None,
        link_types: list[str] | None = None,
        ids: list[str] | None = None,
    ) -> list[dict[str, Any]]:
        """Pull all matching links across catalog items with entry context."""
        res = self.search(query, category=category, tier=tier, ids=ids, limit=1000, include_links=True)
        allowed = set(link_types) if link_types else None
        out: list[dict[str, Any]] = []
        for item in res["items"]:
            for lk in item.get("links", []):
                if allowed and lk["link_type"] not in allowed:
                    continue
                out.append({
                    "entry_id": item["id"],
                    "entry_name": item["name"],
                    "category": item["category"],
                    "size_human": item["size_human"],
                    "latest_snapshot": item["latest_snapshot"],
                    "link_type": lk["link_type"],
                    "label": lk["label"],
                    "url": lk["url"],
                    "domain": lk["domain"],
                })
        return out

    # Collections / bookmarks
    def list_collections(self) -> list[dict[str, Any]]:
        with self._connect() as conn:
            cols = [dict(c) for c in conn.execute("SELECT * FROM saved_collections ORDER BY name").fetchall()]
            for c in cols:
                c["entry_ids"] = [
                    r[0]
                    for r in conn.execute(
                        "SELECT entry_id FROM collection_items WHERE collection_id=? ORDER BY added_at",
                        (c["id"],),
                    ).fetchall()
                ]
        return cols

    def save_collection(self, name: str, entry_ids: list[str], description: str = "") -> dict[str, Any]:
        now = dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")
        with self._connect() as conn:
            row = conn.execute("SELECT id FROM saved_collections WHERE name=?", (name,)).fetchone()
            if row:
                cid = row[0]
                conn.execute("UPDATE saved_collections SET description=? WHERE id=?", (description, cid))
                conn.execute("DELETE FROM collection_items WHERE collection_id=?", (cid,))
            else:
                cur = conn.execute(
                    "INSERT INTO saved_collections (name, description, created_at) VALUES (?,?,?)",
                    (name, description, now),
                )
                cid = cur.lastrowid
            for eid in dict.fromkeys(entry_ids):
                conn.execute(
                    "INSERT OR IGNORE INTO collection_items (collection_id, entry_id, added_at, note) VALUES (?,?,?,?)",
                    (cid, eid, now, ""),
                )
        return {"id": cid, "name": name, "description": description, "entry_ids": list(dict.fromkeys(entry_ids))}

    def delete_collection(self, name: str) -> bool:
        with self._connect() as conn:
            cur = conn.execute("DELETE FROM saved_collections WHERE name=?", (name,))
            return cur.rowcount > 0

    def search_skills(
        self,
        query: str = "",
        *,
        kind: str | None = None,
        category: str | None = None,
        limit: int = 50,
    ) -> list[dict[str, Any]]:
        """Query indexed custom agent skills via SQLite FTS5 `skills_fts`."""
        where: list[str] = []
        params: list[Any] = []
        joins = ""
        order = "s.kind ASC, s.category ASC, s.name ASC"
        fts_q = _safe_fts_query(query) if query else ""
        if fts_q:
            joins = "JOIN skills_fts f ON f.skill_id = s.skill_id"
            where.append("skills_fts MATCH ?")
            params.append(fts_q)
            order = "bm25(skills_fts, 0.0, 0.0, 0.0, 8.0, 4.0, 10.0, 2.0) ASC"
        if kind:
            where.append("s.kind = ?")
            params.append(kind)
        if category:
            where.append("s.category = ?")
            params.append(category)
        wsql = ("WHERE " + " AND ".join(where)) if where else ""
        with self._connect() as conn:
            try:
                rows = [
                    dict(r)
                    for r in conn.execute(
                        f"SELECT s.* FROM agent_skills s {joins} {wsql} ORDER BY {order} LIMIT ?",
                        params + [int(limit)],
                    ).fetchall()
                ]
            except sqlite3.OperationalError:
                return []
        for r in rows:
            r["triggers"] = [t for t in (r.get("triggers_csv") or "").split(",") if t]
            r["tool_recipes"] = json.loads(r.get("tool_recipes_json") or "[]")
            r["installed"] = bool(r.get("installed"))
        return rows

    def run_readonly_sql(self, sql: str, *, max_rows: int = 50) -> dict[str, Any]:
        """Execute a strictly read-only SELECT/WITH SQL query against `vault.db` (safe for AI agent tools)."""
        cleaned = sql.strip().rstrip(";").strip()
        if not cleaned:
            raise ValueError("Empty SQL query.")
        # Reject multiple statements and non-SELECT prefixes
        if ";" in cleaned:
            raise ValueError("Multiple SQL statements are not permitted.")
        if not re.match(r"^(?:SELECT|WITH)\b", cleaned, re.I):
            raise ValueError("Only read-only SELECT / WITH queries are permitted.")
        forbidden = re.search(
            r"\b(INSERT|UPDATE|DELETE|DROP|ALTER|CREATE|REPLACE|TRUNCATE|ATTACH|DETACH|PRAGMA|VACUUM|REINDEX|LOAD_EXTENSION)\b",
            cleaned,
            re.I,
        )
        if forbidden:
            raise ValueError(f"Forbidden SQL keyword in read-only mode: {forbidden.group(1).upper()}")

        allowed_actions = {
            sqlite3.SQLITE_SELECT,
            sqlite3.SQLITE_READ,
            sqlite3.SQLITE_FUNCTION,
        }
        # Recursive CTE / subquery support if exposed
        if hasattr(sqlite3, "SQLITE_RECURSIVE"):
            allowed_actions.add(sqlite3.SQLITE_RECURSIVE)

        def _authorizer(action, arg1, arg2, dbname, source):
            if action in allowed_actions:
                return sqlite3.SQLITE_OK
            return sqlite3.SQLITE_DENY

        uri = self.db_path.resolve().as_uri() + "?mode=ro"
        conn = sqlite3.connect(uri, uri=True, timeout=5)
        conn.row_factory = sqlite3.Row
        conn.set_authorizer(_authorizer)
        try:
            cur = conn.execute(cleaned)
            cols = [d[0] for d in (cur.description or [])]
            fetched = cur.fetchmany(max_rows + 1)
            truncated = len(fetched) > max_rows
            rows = [{k: row[k] for k in cols} for row in fetched[:max_rows]]
            return {"columns": cols, "row_count": len(rows), "truncated": truncated, "rows": rows}
        finally:
            conn.close()


# ----------------------------------------------------------------- direct (no-DB) search fallback

def direct_search(
    catalog_file: Path,
    query: str = "",
    *,
    status_file: Path | None = None,
    metrics_file: Path | None = None,
    local_dir: Path | None = None,
    category: str | None = None,
    tier: int | None = None,
    format_norm: str | None = None,
    license_family: str | None = None,
    cadence: str | None = None,
    status: str | None = None,
    tag: str | None = None,
    max_gb: float | None = None,
    min_gb: float | None = None,
    downloadable_only: bool = False,
    sort: str = "relevance",
    limit: int = 200,
    offset: int = 0,
    ids: list[str] | None = None,
) -> dict[str, Any]:
    """Search catalog directly in memory without creating or installing a SQLite database."""
    entries = load_catalog(catalog_file)
    status_rows: list[dict] = []
    if status_file and status_file.exists():
        try:
            status_rows = json.loads(status_file.read_text(encoding="utf-8")).get("rows") or []
        except Exception:
            pass
    row_map = {r["id"]: r for r in status_rows}
    metrics = load_metrics(metrics_file) if (metrics_file and metrics_file.exists()) else {}
    em_map = metrics.get("entries", {})
    state = load_state(local_dir) if (local_dir and local_dir.exists()) else {}

    terms = [t.lower() for t in re.findall(r"[A-Za-z0-9_.-]+", query)] if query else []
    want_ids = set(ids) if ids else None
    scored: list[tuple[float, dict[str, Any]]] = []

    for e in entries:
        eid = e["id"]
        if want_ids is not None and eid not in want_ids:
            continue
        if category and e["category"] != category:
            continue
        tiers = sorted(set(e.get("tiers") or []))
        if tier is not None and int(tier) not in tiers:
            continue
        fn = _norm_format(e.get("format"))
        if format_norm and fn != format_norm:
            continue
        lf = _norm_license(e.get("license"))
        if license_family and lf != license_family:
            continue
        r = row_map.get(eid, {})
        em = em_map.get(eid, {})
        cb = em.get("cadence_bucket") or short_cadence(e.get("cadence"))
        if cadence and cb != cadence:
            continue
        st_val = r.get("status") or ("manual" if (e.get("check") or {}).get("type") == "none" else "unknown")
        if status and st_val != status:
            continue
        tags = extract_entry_tags(e)
        if tag and tag not in tags:
            continue
        dl_ok = is_entry_downloadable(e)
        if downloadable_only and not dl_ok:
            continue
        eb = entry_bytes(e)
        eff_b = int(e["size_bytes"]) if e.get("size_bytes") else (int(r["size"]) if r.get("size") else (int(eb) if eb else None))
        if max_gb is not None and (eff_b is None or eff_b > max_gb * 1e9):
            continue
        if min_gb is not None and (eff_b is None or eff_b < min_gb * 1e9):
            continue

        links = extract_entry_links(e, r)
        score = 0.0
        if terms:
            name_l = e["name"].lower()
            id_l = eid.lower()
            notes_l = f"{e.get('notes') or ''} {e.get('publisher') or ''} {e.get('cadence') or ''} {' '.join(tags)}".lower()
            urls_l = " ".join(lk["url"].lower() for lk in links)
            matched_all = True
            for tm in terms:
                hit = 0.0
                if tm in id_l:
                    hit += 12.0
                if tm in name_l:
                    hit += 10.0
                if tm in notes_l:
                    hit += 4.0
                if tm in urls_l:
                    hit += 1.5
                if hit == 0.0:
                    matched_all = False
                    break
                score += hit
            if not matched_all:
                continue

        local_list = []
        if eid in state:
            rec = state[eid]
            local_list.append({
                "entry_id": eid,
                "vault_path": str(local_dir),
                "rel_path": rec.get("file"),
                "version": rec.get("version"),
                "verify_status": rec.get("verify"),
                "exists_on_disk": 1 if (local_dir and (local_dir / str(rec.get("file", ""))).exists()) else 0,
            })

        item = {
            "id": eid,
            "name": e["name"],
            "category": e["category"],
            "category_title": CATEGORY_TITLES.get(e["category"], e["category"]),
            "publisher": e.get("publisher"),
            "format": e.get("format"),
            "format_norm": fn,
            "url": e.get("url"),
            "latest_url": r.get("url") or e.get("url"),
            "snapshot_seen": str(e.get("snapshot_seen") or ""),
            "latest_snapshot": str(r.get("latest") or e.get("snapshot_seen") or ""),
            "latest_date": r.get("date") or em.get("latest_date"),
            "size_gb": e.get("size_gb"),
            "size_bytes": e.get("size_bytes"),
            "effective_bytes": eff_b,
            "size_human": human_bytes(eff_b),
            "cadence": e.get("cadence"),
            "cadence_bucket": cb,
            "avg_update_days": em.get("avg_update_days"),
            "update_interval_source": em.get("source") or "unknown",
            "observed_snapshots": em.get("observed_snapshots", 0),
            "observed_intervals": em.get("observed_intervals", 0),
            "next_expected_date": em.get("next_expected_date"),
            "cycle_pct": em.get("cycle_pct"),
            "avg_label": em.get("avg_label") or cb,
            "refresh": e.get("refresh"),
            "checksum_desc": e.get("checksum"),
            "license": e.get("license"),
            "license_family": lf,
            "verified_on": str(e.get("verified_on") or ""),
            "status": st_val,
            "age_days": em.get("age_days") if em.get("age_days") is not None else r.get("age_days"),
            "flag": r.get("flag") or "",
            "notes": e.get("notes") or "",
            "size_note": e.get("size_note") or "",
            "check_type": (e.get("check") or {}).get("type", "none"),
            "is_downloadable": dl_ok,
            "tiers": tiers,
            "tags": tags,
            "links": links,
            "local": local_list,
            "rank": -score,
        }
        scored.append((score, item))

    if sort == "name":
        scored.sort(key=lambda x: x[1]["name"].lower())
    elif sort == "size_asc":
        scored.sort(key=lambda x: (x[1]["effective_bytes"] is None, x[1]["effective_bytes"] or 0))
    elif sort == "size_desc":
        scored.sort(key=lambda x: (x[1]["effective_bytes"] is None, -(x[1]["effective_bytes"] or 0)))
    elif sort == "newest":
        scored.sort(key=lambda x: (x[1]["age_days"] is None, x[1]["age_days"] or 999999))
    elif sort == "fastest":
        scored.sort(key=lambda x: (x[1]["avg_update_days"] is None, x[1]["avg_update_days"] or 999999))
    else:
        scored.sort(key=lambda x: (-x[0], x[1]["category"], x[1]["name"].lower()))

    total = len(scored)
    page = [x[1] for x in scored[offset : offset + limit]]
    return {
        "mode": "direct-catalog",
        "query": query,
        "total": total,
        "returned": len(page),
        "offset": offset,
        "limit": limit,
        "items": page,
        "local_documents": [],
        "total_bytes": sum(x.get("effective_bytes") or 0 for x in page),
    }


def default_db_path(root: Path) -> Path:
    return root / DEFAULT_DB_NAME
