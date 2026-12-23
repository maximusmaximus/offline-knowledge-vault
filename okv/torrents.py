"""Drive-Adaptive Top Open Torrents Registry, Live Harvester, Knapsack Planner & Sync/Pruner.

Maintains a scored, strictly open-licensed catalog of top torrents across 8 major categories:
  1. Reference & Encyclopedias (15%)   5. Open-Weight AI Models (15%)
  2. Medical & Survival (15%)          6. Maps & GIS (10%)
  3. Open Science & Datasets (15%)     7. Rescue OS & FOSS Apps (10%)
  4. Books & Education (15%)           8. Audio, Film & 3D/Visual (5%)

Adapts automatically to any drive size (2 GB -> 16 TB+):
  - Small drives (<= 16 GB): 0% payload (stores lightweight <5 MB `.torrent`/magnet index only)
  - 64 GB -> 10% (max 2 GB/item, <= 5 payloads)
  - 256 GB -> 15% (max 12 GB/item, <= 12 payloads)
  - 1 TB -> 20% (max 60 GB/item, <= 30 payloads)
  - 4 TB -> 25% (max 250 GB/item, <= 80 payloads)
  - 8 TB -> 30% (max 500 GB/item, <= 150 payloads)
  - 16 TB+ -> 35% (max 1 TB/item, <= 250 payloads)

Always protects the strict 5% drive safety headroom, supports user `--torrent-pct` and custom
category weights, pins favorite torrents, upgrades same-family snapshots atomically, and uses
a 15-point hysteresis guard to prevent eviction thrashing.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import math
import os
import re
import shutil
import subprocess
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any, Callable

import yaml

from . import UA, find_root, human_bytes
from .catalog import get_ssl_context, load_catalog
from .drives import DEFAULT_HEADROOM_PCT, path_disk_info
from .pirateface import get_pirateface_models

TORRENTS_YAML = "torrents.yaml"
TORRENTS_STATUS_REL = Path("status") / "torrents.json"
TORRENTS_STATE_FILE = ".okv-torrents-state.json"
HYSTERESIS_MARGIN = 15.0

TORRENT_CATEGORIES: dict[str, dict[str, Any]] = {
    "reference": {"title": "Reference & Encyclopedias", "weight": 0.15},
    "medical_survival": {"title": "Medical & Survival", "weight": 0.15},
    "science": {"title": "Open Science & Datasets", "weight": 0.15},
    "books_education": {"title": "Books & Education", "weight": 0.15},
    "ai_models": {"title": "Open-Weight AI Models", "weight": 0.15},
    "maps_gis": {"title": "Maps & GIS", "weight": 0.10},
    "os_foss": {"title": "Rescue OS & FOSS Apps", "weight": 0.10},
    "media_3d": {"title": "Audio, Film & 3D/Visual", "weight": 0.05},
}

# Adaptive per-drive-size allocation table (sorted ascending by max_drive_gb)
DRIVE_TIER_PROFILES: tuple[dict[str, Any], ...] = (
    {
        "tier_id": "micro_2_16gb",
        "label": "2 GB – 16 GB (Metadata Index Only)",
        "max_drive_gb": 24.0,
        "pct": 0.0,
        "max_single_gb": 0.0,
        "max_count": 0,
        "mode": "metadata_only",
    },
    {
        "tier_id": "pocket_64gb",
        "label": "64 GB Pocket Drive",
        "max_drive_gb": 120.0,
        "pct": 0.10,
        "max_single_gb": 2.0,
        "max_count": 5,
        "mode": "adaptive",
    },
    {
        "tier_id": "household_256gb",
        "label": "256 GB Household Drive",
        "max_drive_gb": 480.0,
        "pct": 0.15,
        "max_single_gb": 12.0,
        "max_count": 12,
        "mode": "adaptive",
    },
    {
        "tier_id": "library_1tb",
        "label": "1 TB Library Drive",
        "max_drive_gb": 1800.0,
        "pct": 0.20,
        "max_single_gb": 60.0,
        "max_count": 30,
        "mode": "adaptive",
    },
    {
        "tier_id": "archive_4tb",
        "label": "4 TB Archive Drive",
        "max_drive_gb": 5500.0,
        "pct": 0.25,
        "max_single_gb": 250.0,
        "max_count": 80,
        "mode": "adaptive",
    },
    {
        "tier_id": "expedition_8tb",
        "label": "8 TB Expedition Vault",
        "max_drive_gb": 11000.0,
        "pct": 0.30,
        "max_single_gb": 500.0,
        "max_count": 150,
        "mode": "adaptive",
    },
    {
        "tier_id": "datacenter_16tb_plus",
        "label": "16 TB+ Master Archive",
        "max_drive_gb": float("inf"),
        "pct": 0.35,
        "max_single_gb": 1000.0,
        "max_count": 250,
        "mode": "adaptive",
    },
)


# ----------------------------------------------------------------- Zero-Dependency Bencode / .torrent Parser

def _bdecode_next(buf: bytes, idx: int) -> tuple[Any, int, int, int]:
    """Decode one bencoded value; returns (value, next_idx, raw_start, raw_end)."""
    c = buf[idx : idx + 1]
    if c == b"i":
        end = buf.index(b"e", idx + 1)
        return int(buf[idx + 1 : end]), end + 1, idx, end + 1
    if c == b"l":
        items = []
        p = idx + 1
        while buf[p : p + 1] != b"e":
            v, p, _, _ = _bdecode_next(buf, p)
            items.append(v)
        return items, p + 1, idx, p + 1
    if c == b"d":
        out: dict[bytes, Any] = {}
        p = idx + 1
        while buf[p : p + 1] != b"e":
            k, p, _, _ = _bdecode_next(buf, p)
            v, p, v_start, v_end = _bdecode_next(buf, p)
            out[k] = v
            if k == b"info":
                out[b"__info_raw__"] = buf[v_start:v_end]
        return out, p + 1, idx, p + 1
    colon = buf.index(b":", idx)
    length = int(buf[idx:colon])
    start = colon + 1
    end = start + length
    return buf[start:end], end, idx, end


def parse_torrent_metadata(raw_bytes: bytes) -> dict[str, Any]:
    """Parse a binary `.torrent` file using pure Python stdlib; extracts infohash, size, webseeds & magnet."""
    meta, _, _, _ = _bdecode_next(raw_bytes, 0)
    if not isinstance(meta, dict):
        raise ValueError("Invalid .torrent bencode root")
    info = meta.get(b"info")
    info_raw = meta.get(b"__info_raw__")
    if not isinstance(info, dict) or not isinstance(info_raw, (bytes, bytearray)):
        raise ValueError("Missing info dictionary in .torrent")

    infohash = hashlib.sha1(info_raw).hexdigest().lower()
    name = (info.get(b"name") or b"").decode("utf-8", "replace")
    piece_len = int(info.get(b"piece length") or 0)
    if b"length" in info:
        total_bytes = int(info[b"length"])
        file_count = 1
    else:
        files = info.get(b"files") or []
        total_bytes = sum(int(f.get(b"length") or 0) for f in files if isinstance(f, dict))
        file_count = len(files)

    announce = (meta.get(b"announce") or b"").decode("utf-8", "replace")
    webseeds: list[str] = []
    ul = meta.get(b"url-list")
    if isinstance(ul, bytes):
        webseeds.append(ul.decode("utf-8", "replace"))
    elif isinstance(ul, list):
        for u in ul:
            if isinstance(u, bytes):
                webseeds.append(u.decode("utf-8", "replace"))

    dn = urllib.parse.quote(name or infohash)
    magnet = f"magnet:?xt=urn:btih:{infohash}&dn={dn}"
    if announce:
        magnet += f"&tr={urllib.parse.quote(announce, safe='')}"
    for ws in webseeds[:2]:
        magnet += f"&ws={urllib.parse.quote(ws, safe='')}"

    return {
        "infohash": infohash,
        "name": name,
        "total_bytes": total_bytes,
        "file_count": file_count,
        "piece_length": piece_len,
        "announce": announce,
        "webseeds": webseeds,
        "magnet_uri": magnet,
    }


# ----------------------------------------------------------------- Drive Policy & Composite Scoring

def resolve_drive_torrent_policy(
    capacity_bytes: int,
    free_bytes: int | None = None,
    *,
    existing_torrent_bytes: int = 0,
    override_pct: float | None = None,
    category_weights: dict[str, float] | None = None,
    headroom_pct: float = DEFAULT_HEADROOM_PCT,
) -> dict[str, Any]:
    """Compute the adaptive torrent budget, max single-torrent cap, and per-category quotas for any drive."""
    cap = max(0, int(capacity_bytes))
    cap_gb = cap / 1e9
    free_b = cap if free_bytes is None else max(0, int(free_bytes))

    chosen = DRIVE_TIER_PROFILES[-1]
    for prof in DRIVE_TIER_PROFILES:
        if cap_gb <= prof["max_drive_gb"]:
            chosen = prof
            break

    eff_pct = float(chosen["pct"])
    if override_pct is not None:
        eff_pct = max(0.0, min(0.85, float(override_pct) / 100.0 if override_pct > 1.0 else float(override_pct)))

    hr_val = float(headroom_pct)
    hr_frac = hr_val / 100.0 if hr_val > 1.0 else hr_val
    min_free_floor = int(cap * max(0.02, hr_frac))
    usable_drive_bytes = max(0, cap - min_free_floor)
    target_budget_bytes = int(usable_drive_bytes * eff_pct)
    # Never exceed physically available space beyond 5% headroom (counting already-occupied torrent space as reusable)
    physical_avail = max(0, free_b - min_free_floor) + max(0, int(existing_torrent_bytes))
    effective_budget_bytes = min(target_budget_bytes, physical_avail)

    max_single_gb = float(chosen["max_single_gb"])
    if override_pct is not None and eff_pct > 0 and max_single_gb <= 0:
        max_single_gb = max(1.0, round((effective_budget_bytes / 1e9) * 0.45, 2))
    max_single_bytes = int(max_single_gb * 1e9)
    max_count = int(chosen["max_count"])
    if override_pct is not None and eff_pct > 0 and max_count == 0:
        max_count = 5

    # Normalize category weights across all 8 categories
    raw_weights = {cid: float(meta["weight"]) for cid, meta in TORRENT_CATEGORIES.items()}
    if category_weights:
        for k, v in category_weights.items():
            if k in raw_weights and v is not None:
                raw_weights[k] = max(0.0, float(v))
    w_sum = sum(raw_weights.values()) or 1.0
    norm_weights = {k: round(v / w_sum, 4) for k, v in raw_weights.items()}
    cat_budgets = {k: int(effective_budget_bytes * w) for k, w in norm_weights.items()}

    return {
        "tier_id": chosen["tier_id"],
        "tier_label": chosen["label"],
        "mode": "metadata_only" if (effective_budget_bytes <= 0 or max_count <= 0) else "adaptive",
        "capacity_bytes": cap,
        "capacity_human": human_bytes(cap),
        "free_bytes": free_b,
        "free_human": human_bytes(free_b),
        "headroom_floor_bytes": min_free_floor,
        "headroom_floor_human": human_bytes(min_free_floor),
        "torrent_pct": round(eff_pct * 100.0, 1),
        "target_budget_bytes": target_budget_bytes,
        "effective_budget_bytes": effective_budget_bytes,
        "effective_budget_human": human_bytes(effective_budget_bytes),
        "max_single_gb": max_single_gb,
        "max_single_bytes": max_single_bytes,
        "max_single_human": human_bytes(max_single_bytes),
        "max_count": max_count,
        "category_weights": norm_weights,
        "category_budgets": cat_budgets,
        "hysteresis_margin": HYSTERESIS_MARGIN,
    }


def score_torrent(entry: dict[str, Any], *, now_date: dt.date | None = None) -> dict[str, Any]:
    """Compute composite 0-100 health & utility score:
       35% Swarm Health + 30% Freshness + 20% Utility Density + 15% Integrity/Open Licensing.
    """
    today = now_date or dt.date.today()

    # 1. Swarm Health (0-35): log-scaled seeders + webseed resilience bonus
    seeders = max(0, int(entry.get("seeders") or entry.get("seeders_hint") or 0))
    has_webseed = bool(entry.get("webseed_url") or entry.get("webseeds"))
    has_torrent_link = bool(entry.get("torrent_url") or entry.get("magnet_uri"))
    seeder_norm = min(1.0, math.log10(seeders + 1.0) / 3.0)  # 1,000+ seeders = 1.0
    swarm_pts = 35.0 * min(1.0, seeder_norm * 0.85 + (0.15 if has_webseed else 0.0) + (0.05 if has_torrent_link else 0.0))

    # 2. Freshness (0-30): age vs expected cadence_days
    cadence = max(14, int(entry.get("cadence_days") or 90))
    updated_str = str(entry.get("snapshot_date") or entry.get("updated_at") or "").strip()[:10]
    age_days = 30
    if re.match(r"^\d{4}-\d{2}-\d{2}$", updated_str):
        try:
            age_days = max(0, (today - dt.date.fromisoformat(updated_str)).days)
        except ValueError:
            age_days = 30
    ratio = age_days / float(cadence)
    fresh_norm = max(0.15, min(1.0, 1.0 - max(0.0, ratio - 0.5) * 0.35))
    fresh_pts = 30.0 * fresh_norm

    # 3. Utility Density (0-20): authority normalized gently by log2(size_gb + 2)
    size_bytes = int(entry.get("size_bytes") or 0)
    size_gb = float(entry.get("size_gb") or (size_bytes / 1e9 if size_bytes else 1.0))
    authority = max(10.0, min(100.0, float(entry.get("authority") or 80.0)))
    size_factor = 1.0 / (0.65 + 0.14 * math.log2(max(size_gb, 0.05) + 2.0))
    util_norm = min(1.0, (authority / 100.0) * min(1.12, size_factor))
    util_pts = 20.0 * util_norm

    # 4. Integrity & Licensing (0-15): infohash + official publisher + open license
    has_hash = bool(entry.get("infohash") or (entry.get("magnet_uri") and "btih:" in str(entry.get("magnet_uri")).lower()))
    has_pub = bool(entry.get("publisher"))
    lic = str(entry.get("license") or "").lower()
    open_lic = any(k in lic for k in ("cc", "public domain", "mit", "gpl", "apache", "odbl", "open", "bsd", "dfsg", "gemma", "foss"))
    integ_norm = (0.40 if has_hash else 0.15) + (0.30 if has_pub else 0.0) + (0.30 if open_lic else 0.10)
    integ_pts = 15.0 * min(1.0, integ_norm)

    total = round(swarm_pts + fresh_pts + util_pts + integ_pts, 2)
    return {
        "score": total,
        "swarm_pts": round(swarm_pts, 1),
        "fresh_pts": round(fresh_pts, 1),
        "util_pts": round(util_pts, 1),
        "integ_pts": round(integ_pts, 1),
        "age_days": age_days,
    }


# ----------------------------------------------------------------- Loading & Live Feed Refresh

def load_torrents_yaml(root: Path | None = None) -> dict[str, Any]:
    base = Path(root) if root else find_root()
    p = base / TORRENTS_YAML
    if not p.exists():
        return {"schema_version": 1, "updated_at": "", "categories": TORRENT_CATEGORIES, "torrents": []}
    data = yaml.safe_load(p.read_text(encoding="utf-8")) or {}
    return data if isinstance(data, dict) else {"torrents": []}


def _fetch_academic_torrents_live(*, limit: int = 12, timeout: int = 12) -> list[dict[str, Any]]:
    """Fetch live open-science datasets & courses from Academic Torrents database.xml (graceful offline fallback)."""
    url = "https://academictorrents.com/database.xml"
    try:
        req = urllib.request.Request(url, headers={"User-Agent": UA})
        with urllib.request.urlopen(req, timeout=timeout, context=get_ssl_context()) as resp:
            raw = resp.read(160_000).decode("utf-8", "replace")
    except Exception:
        return []

    import html as html_lib
    out: list[dict[str, Any]] = []
    seen_ih: set[str] = set()
    for block in re.findall(r"<item>(.*?)</item>", raw, re.S):
        def _tag(name: str) -> str:
            m = re.search(rf"<{name}>(.*?)</{name}>", block, re.S | re.I)
            return html_lib.unescape(re.sub(r"<[^>]+>", " ", m.group(1))).strip() if m else ""

        title = _tag("title")
        ih = _tag("infohash").lower()
        if not title or not re.match(r"^[0-9a-f]{40}$", ih) or ih in seen_ih:
            continue
        seen_ih.add(ih)
        try:
            size_bytes = int(_tag("size") or 0)
        except ValueError:
            size_bytes = 0
        if size_bytes <= 0:
            continue
        size_gb = round(size_bytes / 1e9, 3)
        if size_gb > 500.0 or size_gb < 0.01:
            continue
        raw_cat = _tag("category").lower()
        desc = re.sub(r"\s+", " ", _tag("description")).strip()
        low = f"{title} {desc}".lower()
        if "enwiki" in low or "wikipedia" in low:
            cat = "reference"
        elif raw_cat == "course" or "lecture" in low or "mit " in low:
            cat = "books_education"
        elif any(k in low for k in ("medical", "clinical", "chest x-ray", "radiology", "cancer", "pubmed", "genom")):
            cat = "medical_survival"
        else:
            cat = "science"
        out.append({
            "id": f"tor-at-{ih[:10]}",
            "name": f"Academic Torrents — {title[:90]}",
            "category": cat,
            "family": f"at-{ih[:10]}",
            "publisher": "Academic Torrents",
            "license": "Open Science / Academic Dataset",
            "size_gb": size_gb,
            "size_bytes": size_bytes,
            "torrent_url": f"https://academictorrents.com/download/{ih}.torrent",
            "magnet_uri": f"magnet:?xt=urn:btih:{ih}&dn={urllib.parse.quote(title[:80])}",
            "infohash": ih,
            "cadence_days": 365,
            "authority": 84,
            "seeders": 65,
            "tags": ["science", raw_cat or "dataset", "academic-torrents", "open-data"],
            "notes": desc[:260] or "Open scientific dataset distributed via Academic Torrents.",
            "source_feed": "academictorrents_xml",
        })
        if len(out) >= limit:
            break
    return out


def refresh_top_torrents(
    *,
    root: Path | None = None,
    include_live_feeds: bool = True,
    write_status: bool = True,
) -> dict[str, Any]:
    """Build & score the unified Top Open Torrents index from torrents.yaml + catalog + PirateFace + Academic Torrents."""
    base = Path(root) if root else find_root()
    doc = load_torrents_yaml(base)
    raw_items = [dict(t) for t in (doc.get("torrents") or []) if isinstance(t, dict) and t.get("id")]

    # 1. Cross-enrich from catalog.yaml + status/status.json (exact latest URLs, sizes & dates!)
    cat_map: dict[str, dict[str, Any]] = {}
    cf = base / "catalog.yaml"
    if cf.exists():
        try:
            cat_map = {str(e["id"]): e for e in load_catalog(cf)}
        except Exception:
            pass
    status_map: dict[str, dict[str, Any]] = {}
    sf = base / "status" / "status.json"
    if sf.exists():
        try:
            sdata = json.loads(sf.read_text(encoding="utf-8"))
            status_map = {str(r["id"]): r for r in (sdata.get("rows") or []) if isinstance(r, dict) and r.get("id")}
        except Exception:
            pass

    seen_ids: set[str] = set()
    merged: list[dict[str, Any]] = []
    today_iso = dt.date.today().isoformat()

    for it in raw_items:
        cid = str(it.get("catalog_id") or "")
        c_entry = cat_map.get(cid)
        s_row = status_map.get(cid)
        if c_entry:
            c_is_meta = str(c_entry.get("format") or "").lower() == "torrent"
            if not c_is_meta and not it.get("size_bytes") and not it.get("size_gb") and c_entry.get("size_bytes"):
                it["size_bytes"] = int(c_entry["size_bytes"])
                it["size_gb"] = round(it["size_bytes"] / 1e9, 3)
            if not it.get("webseed_url") and s_row and s_row.get("url"):
                u = str(s_row["url"])
                if u.endswith(".zim") and not it.get("torrent_url", "").endswith(".zim.torrent"):
                    it["torrent_url"] = u + ".torrent"
                elif u.endswith(".zim"):
                    it["torrent_url"] = u + ".torrent"
                it["webseed_url"] = u
            if s_row:
                s_url = str(s_row.get("url") or "")
                is_meta_file = (
                    str(c_entry.get("format") or "").lower() == "torrent"
                    or s_url.lower().endswith(".torrent")
                )
                if not is_meta_file and s_row.get("size") and int(s_row["size"]) > 0:
                    it["size_bytes"] = int(s_row["size"])
                    it["size_gb"] = round(it["size_bytes"] / 1e9, 3)
                if s_row.get("date"):
                    it["snapshot_date"] = str(s_row["date"])[:10]
                if s_row.get("latest"):
                    it["snapshot_version"] = str(s_row["latest"])
        it.setdefault("source_feed", "torrents_yaml")
        it.setdefault("snapshot_date", str(doc.get("updated_at") or today_iso))
        seen_ids.add(str(it["id"]))
        merged.append(it)

    # 2. Enrich AI Models category with live top-seeded PirateFace Stock & Uncensored open-weight GGUFs
    try:
        pf = get_pirateface_models(refresh=False, root=base)
        for track_key, label_tag in (("stock", "stock"), ("uncensored", "uncensored")):
            for m in (pf.get(track_key) or [])[:5]:
                repo_id = str(m.get("repo_id") or "").strip()
                if not repo_id:
                    continue
                slug = re.sub(r"[^a-z0-9]+", "-", repo_id.lower()).strip("-")[:40]
                tid = f"tor-pf-{label_tag}-{slug}"
                if tid in seen_ids:
                    continue
                seen_ids.add(tid)
                sz_b = int(m.get("size_bytes") or 0)
                sz_gb = round(sz_b / 1e9, 3) if sz_b else 6.0
                magnet = str(m.get("magnet") or "")
                ih_m = re.search(r"btih:([0-9a-f]{40})", magnet, re.I)
                merged.append({
                    "id": tid,
                    "name": f"{repo_id} ({label_tag.title()} GGUF · PirateFace #{m.get('rank', '?')})",
                    "category": "ai_models",
                    "family": f"pf-{label_tag}-rank-{m.get('rank', 0)}",
                    "publisher": f"PirateFace / {repo_id.split('/')[0]}",
                    "license": "Open-Weight GGUF",
                    "size_gb": sz_gb,
                    "size_bytes": sz_b or int(sz_gb * 1e9),
                    "magnet_uri": magnet,
                    "webseed_url": str(m.get("hf_download_url") or m.get("webseed_url") or ""),
                    "torrent_url": str(m.get("pirateface_url") or ""),
                    "infohash": ih_m.group(1).lower() if ih_m else "",
                    "cadence_days": 30,
                    "authority": 92 if label_tag == "stock" else 88,
                    "seeders": int(m.get("seeders") or 50),
                    "snapshot_date": str(pf.get("fetched_at") or today_iso)[:10],
                    "tags": ["ai", "llm", "gguf", "pirateface", label_tag, str(m.get("ram_tier") or "laptop")],
                    "notes": f"Top-seeded {label_tag} open-weight GGUF ({m.get('seeders', 0)} seeders, {m.get('ram_tier', 'laptop')} RAM tier).",
                    "source_feed": f"pirateface_{label_tag}",
                })
    except Exception:
        pass

    # 3. Optional live Academic Torrents RSS enrichment
    at_added = 0
    if include_live_feeds:
        for at_item in _fetch_academic_torrents_live(limit=8):
            if at_item["id"] not in seen_ids:
                seen_ids.add(at_item["id"])
                at_item.setdefault("snapshot_date", today_iso)
                merged.append(at_item)
                at_added += 1

    # 4. Score & rank every entry
    scored_items: list[dict[str, Any]] = []
    by_category: dict[str, int] = {}
    for it in merged:
        cat = str(it.get("category") or "reference")
        if cat not in TORRENT_CATEGORIES:
            cat = "reference"
        sz_b = int(it.get("size_bytes") or 0)
        sz_gb = float(it.get("size_gb") or (sz_b / 1e9 if sz_b else 1.0))
        if sz_b <= 0:
            sz_b = max(1024, int(sz_gb * 1e9))
        it["category"] = cat
        it["category_title"] = TORRENT_CATEGORIES[cat]["title"]
        it["size_bytes"] = sz_b
        it["size_gb"] = round(sz_gb, 3)
        it["size_human"] = human_bytes(sz_b)
        it["seeders"] = int(it.get("seeders") or it.get("seeders_hint") or 0)
        sc = score_torrent(it)
        it.update(sc)
        by_category[cat] = by_category.get(cat, 0) + 1
        scored_items.append(it)

    scored_items.sort(key=lambda x: (-float(x["score"]), x["size_bytes"], x["id"]))
    for rank, it in enumerate(scored_items, 1):
        it["global_rank"] = rank

    # Compute per-category ranks
    cat_rank_counter: dict[str, int] = {}
    for it in scored_items:
        c = it["category"]
        cat_rank_counter[c] = cat_rank_counter.get(c, 0) + 1
        it["category_rank"] = cat_rank_counter[c]

    payload = {
        "ok": True,
        "generated_at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
        "total_torrents": len(scored_items),
        "total_catalog_bytes": sum(x["size_bytes"] for x in scored_items),
        "total_catalog_human": human_bytes(sum(x["size_bytes"] for x in scored_items)),
        "academic_torrents_live_added": at_added,
        "categories": {
            cid: {**meta, "count": by_category.get(cid, 0)}
            for cid, meta in TORRENT_CATEGORIES.items()
        },
        "tiers": [
            {k: v for k, v in p.items() if k != "max_drive_gb" or math.isfinite(v)}
            for p in DRIVE_TIER_PROFILES
        ],
        "torrents": scored_items,
    }

    if write_status:
        out_p = base / TORRENTS_STATUS_REL
        out_p.parent.mkdir(parents=True, exist_ok=True)
        out_p.write_text(json.dumps(payload, indent=1, ensure_ascii=False), encoding="utf-8")
    return payload


def load_top_torrents(root: Path | None = None) -> dict[str, Any]:
    """Load cached `status/torrents.json` or build instantaneously from `torrents.yaml` + local caches."""
    base = Path(root) if root else find_root()
    sp = base / TORRENTS_STATUS_REL
    if sp.is_file():
        try:
            data = json.loads(sp.read_text(encoding="utf-8"))
            if isinstance(data, dict) and data.get("torrents"):
                return data
        except Exception:
            pass
    return refresh_top_torrents(root=base, include_live_feeds=False, write_status=False)


# ----------------------------------------------------------------- Vault State & Pinning

def _torrents_dir(vault_dir: Path) -> Path:
    return Path(vault_dir).expanduser().resolve() / "torrents"


def load_vault_torrent_state(vault_dir: Path | None) -> dict[str, Any]:
    if not vault_dir or not Path(vault_dir).exists():
        return {"installed": {}, "pinned": []}
    sf = _torrents_dir(vault_dir) / TORRENTS_STATE_FILE
    if not sf.is_file():
        return {"installed": {}, "pinned": []}
    try:
        data = json.loads(sf.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            data.setdefault("installed", {})
            data.setdefault("pinned", [])
            return data
    except Exception:
        pass
    return {"installed": {}, "pinned": []}


def save_vault_torrent_state(vault_dir: Path, state: dict[str, Any]) -> Path:
    tdir = _torrents_dir(vault_dir)
    tdir.mkdir(parents=True, exist_ok=True)
    sf = tdir / TORRENTS_STATE_FILE
    sf.write_text(json.dumps(state, indent=2, ensure_ascii=False), encoding="utf-8")
    return sf


def set_torrent_pin(vault_dir: Path, torrent_id: str, *, pinned: bool = True) -> dict[str, Any]:
    """Pin or unpin a torrent ID on a vault so pinned favorites are never auto-pruned."""
    vp = Path(vault_dir).expanduser().resolve()
    if not vp.exists():
        return {"ok": False, "error": f"Vault directory not found: {vp}"}
    tid = (torrent_id or "").strip()
    if not tid:
        return {"ok": False, "error": "torrent_id is required"}
    st = load_vault_torrent_state(vp)
    pins = list(dict.fromkeys(str(x) for x in (st.get("pinned") or [])))
    if pinned and tid not in pins:
        pins.append(tid)
    elif not pinned and tid in pins:
        pins.remove(tid)
    st["pinned"] = pins
    save_vault_torrent_state(vp, st)
    return {"ok": True, "torrent_id": tid, "pinned": pinned, "pinned_ids": pins}


# ----------------------------------------------------------------- Adaptive Water-Filling Planner & Anti-Thrash Pruner

def plan_adaptive_torrents(
    *,
    vault_dir: Path | None = None,
    capacity_gb: float | None = None,
    free_gb: float | None = None,
    override_pct: float | None = None,
    category_weights: dict[str, float] | None = None,
    root: Path | None = None,
) -> dict[str, Any]:
    """Compute a drive-adaptive keep/download/upgrade/prune plan for top open torrents.

    Can run against a live mounted vault directory OR simulate any drive size (`capacity_gb`).
    """
    base = Path(root) if root else find_root()
    reg = load_top_torrents(base)
    all_torrents = list(reg.get("torrents") or [])
    by_id = {str(t["id"]): t for t in all_torrents}

    vp = Path(vault_dir).expanduser().resolve() if (vault_dir and Path(vault_dir).exists()) else None
    vstate = load_vault_torrent_state(vp)
    installed_map: dict[str, dict[str, Any]] = dict(vstate.get("installed") or {})
    pinned_ids: set[str] = set(str(x) for x in (vstate.get("pinned") or []))

    existing_bytes = sum(int(r.get("size_bytes") or 0) for r in installed_map.values())

    if capacity_gb is not None:
        cap_b = int(float(capacity_gb) * 1e9)
        free_b = int(float(free_gb) * 1e9) if free_gb is not None else cap_b
    elif vp is not None:
        dinfo = path_disk_info(vp)
        cap_b = int(dinfo.get("total_bytes") or 0)
        free_b = int(dinfo.get("free_bytes") or 0)
    else:
        cap_b = int(1000 * 1e9)
        free_b = cap_b

    policy = resolve_drive_torrent_policy(
        cap_b,
        free_b,
        existing_torrent_bytes=existing_bytes,
        override_pct=override_pct,
        category_weights=category_weights,
    )

    budget_bytes = int(policy["effective_budget_bytes"])
    max_single_bytes = int(policy["max_single_bytes"])
    max_count = int(policy["max_count"])
    cat_budgets = dict(policy["category_budgets"])

    selected_ids: list[str] = []
    selected_set: set[str] = set()
    used_bytes = 0
    used_by_cat: dict[str, int] = {c: 0 for c in TORRENT_CATEGORIES}
    selected_families: set[str] = set()

    def _try_add(item: dict[str, Any], *, ignore_single_cap: bool = False) -> bool:
        nonlocal used_bytes
        tid = str(item["id"])
        if tid in selected_set:
            return False
        fam = str(item.get("family") or "")
        if fam and fam in selected_families:
            return False
        sz = int(item.get("size_bytes") or 0)
        if not ignore_single_cap and (sz > max_single_bytes or len(selected_ids) >= max_count):
            return False
        if used_bytes + sz > budget_bytes:
            return False
        selected_ids.append(tid)
        selected_set.add(tid)
        if fam:
            selected_families.add(fam)
        used_bytes += sz
        cat = str(item.get("category") or "reference")
        used_by_cat[cat] = used_by_cat.get(cat, 0) + sz
        return True

    # Phase A: Pinned items are always protected first (if payload mode is active)
    if policy["mode"] != "metadata_only":
        for pid in pinned_ids:
            if pid in by_id:
                _try_add(by_id[pid], ignore_single_cap=True)

        # Phase B: Per-category proportional quotas (each category gets its fair share first)
        for cat in TORRENT_CATEGORIES:
            c_cap = cat_budgets.get(cat, 0)
            c_items = [t for t in all_torrents if t["category"] == cat and int(t["size_bytes"]) <= max_single_bytes]
            c_items.sort(key=lambda x: (-float(x["score"]), int(x["size_bytes"])))
            for it in c_items:
                if len(selected_ids) >= max_count:
                    break
                if used_by_cat.get(cat, 0) + int(it["size_bytes"]) <= c_cap:
                    _try_add(it)

        # Phase C: Water-filling leftover budget across highest-scoring remaining candidates globally
        for it in all_torrents:
            if len(selected_ids) >= max_count or used_bytes >= budget_bytes:
                break
            if int(it["size_bytes"]) <= max_single_bytes:
                _try_add(it)

    # Phase D: Reconcile against currently installed payloads with same-family upgrade & 15-pt hysteresis guard
    keep_list: list[dict[str, Any]] = []
    download_list: list[dict[str, Any]] = []
    upgrade_list: list[dict[str, Any]] = []
    prune_list: list[dict[str, Any]] = []

    installed_by_family: dict[str, tuple[str, dict[str, Any]]] = {}
    for iid, irec in installed_map.items():
        fam = str(irec.get("family") or (by_id.get(iid) or {}).get("family") or "")
        if fam:
            installed_by_family[fam] = (iid, irec)

    superseded_installed: set[str] = set()
    for tid in selected_ids:
        item = dict(by_id[tid])
        item["pinned"] = tid in pinned_ids
        fam = str(item.get("family") or "")
        if tid in installed_map:
            inst = installed_map[tid]
            old_ver = str(inst.get("snapshot_version") or inst.get("snapshot_date") or "")
            new_ver = str(item.get("snapshot_version") or item.get("snapshot_date") or "")
            if old_ver and new_ver and new_ver != old_ver:
                item["action"] = "upgrade"
                item["replaces_id"] = tid
                item["reason"] = f"Newer snapshot {new_ver} replaces {old_ver}"
                upgrade_list.append(item)
                superseded_installed.add(tid)
            else:
                item["action"] = "keep"
                keep_list.append(item)
        elif fam and fam in installed_by_family:
            old_id, _ = installed_by_family[fam]
            item["action"] = "upgrade"
            item["replaces_id"] = old_id
            item["reason"] = f"Higher-ranked release in family '{fam}' replaces {old_id}"
            upgrade_list.append(item)
            superseded_installed.add(old_id)
        else:
            item["action"] = "download"
            download_list.append(item)

    # Evaluate any installed item NOT in selected_set against hysteresis guard
    top_new_score = max((float(x["score"]) for x in download_list), default=0.0)
    for iid, irec in installed_map.items():
        if iid in selected_set or iid in superseded_installed:
            continue
        cur_item = dict(by_id.get(iid) or irec)
        cur_item.setdefault("id", iid)
        cur_score = float(cur_item.get("score") or irec.get("score_at_install") or 0.0)
        cur_seeders = int(cur_item.get("seeders") or 0)
        is_pinned = iid in pinned_ids
        if is_pinned:
            cur_item["action"] = "keep"
            cur_item["pinned"] = True
            cur_item["reason"] = "Pinned by user"
            keep_list.append(cur_item)
            continue
        # Hysteresis guard: keep healthy incumbent unless budget is tight AND challenger beats it by >= 15 pts (or dead)
        over_budget = (used_bytes + int(irec.get("size_bytes") or 0)) > budget_bytes
        if policy["mode"] == "metadata_only" or (over_budget and (cur_seeders == 0 or (top_new_score - cur_score) >= HYSTERESIS_MARGIN)):
            cur_item["action"] = "prune"
            cur_item["reason"] = (
                "Drive profile is metadata-only" if policy["mode"] == "metadata_only"
                else (f"Dead swarm (0 seeders)" if cur_seeders == 0 else f"Replaced by challenger (+{round(top_new_score - cur_score, 1)} pts >= {HYSTERESIS_MARGIN})")
            )
            prune_list.append(cur_item)
        else:
            cur_item["action"] = "keep"
            cur_item["reason"] = f"Retained by {HYSTERESIS_MARGIN:.0f}-pt anti-thrash hysteresis guard"
            keep_list.append(cur_item)

    metadata_only_items = [t for t in all_torrents if str(t["id"]) not in selected_set]
    cat_breakdown = {}
    for cid, meta in TORRENT_CATEGORIES.items():
        c_sel = [by_id[tid] for tid in selected_ids if by_id[tid]["category"] == cid]
        cat_breakdown[cid] = {
            "title": meta["title"],
            "weight_pct": round(policy["category_weights"][cid] * 100.0, 1),
            "budget_bytes": cat_budgets[cid],
            "budget_human": human_bytes(cat_budgets[cid]),
            "planned_count": len(c_sel),
            "planned_bytes": sum(int(x["size_bytes"]) for x in c_sel),
            "planned_human": human_bytes(sum(int(x["size_bytes"]) for x in c_sel)),
        }

    return {
        "ok": True,
        "vault_dir": str(vp) if vp else None,
        "policy": policy,
        "summary": {
            "total_catalog_torrents": len(all_torrents),
            "selected_payload_count": len(selected_ids),
            "metadata_only_count": len(metadata_only_items),
            "planned_payload_bytes": used_bytes,
            "planned_payload_human": human_bytes(used_bytes),
            "budget_utilization_pct": round(100.0 * used_bytes / budget_bytes, 1) if budget_bytes > 0 else 0.0,
            "drive_share_pct": round(100.0 * used_bytes / cap_b, 2) if cap_b > 0 else 0.0,
            "keep_count": len(keep_list),
            "download_count": len(download_list),
            "upgrade_count": len(upgrade_list),
            "prune_count": len(prune_list),
            "download_bytes": sum(int(x["size_bytes"]) for x in (*download_list, *upgrade_list)),
            "download_human": human_bytes(sum(int(x["size_bytes"]) for x in (*download_list, *upgrade_list))),
            "reclaim_bytes": sum(int(x.get("size_bytes") or 0) for x in prune_list),
            "reclaim_human": human_bytes(sum(int(x.get("size_bytes") or 0) for x in prune_list)),
        },
        "by_category": cat_breakdown,
        "keep": keep_list,
        "download": download_list,
        "upgrade": upgrade_list,
        "prune": prune_list,
        "metadata_only_sample": [
            {"id": t["id"], "name": t["name"], "category": t["category"], "size_human": t["size_human"], "score": t["score"]}
            for t in metadata_only_items[:15]
        ],
    }


# ----------------------------------------------------------------- Metadata Packager & Safe Sync/Prune Runner

def write_torrent_metadata_bundle(vault_dir: Path, *, root: Path | None = None) -> dict[str, Any]:
    """Always stage the lightweight (<5 MB) offline `.torrent` & magnet directory onto any drive (even 2 GB!)."""
    vp = Path(vault_dir).expanduser().resolve()
    tdir = _torrents_dir(vp)
    tdir.mkdir(parents=True, exist_ok=True)
    reg = load_top_torrents(root)

    manifest_path = tdir / "torrents-manifest.json"
    manifest_path.write_text(json.dumps(reg, indent=1, ensure_ascii=False), encoding="utf-8")

    magnets_lines = [
        f"# OKV Top Open Torrents & Webseeds ({reg.get('total_torrents', 0)} entries, updated {reg.get('generated_at', '')})"
    ]
    for t in reg.get("torrents") or []:
        link = t.get("magnet_uri") or t.get("torrent_url") or t.get("webseed_url") or ""
        if link:
            magnets_lines.append(f"# [{t['category']}] ({t['score']}) {t['name']} [{t['size_human']}]")
            magnets_lines.append(link)
    magnets_path = tdir / "magnets.txt"
    magnets_path.write_text("\n".join(magnets_lines) + "\n", encoding="utf-8")

    return {
        "manifest_path": str(manifest_path),
        "magnets_path": str(magnets_path),
        "entries": len(reg.get("torrents") or []),
        "manifest_bytes": manifest_path.stat().st_size,
    }


def _find_aria2c(vault_dir: Path | None = None) -> str | None:
    exe = "aria2c.exe" if os.name == "nt" else "aria2c"
    found = shutil.which("aria2c")
    if found:
        return found
    if vault_dir and Path(vault_dir).exists():
        for cand in (Path(vault_dir) / "runtime").rglob(exe):
            if cand.is_file():
                return str(cand)
        for cand in (Path(vault_dir) / "software").rglob(exe):
            if cand.is_file():
                return str(cand)
    return None


def sync_adaptive_torrents(
    vault_dir: Path,
    *,
    override_pct: float | None = None,
    category_weights: dict[str, float] | None = None,
    dry_run: bool = True,
    max_items: int | None = None,
    seed_time_minutes: int = 0,
    rate_limit: str | None = None,
    root: Path | None = None,
    on_log: Callable[[str], None] | None = None,
) -> dict[str, Any]:
    """Execute a drive-adaptive top-torrent sync & prune plan safely (default `dry_run=True`)."""
    vp = Path(vault_dir).expanduser().resolve()
    if not vp.exists():
        return {"ok": False, "error": f"Vault directory not found: {vp}"}
    log = on_log or (lambda _m: None)

    meta_info = write_torrent_metadata_bundle(vp, root=root)
    plan = plan_adaptive_torrents(
        vault_dir=vp,
        override_pct=override_pct,
        category_weights=category_weights,
        root=root,
    )
    aria2 = _find_aria2c(vp)

    if dry_run or plan["policy"]["mode"] == "metadata_only":
        return {
            "ok": True,
            "dry_run": dry_run,
            "aria2c_path": aria2,
            "metadata_bundle": meta_info,
            "plan": plan,
            "downloaded": 0,
            "upgraded": 0,
            "pruned": 0,
            "failed": 0,
            "actions": [],
        }

    state = load_vault_torrent_state(vp)
    installed = state.setdefault("installed", {})
    tdir = _torrents_dir(vp)
    actions: list[dict[str, Any]] = []
    downloaded = 0
    upgraded = 0
    pruned = 0
    failed = 0

    # 1. Execute hysteresis-approved prunes first to free headroom cleanly
    for item in plan["prune"]:
        tid = str(item["id"])
        rec = installed.pop(tid, None)
        if rec and rec.get("local_dir"):
            p = vp / str(rec["local_dir"])
            if p.exists():
                if p.is_dir():
                    shutil.rmtree(p, ignore_errors=True)
                else:
                    p.unlink(missing_ok=True)
        pruned += 1
        actions.append({"action": "pruned", "id": tid, "reason": item.get("reason", "")})
        log(f"[prune] {tid}: {item.get('reason', '')}")
    if pruned:
        save_vault_torrent_state(vp, state)

    # 2. Download & upgrade selected payloads via aria2c (or direct webseed fallback)
    queue_items = list(plan["upgrade"]) + list(plan["download"])
    if max_items is not None:
        queue_items = queue_items[: max(0, int(max_items))]

    for item in queue_items:
        tid = str(item["id"])
        cat = str(item.get("category") or "reference")
        dest_dir = tdir / "payloads" / cat / tid
        dest_dir.mkdir(parents=True, exist_ok=True)
        link = str(item.get("magnet_uri") or item.get("torrent_url") or "")
        webseed = str(item.get("webseed_url") or "")
        ok_dl = False
        method = ""
        err_msg = ""

        if aria2 and (link.startswith("magnet:") or link.lower().endswith(".torrent")):
            cmd = [
                aria2,
                "--dir", str(dest_dir),
                "--seed-time", str(max(0, int(seed_time_minutes))),
                "--bt-stop-timeout=300",
                "--check-integrity=true",
                "--continue=true",
                "--allow-overwrite=true",
            ]
            if rate_limit:
                cmd.append(f"--max-overall-download-limit={rate_limit}")
            cmd.append(link)
            try:
                proc = subprocess.run(cmd, capture_output=True, text=True, timeout=3600)
                if proc.returncode == 0:
                    ok_dl = True
                    method = "aria2c"
                else:
                    err_msg = (proc.stderr or proc.stdout or f"exit {proc.returncode}")[:300]
            except Exception as ex:
                err_msg = str(ex)

        if not ok_dl and webseed and not webseed.endswith("/"):
            fname = Path(urllib.parse.urlsplit(webseed).path).name or f"{tid}.bin"
            out_f = dest_dir / fname
            try:
                from .downloader import stream_download_resumable

                stream_download_resumable(webseed, out_f, min_speed_bps=0, retries=3)
                ok_dl = out_f.is_file() and out_f.stat().st_size > 0
                method = "webseed_http"
            except Exception as ex:
                err_msg = str(ex)

        if ok_dl:
            actual_b = sum(f.stat().st_size for f in dest_dir.rglob("*") if f.is_file())
            installed[tid] = {
                "id": tid,
                "name": item["name"],
                "category": cat,
                "family": item.get("family") or "",
                "local_dir": str(dest_dir.relative_to(vp)).replace("\\", "/"),
                "size_bytes": actual_b or int(item["size_bytes"]),
                "score_at_install": float(item["score"]),
                "snapshot_version": item.get("snapshot_version") or item.get("snapshot_date") or "",
                "method": method,
                "installed_at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
            }
            # Remove superseded same-family payload atomically after new payload verifies
            rep_id = item.get("replaces_id")
            if rep_id and rep_id != tid and rep_id in installed:
                old_rec = installed.pop(rep_id, None)
                if old_rec and old_rec.get("local_dir"):
                    shutil.rmtree(vp / str(old_rec["local_dir"]), ignore_errors=True)
            save_vault_torrent_state(vp, state)
            if item.get("action") == "upgrade":
                upgraded += 1
            else:
                downloaded += 1
            actions.append({"action": item.get("action", "download"), "id": tid, "method": method, "size_human": human_bytes(actual_b)})
            log(f"[ok] {tid} ({method}, {human_bytes(actual_b)})")
        else:
            failed += 1
            actions.append({"action": "failed", "id": tid, "error": err_msg or "aria2c not installed and no direct webseed URL"})
            log(f"[fail] {tid}: {err_msg or 'no aria2c / webseed'}")

    return {
        "ok": failed == 0,
        "dry_run": False,
        "aria2c_path": aria2,
        "metadata_bundle": meta_info,
        "plan": plan,
        "downloaded": downloaded,
        "upgraded": upgraded,
        "pruned": pruned,
        "failed": failed,
        "actions": actions,
    }


def search_top_torrents(
    query: str = "",
    *,
    root: Path | None = None,
    category: str | None = None,
    max_gb: float | None = None,
    limit: int = 20,
) -> dict[str, Any]:
    """Search the scored Top Open Torrents index by keyword, category, and size cap."""
    reg = load_top_torrents(root)
    q_toks = [t.lower() for t in re.findall(r"[A-Za-z0-9]+", query or "") if len(t) >= 2]
    items: list[dict[str, Any]] = []
    for t in reg.get("torrents") or []:
        if category and t.get("category") != category:
            continue
        if max_gb is not None and float(t.get("size_gb") or 0.0) > float(max_gb):
            continue
        if q_toks:
            hay = f"{t.get('id','')} {t.get('name','')} {t.get('category','')} {t.get('publisher','')} {t.get('notes','')} {' '.join(t.get('tags') or [])}".lower()
            if not any(tok in hay for tok in q_toks):
                continue
        items.append(t)
    lim = max(1, min(int(limit), 100))
    return {
        "ok": True,
        "query": query,
        "category": category,
        "total_matches": len(items),
        "generated_at": reg.get("generated_at", ""),
        "categories": reg.get("categories", {}),
        "torrents": items[:lim],
    }
