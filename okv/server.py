"""Local HTTP/SSE application server for Offline Knowledge Vault (Windows, macOS & Linux).

Serves the unified web UI in Full App Mode, manages SQLite FTS5 or direct catalog search,
streams live transfer progress & plug-in drive auto-sync events via Server-Sent Events (SSE),
exposes pure-Python PDF/PNG/SVG exporters, manages kiwix-serve & llama-server subprocesses,
and lets the user open the interface in any installed browser of their choice.
"""
from __future__ import annotations

import datetime as dt
import json
import mimetypes
import os
import queue
import shutil
import socket
import subprocess
import sys
import threading
import time
import urllib.parse
import webbrowser
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from . import (
    CATEGORY_TITLES,
    DEFAULT_DB_NAME,
    KIT_CAPACITY_BYTES,
    KIT_TEXT,
    PAGES_URL,
    REPO_SLUG,
    REPO_URL,
    TIERS,
    __version__,
    bundle_root,
    entry_bytes,
    find_root,
    human_bytes,
    kit_name,
    load_user_config,
    save_user_config,
    web_dir,
)
from .ai_harness import AIHarness, recommend_model_for_bytes
from .skills import list_model_profiles, resolve_model_profile, route_skills
from .catalog import (
    check_entries,
    fetch_remote_metadata,
    load_catalog,
    load_catalog_doc,
    load_state,
    save_catalog_doc,
    sync_catalog_from_rows,
    validate_catalog,
    write_catalog_md,
    write_kits_md,
    write_status_md,
)
from .database import VaultDatabase, build_database, direct_search
from .downloader import (
    CROSS_PLATFORM_RUNTIME_IDS,
    DEFAULT_DEFER_SLOW_BPS,
    DEFAULT_MIN_MIRROR_SPEED_BPS,
    MACOS_RUNTIME_IDS,
    TransferManager,
    cleanup_orphaned_files,
    file_hash,
    stage_portable_bundle,
)
from .drives import (
    DEFAULT_HEADROOM_PCT,
    DriveWatcher,
    check_fit,
    compute_vault_updates,
    generate_autostart_files,
    inspect_vault_dir,
    list_drives,
    path_disk_info,
    plan_drive_sync,
    save_manifest,
    send_os_notification,
)
from .agent_registry import (
    AGENT_TEMPLATES,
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
from .image_search import (
    discover_image_gen_stack,
    generate_offline_image,
    index_vault_images,
    search_offline_images,
    select_best_image_model,
)
from .pirateface import get_pirateface_models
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
from .android_tools import inspect_android_vault, install_apks_via_adb
from .onboarding import (
    inspect_dependencies,
    install_selected_dependencies,
    launch_onboarding_session,
    load_last_diagnostics,
    recommend_agent_setup,
)
from .site_builder import build_static_site
from .lan_auth import (
    AIConcurrencyLimiter,
    LANAccessStore,
    host_console_principal,
    is_agent_allowed_for_principal,
    is_entry_allowed_for_principal,
    is_model_allowed_for_principal,
)
from .lan_http import (
    authorize_request,
    ensure_lan_store,
    get_active_lan_config,
    handle_lan_get,
    handle_lan_post,
    handle_mcp_http,
    handle_openai_proxy,
    proxy_kiwix_request,
    render_lan_login_html,
    sanitize_bootstrap_for_principal,
)
from .lan_setup import load_lan_config, primary_lan_ip


def detect_browsers() -> list[dict[str, str]]:
    """Detect installed major web browsers on Windows, Linux, or macOS."""
    browsers: list[dict[str, str]] = [{"id": "default", "name": "System Default Browser", "path": ""}]
    candidates: list[tuple[str, str, list[str]]] = []
    if sys.platform == "win32":
        pf = os.environ.get("ProgramFiles", r"C:\Program Files")
        pf86 = os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")
        la = os.environ.get("LOCALAPPDATA", "")
        candidates = [
            ("edge", "Microsoft Edge", [
                rf"{pf86}\Microsoft\Edge\Application\msedge.exe",
                rf"{pf}\Microsoft\Edge\Application\msedge.exe",
            ]),
            ("chrome", "Google Chrome", [
                rf"{pf}\Google\Chrome\Application\chrome.exe",
                rf"{pf86}\Google\Chrome\Application\chrome.exe",
                rf"{la}\Google\Chrome\Application\chrome.exe",
            ]),
            ("firefox", "Mozilla Firefox", [
                rf"{pf}\Mozilla Firefox\firefox.exe",
                rf"{pf86}\Mozilla Firefox\firefox.exe",
            ]),
            ("brave", "Brave", [
                rf"{pf}\BraveSoftware\Brave-Browser\Application\brave.exe",
                rf"{la}\BraveSoftware\Brave-Browser\Application\brave.exe",
            ]),
            ("vivaldi", "Vivaldi", [rf"{la}\Vivaldi\Application\vivaldi.exe"]),
            ("opera", "Opera", [rf"{la}\Programs\Opera\opera.exe"]),
        ]
    elif sys.platform == "darwin":
        home_apps = str(Path.home() / "Applications")
        candidates = [
            ("safari", "Safari", ["/Applications/Safari.app", "/System/Volumes/Preboot/Cryptexes/App/System/Applications/Safari.app"]),
            ("chrome", "Google Chrome", ["/Applications/Google Chrome.app", f"{home_apps}/Google Chrome.app"]),
            ("firefox", "Mozilla Firefox", ["/Applications/Firefox.app", f"{home_apps}/Firefox.app"]),
            ("brave", "Brave", ["/Applications/Brave Browser.app", f"{home_apps}/Brave Browser.app"]),
            ("edge", "Microsoft Edge", ["/Applications/Microsoft Edge.app", f"{home_apps}/Microsoft Edge.app"]),
            ("arc", "Arc", ["/Applications/Arc.app", f"{home_apps}/Arc.app"]),
            ("vivaldi", "Vivaldi", ["/Applications/Vivaldi.app", f"{home_apps}/Vivaldi.app"]),
            ("opera", "Opera", ["/Applications/Opera.app", f"{home_apps}/Opera.app"]),
        ]
    else:
        candidates = [
            ("firefox", "Mozilla Firefox", ["firefox"]),
            ("chrome", "Google Chrome", ["google-chrome", "google-chrome-stable"]),
            ("chromium", "Chromium", ["chromium", "chromium-browser"]),
            ("brave", "Brave", ["brave-browser", "brave"]),
            ("edge", "Microsoft Edge", ["microsoft-edge", "microsoft-edge-stable"]),
            ("vivaldi", "Vivaldi", ["vivaldi"]),
            ("opera", "Opera", ["opera"]),
        ]
    for bid, label, paths in candidates:
        for p in paths:
            found = p if (os.path.isabs(p) and os.path.exists(p)) else shutil.which(p)
            if found:
                browsers.append({"id": bid, "name": label, "path": found})
                break
    return browsers


def open_in_browser(url: str, browser_id: str = "default") -> bool:
    """Open URL in the user's chosen browser (or system default)."""
    if browser_id and browser_id != "default":
        for b in detect_browsers():
            if b["id"] == browser_id and b["path"]:
                try:
                    cmd = ["open", "-a", b["path"], url] if (sys.platform == "darwin" and b["path"].endswith(".app")) else [b["path"], url]
                    subprocess.Popen(
                        cmd,
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                    )
                    return True
                except Exception:
                    break
    try:
        return bool(webbrowser.open(url, new=2))
    except Exception:
        return False


def _pick_free_port(host: str, preferred: int) -> int:
    if preferred and preferred > 0:
        for port in [preferred] + list(range(preferred + 1, preferred + 25)):
            with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
                try:
                    s.bind((host, port))
                    return port
                except OSError:
                    continue
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind((host, 0))
        return int(s.getsockname()[1])


def _get_lan_ip() -> str | None:
    """Air-gap-safe LAN IPv4 discovery (never probes 8.8.8.8)."""
    return primary_lan_ip()


class KiwixManager:
    """Manages local `kiwix-serve` process for full-text search across downloaded `.zim` archives."""

    def __init__(self, port: int = 8080):
        self.port = port
        self._proc: subprocess.Popen | None = None
        self._vault_dir: Path | None = None
        self._lock = threading.Lock()

    def _find_bin(self, name: str, vault_dir: Path | None) -> Path | None:
        exe = f"{name}.exe" if sys.platform == "win32" else name
        os_dir = "windows" if sys.platform == "win32" else ("macos" if sys.platform == "darwin" else "linux")
        if vault_dir and vault_dir.exists():
            rt = vault_dir / "runtime" / os_dir
            if rt.exists():
                for cand in rt.rglob(exe):
                    if cand.is_file():
                        if sys.platform != "win32":
                            try:
                                cand.chmod(cand.stat().st_mode | 0o755)
                            except OSError:
                                pass
                        return cand
        w = shutil.which(exe) or shutil.which(name)
        if w:
            return Path(w)
        if sys.platform == "darwin":
            for hb in (f"/opt/homebrew/bin/{name}", f"/usr/local/bin/{name}"):
                if os.path.isfile(hb):
                    return Path(hb)
        return None

    def status(self, vault_dir: Path | None) -> dict[str, Any]:
        zims = sorted(vault_dir.rglob("*.zim")) if (vault_dir and vault_dir.exists()) else []
        srv_bin = self._find_bin("kiwix-serve", vault_dir)
        running = bool(self._proc and self._proc.poll() is None)
        return {
            "installed": srv_bin is not None,
            "binary": str(srv_bin) if srv_bin else None,
            "running": running,
            "url": f"http://127.0.0.1:{self.port}" if running else None,
            "zim_count": len(zims),
            "zims": [z.name for z in zims[:50]],
        }

    def start(self, vault_dir: Path, *, lan: bool = False) -> dict[str, Any]:
        with self._lock:
            srv = self._find_bin("kiwix-serve", vault_dir)
            if not srv:
                raise RuntimeError("kiwix-serve not found. Download kiwix-tools via the Setup Wizard or install kiwix-tools.")
            zims = sorted(vault_dir.rglob("*.zim"))
            if not zims:
                raise RuntimeError(f"No .zim files found under {vault_dir}.")
            if self._proc and self._proc.poll() is None:
                self._stop_unlocked()
            lib = vault_dir / "library.xml"
            km = self._find_bin("kiwix-manage", vault_dir)
            # Keep kiwix-serve strictly on loopback; LAN clients access it via OKV's RBAC `/kiwix/*` proxy.
            addr = "127.0.0.1"
            if km:
                newest_zim = max((z.stat().st_mtime for z in zims), default=0.0)
                if not lib.exists() or lib.stat().st_size == 0 or lib.stat().st_mtime < newest_zim:
                    if lib.exists():
                        lib.unlink()
                    for z in zims:
                        subprocess.run([str(km), str(lib), "add", str(z)], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                cmd = [str(srv), "--port", str(self.port), "--address", addr, "--searchLimit", "200", "--skipInvalid", "--monitorLibrary", "--library", str(lib)]
            else:
                cmd = [str(srv), "--port", str(self.port), "--address", addr, "--searchLimit", "200", "--skipInvalid"] + [str(z) for z in zims]
            kwargs: dict[str, Any] = {"stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL}
            if sys.platform == "win32":
                kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
            self._proc = subprocess.Popen(cmd, **kwargs)
            self._vault_dir = vault_dir
            time.sleep(0.5)
        return self.status(vault_dir)

    def _stop_unlocked(self) -> None:
        if self._proc and self._proc.poll() is None:
            self._proc.terminate()
            try:
                self._proc.wait(timeout=4)
            except subprocess.TimeoutExpired:
                self._proc.kill()
        self._proc = None

    def stop(self, vault_dir: Path | None = None) -> dict[str, Any]:
        with self._lock:
            self._stop_unlocked()
        return self.status(vault_dir or self._vault_dir)


class OKVAppState:
    """Shared state container backing the HTTP server."""

    def __init__(self, root: Path, *, vault_dir: Path | None = None, db_path: Path | None = None, lan: bool = False):
        self.root = Path(root).resolve()
        self.lan = lan
        self.config = load_user_config()
        if vault_dir:
            self.vault_dir: Path | None = Path(vault_dir).expanduser().resolve()
        elif self.config.get("active_vault") and Path(self.config["active_vault"]).exists():
            self.vault_dir = Path(self.config["active_vault"]).resolve()
        else:
            self.vault_dir = None

        self.catalog_file = self.root / "catalog.yaml"
        if not self.catalog_file.exists():
            self.catalog_file = bundle_root() / "catalog.yaml"
        self.status_file = self.root / "status" / "status.json"
        if not self.status_file.exists():
            self.status_file = bundle_root() / "status" / "status.json"
        self.history_file = self.root / "status" / "history.json"
        self.metrics_file = self.root / "status" / "metrics.json"

        self.db_path = db_path or (
            (self.vault_dir / DEFAULT_DB_NAME)
            if (self.vault_dir and (self.vault_dir / DEFAULT_DB_NAME).exists())
            else (self.root / DEFAULT_DB_NAME)
        )
        self.db = VaultDatabase(self.db_path)

        self._sse_lock = threading.Lock()
        self._sse_clients: list[queue.Queue[str]] = []

        self.transfers = TransferManager(self.root, on_event=self.broadcast)
        self.kiwix = KiwixManager(port=int(self.config.get("kiwix_port", 8080)))
        self.ai = AIHarness(
            self.root,
            self.vault_dir,
            port=int(self.config.get("ai_port", 8089)),
            kiwix_port=self.kiwix.port,
        )
        refresh_hrs = float(self.config.get("model_refresh_hours", 6.0))
        self.watcher = DriveWatcher(
            on_vault_connected=self._handle_vault_connected,
            on_vault_disconnected=lambda vp: self.broadcast({"type": "vault_disconnected", "vault_path": vp}),
            on_blank_drive_connected=self._handle_blank_drive_connected,
            on_periodic_refresh=lambda info: self._handle_vault_connected(info, models_only=True, periodic=True),
            poll_interval=4.0,
            periodic_refresh_seconds=max(0.0, refresh_hrs * 3600.0),
        )
        self.pending_drive_alerts: list[dict[str, Any]] = []
        lan_cfg = load_lan_config(self.vault_dir or self.root)
        self.lan_auth = LANAccessStore(self.vault_dir or self.root)
        self.ai_limiter = AIConcurrencyLimiter(
            max_concurrent=int(lan_cfg.get("max_concurrent_ai", 1)),
            max_queue=int(lan_cfg.get("max_ai_queue", 6)),
        )

    def broadcast(self, event: dict[str, Any]) -> None:
        msg = f"data: {json.dumps(event, separators=(',', ':'))}\n\n"
        with self._sse_lock:
            dead: list[queue.Queue[str]] = []
            for q in self._sse_clients:
                try:
                    q.put_nowait(msg)
                except queue.Full:
                    dead.append(q)
            for q in dead:
                self._sse_clients.remove(q)

    def subscribe_sse(self) -> queue.Queue[str]:
        q: queue.Queue[str] = queue.Queue(maxsize=100)
        with self._sse_lock:
            self._sse_clients.append(q)
        return q

    def unsubscribe_sse(self, q: queue.Queue[str]) -> None:
        with self._sse_lock:
            if q in self._sse_clients:
                self._sse_clients.remove(q)

    def _status_rows(self) -> list[dict]:
        if self.status_file.exists():
            try:
                return json.loads(self.status_file.read_text(encoding="utf-8")).get("rows") or []
            except Exception:
                pass
        return []

    def _metrics(self) -> dict[str, Any]:
        if self.metrics_file.exists():
            m = load_metrics(self.metrics_file)
            if m.get("entries"):
                return m
        entries = load_catalog(self.catalog_file)
        rows = self._status_rows()
        hist = update_history(load_history(self.history_file), entries, rows)
        return compute_metrics(entries, rows, hist)

    def _handle_blank_drive_connected(self, drive: dict[str, Any]) -> None:
        alert = {
            "type": "blank_drive_connected",
            "drive": drive,
            "drive_name": drive.get("name") or drive.get("path"),
            "timestamp": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
        }
        self.pending_drive_alerts.insert(0, alert)
        self.pending_drive_alerts = self.pending_drive_alerts[:15]
        self.broadcast(alert)
        send_os_notification(
            "New Drive Detected — OKV Setup Wizard",
            f"{drive.get('name', drive.get('path'))} ({drive.get('free_human', '')} free). Open OKV Drive Setup Wizard to configure a vault (no files written automatically).",
        )

    def _handle_vault_connected(self, info: dict[str, Any], *, models_only: bool = False, periodic: bool = False) -> None:
        vp = Path(info["vault_path"])
        # Optionally refresh latest catalog/status from GitHub when online
        if self.config.get("remote_catalog_sync", True):
            try:
                fetch_remote_metadata(self.root, timeout=10)
            except Exception:
                pass
        entries = load_catalog(self.catalog_file)
        rows = self._status_rows()
        upd = compute_vault_updates(vp, entries, rows)
        plan = plan_drive_sync(vp, entries, rows, models_only=models_only)
        cnts = plan["counts"]
        if periodic and cnts["total_actions"] == 0:
            return
        alert = {
            "type": "vault_models_refreshed" if periodic else "vault_connected",
            "vault_path": str(vp),
            "drive_name": info.get("drive_name") or vp.name,
            "updates": upd,
            "sync_plan": plan,
            "timestamp": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
        }
        self.pending_drive_alerts.insert(0, alert)
        self.pending_drive_alerts = self.pending_drive_alerts[:15]
        self.broadcast(alert)

        if cnts["total_actions"] > 0:
            summary_parts = []
            if cnts["repairs"]:
                summary_parts.append(f"{cnts['repairs']} missing repair(s)")
            if cnts["updates"]:
                summary_parts.append(f"{cnts['updates']} update(s)")
            if cnts["model_upgrades"] or cnts["runtimes"]:
                rm_m = cnts.get("models_removed") or 0
                rm_note = f" (removing {rm_m} older model(s) for space)" if rm_m else ""
                summary_parts.append(f"{cnts['model_upgrades'] + cnts['runtimes']} AI/runtime upgrade(s){rm_note}")
            if cnts["new_items"]:
                summary_parts.append(f"{cnts['new_items']} new repo item(s)")
            summary_txt = ", ".join(summary_parts) or f"{cnts['total_actions']} item(s)"
            send_os_notification(
                "OKV Model Updates Ready" if periodic else "OKV Drive Reconnected",
                f"{info.get('drive_name', vp)}: {summary_txt} ({plan['total_download_human']}).",
            )
            if (
                self.config.get("auto_update_on_plugin", True)
                and info.get("auto_update", True)
                and not self.transfers.has_running_job_for(vp)
            ):
                try:
                    job = self.transfers.start_sync_plan(plan, prune=True, verify=True, auto_update=True, notify=True)
                    self.broadcast({
                        "type": "auto_update_started",
                        "vault_path": str(vp),
                        "job_id": job["id"],
                        "count": cnts["total_actions"],
                        "summary": summary_txt,
                        "periodic": periodic,
                    })
                except Exception as ex:
                    self.broadcast({"type": "auto_update_skipped", "vault_path": str(vp), "reason": str(ex)})

    def run_search(self, params: dict[str, Any]) -> dict[str, Any]:
        mode = str(params.get("mode") or self.config.get("search_mode") or "auto")
        query = str(params.get("q") or params.get("query") or "").strip()
        category = params.get("category") or None
        tier_raw = params.get("tier")
        tier = int(tier_raw) if tier_raw not in (None, "", "all") else None
        fmt = params.get("format") or None
        lic = params.get("license") or None
        cadence = params.get("cadence") or None
        status = params.get("status") or None
        tag = params.get("tag") or None
        max_gb = float(params["max_gb"]) if params.get("max_gb") not in (None, "") else None
        min_gb = float(params["min_gb"]) if params.get("min_gb") not in (None, "") else None
        dl_only = str(params.get("downloadable_only", "")).lower() in ("1", "true", "yes")
        local_only = str(params.get("local_only", "")).lower() in ("1", "true", "yes")
        stale_only = str(params.get("stale_only", "")).lower() in ("1", "true", "yes")
        sort = str(params.get("sort") or "relevance")
        limit = max(1, min(1000, int(params.get("limit") or 250)))
        offset = max(0, int(params.get("offset") or 0))
        ids_raw = params.get("ids")
        ids = [x.strip() for x in ids_raw.split(",") if x.strip()] if isinstance(ids_raw, str) and ids_raw else (ids_raw if isinstance(ids_raw, list) else None)

        use_db = (mode == "db" or mode == "auto") and self.db.exists()
        if use_db:
            return self.db.search(
                query,
                category=category, tier=tier, format_norm=fmt, license_family=lic,
                cadence=cadence, status=status, tag=tag, max_gb=max_gb, min_gb=min_gb,
                downloadable_only=dl_only, local_only=local_only, stale_only=stale_only,
                sort=sort, limit=limit, offset=offset, include_links=True,
                include_relations=bool(params.get("include_relations")), ids=ids,
            )
        return direct_search(
            self.catalog_file,
            query,
            status_file=self.status_file,
            metrics_file=self.metrics_file,
            local_dir=self.vault_dir,
            category=category, tier=tier, format_norm=fmt, license_family=lic,
            cadence=cadence, status=status, tag=tag, max_gb=max_gb, min_gb=min_gb,
            downloadable_only=dl_only, sort=sort, limit=limit, offset=offset, ids=ids,
        )

    def build_db(self, *, target_vault: Path | None = None) -> dict[str, Any]:
        vdirs = [d for d in (target_vault, self.vault_dir) if d and d.exists()]
        stats = build_database(
            self.db_path,
            catalog_file=self.catalog_file,
            status_file=self.status_file,
            history_file=self.history_file,
            metrics_file=self.metrics_file,
            vault_dirs=vdirs,
            index_local_docs=True,
        )
        self.db = VaultDatabase(self.db_path)
        return stats

    def bootstrap_payload(self) -> dict[str, Any]:
        entries = load_catalog(self.catalog_file)
        metrics = self._metrics()
        kits_info = []
        for t in TIERS:
            k_items = [e for e in entries if t in (e.get("tiers") or [])]
            tot_b = sum(int(entry_bytes(e) or 0) for e in k_items)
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
                "ids": [e["id"] for e in k_items],
            })
        db_installed = self.db.exists()
        db_meta = self.db.get_meta() if db_installed else None
        facets = self.db.get_facets() if db_installed else None
        checked_at = ""
        if self.status_file.exists():
            try:
                checked_at = json.loads(self.status_file.read_text(encoding="utf-8")).get("checked_at", "")
            except Exception:
                pass
        return {
            "app_mode": True,
            "version": __version__,
            "platform": sys.platform,
            "repo_slug": REPO_SLUG,
            "repo_url": REPO_URL,
            "pages_url": PAGES_URL,
            "releases_url": f"{REPO_URL}/releases/latest",
            "checked_at": checked_at,
            "root": str(self.root),
            "active_vault": str(self.vault_dir) if self.vault_dir else None,
            "first_run": not bool(self.config.get("first_run_complete")),
            "config": self.config,
            "db_installed": db_installed,
            "db_meta": db_meta,
            "facets": facets,
            "categories": CATEGORY_TITLES,
            "kits": kits_info,
            "runtime_ids": list(CROSS_PLATFORM_RUNTIME_IDS),
            "macos_runtime_ids": list(MACOS_RUNTIME_IDS),
            "metrics_summary": metrics.get("summary", {}),
            "metrics_categories": metrics.get("categories", {}),
            "browsers": detect_browsers(),
            "lan_ip": _get_lan_ip() if self.lan else None,
            "connected_vaults": self.watcher.connected_vaults(),
            "alerts": self.pending_drive_alerts[:10],
            "active_transfers": [j for j in self.transfers.list_jobs() if j.get("status") == "running"],
            "ai": self.ai.status(),
            "kiwix": self.kiwix.status(self.vault_dir),
        }


def make_handler(state: OKVAppState) -> type[BaseHTTPRequestHandler]:
    static_root = web_dir()

    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, fmt: str, *args: Any) -> None:
            if os.environ.get("OKV_VERBOSE_HTTP") == "1":
                super().log_message(fmt, *args)

        def _send_bytes(self, data: bytes, content_type: str, status: int = 200, filename: str | None = None) -> None:
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            if filename:
                self.send_header("Content-Disposition", f'attachment; filename="{filename}"')
            self.end_headers()
            self.wfile.write(data)

        def _send_json(self, obj: Any, status: int = 200) -> None:
            self._send_bytes(json.dumps(obj, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8", status)

        def _read_json(self) -> dict[str, Any]:
            cl = int(self.headers.get("Content-Length") or 0)
            if cl <= 0:
                return {}
            if cl > 20 * 1024 * 1024:
                raise ValueError("Request body too large")
            raw = self.rfile.read(cl)
            return json.loads(raw.decode("utf-8"))

        def _query_params(self) -> dict[str, str]:
            parsed = urllib.parse.urlparse(self.path)
            qs = urllib.parse.parse_qs(parsed.query, keep_blank_values=False)
            return {k: v[-1] for k, v in qs.items()}

        def do_OPTIONS(self) -> None:
            self.send_response(HTTPStatus.NO_CONTENT)
            self.end_headers()

        def do_GET(self) -> None:
            parsed = urllib.parse.urlparse(self.path)
            path = parsed.path
            qs = self._query_params()
            try:
                allowed, a_status, a_reason, principal, is_lb, cip = authorize_request(self, state, "GET", path)
                if not allowed:
                    if a_status == 401 and path in ("/", "/index.html"):
                        store = ensure_lan_store(state)
                        cfg = get_active_lan_config(state)
                        self._send_bytes(
                            render_lan_login_html({"kiosk_enabled": bool(cfg.get("kiosk_mode")), "has_admin": store.has_admin()}),
                            "text/html; charset=utf-8",
                        )
                        return
                    self._send_json({"error": a_reason}, a_status)
                    return

                if handle_lan_get(self, state, path, qs, principal, is_lb):
                    return
                if path == "/kiwix" or path.startswith("/kiwix/"):
                    proxy_kiwix_request(self, state, self.path)
                    return
                if path == "/v1/models":
                    handle_openai_proxy(self, state, "GET", path, {}, principal)
                    return

                if path == "/api/health":
                    self._send_json({"ok": True, "version": __version__, "app_mode": True, "lan_mode": bool(state.lan)})
                    return
                if path == "/api/bootstrap":
                    self._send_json(sanitize_bootstrap_for_principal(state.bootstrap_payload(), principal, lan_mode=bool(state.lan)))
                    return
                if path == "/api/search":
                    sres = state.run_search(qs)
                    if principal and principal.get("kind") != "host_console":
                        items = [it for it in (sres.get("items") or []) if is_entry_allowed_for_principal(it, principal)]
                        sres = {**sres, "items": items, "total": len(items)}
                    self._send_json(sres)
                    return
                if path.startswith("/api/entry/"):
                    eid = urllib.parse.unquote(path[len("/api/entry/"):])
                    if state.db.exists():
                        detail = state.db.get_entry_detail(eid)
                    else:
                        r = state.run_search({"ids": eid, "limit": 1, "mode": "direct"})
                        detail = r["items"][0] if r["items"] else None
                    if not detail:
                        self._send_json({"error": f"Unknown entry: {eid}"}, 404)
                    else:
                        self._send_json(detail)
                    return
                if path == "/api/links":
                    res = state.run_search({**qs, "limit": 1000})
                    lt_raw = qs.get("link_type")
                    allowed = {x.strip() for x in lt_raw.split(",") if x.strip()} if lt_raw else None
                    links = []
                    for it in res["items"]:
                        for lk in (it.get("links") or []):
                            if allowed and lk["link_type"] not in allowed:
                                continue
                            links.append({
                                "entry_id": it["id"],
                                "entry_name": it["name"],
                                "category": it["category"],
                                "size_human": it["size_human"],
                                "link_type": lk["link_type"],
                                "label": lk["label"],
                                "url": lk["url"],
                                "domain": lk["domain"],
                            })
                    self._send_json({"count": len(links), "items_count": len(res["items"]), "links": links})
                    return
                if path == "/api/export":
                    fmt = (qs.get("format") or "pdf").lower()
                    res = state.run_search({**qs, "limit": 1000})
                    items = res["items"]
                    q = qs.get("q") or ""
                    title = qs.get("title") or "Offline Knowledge Vault — Results Dossier"
                    fdesc = " | ".join(
                        f"{k}={qs[k]}" for k in ("category", "tier", "format_filter", "license", "cadence") if qs.get(k)
                    )
                    stamp = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%d-%H%M")
                    if fmt == "pdf":
                        self._send_bytes(export_pdf(items, title=title, query=q, filters_desc=fdesc), "application/pdf", filename=f"okv-results-{stamp}.pdf")
                    elif fmt == "png":
                        self._send_bytes(export_png(items, title=title, query=q), "image/png", filename=f"okv-results-{stamp}.png")
                    elif fmt == "svg":
                        self._send_bytes(export_svg(items, title=title, query=q), "image/svg+xml; charset=utf-8", filename=f"okv-results-{stamp}.svg")
                    elif fmt == "csv":
                        self._send_bytes(export_csv(items), "text/csv; charset=utf-8", filename=f"okv-results-{stamp}.csv")
                    elif fmt == "json":
                        self._send_bytes(export_json(items, title=title, query=q), "application/json; charset=utf-8", filename=f"okv-results-{stamp}.json")
                    elif fmt == "md":
                        self._send_bytes(export_markdown(items, title=title, query=q), "text/markdown; charset=utf-8", filename=f"okv-results-{stamp}.md")
                    elif fmt == "txt":
                        self._send_bytes(export_links_txt(items), "text/plain; charset=utf-8", filename=f"okv-links-{stamp}.txt")
                    elif fmt == "aria2":
                        self._send_bytes(export_aria2(items), "text/plain; charset=utf-8", filename=f"okv-aria2-{stamp}.txt")
                    else:
                        self._send_json({"error": f"Unsupported export format: {fmt}"}, 400)
                    return
                if path == "/api/db/status":
                    self._send_json({"installed": state.db.exists(), "meta": state.db.get_meta() if state.db.exists() else None, "db_path": str(state.db_path)})
                    return
                if path == "/api/collections":
                    self._send_json({"collections": state.db.list_collections() if state.db.exists() else []})
                    return
                if path == "/api/drives":
                    self._send_json({
                        "drives": list_drives(),
                        "connected_vaults": state.watcher.scan_once(fire_initial=False),
                        "blank_drives": state.watcher.connected_blank_drives(),
                    })
                    return
                if path == "/api/drives/updates":
                    vp = Path(qs["path"]) if qs.get("path") else state.vault_dir
                    if not vp or not vp.exists():
                        self._send_json({"error": "No valid vault path specified"}, 400)
                        return
                    entries = load_catalog(state.catalog_file)
                    self._send_json(compute_vault_updates(vp, entries, state._status_rows()))
                    return
                if path == "/api/drives/sync-plan":
                    vp = Path(qs["path"]) if qs.get("path") else state.vault_dir
                    if not vp or not vp.exists():
                        self._send_json({"error": "No valid vault path specified"}, 400)
                        return
                    entries = load_catalog(state.catalog_file)
                    cap_v = float(qs["max_allocation_gb"]) if qs.get("max_allocation_gb") not in (None, "") else None
                    hp_v = float(qs["headroom_pct"]) if qs.get("headroom_pct") not in (None, "") else None
                    inc_new = None if "include_new_items" not in qs else (qs["include_new_items"].lower() in ("1", "true", "yes"))
                    upg_mod = None if "upgrade_models" not in qs else (qs["upgrade_models"].lower() in ("1", "true", "yes"))
                    mod_only = (qs.get("models_only") or "").lower() in ("1", "true", "yes")
                    self._send_json(plan_drive_sync(
                        vp, entries, state._status_rows(),
                        headroom_pct=hp_v, max_allocation_gb=cap_v,
                        include_new_items=inc_new, upgrade_models=upg_mod,
                        models_only=mod_only,
                    ))
                    return
                if path == "/api/drives/autostart":
                    exe = sys.executable if getattr(sys, "frozen", False) else f'"{sys.executable}" -m okv.cli'
                    self._send_json(generate_autostart_files(exe))
                    return
                if path == "/api/transfers":
                    self._send_json({"jobs": state.transfers.list_jobs(), "slow_mirrors": state.transfers.mirror_tracker.snapshot()})
                    return
                if path.startswith("/api/transfers/"):
                    jid = path[len("/api/transfers/"):]
                    j = state.transfers.get_job(jid)
                    if not j:
                        self._send_json({"error": "Job not found"}, 404)
                    else:
                        self._send_json(j)
                    return
                if path == "/api/metrics":
                    self._send_json(state._metrics())
                    return
                if path == "/api/ai/status":
                    self._send_json(state.ai.status())
                    return
                if path == "/api/ai/profiles":
                    entries = load_catalog(state.catalog_file)
                    self._send_json({"profiles": list_model_profiles(entries, vault_dir=state.vault_dir)})
                    return
                if path == "/api/ai/skills":
                    model_ref = qs.get("model") or None
                    kit_raw = qs.get("kit")
                    kit_v = int(kit_raw) if kit_raw not in (None, "", "auto", "all") else None
                    pack = state.ai.get_skill_pack(
                        model_ref=model_ref, kit=kit_v,
                        catalog_file=state.catalog_file, status_file=state.status_file, metrics_file=state.metrics_file,
                    )
                    kind_f = qs.get("kind") or None
                    cat_f = qs.get("category") or None
                    qf = (qs.get("q") or "").lower().strip()
                    skills_out = []
                    for sk in pack["skills"]:
                        if kind_f and sk["kind"] != kind_f:
                            continue
                        if cat_f and sk["category"] != cat_f:
                            continue
                        if qf and qf not in f"{sk['skill_id']} {sk['name']} {sk['category']} {' '.join(sk['triggers'])}".lower():
                            continue
                        skills_out.append({
                            "skill_id": sk["skill_id"],
                            "kind": sk["kind"],
                            "entry_id": sk.get("entry_id"),
                            "name": sk["name"],
                            "category": sk["category"],
                            "format": sk["format"],
                            "book_prefix": sk.get("book_prefix"),
                            "size_human": sk["size_human"],
                            "snapshot": sk["snapshot"],
                            "avg_label": sk["avg_label"],
                            "installed": sk["installed"],
                            "safety_level": sk["safety_level"],
                            "triggers": sk["triggers"][:12],
                            "prompt_chars": len(sk["active_prompt"]),
                            "active_prompt": sk["active_prompt"],
                        })
                    self._send_json({
                        "model_profile": pack["model_profile"],
                        "scope": pack["scope"],
                        "counts": pack["counts"],
                        "base_system_prompt": pack["base_system_prompt"],
                        "filtered_count": len(skills_out),
                        "skills": skills_out,
                    })
                    return
                if path.startswith("/api/ai/skills/"):
                    sid = urllib.parse.unquote(path[len("/api/ai/skills/"):])
                    model_ref = qs.get("model") or None
                    kit_raw = qs.get("kit")
                    kit_v = int(kit_raw) if kit_raw not in (None, "", "auto", "all") else None
                    pack = state.ai.get_skill_pack(
                        model_ref=model_ref, kit=kit_v,
                        catalog_file=state.catalog_file, status_file=state.status_file, metrics_file=state.metrics_file,
                    )
                    hit = next((s for s in pack["skills"] if s["skill_id"] == sid or s.get("entry_id") == sid), None)
                    if not hit:
                        self._send_json({"error": f"Skill '{sid}' not in scope for model '{pack['model_profile']['id']}'"}, 404)
                    else:
                        self._send_json({"model_profile": pack["model_profile"], "skill": hit})
                    return
                if path.startswith("/api/ai/exports/"):
                    fname = Path(urllib.parse.unquote(path[len("/api/ai/exports/"):])).name
                    target = (state.ai.exports_dir / fname).resolve()
                    if not str(target).startswith(str(state.ai.exports_dir.resolve())) or not target.is_file():
                        self._send_json({"error": "Export file not found"}, 404)
                        return
                    ctype, _ = mimetypes.guess_type(str(target))
                    self._send_bytes(target.read_bytes(), ctype or "application/octet-stream", filename=fname)
                    return
                if path == "/api/ai/recommend":
                    rem = int(float(qs.get("bytes") or 0))
                    self._send_json({"recommendation": recommend_model_for_bytes(rem)})
                    return
                if path == "/api/kiwix/status":
                    vp = Path(qs["path"]) if qs.get("path") else state.vault_dir
                    self._send_json(state.kiwix.status(vp))
                    return
                if path == "/api/pirateface":
                    ref = (qs.get("refresh") or "").lower() in ("1", "true", "yes")
                    track = (qs.get("track") or "all").lower()
                    pf = get_pirateface_models(refresh=ref, root=state.root)
                    if track == "stock":
                        self._send_json({"fetched_at": pf.get("fetched_at"), "source": pf.get("source"), "stock": pf.get("stock", [])})
                    elif track == "uncensored":
                        self._send_json({"fetched_at": pf.get("fetched_at"), "source": pf.get("source"), "uncensored": pf.get("uncensored", [])})
                    else:
                        self._send_json(pf)
                    return
                if path == "/api/images/search":
                    from .vector_db import default_vector_db_path
                    q = qs.get("q") or ""
                    src = qs.get("source") or None
                    bk = qs.get("book") or None
                    lim = int(qs.get("limit") or 12)
                    live = (qs.get("live") or "true").lower() not in ("0", "false", "no")
                    self._send_json(search_offline_images(
                        q,
                        vault_dir=state.vault_dir,
                        db_path=default_vector_db_path(state.vault_dir),
                        kiwix_url=f"http://127.0.0.1:{state.kiwix.port}",
                        source=src,
                        book=bk,
                        limit=lim,
                        live_kiwix_fallback=live,
                    ))
                    return
                if path == "/api/images/models":
                    self._send_json(discover_image_gen_stack(state.vault_dir))
                    return
                if path == "/api/images/select":
                    prompt = qs.get("prompt") or ""
                    style = qs.get("style") or None
                    fast = (qs.get("fast") or "").lower() in ("1", "true", "yes")
                    self._send_json(select_best_image_model(prompt, vault_dir=state.vault_dir, style=style, prefer_speed=fast))
                    return
                if path.startswith("/api/images/file/"):
                    if not state.vault_dir:
                        self._send_json({"error": "No active vault directory"}, 404)
                        return
                    rel_p = urllib.parse.unquote(path[len("/api/images/file/"):]).lstrip("/")
                    target = (state.vault_dir / rel_p).resolve()
                    vroot = state.vault_dir.resolve()
                    try:
                        in_vault = os.path.commonpath([str(vroot), str(target)]) == str(vroot)
                    except ValueError:
                        in_vault = False
                    if not in_vault or not target.is_file():
                        self._send_json({"error": "Image not found"}, 404)
                        return
                    ctype, _ = mimetypes.guess_type(str(target))
                    self._send_bytes(target.read_bytes(), ctype or "image/png")
                    return
                if path == "/api/vectors/status":
                    from .vector_db import default_vector_db_path, vector_db_status
                    vp_q = qs.get("vault") or None
                    vp = Path(vp_q).expanduser().resolve() if vp_q else state.vault_dir
                    dbp = default_vector_db_path(vp)
                    self._send_json(vector_db_status(vp, db_path=dbp))
                    return
                if path == "/api/gaps":
                    from .gaps import evaluate_gaps
                    vp_q = qs.get("vault") or None
                    vp = Path(vp_q).expanduser().resolve() if vp_q else state.vault_dir
                    self._send_json(evaluate_gaps(
                        root=state.root,
                        catalog_file=state.catalog_file,
                        vault_dir=vp,
                        status_filter=qs.get("status") or None,
                        category_filter=qs.get("category") or None,
                    ))
                    return
                if path == "/api/torrents":
                    from .torrents import search_top_torrents
                    q = qs.get("q") or ""
                    cat = qs.get("category") or None
                    mgb = float(qs["max_gb"]) if qs.get("max_gb") not in (None, "") else None
                    lim = int(qs.get("limit") or 60)
                    self._send_json(search_top_torrents(q, root=state.root, category=cat, max_gb=mgb, limit=lim))
                    return
                if path == "/api/torrents/plan":
                    from .torrents import plan_adaptive_torrents
                    vp_q = qs.get("vault") or None
                    vp = Path(vp_q).expanduser().resolve() if vp_q else state.vault_dir
                    cap_gb = float(qs["capacity_gb"]) if qs.get("capacity_gb") not in (None, "") else None
                    free_gb = float(qs["free_gb"]) if qs.get("free_gb") not in (None, "") else None
                    pct = float(qs["pct"]) if qs.get("pct") not in (None, "") else None
                    self._send_json(plan_adaptive_torrents(
                        vault_dir=vp,
                        capacity_gb=cap_gb,
                        free_gb=free_gb,
                        override_pct=pct,
                        root=state.root,
                    ))
                    return
                if path == "/api/vectors/search":
                    from .vector_db import default_vector_db_path, vector_search_multimodal
                    vp_q = qs.get("vault") or None
                    vp = Path(vp_q).expanduser().resolve() if vp_q else state.vault_dir
                    dbp = default_vector_db_path(vp)
                    q = qs.get("q") or ""
                    src = qs.get("source") or None
                    lim_img = int(qs.get("limit_images") or qs.get("limit") or 12)
                    lim_txt = int(qs.get("limit_texts") or qs.get("limit") or 12)
                    lim_aud = int(qs.get("limit_audio") or 6)
                    inc_aud = (qs.get("include_audio") or "1").lower() not in ("0", "false", "no")
                    live = (qs.get("live") or "true").lower() not in ("0", "false", "no")
                    auto_idx = (qs.get("auto_index") or "0").lower() in ("1", "true", "yes")
                    vres = vector_search_multimodal(
                        q,
                        vault_dir=vp,
                        db_path=dbp,
                        catalog_file=state.catalog_file,
                        kiwix_url=f"http://127.0.0.1:{state.kiwix.port}",
                        source=src,
                        limit_images=lim_img,
                        limit_texts=lim_txt,
                        limit_audio=lim_aud,
                        include_audio=inc_aud,
                        live_kiwix_fallback=live,
                        auto_index=auto_idx,
                    )
                    if principal and principal.get("kind") != "host_console":
                        vres["images"] = [x for x in (vres.get("images") or []) if is_entry_allowed_for_principal(x, principal)]
                        vres["texts"] = [x for x in (vres.get("texts") or []) if is_entry_allowed_for_principal(x, principal)]
                        vres["audio"] = [x for x in (vres.get("audio") or []) if is_entry_allowed_for_principal(x, principal)]
                    self._send_json(vres)
                    return
                if path.startswith("/api/voice/file/"):
                    if not state.vault_dir:
                        self._send_json({"error": "No active vault directory"}, 404)
                        return
                    fname = Path(urllib.parse.unquote(path[len("/api/voice/file/"):])).name
                    vdir = (state.vault_dir / "ai" / "voice_out").resolve()
                    target = (vdir / fname).resolve()
                    try:
                        in_dir = os.path.commonpath([str(vdir), str(target)]) == str(vdir)
                    except ValueError:
                        in_dir = False
                    if not in_dir or not target.is_file() or target.suffix.lower() not in (".wav", ".mp3", ".ogg"):
                        self._send_json({"error": "Voice audio not found"}, 404)
                        return
                    ctype, _ = mimetypes.guess_type(str(target))
                    self._send_bytes(target.read_bytes(), ctype or "audio/wav")
                    return
                if path.startswith("/api/audio/file/"):
                    if not state.vault_dir:
                        self._send_json({"error": "No active vault directory"}, 404)
                        return
                    rel_p = urllib.parse.unquote(path[len("/api/audio/file/"):]).lstrip("/")
                    target = (state.vault_dir / rel_p).resolve()
                    vroot = state.vault_dir.resolve()
                    try:
                        in_vault = os.path.commonpath([str(vroot), str(target)]) == str(vroot)
                    except ValueError:
                        in_vault = False
                    if not in_vault or not target.is_file() or target.suffix.lower() not in (".mp3", ".ogg", ".wav", ".flac", ".m4a", ".opus"):
                        self._send_json({"error": "Audio file not found"}, 404)
                        return
                    ctype, _ = mimetypes.guess_type(str(target))
                    self._send_bytes(target.read_bytes(), ctype or "audio/mpeg")
                    return
                if path == "/api/hermes/status":
                    self._send_json(hermes_status(state.vault_dir, ai_port=state.ai.port, kiwix_port=state.kiwix.port))
                    return
                if path == "/api/field-manuals/search":
                    q = qs.get("q") or ""
                    br = qs.get("branch") or None
                    fam = qs.get("family") or None
                    lim = int(qs.get("limit") or 15)
                    self._send_json(search_field_manuals(q, state.vault_dir, branch=br, family=fam, limit=lim))
                    return
                if path == "/api/agents/status":
                    vp = state.vault_dir
                    mcp_cfg_path = (vp / "ai" / "agents" / "mcp" / "mcp-config.json") if vp else None
                    mcp_cfg = json.loads(mcp_cfg_path.read_text(encoding="utf-8")) if (mcp_cfg_path and mcp_cfg_path.exists()) else None
                    self._send_json({
                        "ok": True,
                        "vault_dir": str(vp) if vp else None,
                        "provisioned": bool(mcp_cfg_path and mcp_cfg_path.exists()),
                        "mcp_config": mcp_cfg,
                        "mcp_config_path": str(mcp_cfg_path) if mcp_cfg_path else None,
                        "templates": list_agent_templates(),
                        "subagents": list_subagents(vp),
                        "skills": list_modular_skills(vp, agent_id=qs.get("agent_id") or "coordinator"),
                    })
                    return
                if path == "/api/agents/skills":
                    aid = qs.get("agent_id") or "coordinator"
                    dom = qs.get("domain") or None
                    eo = (qs.get("enabled_only") or "").lower() in ("1", "true", "yes")
                    self._send_json(list_modular_skills(state.vault_dir, agent_id=aid, domain=dom, enabled_only=eo))
                    return
                if path == "/api/agents/subagents":
                    self._send_json(list_subagents(state.vault_dir))
                    return
                if path.startswith("/api/agents/soul/"):
                    tid = path[len("/api/agents/soul/"):]
                    tmpl = AGENT_TEMPLATES.get(tid)
                    if not tmpl:
                        self._send_json({"error": f"Unknown soul template '{tid}'"}, 404)
                    else:
                        self._send_json({"ok": True, "id": tid, "name": tmpl["name"], "role": tmpl["role"], "soul_md": tmpl["soul_md"]})
                    return
                if path == "/api/onboarding/inspect":
                    vp_q = qs.get("vault") or None
                    vp = Path(vp_q).expanduser().resolve() if vp_q else state.vault_dir
                    insp = inspect_dependencies(state.root, vp)
                    vs = insp.get("vault_summary") or {}
                    rec = recommend_agent_setup(
                        vp,
                        host=insp["host"],
                        zim_count=vs.get("zim_count"),
                        image_models_ready=vs.get("image_models_ready"),
                    )
                    diag = load_last_diagnostics(vp)
                    self._send_json({
                        "ok": True,
                        "inspection": insp,
                        "recommendation": rec,
                        "last_diagnostics": diag,
                    })
                    return
                if path == "/api/onboarding/diagnostics":
                    vp_q = qs.get("vault") or None
                    vp = Path(vp_q).expanduser().resolve() if vp_q else state.vault_dir
                    self._send_json(load_last_diagnostics(vp))
                    return
                if path == "/api/android/status":
                    vp_q = qs.get("vault") or None
                    vp = Path(vp_q).expanduser().resolve() if vp_q else state.vault_dir
                    self._send_json(inspect_android_vault(vp, state.root))
                    return
                if path == "/api/archive/collections":
                    from .archive_org import list_archive_collections
                    vp_q = qs.get("vault") or None
                    vp = Path(vp_q).expanduser().resolve() if vp_q else state.vault_dir
                    self._send_json({"collections": list_archive_collections(state.catalog_file, vp)})
                    return
                if path == "/api/3d/collections":
                    from .models_3d import list_3d_collections
                    vp_q = qs.get("vault") or None
                    vp = Path(vp_q).expanduser().resolve() if vp_q else state.vault_dir
                    self._send_json({"collections": list_3d_collections(state.catalog_file, vp)})
                    return
                if path == "/api/resilience/collections":
                    from .resilience_sync import list_resilience_collections
                    vp_q = qs.get("vault") or None
                    vp = Path(vp_q).expanduser().resolve() if vp_q else state.vault_dir
                    self._send_json({"collections": list_resilience_collections(state.catalog_file, vp)})
                    return
                if path == "/api/resilience/search":
                    from .resilience_sync import search_resilience_guides
                    vp_q = qs.get("vault") or None
                    vp = Path(vp_q).expanduser().resolve() if vp_q else state.vault_dir
                    q = qs.get("q") or ""
                    src = qs.get("source") or "all"
                    lim = int(qs.get("limit") or 8)
                    self._send_json({"ok": True, **search_resilience_guides(q, vp, source=src, limit=lim)})
                    return
                if path == "/api/media/collections":
                    from .media_sync import list_media_collections
                    vp_q = qs.get("vault") or None
                    vp = Path(vp_q).expanduser().resolve() if vp_q else state.vault_dir
                    kind = qs.get("kind") or None
                    cols = [{k: v for k, v in c.items() if k != "config"} for c in list_media_collections(state.catalog_file, vp, media_kind=kind)]
                    self._send_json({"collections": cols})
                    return
                if path == "/api/media/search":
                    from .media_sync import search_audio_library, search_visual_archives
                    vp_q = qs.get("vault") or None
                    vp = Path(vp_q).expanduser().resolve() if vp_q else state.vault_dir
                    q = qs.get("q") or ""
                    kind = (qs.get("kind") or "audio").lower()
                    col = qs.get("collection") or "all"
                    lim = int(qs.get("limit") or 12)
                    fn = search_visual_archives if kind == "image" else search_audio_library
                    self._send_json({"ok": True, **fn(q, vp, collection=col, limit=lim, catalog_file=state.catalog_file)})
                    return
                if path == "/api/bulk/collections":
                    from .bulk_sync import list_bulk_collections
                    vp_q = qs.get("vault") or None
                    vp = Path(vp_q).expanduser().resolve() if vp_q else state.vault_dir
                    cols = [{k: v for k, v in c.items() if k not in ("entry", "config")} for c in list_bulk_collections(state.catalog_file, vp)]
                    self._send_json({"collections": cols})
                    return
                if path == "/api/bulk/search":
                    from .bulk_sync import search_bulk_knowledge
                    vp_q = qs.get("vault") or None
                    vp = Path(vp_q).expanduser().resolve() if vp_q else state.vault_dir
                    q = qs.get("q") or ""
                    col = qs.get("collection") or "all"
                    lim = int(qs.get("limit") or 12)
                    self._send_json({"ok": True, **search_bulk_knowledge(q, vp, collection=col, limit=lim, catalog_file=state.catalog_file)})
                    return
                if path == "/api/voice/status":
                    from .voice import discover_voice_stack
                    vp_q = qs.get("vault") or None
                    vp = Path(vp_q).expanduser().resolve() if vp_q else state.vault_dir
                    self._send_json(discover_voice_stack(vp))
                    return
                if path == "/api/browsers":
                    self._send_json({"browsers": detect_browsers()})
                    return
                if path == "/api/events":
                    self.send_response(200)
                    self.send_header("Content-Type", "text/event-stream")
                    self.send_header("Cache-Control", "no-cache")
                    self.send_header("Connection", "keep-alive")
                    self.end_headers()
                    q = state.subscribe_sse()
                    try:
                        self.wfile.write(f"data: {json.dumps({'type': 'connected', 'version': __version__})}\n\n".encode("utf-8"))
                        self.wfile.flush()
                        while True:
                            try:
                                msg = q.get(timeout=15)
                                self.wfile.write(msg.encode("utf-8"))
                                self.wfile.flush()
                            except queue.Empty:
                                self.wfile.write(b": heartbeat\n\n")
                                self.wfile.flush()
                    except (BrokenPipeError, ConnectionResetError, OSError):
                        pass
                    finally:
                        state.unsubscribe_sse(q)
                    return

                # Serve static web UI files
                rel = "index.html" if path in ("/", "") else path.lstrip("/")
                if rel == "vault-data.js":
                    # In live app mode we provide empty marker so UI connects to /api/* cleanly
                    self._send_bytes(b"window.OKV_SERVER_MODE = true;\n", "application/javascript; charset=utf-8")
                    return
                target = (static_root / rel).resolve()
                if not str(target).startswith(str(static_root.resolve())) or not target.is_file():
                    self._send_json({"error": "Not found"}, 404)
                    return
                ctype, _ = mimetypes.guess_type(str(target))
                self._send_bytes(target.read_bytes(), (ctype or "application/octet-stream") + ("; charset=utf-8" if (ctype or "").startswith(("text/", "application/javascript")) else ""))
            except Exception as ex:
                self._send_json({"error": str(ex)}, 500)

        def do_POST(self) -> None:
            parsed = urllib.parse.urlparse(self.path)
            path = parsed.path
            try:
                allowed, a_status, a_reason, principal, is_lb, cip = authorize_request(self, state, "POST", path)
                if not allowed:
                    self._send_json({"error": a_reason}, a_status)
                    return
                body = self._read_json()
                if handle_lan_post(self, state, path, body, principal, is_lb, cip):
                    return
                if path == "/api/mcp":
                    handle_mcp_http(self, state, body, principal)
                    return
                if path == "/v1/chat/completions":
                    handle_openai_proxy(self, state, "POST", path, body, principal)
                    return
                if path == "/api/db/build":
                    vp = Path(body["vault_path"]) if body.get("vault_path") else None
                    stats = state.build_db(target_vault=vp)
                    self._send_json({"ok": True, "stats": stats})
                    return
                if path == "/api/db/remove":
                    removed = False
                    if state.db_path.exists():
                        state.db_path.unlink()
                        removed = True
                    self._send_json({"ok": True, "removed": removed})
                    return
                if path == "/api/collections":
                    if not state.db.exists():
                        state.build_db()
                    name = str(body.get("name") or "").strip()
                    if not name:
                        self._send_json({"error": "Collection name required"}, 400)
                        return
                    col = state.db.save_collection(name, list(body.get("entry_ids") or []), str(body.get("description") or ""))
                    self._send_json({"ok": True, "collection": col})
                    return
                if path == "/api/collections/delete":
                    ok = state.db.delete_collection(str(body.get("name") or "")) if state.db.exists() else False
                    self._send_json({"ok": ok})
                    return
                if path == "/api/drives/fit":
                    dest = body.get("dest")
                    ids = list(body.get("entry_ids") or [])
                    include_rt = bool(body.get("include_win_linux_runtimes", True))
                    include_mac_rt = bool(body.get("include_macos_runtimes", False))
                    if not dest:
                        self._send_json({"error": "Destination path required"}, 400)
                        return
                    entries = load_catalog(state.catalog_file)
                    emap = {e["id"]: e for e in entries}
                    final_ids = list(dict.fromkeys(ids))
                    if include_rt:
                        for rid in CROSS_PLATFORM_RUNTIME_IDS:
                            if rid in emap and rid not in final_ids:
                                final_ids.append(rid)
                    if include_mac_rt:
                        for rid in MACOS_RUNTIME_IDS:
                            if rid in emap and rid not in final_ids:
                                final_ids.append(rid)
                    sel = [emap[i] for i in final_ids if i in emap]
                    dp = Path(dest).expanduser()
                    st = load_state(dp) if dp.exists() else {}
                    fit = check_fit(
                        sel,
                        dp,
                        existing_state=st,
                        headroom_pct=float(body.get("headroom_pct", 0.02)),
                        include_portable_bundle=bool(body.get("include_portable_bundle", True)),
                    )
                    rt_pool = (list(CROSS_PLATFORM_RUNTIME_IDS) if include_rt else []) + (list(MACOS_RUNTIME_IDS) if include_mac_rt else [])
                    fit["runtime_ids_added"] = [r for r in rt_pool if r in emap and r not in ids]
                    fit["recommended_ai"] = recommend_model_for_bytes(max(0, fit["remaining_after_bytes"]))
                    self._send_json(fit)
                    return
                if path == "/api/transfers/start":
                    dest = Path(body["dest"]).expanduser()
                    if state.transfers.has_running_job_for(dest):
                        self._send_json({"error": f"A transfer is already running on {dest}"}, 409)
                        return
                    ids = list(body.get("entry_ids") or [])
                    job = state.transfers.start_transfer(
                        dest=dest,
                        entry_ids=ids,
                        kit=body.get("kit"),
                        include_win_linux_runtimes=bool(body.get("include_win_linux_runtimes", True)),
                        include_macos_runtimes=bool(body.get("include_macos_runtimes", False)),
                        prune=bool(body.get("prune", True)),
                        verify=bool(body.get("verify", True)),
                        auto_update=bool(body.get("auto_update", True)),
                        dry_run=bool(body.get("dry_run", False)),
                        stage_only=bool(body.get("stage_only", False)),
                        notify=bool(body.get("notify", True)),
                        force=bool(body.get("force", False)),
                        min_speed_bps=float(body.get("min_speed_bps", DEFAULT_MIN_MIRROR_SPEED_BPS)),
                        defer_below_bps=float(body.get("defer_below_bps", DEFAULT_DEFER_SLOW_BPS)),
                        max_allocation_gb=float(body["max_allocation_gb"]) if body.get("max_allocation_gb") not in (None, "") else None,
                        headroom_pct=float(body["headroom_pct"]) if body.get("headroom_pct") not in (None, "") else None,
                    )
                    state.vault_dir = dest
                    state.ai.set_vault_dir(dest)
                    self._send_json({"ok": True, "job": job})
                    return
                if path.startswith("/api/transfers/") and path.endswith("/resume"):
                    jid = path[len("/api/transfers/") : -len("/resume")]
                    job = state.transfers.resume_job(jid, failed_only=bool(body.get("failed_only", False)))
                    state.vault_dir = Path(job["dest"]).expanduser()
                    state.ai.set_vault_dir(state.vault_dir)
                    self._send_json({"ok": True, "job": job})
                    return
                if path.startswith("/api/transfers/") and path.endswith("/cancel"):
                    jid = path[len("/api/transfers/") : -len("/cancel")]
                    ok = state.transfers.cancel_job(jid)
                    self._send_json({"ok": ok})
                    return
                if path == "/api/drives/stage":
                    dest = Path(body["dest"]).expanduser()
                    res = stage_portable_bundle(
                        dest,
                        state.root,
                        selected_ids=body.get("entry_ids"),
                        kit=body.get("kit"),
                        auto_update=bool(body.get("auto_update", True)),
                        build_db=True,
                        build_fallback_ui=True,
                    )
                    self._send_json({"ok": True, "result": res})
                    return
                if path == "/api/drives/sync-remote":
                    res = fetch_remote_metadata(state.root)
                    if res["updated"] and state.db.exists():
                        state.build_db()
                    self._send_json({"ok": True, "result": res})
                    return
                if path == "/api/drives/verify":
                    vp = Path(body.get("path") or state.vault_dir or "")
                    if not vp.exists():
                        self._send_json({"error": "Vault directory does not exist"}, 400)
                        return
                    st = load_state(vp)
                    results = []
                    bad = 0
                    for eid, rec in sorted(st.items()):
                        fp = vp / str(rec.get("file") or "")
                        if not fp.exists():
                            results.append({"id": eid, "status": "missing", "file": rec.get("file")})
                            bad += 1
                            continue
                        algo = "sha256" if "sha256" in rec else ("md5" if "md5" in rec else None)
                        if not algo:
                            results.append({"id": eid, "status": "nohash", "file": rec.get("file")})
                            continue
                        got = file_hash(fp, algo)
                        ok = got == rec[algo]
                        if not ok:
                            bad += 1
                        results.append({"id": eid, "status": "ok" if ok else "mismatch", "algo": algo, "file": rec.get("file")})
                    self._send_json({"ok": bad == 0, "checked": len(results), "bad": bad, "results": results})
                    return
                if path == "/api/drives/clean":
                    vp = Path(body.get("path") or state.vault_dir or "").expanduser()
                    if not vp.exists():
                        self._send_json({"error": "Vault directory does not exist"}, 400)
                        return
                    vp_res = vp.resolve()
                    running_here = state.transfers.has_running_job_for(vp_res)
                    res = cleanup_orphaned_files(
                        vp_res,
                        dry_run=bool(body.get("dry_run", False)),
                        parts_only=bool(body.get("parts_only", False)),
                        prune_unselected=bool(body.get("prune_unselected", False)),
                        keep_parts_for_incomplete=running_here or bool(body.get("keep_active_parts", False)),
                    )
                    if res["removed_count"] > 0 and not res["dry_run"] and state.db.exists():
                        state.build_db(target_vault=vp_res)
                    self._send_json({"ok": True, **res})
                    return
                if path == "/api/drives/sync":
                    vp = Path(body.get("path") or state.vault_dir or "").expanduser()
                    if not vp.exists():
                        self._send_json({"error": "Vault directory does not exist"}, 400)
                        return
                    if state.transfers.has_running_job_for(vp):
                        self._send_json({"error": f"A transfer is already running on {vp}"}, 409)
                        return
                    entries = load_catalog(state.catalog_file)
                    cap_v = float(body["max_allocation_gb"]) if body.get("max_allocation_gb") not in (None, "") else None
                    hp_v = float(body["headroom_pct"]) if body.get("headroom_pct") not in (None, "") else None
                    plan = plan_drive_sync(
                        vp, entries, state._status_rows(),
                        headroom_pct=hp_v,
                        max_allocation_gb=cap_v,
                        include_new_items=body.get("include_new_items"),
                        upgrade_models=body.get("upgrade_models"),
                        models_only=bool(body.get("models_only", False)),
                    )
                    if not plan["action_ids"]:
                        self._send_json({"ok": True, "up_to_date": True, "plan": plan, "job": None})
                        return
                    job = state.transfers.start_sync_plan(
                        plan,
                        prune=bool(body.get("prune", True)),
                        verify=bool(body.get("verify", True)),
                        auto_update=bool(body.get("auto_update", True)),
                        notify=bool(body.get("notify", True)),
                        dry_run=bool(body.get("dry_run", False)),
                    )
                    state.vault_dir = vp.resolve()
                    state.ai.set_vault_dir(state.vault_dir)
                    self._send_json({"ok": True, "up_to_date": False, "plan": plan, "job": job})
                    return
                if path == "/api/drives/settings":
                    vp = Path(body.get("path") or state.vault_dir or "").expanduser()
                    if not vp.exists():
                        self._send_json({"error": "Vault directory does not exist"}, 400)
                        return
                    mf_path = vp / ".okv-manifest.json"
                    mf = json.loads(mf_path.read_text(encoding="utf-8")) if mf_path.exists() else {}
                    if "max_allocation_gb" in body:
                        v = body["max_allocation_gb"]
                        mf["max_allocation_gb"] = float(v) if v not in (None, "", 0, "0") else None
                    if "headroom_pct" in body and body["headroom_pct"] not in (None, ""):
                        mf["headroom_pct"] = max(0.0, min(0.5, float(body["headroom_pct"])))
                    for bk in ("auto_update", "auto_pull_new_items", "auto_upgrade_models"):
                        if bk in body:
                            mf[bk] = bool(body[bk])
                    save_manifest(vp, mf)
                    entries = load_catalog(state.catalog_file)
                    self._send_json({"ok": True, "manifest": mf, "sync_plan": plan_drive_sync(vp, entries, state._status_rows())})
                    return
                if path == "/api/drives/autostart/install":
                    exe = sys.executable if getattr(sys, "frozen", False) else f'"{sys.executable}" -m okv.cli'
                    info = generate_autostart_files(exe)
                    tp = Path(info["target_path"])
                    tp.parent.mkdir(parents=True, exist_ok=True)
                    tp.write_text(info["content"], encoding="utf-8")
                    self._send_json({"ok": True, "installed_path": str(tp), **info})
                    return
                if path == "/api/sync-catalog":
                    doc = load_catalog_doc(state.catalog_file)
                    entries = doc["entries"]
                    rows = check_entries(entries, workers=int(body.get("workers", 8)))
                    new_doc, changes = sync_catalog_from_rows(doc, rows, dry_run=bool(body.get("dry_run", False)))
                    if changes and not body.get("dry_run", False):
                        errs = validate_catalog(new_doc["entries"])
                        if errs:
                            raise ValueError(f"Validation failed: {errs[0]}")
                        save_catalog_doc(new_doc, state.catalog_file)
                    hist = update_history(load_history(state.history_file), new_doc["entries"], rows)
                    save_history(state.history_file, hist)
                    metrics = compute_metrics(new_doc["entries"], rows, hist)
                    save_metrics(state.metrics_file, metrics)
                    state.status_file.parent.mkdir(parents=True, exist_ok=True)
                    state.status_file.write_text(
                        json.dumps({"checked_at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"), "rows": rows}, indent=1),
                        encoding="utf-8",
                    )
                    if not body.get("dry_run", False):
                        write_status_md(state.root / "STATUS.md", rows, metrics)
                        write_catalog_md(new_doc["entries"], state.root / "CATALOG.md", metrics)
                        write_kits_md(new_doc["entries"], state.root / "KITS.md")
                        if state.db.exists():
                            state.build_db()
                    self._send_json({"ok": True, "changes": changes, "checked": len(rows), "summary": metrics["summary"]})
                    return
                if path == "/api/ai/start":
                    st = state.ai.start(
                        body.get("model_path"),
                        ctx_size=int(body.get("ctx_size", 4096)),
                        threads=int(body["threads"]) if body.get("threads") else None,
                    )
                    self._send_json({"ok": True, "status": st})
                    return
                if path == "/api/ai/stop":
                    self._send_json({"ok": True, "status": state.ai.stop()})
                    return
                if path == "/api/ai/skills/match":
                    prompt = str(body.get("prompt") or "").strip()
                    kit_v = int(body["kit"]) if body.get("kit") not in (None, "", "auto", "all") else None
                    pack = state.ai.get_skill_pack(
                        model_ref=body.get("model") or None, kit=kit_v,
                        catalog_file=state.catalog_file, status_file=state.status_file, metrics_file=state.metrics_file,
                    )
                    routed = route_skills(pack, prompt, pinned_skill_ids=body.get("pinned_skills") or [])
                    self._send_json({"ok": True, "model_profile": pack["model_profile"], **routed})
                    return
                if path == "/api/ai/skills/build":
                    kit_v = int(body["kit"]) if body.get("kit") not in (None, "", "auto", "all") else None
                    out_dir = Path(body["out_dir"]).expanduser() if body.get("out_dir") else None
                    built = state.ai.build_skills_to_disk(
                        model_ref=body.get("model") or None,
                        all_models=bool(body.get("all_models", False)),
                        kit=kit_v,
                        out_root=out_dir,
                    )
                    if state.db.exists():
                        state.build_db()
                    self._send_json({"ok": True, "packs": built})
                    return
                if path == "/api/ai/tool":
                    tname = str(body.get("name") or "").strip()
                    targs = body.get("arguments") or {}
                    p_prof = (principal or {}).get("profile") or {}
                    is_host = not principal or principal.get("kind") == "host_console"
                    prof_sql = bool(resolve_model_profile(body.get("model") or None).get("allow_sql", True)) if body.get("model") else True
                    allow_sql_eff = prof_sql and (is_host or str(p_prof.get("db_access") or "") == "readonly_sql")
                    if tname == "query_vault_sql" and not allow_sql_eff:
                        self._send_json({"error": "SQL queries require db_access='readonly_sql' for your profile"}, 403)
                        return
                    res = state.ai.execute_tool(
                        tname,
                        targs,
                        db=state.db if state.db.exists() else None,
                        catalog_file=state.catalog_file,
                        status_file=state.status_file,
                        metrics_file=state.metrics_file,
                        allow_sql=allow_sql_eff,
                    )
                    self._send_json(res, status=200 if res.get("ok") else 400)
                    return
                if path == "/api/ai/chat":
                    prompt = str(body.get("prompt") or "").strip()
                    if not prompt:
                        self._send_json({"error": "Prompt is required"}, 400)
                        return
                    is_host = not principal or principal.get("kind") == "host_console"
                    req_model = str(body.get("model") or "")
                    if not is_host and req_model and not is_model_allowed_for_principal(req_model, principal):
                        self._send_json({"error": "Requested model track is blocked for your access profile"}, 403)
                        return
                    if not is_host:
                        ok_q, q_err = ensure_lan_store(state).check_and_consume_ai_quota(principal)
                        if not ok_q:
                            self._send_json({"error": q_err}, 429)
                            return
                    kit_v = int(body["kit"]) if body.get("kit") not in (None, "", "auto", "all") else None
                    max_tok = int(body["max_tokens"]) if body.get("max_tokens") else None
                    if not is_host:
                        cap_tok = int(((principal or {}).get("profile") or {}).get("ai_max_tokens") or 1024)
                        max_tok = min(max_tok or cap_tok, cap_tok)
                    with state.ai_limiter.slot(timeout=45.0) as acquired:
                        if not acquired:
                            self._send_json({"error": "Local AI queue is full or disabled for LAN right now. Try again shortly."}, 503)
                            return
                        reply = state.ai.chat(
                            prompt,
                            history=body.get("history"),
                            model=body.get("model"),
                            model_profile=body.get("model_profile"),
                            kit=kit_v,
                            pinned_skills=body.get("pinned_skills"),
                            use_rag=bool(body.get("use_rag", True)),
                            execute_tools=bool(body.get("execute_tools", True)),
                            max_tokens=max_tok,
                            temperature=float(body["temperature"]) if body.get("temperature") is not None else None,
                            db=state.db if state.db.exists() else None,
                            catalog_file=state.catalog_file,
                            status_file=state.status_file,
                            metrics_file=state.metrics_file,
                        )
                    self._send_json(reply)
                    return
                if path == "/api/kiwix/start":
                    vp = Path(body.get("path") or state.vault_dir or "")
                    if not vp.exists():
                        self._send_json({"error": "Select a valid vault directory containing .zim files first"}, 400)
                        return
                    self._send_json({"ok": True, "status": state.kiwix.start(vp, lan=state.lan)})
                    return
                if path == "/api/kiwix/stop":
                    self._send_json({"ok": True, "status": state.kiwix.stop()})
                    return
                if path == "/api/pirateface/refresh":
                    pf = get_pirateface_models(
                        stock_n=int(body.get("stock_n") or 5),
                        uncensored_n=int(body.get("uncensored_n") or 5),
                        refresh=True,
                        root=state.root,
                    )
                    self._send_json({"ok": True, **pf})
                    return
                if path == "/api/images/index":
                    from .vector_db import default_vector_db_path
                    if not state.vault_dir:
                        self._send_json({"error": "No active vault directory mounted"}, 400)
                        return
                    res = index_vault_images(
                        state.vault_dir,
                        db_path=default_vector_db_path(state.vault_dir),
                        kiwix_url=f"http://127.0.0.1:{state.kiwix.port}" if body.get("include_kiwix", True) else None,
                        seed_zim_topics=body.get("topics") or None,
                    )
                    self._send_json(res)
                    return
                if path == "/api/images/generate":
                    prompt = str(body.get("prompt") or "").strip()
                    if not prompt:
                        self._send_json({"error": "Prompt is required"}, 400)
                        return
                    if not state.vault_dir:
                        self._send_json({"error": "No active vault directory mounted"}, 400)
                        return
                    res = generate_offline_image(
                        prompt,
                        vault_dir=state.vault_dir,
                        model_id=body.get("model_id") or None,
                        style=body.get("style") or None,
                        width=int(body.get("width") or 512),
                        height=int(body.get("height") or 512),
                        steps=int(body["steps"]) if body.get("steps") else None,
                        seed=int(body.get("seed", -1)),
                        prefer_speed=bool(body.get("prefer_speed", False)),
                    )
                    self._send_json(res, status=200 if res.get("ok") else 400)
                    return
                if path == "/api/hermes/setup":
                    vp = Path(body.get("path") or state.vault_dir or "").expanduser()
                    if not vp.exists():
                        self._send_json({"error": "Vault directory does not exist"}, 400)
                        return
                    st = setup_hermes_agent(
                        vp,
                        ai_port=state.ai.port,
                        kiwix_port=state.kiwix.port,
                        okv_port=self.server.server_port,  # type: ignore[attr-defined]
                    )
                    self._send_json(st)
                    return
                if path == "/api/hermes/run":
                    prompt = str(body.get("prompt") or "").strip()
                    if not prompt:
                        self._send_json({"error": "Prompt is required"}, 400)
                        return
                    res = run_hermes_agent_task(
                        prompt,
                        vault_dir=state.vault_dir,
                        ai_harness=state.ai,
                        db=state.db if state.db.exists() else None,
                        catalog_file=state.catalog_file,
                        status_file=state.status_file,
                        metrics_file=state.metrics_file,
                        kiwix_port=state.kiwix.port,
                        execute_generation=bool(body.get("execute_generation", False)),
                    )
                    self._send_json(res)
                    return
                if path == "/api/agents/provision":
                    vp = Path(body.get("path") or state.vault_dir or "").expanduser()
                    if not vp.exists():
                        self._send_json({"error": "Vault directory does not exist"}, 400)
                        return
                    self._send_json(provision_agent_workspace(vp, ai_port=state.ai.port, kiwix_port=state.kiwix.port, okv_port=self.server.server_port))  # type: ignore[attr-defined]
                    return
                if path == "/api/agents/skills/toggle":
                    if not state.vault_dir:
                        self._send_json({"error": "No active vault directory mounted"}, 400)
                        return
                    res = toggle_modular_skill(
                        state.vault_dir,
                        str(body.get("skill_id") or ""),
                        bool(body.get("enabled", True)),
                        agent_id=str(body.get("agent_id") or "coordinator"),
                    )
                    self._send_json(res, status=200 if res.get("ok") else 400)
                    return
                if path == "/api/agents/spawn":
                    if not state.vault_dir:
                        self._send_json({"error": "No active vault directory mounted"}, 400)
                        return
                    res = spawn_specialized_agent(
                        state.vault_dir,
                        template=str(body.get("template") or "home-automation"),
                        name=body.get("name") or None,
                        task=str(body.get("task") or ""),
                        skills=body.get("skills") if isinstance(body.get("skills"), list) else None,
                        tools=body.get("tools") if isinstance(body.get("tools"), list) else None,
                        custom_soul=body.get("custom_soul") or None,
                        model_profile=body.get("model_profile") or None,
                    )
                    self._send_json(res, status=200 if res.get("ok") else 400)
                    return
                if path == "/api/agents/run":
                    if not state.vault_dir:
                        self._send_json({"error": "No active vault directory mounted"}, 400)
                        return
                    aid = str(body.get("agent_id") or "coordinator")
                    prompt = str(body.get("prompt") or "").strip()
                    if not prompt:
                        self._send_json({"error": "Prompt is required"}, 400)
                        return
                    if principal and principal.get("kind") != "host_console" and not is_agent_allowed_for_principal(aid, principal):
                        self._send_json({"error": f"Agent '{aid}' is not allowed for your access profile"}, 403)
                        return
                    with state.ai_limiter.slot(timeout=45.0) as acquired:
                        if not acquired:
                            self._send_json({"error": "Local AI queue is full or disabled for LAN right now."}, 503)
                            return
                        res = run_specialized_agent(
                            state.vault_dir,
                            aid,
                            prompt,
                            ai_harness=state.ai,
                            db=state.db if state.db.exists() else None,
                            catalog_file=state.catalog_file,
                            status_file=state.status_file,
                            metrics_file=state.metrics_file,
                            kiwix_port=state.kiwix.port,
                        )
                    self._send_json(res, status=200 if res.get("ok") else 400)
                    return
                if path == "/api/agents/stop":
                    if not state.vault_dir:
                        self._send_json({"error": "No active vault directory mounted"}, 400)
                        return
                    res = stop_subagent(state.vault_dir, str(body.get("agent_id") or ""))
                    self._send_json(res, status=200 if res.get("ok") else 400)
                    return
                if path == "/api/onboarding/install":
                    vp = Path(body["vault_path"]).expanduser().resolve() if body.get("vault_path") else state.vault_dir
                    sel_ids = list(body.get("selected_ids") or [])
                    res = install_selected_dependencies(
                        state.root,
                        vp,
                        sel_ids,
                        ai_port=state.ai.port,
                        kiwix_port=state.kiwix.port,
                        okv_port=self.server.server_port,  # type: ignore[attr-defined]
                        dry_run=bool(body.get("dry_run", False)),
                        allow_launch_gui_installers=bool(body.get("allow_launch_gui_installers", False)),
                    )
                    if vp and (vp / DEFAULT_DB_NAME).exists() and "vault_db" in sel_ids:
                        state.db_path = vp / DEFAULT_DB_NAME
                        state.db = VaultDatabase(state.db_path)
                    self._send_json(res)
                    return
                if path == "/api/onboarding/launch":
                    vp = Path(body["vault_path"]).expanduser().resolve() if body.get("vault_path") else state.vault_dir
                    if vp and vp.exists():
                        state.vault_dir = vp
                        state.ai.set_vault_dir(vp)
                    res = launch_onboarding_session(
                        state.root,
                        vp,
                        selected_deps=list(body.get("selected_deps") or []) if body.get("selected_deps") is not None else None,
                        agent_template=str(body.get("agent_template") or "coordinator"),
                        agent_name=body.get("agent_name") or None,
                        model_path=body.get("model_path") or None,
                        start_kiwix=bool(body.get("start_kiwix", True)),
                        start_ai=bool(body.get("start_ai", True)),
                        ai_harness=state.ai,
                        kiwix_mgr=state.kiwix,
                        ai_port=state.ai.port,
                        kiwix_port=state.kiwix.port,
                        okv_port=self.server.server_port,  # type: ignore[attr-defined]
                    )
                    if vp and (vp / DEFAULT_DB_NAME).exists():
                        state.db_path = vp / DEFAULT_DB_NAME
                        state.db = VaultDatabase(state.db_path)
                    self._send_json(res)
                    return
                if path == "/api/android/adb-install":
                    vp = Path(body["vault_path"]).expanduser().resolve() if body.get("vault_path") else state.vault_dir
                    apk_paths = list(body.get("apk_paths") or [])
                    if not apk_paths:
                        st_and = inspect_android_vault(vp, state.root)
                        if body.get("all"):
                            apk_paths = [c["apk_path"] for c in st_and["companions"] if c["bundled"] and c["apk_path"]]
                        elif st_and["okv_android_apk_path"]:
                            apk_paths = [st_and["okv_android_apk_path"]]
                    res = install_apks_via_adb(
                        apk_paths,
                        serial=body.get("serial") or None,
                        dry_run=bool(body.get("dry_run", False)),
                    )
                    self._send_json(res)
                    return
                if path == "/api/archive/sync":
                    from .archive_org import sync_archive_collection
                    vp = Path(body["vault_path"]).expanduser().resolve() if body.get("vault_path") else state.vault_dir
                    if not vp:
                        self._send_json({"error": "No vault_path specified"}, 400)
                        return
                    col_id = str(body.get("id") or body.get("collection") or "").strip()
                    if not col_id:
                        self._send_json({"error": "Missing collection or id"}, 400)
                        return
                    res = sync_archive_collection(
                        col_id,
                        vp,
                        catalog_file=state.catalog_file,
                        max_gb=float(body["max_gb"]) if body.get("max_gb") not in (None, "") else None,
                        max_items=int(body.get("max_items") or 60),
                        dry_run=bool(body.get("dry_run", True)),
                        verify=bool(body.get("verify", True)),
                    )
                    self._send_json(res)
                    return
                if path == "/api/3d/sync":
                    from .models_3d import list_3d_collections, sync_3d_collection
                    vp = Path(body["vault_path"]).expanduser().resolve() if body.get("vault_path") else state.vault_dir
                    if not vp:
                        self._send_json({"error": "No vault_path specified"}, 400)
                        return
                    col_id = str(body.get("id") or body.get("collection") or "").strip()
                    if col_id.lower() == "all" or body.get("all"):
                        cols = list_3d_collections(state.catalog_file, vp)
                        reports = [
                            sync_3d_collection(
                                c["id"], vp,
                                catalog_file=state.catalog_file,
                                max_gb=float(body["max_gb"]) if body.get("max_gb") not in (None, "") else None,
                                max_items=int(body["max_items"]) if body.get("max_items") not in (None, "") else None,
                                dry_run=bool(body.get("dry_run", True)),
                                verify=bool(body.get("verify", True)),
                            )
                            for c in cols
                        ]
                        self._send_json({"ok": True, "reports": reports})
                        return
                    if not col_id:
                        self._send_json({"error": "Missing id, collection, or all=true"}, 400)
                        return
                    res = sync_3d_collection(
                        col_id, vp,
                        catalog_file=state.catalog_file,
                        max_gb=float(body["max_gb"]) if body.get("max_gb") not in (None, "") else None,
                        max_items=int(body["max_items"]) if body.get("max_items") not in (None, "") else None,
                        dry_run=bool(body.get("dry_run", True)),
                        verify=bool(body.get("verify", True)),
                    )
                    self._send_json(res)
                    return
                if path == "/api/resilience/sync":
                    from .resilience_sync import list_resilience_collections, sync_resilience_collection
                    vp = Path(body["vault_path"]).expanduser().resolve() if body.get("vault_path") else state.vault_dir
                    if not vp:
                        self._send_json({"error": "No vault_path specified"}, 400)
                        return
                    col_id = str(body.get("id") or body.get("collection") or "").strip()
                    inc_pdfs = None if "include_pdfs" not in body else bool(body["include_pdfs"])
                    if col_id.lower() == "all" or body.get("all"):
                        cols = list_resilience_collections(state.catalog_file, vp)
                        reports = [
                            sync_resilience_collection(
                                c["id"], vp,
                                catalog_file=state.catalog_file,
                                max_gb=float(body["max_gb"]) if body.get("max_gb") not in (None, "") else None,
                                max_items=int(body["max_items"]) if body.get("max_items") not in (None, "") else None,
                                include_pdfs=inc_pdfs,
                                dry_run=bool(body.get("dry_run", True)),
                                verify=bool(body.get("verify", True)),
                            )
                            for c in cols
                        ]
                        self._send_json({"ok": True, "reports": reports})
                        return
                    if not col_id:
                        self._send_json({"error": "Missing id, collection, or all=true"}, 400)
                        return
                    res = sync_resilience_collection(
                        col_id, vp,
                        catalog_file=state.catalog_file,
                        max_gb=float(body["max_gb"]) if body.get("max_gb") not in (None, "") else None,
                        max_items=int(body["max_items"]) if body.get("max_items") not in (None, "") else None,
                        include_pdfs=inc_pdfs,
                        dry_run=bool(body.get("dry_run", True)),
                        verify=bool(body.get("verify", True)),
                    )
                    self._send_json(res)
                    return
                if path == "/api/media/sync":
                    from .media_sync import list_media_collections, sync_media_collection
                    vp = Path(body["vault_path"]).expanduser().resolve() if body.get("vault_path") else state.vault_dir
                    if not vp:
                        self._send_json({"error": "No vault_path specified"}, 400)
                        return
                    col_id = str(body.get("id") or body.get("collection") or "").strip()
                    if col_id.lower() == "all" or body.get("all"):
                        cols = list_media_collections(state.catalog_file, vp, media_kind=body.get("kind") or None)
                        reports = [
                            sync_media_collection(
                                c["id"], vp, catalog_file=state.catalog_file,
                                max_gb=float(body["max_gb"]) if body.get("max_gb") not in (None, "") else None,
                                max_items=int(body["max_items"]) if body.get("max_items") not in (None, "") else None,
                                dry_run=bool(body.get("dry_run", True)), verify=bool(body.get("verify", True)),
                            )
                            for c in cols
                        ]
                        self._send_json({"ok": True, "reports": reports})
                        return
                    if not col_id:
                        self._send_json({"error": "Missing id, collection, or all=true"}, 400)
                        return
                    self._send_json(sync_media_collection(
                        col_id, vp, catalog_file=state.catalog_file,
                        max_gb=float(body["max_gb"]) if body.get("max_gb") not in (None, "") else None,
                        max_items=int(body["max_items"]) if body.get("max_items") not in (None, "") else None,
                        dry_run=bool(body.get("dry_run", True)), verify=bool(body.get("verify", True)),
                    ))
                    return
                if path == "/api/bulk/sync":
                    from .bulk_sync import list_bulk_collections, sync_bulk_collection
                    vp = Path(body["vault_path"]).expanduser().resolve() if body.get("vault_path") else state.vault_dir
                    if not vp:
                        self._send_json({"error": "No vault_path specified"}, 400)
                        return
                    col_id = str(body.get("id") or body.get("collection") or "").strip()
                    if col_id.lower() == "all" or body.get("all"):
                        cols = list_bulk_collections(state.catalog_file, vp)
                        reports = [
                            sync_bulk_collection(
                                c["id"], vp, catalog_file=state.catalog_file,
                                max_gb=float(body["max_gb"]) if body.get("max_gb") not in (None, "") else None,
                                max_items=int(body["max_items"]) if body.get("max_items") not in (None, "") else None,
                                dry_run=bool(body.get("dry_run", True)), verify=bool(body.get("verify", True)),
                            )
                            for c in cols
                        ]
                        self._send_json({"ok": True, "reports": reports})
                        return
                    if not col_id:
                        self._send_json({"error": "Missing id, collection, or all=true"}, 400)
                        return
                    self._send_json(sync_bulk_collection(
                        col_id, vp, catalog_file=state.catalog_file,
                        max_gb=float(body["max_gb"]) if body.get("max_gb") not in (None, "") else None,
                        max_items=int(body["max_items"]) if body.get("max_items") not in (None, "") else None,
                        dry_run=bool(body.get("dry_run", True)), verify=bool(body.get("verify", True)),
                    ))
                    return
                if path == "/api/vectors/index":
                    from .vector_db import default_vector_db_path, index_vault_vectors
                    vp = Path(body["vault_path"]).expanduser().resolve() if body.get("vault_path") else state.vault_dir
                    if not vp or not vp.exists():
                        self._send_json({"error": "No active vault directory mounted"}, 400)
                        return
                    dbp = default_vector_db_path(vp)
                    res = index_vault_vectors(
                        vp,
                        db_path=dbp,
                        catalog_file=state.catalog_file,
                        kiwix_url=f"http://127.0.0.1:{state.kiwix.port}" if body.get("include_kiwix", False) else None,
                        seed_zim_topics=body.get("topics") or None,
                        max_images=int(body.get("max_images") or 50000),
                        max_texts=int(body.get("max_texts") or 80000),
                        incremental=bool(body.get("incremental", False)),
                    )
                    self._send_json(res)
                    return
                if path == "/api/gaps/update":
                    from .gaps import upsert_gap
                    cids = body.get("catalog_ids")
                    if isinstance(cids, str):
                        cids = [x.strip() for x in cids.split(",") if x.strip()]
                    res = upsert_gap(
                        gap_id=body.get("id") or body.get("gap_id") or None,
                        title=body.get("title"),
                        category=body.get("category"),
                        status=body.get("status"),
                        priority=body.get("priority"),
                        summary=body.get("summary"),
                        workflow_impact=body.get("workflow_impact"),
                        how_to_fill=body.get("how_to_fill"),
                        catalog_ids=cids if isinstance(cids, list) else None,
                        root=state.root,
                    )
                    self._send_json(res, status=200 if res.get("ok") else 400)
                    return
                if path == "/api/torrents/refresh":
                    from .torrents import refresh_top_torrents
                    res = refresh_top_torrents(
                        root=state.root,
                        include_live_feeds=bool(body.get("include_live", True)),
                        write_status=True,
                    )
                    self._send_json(res)
                    return
                if path == "/api/torrents/pin":
                    from .torrents import set_torrent_pin
                    vp = Path(body["vault_path"]).expanduser().resolve() if body.get("vault_path") else state.vault_dir
                    if not vp or not vp.exists():
                        self._send_json({"error": "No active vault directory mounted"}, 400)
                        return
                    res = set_torrent_pin(vp, str(body.get("id") or body.get("torrent_id") or ""), pinned=bool(body.get("pinned", True)))
                    self._send_json(res, status=200 if res.get("ok") else 400)
                    return
                if path == "/api/torrents/sync":
                    from .torrents import sync_adaptive_torrents
                    vp = Path(body["vault_path"]).expanduser().resolve() if body.get("vault_path") else state.vault_dir
                    if not vp or not vp.exists():
                        self._send_json({"error": "No active vault directory mounted"}, 400)
                        return
                    pct = float(body["pct"]) if body.get("pct") not in (None, "") else None
                    max_it = int(body["max_items"]) if body.get("max_items") not in (None, "") else None
                    res = sync_adaptive_torrents(
                        vp,
                        override_pct=pct,
                        category_weights=body.get("category_weights") if isinstance(body.get("category_weights"), dict) else None,
                        dry_run=bool(body.get("dry_run", True)),
                        max_items=max_it,
                        seed_time_minutes=int(body.get("seed_time_minutes") or 0),
                        rate_limit=body.get("rate_limit") or None,
                        root=state.root,
                    )
                    self._send_json(res)
                    return
                if path == "/api/voice/speak":
                    from .voice import speak_offline_text
                    vp = Path(body["vault_path"]).expanduser().resolve() if body.get("vault_path") else state.vault_dir
                    res = speak_offline_text(str(body.get("text") or ""), vp, voice_hint=str(body.get("voice") or ""))
                    if res.get("ok") and res.get("wav_path"):
                        res["audio_url"] = f"/api/voice/file/{urllib.parse.quote(Path(res['wav_path']).name)}"
                    self._send_json(res)
                    return
                if path == "/api/voice/transcribe":
                    from .voice import transcribe_offline_audio
                    vp = Path(body["vault_path"]).expanduser().resolve() if body.get("vault_path") else state.vault_dir
                    self._send_json(transcribe_offline_audio(
                        str(body.get("audio_path") or ""), vp,
                        model_hint=str(body.get("model") or ""), language=str(body.get("language") or "auto"),
                    ))
                    return
                if path == "/api/config":
                    allowed = {
                        "first_run_complete", "active_vault", "auto_update_on_plugin",
                        "preferred_browser", "search_mode", "theme", "remote_catalog_sync",
                        "model_refresh_hours",
                    }
                    for k, v in body.items():
                        if k in allowed:
                            state.config[k] = v
                    if "active_vault" in body and body["active_vault"]:
                        vp = Path(body["active_vault"]).expanduser()
                        if vp.exists():
                            state.vault_dir = vp.resolve()
                            state.ai.set_vault_dir(state.vault_dir)
                    if "model_refresh_hours" in body:
                        try:
                            state.watcher.periodic_refresh_seconds = max(0.0, float(body["model_refresh_hours"] or 0.0) * 3600.0)
                        except (TypeError, ValueError):
                            pass
                    save_user_config(state.config)
                    self._send_json({"ok": True, "config": state.config})
                    return
                if path == "/api/open-browser":
                    bid = str(body.get("browser") or state.config.get("preferred_browser") or "default")
                    url = str(body.get("url") or f"http://127.0.0.1:{self.server.server_port}/")  # type: ignore[attr-defined]
                    state.config["preferred_browser"] = bid
                    save_user_config(state.config)
                    opened = open_in_browser(url, bid)
                    self._send_json({"ok": opened, "browser": bid, "url": url})
                    return
                if path == "/api/site/build":
                    out = Path(body.get("out_dir") or (state.root / "site"))
                    res = build_static_site(
                        out_dir=out,
                        catalog_file=state.catalog_file,
                        status_file=state.status_file,
                        history_file=state.history_file,
                        metrics_file=state.metrics_file,
                        local_vault_dir=state.vault_dir,
                    )
                    self._send_json({"ok": True, "result": res})
                    return

                self._send_json({"error": f"Unknown API endpoint: {path}"}, 404)
            except Exception as ex:
                self._send_json({"error": str(ex)}, 400)

    return Handler


def create_server(
    *,
    root: Path | None = None,
    vault_dir: Path | None = None,
    db_path: Path | None = None,
    host: str = "127.0.0.1",
    port: int = 8765,
    lan: bool = False,
    start_watcher: bool = True,
) -> tuple[ThreadingHTTPServer, OKVAppState, int]:
    bind_host = "0.0.0.0" if lan else host
    actual_port = _pick_free_port(bind_host, port)
    app_state = OKVAppState(root or find_root(), vault_dir=vault_dir, db_path=db_path, lan=lan)
    if start_watcher:
        app_state.watcher.start()
    server = ThreadingHTTPServer((bind_host, actual_port), make_handler(app_state))
    server.daemon_threads = True
    return server, app_state, actual_port


def serve_forever(
    *,
    root: Path | None = None,
    vault_dir: Path | None = None,
    host: str = "127.0.0.1",
    port: int = 8765,
    lan: bool = False,
    open_browser: bool = True,
    browser: str | None = None,
    wizard: bool = False,
    onboarding: bool = False,
) -> None:
    server, state, actual_port = create_server(root=root, vault_dir=vault_dir, host=host, port=port, lan=lan)
    frag = "#wizard" if wizard else ("#onboarding" if onboarding else "")
    url = f"http://127.0.0.1:{actual_port}/" + frag
    print(f"Offline Knowledge Vault v{__version__} running at {url}")
    if lan:
        lip = _get_lan_ip()
        if lip:
            print(f"LAN access URL: http://{lip}:{actual_port}/")
    print(f"Database: {'SQLite FTS5 (' + str(state.db_path) + ')' if state.db.exists() else 'Direct catalog mode (install DB from UI or `okv db build`)'}")
    print("Plug-in drive auto-sync watcher: ACTIVE  (press Ctrl+C to stop)")

    if open_browser:
        chosen = browser or state.config.get("preferred_browser") or "default"
        threading.Timer(0.35, lambda: open_in_browser(url, chosen)).start()

    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down...")
    finally:
        state.watcher.stop()
        state.ai.stop()
        state.kiwix.stop()
        server.server_close()
