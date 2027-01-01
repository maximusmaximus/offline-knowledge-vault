"""PirateFace (pirateface.co/models) live tracker for top stock & uncensored GGUF models.

Fetches live seeder rankings and featured launches from pirateface.co, classifies open-weight
GGUF repositories into top Stock vs. Uncensored/Abliterated tracks, resolves direct-download
Hugging Face GGUF weights (+ LFS SHA-256 + optional mmproj vision projector), and preserves
BitTorrent magnet & PirateFace HTTP webseed fallback URLs.
"""
from __future__ import annotations

import datetime as dt
import json
import os
import re
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

from . import UA, find_root, human_bytes

PIRATEFACE_BASE = "https://pirateface.co"
PIRATEFACE_TOP_GGUFS_URL = f"{PIRATEFACE_BASE}/api/models/top-seeded-ggufs"
PIRATEFACE_FEATURED_URL = f"{PIRATEFACE_BASE}/api/launches/featured"
PIRATEFACE_TOTALS_URL = f"{PIRATEFACE_BASE}/api/stats/totals"

UNCENSORED_RE = re.compile(
    r"(?:uncensored|abliterated|obliterated|heretic|lorablated|unfiltered|dolphin|nous-hermes)",
    re.I,
)
NON_LLM_EXCLUDE_RE = re.compile(
    r"(?:nsfw|z-image|flux|sdxl|sd3|wan-|silero-vad|parakeet|audio\d*-tts|tts-|dac\d|whisper|lora-gguf|-lora-|-lora$|embedding|bge-|reranker)",
    re.I,
)
PREFERRED_QUANT_ORDER = (
    "ud-q4_k_m",
    "q4_k_m",
    "i1-q4_k_m",
    "ud-iq4_xs",
    "ad-iq4_xs",
    "iq4_xs",
    "q4_k_s",
    "q4_0",
    "ud-q5_k_m",
    "q5_k_m",
    "q3_k_m",
    "q8_0",
)


def _fetch_json(url: str, *, timeout: int = 20) -> Any:
    hdrs = {"User-Agent": UA, "Accept": "application/json"}
    if "huggingface.co" in url and os.environ.get("HF_TOKEN"):
        hdrs["Authorization"] = "Bearer " + os.environ["HF_TOKEN"]
    req = urllib.request.Request(url, headers=hdrs)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8", errors="replace"))


def extract_magnet_webseed(magnet: str | None) -> str | None:
    """Extract the `ws=` HTTP webseed URL embedded in a PirateFace magnet link."""
    if not magnet or "?" not in magnet:
        return None
    qs = urllib.parse.parse_qs(magnet.split("?", 1)[1])
    ws = qs.get("ws") or []
    return ws[0] if ws else None


def is_uncensored_repo(repo_id: str) -> bool:
    """Return True if a repository ID identifies an uncensored/abliterated/obliterated model."""
    return bool(UNCENSORED_RE.search(repo_id or ""))


def is_llm_candidate(repo_id: str) -> bool:
    """Return True if repo_id is a general-purpose text or multimodal LLM (not audio/image/LoRA)."""
    if not repo_id or "/" not in repo_id:
        return False
    return not bool(NON_LLM_EXCLUDE_RE.search(repo_id))


def infer_ram_tier(repo_id: str, size_bytes: int | None = None) -> str:
    """Classify a model into `compact` (<=4 GB), `laptop` (<=10 GB), or `workstation` (>10 GB)."""
    if size_bytes is not None and size_bytes > 0:
        gb = size_bytes / 1e9
        if gb <= 3.5:
            return "compact"
        if gb <= 9.5:
            return "laptop"
        return "workstation"
    m = re.search(r"(\d+(?:\.\d+)?)b\b", (repo_id or "").lower())
    if m:
        params = float(m.group(1))
        if params <= 4.0:
            return "compact"
        if params <= 14.0:
            return "laptop"
        return "workstation"
    return "laptop"


def pick_preferred_gguf(
    tree_items: list[dict[str, Any]],
    *,
    want_file: str | None = None,
    file_regex: str | None = None,
    prefer_quants: tuple[str, ...] = PREFERRED_QUANT_ORDER,
) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
    """Select the best main GGUF weight file (and optional mmproj vision projector) from an HF tree."""
    ggufs = [
        f for f in tree_items
        if f.get("type", "file") == "file" and str(f.get("path", "")).lower().endswith(".gguf")
    ]
    if not ggufs:
        return None, None

    mmprojs = [f for f in ggufs if "mmproj" in f["path"].lower() or "/vision/" in f["path"].lower()]
    mmproj = None
    if mmprojs:
        mmprojs.sort(key=lambda x: (0 if "q8_0" in x["path"].lower() else (1 if "f16" in x["path"].lower() else 2), x.get("size") or 0))
        mmproj = mmprojs[0]

    # Exclude auxiliary projectors/draft/MTP/imatrix/split part > 1 unless explicitly matched
    main_candidates = []
    for f in ggufs:
        low = f["path"].lower()
        if any(skip in low for skip in ("mmproj", "/vision/", "/audio/", "/tts/", "imatrix", "dflash", "dspark", "/mtp/", "mtp-")):
            continue
        # Avoid tiny <100 MB auxiliary/draft shards or non-first split parts
        sz = int((f.get("lfs") or {}).get("size") or f.get("size") or 0)
        if sz and sz < 100_000_000:
            continue
        m_part = re.search(r"-(\d{5})-of-(\d{5})\.gguf$", low)
        if m_part and m_part.group(1) != "00001":
            continue
        main_candidates.append(f)

    if want_file:
        for f in ggufs:
            if f["path"] == want_file or Path(f["path"]).name == want_file:
                return f, mmproj

    if file_regex:
        rx = re.compile(file_regex, re.I)
        for f in main_candidates or ggufs:
            if rx.search(f["path"]):
                return f, mmproj

    pool = main_candidates
    if not pool:
        return None, mmproj
    for q in prefer_quants:
        matches = [f for f in pool if q in f["path"].lower()]
        if matches:
            # Prefer single-file (non-split) over multi-part splits, then reasonable size
            matches.sort(key=lambda x: (1 if "-00001-of-" in x["path"].lower() else 0, x.get("size") or 0))
            return matches[0], mmproj

    # Fallback: pick median-sized GGUF
    pool.sort(key=lambda x: x.get("size") or 0)
    return pool[len(pool) // 2], mmproj


def resolve_hf_gguf_metadata(
    repo_id: str,
    *,
    want_file: str | None = None,
    file_regex: str | None = None,
    timeout: int = 20,
) -> dict[str, Any] | None:
    """Resolve direct download URL, exact size, commit version & LFS sha256 from Hugging Face."""
    try:
        info = _fetch_json(f"https://huggingface.co/api/models/{repo_id}", timeout=timeout)
        tree = _fetch_json(f"https://huggingface.co/api/models/{repo_id}/tree/main?recursive=true", timeout=timeout)
    except Exception:
        return None
    if not isinstance(tree, list):
        return None
    hit, mmproj = pick_preferred_gguf(tree, want_file=want_file, file_regex=file_regex)
    if not hit:
        return None

    fname = hit["path"]
    lfs = hit.get("lfs") or {}
    size = int(lfs.get("size") or hit.get("size") or 0)
    sha256 = str(lfs.get("oid") or "").lower()
    mod = str(info.get("lastModified") or "")[:10] or None
    commit = str(info.get("sha") or "")[:12]
    ver = f"{mod} ({commit})" if (mod and commit) else (commit or mod or "main")
    dl_url = f"https://huggingface.co/{repo_id}/resolve/main/{urllib.parse.quote(fname)}?download=true"

    # If this is a multi-part split GGUF (-00001-of-0000N), note total split size and part URLs
    split_parts: list[dict[str, Any]] = []
    m_part = re.search(r"-00001-of-(\d{5})\.gguf$", fname, re.I)
    if m_part:
        prefix = fname[: m_part.start()]
        for item in tree:
            p = str(item.get("path") or "")
            if p.startswith(prefix) and re.search(r"-\d{5}-of-\d{5}\.gguf$", p, re.I):
                ilfs = item.get("lfs") or {}
                split_parts.append({
                    "path": p,
                    "size": int(ilfs.get("size") or item.get("size") or 0),
                    "sha256": str(ilfs.get("oid") or "").lower(),
                    "url": f"https://huggingface.co/{repo_id}/resolve/main/{urllib.parse.quote(p)}?download=true",
                })
        split_parts.sort(key=lambda x: x["path"])

    out: dict[str, Any] = {
        "repo_id": repo_id,
        "file_path": fname,
        "file_name": Path(fname).name,
        "url": dl_url,
        "model_url": f"https://huggingface.co/{repo_id}",
        "size": size,
        "size_human": human_bytes(size),
        "latest": ver,
        "date": mod,
        "ram_tier": infer_ram_tier(repo_id, size),
        "is_split": bool(split_parts),
        "total_split_size": sum(p["size"] for p in split_parts) if split_parts else size,
    }
    if split_parts:
        out["split_parts"] = split_parts
    if len(sha256) == 64:
        out["sha256"] = sha256
    if mmproj:
        mlfs = mmproj.get("lfs") or {}
        msize = int(mlfs.get("size") or mmproj.get("size") or 0)
        out["mmproj"] = {
            "path": mmproj["path"],
            "file_name": Path(mmproj["path"]).name,
            "size": msize,
            "size_human": human_bytes(msize),
            "url": f"https://huggingface.co/{repo_id}/resolve/main/{urllib.parse.quote(mmproj['path'])}?download=true",
            "sha256": str(mlfs.get("oid") or "").lower(),
        }
    return out


def default_cache_path(root: Path | None = None) -> Path:
    return (root or find_root()) / "status" / "pirateface.json"


def load_pirateface_cache(cache_path: Path | None = None) -> dict[str, Any]:
    p = cache_path or default_cache_path()
    if p.exists():
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                return data
        except Exception:
            pass
    return {}


def save_pirateface_cache(payload: dict[str, Any], cache_path: Path | None = None) -> Path:
    p = cache_path or default_cache_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, p)
    return p


def fetch_pirateface_snapshot(
    *,
    stock_n: int = 5,
    uncensored_n: int = 5,
    limit: int = 60,
    resolve_hf: bool = True,
    max_ram_tier: str | None = None,
    cache_path: Path | None = None,
    timeout: int = 20,
) -> dict[str, Any]:
    """Fetch live PirateFace Top-N Stock & Top-N Uncensored GGUF leaderboards (with offline fallback)."""
    tier_order = {"compact": 1, "laptop": 2, "workstation": 3}
    max_rank = tier_order.get(str(max_ram_tier or "").lower(), 3)

    try:
        top_data = _fetch_json(f"{PIRATEFACE_TOP_GGUFS_URL}?limit={max(20, int(limit))}", timeout=timeout)
        items = top_data.get("items") or [] if isinstance(top_data, dict) else []
        try:
            featured = _fetch_json(PIRATEFACE_FEATURED_URL, timeout=12)
            featured_ids = list((featured or {}).get("repoIds") or [])
        except Exception:
            featured_ids = []
        try:
            totals_raw = _fetch_json(PIRATEFACE_TOTALS_URL, timeout=12)
            totals = (totals_raw or {}).get("totals") or {}
            last_scrape = (totals_raw or {}).get("lastTrackerScrape")
        except Exception:
            totals = {}
            last_scrape = None
    except Exception as ex:
        cached = load_pirateface_cache(cache_path)
        if cached:
            cached["source"] = "cache_offline_fallback"
            cached["live_error"] = str(ex)
            return cached
        raise

    stock: list[dict[str, Any]] = []
    uncensored: list[dict[str, Any]] = []
    seen_repos: set[str] = set()

    for raw in items:
        rid = str(raw.get("repoId") or "").strip()
        if not rid or rid in seen_repos or not is_llm_candidate(rid):
            continue
        seen_repos.add(rid)
        unc = is_uncensored_repo(rid)
        bucket = uncensored if unc else stock
        want_n = uncensored_n if unc else stock_n
        if len(bucket) >= want_n:
            if len(stock) >= stock_n and len(uncensored) >= uncensored_n:
                break
            continue

        magnet = str(raw.get("magnet") or "")
        entry: dict[str, Any] = {
            "repo_id": rid,
            "track": "uncensored" if unc else "stock",
            "seeders": int(raw.get("seeders") or 0),
            "magnet": magnet,
            "webseed": extract_magnet_webseed(magnet),
            "pirateface_url": f"{PIRATEFACE_BASE}/model/{rid}",
            "ram_tier": infer_ram_tier(rid),
        }
        if resolve_hf:
            hf = resolve_hf_gguf_metadata(rid, timeout=timeout)
            if hf:
                entry.update({
                    "file_path": hf["file_path"],
                    "file_name": hf["file_name"],
                    "url": hf["url"],
                    "model_url": hf["model_url"],
                    "size": hf["size"],
                    "size_human": hf["size_human"],
                    "latest": hf["latest"],
                    "date": hf["date"],
                    "sha256": hf.get("sha256"),
                    "ram_tier": hf["ram_tier"],
                    "is_split": hf["is_split"],
                    "total_split_size": hf["total_split_size"],
                })
                if hf.get("mmproj"):
                    entry["mmproj"] = hf["mmproj"]
            else:
                # Skip repos with zero downloadable GGUF files on HF when resolving strictly
                continue

        if tier_order.get(entry["ram_tier"], 2) > max_rank:
            continue
        entry["rank"] = len(bucket) + 1
        bucket.append(entry)

    payload: dict[str, Any] = {
        "fetched_at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
        "source": "live",
        "pirateface_url": f"{PIRATEFACE_BASE}/models",
        "totals": totals,
        "last_tracker_scrape": last_scrape,
        "featured_repo_ids": featured_ids,
        "stock": stock,
        "uncensored": uncensored,
        "raw_top_count": len(items),
    }
    if cache_path is not None:
        save_pirateface_cache(payload, cache_path)
    return payload


def get_pirateface_models(
    *,
    stock_n: int = 5,
    uncensored_n: int = 5,
    refresh: bool = False,
    max_ram_tier: str | None = None,
    root: Path | None = None,
    resolve_hf: bool = True,
) -> dict[str, Any]:
    """Return cached or freshly synced PirateFace Top Stock & Top Uncensored GGUF models."""
    cpath = default_cache_path(root)
    if not refresh:
        cached = load_pirateface_cache(cpath)
        if cached and cached.get("stock") and cached.get("uncensored"):
            return cached
    return fetch_pirateface_snapshot(
        stock_n=stock_n,
        uncensored_n=uncensored_n,
        resolve_hf=resolve_hf,
        max_ram_tier=max_ram_tier,
        cache_path=cpath,
    )


def resolve_pirateface_entry(c: dict[str, Any]) -> dict[str, Any]:
    """Catalog resolver (`check.type == 'pirateface'`) resolving PirateFace + Hugging Face metadata.

    Supports either:
      - Pinned PirateFace-tracked repo: `repo` (+ optional `file` / `file_regex`)
      - Dynamic leaderboard slot: `track` (`stock`|`uncensored`) + `rank` (`1..5`) + optional `fallback_repo`/`fallback_file`
    """
    repo = c.get("repo")
    want_file = c.get("file")
    file_regex = c.get("file_regex")
    track = str(c.get("track") or ("uncensored" if is_uncensored_repo(str(repo or "")) else "stock"))
    magnet = None
    webseed = None
    seeders = None

    # Fetch live top list to attach live seeder count / magnet / dynamic rank resolution
    try:
        top_data = _fetch_json(f"{PIRATEFACE_TOP_GGUFS_URL}?limit=60", timeout=15)
        items = top_data.get("items") or [] if isinstance(top_data, dict) else []
    except Exception:
        items = []

    if repo:
        hit_pf = next((x for x in items if str(x.get("repoId", "")).lower() == str(repo).lower()), None)
        if hit_pf:
            seeders = int(hit_pf.get("seeders") or 0)
            magnet = hit_pf.get("magnet")
            webseed = extract_magnet_webseed(magnet)
    else:
        # Dynamic slot resolution: pick rank-th item in stock or uncensored track
        rank = max(1, int(c.get("rank", 1)))
        filtered = [
            x for x in items
            if is_llm_candidate(str(x.get("repoId") or ""))
            and (is_uncensored_repo(str(x.get("repoId") or "")) == (track == "uncensored"))
        ]
        if len(filtered) >= rank:
            chosen = filtered[rank - 1]
            repo = chosen.get("repoId")
            seeders = int(chosen.get("seeders") or 0)
            magnet = chosen.get("magnet")
            webseed = extract_magnet_webseed(magnet)
        elif c.get("fallback_repo"):
            repo = c["fallback_repo"]
            want_file = want_file or c.get("fallback_file")

    if not repo:
        raise RuntimeError(f"PirateFace entry could not resolve repo (track={track})")

    hf = resolve_hf_gguf_metadata(str(repo), want_file=want_file, file_regex=file_regex, timeout=25)
    if not hf and c.get("fallback_repo") and c["fallback_repo"] != repo:
        repo = c["fallback_repo"]
        hf = resolve_hf_gguf_metadata(str(repo), want_file=c.get("fallback_file"), file_regex=file_regex, timeout=25)
    if not hf:
        raise RuntimeError(f"No downloadable GGUF found on Hugging Face for PirateFace repo {repo}")

    out: dict[str, Any] = {
        "latest": hf["latest"],
        "date": hf["date"],
        "size": hf["size"],
        "url": hf["url"],
        "file_name": hf["file_name"],
        "model_url": hf["model_url"],
        "repo_id": repo,
        "track": track,
        "pirateface_url": f"{PIRATEFACE_BASE}/model/{repo}",
    }
    if hf.get("sha256"):
        out["sha256"] = hf["sha256"]
    if hf.get("is_split"):
        out["is_split"] = True
        out["total_split_size"] = int(hf.get("total_split_size") or hf["size"])
    if hf.get("split_parts"):
        out["split_parts"] = hf["split_parts"]
    if seeders is not None:
        out["seeders"] = seeders
    if magnet:
        out["magnet"] = magnet
    if webseed:
        out["webseed"] = webseed
    return out
