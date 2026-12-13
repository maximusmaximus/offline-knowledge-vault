#!/usr/bin/env python3
"""Standalone desktop application launcher (`okv-app` / `okv-app-windows-x86_64.exe`).

Starts the local Offline Knowledge Vault HTTP/SSE server + plug-in USB drive auto-sync
watcher, opens the user's chosen browser (Chrome, Edge, Firefox, Brave, etc.), and displays
a minimal cross-platform control window when a display & tkinter are available (falling back
cleanly to terminal mode on headless Linux).
"""
from __future__ import annotations

import argparse
import sys
import threading
from pathlib import Path

_ROOT = Path(__file__).resolve().parent.parent
if (_ROOT / "okv" / "__init__.py").exists() and str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from okv import __version__, find_root, load_user_config, save_user_config  # noqa: E402
from okv.server import create_server, detect_browsers, open_in_browser  # noqa: E402


def _run_tk_controller(url: str, lan_url: str | None, state, shutdown_cb) -> bool:
    """Optional lightweight native control window for choosing browser, copying URL, and quitting."""
    try:
        import tkinter as tk
        from tkinter import ttk
    except Exception:
        return False

    try:
        root = tk.Tk()
    except Exception:
        return False

    root.title(f"Offline Knowledge Vault v{__version__}")
    root.geometry("470x270")
    root.resizable(False, False)
    root.configure(bg="#0f172a")

    fg = "#f1f5f9"
    dim = "#94a3b8"
    bg = "#0f172a"

    tk.Label(root, text="Offline Knowledge Vault", font=("Segoe UI", 15, "bold"), bg=bg, fg=fg).pack(pady=(16, 2))
    tk.Label(root, text=f"v{__version__} · Local App Server & Drive Auto-Sync Running", font=("Segoe UI", 9), bg=bg, fg=dim).pack()

    url_frame = tk.Frame(root, bg="#15213a", highlightbackground="#243554", highlightthickness=1)
    url_frame.pack(fill="x", padx=22, pady=12)
    tk.Label(url_frame, text=url, font=("Consolas", 10, "bold"), bg="#15213a", fg="#38bdf8").pack(pady=6)
    if lan_url:
        tk.Label(url_frame, text=f"LAN: {lan_url}", font=("Consolas", 8.5), bg="#15213a", fg=dim).pack(pady=(0, 6))

    browsers = detect_browsers()
    b_names = [b["name"] for b in browsers]
    b_map = {b["name"]: b["id"] for b in browsers}
    pref = state.config.get("preferred_browser", "default")
    initial = next((b["name"] for b in browsers if b["id"] == pref), b_names[0])

    pick_row = tk.Frame(root, bg=bg)
    pick_row.pack(fill="x", padx=22, pady=4)
    tk.Label(pick_row, text="Browser:", bg=bg, fg=dim, font=("Segoe UI", 9)).pack(side="left", padx=(0, 8))
    b_var = tk.StringVar(value=initial)
    combo = ttk.Combobox(pick_row, textvariable=b_var, values=b_names, state="readonly", width=32)
    combo.pack(side="left", fill="x", expand=True)

    def do_open(target_url: str = url):
        bid = b_map.get(b_var.get(), "default")
        state.config["preferred_browser"] = bid
        save_user_config(state.config)
        open_in_browser(target_url, bid)

    def do_copy():
        root.clipboard_clear()
        root.clipboard_append(url)

    def do_quit():
        shutdown_cb()
        root.destroy()

    btn_row = tk.Frame(root, bg=bg)
    btn_row.pack(pady=14)
    tk.Button(btn_row, text="Open in Browser", command=do_open, bg="#0ea5e9", fg="#ffffff", relief="flat", padx=14, pady=6, font=("Segoe UI", 9, "bold")).pack(side="left", padx=4)
    tk.Button(btn_row, text="Setup Wizard", command=lambda: do_open(url.split("#")[0] + "#wizard"), bg="#1e293b", fg=fg, relief="flat", padx=12, pady=6, font=("Segoe UI", 9)).pack(side="left", padx=4)
    tk.Button(btn_row, text="Copy URL", command=do_copy, bg="#1e293b", fg=fg, relief="flat", padx=10, pady=6, font=("Segoe UI", 9)).pack(side="left", padx=4)
    tk.Button(btn_row, text="Stop & Exit", command=do_quit, bg="#7f1d1d", fg="#fecaca", relief="flat", padx=10, pady=6, font=("Segoe UI", 9)).pack(side="left", padx=4)

    db_state = "SQLite FTS5 installed" if state.db.exists() else "Direct catalog search (install DB inside app)"
    tk.Label(root, text=f"DB: {db_state}  |  Plug-in USB watcher: ACTIVE", font=("Segoe UI", 8), bg=bg, fg="#64748b").pack(side="bottom", pady=8)

    root.protocol("WM_DELETE_WINDOW", do_quit)
    root.mainloop()
    return True


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(prog="okv-app", description="Offline Knowledge Vault standalone desktop app")
    p.add_argument("--vault", help="active vault directory")
    p.add_argument("--root", help="catalog root directory")
    p.add_argument("--port", type=int, default=8765)
    p.add_argument("--lan", action="store_true", help="allow access from phones/tablets on your local network")
    p.add_argument("--browser", help="browser id (default, chrome, edge, firefox, brave, chromium)")
    p.add_argument("--wizard", action="store_true", help="open directly to the First-Run Drive Setup Wizard")
    p.add_argument("--no-open", action="store_true", help="do not open browser automatically")
    p.add_argument("--no-gui", action="store_true", help="run purely in console mode without Tk controller window")
    a = p.parse_args(argv)

    root_dir = Path(a.root).expanduser() if a.root else find_root()
    vault_dir = Path(a.vault).expanduser() if a.vault else None
    server, state, actual_port = create_server(root=root_dir, vault_dir=vault_dir, port=a.port, lan=a.lan)

    cfg = load_user_config()
    go_wiz = a.wizard or not cfg.get("first_run_complete", False)
    url = f"http://127.0.0.1:{actual_port}/" + ("#wizard" if go_wiz else "")
    lan_url = None
    if a.lan:
        from okv.server import _get_lan_ip
        lip = _get_lan_ip()
        if lip:
            lan_url = f"http://{lip}:{actual_port}/"

    srv_thread = threading.Thread(target=server.serve_forever, daemon=True)
    srv_thread.start()

    if not a.no_open:
        chosen = a.browser or cfg.get("preferred_browser") or "default"
        threading.Timer(0.3, lambda: open_in_browser(url, chosen)).start()

    def shutdown():
        state.watcher.stop()
        state.ai.stop()
        state.kiwix.stop()
        server.shutdown()
        server.server_close()

    if not a.no_gui and _run_tk_controller(url, lan_url, state, shutdown):
        return

    print(f"Offline Knowledge Vault v{__version__} running at {url}")
    if lan_url:
        print(f"LAN URL: {lan_url}")
    print("Press Ctrl+C to stop.")
    try:
        srv_thread.join()
    except KeyboardInterrupt:
        shutdown()


if __name__ == "__main__":
    main()
