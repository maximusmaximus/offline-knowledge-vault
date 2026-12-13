"""Persistent snapshot history & average update interval (cadence velocity) calculator.

Honors the vault principle of never inventing observed numbers:
- When 2+ distinct snapshot dates exist (from Kiwix directory listings, GitHub releases,
  Protomaps builds, Organic Maps mirror dirs, catalog `previous_snapshots_seen`, or
  accumulated CI runs in `status/history.json`), we report `source: "observed"` with exact
  mean, median, min, and max interval in days.
- When only 1 snapshot date is known, we report `source: "stated"` with the publisher's
  stated nominal interval (or `source: "frozen"` for discontinued datasets).
"""
from __future__ import annotations

import datetime as dt
import json
import os
import re
import statistics
from pathlib import Path
from typing import Any

from . import CATEGORY_TITLES
from .catalog import short_cadence

STATED_CADENCE_DAYS: dict[str, float | None] = {
    "Daily": 1.0,
    "Continuous": 1.0,
    "Weekly": 7.0,
    "Biweekly": 14.0,
    "Monthly": 30.4,
    "56-day": 56.0,
    "Quarterly": 91.25,
    "Periodic": 120.0,
    "Irregular": None,
    "Static": None,
    "FROZEN": None,
}


def parse_snapshot_date(label: str | None) -> dt.date | None:
    """Convert common snapshot labels (`YYYY-MM-DD`, `YYYY-MM`, `YYYY-MMa`, `YYMMDD`, `YYYYMMDD`) to a date."""
    if not label:
        return None
    s = str(label).strip()
    # Full ISO date YYYY-MM-DD
    m = re.search(r"(\d{4})-(\d{2})-(\d{2})", s)
    if m:
        try:
            return dt.date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        except ValueError:
            pass
    # Compact YYYYMMDD
    m8 = re.search(r"\b(20\d{2})(\d{2})(\d{2})\b", s)
    if m8:
        try:
            return dt.date(int(m8.group(1)), int(m8.group(2)), int(m8.group(3)))
        except ValueError:
            pass
    # Dotted YYYY.MM.DD (Organic Maps, CoMaps)
    md = re.search(r"(20\d{2})\.(\d{2})\.(\d{2})", s)
    if md:
        try:
            return dt.date(int(md.group(1)), int(md.group(2)), int(md.group(3)))
        except ValueError:
            pass
    # Compact YYMMDD (planet-261130, map data 261206)
    m6 = re.search(r"(?:^|[^0-9])(\d{2})(\d{2})(\d{2})(?:[^0-9]|$)", s)
    if m6:
        yy, mo, da = int(m6.group(1)), int(m6.group(2)), int(m6.group(3))
        if 15 <= yy <= 40 and 1 <= mo <= 12 and 1 <= da <= 31:
            try:
                return dt.date(2000 + yy, mo, da)
            except ValueError:
                pass
    # Kiwix YYYY-MM or YYYY-MMa (mid-month 15th; letter suffix offsets by 10 days for sub-monthly rebuilds)
    mm = re.fullmatch(r"(\d{4})-(\d{2})([a-z])?", s)
    if mm:
        y, mo, suf = int(mm.group(1)), int(mm.group(2)), mm.group(3)
        day = 15 if not suf else min(28, 15 + (ord(suf) - ord("a") + 1) * 5)
        try:
            return dt.date(y, mo, day)
        except ValueError:
            pass
    return None


def load_history(path: Path) -> dict[str, list[dict]]:
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, dict) and "entries" in data:
            return data["entries"]
        if isinstance(data, dict):
            return data
    except Exception:
        pass
    return {}


def save_history(path: Path, hist: dict[str, list[dict]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "schema_version": 1,
        "updated_at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
        "entries": {k: sorted(v, key=lambda x: (x.get("date") or "", x.get("version") or "")) for k, v in sorted(hist.items())},
    }
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(payload, indent=1), encoding="utf-8")
    os.replace(tmp, path)


def _merge_event(bucket: list[dict], version: str, date_str: str | None, size: int | None, source: str) -> None:
    if not version:
        return
    ver_s = str(version).strip()
    inferred_date = date_str[:10] if (date_str and len(date_str) >= 10) else None
    if not inferred_date:
        pd = parse_snapshot_date(ver_s)
        inferred_date = pd.isoformat() if pd else None
    for existing in bucket:
        if existing.get("version") == ver_s:
            # Upgrade approximate date with exact publisher mtime when available
            if source in ("live", "history_exact") and inferred_date:
                existing["date"] = inferred_date
                existing["exact_date"] = True
            if size and not existing.get("size"):
                existing["size"] = int(size)
            return
    bucket.append({
        "version": ver_s,
        "date": inferred_date,
        "exact_date": source in ("live", "history_exact") and bool(date_str),
        "size": int(size) if size else None,
        "source": source,
    })


def update_history(
    hist: dict[str, list[dict]],
    entries: list[dict],
    status_rows: list[dict] | None = None,
) -> dict[str, list[dict]]:
    """Merge catalog previous snapshots + live check history into persistent history store."""
    out: dict[str, list[dict]] = {k: list(v) for k, v in hist.items()}
    row_map = {r["id"]: r for r in (status_rows or [])}

    for e in entries:
        eid = e["id"]
        bucket = out.setdefault(eid, [])
        cad_b = short_cadence(e.get("cadence"))
        is_fast = cad_b in ("Daily", "Continuous")

        for prev in (e.get("previous_snapshots_seen") or []):
            _merge_event(bucket, str(prev), None, None, "catalog_prev")

        r = row_map.get(eid)
        live_added = False
        if r and r.get("status") == "ok":
            for hd in (r.get("history_dates") or []):
                _merge_event(bucket, str(hd.get("version", "")), hd.get("date"), hd.get("size"), "history_exact")
            for h in (r.get("history") or []):
                _merge_event(bucket, str(h), None, None, "history_label")
            if r.get("latest"):
                _merge_event(bucket, str(r["latest"]), r.get("date"), r.get("size"), "live")
                live_added = True

        # Add catalog `snapshot_seen` only when no live snapshot covers the same release window
        # (prevents 1-3 day timezone/build-finish offsets on a single static/monthly release
        # from fabricating a fake 1-day update interval).
        if e.get("snapshot_seen"):
            seen_str = str(e["snapshot_seen"])
            seen_d = parse_snapshot_date(seen_str)
            skip_dup = False
            if live_added and r and r.get("latest"):
                lat_s = str(r["latest"])
                lat_d = parse_snapshot_date(r.get("date") or lat_s)
                if lat_s == seen_str or (len(lat_s) >= 4 and lat_s in seen_str):
                    skip_dup = True
                elif not is_fast and seen_d and lat_d and abs((lat_d - seen_d).days) <= 4:
                    skip_dup = True
            if not skip_dup:
                _merge_event(bucket, seen_str, None, e.get("size_bytes"), "catalog_seen")

        # Keep sorted, capped to most recent 60 snapshots per repo
        bucket.sort(key=lambda x: (x.get("date") or "9999-99-99", x.get("version") or ""))
        out[eid] = bucket[-60:]
    return out


def format_interval_label(days: float | None, source: str, n_intervals: int = 0) -> str:
    if source == "frozen":
        return "Frozen"
    if days is None:
        return "Irregular"
    if days < 1.5:
        base = "1 d"
    elif days < 60:
        base = f"{days:.0f} d" if days >= 10 else f"{days:.1f} d"
    else:
        base = f"{days:.0f} d (~{days / 30.4:.1f} mo)"
    if source == "observed":
        return f"{base} (obs, {n_intervals})"
    return f"~{base} (est)"


def compute_metrics(
    entries: list[dict],
    status_rows: list[dict] | None = None,
    hist: dict[str, list[dict]] | None = None,
    *,
    as_of: dt.date | None = None,
) -> dict[str, Any]:
    """Compute per-entry, per-category, and fleet-wide update velocity & cadence metrics."""
    now = as_of or dt.datetime.now(dt.timezone.utc).date()
    row_map = {r["id"]: r for r in (status_rows or [])}
    hist_map = hist or {}

    per_entry: dict[str, dict[str, Any]] = {}
    cat_buckets: dict[str, list[dict]] = {}
    all_observed_avgs: list[float] = []
    all_ages: list[int] = []
    cadence_dist: dict[str, int] = {}

    for e in entries:
        eid = e["id"]
        r = row_map.get(eid, {})
        bucket_name = short_cadence(e.get("cadence"))
        cadence_dist[bucket_name] = cadence_dist.get(bucket_name, 0) + 1
        stated_days = STATED_CADENCE_DAYS.get(bucket_name)

        events = hist_map.get(eid, [])
        # Collect unique snapshot dates (deduplicating same-day labels)
        parsed_dates: list[dt.date] = []
        seen_d: set[dt.date] = set()
        for ev in events:
            ds = ev.get("date")
            d: dt.date | None = None
            if ds:
                try:
                    d = dt.date.fromisoformat(str(ds)[:10])
                except ValueError:
                    d = parse_snapshot_date(ds)
            if not d:
                d = parse_snapshot_date(ev.get("version"))
            if d and d not in seen_d and d <= now + dt.timedelta(days=2):
                seen_d.add(d)
                parsed_dates.append(d)
        parsed_dates.sort()

        intervals = [
            (parsed_dates[i] - parsed_dates[i - 1]).days
            for i in range(1, len(parsed_dates))
            if (parsed_dates[i] - parsed_dates[i - 1]).days > 0
        ]

        if bucket_name == "FROZEN":
            source = "frozen"
            avg_days: float | None = None
            median_days: float | None = None
            min_days: int | None = None
            max_days: int | None = None
        elif intervals:
            source = "observed"
            avg_days = round(sum(intervals) / len(intervals), 1)
            median_days = round(float(statistics.median(intervals)), 1)
            min_days = min(intervals)
            max_days = max(intervals)
            all_observed_avgs.append(avg_days)
        else:
            source = "stated" if stated_days is not None else "unknown"
            avg_days = stated_days
            median_days = stated_days
            min_days = None
            max_days = None

        latest_date_str = r.get("date") or (parsed_dates[-1].isoformat() if parsed_dates else None)
        age_days = r.get("age_days")
        if age_days is None and latest_date_str:
            try:
                age_days = (now - dt.date.fromisoformat(str(latest_date_str)[:10])).days
            except ValueError:
                age_days = None
        if age_days is not None and age_days >= 0:
            all_ages.append(int(age_days))

        next_expected = None
        cycle_pct = None
        if avg_days and avg_days > 0 and latest_date_str and source != "frozen":
            try:
                ld = dt.date.fromisoformat(str(latest_date_str)[:10])
                next_expected = (ld + dt.timedelta(days=round(avg_days))).isoformat()
                if age_days is not None:
                    cycle_pct = round(max(0.0, (age_days / avg_days) * 100.0), 1)
            except ValueError:
                pass

        info = {
            "id": eid,
            "category": e["category"],
            "cadence_bucket": bucket_name,
            "source": source,
            "avg_update_days": avg_days,
            "median_update_days": median_days,
            "min_interval_days": min_days,
            "max_interval_days": max_days,
            "expected_interval_days": stated_days,
            "observed_snapshots": len(parsed_dates),
            "observed_intervals": len(intervals),
            "intervals_days": intervals[-15:],
            "snapshot_dates": [d.isoformat() for d in parsed_dates[-15:]],
            "latest_date": latest_date_str,
            "age_days": age_days,
            "next_expected_date": next_expected,
            "cycle_pct": cycle_pct,
            "avg_label": format_interval_label(avg_days, source, len(intervals)),
        }
        per_entry[eid] = info
        cat_buckets.setdefault(e["category"], []).append(info)

    cat_summary: dict[str, dict[str, Any]] = {}
    ordered_cats = [c for c in CATEGORY_TITLES if c in cat_buckets] + sorted(set(cat_buckets) - set(CATEGORY_TITLES))
    for cid in ordered_cats:
        items = cat_buckets[cid]
        obs = [x["avg_update_days"] for x in items if x["source"] == "observed" and x["avg_update_days"] is not None]
        est = [x["avg_update_days"] for x in items if x["avg_update_days"] is not None]
        ages = [x["age_days"] for x in items if x["age_days"] is not None and x["age_days"] >= 0]
        cat_summary[cid] = {
            "title": CATEGORY_TITLES.get(cid, cid),
            "total": len(items),
            "observed_count": len(obs),
            "observed_avg_days": round(sum(obs) / len(obs), 1) if obs else None,
            "observed_median_days": round(float(statistics.median(obs)), 1) if obs else None,
            "combined_avg_days": round(sum(est) / len(est), 1) if est else None,
            "avg_age_days": round(sum(ages) / len(ages), 1) if ages else None,
        }

    fastest = sorted(
        [v for v in per_entry.values() if v["source"] == "observed" and v["avg_update_days"] is not None],
        key=lambda x: x["avg_update_days"],
    )[:10]
    due_soon = sorted(
        [v for v in per_entry.values() if v.get("cycle_pct") is not None and v["source"] != "frozen"],
        key=lambda x: -x["cycle_pct"],
    )[:12]

    summary = {
        "generated_at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
        "total_entries": len(entries),
        "live_ok": sum(1 for r in (status_rows or []) if r.get("status") == "ok"),
        "live_error": sum(1 for r in (status_rows or []) if r.get("status") == "error"),
        "live_manual": sum(1 for r in (status_rows or []) if r.get("status") == "manual"),
        "observed_count": len(all_observed_avgs),
        "observed_avg_days": round(sum(all_observed_avgs) / len(all_observed_avgs), 1) if all_observed_avgs else None,
        "observed_median_days": round(float(statistics.median(all_observed_avgs)), 1) if all_observed_avgs else None,
        "avg_age_days": round(sum(all_ages) / len(all_ages), 1) if all_ages else None,
        "cadence_distribution": cadence_dist,
        "fastest_observed": [{"id": x["id"], "avg_update_days": x["avg_update_days"], "intervals": x["observed_intervals"]} for x in fastest],
        "due_soon": [{"id": x["id"], "cycle_pct": x["cycle_pct"], "age_days": x["age_days"], "avg_update_days": x["avg_update_days"], "next_expected_date": x["next_expected_date"]} for x in due_soon],
    }

    return {"summary": summary, "categories": cat_summary, "entries": per_entry}


def save_metrics(path: Path, metrics: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(metrics, indent=1), encoding="utf-8")
    os.replace(tmp, path)


def load_metrics(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {}
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return {}
