"""Living Workflow Gaps & Roadmap Tracker (`gaps.yaml`) for OKV, CLI, HTTP API, Agents & GitHub Pages."""
from __future__ import annotations

import datetime as dt
import re
from pathlib import Path
from typing import Any

import yaml

from . import find_root
from .catalog import load_catalog, load_state

GAPS_FILENAME = "gaps.yaml"
VALID_STATUSES = ("open", "in_progress", "filled")
VALID_PRIORITIES = ("high", "medium", "low")
VALID_CATEGORIES = ("knowledge", "media", "tools", "ai-vector", "workflow", "hardware")


def default_gaps_path(root: Path | None = None) -> Path:
    return (Path(root) if root else find_root()) / GAPS_FILENAME


def load_gaps_doc(gaps_file: Path | None = None) -> dict[str, Any]:
    path = Path(gaps_file) if gaps_file else default_gaps_path()
    if not path.exists():
        return {"schema_version": 1, "updated_at": "", "gaps": []}
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    if not isinstance(data, dict):
        return {"schema_version": 1, "updated_at": "", "gaps": []}
    gaps = data.get("gaps") or []
    return {
        "schema_version": int(data.get("schema_version") or 1),
        "updated_at": str(data.get("updated_at") or ""),
        "gaps": [g for g in gaps if isinstance(g, dict) and g.get("id")],
    }


def save_gaps_doc(doc: dict[str, Any], gaps_file: Path | None = None) -> Path:
    path = Path(gaps_file) if gaps_file else default_gaps_path()
    out = {
        "schema_version": int(doc.get("schema_version") or 1),
        "updated_at": dt.date.today().isoformat(),
        "gaps": list(doc.get("gaps") or []),
    }
    text = (
        "# Living Workflow Gaps & Roadmap Tracker for Offline Knowledge Vault (OKV)\n"
        "# Edit this file directly, via `okv gaps add|set`, via `/api/gaps/update`, or via an AI agent.\n"
        "# Every push to `main` automatically publishes this tracker to GitHub Pages (`site/data/gaps.json`).\n\n"
        + yaml.safe_dump(out, sort_keys=False, allow_unicode=True, width=110)
    )
    path.write_text(text, encoding="utf-8", newline="\n")
    return path


def evaluate_gaps(
    *,
    root: Path | None = None,
    gaps_file: Path | None = None,
    catalog_file: Path | None = None,
    vault_dir: Path | None = None,
    status_filter: str | None = None,
    category_filter: str | None = None,
) -> dict[str, Any]:
    """Return all workflow gaps enriched with live catalog coverage & local vault presence."""
    base_root = Path(root) if root else find_root()
    gpath = Path(gaps_file) if gaps_file else (base_root / GAPS_FILENAME)
    cpath = Path(catalog_file) if catalog_file else (base_root / "catalog.yaml")
    doc = load_gaps_doc(gpath)

    cat_ids: set[str] = set()
    if cpath.exists():
        try:
            cat_ids = {str(e.get("id") or "") for e in load_catalog(cpath)}
        except Exception:
            pass

    local_state_ids: set[str] = set()
    vp = Path(vault_dir).expanduser().resolve() if vault_dir and Path(vault_dir).exists() else None
    if vp:
        try:
            local_state_ids = set(load_state(vp).keys())
        except Exception:
            pass
        # Also detect synced bulk/media/3d folders that have non-empty state files
        for sf_name in (".okv-bulk-state.json", ".okv-media-state.json", ".okv-3d-state.json", ".okv-resilience-state.json"):
            for sf in vp.glob(f"*/*/{sf_name}"):
                if sf.stat().st_size > 10:
                    local_state_ids.add(sf.parent.name)
                    local_state_ids.add(f"ia-{sf.parent.name}")

    counts = {"open": 0, "in_progress": 0, "filled": 0, "total": 0}
    by_category: dict[str, int] = {}
    enriched: list[dict[str, Any]] = []

    for raw in doc["gaps"]:
        st = str(raw.get("status") or "open").lower()
        if st not in VALID_STATUSES:
            st = "open"
        cat = str(raw.get("category") or "workflow").lower()
        prio = str(raw.get("priority") or "medium").lower()
        counts[st] += 1
        counts["total"] += 1
        by_category[cat] = by_category.get(cat, 0) + 1

        if status_filter and st != status_filter.lower():
            continue
        if category_filter and cat != category_filter.lower():
            continue

        cids = [str(x) for x in (raw.get("catalog_ids") or []) if x]
        in_cat = [cid for cid in cids if cid in cat_ids]
        on_drive = [cid for cid in cids if (cid in local_state_ids or cid.removeprefix("ia-") in local_state_ids)]

        enriched.append({
            "id": str(raw["id"]),
            "title": str(raw.get("title") or raw["id"]),
            "category": cat,
            "status": st,
            "priority": prio,
            "summary": str(raw.get("summary") or ""),
            "workflow_impact": str(raw.get("workflow_impact") or ""),
            "how_to_fill": str(raw.get("how_to_fill") or ""),
            "catalog_ids": cids,
            "catalog_present_count": len(in_cat),
            "on_drive_count": len(on_drive),
            "updated_at": str(raw.get("updated_at") or doc.get("updated_at") or ""),
        })

    # Sort open/high first, then in_progress, then filled
    status_order = {"open": 0, "in_progress": 1, "filled": 2}
    prio_order = {"high": 0, "medium": 1, "low": 2}
    enriched.sort(key=lambda g: (status_order.get(g["status"], 9), prio_order.get(g["priority"], 9), g["id"]))

    pct = round(100.0 * counts["filled"] / counts["total"], 1) if counts["total"] else 0.0
    return {
        "ok": True,
        "gaps_file": str(gpath),
        "updated_at": doc.get("updated_at") or dt.date.today().isoformat(),
        "counts": {**counts, "completion_pct": pct},
        "by_category": by_category,
        "gaps": enriched,
    }


def upsert_gap(
    *,
    gap_id: str | None = None,
    title: str | None = None,
    category: str | None = None,
    status: str | None = None,
    priority: str | None = None,
    summary: str | None = None,
    workflow_impact: str | None = None,
    how_to_fill: str | None = None,
    catalog_ids: list[str] | None = None,
    root: Path | None = None,
    gaps_file: Path | None = None,
) -> dict[str, Any]:
    """Add a new workflow gap or update an existing gap in `gaps.yaml`."""
    gpath = Path(gaps_file) if gaps_file else default_gaps_path(root)
    doc = load_gaps_doc(gpath)
    gaps = list(doc["gaps"])

    gid = (gap_id or "").strip()
    if not gid:
        if not title:
            return {"ok": False, "error": "Either gap_id or title is required."}
        slug = re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")[:48]
        gid = f"gap-{slug}" if not slug.startswith("gap-") else slug

    existing = next((g for g in gaps if str(g.get("id")) == gid), None)
    today = dt.date.today().isoformat()

    if existing is None:
        if not title:
            return {"ok": False, "error": f"Gap '{gid}' does not exist yet; provide a title to create it."}
        st = (status or "open").lower()
        if st not in VALID_STATUSES:
            return {"ok": False, "error": f"Invalid status '{st}'. Choose from {VALID_STATUSES}."}
        cat = (category or "workflow").lower()
        if cat not in VALID_CATEGORIES:
            cat = "workflow"
        prio = (priority or "medium").lower()
        if prio not in VALID_PRIORITIES:
            prio = "medium"
        rec = {
            "id": gid,
            "title": title.strip(),
            "category": cat,
            "status": st,
            "priority": prio,
            "summary": (summary or "").strip(),
            "workflow_impact": (workflow_impact or "").strip(),
            "how_to_fill": (how_to_fill or "").strip(),
            "catalog_ids": list(catalog_ids or []),
            "updated_at": today,
        }
        gaps.insert(0, rec)
        action = "created"
    else:
        if title is not None:
            existing["title"] = title.strip()
        if category is not None and category.lower() in VALID_CATEGORIES:
            existing["category"] = category.lower()
        if status is not None:
            st = status.lower()
            if st not in VALID_STATUSES:
                return {"ok": False, "error": f"Invalid status '{st}'. Choose from {VALID_STATUSES}."}
            existing["status"] = st
        if priority is not None and priority.lower() in VALID_PRIORITIES:
            existing["priority"] = priority.lower()
        if summary is not None:
            existing["summary"] = summary.strip()
        if workflow_impact is not None:
            existing["workflow_impact"] = workflow_impact.strip()
        if how_to_fill is not None:
            existing["how_to_fill"] = how_to_fill.strip()
        if catalog_ids is not None:
            existing["catalog_ids"] = list(catalog_ids)
        existing["updated_at"] = today
        rec = existing
        action = "updated"

    doc["gaps"] = gaps
    save_gaps_doc(doc, gpath)
    return {"ok": True, "action": action, "gap": rec, "gaps_file": str(gpath)}
