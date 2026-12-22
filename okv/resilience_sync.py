"""Zero-dependency resilience & open-education sync + offline RAG search engine.

Provides native resumable sync & offline full-text retrieval for high-impact resilience guides:
  - `hesperian_wiki`: Mirrors all ~2,100 English Hesperian HealthWiki chapters (Where There Is No
    Doctor, Where There Is No Dentist, A Book for Midwives, Where Women Have No Doctor, Disabled
    Village Children, Community Guide to Environmental Health, etc.) as clean offline Markdown
    with exact book/chapter citations, plus optional chapter PDFs and open-copyright attribution.
  - `openstax_pdfs`: Queries the OpenStax public Wagtail CMS API and downloads all live peer-reviewed
    CC-BY textbooks (STEM, Anatomy & Physiology, Nursing, Pharmacology, Physics, Chemistry, Biology,
    Calculus, Manufacturing, Economics, etc.) with resumable streaming and SHA-256 verification.

Also provides `search_resilience_guides()` so local LLMs, MCP clients, Hermes agents, and the
Village Health Worker / Farmer Mentor / Energy Advisor personas can search Hesperian chapters,
OpenStax textbooks, and WHO Essential Medicines lists 100% offline with grounded citations.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import os
import re
import shutil
import sqlite3
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Callable

from . import UA, find_root, human_bytes
from .catalog import get_ssl_context, load_catalog
from .downloader import file_hash, stream_download_resumable
from .drives import DEFAULT_HEADROOM_PCT, compute_drive_budget, inspect_vault_dir

HESPERIAN_API_URL = "https://en.hesperian.org/w/api.php"
OPENSTAX_API_URL = "https://openstax.org/apps/cms/api/v2/pages/?type=books.Book&fields=title,pdf_url,high_resolution_pdf_url,book_state&limit=200"

RESILIENCE_STATE_FILE = ".okv-resilience-state.json"
RESILIENCE_INDEX_FILE = "index.json"
RESILIENCE_FTS_FILE = "resilience_fts.sqlite"

HESPERIAN_LICENSE_TEXT = """Hesperian Health Guides — Open Copyright Notice
================================================
Source: https://en.hesperian.org/hhg/HealthWiki (Hesperian Health Guides)

Hesperian Health Guides encourages others to copy, reproduce, or adapt to meet local needs
any or all parts of these books, including the illustrations, provided that the parts reproduced
are distributed free or at cost — not for profit — and credit is given to Hesperian Health Guides.

CRITICAL MEDICAL DISCLAIMER:
These materials are provided for educational and austere-setting reference only. They are NOT a
substitute for professional medical diagnosis or emergency care whenever qualified care is available.
"""


def _http_get_json(url: str, *, timeout: int = 30) -> Any:
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout, context=get_ssl_context()) as resp:
        return json.loads(resp.read().decode("utf-8", "replace"))


def _safe_name(name: str, fallback: str, *, max_len: int = 110) -> str:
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
    sf = col_dir / RESILIENCE_STATE_FILE
    if not sf.exists():
        return {}
    try:
        data = json.loads(sf.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _save_state(col_dir: Path, state: dict[str, Any]) -> None:
    col_dir.mkdir(parents=True, exist_ok=True)
    sf = col_dir / RESILIENCE_STATE_FILE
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
    idx = col_dir / RESILIENCE_INDEX_FILE
    tmp = idx.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(doc, indent=2), encoding="utf-8")
    os.replace(tmp, idx)


def _collection_dir(vault_dir: Path, category: str, folder: str) -> Path:
    return Path(vault_dir).expanduser() / category / folder


def _wikitext_to_markdown(title: str, wikitext: str, *, default_book: str = "") -> tuple[str, list[str], str]:
    """Convert Hesperian MediaWiki markup to clean searchable Markdown and extract official Hesperian PDF URLs."""
    pdfs = sorted({
        m.group(0).replace("http://", "https://", 1)
        for m in re.finditer(r"https?://[^\s|}<>\"']+\.pdf", wikitext, re.I)
        if urllib.parse.urlparse(m.group(0)).netloc.lower().endswith("hesperian.org")
    })
    book = default_book.strip()
    if not book:
        bm = re.search(r"\bbooktitle\s*=\s*([^|}\n]+)", wikitext, re.I)
        if bm:
            book = bm.group(1).strip()
        elif ":" in title:
            book = title.split(":", 1)[0].replace("_", " ").strip()

    txt = wikitext
    # Remove noisy MediaWiki navigation templates while preserving readable clinical content
    txt = re.sub(r"\{\{(?:bctrail|DISPLAYTITLE|SideSupplement|chaptertoc|DEFAULTSORT|LanguageBar)[^}]*\}\}", "", txt, flags=re.I | re.S)
    txt = re.sub(r"<!--.*?-->", "", txt, flags=re.S)
    # Headings == H2 == -> ## H2
    for lvl in (5, 4, 3, 2):
        eq = "=" * lvl
        txt = re.sub(rf"^{eq}\s*(.+?)\s*{eq}\s*$", lambda m, n=lvl: f"{'#' * n} {m.group(1).strip()}", txt, flags=re.M)
    # Internal links [[Target|Label]] -> Label, [[Target]] -> Target
    txt = re.sub(r"\[\[(?:File|Image):[^\]]+\]\]", "", txt, flags=re.I)
    txt = re.sub(r"\[\[[^\]|]+\|([^\]]+)\]\]", r"\1", txt)
    txt = re.sub(r"\[\[([^\]]+)\]\]", r"\1", txt)
    # Bold/italic wikitext
    txt = re.sub(r"'''([^']+)'''", r"**\1**", txt)
    txt = re.sub(r"''([^']+)''", r"*\1*", txt)
    # Strip remaining HTML tags cleanly while preserving list items & line breaks
    txt = re.sub(r"</?(?:br|p|div|tr|li)\b[^>]*>", "\n", txt, flags=re.I)
    txt = re.sub(r"<[^>]+>", "", txt)
    # Collapse leftover simple templates cleanly
    txt = re.sub(r"\{\{[^{}]{1,120}\}\}", "", txt)
    txt = re.sub(r"\n{3,}", "\n\n", txt).strip()

    header = [f"# {title}"]
    if book:
        header.append(f"**Book:** {book}")
    header.append("**Source:** Hesperian Health Guides (https://en.hesperian.org/hhg/) — Open Copyright (non-commercial, attribution required)")
    header.append("**Disclaimer:** Educational austere-medicine reference only; seek professional care when available.")
    if pdfs:
        header.append("**Chapter PDF(s):** " + ", ".join(pdfs))
    md = "\n".join(header) + "\n\n---\n\n" + txt + "\n"
    return md, pdfs, book


def list_resilience_collections(
    catalog_file: Path | None = None,
    vault_dir: Path | None = None,
    *,
    headroom_pct: float = DEFAULT_HEADROOM_PCT,
) -> list[dict[str, Any]]:
    """Return all cataloged auto-syncable resilience & open-education collections with local vault status."""
    cf = catalog_file or (find_root() / "catalog.yaml")
    entries = load_catalog(cf)
    out: list[dict[str, Any]] = []
    for e in entries:
        cfg = e.get("sync_resilience")
        if not isinstance(cfg, dict) or not cfg.get("provider"):
            continue
        provider = str(cfg["provider"]).strip()
        folder = str(cfg.get("folder") or e["id"]).strip()
        cat = str(e.get("category") or "medical")
        max_gb = float(cfg.get("max_gb") or e.get("size_gb") or 5.0)
        min_free_gb = float(cfg.get("min_free_gb") or 0.5)
        include_pdfs = bool(cfg.get("include_pdfs", True))
        default_max_items = int(cfg.get("default_max_items") or 3000)

        local_items = 0
        local_bytes = 0
        col_dir: Path | None = None
        drive_supports: bool | None = None
        if vault_dir:
            vp = Path(vault_dir).expanduser()
            col_dir = _collection_dir(vp, cat, folder)
            st = _load_state(col_dir)
            for rec in st.values():
                rel = str(rec.get("file") or "")
                if rel and (col_dir / rel).is_file():
                    local_items += 1
                    local_bytes += int(rec.get("size_bytes") or 0)
            info = inspect_vault_dir(vp) if vp.exists() else {}
            budget = compute_drive_budget(vp, manifest=info, headroom_pct=headroom_pct)
            drive_supports = int(budget["usable_free_bytes"]) >= int(min_free_gb * 1024**3) or local_items > 0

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
            "include_pdfs": include_pdfs,
            "default_max_items": default_max_items,
            "tiers": list(e.get("tiers") or []),
            "local_dir": str(col_dir) if col_dir else None,
            "local_items": local_items,
            "local_bytes": local_bytes,
            "local_human": human_bytes(local_bytes),
            "drive_supports": drive_supports,
        })
    return out


def _discover_hesperian_namespaces() -> list[tuple[int, str]]:
    """Discover all official English book content namespaces on Hesperian HealthWiki (e.g. ns=730..904 + ns=0)."""
    try:
        info = _http_get_json(
            f"{HESPERIAN_API_URL}?action=query&meta=siteinfo&siprop=namespaces&format=json",
            timeout=30,
        )
        ns_map = (info.get("query") or {}).get("namespaces") or {}
        found: list[tuple[int, str]] = []
        for k, v in sorted(ns_map.items(), key=lambda kv: int(kv[0])):
            ns_id = int(k)
            if ns_id < 0 or (ns_id % 2 != 0):
                continue
            if "content" in v and (ns_id >= 700 or ns_id == 0):
                found.append((ns_id, str(v.get("*") or "")))
        if found:
            # Prefer rich book namespaces (>=700) first, followed by main index namespace 0
            found.sort(key=lambda x: (0 if x[0] >= 700 else 1, x[0]))
            return found
    except Exception:
        pass
    return [(0, "")]


def _sync_hesperian_wiki(
    spec: dict[str, Any],
    col_dir: Path,
    *,
    budget_bytes: int,
    min_free_floor: int,
    max_items: int,
    include_pdfs: bool,
    dry_run: bool,
    verify: bool,
    on_log: Callable[[str], None],
) -> dict[str, Any]:
    state = _load_state(col_dir)
    used_bytes = sum(int(r.get("size_bytes") or 0) for r in state.values() if r.get("file") and (col_dir / str(r["file"])).is_file())
    namespaces = _discover_hesperian_namespaces()
    on_log(
        f"[hesperian] syncing English HealthWiki across {len(namespaces)} book namespace(s) "
        f"(cap={human_bytes(budget_bytes)}, include_pdfs={include_pdfs}, used={human_bytes(used_bytes)})"
    )

    if not dry_run:
        col_dir.mkdir(parents=True, exist_ok=True)
        (col_dir / "LICENSE-HESPERIAN.txt").write_text(HESPERIAN_LICENSE_TEXT, encoding="utf-8")

    downloaded = skipped = failed = 0
    pdf_urls_discovered: dict[str, str] = {}
    processed = 0
    seen_pids: set[str] = set()
    items_out: list[dict[str, Any]] = []

    for ns_id, ns_book in namespaces:
        if processed >= max_items:
            break
        cont_params: dict[str, str] = {}
        while processed < max_items:
            batch_lim = min(50, max_items - processed)
            qs: dict[str, str] = {
                "action": "query",
                "generator": "allpages",
                "gapnamespace": str(ns_id),
                "gapfilterredir": "nonredirects",
                "gaplimit": str(batch_lim),
                "prop": "revisions",
                "rvprop": "content|ids|timestamp",
                "rvslots": "main",
                "format": "json",
            }
            qs.update(cont_params)
            data = _http_get_json(f"{HESPERIAN_API_URL}?{urllib.parse.urlencode(qs)}", timeout=30)
            pages = (data.get("query") or {}).get("pages") or {}
            if not pages:
                break

            batch_new = 0
            for pid_str, pg in sorted(pages.items(), key=lambda kv: str(kv[1].get("title") or "")):
                revs = pg.get("revisions") or []
                if not revs:
                    continue
                if pid_str in seen_pids:
                    continue
                seen_pids.add(pid_str)
                processed += 1
                title = str(pg.get("title") or f"page_{pid_str}")
                # Skip stray non-English template pages that occasionally live in ns=0
                if ns_id == 0 and title.startswith("\u041a\u0430\u043b\u044b\u043f:"):
                    skipped += 1
                    continue
                rev = revs[0]
                revid = str(rev.get("revid") or "")
                raw_wt = str(((rev.get("slots") or {}).get("main") or {}).get("*") or "")
                if len(raw_wt.strip()) < 40:
                    skipped += 1
                    continue

                item_key = f"page:{pid_str}"
                existing = state.get(item_key)
                if existing and existing.get("revid") == revid and existing.get("file") and (col_dir / str(existing["file"])).is_file():
                    for pu in (existing.get("pdf_urls") or []):
                        if urllib.parse.urlparse(pu).netloc.lower().endswith("hesperian.org"):
                            pdf_urls_discovered.setdefault(pu, existing.get("book") or ns_book)
                    skipped += 1
                    continue

                md, pdfs, book = _wikitext_to_markdown(title, raw_wt, default_book=ns_book)
                for pu in pdfs:
                    pdf_urls_discovered.setdefault(pu, book)

                book_slug = _safe_name(book or "General", "General", max_len=48)
                short_title = title.split(":", 1)[1].strip() if (ns_book and ":" in title) else title
                fname = _safe_name(f"{short_title}.md", f"page_{pid_str}.md", max_len=96)
                rel_file = f"chapters/{book_slug}/{fname}"
                md_bytes = md.encode("utf-8")

                if dry_run:
                    items_out.append({"id": item_key, "title": title, "book": book, "status": "planned", "size_bytes": len(md_bytes)})
                    continue

                out_path = col_dir / "chapters" / book_slug / fname
                out_path.parent.mkdir(parents=True, exist_ok=True)
                out_path.write_bytes(md_bytes)
                state[item_key] = {
                    "kind": "chapter_md",
                    "title": title,
                    "book": book,
                    "namespace": ns_id,
                    "revid": revid,
                    "file": rel_file,
                    "pdf_urls": pdfs,
                    "size_bytes": len(md_bytes),
                    "downloaded": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
                }
                used_bytes += len(md_bytes)
                downloaded += 1
                batch_new += 1
                items_out.append({"id": item_key, "title": title, "book": book, "status": "done", "file": rel_file, "size_bytes": len(md_bytes)})

            if not dry_run and batch_new > 0:
                _save_state(col_dir, state)
                if processed % 150 == 0 or batch_new > 0 and processed <= 50:
                    on_log(f"[hesperian] {ns_book or 'Index'}: {downloaded} synced, {skipped} unchanged ({len(pdf_urls_discovered)} PDFs found, {human_bytes(used_bytes)})")

            cont = data.get("continue") or {}
            if not cont:
                break
            cont_params = {k: str(v) for k, v in cont.items()}

    # Download discovered official Hesperian chapter PDFs within budget & drive headroom
    pdf_dl = 0
    if include_pdfs and pdf_urls_discovered:
        on_log(f"[hesperian] syncing {len(pdf_urls_discovered)} discovered chapter PDF(s)...")
        for pu, book in sorted(pdf_urls_discovered.items()):
            if used_bytes >= budget_bytes:
                on_log(f"[budget] reached {human_bytes(budget_bytes)} cap for Hesperian PDFs")
                break
            pkey = "pdf:" + hashlib.sha1(pu.encode("utf-8")).hexdigest()[:12]
            existing = state.get(pkey)
            if existing and existing.get("file") and (col_dir / str(existing["file"])).is_file():
                skipped += 1
                continue
            raw_pdf_name = Path(urllib.parse.urlparse(pu).path).name or f"{pkey}.pdf"
            safe_pdf = _safe_name(raw_pdf_name, f"{pkey}.pdf", max_len=96)
            rel_pdf = f"pdfs/{safe_pdf}"
            if dry_run:
                items_out.append({"id": pkey, "url": pu, "status": "planned_pdf", "file": rel_pdf})
                continue
            probe = col_dir if col_dir.exists() else col_dir.parent
            while not probe.exists() and probe.parent != probe:
                probe = probe.parent
            if shutil.disk_usage(probe).free < min_free_floor + 64 * 1024 * 1024:
                on_log("[headroom] stopping Hesperian PDF downloads to preserve drive headroom")
                break
            out_pdf = col_dir / "pdfs" / safe_pdf
            try:
                sz_got = stream_download_resumable(pu, out_pdf, min_speed_bps=0, retries=3)
                if sz_got < 1024:
                    out_pdf.unlink(missing_ok=True)
                    raise ValueError(f"Invalid PDF size ({sz_got} bytes)")
                sha = file_hash(out_pdf, "sha256") if verify else None
                state[pkey] = {
                    "kind": "chapter_pdf",
                    "title": raw_pdf_name,
                    "book": book,
                    "url": pu,
                    "file": rel_pdf,
                    "size_bytes": sz_got,
                    "sha256": sha,
                    "verify": "recorded" if verify else "skipped",
                    "downloaded": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
                }
                used_bytes += sz_got
                downloaded += 1
                pdf_dl += 1
                if pdf_dl % 10 == 0 or pdf_dl <= 3:
                    _save_state(col_dir, state)
                    on_log(f"[hesperian-pdf] {pdf_dl}/{len(pdf_urls_discovered)} PDFs synced ({human_bytes(used_bytes)})")
            except Exception as ex:
                failed += 1
                on_log(f"[error] Hesperian PDF {raw_pdf_name}: {ex}")

    if not dry_run:
        _save_state(col_dir, state)
        _save_index(col_dir, "hesperian_wiki", spec["id"], state)
        _build_hesperian_fts(col_dir, state)
    return {"downloaded": downloaded, "skipped": skipped, "failed": failed, "total_bytes": used_bytes, "items": items_out}


def _sync_openstax_pdfs(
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
    on_log(f"[openstax] fetching peer-reviewed CC-BY textbook catalog (cap={human_bytes(budget_bytes)}, used={human_bytes(used_bytes)})")
    doc = _http_get_json(OPENSTAX_API_URL, timeout=30)
    raw_items = doc.get("items") or []
    books = [
        b for b in raw_items
        if isinstance(b, dict)
        and (b.get("pdf_url") or b.get("high_resolution_pdf_url"))
        and b.get("book_state") in ("live", None, "")
    ]
    books.sort(key=lambda b: str(b.get("title") or "").lower())
    books = books[:max_items]
    on_log(f"[openstax] discovered {len(books)} live textbook PDF(s)")

    downloaded = skipped = failed = 0
    items_out: list[dict[str, Any]] = []

    for b in books:
        slug = str(((b.get("meta") or {}).get("slug")) or b.get("id") or "book")
        title = str(b.get("title") or slug)
        pdf_url = str(b.get("pdf_url") or b.get("high_resolution_pdf_url") or "").strip()
        if not pdf_url:
            continue

        existing = state.get(slug)
        if existing and existing.get("url") == pdf_url and existing.get("file") and (col_dir / str(existing["file"])).is_file():
            skipped += 1
            items_out.append({"id": slug, "title": title, "status": "already_on_disk", "file": existing["file"]})
            continue

        if used_bytes >= budget_bytes:
            on_log(f"[budget] reached {human_bytes(budget_bytes)} cap for OpenStax")
            break

        probe = col_dir if col_dir.exists() else col_dir.parent
        while not probe.exists() and probe.parent != probe:
            probe = probe.parent
        if shutil.disk_usage(probe).free < min_free_floor + 128 * 1024 * 1024:
            on_log("[headroom] stopping OpenStax sync to preserve drive headroom")
            break

        safe_pdf = _safe_name(f"{title}.pdf", f"{slug}.pdf", max_len=100)
        if dry_run:
            items_out.append({"id": slug, "title": title, "status": "planned", "file": safe_pdf, "url": pdf_url})
            on_log(f"[dry-run] {title} -> {safe_pdf}")
            continue

        out_path = col_dir / safe_pdf
        on_log(f"[get] {title} -> {safe_pdf}")
        try:
            sz_got = stream_download_resumable(pdf_url, out_path, min_speed_bps=0, retries=4)
            if sz_got < 4096:
                out_path.unlink(missing_ok=True)
                raise ValueError(f"Invalid PDF size ({sz_got} bytes)")
            sha = file_hash(out_path, "sha256") if verify else None
            state[slug] = {
                "title": title,
                "slug": slug,
                "url": pdf_url,
                "file": safe_pdf,
                "size_bytes": sz_got,
                "sha256": sha,
                "verify": "recorded" if verify else "skipped",
                "license": "CC-BY 4.0 (OpenStax)",
                "downloaded": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
            }
            _save_state(col_dir, state)
            used_bytes += sz_got
            downloaded += 1
            items_out.append({"id": slug, "title": title, "status": "done", "file": safe_pdf, "size_bytes": sz_got})
        except Exception as ex:
            failed += 1
            on_log(f"[error] OpenStax '{title}': {ex}")
            items_out.append({"id": slug, "title": title, "status": "error", "error": str(ex)[:140]})

    if not dry_run:
        _save_index(col_dir, "openstax_pdfs", spec["id"], state)
    return {"downloaded": downloaded, "skipped": skipped, "failed": failed, "total_bytes": used_bytes, "items": items_out}


def sync_resilience_collection(
    collection_or_id: str,
    vault_dir: Path,
    *,
    catalog_file: Path | None = None,
    max_gb: float | None = None,
    max_items: int | None = None,
    include_pdfs: bool | None = None,
    dry_run: bool = False,
    verify: bool = True,
    headroom_pct: float = DEFAULT_HEADROOM_PCT,
    on_log: Callable[[str], None] | None = None,
) -> dict[str, Any]:
    """Sync a cataloged resilience/education collection (Hesperian HealthWiki or OpenStax PDFs)."""
    def _log(msg: str) -> None:
        if on_log:
            on_log(msg)

    vp = Path(vault_dir).expanduser()
    cols = list_resilience_collections(catalog_file=catalog_file, vault_dir=vp, headroom_pct=headroom_pct)
    spec = next((c for c in cols if c["id"] == collection_or_id or c["provider"] == collection_or_id), None)
    if not spec:
        return {"ok": False, "error": f"Unknown resilience collection: {collection_or_id}"}

    info = inspect_vault_dir(vp) if vp.exists() else {}
    budget = compute_drive_budget(vp, manifest=info, headroom_pct=headroom_pct)
    usable = int(budget["usable_free_bytes"])
    min_free_bytes = int(float(spec["min_free_gb"]) * 1024**3)
    if usable < min_free_bytes and spec["local_items"] == 0:
        msg = f"Insufficient usable space above headroom ({human_bytes(usable)} < {spec['min_free_gb']:.1f} GiB)"
        _log(f"[skip] {spec['id']}: {msg}")
        return {"ok": False, "skipped_capacity": True, "id": spec["id"], "reason": msg, "downloaded": 0, "skipped": 0, "failed": 0}

    req_gb = float(max_gb if max_gb is not None else spec["default_max_gb"])
    cap_bytes = min(int(req_gb * 1024**3), usable + int(spec["local_bytes"]))
    min_floor = int(budget["reserved_headroom_bytes"])
    lim = int(max_items if max_items is not None else spec["default_max_items"])
    col_dir = _collection_dir(vp, spec["category"], spec["folder"])
    provider = spec["provider"]

    if provider == "hesperian_wiki":
        res = _sync_hesperian_wiki(
            spec, col_dir,
            budget_bytes=cap_bytes, min_free_floor=min_floor,
            max_items=lim,
            include_pdfs=bool(spec["include_pdfs"] if include_pdfs is None else include_pdfs),
            dry_run=dry_run, verify=verify, on_log=_log,
        )
    elif provider == "openstax_pdfs":
        res = _sync_openstax_pdfs(
            spec, col_dir,
            budget_bytes=cap_bytes, min_free_floor=min_floor,
            max_items=lim, dry_run=dry_run, verify=verify, on_log=_log,
        )
    else:
        return {"ok": False, "error": f"Unsupported resilience provider: {provider}"}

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


# ── Offline RAG Search Across Hesperian Chapters, OpenStax & WHO EML ─────────

def _build_hesperian_fts(hesp_dir: Path, state: dict[str, Any] | None = None) -> Path | None:
    """Build or refresh a compact SQLite FTS5 search index (`resilience_fts.sqlite`) for instant <10 ms offline RAG."""
    st = state if state is not None else _load_state(hesp_dir)
    chapters = [(k, r) for k, r in st.items() if r.get("kind") == "chapter_md" and r.get("file")]
    if not chapters:
        return None
    fts_path = hesp_dir / RESILIENCE_FTS_FILE
    tmp_path = hesp_dir / (RESILIENCE_FTS_FILE + ".tmp")
    sf = hesp_dir / RESILIENCE_STATE_FILE
    state_sig = f"{sf.stat().st_mtime_ns}:{len(chapters)}" if sf.exists() else f"0:{len(chapters)}"
    try:
        tmp_path.unlink(missing_ok=True)
        con = sqlite3.connect(str(tmp_path))
        try:
            con.execute("PRAGMA journal_mode=OFF")
            con.execute("PRAGMA synchronous=OFF")
            con.execute("CREATE TABLE meta (k TEXT PRIMARY KEY, v TEXT)")
            con.execute(
                "CREATE VIRTUAL TABLE chapters_fts USING fts5("
                "item_key UNINDEXED, book, title, rel_path UNINDEXED, pdf_urls UNINDEXED, body, "
                "tokenize='porter unicode61')"
            )
            rows: list[tuple[str, str, str, str, str, str]] = []
            for k, rec in chapters:
                rel = str(rec["file"])
                fp = hesp_dir / rel
                if not fp.is_file():
                    continue
                try:
                    raw = fp.read_text(encoding="utf-8", errors="replace")
                except OSError:
                    continue
                body = raw.split("---", 1)[1].strip() if "---" in raw else raw
                rows.append((
                    k,
                    str(rec.get("book") or ""),
                    str(rec.get("title") or fp.stem),
                    rel,
                    json.dumps(rec.get("pdf_urls") or []),
                    body,
                ))
            con.executemany(
                "INSERT INTO chapters_fts(item_key, book, title, rel_path, pdf_urls, body) VALUES (?,?,?,?,?,?)",
                rows,
            )
            con.execute("INSERT OR REPLACE INTO meta(k, v) VALUES ('state_sig', ?)", (state_sig,))
            con.execute("INSERT OR REPLACE INTO meta(k, v) VALUES ('chapter_count', ?)", (str(len(rows)),))
            con.commit()
        finally:
            con.close()
        os.replace(tmp_path, fts_path)
        return fts_path
    except Exception:
        tmp_path.unlink(missing_ok=True)
        return None


def _search_hesperian_fts(hesp_dir: Path, tokens: list[str], limit: int) -> list[tuple[float, dict[str, Any]]] | None:
    """Query pre-built SQLite FTS5 index for instant BM25-ranked Hesperian chapters (returns None to fall back)."""
    fts_path = hesp_dir / RESILIENCE_FTS_FILE
    if not fts_path.is_file():
        return None
    safe_toks = [re.sub(r"[^a-z0-9_]", "", t.lower()) for t in tokens]
    safe_toks = [t for t in safe_toks if len(t) >= 2][:8]
    if not safe_toks:
        return None
    fts_q = " OR ".join(f'"{t}"' for t in dict.fromkeys(safe_toks))
    try:
        con = sqlite3.connect(f"file:{fts_path}?mode=ro", uri=True, timeout=2.0)
        try:
            cur = con.execute(
                "SELECT book, title, rel_path, pdf_urls, "
                "snippet(chapters_fts, 5, '', '', ' ... ', 36), "
                "bm25(chapters_fts, 0.0, 2.0, 5.0, 0.0, 0.0, 1.0) AS rank "
                "FROM chapters_fts WHERE chapters_fts MATCH ? "
                "ORDER BY rank ASC LIMIT ?",
                (fts_q, max(limit * 2, 12)),
            )
            out: list[tuple[float, dict[str, Any]]] = []
            for book, title, rel, pdfs_json, snip, rank in cur.fetchall():
                try:
                    pdfs = json.loads(pdfs_json) if pdfs_json else []
                except Exception:
                    pdfs = []
                # Convert negative BM25 score (more negative = better) to positive descending score
                score = round(max(1.0, 30.0 - float(rank or 0.0)), 2)
                out.append((score, {
                    "source": "hesperian",
                    "book": book or "",
                    "title": title or "",
                    "path": str(hesp_dir / rel),
                    "rel_path": f"medical/hesperian-health-guides/{rel}",
                    "pdf_urls": pdfs,
                    "snippet": re.sub(r"\s+", " ", str(snip or "")).strip(),
                    "score": score,
                    "disclaimer": "Educational austere-medicine reference (Hesperian Health Guides); seek professional care when available.",
                }))
            return out
        finally:
            con.close()
    except Exception:
        return None


def search_resilience_guides(
    query: str,
    vault_dir: Path | None,
    *,
    source: str = "all",
    limit: int = 8,
) -> dict[str, Any]:
    """Offline full-text search across Hesperian Health Guides (.md / FTS5), OpenStax textbooks, and WHO EML PDFs."""
    q = (query or "").strip()
    if not q:
        return {"query": "", "results": [], "sources_present": {}}
    tokens = [t.lower() for t in re.findall(r"[a-zA-Z0-9_-]{2,}", q)]
    if not tokens:
        tokens = [q.lower()]

    vp = Path(vault_dir).expanduser() if vault_dir else None
    if not vp or not vp.exists():
        return {"query": q, "results": [], "sources_present": {}, "note": "Vault directory not mounted"}

    src_filter = (source or "all").lower().strip()
    lim = max(1, min(30, int(limit)))
    hits: list[tuple[float, dict[str, Any]]] = []
    sources_present: dict[str, int] = {}

    # 1. Hesperian Health Guides (instant SQLite FTS5 when indexed, transparent scan fallback otherwise)
    hesp_dir = vp / "medical" / "hesperian-health-guides"
    if hesp_dir.is_dir():
        st = _load_state(hesp_dir)
        ch_count = sum(1 for r in st.values() if r.get("kind") == "chapter_md")
        sources_present["hesperian_chapters"] = ch_count
        sources_present["hesperian_pdfs"] = sum(1 for r in st.values() if r.get("kind") == "chapter_pdf")
        if src_filter in ("all", "hesperian", "medical"):
            fts_path = hesp_dir / RESILIENCE_FTS_FILE
            if ch_count >= 25 and not fts_path.is_file():
                _build_hesperian_fts(hesp_dir, st)
            fts_hits = _search_hesperian_fts(hesp_dir, tokens, lim)
            if fts_hits is not None:
                hits.extend(fts_hits)
            else:
                for k, rec in st.items():
                    if rec.get("kind") != "chapter_md":
                        continue
                    rel = str(rec.get("file") or "")
                    fp = hesp_dir / rel
                    if not fp.is_file():
                        continue
                    title = str(rec.get("title") or fp.stem)
                    book = str(rec.get("book") or "")
                    title_low = (title + " " + book).lower()
                    score = float(sum(5 for t in tokens if t in title_low))
                    snippet = ""
                    try:
                        body = fp.read_text(encoding="utf-8", errors="replace")
                        body_low = body.lower()
                        body_hits = sum(body_low.count(t) for t in tokens)
                        if body_hits == 0 and score == 0:
                            continue
                        score += min(25, body_hits)
                        pos = -1
                        for t in tokens:
                            idx = body_low.find(t, body_low.find("---") + 3 if "---" in body_low else 0)
                            if idx != -1:
                                pos = idx
                                break
                        if pos != -1:
                            snippet = re.sub(r"\s+", " ", body[max(0, pos - 90): min(len(body), pos + 260)]).strip()
                    except OSError:
                        if score == 0:
                            continue
                    if score > 0:
                        hits.append((score, {
                            "source": "hesperian",
                            "book": book,
                            "title": title,
                            "path": str(fp),
                            "rel_path": f"medical/hesperian-health-guides/{rel}",
                            "pdf_urls": rec.get("pdf_urls") or [],
                            "snippet": snippet,
                            "score": score,
                            "disclaimer": "Educational austere-medicine reference (Hesperian Health Guides); seek professional care when available.",
                        }))

    # 2. OpenStax CC-BY Textbooks
    ost_dir = vp / "education" / "openstax"
    if ost_dir.is_dir():
        st = _load_state(ost_dir)
        sources_present["openstax_books"] = len(st)
        if src_filter in ("all", "openstax", "education"):
            for slug, rec in st.items():
                title = str(rec.get("title") or slug)
                rel = str(rec.get("file") or "")
                low = (title + " " + slug).lower()
                score = sum(6 for t in tokens if t in low)
                if score > 0 and (ost_dir / rel).is_file():
                    hits.append((score, {
                        "source": "openstax",
                        "title": title,
                        "path": str(ost_dir / rel),
                        "rel_path": f"education/openstax/{rel}",
                        "size_human": human_bytes(rec.get("size_bytes")),
                        "license": rec.get("license") or "CC-BY 4.0 (OpenStax)",
                        "score": score,
                    }))

    # 3. WHO Essential Medicines Lists (Adult & Children PDFs)
    med_dir = vp / "medical"
    if med_dir.is_dir():
        who_pdfs = sorted(med_dir.glob("*WHO*EML*.pdf"))
        sources_present["who_eml_pdfs"] = len(who_pdfs)
        if src_filter in ("all", "who", "medical"):
            who_kw = ("who", "eml", "essential", "medicine", "medicines", "drug", "dosing", "pediatric", "children", "antibiotic", "formulary")
            if any(t in who_kw for t in tokens):
                for wp in who_pdfs:
                    is_child = ".03" in wp.name or "child" in wp.name.lower()
                    hits.append((8, {
                        "source": "who_eml",
                        "title": "WHO Model List of Essential Medicines for Children (9th List)" if is_child else "WHO Model List of Essential Medicines (23rd List, Adult)",
                        "path": str(wp),
                        "rel_path": f"medical/{wp.name}",
                        "size_human": human_bytes(wp.stat().st_size),
                        "score": 8,
                        "disclaimer": "Authoritative WHO formulary reference; verify age/weight dosing clinically.",
                    }))

    hits.sort(key=lambda x: (-x[0], x[1].get("title", "")))
    return {
        "query": q,
        "source": src_filter,
        "total_matches": len(hits),
        "sources_present": sources_present,
        "results": [h[1] for h in hits[: max(1, min(30, int(limit)))]],
    }
