"""Unified cross-platform CLI for Offline Knowledge Vault (Windows & Linux).

Preserves 100% compatibility with original `scripts/okv.py` subcommands and adds:
  serve, wizard, db, search, links, export, drives, watch, stage, ai,
  sync-catalog, build-site, autostart, validate.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import shutil
import subprocess
import sys
import time
import urllib.parse
from pathlib import Path

from . import (
    DEFAULT_DB_NAME,
    KIT_ALIASES,
    KIT_CAPACITY_BYTES,
    TIERS,
    __version__,
    entry_bytes,
    find_root,
    human_bytes,
    kit_name,
)
from .ai_harness import AIHarness, recommend_model_for_bytes
from .skills import list_model_profiles, route_skills
from .catalog import (
    check_entries,
    fetch_remote_metadata,
    is_entry_downloadable,
    load_catalog,
    load_catalog_doc,
    load_state,
    resolve_entry,
    save_catalog_doc,
    save_state,
    select_entries,
    sync_catalog_from_rows,
    validate_catalog,
    write_catalog_md,
    write_kits_md,
    write_status_md,
)
from .database import VaultDatabase, build_database, direct_search
from .downloader import (
    CROSS_PLATFORM_RUNTIME_IDS,
    TransferManager,
    cleanup_orphaned_files,
    extract_runtime_archive,
    fetch_external,
    file_hash,
    have_cmd,
    prune_entry_stale_parts,
    published_checksum,
    safe_download_filename,
    stage_portable_bundle,
    stream_download_resumable,
)
from .drives import (
    DriveWatcher,
    check_fit,
    compute_vault_updates,
    generate_autostart_files,
    list_drives,
    path_disk_info,
    plan_drive_sync,
    register_known_vault,
    send_os_notification,
)
from .exporters import (
    export_aria2,
    export_csv,
    export_json,
    export_links_txt,
    export_markdown,
    export_pdf,
    export_png,
    export_svg,
)
from .metrics import compute_metrics, load_history, load_metrics, save_history, save_metrics, update_history
from .agent_registry import (
    list_agent_templates,
    list_modular_skills,
    list_subagents,
    provision_agent_workspace,
    run_specialized_agent,
    spawn_specialized_agent,
    stop_subagent,
    toggle_modular_skill,
)
from .hermes import hermes_status, run_hermes_agent_task, search_field_manuals, setup_hermes_agent
from .mcp_server import run_mcp_stdio
from .image_search import (
    discover_image_gen_stack,
    generate_offline_image,
    index_vault_images,
    search_offline_images,
    select_best_image_model,
)
from .pirateface import get_pirateface_models
from .android_tools import inspect_android_vault, install_apks_via_adb
from .onboarding import (
    inspect_dependencies,
    install_selected_dependencies,
    launch_onboarding_session,
    load_last_diagnostics,
    recommend_agent_setup,
)
from .server import KiwixManager, detect_browsers, serve_forever
from .site_builder import build_static_site


def kit_arg(v: str) -> int:
    key = str(v).lower()
    if key not in KIT_ALIASES:
        raise argparse.ArgumentTypeError(f"unknown kit '{v}' (use 2gb, 64, 256, 1tb, 4tb, 8tb)")
    return KIT_ALIASES[key]


def _paths(a: argparse.Namespace) -> dict[str, Path]:
    root = Path(getattr(a, "root", None) or find_root()).expanduser().resolve()
    return {
        "root": root,
        "catalog": root / "catalog.yaml",
        "status": root / "status" / "status.json",
        "history": root / "status" / "history.json",
        "metrics": root / "status" / "metrics.json",
        "db": Path(a.db).expanduser() if getattr(a, "db", None) else (root / DEFAULT_DB_NAME),
    }


def _select_or_exit(entries, a):
    try:
        return select_entries(entries, getattr(a, "id", None), getattr(a, "tier", None), getattr(a, "category", None))
    except ValueError as ex:
        sys.exit(str(ex))


def _query_items(a: argparse.Namespace, p: dict[str, Path]) -> dict:
    db = VaultDatabase(p["db"])
    use_direct = getattr(a, "direct", False) or not db.exists()
    q = getattr(a, "query", "") or ""
    tier = getattr(a, "tier", None)
    ids = None
    if getattr(a, "id", None):
        ids = [x.strip() for chunk in a.id for x in chunk.split(",") if x.strip()]
    if not use_direct:
        return db.search(
            q,
            category=getattr(a, "category", None),
            tier=tier,
            format_norm=getattr(a, "format_filter", None),
            license_family=getattr(a, "license", None),
            cadence=getattr(a, "cadence", None),
            tag=getattr(a, "tag", None),
            max_gb=getattr(a, "max_gb", None),
            downloadable_only=getattr(a, "downloadable", False),
            sort=getattr(a, "sort", "relevance"),
            limit=getattr(a, "limit", 500),
            include_links=True,
            include_relations=getattr(a, "relations", False),
            ids=ids,
        )
    return direct_search(
        p["catalog"],
        q,
        status_file=p["status"],
        metrics_file=p["metrics"],
        local_dir=Path(a.local) if getattr(a, "local", None) else None,
        category=getattr(a, "category", None),
        tier=tier,
        format_norm=getattr(a, "format_filter", None),
        license_family=getattr(a, "license", None),
        cadence=getattr(a, "cadence", None),
        tag=getattr(a, "tag", None),
        max_gb=getattr(a, "max_gb", None),
        downloadable_only=getattr(a, "downloadable", False),
        sort=getattr(a, "sort", "relevance"),
        limit=getattr(a, "limit", 500),
        ids=ids,
    )


# ----------------------------------------------------------------- subcommands

def cmd_list(a: argparse.Namespace) -> None:
    p = _paths(a)
    es = _select_or_exit(load_catalog(p["catalog"]), a)
    for e in es:
        if e.get("size_bytes") and (e.get("size_gb") or 0) < 0.5:
            size = f"{e['size_bytes']/1e6:.1f} MB"
        elif e.get("size_gb") is not None:
            size = f"{e['size_gb']:.2f} GB"
        else:
            size = "?"
        print(f"{e['id']:<38} {e['category']:<10} {size:>11}  {str(e.get('snapshot_seen'))[:28]:<28} {e['name']}")
    print(f"\n{len(es)} entries")


def cmd_plan(a: argparse.Namespace) -> None:
    p = _paths(a)
    es = _select_or_exit(load_catalog(p["catalog"]), a)
    total, total_b, unknown, bycat, bycat_b = 0.0, 0.0, [], {}, {}
    for e in es:
        s_ = e.get("size_gb")
        b = entry_bytes(e)
        if s_ is None and b is None:
            unknown.append(e["id"])
            continue
        if s_ is None and b is not None:
            s_ = b / 1024**3
        total += s_ or 0.0
        total_b += b or 0.0
        bycat[e["category"]] = bycat.get(e["category"], 0.0) + (s_ or 0.0)
        bycat_b[e["category"]] = bycat_b.get(e["category"], 0.0) + (b or 0.0)
    tier = a.tier
    label = f"{kit_name(tier)} kit" if tier else "selection"
    print(f"Disk plan for {label}: {len(es)} items")
    if tier in KIT_CAPACITY_BYTES:
        cap = KIT_CAPACITY_BYTES[tier]
        for c, sb in sorted(bycat_b.items(), key=lambda x: -x[1]):
            print(f"  {c:<12} {sb / 1e9:9.3f} GB  ({sb / 1e6:7.1f} MB)")
        print(f"  {'TOTAL':<12} {total_b / 1e9:9.3f} GB  ({int(total_b):,} bytes, decimal GB) = {total_b / 1024**3:.3f} GiB")
        free = cap - total_b
        print(f"  Capacity of a {kit_name(tier)} drive: {cap / 1e9:.3f} GB -> free after kit: {free / 1e6:.1f} MB ({100 * free / cap:.1f}%)")
        if a.disk_gb and total_b > a.disk_gb * 1e9:
            sys.exit(1)
        if a.verbose:
            for e in sorted(es, key=lambda x: -(entry_bytes(x) or 0)):
                b = entry_bytes(e)
                print(f"    {e['id']:<38} {b / 1e6 if b else 0:9.1f} MB")
        return
    for c, s_ in sorted(bycat.items(), key=lambda x: -x[1]):
        print(f"  {c:<12} {s_:9.1f} GB")
    print(f"  {'TOTAL':<12} {total:9.1f} GB  (catalog GiB-style sizes; real bytes ~7% higher)")
    headroom = total * 1.10
    print(f"  Recommended free space incl. 10% headroom: {headroom:.1f} GB")
    if unknown:
        print(f"  Size unknown / app-managed: {', '.join(unknown)}")
    if a.disk_gb:
        ok = headroom <= a.disk_gb
        print(f"  Fits on {a.disk_gb} GB disk: {'YES' if ok else 'NO'}")
        if not ok:
            sys.exit(1)
    if a.verbose:
        for e in es:
            print(f"    {e['id']:<38} {e.get('size_gb') or '?':>9}")


def cmd_validate(a: argparse.Namespace) -> None:
    p = _paths(a)
    entries = load_catalog(p["catalog"])
    errs = validate_catalog(entries)
    if errs:
        for e in errs:
            print(f"ERROR: {e}", file=sys.stderr)
        sys.exit(1)
    print(f"OK: {p['catalog']} validated ({len(entries)} entries, 0 errors)")


def cmd_check(a: argparse.Namespace) -> None:
    p = _paths(a)
    entries = _select_or_exit(load_catalog(p["catalog"]), a)
    local_dir = Path(a.local).expanduser() if a.local else None
    rows = check_entries(entries, local_dir=local_dir, workers=a.workers)
    for r in rows:
        if r["status"] == "ok":
            print(f"{r['id']:<38} {str(r['latest'])[:30]:<30} {str(r.get('date')):<10} {human_bytes(r.get('size')):>9}  {r['flag']}")
        elif r["status"] == "error":
            print(f"{r['id']:<38} ERROR {r['error']}")
        elif a.verbose:
            print(f"{r['id']:<38} (manual check - see catalog)")
    ok = sum(r["status"] == "ok" for r in rows)
    err = sum(r["status"] == "error" for r in rows)
    print(f"\nresolved {ok}, errors {err}, manual {len(rows) - ok - err}")

    metrics = None
    if a.history or a.metrics or a.status_md:
        hpath = Path(a.history) if a.history else p["history"]
        hist = update_history(load_history(hpath), load_catalog(p["catalog"]), rows)
        if a.history:
            save_history(hpath, hist)
        metrics = compute_metrics(load_catalog(p["catalog"]), rows, hist)
        if a.metrics:
            save_metrics(Path(a.metrics), metrics)
    if a.json:
        Path(a.json).parent.mkdir(parents=True, exist_ok=True)
        Path(a.json).write_text(
            json.dumps({"checked_at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"), "rows": rows}, indent=1),
            encoding="utf-8",
        )
    if a.status_md:
        write_status_md(Path(a.status_md), rows, metrics)
        print(f"wrote {a.status_md}")
    if a.fail_on_error and err:
        sys.exit(2)


def cmd_sync_catalog(a: argparse.Namespace) -> None:
    """Check publishers live (or from existing status.json) and auto-update catalog.yaml to latest verified versions."""
    p = _paths(a)
    doc = load_catalog_doc(p["catalog"])
    entries = doc["entries"]
    if a.from_status:
        rows = json.loads(Path(a.from_status).read_text(encoding="utf-8"))["rows"]
    else:
        rows = check_entries(entries, workers=a.workers)
    ok = sum(r["status"] == "ok" for r in rows)
    err = sum(r["status"] == "error" for r in rows)

    new_doc, changes = sync_catalog_from_rows(doc, rows, dry_run=a.dry_run)
    print(f"Checked {len(rows)} entries ({ok} ok, {err} errors). Verified catalog updates: {len(changes)}")
    for ch in changes:
        print(f"  [update] {ch['id']:<34} {ch['old_snapshot']} -> {ch['new_snapshot']}  ({human_bytes(ch.get('size_bytes'))})")

    if not a.dry_run:
        if changes:
            errs = validate_catalog(new_doc["entries"])
            if errs:
                sys.exit(f"Refusing to save invalid catalog: {errs[0]}")
            save_catalog_doc(new_doc, p["catalog"])
            print(f"updated {p['catalog']}")
        hist = update_history(load_history(p["history"]), new_doc["entries"], rows)
        save_history(p["history"], hist)
        metrics = compute_metrics(new_doc["entries"], rows, hist)
        save_metrics(p["metrics"], metrics)
        if not a.from_status:
            p["status"].parent.mkdir(parents=True, exist_ok=True)
            p["status"].write_text(
                json.dumps({"checked_at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"), "rows": rows}, indent=1),
                encoding="utf-8",
            )
        write_status_md(p["root"] / "STATUS.md", rows, metrics)
        write_catalog_md(new_doc["entries"], p["root"] / "CATALOG.md", metrics)
        write_kits_md(new_doc["entries"], p["root"] / "KITS.md")
        print(f"regenerated STATUS.md, CATALOG.md, KITS.md, {p['history'].name}, {p['metrics'].name}")
        if a.build_site:
            res = build_static_site(
                out_dir=p["root"] / "site",
                catalog_file=p["catalog"],
                status_file=p["status"],
                history_file=p["history"],
                metrics_file=p["metrics"],
            )
            print(f"built static site: {res['out_dir']} ({res['items']} entries)")
        if a.summary_json:
            Path(a.summary_json).write_text(
                json.dumps({"updated_count": len(changes), "changes": changes, "ok": ok, "errors": err, "metrics_summary": metrics["summary"]}, indent=2),
                encoding="utf-8",
            )


def cmd_db(a: argparse.Namespace) -> None:
    p = _paths(a)
    if a.action == "build":
        vdirs = [Path(v).expanduser() for v in (a.vault or [])]
        stats = build_database(
            p["db"],
            catalog_file=p["catalog"],
            status_file=p["status"],
            history_file=p["history"],
            metrics_file=p["metrics"],
            vault_dirs=vdirs,
            index_local_docs=not a.no_docs,
        )
        print(
            f"Built SQLite FTS5 database: {stats['db_path']} ({human_bytes(stats['db_size_bytes'])})\n"
            f"  entries={stats['entries']}  links={stats['links']}  tags={stats['tags']}  "
            f"relations={stats['relations']}  history={stats['history']}  skills={stats.get('skills', 0)}  "
            f"local_files={stats['local_files']}  local_docs={stats['local_docs']}"
        )
    elif a.action == "status":
        db = VaultDatabase(p["db"])
        if not db.exists():
            print(f"Database not installed at {p['db']} (run `okv db build` to install, or use `okv search --direct`).")
            return
        print(json.dumps(db.get_meta(), indent=2))
    elif a.action == "remove":
        if p["db"].exists():
            p["db"].unlink()
            print(f"Removed {p['db']}. Direct catalog search remains available.")
        else:
            print(f"No database at {p['db']}.")


def cmd_search(a: argparse.Namespace) -> None:
    p = _paths(a)
    res = _query_items(a, p)
    if a.json:
        print(json.dumps(res, indent=2, ensure_ascii=False))
        return
    print(f"Mode: {res['mode']}  |  Matched: {res['total']} (showing {res['returned']}, {human_bytes(res['total_bytes'])})\n")
    for it in res["items"]:
        print(f"[{it['id']}] {it['name']}")
        print(
            f"  {it['category_title']} | {it['format'] or '?'} | {it['size_human']} | "
            f"snap: {it['latest_snapshot']} | avg update: {it['avg_label']} | {it['license']}"
        )
        if it.get("notes"):
            print(f"  {it['notes'][:140]}")
        if a.links:
            for lk in (it.get("links") or []):
                print(f"    -> [{lk['link_type']}] {lk['url']}")
    if res.get("local_documents"):
        print(f"\nLocal vault document hits ({len(res['local_documents'])}):")
        for d in res["local_documents"]:
            print(f"  * {d['rel_path']} ({d['doc_type']}) — {d.get('snippet') or d.get('excerpt','')[:100]}")


def cmd_links(a: argparse.Namespace) -> None:
    p = _paths(a)
    res = _query_items(a, p)
    allowed = {x.strip() for x in a.link_type.split(",") if x.strip()} if a.link_type else None
    items = res["items"]
    if allowed:
        for it in items:
            it["links"] = [lk for lk in (it.get("links") or []) if lk["link_type"] in allowed]
    if a.format == "raw":
        data = export_links_txt(items, include_headers=False)
    elif a.format == "aria2":
        data = export_aria2(items)
    elif a.format == "json":
        flat = [
            {"entry_id": it["id"], "entry_name": it["name"], **lk}
            for it in items for lk in (it.get("links") or [])
        ]
        data = json.dumps(flat, indent=2).encode("utf-8")
    else:
        data = export_links_txt(items, include_headers=True)
    if a.out:
        Path(a.out).write_bytes(data)
        print(f"wrote {a.out} ({len(data):,} bytes)")
    else:
        sys.stdout.buffer.write(data)


def cmd_export(a: argparse.Namespace) -> None:
    p = _paths(a)
    res = _query_items(a, p)
    items = res["items"]
    fmt = a.format.lower()
    title = a.title or "Offline Knowledge Vault — Export Dossier"
    q = a.query or ""
    if fmt == "pdf":
        data = export_pdf(items, title=title, query=q)
    elif fmt == "png":
        data = export_png(items, title=title, query=q)
    elif fmt == "svg":
        data = export_svg(items, title=title, query=q)
    elif fmt == "csv":
        data = export_csv(items)
    elif fmt == "json":
        data = export_json(items, title=title, query=q)
    elif fmt == "md":
        data = export_markdown(items, title=title, query=q)
    elif fmt == "txt":
        data = export_links_txt(items)
    elif fmt == "aria2":
        data = export_aria2(items)
    else:
        sys.exit(f"unsupported export format: {fmt}")
    out = Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(data)
    print(f"Exported {len(items)} items to {out} ({fmt.upper()}, {human_bytes(len(data))})")


def cmd_drives(a: argparse.Namespace) -> None:
    drives = list_drives()
    if a.json:
        print(json.dumps(drives, indent=2))
        return
    print(f"{'Drive':<26} {'Type':<10} {'FS':<8} {'Free':>10} {'Total':>10}  Status")
    print("-" * 82)
    for d in drives:
        st = []
        if d["existing_vault"]:
            st.append(f"OKV VAULT ({d['existing_vault']['downloaded_count']} items)")
        if d["fat32_warning"]:
            st.append("FAT32 (<4GB/file)")
        if d["is_system"]:
            st.append("system")
        print(f"{d['name'][:25]:<26} {d['drive_type']:<10} {d['filesystem']:<8} {d['free_human']:>10} {d['total_human']:>10}  {', '.join(st)}")


def cmd_download(a: argparse.Namespace) -> None:
    p = _paths(a)
    entries = _select_or_exit(load_catalog(p["catalog"]), a)
    if not entries:
        sys.exit("nothing selected: use --tier/--kit and/or --id a,b,c")
    dest = Path(a.dest).expanduser()
    if not a.dry_run:
        dest.mkdir(parents=True, exist_ok=True)
    state = load_state(dest) if dest.exists() else {}

    if a.with_runtimes:
        all_map = {e["id"]: e for e in load_catalog(p["catalog"])}
        have_ids = {e["id"] for e in entries}
        for rid in CROSS_PLATFORM_RUNTIME_IDS:
            if rid in all_map and rid not in have_ids:
                entries.append(all_map[rid])

    fit = check_fit(entries, dest, existing_state=state, include_portable_bundle=not a.no_stage)
    print(
        f"Selected {len(entries)} entries ({fit['selected_total_human']}; net transfer {fit['net_transfer_human']}). "
        f"Free on {dest}: {fit['drive_free_human']} ({fit['filesystem']})"
    )
    if not fit["can_proceed"] and not a.dry_run and not a.force:
        for reason in fit["reasons"]:
            print(f"  BLOCKED: {reason}", file=sys.stderr)
        sys.exit("Cannot proceed — selection does not fit on target drive (use --force to override).")

    manual = []
    downloaded = 0
    for idx, e in enumerate(entries, 1):
        if not is_entry_downloadable(e):
            manual.append(e)
            continue
        r = resolve_entry(e)
        if r["status"] != "ok" or not r.get("url"):
            print(f"[skip] ({idx}/{len(entries)}) {e['id']}: {r.get('error', 'no url')}")
            continue
        ver = str(r["latest"])
        have_v = state.get(e["id"], {})
        if have_v.get("version") == ver and (dest / str(have_v.get("file") or "")).exists() and not a.redownload:
            print(f"[ok]   ({idx}/{len(entries)}) {e['id']} already at {ver}")
            continue
        fname = safe_download_filename(e, r)
        out = dest / e["category"] / fname
        print(f"[get]  ({idx}/{len(entries)}) {e['id']} -> {out} ({human_bytes(r.get('size'))}, {ver})")
        if a.dry_run:
            continue
        if a.engine == "python":
            def _prog(done, tot, bps):
                pct = (done / tot * 100) if tot else 0
                rem = f" | {human_bytes(max(0, tot - done))} left" if tot else ""
                sys.stdout.write(f"\r       {pct:5.1f}%  {human_bytes(done)} / {human_bytes(tot)}{rem}  ({human_bytes(bps)}/s)   ")
                sys.stdout.flush()
            stream_download_resumable(
                r["url"],
                out,
                expected_size=r.get("size"),
                meta4_url=r.get("meta4"),
                on_progress=_prog,
                on_event=lambda m: print(f"\n       [mirror] {m}"),
            )
            print()
        else:
            ctype = (e.get("check") or {}).get("type")
            cmd = fetch_external(r["url"], out, False, meta4=r.get("meta4") if ctype == "kiwix" else None)
            print("  $ " + " ".join(cmd))

        rec = {
            "version": ver,
            "date": r.get("date"),
            "file": out.relative_to(dest).as_posix(),
            "url": r["url"],
            "size_bytes": out.stat().st_size,
            "downloaded": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
        }
        if not a.no_verify:
            pc = published_checksum(r)
            if pc:
                algo, want = pc
                got = file_hash(out, algo)
                rec[algo] = got
                rec["verify"] = "ok" if got == want else "FAILED"
                print(f"  verified {algo}: {rec['verify']}")
            else:
                rec["sha256"] = file_hash(out, "sha256")
                rec["verify"] = "recorded (no published checksum)"
        extracted = extract_runtime_archive(e["id"], out, dest)
        if extracted:
            rec["extracted_to"] = extracted.relative_to(dest).as_posix()
            print(f"  extracted runtime -> {rec['extracted_to']}")
        old = have_v.get("file")
        if a.prune and rec.get("verify") != "FAILED":
            if old and old != rec["file"] and (dest / old).exists():
                (dest / old).unlink()
                print(f"  pruned old snapshot {old}")
            for sp in prune_entry_stale_parts(dest, out, old_rel=old):
                print(f"  pruned stale partial {sp['path']} ({human_bytes(sp['size_bytes'])})")
        state[e["id"]] = rec
        save_state(dest, state)
        downloaded += 1

    if not a.dry_run and a.prune:
        cleaned = cleanup_orphaned_files(dest, dry_run=False, parts_only=False, keep_parts_for_incomplete=False)
        if cleaned["removed_count"] > 0:
            print(f"\nCleaned {cleaned['removed_count']} orphaned file(s) ({cleaned['reclaimed_human']} reclaimed).")

    if not a.dry_run and not a.no_stage:
        print("\nStaging Windows & Linux launchers, SQLite database & browser fallback...")
        stage_portable_bundle(dest, p["root"], selected_ids=[e["id"] for e in entries], kit=a.tier, auto_update=True)
        di = path_disk_info(dest)
        register_known_vault(dest, drive_serial=di.get("drive_serial", ""), label=di.get("drive_label", ""))
        send_os_notification("Offline Knowledge Vault Ready", f"Finished syncing {downloaded} item(s) to {dest}.")
        print(f"Done! Drive {dest} is ready for offline use on Windows, Linux, and any web browser.")

    if manual:
        print("\nManual / app-managed items:")
        for e in manual:
            print(f"  - {e['id']}: {e['url']}")


def cmd_wizard(a: argparse.Namespace) -> None:
    if a.web:
        serve_forever(port=a.port, open_browser=True, browser=a.browser, wizard=True)
        return
    p = _paths(a)
    print(f"=== Offline Knowledge Vault v{__version__} — First-Run Drive Setup Wizard ===\n")
    drives = list_drives()
    for i, d in enumerate(drives, 1):
        tag = " [REMOVABLE]" if d["removable"] else (" [SYSTEM]" if d["is_system"] else "")
        fat = " [FAT32 <4GB/file]" if d["fat32_warning"] else ""
        ex = f" [EXISTING VAULT: {d['existing_vault']['downloaded_count']} items]" if d["existing_vault"] else ""
        print(f"  {i}. {d['name']:<26} {d['free_human']} free / {d['total_human']} ({d['filesystem']}){tag}{fat}{ex}")
    choice = input("\nSelect drive number (or enter a custom folder path): ").strip()
    if choice.isdigit() and 1 <= int(choice) <= len(drives):
        dest = Path(drives[int(choice) - 1]["suggested_vault_path"])
    elif choice:
        dest = Path(choice).expanduser()
    else:
        sys.exit("Cancelled.")
    di = path_disk_info(dest)
    print(f"\nTarget: {dest}  ({di['free_human']} free, {di['filesystem']})")

    all_entries = load_catalog(p["catalog"])
    print("\nAvailable storage kits (each includes Win/Linux readers + llama.cpp + local AI model):")
    for t in TIERS:
        k_items = [e for e in all_entries if t in (e.get("tiers") or [])]
        tb = sum(entry_bytes(e) or 0 for e in k_items)
        fits_s = "FITS" if tb <= di["free_bytes"] else "TOO BIG"
        print(f"  {kit_name(t):<7} ({len(k_items):>3} items, {human_bytes(tb):>9}) -> {fits_s}")
    k_in = input("\nPick a kit [2gb / 64 / 256 / 1tb / 4tb] (default 2gb): ").strip() or "2gb"
    tier = kit_arg(k_in)
    selected = select_entries(all_entries, tier=tier)
    fit = check_fit(selected, dest, include_portable_bundle=True)
    print(f"\nFit verification: required {fit['required_human']} vs available {fit['drive_free_human']} ({fit['usage_pct']}%)")
    if not fit["can_proceed"]:
        for r in fit["reasons"]:
            print(f"  ERROR: {r}")
        sys.exit("Cannot proceed because selection does not fit on the chosen drive.")
    print(f"  OK — {fit['remaining_after_human']} will remain free after transfer.")
    rec_ai = recommend_model_for_bytes(fit["remaining_after_bytes"])
    if rec_ai:
        print(f"  Tip: remaining space can also fit {rec_ai['label']}.")
    confirm = input(f"\nStart verified download + Windows/Linux bundle staging to {dest}? [y/N]: ").strip().lower()
    if confirm != "y":
        sys.exit("Cancelled.")
    dl_args = argparse.Namespace(
        root=str(p["root"]), id=None, tier=tier, category=None, dest=str(dest),
        dry_run=False, force=False, redownload=False, no_verify=False, prune=True,
        with_runtimes=True, no_stage=False, engine="python",
    )
    cmd_download(dl_args)


def _print_sync_plan(plan: dict) -> None:
    b = plan["budget"]
    c = plan["counts"]
    cap_txt = f", cap={b['max_allocation_gb']} GB" if b.get("max_allocation_gb") else ""
    print(
        f"Drive budget ({b['filesystem']}): {b['free_human']} free | "
        f"reserved headroom {b['reserved_headroom_human']} ({b['headroom_pct']*100:.0f}%{cap_txt}) | "
        f"usable allocation: {b['usable_free_human']}"
    )
    print(
        f"Summary: {c['up_to_date']} current | {c['repairs']} repair(s) | {c['updates']} update(s) | "
        f"{c['model_upgrades'] + c['runtimes']} AI/runtime upgrade(s) | {c['new_items']} new repo item(s) | "
        f"{c['skipped_over_budget']} over budget"
    )
    for grp, label in (
        (plan["repairs"], "P1 REPAIR"),
        (plan["updates"], "P1 UPDATE"),
        (plan["runtime_additions"], "P2 RUNTIME"),
        (plan["model_upgrades"], "P2 AI MODEL"),
        (plan["new_items"], "P3 NEW REPO"),
    ):
        for it in grp:
            swap = f" [{it['swap_mode']}]" if it.get("swap_mode") == "prune_before_download" else ""
            rep_ids = it.get("replaces_ids") or ([it["replaces_id"]] if it.get("replaces_id") else [])
            freed_txt = f", frees {it['reclaimed_human']}" if it.get("reclaimed_human") else ""
            rep = f" (replaces {', '.join(rep_ids)}{freed_txt})" if rep_ids else ""
            print(f"  [{label:11}] {it['id']:28} {it['size_human']:>9}{rep}{swap}")
    if plan["skipped_over_budget"]:
        print("Skipped (over drive allocation / FAT32):")
        for sk in plan["skipped_over_budget"][:10]:
            print(f"  [SKIP       ] {sk['id']:28} {sk['size_human']:>9}  — {sk['reason']}")


def cmd_sync(a: argparse.Namespace) -> None:
    p = _paths(a)
    dest = Path(a.dest).expanduser()
    if not dest.exists():
        sys.exit(f"Vault directory not found: {dest}")
    if a.sync_remote:
        r = fetch_remote_metadata(p["root"])
        if r["updated"]:
            print(f"Synced latest catalog/status from GitHub: {', '.join(r['updated'])}")
    entries = load_catalog(p["catalog"])
    rows = json.loads(p["status"].read_text(encoding="utf-8")).get("rows", []) if p["status"].exists() else []
    plan = plan_drive_sync(
        dest,
        entries,
        rows,
        max_allocation_gb=a.max_gb,
        include_new_items=False if a.no_new_items else None,
        upgrade_models=False if a.no_model_upgrades else None,
        models_only=bool(getattr(a, "models_only", False)),
    )
    if a.json:
        print(json.dumps(plan, indent=2))
        return
    _print_sync_plan(plan)
    if not plan["action_ids"]:
        print("\nOK: drive is already reconciled and up to date.")
        return
    if a.dry_run:
        print(f"\n[dry-run] Would transfer {len(plan['action_ids'])} item(s) ({plan['total_download_human']}).")
        return
    tm = TransferManager(p["root"])
    job = tm.start_sync_plan(plan, prune=True, verify=not a.no_verify, auto_update=True, notify=True)
    print(f"\nStarted smart sync job {job['id']} ({len(plan['action_ids'])} item(s), {plan['total_download_human']})...")
    seen_logs = 0
    while True:
        cur = tm.get_job(job["id"])
        assert cur is not None
        logs = cur.get("logs") or []
        for ln in logs[seen_logs:]:
            print(" ", ln)
        seen_logs = len(logs)
        if cur["status"] in ("completed", "failed", "cancelled"):
            break
        time.sleep(0.5)


def cmd_watch(a: argparse.Namespace) -> None:
    p = _paths(a)
    tm = TransferManager(p["root"])
    refresh_hrs = float(getattr(a, "refresh_hours", 6.0) or 0.0)
    print(f"Watching for Offline Knowledge Vault drives (poll={a.interval}s, model_refresh={refresh_hrs}h, auto_update={a.auto_update})... Ctrl+C to stop.")

    def _on_blank(drv: dict) -> None:
        print(f"\n[new-drive] Unconfigured removable drive detected: {drv.get('name')} ({drv.get('free_human')} free)")
        print("  Run `okv wizard` or open the web app to set up this drive (no files written automatically).")
        send_os_notification(
            "New Drive Detected — OKV Setup Wizard",
            f"{drv.get('name')} ({drv.get('free_human')} free). Open OKV to set up a vault.",
        )

    def _on_connect(info: dict) -> None:
        vp = Path(info["vault_path"])
        print(f"\n[connect] Vault detected: {vp} ({info.get('drive_name', '')})")
        if a.sync_remote:
            r = fetch_remote_metadata(p["root"])
            if r["updated"]:
                print(f"  synced latest catalog/status from GitHub: {', '.join(r['updated'])}")
        entries = load_catalog(p["catalog"])
        rows = json.loads(p["status"].read_text(encoding="utf-8")).get("rows", []) if p["status"].exists() else []
        plan = plan_drive_sync(vp, entries, rows)
        _print_sync_plan(plan)
        cnts = plan["counts"]
        if cnts["total_actions"] > 0:
            send_os_notification(
                "OKV Drive Reconnected",
                f"{vp}: {cnts['repairs']} repairs, {cnts['updates']} updates, "
                f"{cnts['model_upgrades'] + cnts['runtimes']} AI/runtime upgrades, {cnts['new_items']} new items ({plan['total_download_human']}).",
            )
            if a.auto_update and info.get("auto_update", True) and not tm.has_running_job_for(vp):
                try:
                    job = tm.start_sync_plan(plan, prune=True, verify=True, auto_update=True, notify=True)
                    print(f"  started auto-sync job {job['id']} ({cnts['total_actions']} action(s))...")
                except Exception as ex:
                    print(f"  auto-sync skipped: {ex}")

    def _on_periodic(info: dict) -> None:
        vp = Path(info["vault_path"])
        if a.sync_remote:
            r = fetch_remote_metadata(p["root"])
            if r["updated"]:
                print(f"\n[refresh] synced latest catalog/status from GitHub: {', '.join(r['updated'])}")
        entries = load_catalog(p["catalog"])
        rows = json.loads(p["status"].read_text(encoding="utf-8")).get("rows", []) if p["status"].exists() else []
        plan = plan_drive_sync(vp, entries, rows, models_only=True)
        cnts = plan["counts"]
        if cnts["total_actions"] <= 0:
            return
        print(f"\n[refresh] Newer model update(s) ready for connected vault {vp}:")
        _print_sync_plan(plan)
        if a.auto_update and info.get("auto_update", True) and not tm.has_running_job_for(vp):
            try:
                job = tm.start_sync_plan(plan, prune=True, verify=True, auto_update=True, notify=True)
                print(f"  started auto model-upgrade job {job['id']} ({cnts['total_actions']} action(s))...")
            except Exception as ex:
                print(f"  auto model-upgrade skipped: {ex}")

    watcher = DriveWatcher(
        _on_connect,
        on_blank_drive_connected=_on_blank,
        on_periodic_refresh=_on_periodic,
        poll_interval=a.interval,
        periodic_refresh_seconds=max(0.0, refresh_hrs * 3600.0),
    )
    watcher.scan_once(fire_initial=a.check_now)
    watcher.start()
    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        watcher.stop()
        print("\nWatcher stopped.")


def cmd_stage(a: argparse.Namespace) -> None:
    p = _paths(a)
    ids = [x.strip() for chunk in (a.id or []) for x in chunk.split(",") if x.strip()] if a.id else None
    res = stage_portable_bundle(
        Path(a.dest),
        p["root"],
        selected_ids=ids,
        kit=a.tier,
        auto_update=not a.no_auto_update,
        build_db=not a.no_db,
        build_fallback_ui=not a.no_fallback,
    )
    print(f"Staged portable Windows + Linux bundle at {res['dest']}:")
    for s in res["staged"]:
        print(f"  + {s}")


def cmd_clean(a: argparse.Namespace) -> None:
    dest = Path(a.dest).expanduser()
    if not dest.exists():
        sys.exit(f"Vault directory not found: {dest}")
    res = cleanup_orphaned_files(
        dest,
        dry_run=bool(a.dry_run),
        parts_only=bool(a.parts_only),
        prune_unselected=bool(a.prune_unselected),
        keep_parts_for_incomplete=bool(a.keep_active_parts),
    )
    if a.json:
        print(json.dumps(res, indent=2))
        return
    verb = "Would remove" if a.dry_run else "Removed"
    if not res["removed"]:
        print(f"OK: no orphaned files found under {dest}.")
        return
    for item in res["removed"]:
        print(f"  [{item['reason']}] {item['path']} ({human_bytes(item['size_bytes'])})")
    print(f"\n{verb} {res['removed_count']} orphaned file(s) — {res['reclaimed_human']} reclaimed.")


def cmd_verify(a: argparse.Namespace) -> None:
    dest = Path(a.dest).expanduser()
    state = load_state(dest)
    bad = 0
    for k, rec in sorted(state.items()):
        f = dest / rec["file"]
        if not f.exists():
            print(f"[MISSING] {k}: {f}")
            bad += 1
            continue
        algo = "sha256" if "sha256" in rec else ("md5" if "md5" in rec else None)
        if not algo:
            print(f"[nohash]  {k}")
            continue
        got = file_hash(f, algo)
        if got == rec[algo]:
            print(f"[ok]      {k} ({algo})")
        else:
            print(f"[BAD]     {k}: {algo} mismatch")
            bad += 1
    sys.exit(1 if bad else 0)


def cmd_library(a: argparse.Namespace) -> None:
    dest = Path(a.dest).expanduser()
    lib = Path(a.out or dest / "library.xml")
    zims = sorted(dest.rglob("*.zim"))
    if not zims:
        sys.exit(f"no .zim files under {dest}")
    km = shutil.which("kiwix-manage")
    if not km:
        os_dir = "windows" if sys.platform == "win32" else "linux"
        exe = "kiwix-manage.exe" if sys.platform == "win32" else "kiwix-manage"
        for c in (dest / "runtime" / os_dir).rglob(exe):
            km = str(c)
            break
    if not km:
        print("kiwix-manage not found. Install kiwix-tools, then run:")
        for z in zims:
            print(f"  kiwix-manage {lib} add {z}")
        return
    if lib.exists():
        lib.unlink()
    for z in zims:
        subprocess.run([km, str(lib), "add", str(z)], check=True)
    print(f"wrote {lib} with {len(zims)} ZIMs. Serve with:\n  kiwix-serve --port 8080 --library {lib}")


def cmd_ai(a: argparse.Namespace) -> None:
    p = _paths(a)
    vp = Path(a.vault).expanduser() if a.vault else None
    harness = AIHarness(p["root"], vp, port=a.port)
    if a.action == "status":
        print(json.dumps(harness.status(), indent=2))
    elif a.action == "recommend":
        rec = recommend_model_for_bytes(int(a.free_gb * 1e9))
        print(json.dumps(rec, indent=2) if rec else "No compact GGUF model fits in that space (minimum ~310 MB incl. runtime).")
    elif a.action == "start":
        print(json.dumps(harness.start(a.model, ctx_size=a.ctx), indent=2))
    elif a.action == "stop":
        print(json.dumps(harness.stop(), indent=2))
    elif a.action == "chat":
        db = VaultDatabase(p["db"])
        pinned = [x.strip() for chunk in (a.skill or []) for x in chunk.split(",") if x.strip()] if a.skill else None
        if a.prompt:
            res = harness.chat(
                a.prompt,
                model=a.model,
                model_profile=a.profile,
                kit=a.tier,
                pinned_skills=pinned,
                use_rag=not a.no_rag,
                db=db if db.exists() else None,
                catalog_file=p["catalog"],
                status_file=p["status"],
                metrics_file=p["metrics"],
            )
            if a.json:
                print(json.dumps(res, indent=2, ensure_ascii=False))
                return
            mp = res.get("model_profile") or {}
            sb = res.get("skill_budget") or {}
            print(f"[{res['backend']} | {mp.get('id','?')} ({mp.get('tier','?')}) | skills={len(res.get('activated_skills',[]))} ({sb.get('used_chars',0)}/{sb.get('budget_chars',0)} chars) | tools={len(res.get('tool_calls',[]))}]")
            if a.show_trace:
                for sk in res.get("activated_skills", []):
                    print(f"  skill: {sk['skill_id']} ({sk['kind']}, score={sk['score']})")
                for tc in res.get("tool_calls", []):
                    print(f"  tool:  {tc['tool']}({tc['arguments']}) -> {'ok' if tc['ok'] else 'err'} [{tc['elapsed_ms']} ms] {tc['preview']}")
            print(f"\n{res['reply']}")
            return
        print("Offline Knowledge Vault Skill-Routed AI Chat (type 'exit' to quit)\n")
        hist = []
        while True:
            try:
                q = input("you> ").strip()
            except (EOFError, KeyboardInterrupt):
                break
            if not q or q.lower() in ("exit", "quit"):
                break
            res = harness.chat(
                q, history=hist, model=a.model, model_profile=a.profile, kit=a.tier,
                pinned_skills=pinned, use_rag=not a.no_rag,
                db=db if db.exists() else None, catalog_file=p["catalog"],
                status_file=p["status"], metrics_file=p["metrics"],
            )
            print(f"\nai ({res['backend']}, {len(res.get('activated_skills',[]))} skills, {len(res.get('tool_calls',[]))} tools)> {res['reply']}\n")
            hist += [{"role": "user", "content": q}, {"role": "assistant", "content": res["reply"]}]


def cmd_skills(a: argparse.Namespace) -> None:
    p = _paths(a)
    vp = Path(a.vault).expanduser() if a.vault else None
    harness = AIHarness(p["root"], vp)
    if a.action == "profiles":
        profs = list_model_profiles(load_catalog(p["catalog"]), vault_dir=vp)
        if a.json:
            print(json.dumps(profs, indent=2))
            return
        print(f"{'Model ID':<26} {'Tier':<9} {'Kit':<7} {'Items':>5} {'Skills':>6} {'Budget':>8} {'Protocol':<13} SQL")
        print("-" * 88)
        for pr in profs:
            print(
                f"{pr['id']:<26} {pr['tier']:<9} {pr.get('kit_label','?'):<7} "
                f"{pr.get('kit_item_count',0):>5} {pr.get('total_skill_count',0):>6} "
                f"{pr['skill_budget_chars']:>6} c {pr['tool_protocol']:<13} {'yes' if pr['allow_sql'] else 'no'}"
            )
    elif a.action == "list":
        pack = harness.get_skill_pack(model_ref=a.model, kit=a.tier, catalog_file=p["catalog"], status_file=p["status"], metrics_file=p["metrics"])
        sks = [s for s in pack["skills"] if (not a.kind or s["kind"] == a.kind) and (not a.category or s["category"] == a.category)]
        if a.json:
            print(json.dumps({"model_profile": pack["model_profile"], "counts": pack["counts"], "skills": sks}, indent=2))
            return
        print(f"Model: {pack['model_profile']['label']} ({pack['model_profile']['tier']}, budget {pack['model_profile']['skill_budget_chars']} chars)")
        print(f"Total: {pack['counts']['total']} skills ({pack['counts']['item']} item + {pack['counts']['domain']} domain + {pack['counts']['database']} database)\n")
        for s in sks:
            print(f"  {s['skill_id']:<42} {s['kind']:<9} {s['category']:<11} {s['safety_level']:<8} {len(s['active_prompt']):>4}c  {s['name'][:46]}")
    elif a.action == "show":
        if not a.target:
            sys.exit("Usage: okv skills show <skill_id_or_entry_id> [--model <id>]")
        pack = harness.get_skill_pack(model_ref=a.model, kit=a.tier, catalog_file=p["catalog"], status_file=p["status"], metrics_file=p["metrics"])
        hit = next((s for s in pack["skills"] if s["skill_id"] == a.target or s.get("entry_id") == a.target), None)
        if not hit:
            sys.exit(f"Skill '{a.target}' not found in scope for {pack['model_profile']['id']}")
        if a.json:
            print(json.dumps(hit, indent=2, ensure_ascii=False))
        else:
            print(hit["skill_md"])
    elif a.action == "match":
        if not a.target:
            sys.exit("Usage: okv skills match \"<prompt>\" [--model <id>]")
        pack = harness.get_skill_pack(model_ref=a.model, kit=a.tier, catalog_file=p["catalog"], status_file=p["status"], metrics_file=p["metrics"])
        r = route_skills(pack, a.target)
        if a.json:
            print(json.dumps(r, indent=2, ensure_ascii=False))
            return
        print(f"Model: {r['model_id']} ({r['model_tier']}) | Budget used: {r['used_chars']} / {r['budget_chars']} chars ({r['budget_pct']}%, ~{r['estimated_tokens']} tok)")
        for sk in r["activated_skills"]:
            print(f"  [{sk['score']:5.1f}] {sk['skill_id']:<38} ({sk['kind']}, {sk['chars_used']}c)  {'; '.join(sk['reasons'])}")
        if r["recommended_tools"]:
            print("Recommended pre-routed tools:")
            for tc in r["recommended_tools"]:
                print(f"  -> {tc['name']}({json.dumps(tc['arguments'])})")
        if r["safety_warnings"]:
            for sw in r["safety_warnings"]:
                print(f"  ! {sw}")
    elif a.action == "build":
        out = Path(a.out).expanduser() if a.out else None
        built = harness.build_skills_to_disk(model_ref=a.model, all_models=a.all_models, kit=a.tier, out_root=out)
        for b in built:
            print(
                f"Built skill pack for {b['model_id']} ({b['model_tier']}): "
                f"{b['counts']['total']} skills ({b['counts']['item']} item, {b['counts']['domain']} domain, {b['counts']['database']} db) -> {b['out_dir']}"
            )


def cmd_serve(a: argparse.Namespace) -> None:
    p = _paths(a)
    if a.list_browsers:
        for b in detect_browsers():
            print(f"  {b['id']:<12} {b['name']:<26} {b['path']}")
        return
    serve_forever(
        root=p["root"],
        vault_dir=Path(a.vault).expanduser() if a.vault else None,
        host=a.host,
        port=a.port,
        lan=a.lan,
        open_browser=not a.no_open,
        browser=a.browser,
        wizard=a.wizard,
        onboarding=a.onboarding,
    )


def cmd_build_site(a: argparse.Namespace) -> None:
    p = _paths(a)
    out = Path(a.out) if a.out else (p["root"] / "site")
    res = build_static_site(
        out_dir=out,
        catalog_file=p["catalog"],
        status_file=p["status"],
        history_file=p["history"],
        metrics_file=p["metrics"],
        local_vault_dir=Path(a.local).expanduser() if a.local else None,
    )
    print(f"Built static site at {res['out_dir']} ({res['items']} items, vault-data.js = {human_bytes(res['vault_data_js_bytes'])})")


def cmd_catalog_md(a: argparse.Namespace) -> None:
    p = _paths(a)
    metrics = load_metrics(p["metrics"]) if p["metrics"].exists() else None
    es = load_catalog(p["catalog"])
    out = Path(a.out) if a.out else (p["root"] / "CATALOG.md")
    write_catalog_md(es, out, metrics)
    print(f"wrote {out} ({len(es)} entries)")


def cmd_kits_md(a: argparse.Namespace) -> None:
    p = _paths(a)
    es = load_catalog(p["catalog"])
    out = Path(a.out) if a.out else (p["root"] / "KITS.md")
    write_kits_md(es, out)
    print(f"wrote {out}")


def cmd_pirateface(a: argparse.Namespace) -> None:
    p = _paths(a)
    data = get_pirateface_models(stock_n=a.top, uncensored_n=a.top, refresh=a.refresh, root=p["root"])
    if a.json:
        print(json.dumps(data, indent=2, ensure_ascii=False))
        return
    print(f"PirateFace Tracker ({data.get('source', 'live')} · {data.get('fetched_at', '?')})")
    if a.track in ("all", "stock"):
        print("\nTop Stock GGUFs:")
        for it in data.get("stock", []):
            print(f"  #{it.get('rank', '?')} [{it.get('seeders', 0):3d} seeders] {it['repo_id']}  ({it.get('size_human', '?')} · {it.get('ram_tier', '?')})")
    if a.track in ("all", "uncensored"):
        print("\nTop Uncensored / Abliterated GGUFs:")
        for it in data.get("uncensored", []):
            print(f"  #{it.get('rank', '?')} [{it.get('seeders', 0):3d} seeders] {it['repo_id']}  ({it.get('size_human', '?')} · {it.get('ram_tier', '?')})")


def cmd_image_search(a: argparse.Namespace) -> None:
    vp = Path(a.vault).expanduser().resolve() if a.vault else None
    kiwix_url = f"http://127.0.0.1:{a.kiwix_port}"
    if a.index:
        if not vp:
            sys.exit("--vault is required with --index")
        res = index_vault_images(vp, kiwix_url=kiwix_url)
        print(json.dumps(res, indent=2, ensure_ascii=False))
        return
    res = search_offline_images(a.query or "", vault_dir=vp, kiwix_url=kiwix_url, source=a.source or None, book=a.book or None, limit=a.limit)
    if a.json:
        print(json.dumps(res, indent=2, ensure_ascii=False))
        return
    print(f"Offline Image Search: {res['count']} result(s) (mode={res['siglip2']['active_mode']}, kiwix_live={res['kiwix_live_used']})")
    for im in res["images"]:
        dims = f"{im.get('width', 0)}x{im.get('height', 0)}" if im.get("width") else "?"
        print(f"  [{im['source_kind']:10s}] {im['title'][:52]:52s} ({dims}) -> {im['path_or_url']}")


def cmd_image_gen(a: argparse.Namespace) -> None:
    vp = Path(a.vault).expanduser().resolve() if a.vault else None
    if a.list_models:
        st = discover_image_gen_stack(vp)
        print(json.dumps(st, indent=2, ensure_ascii=False))
        return
    if a.select_only or not vp:
        sel = select_best_image_model(a.prompt or "", vault_dir=vp, style=a.style or None, prefer_speed=a.fast)
        print(json.dumps(sel, indent=2, ensure_ascii=False))
        return
    res = generate_offline_image(
        a.prompt,
        vault_dir=vp,
        model_id=a.model or None,
        style=a.style or None,
        width=a.width,
        height=a.height,
        steps=a.steps or None,
        prefer_speed=a.fast,
    )
    print(json.dumps(res, indent=2, ensure_ascii=False))


def cmd_hermes(a: argparse.Namespace) -> None:
    p = _paths(a)
    vp = Path(a.vault).expanduser().resolve() if a.vault else None
    if a.setup:
        if not vp:
            sys.exit("--vault is required for `okv hermes --setup`")
        print(json.dumps(setup_hermes_agent(vp), indent=2, ensure_ascii=False))
        return
    if a.status or not a.prompt:
        print(json.dumps(hermes_status(vp), indent=2, ensure_ascii=False))
        return
    harness = AIHarness(p["root"], vp)
    db = VaultDatabase(p["db"])
    res = run_hermes_agent_task(
        a.prompt,
        vault_dir=vp,
        ai_harness=harness,
        db=db if db.exists() else None,
        catalog_file=p["catalog"],
        status_file=p["status"],
        metrics_file=p["metrics"],
        execute_generation=a.generate,
    )
    if a.json:
        print(json.dumps(res, indent=2, ensure_ascii=False))
    else:
        print(res["answer"])


def cmd_field_manuals(a: argparse.Namespace) -> None:
    vp = Path(a.vault).expanduser().resolve() if a.vault else None
    res = search_field_manuals(a.query or "", vp, branch=a.branch or None, family=a.family or None, limit=a.limit)
    if a.json:
        print(json.dumps(res, indent=2, ensure_ascii=False))
        return
    print(f"Field Manual Vault: {res.get('matched', 0)} match(es) across {res.get('total_indexed', 0)} publications (ZIM={res.get('zim_present')})")
    for r in res.get("results", []):
        print(f"  {r['designation']:18s} ({r['edition_date']:7s}) {r['title'][:64]}  [{r['family']}]")


def cmd_agents(a: argparse.Namespace) -> None:
    p = _paths(a)
    vp = Path(a.vault).expanduser().resolve() if a.vault else None
    act = a.action
    if act == "templates":
        print(json.dumps(list_agent_templates(), indent=2, ensure_ascii=False))
        return
    if not vp:
        sys.exit("--vault is required for `okv agents`")
    if act == "provision":
        print(json.dumps(provision_agent_workspace(vp), indent=2, ensure_ascii=False))
    elif act == "skills":
        res = list_modular_skills(vp, agent_id=a.agent, domain=a.domain or None, enabled_only=a.enabled_only)
        if a.json:
            print(json.dumps(res, indent=2, ensure_ascii=False))
            return
        print(f"Agent '{res['agent_id']}': {res['enabled_count']}/{res['total']} skills ON")
        for sk in res["skills"]:
            mark = "[ON ]" if sk["enabled"] else "[off]"
            print(f"  {mark} [{sk['domain']:15s}] {sk['id']:26s} — {sk['name']}")
    elif act == "toggle":
        sk_id = a.skill or a.target
        if not sk_id:
            sys.exit("--skill <id> (or positional skill_id) is required for `okv agents toggle`")
        en = not a.off
        print(json.dumps(toggle_modular_skill(vp, sk_id, en, agent_id=a.agent), indent=2, ensure_ascii=False))
    elif act == "spawn":
        sk_list = [x.strip() for x in a.skill.split(",") if x.strip()] if a.skill else None
        tmpl = a.target if (a.target and a.template == "home-automation") else a.template
        print(json.dumps(spawn_specialized_agent(vp, template=tmpl, name=a.name or None, task=a.prompt or "", skills=sk_list), indent=2, ensure_ascii=False))
    elif act == "list":
        print(json.dumps(list_subagents(vp), indent=2, ensure_ascii=False))
    elif act == "stop":
        aid = a.target or a.agent
        print(json.dumps(stop_subagent(vp, aid), indent=2, ensure_ascii=False))
    elif act == "run":
        harness = AIHarness(p["root"], vp)
        db = VaultDatabase(p["db"])
        res = run_specialized_agent(
            vp, a.agent, a.prompt or "",
            ai_harness=harness, db=db if db.exists() else None,
            catalog_file=p["catalog"], status_file=p["status"], metrics_file=p["metrics"],
        )
        print(json.dumps(res, indent=2, ensure_ascii=False) if a.json else res.get("answer", ""))


def cmd_mcp(a: argparse.Namespace) -> None:
    p = _paths(a)
    vp = Path(a.vault).expanduser().resolve() if a.vault else None
    run_mcp_stdio(vault_dir=vp, root=p["root"], ai_port=a.ai_port, kiwix_port=a.kiwix_port)


def cmd_android(a: argparse.Namespace) -> None:
    p = _paths(a)
    vp = Path(a.vault).expanduser().resolve() if a.vault else None
    if a.action == "status":
        st = inspect_android_vault(vp, p["root"])
        if a.json:
            print(json.dumps(st, indent=2, ensure_ascii=False))
            return
        print("=== Offline Knowledge Vault — Android Companion & USB-C Drive Status ===")
        print(f"Vault:           {st['vault_dir'] or '(none)'}")
        print(f"OKV-ANDROID.apk: {'READY (' + str(st['okv_android_apk_size']) + ') -> ' + str(st['okv_android_apk_path']) if st['okv_android_apk_present'] else 'not staged yet'}")
        print(f"Termux launcher: {'READY' if st['termux_launcher_present'] else 'missing'} ({st['termux_launcher_path'] or '-'})")
        print(f"Companion APKs:  {st['companion_ready_count']}/{st['companion_total']} matched ({st['bundled_apk_count']} total .apk files on drive)")
        for c in st["companions"]:
            tag = "READY  " if c["bundled"] else "missing"
            sz = f" ({c['size_human']})" if c["size_human"] else ""
            print(f"  [{tag}] {c['id']:22s}  {c['name']}{sz}")
        if st["phone_friendly_ggufs"]:
            print(f"\nPhone-Friendly Local AI GGUFs ({len(st['phone_friendly_ggufs'])}):")
            for g in st["phone_friendly_ggufs"][:8]:
                print(f"  - {g['filename']:44s} {g['size_human']:>8s}  [{g['phone_ram_tier']}]")
        adb = st["adb"]
        print(f"\nADB: {'available (' + str(len(adb['devices'])) + ' device(s))' if adb['adb_available'] else 'not installed (direct USB-C sideload works without ADB)'}")
        print(f"Tip: {st['android_usb_note']}")
    elif a.action == "build":
        script = p["root"] / "android" / "build_apk.py"
        if not script.exists():
            sys.exit(f"Android build script not found: {script}")
        cmd = [sys.executable, str(script)]
        if a.out:
            cmd += ["--out", a.out]
        cp = subprocess.run(cmd)
        sys.exit(cp.returncode)
    elif a.action == "adb-install":
        st = inspect_android_vault(vp, p["root"])
        targets: list[str] = []
        if a.all:
            targets = [c["apk_path"] for c in st["companions"] if c["bundled"] and c["apk_path"]]
        elif st["okv_android_apk_path"]:
            targets = [st["okv_android_apk_path"]]
        if not targets:
            sys.exit("No APK files found on drive to install. Build or download OKV-ANDROID.apk first.")
        res = install_apks_via_adb(targets, serial=a.serial or None, dry_run=bool(a.dry_run))
        print(json.dumps(res, indent=2, ensure_ascii=False))
        if not res["ok"]:
            sys.exit(1)


def cmd_doctor(a: argparse.Namespace) -> None:
    p = _paths(a)
    vp = Path(a.vault).expanduser().resolve() if a.vault else None
    insp = inspect_dependencies(p["root"], vp)
    rec = recommend_agent_setup(vp, host=insp["host"])
    diag = load_last_diagnostics(vp)
    payload = {"inspection": insp, "recommendation": rec, "last_diagnostics": diag}
    if a.json:
        print(json.dumps(payload, indent=2, ensure_ascii=False))
        if a.strict and insp["errors"]:
            sys.exit(1)
        return

    h = insp["host"]
    drv = insp["drive"]
    print(f"=== Offline Knowledge Vault v{__version__} — System & Dependency Doctor ===")
    print(f"Host:  {h['os_label']} ({h['arch']}) | Python {h['python_version']} | RAM {h['ram_gb']} GB | GPU/Backend: {h['gpu_name']} ({h['recommended_backend']})")
    print(f"Tier:  {h['hardware_tier_label']}")
    if drv.get("connected"):
        print(f"Drive: {drv.get('path')} [{drv.get('filesystem') or 'local'} · {drv.get('free_human', '?')} free / {drv.get('total_human', '?')}]")
    else:
        print("Drive: (none connected — pass --vault <path> to inspect a portable vault drive)")
    c = insp["counts"]
    print(f"\nDependencies: {c['ok']} OK · {c['warning']} WARN · {c['missing']} MISSING · {c['error']} ERROR (of {c['total']})")
    for d in insp["dependencies"]:
        tag = {"ok": "OK     ", "warning": "WARN   ", "missing": "MISSING", "error": "ERROR  "}.get(d["status"], d["status"].upper())
        print(f"  [{tag}] {d['id']:20s}  {d['name']} — {d['summary']}")
        if d.get("error_detail"):
            print(f"            Error: {d['error_detail']}")
        if d.get("fix_hint") and d["status"] != "ok":
            print(f"            Fix:   {d['fix_hint']}")
    if insp["offline_apps"]:
        print(f"\nBundled Offline Apps on Drive ({len(insp['offline_apps'])} for {h['os_label']}):")
        for app in insp["offline_apps"][:12]:
            print(f"  - {app['id']:38s} ({app['size_human']:>8s})  {app['name']}")
        if len(insp["offline_apps"]) > 12:
            print(f"  ... and {len(insp['offline_apps']) - 12} more.")
    if rec.get("recommended_model"):
        rm = rec["recommended_model"]
        print(f"\nRecommended Local AI Model: {rm['filename']} ({rm['size_human']}, ~{rm['est_ram_gb']} GB RAM, fits={rm['fits_host']})")
    print(f"Available Agents ({len(rec['agents'])} SOUL.md personas, {rec['skills_total']} toggleable SKILL.md packs):")
    for ag in rec["agents"]:
        star = "*" if ag["recommended_default"] else " "
        print(f" {star} {ag['id']:18s} [{ag['readiness']:7s}] {ag['name']} — {ag['role']}")
    if a.strict and insp["errors"]:
        sys.exit(1)


def cmd_onboard(a: argparse.Namespace) -> None:
    p = _paths(a)
    vp = Path(a.vault).expanduser().resolve() if a.vault else None
    raw_install = [x.strip() for chunk in (a.install or []) for x in chunk.split(",") if x.strip()]
    if "auto" in raw_install or a.launch or not raw_install:
        insp = inspect_dependencies(p["root"], vp)
        rec = recommend_agent_setup(vp, host=insp["host"])
    else:
        insp = {"host": {}, "dependencies": []}
        rec = {}
    if "auto" in raw_install:
        auto_ids = [d["id"] for d in insp["dependencies"] if d.get("default_selected")]
        raw_install = [x for x in raw_install if x != "auto"] + auto_ids

    if a.launch:
        harness = AIHarness(p["root"], vp, port=a.ai_port, kiwix_port=a.kiwix_port)
        kmgr = KiwixManager(port=a.kiwix_port)
        res = launch_onboarding_session(
            p["root"], vp,
            selected_deps=raw_install or ["agent_workspace", "hermes_config"],
            agent_template=a.agent or "coordinator",
            agent_name=a.agent_name or None,
            model_path=a.model or None,
            start_kiwix=not a.no_kiwix,
            start_ai=not a.no_ai,
            ai_harness=harness,
            kiwix_mgr=kmgr,
            ai_port=a.ai_port,
            kiwix_port=a.kiwix_port,
        )
        if a.json:
            print(json.dumps(res, indent=2, ensure_ascii=False))
        else:
            print(f"Onboarding Launch: {'OK' if res['ok'] else 'COMPLETED WITH ERRORS'} (diagnostics: {res.get('diagnostics_path')})")
            print(f"  Agent: {res['agent'].get('name')} ({res['agent'].get('agent_id') or res['agent'].get('template')})")
            print(f"  Kiwix: started={res['kiwix'].get('started')} {res['kiwix'].get('url') or res['kiwix'].get('error') or ''}")
            print(f"  AI:    started={res['ai'].get('started')} {res['ai'].get('endpoint') or res['ai'].get('error') or ''}")
            for err in res.get("errors") or []:
                print(f"  [ERROR] {err.get('name', err.get('id'))}: {err.get('message')}")
                if err.get("fix_hint"):
                    print(f"          Fix: {err['fix_hint']}")
        if not res["ok"]:
            sys.exit(1)
        return

    if raw_install:
        res = install_selected_dependencies(
            p["root"], vp, raw_install,
            ai_port=a.ai_port, kiwix_port=a.kiwix_port,
            dry_run=bool(a.dry_run),
        )
        if a.json:
            print(json.dumps(res, indent=2, ensure_ascii=False))
        else:
            print(f"Dependency Install: {res['installed_count']} installed, {res['skipped_count']} skipped, {res['error_count']} error(s)")
            for r in res["results"]:
                print(f"  [{r['status'].upper():9s}] {r['id']:22s} — {r['message']}")
                if r["status"] == "error":
                    if r.get("stderr"):
                        print(f"              stderr: {r['stderr'].splitlines()[-1]}")
                    if r.get("fix_hint"):
                        print(f"              Fix:    {r['fix_hint']}")
            print(f"Diagnostics saved to: {res.get('diagnostics_path')}")
        if not res["ok"]:
            sys.exit(1)
        return

    # Walkthrough summary mode (no --install / --launch flags)
    if a.json:
        print(json.dumps({"inspection": insp, "recommendation": rec}, indent=2, ensure_ascii=False))
        return
    cmd_doctor(argparse.Namespace(root=getattr(a, "root", None), db=getattr(a, "db", None), vault=a.vault, json=False, strict=False))
    print("\nNext Steps:")
    print(f"  1) Install missing defaults:  okv onboard --vault \"{vp or '<VAULT_DIR>'}\" --install auto")
    print(f"  2) Launch with best model:    okv onboard --vault \"{vp or '<VAULT_DIR>'}\" --agent coordinator --launch")
    print(f"  3) Open guided Web UI:        okv serve --vault \"{vp or '<VAULT_DIR>'}\"  (open Machine Setup tab)")


def cmd_archive_sync(a: argparse.Namespace) -> None:
    from .archive_org import list_archive_collections, sync_archive_collection

    p = _paths(a)
    vp = Path(a.vault).expanduser() if a.vault else None
    cols = list_archive_collections(catalog_file=p["catalog"], vault_dir=vp)
    if a.list or (not a.id and not a.all):
        if a.json:
            print(json.dumps({"collections": cols}, indent=2, ensure_ascii=False))
            return
        print(f"Internet Archive Public-Domain Subset Collections ({len(cols)}):")
        for c in cols:
            loc = f" | on disk: {c['local_items']} files ({c['local_human']})" if vp else ""
            print(f"  {c['id']:<30} {c['collection']:<32} cap={c['default_max_gb']:>5.1f} GiB  ({c['category']}){loc}")
        print("\nSync one:  okv archive-sync --id ia-folkscanomy-agriculture --vault <VAULT_DIR> [--dry-run]")
        print("Sync all:  okv archive-sync --all --vault <VAULT_DIR> [--max-items 200]")
        return

    if not vp:
        sys.exit("--vault is required when syncing Internet Archive collections.")
    targets = [c["id"] for c in cols] if a.all else [x.strip() for chunk in (a.id or []) for x in chunk.split(",") if x.strip()]
    reports = []
    for tid in targets:
        rep = sync_archive_collection(
            tid,
            vp,
            catalog_file=p["catalog"],
            max_gb=a.max_gb,
            max_items=int(a.max_items or 120),
            dry_run=bool(a.dry_run),
            verify=not a.no_verify,
            on_log=None if a.json else (lambda m: print(" ", m)),
        )
        reports.append(rep)
        if not a.json:
            print(
                f"[{rep['collection']}] downloaded={rep['downloaded']} skipped={rep['skipped']} "
                f"failed={rep['failed']} total={rep['total_human']} -> {rep['dest_dir']}"
            )
    if a.json:
        print(json.dumps({"reports": reports}, indent=2, ensure_ascii=False))


def cmd_3d_sync(a: argparse.Namespace) -> None:
    from .models_3d import list_3d_collections, sync_3d_collection

    p = _paths(a)
    vp = Path(a.vault).expanduser() if a.vault else None
    cols = list_3d_collections(catalog_file=p["catalog"], vault_dir=vp)
    if a.list or (not a.id and not a.all):
        if a.json:
            print(json.dumps({"collections": cols}, indent=2, ensure_ascii=False))
            return
        print(f"Syncable 3D Model Collections ({len(cols)}):")
        for c in cols:
            if vp:
                sup = "SUPPORTED" if c["drive_supports"] else "SKIP (low space)"
                loc = f" | {sup} | on disk: {c['local_items']} ({c['local_human']}) | cap={c['effective_max_gb']:.1f} GiB"
            else:
                loc = f" | default cap={c['default_max_gb']:.1f} GiB (min free {c['min_free_gb']:.1f} GiB)"
            print(f"  {c['id']:<32} [{c['provider']:<14}]{loc}")
        print("\nSync one:  okv 3d-sync --id 3d-polyhaven-cc0-models --vault <VAULT_DIR> [--dry-run]")
        print("Sync all:  okv 3d-sync --all --vault <VAULT_DIR>  (auto-checks drive capacity & 5% headroom)")
        return

    if not vp:
        sys.exit("--vault is required when syncing 3D model collections.")
    targets = [c["id"] for c in cols] if a.all else [x.strip() for chunk in (a.id or []) for x in chunk.split(",") if x.strip()]
    reports = []
    for tid in targets:
        rep = sync_3d_collection(
            tid,
            vp,
            catalog_file=p["catalog"],
            max_gb=a.max_gb,
            max_items=a.max_items,
            dry_run=bool(a.dry_run),
            verify=not a.no_verify,
            on_log=None if a.json else (lambda m: print(" ", m)),
        )
        reports.append(rep)
        if not a.json:
            if rep.get("skipped_capacity"):
                print(f"[{tid}] SKIPPED: {rep.get('reason')}")
            else:
                print(
                    f"[{rep.get('provider', tid)}] downloaded={rep.get('downloaded', 0)} skipped={rep.get('skipped', 0)} "
                    f"failed={rep.get('failed', 0)} total={rep.get('total_human', '0 B')} -> {rep.get('dest_dir', '')}"
                )
    if a.json:
        print(json.dumps({"reports": reports}, indent=2, ensure_ascii=False))


def cmd_resilience_sync(a: argparse.Namespace) -> None:
    from .resilience_sync import list_resilience_collections, sync_resilience_collection

    p = _paths(a)
    vp = Path(a.vault).expanduser() if a.vault else None
    cols = list_resilience_collections(catalog_file=p["catalog"], vault_dir=vp)
    if a.list or (not a.id and not a.all):
        if a.json:
            print(json.dumps({"collections": cols}, indent=2, ensure_ascii=False))
            return
        print(f"Auto-Syncable Resilience & Open-Education Collections ({len(cols)}):")
        for c in cols:
            if vp:
                sup = "SUPPORTED" if c["drive_supports"] else "SKIP (low space)"
                loc = f" | {sup} | on disk: {c['local_items']} ({c['local_human']}) | cap={c['default_max_gb']:.1f} GiB"
            else:
                loc = f" | default cap={c['default_max_gb']:.1f} GiB (min free {c['min_free_gb']:.1f} GiB)"
            print(f"  {c['id']:<28} [{c['provider']:<14}]{loc}")
        print("\nSync one:  okv resilience-sync --id hesperian-health-guides --vault <VAULT_DIR> [--dry-run]")
        print("Sync all:  okv resilience-sync --all --vault <VAULT_DIR>")
        return

    if not vp:
        sys.exit("--vault is required when syncing resilience/open-education collections.")
    targets = [c["id"] for c in cols] if a.all else [x.strip() for chunk in (a.id or []) for x in chunk.split(",") if x.strip()]
    reports = []
    for tid in targets:
        rep = sync_resilience_collection(
            tid,
            vp,
            catalog_file=p["catalog"],
            max_gb=a.max_gb,
            max_items=a.max_items,
            include_pdfs=False if a.no_pdfs else None,
            dry_run=bool(a.dry_run),
            verify=not a.no_verify,
            on_log=None if a.json else (lambda m: print(" ", m)),
        )
        reports.append(rep)
        if not a.json:
            if rep.get("skipped_capacity"):
                print(f"[{tid}] SKIPPED: {rep.get('reason')}")
            else:
                print(
                    f"[{rep.get('provider', tid)}] downloaded={rep.get('downloaded', 0)} skipped={rep.get('skipped', 0)} "
                    f"failed={rep.get('failed', 0)} total={rep.get('total_human', '0 B')} -> {rep.get('dest_dir', '')}"
                )
    if a.json:
        print(json.dumps({"reports": reports}, indent=2, ensure_ascii=False))


def cmd_media_sync(a: argparse.Namespace) -> None:
    from .media_sync import list_media_collections, sync_media_collection

    p = _paths(a)
    vp = Path(a.vault).expanduser() if a.vault else None
    cols = list_media_collections(catalog_file=p["catalog"], vault_dir=vp, media_kind=a.kind or None)
    if a.list or (not a.id and not a.all):
        if a.json:
            print(json.dumps({"collections": cols}, indent=2, ensure_ascii=False))
            return
        print(f"Auto-Syncable Audio & Visual Collections ({len(cols)}):")
        for c in cols:
            if vp:
                sup = "SUPPORTED" if c["drive_supports"] else "SKIP (low space)"
                loc = f" | {sup} | on disk: {c['local_items']} ({c['local_human']}) | cap={c['effective_max_gb']:.1f} GiB"
            else:
                loc = f" | default cap={c['default_max_gb']:.1f} GiB (min free {c['min_free_gb']:.1f} GiB)"
            print(f"  {c['id']:<32} [{c['media_kind']:<5}/{c['provider']:<17}]{loc}")
        print("\nSync one:  okv media-sync --id librivox-curated-audio --vault <VAULT_DIR> [--dry-run]")
        print("Sync all:  okv media-sync --all [--kind audio|image] --vault <VAULT_DIR>")
        return

    if not vp:
        sys.exit("--vault is required when syncing audio/visual collections.")
    targets = [c["id"] for c in cols] if a.all else [x.strip() for chunk in (a.id or []) for x in chunk.split(",") if x.strip()]
    reports = []
    for tid in targets:
        rep = sync_media_collection(
            tid, vp,
            catalog_file=p["catalog"],
            max_gb=a.max_gb,
            max_items=a.max_items,
            dry_run=bool(a.dry_run),
            verify=not a.no_verify,
            on_log=None if a.json else (lambda m: print(" ", m)),
        )
        reports.append(rep)
        if not a.json:
            if rep.get("skipped_capacity"):
                print(f"[{tid}] SKIPPED: {rep.get('reason')}")
            else:
                print(
                    f"[{rep.get('provider', tid)}] downloaded={rep.get('downloaded', 0)} skipped={rep.get('skipped', 0)} "
                    f"failed={rep.get('failed', 0)} total={rep.get('total_human', '0 B')} -> {rep.get('dest_dir', '')}"
                )
    if a.json:
        print(json.dumps({"reports": reports}, indent=2, ensure_ascii=False))


def cmd_bulk_sync(a: argparse.Namespace) -> None:
    from .bulk_sync import list_bulk_collections, sync_bulk_collection

    p = _paths(a)
    vp = Path(a.vault).expanduser() if a.vault else None
    cols = list_bulk_collections(catalog_file=p["catalog"], vault_dir=vp)
    if a.list or (not a.id and not a.all):
        if a.json:
            print(json.dumps({"collections": [{k: v for k, v in c.items() if k != "entry"} for c in cols]}, indent=2, ensure_ascii=False))
            return
        print(f"Auto-Syncable Bulk Science, Map, Courseware & Dev Collections ({len(cols)}):")
        for c in cols:
            if vp:
                sup = "SUPPORTED" if c["drive_supports"] else "SKIP (low space)"
                loc = f" | {sup} | on disk: {c['local_items']} ({c['local_human']}) | cap={c['effective_max_gb']:.1f} GiB"
            else:
                loc = f" | default cap={c['default_max_gb']:.1f} GiB (min free {c['min_free_gb']:.1f} GiB)"
            print(f"  {c['id']:<30} [{c['provider']:<14}]{loc}")
        print("\nSync one:  okv bulk-sync --id mit-ocw-archive --vault <VAULT_DIR> [--dry-run]")
        print("Sync all:  okv bulk-sync --all --vault <VAULT_DIR>")
        return

    if not vp:
        sys.exit("--vault is required when syncing bulk collections.")
    targets = [c["id"] for c in cols] if a.all else [x.strip() for chunk in (a.id or []) for x in chunk.split(",") if x.strip()]
    reports = []
    for tid in targets:
        rep = sync_bulk_collection(
            tid, vp,
            catalog_file=p["catalog"],
            max_gb=a.max_gb,
            max_items=a.max_items,
            dry_run=bool(a.dry_run),
            verify=not a.no_verify,
            on_log=None if a.json else (lambda m: print(" ", m)),
        )
        reports.append(rep)
        if not a.json:
            if rep.get("skipped_capacity"):
                print(f"[{tid}] SKIPPED: {rep.get('reason')}")
            else:
                print(
                    f"[{rep.get('provider', tid)}] downloaded={rep.get('downloaded', 0)} skipped={rep.get('skipped', 0)} "
                    f"failed={rep.get('failed', 0)} total={rep.get('total_human', '0 B')} -> {rep.get('dest_dir', '')}"
                )
    if a.json:
        print(json.dumps({"reports": reports}, indent=2, ensure_ascii=False))


def cmd_voice(a: argparse.Namespace) -> None:
    from .voice import discover_voice_stack, speak_offline_text, transcribe_offline_audio

    vp = Path(a.vault).expanduser() if a.vault else None
    if a.speak:
        res = speak_offline_text(a.speak, vp, voice_hint=a.voice or "")
    elif a.transcribe:
        res = transcribe_offline_audio(a.transcribe, vp, model_hint=a.model or "")
    else:
        res = discover_voice_stack(vp)
    if a.json:
        print(json.dumps(res, indent=2, ensure_ascii=False))
        return
    if a.speak:
        print(f"TTS: {res.get('wav_path')} ({res.get('size_human', '')})" if res.get("ok") else f"TTS error: {res.get('error')}")
    elif a.transcribe:
        print(res.get("transcript") if res.get("ok") else f"STT error: {res.get('error')}")
    else:
        stt, tts = res["stt"], res["tts"]
        print(f"Offline Voice AI Stack ({vp or 'host PATH'}):")
        print(f"  STT (whisper.cpp): ready={stt['ready']} binary={stt['binary'] or 'none'} models={len(stt['models'])}")
        print(f"  TTS (piper):       ready={tts['ready']} binary={tts['binary'] or 'none'} voices={len(tts['voices'])}")


def cmd_vector_index(a: argparse.Namespace) -> None:
    from .vector_db import default_vector_db_path, index_vault_vectors

    p = _paths(a)
    vp = Path(a.vault).expanduser() if a.vault else None
    if not vp or not vp.exists():
        sys.exit("--vault must point to an existing vault directory.")
    dbp = Path(a.db).expanduser() if getattr(a, "db", None) else default_vector_db_path(vp)
    topics = None
    kiwix_url = None
    if a.seed_kiwix:
        kiwix_url = f"http://127.0.0.1:{a.kiwix_port}"
        topics = [t.strip() for t in (a.topics or "").split(",") if t.strip()] or [
            "mushroom", "medicinal herbs", "first aid wound", "edible plants",
            "bird anatomy", "tree leaf", "car engine brake", "solar panel",
            "knots", "human anatomy", "galaxy nebula", "honeybee",
        ]
    res = index_vault_vectors(
        vp,
        db_path=dbp,
        catalog_file=p["catalog"],
        kiwix_url=kiwix_url,
        seed_zim_topics=topics,
        max_images=a.max_images,
        max_texts=a.max_texts,
        incremental=bool(getattr(a, "incremental", False)),
    )
    if a.json:
        print(json.dumps(res, indent=2, ensure_ascii=False))
        return
    print(f"Vector DB indexed ({res['vector_engine']} · {res['vector_dim']}d · {res['elapsed_ms']} ms · zero-LLM):")
    print(f"  DB:            {res['db_path']}")
    print(f"  Images:        {res['total_images']:,} total ({res['image_vectors']:,} dense vectors) -> {res['images_by_source']}")
    print(f"  Texts & Audio: {res['text_vectors']:,} dense vectors -> {res['texts_by_source']}")
    s2 = res.get("siglip2") or {}
    print(f"  SigLIP2 ONNX:  weights_present={s2.get('weights_present')} runtime_ready={s2.get('ready')} active_mode={s2.get('active_mode')}")


def cmd_vector_search(a: argparse.Namespace) -> None:
    from .vector_db import default_vector_db_path, vector_db_status, vector_search_multimodal

    p = _paths(a)
    vp = Path(a.vault).expanduser() if a.vault else None
    dbp = Path(a.db).expanduser() if getattr(a, "db", None) else default_vector_db_path(vp)
    if a.status or not (a.query or "").strip():
        st = vector_db_status(vp, db_path=dbp)
        if a.json:
            print(json.dumps(st, indent=2, ensure_ascii=False))
            return
        print(f"Vector DB Status ({st['vector_engine']} · Zero-LLM Standalone Mode):")
        print(f"  Images: {st['total_images']:,} ({st['image_vectors']:,} vectors) | Texts: {st['text_vectors']:,} | Audio: {st['audio_vectors']:,}")
        v = st.get("voice") or {}
        print(f"  Voice:  Piper TTS ready={v.get('tts_ready')} ({v.get('default_voice') or 'none'}) | Whisper STT ready={v.get('stt_ready')}")
        if st.get("needs_index"):
            print("  Tip: Run `okv vector-index --vault <VAULT_DIR>` to populate dense vectors.")
        return

    res = vector_search_multimodal(
        a.query,
        vault_dir=vp,
        db_path=dbp,
        catalog_file=p["catalog"],
        kiwix_url=None if a.no_kiwix else f"http://127.0.0.1:{a.kiwix_port}",
        source=a.source or None,
        limit_images=a.limit,
        limit_texts=a.limit,
        limit_audio=0 if a.no_audio else max(1, min(a.limit, 6)),
        include_audio=not a.no_audio,
        live_kiwix_fallback=not a.no_kiwix,
    )
    tts_res = None
    if a.speak and vp:
        from .voice import speak_offline_text
        tts_res = speak_offline_text(res.get("spoken_summary") or "", vp, voice_hint=a.voice or "")
        res["tts"] = tts_res

    if a.json:
        print(json.dumps(res, indent=2, ensure_ascii=False))
        return

    c = res["counts"]
    print(f"Multimodal Vector Search for \"{res['query']}\" ({res['elapsed_ms']} ms · LLM required: NO):")
    print(f"  Found: {c['images']} image(s), {c['texts']} relevant text(s), {c['audio']} audio track(s)")
    if res["images"]:
        print("\nImages:")
        for im in res["images"]:
            sc = f" sim={im['vector_score']:.2f}" if im.get("vector_score") else ""
            print(f"  [{im.get('source_kind', 'local')}{sc}] {im.get('title') or 'Image'} -> {im.get('path_or_url', '')}")
            if im.get("paired_texts"):
                pt = im["paired_texts"][0]
                print(f"      -> paired text: [{pt['source_kind']}] {pt['title']}")
    if res["texts"]:
        print("\nRelevant Texts & Manuals:")
        for tx in res["texts"]:
            sc = f" sim={tx['vector_score']:.2f}" if tx.get("vector_score") else ""
            print(f"  [{tx.get('source_kind', 'text')}{sc}] {tx.get('title', '')} ({tx.get('rel_path', '')})")
            if tx.get("snippet"):
                print(f"      {tx['snippet'][:180]}")
    if res["audio"]:
        print("\nAudio / Hear Tracks:")
        for au in res["audio"]:
            print(f"  [{au.get('collection', 'audio')}] {au.get('title', '')} -> {au.get('rel_path', '')}")
    if tts_res:
        print(f"\nSpoken Summary WAV: {tts_res.get('wav_path')} ({tts_res.get('size_human', '')})" if tts_res.get("ok") else f"\nTTS notice: {tts_res.get('error')}")


def cmd_gaps(a: argparse.Namespace) -> None:
    from .gaps import evaluate_gaps, upsert_gap

    p = _paths(a)
    vp = Path(a.vault).expanduser() if a.vault else None
    if a.action == "list":
        res = evaluate_gaps(
            root=p["root"],
            catalog_file=p["catalog"],
            vault_dir=vp,
            status_filter=a.status or None,
            category_filter=a.category or None,
        )
        if a.json:
            print(json.dumps(res, indent=2, ensure_ascii=False))
            return
        c = res["counts"]
        print(f"OKV Workflow Gaps ({c['open']} open, {c['in_progress']} in_progress, {c['filled']} filled · {c['completion_pct']}% filled):")
        for g in res["gaps"]:
            print(f"  [{g['status']:<11}] ({g['priority']:<6} | {g['category']:<9}) {g['id']}: {g['title']}")
            if g.get("summary"):
                print(f"      {g['summary'][:160]}")
        return

    cids = [x.strip() for x in (a.catalog_ids or "").split(",") if x.strip()] if a.catalog_ids is not None else None
    res = upsert_gap(
        gap_id=a.id,
        title=a.title,
        category=a.category,
        status=a.status,
        priority=a.priority,
        summary=a.summary,
        workflow_impact=a.impact,
        how_to_fill=a.how_to_fill,
        catalog_ids=cids,
        root=p["root"],
    )
    if a.json:
        print(json.dumps(res, indent=2, ensure_ascii=False))
        return
    if not res.get("ok"):
        sys.exit(f"Error: {res.get('error')}")
    g = res["gap"]
    print(f"Gap {res['action']}: [{g['status']}] {g['id']} — {g['title']} (saved to {res['gaps_file']})")


def cmd_torrents(a: argparse.Namespace) -> None:
    from .torrents import (
        plan_adaptive_torrents,
        refresh_top_torrents,
        search_top_torrents,
        set_torrent_pin,
        sync_adaptive_torrents,
    )

    p = _paths(a)
    vp = Path(a.vault).expanduser() if a.vault else None

    if a.action == "refresh":
        res = refresh_top_torrents(root=p["root"], include_live_feeds=not a.no_live, write_status=True)
        if a.json:
            print(json.dumps(res, indent=2, ensure_ascii=False))
            return
        print(
            f"Refreshed Top Open Torrents ({res['total_torrents']} items · {res['total_catalog_human']} catalog · "
            f"+{res['academic_torrents_live_added']} live Academic Torrents -> status/torrents.json)"
        )
        return

    if a.action == "list":
        res = search_top_torrents(a.query or "", root=p["root"], category=a.category or None, max_gb=a.max_gb, limit=a.limit)
        if a.json:
            print(json.dumps(res, indent=2, ensure_ascii=False))
            return
        print(f"Top Open Torrents ({res['total_matches']} matches across 8 categories):")
        for t in res["torrents"]:
            print(
                f"  #{t.get('global_rank', '?'):>2} [{t['score']:>5.1f}] ({t['category']:<16} | {t['size_human']:>8} | "
                f"{t['seeders']:>4} seeders) {t['id']} — {t['name'][:62]}"
            )
        return

    if a.action == "pin":
        if not vp:
            sys.exit("--vault is required for `okv torrents pin`.")
        if not a.target:
            sys.exit("Specify a torrent ID to pin/unpin (e.g. `okv torrents pin tor-osm-planet-pbf --vault D:\\...`).")
        res = set_torrent_pin(vp, a.target, pinned=not a.unpin)
        if a.json:
            print(json.dumps(res, indent=2, ensure_ascii=False))
            return
        print(f"{'Pinned' if res.get('pinned') else 'Unpinned'} {a.target} on {vp} (total pinned: {len(res.get('pinned_ids') or [])})")
        return

    if a.action == "plan":
        res = plan_adaptive_torrents(
            vault_dir=vp,
            capacity_gb=a.drive_gb,
            override_pct=a.torrent_pct,
            root=p["root"],
        )
        if a.json:
            print(json.dumps(res, indent=2, ensure_ascii=False))
            return
        pol, sm = res["policy"], res["summary"]
        print(f"Adaptive Top-Torrent Plan ({pol['tier_label']} · {pol['capacity_human']}):")
        print(
            f"  Budget: {pol['torrent_pct']}% -> {pol['effective_budget_human']} (max single: {pol['max_single_human']}, "
            f"max count: {pol['max_count']}, headroom floor: {pol['headroom_floor_human']})"
        )
        print(
            f"  Plan:   {sm['selected_payload_count']} payloads ({sm['planned_payload_human']} = {sm['drive_share_pct']}% of drive) | "
            f"{sm['metadata_only_count']} metadata-only | download={sm['download_count']} upgrade={sm['upgrade_count']} "
            f"keep={sm['keep_count']} prune={sm['prune_count']}"
        )
        for cid, cb in res["by_category"].items():
            print(f"    {cb['title']:<28} ({cb['weight_pct']:>4.1f}%): {cb['planned_count']:>2} items · {cb['planned_human']:>9} / {cb['budget_human']}")
        return

    # action == "sync"
    if not vp:
        sys.exit("--vault is required for `okv torrents sync`.")
    res = sync_adaptive_torrents(
        vp,
        override_pct=a.torrent_pct,
        dry_run=bool(a.dry_run),
        max_items=a.max_items,
        seed_time_minutes=a.seed_time,
        rate_limit=a.rate_limit,
        root=p["root"],
        on_log=None if a.json else (lambda m: print(" ", m)),
    )
    if a.json:
        print(json.dumps(res, indent=2, ensure_ascii=False))
        return
    mb = res.get("metadata_bundle") or {}
    print(f"Metadata index staged: {mb.get('manifest_path')} ({mb.get('entries', 0)} top torrents)")
    if res.get("dry_run"):
        sm = res["plan"]["summary"]
        print(f"Dry-run complete: would download {sm['download_count']}, upgrade {sm['upgrade_count']}, prune {sm['prune_count']} ({sm['download_human']}).")
    else:
        print(f"Sync complete: downloaded={res['downloaded']} upgraded={res['upgraded']} pruned={res['pruned']} failed={res['failed']}")


def cmd_parity(a: argparse.Namespace) -> None:
    from .parity import generate_vault_parity, parity_status, repair_vault_parity, verify_vault_parity

    vp = Path(a.vault).expanduser().resolve() if a.vault else None
    if not vp or not vp.exists():
        sys.exit("--vault must point to an existing vault directory.")
    if a.action == "status":
        res = parity_status(vp)
    elif a.action == "generate":
        res = generate_vault_parity(
            vp,
            targets=a.target or "critical",
            redundancy=a.redundancy,
            max_total_gb=a.max_gb,
            overwrite=bool(a.overwrite),
            on_log=(None if a.json else (lambda m: print(m, flush=True))),
        )
    elif a.action == "verify":
        res = verify_vault_parity(vp)
    elif a.action == "repair":
        res = repair_vault_parity(vp)
    else:
        sys.exit(f"Unknown parity action: {a.action}")
    if a.json:
        print(json.dumps(res, indent=2, ensure_ascii=False))
        return
    print(f"Parity ({a.action}): {json.dumps({k: v for k, v in res.items() if k != 'items' and k != 'results'}, ensure_ascii=False)}")
    if not res.get("ok"):
        sys.exit(1)


def cmd_network(a: argparse.Namespace) -> None:
    """Offline LAN sharing, adaptive setup wizard, users/groups/profiles/devices, QR pairing, firewall & backup."""
    from .lan_auth import LANAccessStore
    from .lan_setup import (
        build_lan_config,
        discover_local_interfaces,
        generate_caddyfile,
        generate_firewall_scripts,
        generate_join_card_assets,
        generate_lan_launchers,
        get_adaptive_lan_questions,
        load_lan_config,
        primary_lan_ip,
        save_lan_config,
    )
    from .onboarding import inspect_host_system
    from .qr import qr_ascii

    vp = Path(a.vault).expanduser().resolve() if getattr(a, "vault", None) else find_root()
    action = a.action

    if action == "status":
        store = LANAccessStore(vp)
        cfg = load_lan_config(vp)
        devs = store.list_devices()
        users = store.list_users()
        out = {
            "vault": str(vp),
            "primary_ip": primary_lan_ip(),
            "interfaces": discover_local_interfaces(),
            "has_admin": store.has_admin(),
            "config": cfg,
            "counts": {
                "users": len(users),
                "groups": len(store.list_groups()),
                "profiles": len(store.list_profiles()),
                "devices_active": sum(1 for d in devs if d["status"] == "active"),
                "devices_pending": sum(1 for d in devs if d["status"] == "pending_approval"),
                "devices_total": len(devs),
            },
        }
        if a.json:
            print(json.dumps(out, indent=2)); return
        print(f"OKV LAN Sharing Status ({vp})")
        print(f"  Primary LAN IP : {out['primary_ip'] or 'none detected'}")
        print(f"  Access Mode    : {cfg['access_mode']} (kiosk={'ON' if cfg['kiosk_mode'] else 'OFF'})")
        print(f"  TLS / Ports    : {cfg['tls_mode']} (HTTPS :{cfg['https_port']} / HTTP :{cfg['http_port']})")
        print(f"  Admin Booted   : {'yes' if out['has_admin'] else 'NO — run `okv network setup` or create admin user'}")
        print(f"  Identities     : {out['counts']['users']} user(s) · {out['counts']['groups']} group(s) · {out['counts']['devices_active']} active / {out['counts']['devices_pending']} pending device(s)")
        return

    if action == "setup":
        hi = inspect_host_system()
        cfg = load_lan_config(vp)
        if a.json:
            print(json.dumps(get_adaptive_lan_questions(cfg, host_info=hi, vault_dir=vp), indent=2)); return
        answers = dict(cfg)
        if sys.stdin.isatty() and not getattr(a, "yes", False):
            print("=== Offline Knowledge Vault — Adaptive LAN Setup Wizard ===")
            for _round in range(8):
                qdata = get_adaptive_lan_questions(answers, host_info=hi, vault_dir=vp)
                step = qdata["steps"][_round]
                print(f"\n[{step['step']}/8] {step['title']}\n    {step['subtitle']}")
                opts = step["options"]
                for idx, o in enumerate(opts, start=1):
                    b = f" [{o['badge']}]" if o.get("badge") else ""
                    print(f"  {idx}) {o['label']}{b} — {o['desc']}")
                raw = input(f"Select ({'comma-list' if step['input'] == 'multi_buttons' else 'number'}, Enter=keep default): ").strip()
                if raw:
                    try:
                        if step["input"] == "multi_buttons":
                            picked = [opts[int(x.strip()) - 1]["value"] for x in raw.split(",") if x.strip()]
                            if picked:
                                answers[step["id"]] = picked
                        else:
                            answers[step["id"]] = opts[int(raw) - 1]["value"]
                    except Exception:
                        print("  (keeping default)")
        final_cfg = build_lan_config(answers, host_info=hi)
        cfg_p = save_lan_config(vp, final_cfg)
        files = generate_lan_launchers(vp, final_cfg)
        card = generate_join_card_assets(vp, final_cfg)
        print(f"Saved LAN config: {cfg_p}")
        print(f"Generated Caddyfile: {files['caddyfile']}")
        print(f"Generated Launchers: {files['windows_launcher']} | {files['unix_launcher']}")
        print(f"Generated Firewall : {files['firewall_windows']} | {files['firewall_linux']}")
        print(f"Generated Join Card: {card['pdf_path']} | {card['svg_path']} | {card['png_path']}")
        return

    if action == "serve":
        cfg = load_lan_config(vp)
        from .server import serve_forever
        serve_forever(root=find_root(), vault_dir=vp, port=int(a.port or cfg.get("http_port") or 8765), lan=True, open_browser=False)
        return

    if action == "groups":
        grps = LANAccessStore(vp).list_groups()
        if a.json:
            print(json.dumps(grps, indent=2)); return
        for g in grps:
            print(f"  {g['id']:14s} -> profile={g['profile_id']:18s} users={g['user_count']} active_devices={g['device_count']} | {g['name']}")
        return

    if action == "profiles":
        profs = LANAccessStore(vp).list_profiles()
        if a.json:
            print(json.dumps(profs, indent=2)); return
        for p in profs:
            print(f"  {p['id']:18s} rating={p['content_rating']:6s} db={p['db_access']:13s} ai={p['model_track']:20s} mcp={p['mcp_scope']:11s} kiwix={p['allow_kiwix']}")
        return

    if action == "users":
        store = LANAccessStore(vp)
        sub_act = (a.target or "list").lower()
        if sub_act == "add":
            if not a.username or not a.password:
                raise SystemExit("Usage: okv network users add --username <name> --password <pw> [--groups adults] [--vault <dir>]")
            grps = [x.strip() for x in (a.groups or "adults").split(",") if x.strip()]
            u = store.create_user(a.username, a.password, display_name=a.label or a.username, groups=grps)
            if a.json:
                print(json.dumps(u, indent=2)); return
            print(f"Created user '{u['username']}' groups={u['groups']}\n  One-time recovery code: {u['recovery_code']}")
            return
        users = store.list_users()
        if a.json:
            print(json.dumps(users, indent=2)); return
        for u in users:
            print(f"  {u['username']:16s} [{u['status']:9s}] groups={','.join(u['groups'])} profile={u['effective_profile_id']}")
        return

    if action == "devices":
        store = LANAccessStore(vp)
        if a.target and a.status:
            d = store.set_device_status(a.target, a.status, rotate_token=bool(a.rotate_token))
            if a.json:
                print(json.dumps(d, indent=2)); return
            print(f"Updated device {d['id']} ({d['name']}) -> {d['status']}")
            if d.get("new_device_token"):
                print(f"  New Bearer token: {d['new_device_token']}")
            return
        devs = store.list_devices()
        if a.json:
            print(json.dumps(devs, indent=2)); return
        for d in devs:
            print(f"  {d['id']:16s} [{d['status']:16s}] {d['name']:22s} group={d['group_id']:12s} ip={d['last_ip'] or '-'}")
        return

    if action == "pair":
        store = LANAccessStore(vp)
        cfg = load_lan_config(vp)
        inv = store.create_invite(
            label=a.label or "Household Device",
            group_id=a.group or "adults",
            auto_approve=bool(a.auto_approve),
            ttl_minutes=int(a.ttl_minutes or 60),
            max_uses=int(a.max_uses or 1),
        )
        ip = primary_lan_ip() or "192.168.1.50"
        tls_on = str(cfg.get("tls_mode") or "caddy_8443") != "plain_http_only"
        port = int(cfg.get("https_port") or 8443) if tls_on else int(cfg.get("http_port") or 8765)
        url = f"{'https' if tls_on else 'http'}://{ip}:{port}/#network?pair={inv['code']}"
        inv["join_url"] = url
        if a.json:
            print(json.dumps(inv, indent=2)); return
        print(f"Invite created: PIN={inv['pin']} | Group={inv['group_id']} | Auto-Approve={inv['auto_approve']} | Expires={inv['expires_at']}")
        print(f"URL: {url}\n")
        print(qr_ascii(url))
        return

    if action == "audit":
        evs = LANAccessStore(vp).list_audit(limit=int(a.limit or 50), event_filter=a.query or "")
        if a.json:
            print(json.dumps(evs, indent=2)); return
        for e in evs:
            print(f"  {e['ts']} [{e['outcome']:6s}] {e['event']:20s} user={e['actor_user'] or e['actor_device'] or '-'} ip={e['client_ip'] or '-'} {e['detail']}")
        return

    if action == "firewall":
        fw = generate_firewall_scripts(load_lan_config(vp))
        if a.json:
            print(json.dumps(fw, indent=2)); return
        print("=== Windows PowerShell ===\n" + fw["windows_ps1"])
        print("=== Linux UFW ===\n" + fw["linux_ufw_sh"])
        print("=== macOS ===\n" + fw["macos_notes"])
        return

    if action == "caddyfile":
        txt = generate_caddyfile(load_lan_config(vp))
        if a.json:
            print(json.dumps({"caddyfile": txt}, indent=2)); return
        print(txt)
        return

    if action == "join-card":
        card = generate_join_card_assets(vp, load_lan_config(vp))
        if a.json:
            print(json.dumps(card, indent=2)); return
        print(f"Join card written:\n  PDF: {card['pdf_path']}\n  SVG: {card['svg_path']}\n  PNG: {card['png_path']}")
        return

    if action == "export":
        if not a.passphrase:
            raise SystemExit("Supply --passphrase <6+ chars> for encrypted backup export")
        env = LANAccessStore(vp).export_encrypted_backup(a.passphrase)
        out_p = Path(a.out) if a.out else (vp / "lan" / "okv-access-backup.enc.json")
        out_p.parent.mkdir(parents=True, exist_ok=True)
        out_p.write_text(json.dumps(env, indent=2), encoding="utf-8")
        print(f"Encrypted access backup saved -> {out_p}")
        return

    if action == "import":
        if not a.target or not a.passphrase:
            raise SystemExit("Usage: okv network import <backup.json> --passphrase <pw> --vault <dir>")
        env = json.loads(Path(a.target).read_text(encoding="utf-8"))
        res = LANAccessStore(vp).import_encrypted_backup(env, a.passphrase)
        print(json.dumps(res, indent=2) if a.json else f"Imported access backup: {res}")


def cmd_autostart(a: argparse.Namespace) -> None:
    exe = sys.executable if getattr(sys, "frozen", False) else f'"{sys.executable}" -m okv.cli'
    info = generate_autostart_files(exe)
    if a.action == "install":
        tp = Path(info["target_path"])
        tp.parent.mkdir(parents=True, exist_ok=True)
        tp.write_text(info["content"], encoding="utf-8")
        print(f"Installed autostart watcher at: {tp}\n{info['instructions']}")
    else:
        print(f"Target: {info['target_path']}\n{info['instructions']}\n\n{info['content']}")


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="okv",
        description=f"Offline Knowledge Vault v{__version__} — cross-platform CLI, database, AI harness & web app.",
    )
    p.add_argument("--version", action="version", version=f"okv {__version__}")
    p.add_argument("--root", help="override OKV root directory containing catalog.yaml")
    p.add_argument("--db", help="override SQLite vault.db path")
    sub = p.add_subparsers(dest="cmd", required=True)

    def add_db_opt(sp):
        sp.add_argument("--db", default=argparse.SUPPRESS, help="override SQLite vault.db path")
        sp.add_argument("--root", default=argparse.SUPPRESS, help="override OKV root directory")

    def add_sel(sp):
        sp.add_argument("--id", action="append", help="entry id(s), comma separated; repeatable")
        sp.add_argument("--tier", "--kit", dest="tier", type=kit_arg, metavar="KIT", help="2gb, 64, 256, 1tb, 4tb")
        sp.add_argument("--category", help="filter by category slug")

    def add_query(sp):
        add_sel(sp)
        add_db_opt(sp)
        sp.add_argument("query", nargs="?", default="", help="search text (supports quotes & AND/OR/NOT in SQLite FTS5 mode)")
        sp.add_argument("--direct", action="store_true", help="search catalog directly without installing/using vault.db")
        sp.add_argument("--format-filter", dest="format_filter", help="normalized format (zim, gguf, pmtiles, osm.pbf, pdf...)")
        sp.add_argument("--license", help="license family filter")
        sp.add_argument("--cadence", help="cadence bucket filter (Daily, Weekly, Monthly, Quarterly, FROZEN...)")
        sp.add_argument("--tag", help="tag filter")
        sp.add_argument("--max-gb", type=float, help="maximum size in decimal GB")
        sp.add_argument("--downloadable", action="store_true", help="only auto-downloadable entries")
        sp.add_argument("--sort", default="relevance", choices=["relevance", "name", "size_asc", "size_desc", "newest", "oldest", "fastest", "due"])
        sp.add_argument("--limit", type=int, default=200)
        sp.add_argument("--local", help="vault directory to check local download status")

    s = sub.add_parser("list", help="list catalog entries"); add_sel(s); s.set_defaults(fn=cmd_list)
    s = sub.add_parser("plan", help="disk-usage planner"); add_sel(s)
    s.add_argument("--disk-gb", type=float); s.add_argument("-v", "--verbose", action="store_true"); s.set_defaults(fn=cmd_plan)
    s = sub.add_parser("validate", help="validate catalog.yaml schema"); s.set_defaults(fn=cmd_validate)

    s = sub.add_parser("check", help="resolve newest live snapshots"); add_sel(s)
    s.add_argument("--local", help="vault directory")
    s.add_argument("--json"); s.add_argument("--status-md"); s.add_argument("--history"); s.add_argument("--metrics")
    s.add_argument("--workers", type=int, default=8); s.add_argument("--fail-on-error", action="store_true")
    s.add_argument("-v", "--verbose", action="store_true"); s.set_defaults(fn=cmd_check)

    s = sub.add_parser("sync-catalog", help="auto-update catalog.yaml to verified latest upstream snapshots")
    s.add_argument("--workers", type=int, default=8); s.add_argument("--dry-run", action="store_true")
    s.add_argument("--from-status", help="use an existing status.json instead of live HTTP checks")
    s.add_argument("--build-site", action="store_true", help="also rebuild static GitHub Pages site/")
    s.add_argument("--summary-json", help="write sync summary JSON"); s.set_defaults(fn=cmd_sync_catalog)

    s = sub.add_parser("db", help="manage SQLite FTS5 vault database"); add_db_opt(s)
    s.add_argument("action", choices=["build", "status", "remove"])
    s.add_argument("--vault", action="append", help="vault directory to index local files & docs")
    s.add_argument("--no-docs", action="store_true", help="skip local document text indexing"); s.set_defaults(fn=cmd_db)

    s = sub.add_parser("search", help="search vault via SQLite FTS5 or --direct no-DB mode"); add_query(s)
    s.add_argument("--links", action="store_true", help="print all extracted URLs per item")
    s.add_argument("--relations", action="store_true", help="include cross-item relations in JSON")
    s.add_argument("--json", action="store_true"); s.set_defaults(fn=cmd_search)

    s = sub.add_parser("links", help="pull all matching links across catalog entries"); add_query(s)
    s.add_argument("--link-type", help="comma-separated link types (primary,checksum,metalink,torrent,repository,directory)")
    s.add_argument("--format", default="txt", choices=["txt", "raw", "json", "aria2"])
    s.add_argument("--out", "-o", help="output file path"); s.set_defaults(fn=cmd_links)

    s = sub.add_parser("export", help="export search results to PDF, PNG image, SVG, CSV, JSON, Markdown, TXT, or aria2"); add_query(s)
    s.add_argument("--format", "-f", required=True, choices=["pdf", "png", "svg", "csv", "json", "md", "txt", "aria2"])
    s.add_argument("--out", "-o", required=True, help="output file path")
    s.add_argument("--title", help="report header title"); s.set_defaults(fn=cmd_export)

    s = sub.add_parser("drives", help="list available Windows/Linux drives & existing vaults")
    s.add_argument("--json", action="store_true"); s.set_defaults(fn=cmd_drives)

    s = sub.add_parser("download", help="download verified entries & stage Win/Linux portable runtime"); add_sel(s)
    s.add_argument("--dest", required=True); s.add_argument("--dry-run", action="store_true")
    s.add_argument("--force", action="store_true"); s.add_argument("--redownload", action="store_true")
    s.add_argument("--no-verify", action="store_true"); s.add_argument("--prune", action="store_true")
    s.add_argument("--with-runtimes", action="store_true", help="also include Windows & Linux kiwix-tools + llama.cpp")
    s.add_argument("--no-stage", action="store_true", help="skip staging Win/Linux launchers, vault.db & fallback UI")
    s.add_argument("--engine", default="auto", choices=["auto", "python"]); s.set_defaults(fn=cmd_download)

    s = sub.add_parser("wizard", help="guided first-run drive setup wizard (terminal or --web)")
    s.add_argument("--web", action="store_true", help="open Setup Wizard in your web browser")
    s.add_argument("--port", type=int, default=8765); s.add_argument("--browser"); s.set_defaults(fn=cmd_wizard)

    s = sub.add_parser("watch", help="watch for reconnected OKV drives (smart auto-sync) & new blank drives")
    s.add_argument("--interval", type=float, default=4.0)
    s.add_argument("--refresh-hours", type=float, default=6.0, help="periodically re-check already-connected drives for newer AI models (0 to disable)")
    s.add_argument("--auto-update", action="store_true", help="automatically repair, update, upgrade models & pull new repo items on plug-in")
    s.add_argument("--sync-remote", action="store_true", help="fetch latest catalog/status from GitHub when drive connects")
    s.add_argument("--check-now", action="store_true", help="also evaluate already-mounted vaults at startup")
    s.set_defaults(fn=cmd_watch)

    s = sub.add_parser("sync", help="smart capacity-aware reconcile for any vault drive (repair missing, update, upgrade AI models, pull new repo items)")
    s.add_argument("--dest", required=True, help="vault directory to synchronize")
    s.add_argument("--dry-run", action="store_true", help="preview prioritized sync plan without downloading")
    s.add_argument("--max-gb", type=float, help="override per-drive maximum allocation cap in GB")
    s.add_argument("--no-new-items", action="store_true", help="do not pull newly added repo items")
    s.add_argument("--no-model-upgrades", action="store_true", help="do not replace or add newer AI models")
    s.add_argument("--models-only", action="store_true", help="only update/upgrade registered AI models (removing previous versions if space is tight)")
    s.add_argument("--no-verify", action="store_true", help="skip hash verification")
    s.add_argument("--sync-remote", action="store_true", help="refresh catalog/status from GitHub before planning")
    s.add_argument("--json", action="store_true"); s.set_defaults(fn=cmd_sync)

    s = sub.add_parser("stage", help="stage portable Win/Linux launchers, SQLite DB & browser fallback onto a drive"); add_sel(s)
    s.add_argument("--dest", required=True)
    s.add_argument("--no-db", action="store_true"); s.add_argument("--no-fallback", action="store_true")
    s.add_argument("--no-auto-update", action="store_true"); s.set_defaults(fn=cmd_stage)

    s = sub.add_parser("verify", help="re-hash local files in a vault"); s.add_argument("--dest", required=True); s.set_defaults(fn=cmd_verify)
    s = sub.add_parser("clean", help="remove orphaned .part/.tmp files and untracked/superseded dataset archives in a vault")
    s.add_argument("--dest", required=True, help="vault directory to clean")
    s.add_argument("--dry-run", action="store_true", help="list orphaned files without deleting them")
    s.add_argument("--parts-only", action="store_true", help="only remove orphaned .part/.tmp/.aria2 files")
    s.add_argument("--prune-unselected", action="store_true", help="also delete files whose IDs were removed from .okv-manifest.json")
    s.add_argument("--keep-active-parts", action="store_true", help="keep .part files for incomplete non-superseded items")
    s.add_argument("--json", action="store_true"); s.set_defaults(fn=cmd_clean)
    s = sub.add_parser("library", help="build Kiwix library.xml for *.zim files"); s.add_argument("--dest", required=True); s.add_argument("--out"); s.set_defaults(fn=cmd_library)

    s = sub.add_parser("ai", help="offline AI agent harness (llama.cpp GGUF / Ollama + per-model custom skills & DB tools)"); add_db_opt(s)
    s.add_argument("action", choices=["status", "start", "stop", "chat", "recommend"])
    s.add_argument("--vault", help="vault directory holding ai/*.gguf & runtime/")
    s.add_argument("--model", help="path to .gguf file or ollama://<tag>")
    s.add_argument("--profile", "--model-profile", dest="profile", help="catalog model profile id (e.g. llm-gemma3-270m-gguf, llm-qwen35-2b-gguf)")
    s.add_argument("--tier", "--kit", dest="tier", type=kit_arg, metavar="KIT", help="override kit scope (2gb, 64, 256, 1tb, 4tb)")
    s.add_argument("--skill", action="append", help="pin skill_id/entry_id(s), comma separated")
    s.add_argument("--prompt", "-p", help="single prompt for `ai chat`")
    s.add_argument("--show-trace", action="store_true", help="print activated skills & executed tool calls")
    s.add_argument("--json", action="store_true", help="output full JSON trace for `ai chat`")
    s.add_argument("--port", type=int, default=8089); s.add_argument("--ctx", type=int, default=4096)
    s.add_argument("--free-gb", type=float, default=1.0, help="free GB for `ai recommend`")
    s.add_argument("--no-rag", action="store_true", help="disable vault RAG & tool pre-routing"); s.set_defaults(fn=cmd_ai)

    s = sub.add_parser("skills", help="inspect, route & build custom per-model agent SKILL.md packs"); add_db_opt(s)
    s.add_argument("action", choices=["profiles", "list", "show", "match", "build"])
    s.add_argument("target", nargs="?", default="", help="skill_id/entry_id (for show) or prompt text (for match)")
    s.add_argument("--model", help="model profile id or .gguf filename (default: llm-gemma3-270m-gguf)")
    s.add_argument("--tier", "--kit", dest="tier", type=kit_arg, metavar="KIT", help="override kit scope")
    s.add_argument("--vault", help="vault directory to scope skills to installed/manifest items")
    s.add_argument("--kind", choices=["item", "domain", "database"], help="filter skill kind")
    s.add_argument("--category", help="filter skill category")
    s.add_argument("--all-models", action="store_true", help="build SKILL.md packs for every catalog AI model")
    s.add_argument("--out", "-o", help="output directory for `skills build`")
    s.add_argument("--json", action="store_true"); s.set_defaults(fn=cmd_skills)

    s = sub.add_parser("serve", help="launch web app server & open in your chosen browser"); add_db_opt(s)
    s.add_argument("--vault", help="active vault directory")
    s.add_argument("--host", default="127.0.0.1"); s.add_argument("--port", type=int, default=8765)
    s.add_argument("--lan", action="store_true", help="listen on 0.0.0.0 for LAN access from phones/tablets")
    s.add_argument("--no-open", action="store_true", help="do not open browser automatically")
    s.add_argument("--browser", help="preferred browser id (default, chrome, edge, firefox, brave, chromium...)")
    s.add_argument("--list-browsers", action="store_true", help="list detected browsers and exit")
    s.add_argument("--wizard", action="store_true", help="open directly to the First-Run Drive Setup Wizard")
    s.add_argument("--onboarding", action="store_true", help="open directly to the Connected-Drive Machine Setup & Agent Walkthrough")
    s.set_defaults(fn=cmd_serve)

    s = sub.add_parser("build-site", help="generate static GitHub Pages & zero-install browser fallback site")
    s.add_argument("--out", help="output directory (default: site/)")
    s.add_argument("--local", help="optional vault directory to embed local install badges"); s.set_defaults(fn=cmd_build_site)

    s = sub.add_parser("catalog-md", help="regenerate CATALOG.md"); s.add_argument("--out"); s.set_defaults(fn=cmd_catalog_md)
    s = sub.add_parser("kits-md", help="regenerate KITS.md"); s.add_argument("--out"); s.set_defaults(fn=cmd_kits_md)

    s = sub.add_parser("autostart", help="show or install OS background USB drive auto-sync service")
    s.add_argument("action", choices=["show", "install"]); s.set_defaults(fn=cmd_autostart)

    s = sub.add_parser("pirateface", help="track top stock & uncensored GGUF models from pirateface.co/models")
    s.add_argument("--track", choices=["all", "stock", "uncensored"], default="all")
    s.add_argument("--top", type=int, default=5)
    s.add_argument("--refresh", action="store_true", help="fetch live data from pirateface.co API")
    s.add_argument("--json", action="store_true"); s.set_defaults(fn=cmd_pirateface)

    s = sub.add_parser("image-search", help="offline image search across local media, generated images & Kiwix ZIM illustrations")
    s.add_argument("query", nargs="?", default="", help="search query")
    s.add_argument("--vault", help="active vault directory")
    s.add_argument("--index", action="store_true", help="scan & index vault images into SQLite FTS5")
    s.add_argument("--source", help="filter by source kind (local, kiwix_zim, generated, field_manual)")
    s.add_argument("--book", help="filter by ZIM book prefix")
    s.add_argument("--limit", type=int, default=12)
    s.add_argument("--kiwix-port", type=int, default=8080)
    s.add_argument("--json", action="store_true"); s.set_defaults(fn=cmd_image_search)

    s = sub.add_parser("image-gen", help="smart local image-gen model router & offline stable-diffusion.cpp generator")
    s.add_argument("prompt", nargs="?", default="", help="image generation prompt")
    s.add_argument("--vault", help="active vault directory")
    s.add_argument("--model", help="explicit model id (img-flux3-klein, img-flux2-klein-4b, img-z-image-turbo, img-qwen-image-21-turbo)")
    s.add_argument("--style", help="optional style hint")
    s.add_argument("--width", type=int, default=512); s.add_argument("--height", type=int, default=512)
    s.add_argument("--steps", type=int, default=0)
    s.add_argument("--fast", action="store_true", help="prefer fastest low-RAM model")
    s.add_argument("--select-only", action="store_true", help="only choose best model & print command without generating")
    s.add_argument("--list-models", action="store_true", help="inspect hardware, sd-cli & installed image models")
    s.set_defaults(fn=cmd_image_gen)

    s = sub.add_parser("hermes", help="Hermes Agent offline setup, status & image-search/gen workflow runner"); add_db_opt(s)
    s.add_argument("prompt", nargs="?", default="", help="task prompt for Hermes Agent")
    s.add_argument("--vault", help="active vault directory")
    s.add_argument("--setup", action="store_true", help="provision Hermes Agent config, SKILL.md packs, tool bridge & launchers")
    s.add_argument("--status", action="store_true", help="show Hermes Agent & image stack readiness")
    s.add_argument("--generate", action="store_true", help="allow Hermes Agent to execute offline sd-cli image generation")
    s.add_argument("--json", action="store_true"); s.set_defaults(fn=cmd_hermes)

    s = sub.add_parser("field-manuals", help="search 6,472 U.S. military publications in the T.REX ARMS Field Manual Vault")
    s.add_argument("query", nargs="?", default="", help="designation or topic")
    s.add_argument("--vault", required=True, help="vault directory")
    s.add_argument("--branch", help="filter by branch (army, usmc, af, navy, joint)")
    s.add_argument("--family", help="filter by manual family")
    s.add_argument("--limit", type=int, default=12)
    s.add_argument("--json", action="store_true"); s.set_defaults(fn=cmd_field_manuals)

    s = sub.add_parser("agents", help="manage SOUL.md personas, toggle modular skills ON/OFF & spin up specialized sub-agents"); add_db_opt(s)
    s.add_argument("action", choices=["provision", "skills", "toggle", "templates", "spawn", "list", "run", "stop"])
    s.add_argument("target", nargs="?", help="optional positional skill_id (toggle), template (spawn), or agent_id (stop)")
    s.add_argument("--vault", help="active vault directory")
    s.add_argument("--agent", default="coordinator", help="target agent_id (default: coordinator)")
    s.add_argument("--skill", help="skill_id to toggle, or comma-separated skill_ids when spawning")
    s.add_argument("--on", action="store_true", help="turn skill ON when using `agents toggle` (default)")
    s.add_argument("--off", action="store_true", help="turn skill OFF when using `agents toggle`")
    s.add_argument("--domain", help="filter skills by domain")
    s.add_argument("--enabled-only", action="store_true", help="only list enabled skills")
    s.add_argument("--template", default="home-automation", help="SOUL.md template for `agents spawn`")
    s.add_argument("--name", help="custom name for spawned sub-agent")
    s.add_argument("--prompt", "-p", help="task or prompt for `agents spawn` / `agents run`")
    s.add_argument("--json", action="store_true"); s.set_defaults(fn=cmd_agents)

    s = sub.add_parser("mcp", help="run zero-dependency Model Context Protocol (MCP) JSON-RPC 2.0 stdio server")
    s.add_argument("--vault", help="active vault directory")
    s.add_argument("--ai-port", type=int, default=8089)
    s.add_argument("--kiwix-port", type=int, default=8080)
    s.set_defaults(fn=cmd_mcp)

    s = sub.add_parser("doctor", help="check host hardware, drive health, dependencies & actionable error diagnostics"); add_db_opt(s)
    s.add_argument("--vault", help="connected portable vault directory")
    s.add_argument("--strict", action="store_true", help="exit non-zero if any critical dependency error is found")
    s.add_argument("--json", action="store_true"); s.set_defaults(fn=cmd_doctor)

    s = sub.add_parser("onboard", help="guided connected-drive installer: select dependencies, inspect hardware & launch an agent"); add_db_opt(s)
    s.add_argument("--vault", help="connected portable vault directory")
    s.add_argument("--install", action="append", help="comma-separated dependency IDs to install (or 'auto' for missing defaults)")
    s.add_argument("--agent", default="coordinator", help="starting SOUL.md agent template (coordinator, visual-analyst, home-automation, sysadmin-linux, field-ops, creative-media, security-crypto)")
    s.add_argument("--agent-name", help="custom display name for spawned starting agent")
    s.add_argument("--model", help="explicit .gguf model path (default: auto-select best fit for host RAM/GPU)")
    s.add_argument("--launch", action="store_true", help="install selected dependencies, provision agent & start Kiwix + local AI")
    s.add_argument("--no-kiwix", action="store_true", help="skip starting kiwix-serve during --launch")
    s.add_argument("--no-ai", action="store_true", help="skip starting llama-server during --launch")
    s.add_argument("--ai-port", type=int, default=8089)
    s.add_argument("--kiwix-port", type=int, default=8080)
    s.add_argument("--dry-run", action="store_true", help="preview selected installs without writing files")
    s.add_argument("--json", action="store_true"); s.set_defaults(fn=cmd_onboard)

    s = sub.add_parser("android", help="inspect Android USB-C companion APKs, build native OKV-ANDROID.apk, or sideload via ADB"); add_db_opt(s)
    s.add_argument("action", choices=["status", "build", "adb-install"])
    s.add_argument("--vault", help="connected portable vault directory")
    s.add_argument("--out", help="output APK path for `android build`")
    s.add_argument("--all", action="store_true", help="install all bundled companion APKs via ADB (not just OKV-ANDROID.apk)")
    s.add_argument("--serial", help="optional target ADB device serial")
    s.add_argument("--dry-run", action="store_true", help="preview ADB install commands")
    s.add_argument("--json", action="store_true"); s.set_defaults(fn=cmd_android)

    s = sub.add_parser("archive-sync", help="sync curated public-domain PDF/EPUB subsets from Internet Archive (borrow-only excluded)")
    s.add_argument("--list", action="store_true", help="list all catalogued Internet Archive public-domain collections")
    s.add_argument("--id", "--collection", dest="id", action="append", help="catalog id or archive.org collection name (comma-separated)")
    s.add_argument("--all", action="store_true", help="sync all catalogued Internet Archive public-domain collections")
    s.add_argument("--vault", help="destination vault directory")
    s.add_argument("--max-gb", type=float, help="override per-collection cap in GiB")
    s.add_argument("--max-items", type=int, default=120, help="max top-downloaded items to evaluate per collection (default: 120)")
    s.add_argument("--dry-run", action="store_true", help="preview open files without downloading")
    s.add_argument("--no-verify", action="store_true", help="skip MD5/SHA-256 verification")
    s.add_argument("--json", action="store_true"); s.set_defaults(fn=cmd_archive_sync)

    s = sub.add_parser("3d-sync", help="sync Poly Haven CC0, Smithsonian 3D & Objaverse LVIS 3D models if the drive has capacity")
    s.add_argument("--list", action="store_true", help="list all syncable 3D collections and check drive capacity support")
    s.add_argument("--id", "--collection", dest="id", action="append", help="3D catalog id or provider name (comma-separated)")
    s.add_argument("--all", action="store_true", help="sync all 3D collections supported by the target drive's free space")
    s.add_argument("--vault", help="destination vault directory")
    s.add_argument("--max-gb", type=float, help="override per-collection cap in GiB")
    s.add_argument("--max-items", type=int, help="override max 3D assets to sync per collection")
    s.add_argument("--dry-run", action="store_true", help="preview 3D assets & drive fit without downloading")
    s.add_argument("--no-verify", action="store_true", help="skip MD5/ETag/SHA-256 verification")
    s.add_argument("--json", action="store_true"); s.set_defaults(fn=cmd_3d_sync)

    s = sub.add_parser("resilience-sync", help="auto-sync Hesperian HealthWiki chapters/PDFs & OpenStax CC-BY textbooks offline")
    s.add_argument("--list", action="store_true", help="list auto-syncable resilience & open-education collections")
    s.add_argument("--id", "--collection", dest="id", action="append", help="catalog id or provider name (comma-separated)")
    s.add_argument("--all", action="store_true", help="sync all cataloged resilience & open-education collections")
    s.add_argument("--vault", help="destination vault directory")
    s.add_argument("--max-gb", type=float, help="override per-collection cap in GiB")
    s.add_argument("--max-items", type=int, help="override max chapters/books to sync per collection")
    s.add_argument("--no-pdfs", action="store_true", help="skip optional Hesperian chapter PDFs (Markdown chapters only)")
    s.add_argument("--dry-run", action="store_true", help="preview chapters/books without downloading")
    s.add_argument("--no-verify", action="store_true", help="skip SHA-256 verification on PDFs")
    s.add_argument("--json", action="store_true"); s.set_defaults(fn=cmd_resilience_sync)

    s = sub.add_parser("media-sync", help="auto-sync offline Audio & Visual archives (LibriVox, Classical/78rpm, FSI, Museums CC0, Wikimedia, NASA, Smithsonian 2D, Poly Haven)")
    s.add_argument("--list", action="store_true", help="list auto-syncable audio & visual collections")
    s.add_argument("--kind", choices=["audio", "image"], help="filter by media kind (audio or image)")
    s.add_argument("--id", "--collection", dest="id", action="append", help="catalog id or provider (comma-separated)")
    s.add_argument("--all", action="store_true", help="sync all supported audio/visual collections")
    s.add_argument("--vault", help="destination vault directory")
    s.add_argument("--max-gb", type=float, help="override per-collection cap in GiB")
    s.add_argument("--max-items", type=int, help="override max items per collection")
    s.add_argument("--dry-run", action="store_true", help="preview media items without downloading")
    s.add_argument("--no-verify", action="store_true", help="skip MD5/SHA-256 verification")
    s.add_argument("--json", action="store_true"); s.set_defaults(fn=cmd_media_sync)

    s = sub.add_parser("bulk-sync", help="auto-sync PMC OA, arXiv STEM, MIT OCW, USGS Topos, Copernicus DEM, StackExchange/OpenLibrary dumps & Offline PyPI")
    s.add_argument("--list", action="store_true", help="list auto-syncable bulk collections")
    s.add_argument("--id", "--collection", dest="id", action="append", help="catalog id or provider (comma-separated)")
    s.add_argument("--all", action="store_true", help="sync all supported bulk collections")
    s.add_argument("--vault", help="destination vault directory")
    s.add_argument("--max-gb", type=float, help="override per-collection cap in GiB")
    s.add_argument("--max-items", type=int, help="override max items per collection")
    s.add_argument("--dry-run", action="store_true", help="preview bulk objects without downloading")
    s.add_argument("--no-verify", action="store_true", help="skip MD5/ETag/SHA-256 verification")
    s.add_argument("--json", action="store_true"); s.set_defaults(fn=cmd_bulk_sync)

    s = sub.add_parser("voice", help="inspect or run offline Whisper STT and Piper TTS voice stack")
    s.add_argument("--vault", help="vault directory")
    s.add_argument("--speak", help="synthesize text to offline WAV using Piper TTS")
    s.add_argument("--voice", help="optional Piper voice name hint")
    s.add_argument("--transcribe", help="transcribe local WAV audio file using whisper.cpp")
    s.add_argument("--model", help="optional Whisper model hint")
    s.add_argument("--json", action="store_true"); s.set_defaults(fn=cmd_voice)

    s = sub.add_parser("vector-index", help="index ALL vault images, texts & audio into the persistent zero-dependency vector DB (`vault_vectors.sqlite`)"); add_db_opt(s)
    s.add_argument("--vault", required=True, help="vault directory to vector-index")
    s.add_argument("--max-images", type=int, default=100000, help="max images to vector-index (default: 100000)")
    s.add_argument("--max-texts", type=int, default=150000, help="max text/audio documents to vector-index (default: 150000)")
    s.add_argument("--incremental", action="store_true", help="upsert changed/new vectors without wiping existing rows")
    s.add_argument("--seed-kiwix", action="store_true", help="also harvest & vector-index representative illustrations from running kiwix-serve")
    s.add_argument("--topics", help="comma-separated Kiwix seed topics when --seed-kiwix is used")
    s.add_argument("--kiwix-port", type=int, default=8080)
    s.add_argument("--json", action="store_true"); s.set_defaults(fn=cmd_vector_index)

    s = sub.add_parser("vector-search", help="zero-LLM multimodal vector search returning paired images + relevant text + audio"); add_db_opt(s)
    s.add_argument("query", nargs="?", default="", help="search query (omit or pass --status for vector DB status)")
    s.add_argument("--vault", help="active vault directory")
    s.add_argument("--status", action="store_true", help="show vector DB counts, SigLIP2 & Piper/Whisper status")
    s.add_argument("--source", help="optional image source filter (local, visual_archive, model_3d_texture, kiwix_zim, generated)")
    s.add_argument("--limit", type=int, default=10, help="max images and texts to return (default: 10)")
    s.add_argument("--no-audio", action="store_true", help="skip matching audio tracks")
    s.add_argument("--no-kiwix", action="store_true", help="disable live Kiwix fallback")
    s.add_argument("--kiwix-port", type=int, default=8080)
    s.add_argument("--speak", action="store_true", help="read top results aloud offline via Piper TTS (no LLM needed)")
    s.add_argument("--voice", help="optional Piper voice hint when --speak is used")
    s.add_argument("--json", action="store_true"); s.set_defaults(fn=cmd_vector_search)

    s = sub.add_parser("gaps", help="view, add, or update workflow gaps in gaps.yaml (auto-published to GitHub Pages)")
    s.add_argument("action", nargs="?", default="list", choices=["list", "add", "set"])
    s.add_argument("--id", help="gap id (e.g. gap-pdf-embedded-images)")
    s.add_argument("--title", help="short title of the workflow gap")
    s.add_argument("--category", choices=["knowledge", "media", "tools", "ai-vector", "workflow", "hardware"])
    s.add_argument("--status", choices=["open", "in_progress", "filled"])
    s.add_argument("--priority", choices=["high", "medium", "low"])
    s.add_argument("--summary", help="1-2 sentence plain-language summary")
    s.add_argument("--impact", help="what is limited in the workflow until filled")
    s.add_argument("--how-to-fill", dest="how_to_fill", help="actionable steps or CLI command to fill the gap")
    s.add_argument("--catalog-ids", dest="catalog_ids", help="comma-separated related catalog IDs")
    s.add_argument("--vault", help="optional vault directory for live drive presence checks")
    s.add_argument("--json", action="store_true"); s.set_defaults(fn=cmd_gaps)

    s = sub.add_parser("torrents", help="drive-adaptive Top Open Torrents registry, budget planner, pinning & safe aria2c sync/prune")
    s.add_argument("action", nargs="?", default="list", choices=["list", "refresh", "plan", "pin", "sync"])
    s.add_argument("target", nargs="?", help="optional torrent ID for `torrents pin`")
    s.add_argument("--vault", help="target vault directory")
    s.add_argument("--drive-gb", dest="drive_gb", type=float, help="simulate a drive capacity in GB for `torrents plan` (e.g. 64, 256, 1000, 4000, 8000)")
    s.add_argument("--torrent-pct", dest="torrent_pct", type=float, help="override drive percentage allocated to top torrents (0-85)")
    s.add_argument("--category", choices=["reference", "medical_survival", "science", "books_education", "ai_models", "maps_gis", "os_foss", "media_3d"])
    s.add_argument("--query", "-q", help="keyword filter for `torrents list`")
    s.add_argument("--max-gb", dest="max_gb", type=float, help="max torrent size filter in GB")
    s.add_argument("--limit", type=int, default=30)
    s.add_argument("--max-items", dest="max_items", type=int, help="cap number of payloads synced in one pass")
    s.add_argument("--seed-time", dest="seed_time", type=int, default=0, help="minutes to seed after download (default: 0)")
    s.add_argument("--rate-limit", dest="rate_limit", help="optional aria2c speed cap (e.g. 10M)")
    s.add_argument("--unpin", action="store_true", help="unpin torrent ID when using `torrents pin`")
    s.add_argument("--no-live", dest="no_live", action="store_true", help="skip live Academic Torrents fetch during `torrents refresh`")
    s.add_argument("--dry-run", dest="dry_run", action="store_true", help="preview adaptive download/upgrade/prune plan without downloading")
    s.add_argument("--json", action="store_true"); s.set_defaults(fn=cmd_torrents)

    s = sub.add_parser("parity", help="generate, verify & repair bit-rot FEC parity sidecars (native par2 or zero-dep GF(2^8) Reed-Solomon)")
    s.add_argument("action", nargs="?", default="status", choices=["status", "generate", "verify", "repair"])
    s.add_argument("target", nargs="?", help="file/dir path or 'critical' (default: critical)")
    s.add_argument("--vault", required=True, help="target vault directory")
    s.add_argument("--redundancy", type=float, default=0.05, help="parity overhead fraction (default: 0.05 = 5%%)")
    s.add_argument("--max-gb", dest="max_gb", type=float, default=120.0, help="max cumulative source GB for 'critical' selection")
    s.add_argument("--overwrite", action="store_true", help="rebuild existing parity sidecars")
    s.add_argument("--json", action="store_true"); s.set_defaults(fn=cmd_parity)

    s = sub.add_parser("network", help="offline LAN sharing, adaptive setup wizard, users/groups/profiles/devices, QR pairing, firewall & backup")
    s.add_argument("action", nargs="?", default="status", choices=["status", "setup", "serve", "users", "groups", "profiles", "devices", "pair", "audit", "firewall", "caddyfile", "join-card", "export", "import"])
    s.add_argument("target", nargs="?", help="sub-action (`add` for users), device_id for devices, or backup path for import")
    s.add_argument("--vault", help="target vault directory")
    s.add_argument("--port", type=int, help="HTTP port for `network serve`")
    s.add_argument("--username", help="username for `network users add`")
    s.add_argument("--password", help="password/PIN for `network users add`")
    s.add_argument("--groups", help="comma-separated group ids (e.g. adults,kids)")
    s.add_argument("--group", default="adults", help="group id for `network pair`")
    s.add_argument("--label", help="display name or invite/device label")
    s.add_argument("--auto-approve", dest="auto_approve", action="store_true", help="invite auto-approves device instead of queueing")
    s.add_argument("--ttl-minutes", dest="ttl_minutes", type=int, default=60)
    s.add_argument("--max-uses", dest="max_uses", type=int, default=1)
    s.add_argument("--status", choices=["pending_approval", "active", "paused", "revoked"])
    s.add_argument("--rotate-token", dest="rotate_token", action="store_true")
    s.add_argument("--passphrase", help="passphrase for encrypted access backup export/import")
    s.add_argument("--out", help="output file path for `network export`")
    s.add_argument("--query", "-q", help="event filter for `network audit`")
    s.add_argument("--limit", type=int, default=50)
    s.add_argument("--yes", "-y", action="store_true", help="non-interactive setup using safe defaults")
    s.add_argument("--json", action="store_true"); s.set_defaults(fn=cmd_network)

    return p


def main(argv: list[str] | None = None) -> None:
    if hasattr(sys.stdout, "reconfigure"):
        try:
            sys.stdout.reconfigure(encoding="utf-8", errors="replace")
            sys.stderr.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
    parser = build_parser()
    args = parser.parse_args(argv)
    args.fn(args)


if __name__ == "__main__":
    main()
