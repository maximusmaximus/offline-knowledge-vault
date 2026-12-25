"""Static site builder for GitHub Pages AND zero-install offline USB drive browser fallback."""
from __future__ import annotations

import datetime as dt
import json
import shutil
from pathlib import Path
from typing import Any

from . import (
    CATEGORY_TITLES,
    KIT_CAPACITY_BYTES,
    KIT_TEXT,
    PAGES_URL,
    REPO_SLUG,
    REPO_URL,
    TIERS,
    __version__,
    entry_bytes,
    human_bytes,
    kit_name,
    web_dir,
)
from .catalog import is_entry_downloadable, load_catalog, load_state, short_cadence
from .database import _norm_format, _norm_license, compute_relations, extract_entry_links, extract_entry_tags
from .gaps import evaluate_gaps
from .lan_setup import network_schema_snapshot
from .metrics import compute_metrics, load_history, load_metrics, update_history
from .skills import list_model_profiles
from .torrents import load_top_torrents


def build_static_site(
    *,
    out_dir: Path,
    catalog_file: Path,
    status_file: Path | None = None,
    history_file: Path | None = None,
    metrics_file: Path | None = None,
    local_vault_dir: Path | None = None,
    is_drive_bundle: bool = False,
) -> dict[str, Any]:
    """Generate standalone HTML/CSS/JS + embedded `vault-data.js` (works on GitHub Pages AND file://)."""
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    data_dir = out_dir / "data"
    data_dir.mkdir(parents=True, exist_ok=True)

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
    local_state = load_state(local_vault_dir) if (local_vault_dir and local_vault_dir.exists()) else {}

    rels = compute_relations(entries)
    rel_map: dict[str, list[dict[str, Any]]] = {}
    name_map = {e["id"]: e["name"] for e in entries}
    for src, dst, rtype, weight, reason in rels:
        rel_map.setdefault(src, []).append({
            "target_id": dst,
            "target_name": name_map.get(dst, dst),
            "relation_type": rtype,
            "reason": reason,
        })

    items: list[dict[str, Any]] = []
    for e in entries:
        eid = e["id"]
        r = row_map.get(eid, {})
        em = em_map.get(eid, {})
        eb = entry_bytes(e)
        use_row_size = bool(r.get("size")) and eid != "protomaps-region-extract"
        eff_b = int(e["size_bytes"]) if e.get("size_bytes") else (int(r["size"]) if use_row_size else (int(eb) if eb else None))
        links = extract_entry_links(e, r)
        tags = extract_entry_tags(e)
        local_list = []
        if eid in local_state:
            lrec = local_state[eid]
            local_list.append({
                "rel_path": lrec.get("file"),
                "version": lrec.get("version"),
                "verify_status": lrec.get("verify"),
                "exists_on_disk": 1 if (local_vault_dir and (local_vault_dir / str(lrec.get("file") or "")).exists()) else 0,
            })
        items.append({
            "id": eid,
            "name": e["name"],
            "category": e["category"],
            "category_title": CATEGORY_TITLES.get(e["category"], e["category"]),
            "publisher": e.get("publisher") or "",
            "format": e.get("format") or "",
            "format_norm": _norm_format(e.get("format")),
            "url": e.get("url") or "",
            "latest_url": r.get("url") or e.get("url") or "",
            "snapshot_seen": str(e.get("snapshot_seen") or ""),
            "latest_snapshot": str(r.get("latest") or e.get("snapshot_seen") or ""),
            "latest_date": r.get("date") or em.get("latest_date") or "",
            "size_gb": e.get("size_gb"),
            "size_bytes": e.get("size_bytes"),
            "effective_bytes": eff_b,
            "size_human": human_bytes(eff_b),
            "cadence": e.get("cadence") or "",
            "cadence_bucket": em.get("cadence_bucket") or short_cadence(e.get("cadence")),
            "avg_update_days": em.get("avg_update_days"),
            "median_update_days": em.get("median_update_days"),
            "update_interval_source": em.get("source") or "unknown",
            "observed_snapshots": em.get("observed_snapshots", 0),
            "observed_intervals": em.get("observed_intervals", 0),
            "intervals_days": em.get("intervals_days", []),
            "snapshot_dates": em.get("snapshot_dates", []),
            "next_expected_date": em.get("next_expected_date"),
            "cycle_pct": em.get("cycle_pct"),
            "avg_label": em.get("avg_label") or short_cadence(e.get("cadence")),
            "refresh": e.get("refresh") or "",
            "checksum_desc": e.get("checksum") or "",
            "license": e.get("license") or "",
            "license_family": _norm_license(e.get("license")),
            "verified_on": str(e.get("verified_on") or ""),
            "status": r.get("status") or ("manual" if (e.get("check") or {}).get("type") == "none" else "unknown"),
            "age_days": em.get("age_days") if em.get("age_days") is not None else r.get("age_days"),
            "flag": r.get("flag") or "",
            "notes": e.get("notes") or "",
            "size_note": e.get("size_note") or "",
            "check_type": (e.get("check") or {}).get("type", "none"),
            "is_downloadable": is_entry_downloadable(e),
            "tiers": sorted(set(e.get("tiers") or [])),
            "tags": tags,
            "links": links,
            "relations": rel_map.get(eid, [])[:8],
            "history": [
                {"version": ev.get("version"), "observed_date": ev.get("date"), "size_bytes": ev.get("size")}
                for ev in hist.get(eid, [])[-12:]
            ],
            "local": local_list,
        })

    kits_info = []
    for t in TIERS:
        k_items = [it for it in items if t in it["tiers"]]
        tot_b = sum(it.get("effective_bytes") or 0 for it in k_items)
        title, blurb = KIT_TEXT[t]
        kits_info.append({
            "tier": t,
            "label": kit_name(t),
            "title": title,
            "blurb": blurb,
            "count": len(k_items),
            "total_bytes": tot_b,
            "total_human": human_bytes(tot_b),
            "capacity_bytes": KIT_CAPACITY_BYTES.get(t, t * 1_000_000_000),
            "ids": [it["id"] for it in k_items],
        })

    gaps_data = evaluate_gaps(
        root=catalog_file.parent,
        catalog_file=catalog_file,
        vault_dir=local_vault_dir,
    )
    torrents_data = load_top_torrents(catalog_file.parent)
    network_data = network_schema_snapshot(catalog_file.parent)

    bundle = {
        "version": __version__,
        "generated_at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
        "checked_at": status_data.get("checked_at") or "",
        "repo_slug": REPO_SLUG,
        "repo_url": REPO_URL,
        "pages_url": PAGES_URL,
        "releases_url": f"{REPO_URL}/releases/latest",
        "is_drive_bundle": is_drive_bundle,
        "categories": CATEGORY_TITLES,
        "kits": kits_info,
        "ai_profiles": list_model_profiles(entries, vault_dir=local_vault_dir),
        "metrics_summary": metrics.get("summary", {}),
        "metrics_categories": metrics.get("categories", {}),
        "gaps": gaps_data,
        "torrents": torrents_data,
        "network": network_data,
        "items": items,
    }

    # Write JSON endpoints for API-like consumption on GitHub Pages
    (data_dir / "catalog.json").write_text(json.dumps(bundle, separators=(",", ":"), ensure_ascii=False), encoding="utf-8")
    (data_dir / "metrics.json").write_text(json.dumps(metrics, indent=1, ensure_ascii=False), encoding="utf-8")
    (data_dir / "gaps.json").write_text(json.dumps(gaps_data, indent=1, ensure_ascii=False), encoding="utf-8")
    (data_dir / "torrents.json").write_text(json.dumps(torrents_data, indent=1, ensure_ascii=False), encoding="utf-8")
    (data_dir / "network.json").write_text(json.dumps(network_data, indent=1, ensure_ascii=False), encoding="utf-8")

    # Publish key markdown guides into site/docs/ for direct GitHub Pages reading
    lan_doc_src = catalog_file.parent / "docs" / "lan-sharing.md"
    if lan_doc_src.is_file():
        (out_dir / "docs").mkdir(parents=True, exist_ok=True)
        shutil.copy2(lan_doc_src, out_dir / "docs" / "lan-sharing.md")

    # Write JS global bundle so file:// works seamlessly without CORS errors in every major browser
    js_payload = "window.OKV_STATIC_DATA = " + json.dumps(bundle, separators=(",", ":"), ensure_ascii=False).replace("</", "<\\/") + ";\n"
    (out_dir / "vault-data.js").write_text(js_payload, encoding="utf-8")

    # Copy dual-mode web UI assets
    src_web = web_dir()
    for fname in ("index.html", "styles.css", "app.js"):
        src_f = src_web / fname
        if src_f.exists():
            shutil.copy2(src_f, out_dir / fname)

    if not is_drive_bundle:
        (out_dir / ".nojekyll").write_text("", encoding="utf-8")
        # Clean 404 page redirecting back to index for SPA hash routes
        (out_dir / "404.html").write_text(
            '<!doctype html><meta charset="utf-8"><meta http-equiv="refresh" content="0;url=./index.html">'
            '<title>Offline Knowledge Vault</title><p>Redirecting to <a href="./index.html">Offline Knowledge Vault</a>...</p>',
            encoding="utf-8",
        )

    return {
        "out_dir": str(out_dir),
        "items": len(items),
        "vault_data_js_bytes": (out_dir / "vault-data.js").stat().st_size,
        "is_drive_bundle": is_drive_bundle,
    }
