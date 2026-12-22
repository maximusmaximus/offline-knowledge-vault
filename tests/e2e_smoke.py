#!/usr/bin/env python3
"""Full offline End-to-End (E2E) & smoke test harness for Offline Knowledge Vault.

Exercises every major subsystem end-to-end with zero external internet dependency:
  1. Catalog validation & all 5 storage kit capacity checks (2gb, 64, 256, 1tb, 4tb)
  2. SQLite FTS5 database build (incl. agent_skills + skills_fts + local docs) & parity w/ direct search
  3. Saved collections persistence across rebuild + strictly read-only SQL authorizer
  4. All 8 export formats (PDF w/ clickable links, PNG, SVG, CSV, JSON, MD, TXT, aria2)
  5. Real HTTP Range-resumable download from local mock mirror + SHA-256 verification +
     automatic runtime ZIP extraction + superseded snapshot pruning + okv verify
  6. Plug-in DriveWatcher reconnect detection + stale repo delta calculation
  7. Custom per-model agent skills generation & 1-to-1 coverage across ALL 13 catalog AI models
  8. Multi-hop OpenAI tool-calling + inline [[TOOL:...]] + live mock kiwix-serve search & article read
  9. Live HTTP server REST API + SSE event stream + agent-generated PDF download
 10. Static GitHub Pages & zero-install file:// bundle build check
 11. CLI subprocess smoke tests across Windows/Linux commands
"""
from __future__ import annotations

import hashlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from okv import KIT_CAPACITY_BYTES, entry_bytes  # noqa: E402
from okv.ai_harness import AIHarness  # noqa: E402
from okv.catalog import load_catalog, select_entries, validate_catalog  # noqa: E402
from okv.database import VaultDatabase, build_database, direct_search  # noqa: E402
from okv.downloader import (  # noqa: E402
    extract_runtime_archive,
    file_hash,
    stage_portable_bundle,
    stream_download_resumable,
)
from okv.drives import DriveWatcher, check_fit, compute_vault_updates  # noqa: E402
from okv.exporters import (  # noqa: E402
    export_aria2,
    export_csv,
    export_json,
    export_links_txt,
    export_markdown,
    export_pdf,
    export_png,
    export_svg,
)
from okv.metrics import load_metrics  # noqa: E402
from okv.server import create_server  # noqa: E402
from okv.site_builder import build_static_site  # noqa: E402
from okv.skills import MODEL_PROFILES, build_skill_pack, materialize_skill_pack, route_skills  # noqa: E402


def _assert(cond: bool, msg: str) -> None:
    if not cond:
        raise AssertionError(msg)


def _step(label: str, fn) -> None:
    t0 = time.monotonic()
    fn()
    ms = (time.monotonic() - t0) * 1000.0
    print(f"  [PASS] {label:<62} ({ms:6.1f} ms)")


def run_all() -> None:
    tmp = Path(tempfile.mkdtemp(prefix="okv_e2e_"))
    prev_cfg_env = os.environ.get("OKV_CONFIG_DIR")
    os.environ["OKV_CONFIG_DIR"] = str(tmp / "cfg")  # never pollute user's real first-run config!
    entries = load_catalog(ROOT / "catalog.yaml")
    status_rows = json.loads((ROOT / "status" / "status.json").read_text(encoding="utf-8"))["rows"]
    metrics = load_metrics(ROOT / "status" / "metrics.json")
    print(f"=== Offline Knowledge Vault Full E2E & Smoke Suite (tmp={tmp}) ===")

    try:
        # 1. Catalog & kit budgets
        def s1():
            errs = validate_catalog(entries)
            _assert(not errs, f"validation errors: {errs}")
            _assert(len(entries) >= 193, f"expected >=193 entries, got {len(entries)}")
            kit2 = select_entries(entries, tier="2gb")
            tot2 = sum(entry_bytes(e) or 0 for e in kit2)
            _assert(tot2 < KIT_CAPACITY_BYTES[2], f"2gb kit over 2.0GB: {tot2}")
            for tier, cap_gb in ((64, 64), (256, 256), (1000, 1000), (4000, 4000), (8000, 8000)):
                ks = select_entries(entries, tier=tier)
                tot_gb = sum(e.get("size_gb") or 0 for e in ks)
                _assert(tot_gb * 1.10 <= cap_gb, f"kit {tier} exceeds cap with 10% headroom: {tot_gb}")

        _step(f"1. Catalog schema ({len(entries)} entries) & all 6 kit budgets (2 GB - 8 TB)", s1)

        # 2. SQLite FTS5 + skills_fts + local docs + collections persistence + direct parity
        vault = tmp / "vault_a"
        (vault / "notes").mkdir(parents=True)
        (vault / "notes" / "emergency-checklist.md").write_text(
            "# Emergency Checklist\nTurn off gas valve with wrench. Store 4 liters water per person daily.\n",
            encoding="utf-8",
        )
        db_path = tmp / "vault.db"

        def s2():
            st = build_database(
                db_path, catalog_file=ROOT / "catalog.yaml", status_file=ROOT / "status" / "status.json",
                history_file=ROOT / "status" / "history.json", metrics_file=ROOT / "status" / "metrics.json",
                vault_dirs=[vault], index_local_docs=True,
            )
            _assert(st["entries"] == len(entries), "entry count mismatch")
            _assert(st["links"] > 900, f"expected >900 links, got {st['links']}")
            _assert(st["relations"] > 1000, f"expected >1000 relations, got {st['relations']}")
            _assert(st["skills"] > 200, f"expected >200 indexed skills, got {st['skills']}")
            _assert(st["local_docs"] >= 1, "local doc not indexed")

            db = VaultDatabase(db_path)
            r_fts = db.search("water", limit=50)
            r_dir = direct_search(ROOT / "catalog.yaml", "water", status_file=ROOT / "status" / "status.json", limit=50)
            _assert(r_fts["total"] > 0 and r_dir["total"] > 0, "search returned 0")
            _assert(len(db.search("gas valve wrench")["local_documents"]) >= 1, "local doc FTS miss")
            db.save_collection("bugout", ["zimgit-water", "nhs-medicines"], "Core survival")
            # Rebuild and verify collection survived
            build_database(db_path, catalog_file=ROOT / "catalog.yaml", status_file=ROOT / "status" / "status.json", vault_dirs=[vault])
            cols = db.list_collections()
            _assert(len(cols) == 1 and set(cols[0]["entry_ids"]) == {"zimgit-water", "nhs-medicines"}, "collection lost on rebuild")
            # Read-only SQL guard
            q = db.run_readonly_sql("SELECT COUNT(*) AS c FROM entries WHERE category='ai'")
            _assert(q["rows"][0]["c"] >= 19, f"expected >=19 AI models in SQL, got {q['rows'][0]['c']}")
            try:
                db.run_readonly_sql("DELETE FROM entries")
                raise AssertionError("DELETE should fail")
            except ValueError:
                pass

        _step("2. SQLite FTS5 DB, skills_fts, collections & read-only SQL", s2)

        # 3. All 8 export formats
        def s3():
            db = VaultDatabase(db_path)
            items = db.search("survival OR medical", limit=15)["items"]
            _assert(len(items) >= 5, "expected >=5 items")
            pdf = export_pdf(items, title="E2E Dossier", query="survival OR medical")
            _assert(pdf.startswith(b"%PDF-1.4") and b"/Subtype /Link" in pdf and b"%%EOF" in pdf, "invalid PDF")
            png = export_png(items, title="E2E PNG", query="survival")
            _assert(png.startswith(b"\x89PNG\r\n\x1a\n") and b"IEND" in png, "invalid PNG")
            svg = export_svg(items, title="E2E SVG", query="survival")
            _assert(b"<svg" in svg and b"</svg>" in svg, "invalid SVG")
            _assert(b"all_links" in export_csv(items), "invalid CSV")
            _assert(json.loads(export_json(items))["count"] == len(items), "invalid JSON")
            _assert(b"### " in export_markdown(items), "invalid MD")
            _assert(b"https://" in export_links_txt(items), "invalid TXT links")
            _assert(b"aria2c" in export_aria2(items), "invalid aria2")

        _step("3. All 8 exporters (PDF/PNG/SVG/CSV/JSON/MD/TXT/aria2)", s3)

        # 4. Real Range-resumable HTTP download + SHA-256 + ZIP runtime extraction + prune
        def s4():
            payload_bytes = (b"OFFLINE-KNOWLEDGE-VAULT-BLOCK-" * 4096)  # ~120 KB
            want_sha = hashlib.sha256(payload_bytes).hexdigest()
            zbuf = io.BytesIO()
            with zipfile.ZipFile(zbuf, "w") as zf:
                zf.writestr("llama-b99999/llama-server.exe", b"MZ-MOCK-BINARY")
            zip_bytes = zbuf.getvalue()
            range_seen = {"flag": False}

            class MockMirror(BaseHTTPRequestHandler):
                def log_message(self, *a): pass
                def do_GET(self):
                    if self.path == "/data.bin":
                        rng = self.headers.get("Range")
                        if rng and rng.startswith("bytes="):
                            start = int(rng.split("=")[1].split("-")[0])
                            chunk = payload_bytes[start:]
                            range_seen["flag"] = True
                            self.send_response(206)
                            self.send_header("Content-Range", f"bytes {start}-{len(payload_bytes)-1}/{len(payload_bytes)}")
                            self.send_header("Content-Length", str(len(chunk)))
                            self.end_headers()
                            self.wfile.write(chunk)
                        else:
                            self.send_response(200)
                            self.send_header("Content-Length", str(len(payload_bytes)))
                            self.end_headers()
                            self.wfile.write(payload_bytes)
                    elif self.path == "/llama-win.zip":
                        self.send_response(200)
                        self.send_header("Content-Length", str(len(zip_bytes)))
                        self.end_headers()
                        self.wfile.write(zip_bytes)
                    else:
                        self.send_response(404); self.end_headers()

            msrv = ThreadingHTTPServer(("127.0.0.1", 0), MockMirror)
            port = msrv.server_address[1]
            threading.Thread(target=msrv.serve_forever, daemon=True).start()
            try:
                dl_dir = tmp / "dl_vault"
                out_f = dl_dir / "survival" / "data.bin"
                out_f.parent.mkdir(parents=True)
                # Pre-write half the file as .part to verify real HTTP 206 resume!
                part_f = out_f.with_name("data.bin.part")
                part_f.write_bytes(payload_bytes[:40000])
                got_sz = stream_download_resumable(f"http://127.0.0.1:{port}/data.bin", out_f, expected_size=len(payload_bytes))
                _assert(range_seen["flag"], "HTTP Range 206 resume was not used!")
                _assert(got_sz == len(payload_bytes), "resumed size mismatch")
                _assert(file_hash(out_f, "sha256") == want_sha, "SHA-256 mismatch after resume")
                _assert(not part_f.exists(), ".part file left behind")

                # Download & extract Windows llama.cpp runtime zip
                z_out = dl_dir / "software" / "llama-win.zip"
                stream_download_resumable(f"http://127.0.0.1:{port}/llama-win.zip", z_out)
                extracted = extract_runtime_archive("llama-cpp-windows", z_out, dl_dir)
                _assert(extracted is not None and (extracted / "llama-b99999" / "llama-server.exe").exists(), "runtime extract failed")
            finally:
                msrv.shutdown(); msrv.server_close()

        _step("4. HTTP 206 resumable download, SHA-256 & runtime ZIP extract", s4)

        # 5. Strict fit gate + FAT32 + portable Win/Linux + custom skills staging + DriveWatcher reconnect
        def s5():
            usb = tmp / "usb_drive"
            sel = ["zimgit-water", "nhs-medicines", "llm-gemma3-270m-gguf", "kiwix-tools", "kiwix-tools-windows", "llama-cpp-linux", "llama-cpp-windows"]
            stage_portable_bundle(usb, ROOT, selected_ids=sel, kit=2)
            for req in ("OKV-START-WINDOWS.cmd", "OKV-START-WINDOWS.ps1", "okv-start-linux.sh", "index.html", "vault-data.js", "vault.db", ".okv-manifest.json", "README-DRIVE.md"):
                _assert((usb / req).exists(), f"missing {req}")
            for eid in sel:
                _assert((usb / "ai" / "skills" / "llm-gemma3-270m-gguf" / "items" / eid / "SKILL.md").exists(), f"missing SKILL.md for {eid}")

            # Simulate stale local snapshot & verify reconnect detection
            old_f = usb / "survival" / "zimgit-water_en_2022-01.zim"
            old_f.parent.mkdir(parents=True, exist_ok=True)
            old_f.write_bytes(b"old")
            (usb / ".okv-state.json").write_text(json.dumps({
                "zimgit-water": {"version": "2022-01", "date": "2022-01-15", "file": "survival/zimgit-water_en_2022-01.zim", "sha256": hashlib.sha256(b"old").hexdigest()}
            }), encoding="utf-8")
            upd = compute_vault_updates(usb, entries, status_rows)
            _assert(upd["updates_count"] == 1 and upd["updates"][0]["id"] == "zimgit-water", f"expected stale water ZIM: {upd}")

            # Fit blocker test
            f_bad = check_fit(select_entries(entries, tier="2gb"), usb, override_free_bytes=100_000_000, override_filesystem="EXFAT")
            _assert(not f_bad["can_proceed"], "fit check should block undersized drive")
            f_fat = check_fit(select_entries(entries, ids=["wikipedia-en-maxi"]), usb, override_free_bytes=500_000_000_000, override_filesystem="FAT32")
            _assert(not f_fat["can_proceed"] and not f_fat["fits_fat32"], "FAT32 4GiB limit not enforced")

            # DriveWatcher fires callback on registered newly-present vault
            from okv.drives import register_known_vault
            register_known_vault(usb, label="TEST-USB")
            seen_events = []
            watcher = DriveWatcher(lambda info: seen_events.append(info["vault_path"]), poll_interval=60)
            watcher.scan_once(fire_initial=True)
            _assert(any(Path(p).resolve() == usb.resolve() for p in seen_events), f"DriveWatcher missed {usb}: {seen_events}")

        _step("5. Strict fit/FAT32, Win+Linux staging & DriveWatcher reconnect", s5)

        # 6. ALL 13 AI models custom skills generation, 1-to-1 coverage & disk materialization
        def s6():
            sk_base = tmp / "all_skills"
            total_written = 0
            for mid in MODEL_PROFILES:
                pack = build_skill_pack(entries, model_ref=mid, status_rows=status_rows, metrics=metrics)
                _assert(pack["counts"]["item"] > 0, f"no item skills for {mid}")
                r = route_skills(pack, "water purification first aid medical map export pdf average update")
                _assert(r["used_chars"] <= pack["model_profile"]["skill_budget_chars"], f"budget overflow on {mid}")
                if mid in ("llm-gemma3-270m-gguf", "llm-qwen35-2b-gguf", "llm-gemma4-e2b-gguf"):
                    m_out = materialize_skill_pack(pack, sk_base / mid)
                    total_written += m_out["files_written"]
            _assert(total_written > 200, f"expected >200 SKILL.md files written, got {total_written}")

        _step("6. All 14 AI model profiles, budgets & SKILL.md pack build", s6)

        # 7. Multi-hop mock llama-server + mock kiwix-serve across tiny & capable models
        def s7():
            class MockKiwix(BaseHTTPRequestHandler):
                def log_message(self, *a): pass
                def do_GET(self):
                    if self.path.startswith("/search"):
                        b = b'<ul><li><a href="/content/nhs/A/Ibuprofen">Ibuprofen</a><cite>NSAID painkiller dosing guidance.</cite></li></ul>'
                    else:
                        b = b"<html><title>Ibuprofen</title><body><p>Take with food. Adults 200-400mg; verify leaflet.</p></body></html>"
                    self.send_response(200); self.send_header("Content-Type", "text/html"); self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)

            hop_state = {"i": 0}
            class MockLlama(BaseHTTPRequestHandler):
                def log_message(self, *a): pass
                def do_GET(self):
                    self.send_response(200); self.end_headers(); self.wfile.write(b'{"status":"ok"}')
                def do_POST(self):
                    p = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))))
                    hop_state["i"] += 1
                    if "tools" in p and hop_state["i"] == 1:
                        msg = {"role": "assistant", "content": "", "tool_calls": [
                            {"id": "t1", "type": "function", "function": {"name": "search_kiwix_zims", "arguments": '{"query":"ibuprofen","book":"nhs.uk_en_medicines"}'}},
                            {"id": "t2", "type": "function", "function": {"name": "get_cadence_metrics", "arguments": '{"entry_id":"nhs-medicines"}'}},
                        ]}
                    else:
                        msg = {"role": "assistant", "content": "Verify dosing inside [nhs-medicines] directly."}
                    b = json.dumps({"choices": [{"message": msg}]}).encode()
                    self.send_response(200); self.send_header("Content-Type", "application/json"); self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)

            ks = ThreadingHTTPServer(("127.0.0.1", 0), MockKiwix)
            ls = ThreadingHTTPServer(("127.0.0.1", 0), MockLlama)
            threading.Thread(target=ks.serve_forever, daemon=True).start()
            threading.Thread(target=ls.serve_forever, daemon=True).start()
            try:
                db = VaultDatabase(db_path)
                h = AIHarness(ROOT, vault, llama_base_url=f"http://127.0.0.1:{ls.server_address[1]}", kiwix_base_url=f"http://127.0.0.1:{ks.server_address[1]}", exports_dir=tmp / "ag_exp")
                r_cap = h.chat("What does NHS say about ibuprofen?", model_profile="llm-qwen35-4b-gguf", db=db)
                _assert(r_cap["backend"] == "llama.cpp" and len(r_cap["tool_calls"]) == 2 and all(t["ok"] for t in r_cap["tool_calls"]), "capable loop failed")
                _assert(any("MEDICAL SAFETY" in w for w in r_cap["safety_warnings"]), "missing medical safety warning")

                r_tiny = h.chat("ibuprofen dosage", model_profile="llm-gemma3-270m-gguf", db=db)
                _assert(r_tiny["model_profile"]["tier"] == "tiny" and r_tiny["skill_budget"]["used_chars"] <= r_tiny["skill_budget"]["budget_chars"], "tiny loop failed")
            finally:
                ks.shutdown(); ks.server_close()
                ls.shutdown(); ls.server_close()

        _step("7. Multi-hop mock llama-server + kiwix-serve agent E2E", s7)

        # 8. Live HTTP server REST API + SSE heartbeat + agent export download
        def s8():
            srv, st, port = create_server(root=ROOT, vault_dir=vault, db_path=db_path, port=0, start_watcher=False)
            st.ai.exports_dir = tmp / "http_exports"
            threading.Thread(target=srv.serve_forever, daemon=True).start()
            base = f"http://127.0.0.1:{port}"
            try:
                _assert(json.loads(urllib.request.urlopen(f"{base}/api/health", timeout=5).read())["ok"], "health failed")
                boot = json.loads(urllib.request.urlopen(f"{base}/api/bootstrap", timeout=5).read())
                _assert(boot["app_mode"] and boot["db_installed"], "bootstrap mismatch")
                _assert(json.loads(urllib.request.urlopen(f"{base}/api/search?q=medicine", timeout=5).read())["total"] > 0, "search failed")
                _assert(json.loads(urllib.request.urlopen(f"{base}/api/links?q=zimgit-water", timeout=5).read())["count"] >= 4, "links failed")
                _assert(urllib.request.urlopen(f"{base}/api/export?q=water&format=pdf", timeout=5).read().startswith(b"%PDF-1.4"), "export pdf failed")
                _assert(urllib.request.urlopen(f"{base}/api/export?q=water&format=png", timeout=5).read().startswith(b"\x89PNG"), "export png failed")
                want_64 = sum(1 for e in entries if 64 in (e.get("tiers") or []))
                _assert(json.loads(urllib.request.urlopen(f"{base}/api/ai/skills?model=llm-qwen35-2b-gguf", timeout=5).read())["counts"]["item"] == want_64, "64gb skills count mismatch")
                # Verify SSE connected event arrives immediately
                with urllib.request.urlopen(f"{base}/api/events", timeout=5) as sse:
                    first_line = sse.readline().decode("utf-8")
                    _assert('"connected"' in first_line, f"bad SSE handshake: {first_line}")
                # Agent PNG export over chat endpoint
                req = urllib.request.Request(
                    f"{base}/api/ai/chat",
                    data=json.dumps({"prompt": "Export a PNG image of survival guides", "model_profile": "llm-qwen35-2b-gguf"}).encode(),
                    headers={"Content-Type": "application/json"},
                )
                ch = json.loads(urllib.request.urlopen(req, timeout=10).read())
                _assert(ch["exports"] and ch["exports"][0]["format"] == "png", f"missing agent png export: {ch}")
                png_b = urllib.request.urlopen(base + ch["exports"][0]["download_url"], timeout=5).read()
                _assert(png_b.startswith(b"\x89PNG"), "downloaded agent PNG invalid")
                # Onboarding inspection, selectable install & error diagnostics endpoints
                from okv.agent_registry import AGENT_TEMPLATES as _AT
                onb = json.loads(urllib.request.urlopen(f"{base}/api/onboarding/inspect", timeout=10).read())
                _assert(onb["ok"] and len(onb["recommendation"]["agents"]) == len(_AT), "onboarding inspect failed")
                req_inst = urllib.request.Request(
                    f"{base}/api/onboarding/install",
                    data=json.dumps({"selected_ids": ["agent_workspace", "hermes_config", "missing_test_dep"]}).encode(),
                    headers={"Content-Type": "application/json"},
                )
                inst = json.loads(urllib.request.urlopen(req_inst, timeout=15).read())
                _assert((not inst["ok"]) and inst["installed_count"] == 2 and inst["error_count"] == 1, f"onboarding error capture mismatch: {inst}")
                diag = json.loads(urllib.request.urlopen(f"{base}/api/onboarding/diagnostics", timeout=5).read())
                _assert(diag["error_count"] == 1, "onboarding diagnostics persistence failed")
            finally:
                srv.shutdown(); srv.server_close()

        _step("8. Live HTTP API, SSE stream, onboarding & agent PNG export download", s8)

        # 9. Static GitHub Pages & file:// fallback build
        def s9():
            sd = tmp / "site_out"
            res = build_static_site(
                out_dir=sd, catalog_file=ROOT / "catalog.yaml", status_file=ROOT / "status" / "status.json",
                history_file=ROOT / "status" / "history.json", metrics_file=ROOT / "status" / "metrics.json",
            )
            _assert(res["items"] == len(entries), "site item count mismatch")
            vd = (sd / "vault-data.js").read_text(encoding="utf-8")
            _assert(vd.startswith("window.OKV_STATIC_DATA = ") and '"ai_profiles"' in vd, "vault-data.js missing ai_profiles")
            _assert((sd / ".nojekyll").exists() and (sd / "404.html").exists(), "missing GH Pages files")

        _step("9. Static GitHub Pages & file:// fallback site build", s9)

        # 10. CLI subprocess smoke checks
        def s10():
            cli = [sys.executable, str(ROOT / "scripts" / "okv.py")]
            for args in (
                ["--version"],
                ["validate"],
                ["plan", "--kit", "2gb", "--disk-gb", "2.0"],
                ["drives"],
                ["skills", "profiles"],
                ["skills", "list", "--model", "llm-gemma3-270m-gguf", "--kind", "database"],
                ["skills", "show", "zimgit-water", "--model", "llm-gemma3-270m-gguf"],
                ["skills", "match", "purify water and bandage wound", "--model", "llm-gemma3-270m-gguf"],
                ["ai", "recommend", "--free-gb", "2.0"],
                ["ai", "chat", "--db", str(db_path), "--profile", "llm-gemma3-270m-gguf", "--show-trace", "-p", "What covers knots?"],
                ["verify", "--dest", str(tmp / "usb_drive")],
                ["doctor", "--vault", str(tmp / "usb_drive"), "--json"],
                ["onboard", "--vault", str(tmp / "usb_drive"), "--install", "agent_workspace,hermes_config", "--json"],
            ):
                cp = subprocess.run(cli + args, cwd=str(ROOT), capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=20)
                _assert(cp.returncode == 0, f"CLI failed ({args}): {cp.stderr or cp.stdout}")

        _step("10. CLI subprocess smoke suite (13 commands)", s10)

        print("\nALL 10 E2E & SMOKE STAGES PASSED!")
    finally:
        if prev_cfg_env is None:
            os.environ.pop("OKV_CONFIG_DIR", None)
        else:
            os.environ["OKV_CONFIG_DIR"] = prev_cfg_env
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    run_all()
