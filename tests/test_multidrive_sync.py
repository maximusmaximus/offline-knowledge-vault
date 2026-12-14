"""Tests for multi-drive detection, 5% headroom / GB cap, 3-tier priority sync, AI model replacement & atomic/tight swaps."""
from __future__ import annotations

import hashlib
import json
import os
import sys
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from okv import catalog, downloader, drives, server


def _sample_catalog_entries() -> list[dict]:
    return [
        {
            "id": "zimgit-water",
            "name": "Water treatment (zimgit)",
            "category": "survival",
            "publisher": "Kiwix",
            "format": "zim",
            "url": "https://example.org/zimgit-water.zim",
            "check": {"type": "http", "url": "https://example.org/zimgit-water.zim"},
            "snapshot_seen": "2026-10",
            "size_bytes": 50_000_000,
            "tiers": [2, 64, 256, 1000],
        },
        {
            "id": "wikimed-mini",
            "name": "WikiMed Mini",
            "category": "medical",
            "publisher": "Kiwix",
            "format": "zim",
            "url": "https://example.org/wikimed.zim",
            "check": {"type": "http", "url": "https://example.org/wikimed.zim"},
            "snapshot_seen": "2026-11",
            "size_bytes": 120_000_000,
            "tiers": [2, 64, 256],
        },
        {
            "id": "llm-gemma3-270m-gguf",
            "name": "Gemma 3 270M IT (Q4_K_M)",
            "category": "ai",
            "publisher": "Google",
            "format": "gguf",
            "url": "https://example.org/gemma3-270m.gguf",
            "check": {"type": "http", "url": "https://example.org/gemma3-270m.gguf"},
            "snapshot_seen": "2025-11",
            "size_bytes": 250_000_000,
            "tiers": [2],
        },
        {
            "id": "llm-qwen35-2b-gguf",
            "name": "Qwen 3.5 2B (Q4_K_M)",
            "category": "ai",
            "publisher": "Qwen",
            "format": "gguf",
            "url": "https://example.org/qwen35-2b.gguf",
            "check": {"type": "http", "url": "https://example.org/qwen35-2b.gguf"},
            "snapshot_seen": "2026-03",
            "size_bytes": 400_000_000,
            "tiers": [64],
            "supersedes": ["llm-gemma3-270m-gguf"],
        },
        {
            "id": "new-survival-manual",
            "name": "Brand-New Field Manual 2027",
            "category": "survival",
            "publisher": "Open",
            "format": "zim",
            "url": "https://example.org/field-manual.zim",
            "check": {"type": "http", "url": "https://example.org/field-manual.zim"},
            "snapshot_seen": "2027-01",
            "size_bytes": 80_000_000,
            "tiers": [64],
        },
        {
            "id": "new-huge-archive",
            "name": "Huge New Archive",
            "category": "survival",
            "publisher": "Open",
            "format": "zim",
            "url": "https://example.org/huge.zim",
            "check": {"type": "http", "url": "https://example.org/huge.zim"},
            "snapshot_seen": "2027-01",
            "size_bytes": 5_000_000_000,
            "tiers": [64],
        },
        {
            "id": "previously-skipped-item",
            "name": "User Skipped Item",
            "category": "survival",
            "publisher": "Open",
            "format": "zim",
            "url": "https://example.org/skipped.zim",
            "check": {"type": "http", "url": "https://example.org/skipped.zim"},
            "snapshot_seen": "2026-01",
            "size_bytes": 20_000_000,
            "tiers": [64],
        },
        {
            "id": "unrelated-category-new",
            "name": "New Unrelated Science Item",
            "category": "science",
            "publisher": "Open",
            "format": "zim",
            "url": "https://example.org/science.zim",
            "check": {"type": "http", "url": "https://example.org/science.zim"},
            "snapshot_seen": "2027-01",
            "size_bytes": 10_000_000,
            "tiers": [1000],
        },
    ]


class MultiDriveSyncTests(unittest.TestCase):
    def test_drive_watcher_detects_multiple_vaults_and_blank_drives_safely(self):
        with tempfile.TemporaryDirectory() as td:
            v1 = Path(td) / "vault_a"
            v2 = Path(td) / "vault_b"
            blank = Path(td) / "blank_usb"
            for d in (v1, v2, blank):
                d.mkdir()
            (v1 / ".okv-manifest.json").write_text(json.dumps({"vault_id": "a", "selected_ids": ["zimgit-water"]}), encoding="utf-8")
            (v2 / ".okv-state.json").write_text(json.dumps({"zimgit-water": {"file": "survival/w.zim"}}), encoding="utf-8")

            fake_drives = [
                {
                    "id": "SER-A", "path": str(v1), "suggested_vault_path": str(v1),
                    "name": "E: (Vault A)", "label": "Vault A", "removable": True, "is_system": False,
                    "filesystem": "EXFAT", "serial": "SER-A", "free_bytes": 50_000_000_000, "free_human": "50.0 GB",
                    "existing_vault": drives.inspect_vault_dir(v1),
                },
                {
                    "id": "SER-B", "path": str(v2), "suggested_vault_path": str(v2),
                    "name": "F: (Vault B)", "label": "Vault B", "removable": True, "is_system": False,
                    "filesystem": "EXFAT", "serial": "SER-B", "free_bytes": 100_000_000_000, "free_human": "100.0 GB",
                    "existing_vault": drives.inspect_vault_dir(v2),
                },
                {
                    "id": "SER-BLANK", "path": str(blank), "suggested_vault_path": str(blank / "OfflineKnowledgeVault"),
                    "name": "G: (New USB)", "label": "New USB", "removable": True, "is_system": False,
                    "filesystem": "EXFAT", "serial": "SER-BLANK", "free_bytes": 64_000_000_000, "free_human": "64.0 GB",
                    "existing_vault": None,
                },
            ]
            connected_vaults: list[str] = []
            connected_blanks: list[str] = []
            with mock.patch.object(drives, "list_drives", return_value=fake_drives), \
                 mock.patch.object(drives, "load_user_config", return_value={"known_vaults": []}):
                w = drives.DriveWatcher(
                    on_vault_connected=lambda info: connected_vaults.append(info["vault_path"]),
                    on_blank_drive_connected=lambda drv: connected_blanks.append(drv["path"]),
                )
                w.scan_once(fire_initial=True)
            self.assertEqual(set(connected_vaults), {str(v1), str(v2)})
            self.assertEqual(connected_blanks, [str(blank)])
            # Blank drive must remain completely untouched (zero files written)
            self.assertEqual(list(blank.iterdir()), [])

    def test_drive_budget_headroom_and_per_drive_gb_cap(self):
        with tempfile.TemporaryDirectory() as td:
            vp = Path(td)
            # 1. Small 2 GB stick -> 5% (100 MB) reserve
            b_small = drives.compute_drive_budget(vp, override_free_bytes=500_000_000, override_total_bytes=2_000_000_000)
            self.assertEqual(b_small["reserved_headroom_bytes"], 100_000_000)
            self.assertEqual(b_small["usable_free_bytes"], 400_000_000)

            # 2. Medium 32 GB drive -> min 2 GB reserve (> 5% = 1.6 GB)
            b_med = drives.compute_drive_budget(vp, override_free_bytes=10_000_000_000, override_total_bytes=32_000_000_000)
            self.assertEqual(b_med["reserved_headroom_bytes"], 2_000_000_000)
            self.assertEqual(b_med["usable_free_bytes"], 8_000_000_000)

            # 3. Large 2 TB drive -> 5% (100 GB) reserve
            b_big = drives.compute_drive_budget(vp, override_free_bytes=300_000_000_000, override_total_bytes=2_000_000_000_000)
            self.assertEqual(b_big["reserved_headroom_bytes"], 100_000_000_000)
            self.assertEqual(b_big["usable_free_bytes"], 200_000_000_000)

            # 4. Per-drive GB cap tighter than free disk space
            st = {"a": {"size_bytes": 8_000_000_000}}
            b_cap = drives.compute_drive_budget(
                vp, state=st, max_allocation_gb=10.0,
                override_free_bytes=500_000_000_000, override_total_bytes=1_000_000_000_000,
            )
            self.assertEqual(b_cap["max_allocation_gb"], 10.0)
            self.assertLess(b_cap["usable_free_bytes"], 2_000_000_000)

    def test_plan_drive_sync_priority_order_model_swap_and_new_repo_items(self):
        with tempfile.TemporaryDirectory() as td:
            vp = Path(td)
            (vp / "medical").mkdir()
            (vp / "ai").mkdir()
            # wikimed-mini exists on disk at older version 2025-01 (100 MB -> 120 MB update = +20 MB net)
            (vp / "medical" / "wikimed_2025-01.zim").write_bytes(b"0" * 1024)
            # llm-gemma3-270m-gguf exists on disk (250 MB -> replaced by 400 MB qwen35-2b = +150 MB net)
            (vp / "ai" / "gemma3-270m.gguf").write_bytes(b"G" * 1024)
            # zimgit-water is in manifest/state but MISSING on disk (50 MB repair)
            (vp / ".okv-state.json").write_text(json.dumps({
                "zimgit-water": {"file": "survival/zimgit-water.zim", "version": "2026-10", "size_bytes": 50_000_000},
                "wikimed-mini": {"file": "medical/wikimed_2025-01.zim", "version": "2025-01", "size_bytes": 100_000_000},
                "llm-gemma3-270m-gguf": {"file": "ai/gemma3-270m.gguf", "version": "2025-11", "size_bytes": 250_000_000},
            }), encoding="utf-8")
            (vp / ".okv-manifest.json").write_text(json.dumps({
                "kit": 64,
                "selected_ids": ["zimgit-water", "wikimed-mini", "llm-gemma3-270m-gguf"],
                "known_catalog_ids": ["zimgit-water", "wikimed-mini", "llm-gemma3-270m-gguf", "previously-skipped-item"],
                "include_win_linux_runtimes": False,
                "auto_pull_new_items": True,
                "auto_upgrade_models": True,
            }), encoding="utf-8")

            entries = _sample_catalog_entries()
            rows = [
                {"id": "zimgit-water", "status": "ok", "latest": "2026-10", "date": "2026-10-01", "size": 50_000_000},
                {"id": "wikimed-mini", "status": "ok", "latest": "2026-11", "date": "2026-11-01", "size": 120_000_000},
                {"id": "llm-gemma3-270m-gguf", "status": "ok", "latest": "2025-11", "date": "2025-11-01", "size": 250_000_000},
                {"id": "llm-qwen35-2b-gguf", "status": "ok", "latest": "2026-03", "date": "2026-03-02", "size": 400_000_000},
                {"id": "new-survival-manual", "status": "ok", "latest": "2027-01", "date": "2027-01-15", "size": 80_000_000},
                {"id": "new-huge-archive", "status": "ok", "latest": "2027-01", "date": "2027-01-15", "size": 5_000_000_000},
                {"id": "previously-skipped-item", "status": "ok", "latest": "2026-01", "date": "2026-01-01", "size": 20_000_000},
                {"id": "unrelated-category-new", "status": "ok", "latest": "2027-01", "date": "2027-01-15", "size": 10_000_000},
            ]

            # Total needed net: 50M (repair) + 20M (update) + 150M (model replace) + 80M (new survival manual) = 300M
            # Give drive 64 GB total (3.2 GB headroom) and 3.55 GB free -> 350 MB usable!
            # Raw free (3.55 GB) easily holds both old + new atomically; 5 GB huge archive does NOT fit!
            plan = drives.plan_drive_sync(
                vp, entries, rows,
                override_total_bytes=64_000_000_000,
                override_free_bytes=3_550_000_000,
                override_filesystem="EXFAT",
            )
            self.assertEqual(plan["action_ids"], [
                "zimgit-water",         # P1 repair missing
                "wikimed-mini",         # P1 update existing
                "llm-qwen35-2b-gguf",   # P2 replace older model
                "new-survival-manual",  # P3 brand-new repo item matching kit/category
            ])
            self.assertEqual(plan["replaces_map"], {"llm-qwen35-2b-gguf": "llm-gemma3-270m-gguf"})
            self.assertEqual(plan["swap_modes"]["llm-qwen35-2b-gguf"], "atomic")
            # previously-skipped-item (already in known_catalog_ids) and unrelated-category-new (science, kit 1000) NOT pulled
            self.assertNotIn("previously-skipped-item", plan["action_ids"])
            self.assertNotIn("unrelated-category-new", plan["action_ids"])
            # new-huge-archive cleanly reported as skipped over budget
            self.assertIn("new-huge-archive", [x["id"] for x in plan["skipped_over_budget"]])

            # Tight-space swap test (A5): only 300 MB raw free on a 2 GB stick (100 MB headroom -> 200 MB usable)
            # Repair (50M) + update (20M) + model replace net (+150M) = 220M > 200M, so test with 340 MB raw free (240 MB usable)
            # After 50M repair + 20M update -> raw_free=270M < 400M model size -> MUST choose prune_before_download!
            tight_plan = drives.plan_drive_sync(
                vp, entries, rows,
                override_total_bytes=2_000_000_000,
                override_free_bytes=340_000_000,
                override_filesystem="EXFAT",
            )
            self.assertIn("llm-qwen35-2b-gguf", tight_plan["action_ids"])
            self.assertEqual(tight_plan["swap_modes"]["llm-qwen35-2b-gguf"], "prune_before_download")

            # Monotonicity test: a drive holding a NEWER version than local status.json must NEVER be flagged for downgrade
            older_rows = [dict(r, latest="2024-01", date="2024-01-01") if r["id"] == "wikimed-mini" else r for r in rows]
            no_down = drives.plan_drive_sync(
                vp, entries, older_rows,
                override_total_bytes=64_000_000_000,
                override_free_bytes=10_000_000_000,
            )
            self.assertNotIn("wikimed-mini", [u["id"] for u in no_down["updates"]])

    def test_e2e_sync_plan_execution_replaces_model_and_updates_manifest(self):
        new_model_bytes = b"GGUF-NEW-MODEL" * 4096
        new_sha = hashlib.sha256(new_model_bytes).hexdigest()

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass
            def do_HEAD(self):
                self.send_response(200)
                self.send_header("Content-Length", str(len(new_model_bytes)))
                self.send_header("Last-Modified", "Wed, 01 Jul 2026 00:00:00 GMT")
                self.end_headers()
            def do_GET(self):
                if self.path.endswith(".sha256"):
                    body = f"{new_sha}  qwen35-2b.gguf\n".encode()
                    self.send_response(200)
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                    return
                rng = self.headers.get("Range")
                if rng == "bytes=0-0":
                    self.send_response(206)
                    self.send_header("Content-Range", f"bytes 0-0/{len(new_model_bytes)}")
                    self.send_header("Content-Length", "1")
                    self.send_header("Last-Modified", "Wed, 01 Jul 2026 00:00:00 GMT")
                    self.end_headers()
                    self.wfile.write(new_model_bytes[:1])
                    return
                self.send_response(200)
                self.send_header("Content-Length", str(len(new_model_bytes)))
                self.end_headers()
                self.wfile.write(new_model_bytes)

        srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
        srv.daemon_threads = True
        port = srv.server_address[1]
        t = threading.Thread(target=srv.serve_forever, daemon=True)
        t.start()
        try:
            with tempfile.TemporaryDirectory() as td:
                root_dir = Path(td) / "repo"
                vault_dir = Path(td) / "vault"
                (root_dir / "status").mkdir(parents=True)
                (vault_dir / "ai").mkdir(parents=True)
                old_file = vault_dir / "ai" / "gemma3-270m.gguf"
                old_file.write_bytes(b"OLD-MODEL" * 1024)

                new_url = f"http://127.0.0.1:{port}/qwen35-2b.gguf"
                doc = {
                    "schema_version": 1,
                    "entries": [
                        {
                            "id": "llm-gemma3-270m-gguf", "name": "Gemma 3 270M", "category": "ai",
                            "publisher": "Google", "format": "gguf", "url": "https://example.org/old.gguf",
                            "check": {"type": "none"}, "snapshot_seen": "2025-11", "size_bytes": 9216,
                            "cadence": "Static", "refresh": "n/a", "checksum": "n/a", "license": "MIT", "tiers": [2],
                        },
                        {
                            "id": "llm-qwen35-2b-gguf", "name": "Qwen 3.5 2B", "category": "ai",
                            "publisher": "Qwen", "format": "gguf", "url": new_url,
                            "check": {"type": "http", "url": new_url, "checksum_suffix": ".sha256"},
                            "snapshot_seen": "2026-07-01", "size_bytes": len(new_model_bytes),
                            "cadence": "Static", "refresh": "n/a", "checksum": ".sha256", "license": "Apache-2.0",
                            "tiers": [64], "supersedes": ["llm-gemma3-270m-gguf"],
                        },
                    ],
                }
                catalog.save_catalog_doc(doc, root_dir / "catalog.yaml")
                (root_dir / "status" / "status.json").write_text(json.dumps({"rows": []}), encoding="utf-8")
                (vault_dir / ".okv-state.json").write_text(json.dumps({
                    "llm-gemma3-270m-gguf": {"file": "ai/gemma3-270m.gguf", "version": "2025-11", "size_bytes": old_file.stat().st_size},
                }), encoding="utf-8")
                (vault_dir / ".okv-manifest.json").write_text(json.dumps({
                    "kit": 64,
                    "selected_ids": ["llm-gemma3-270m-gguf"],
                    "known_catalog_ids": ["llm-gemma3-270m-gguf"],
                    "include_win_linux_runtimes": False,
                }), encoding="utf-8")

                plan = drives.plan_drive_sync(vault_dir, doc["entries"], [])
                self.assertEqual(plan["action_ids"], ["llm-qwen35-2b-gguf"])
                self.assertEqual(plan["replaces_map"], {"llm-qwen35-2b-gguf": "llm-gemma3-270m-gguf"})

                tm = downloader.TransferManager(root_dir)
                with mock.patch.dict(os.environ, {"OKV_CONFIG_DIR": str(Path(td) / "cfg")}):
                    job = tm.start_sync_plan(plan, prune=True, verify=True, notify=False)
                    deadline = time.monotonic() + 20.0
                    while time.monotonic() < deadline:
                        cur = tm.get_job(job["id"])
                        assert cur is not None
                        if cur["status"] in ("completed", "failed", "cancelled"):
                            break
                        time.sleep(0.15)
                cur = tm.get_job(job["id"])
                self.assertEqual(cur["status"], "completed", cur)
                # Old replaced model deleted, new model verified & kept, manifest & state updated!
                self.assertFalse(old_file.exists())
                self.assertTrue((vault_dir / "ai" / "qwen35-2b.gguf").is_file())
                st_after = json.loads((vault_dir / ".okv-state.json").read_text(encoding="utf-8"))
                self.assertNotIn("llm-gemma3-270m-gguf", st_after)
                self.assertEqual(st_after["llm-qwen35-2b-gguf"]["verify"], "ok")
                mf_after = json.loads((vault_dir / ".okv-manifest.json").read_text(encoding="utf-8"))
                self.assertEqual(mf_after["selected_ids"], ["llm-qwen35-2b-gguf"])
                self.assertIn("llm-qwen35-2b-gguf", mf_after["known_catalog_ids"])
                self.assertTrue((vault_dir / "ai" / "skills" / "llm-qwen35-2b-gguf" / "MANIFEST.json").is_file())
        finally:
            srv.shutdown()
            srv.server_close()

    def test_server_sync_plan_and_settings_endpoints(self):
        with tempfile.TemporaryDirectory() as td:
            vault = Path(td) / "vault"
            vault.mkdir()
            (vault / ".okv-manifest.json").write_text(json.dumps({
                "kit": 2,
                "selected_ids": ["zimgit-water"],
                "known_catalog_ids": [e["id"] for e in catalog.load_catalog(ROOT / "catalog.yaml")],
                "include_win_linux_runtimes": False,
            }), encoding="utf-8")
            (vault / ".okv-state.json").write_text(json.dumps({}), encoding="utf-8")

            with mock.patch.dict(os.environ, {"OKV_CONFIG_DIR": str(Path(td) / "cfg")}):
                httpd, _, port = server.create_server(root=ROOT, vault_dir=vault, port=0, start_watcher=False)
                t = threading.Thread(target=httpd.serve_forever, daemon=True)
                t.start()
                try:
                    import urllib.parse, urllib.request
                    base = f"http://127.0.0.1:{port}"
                    qpath = urllib.parse.quote(str(vault))
                    plan = json.loads(urllib.request.urlopen(f"{base}/api/drives/sync-plan?path={qpath}", timeout=5).read())
                    self.assertIn("zimgit-water", [r["id"] for r in plan["repairs"]])
                    req = urllib.request.Request(
                        f"{base}/api/drives/settings",
                        data=json.dumps({"path": str(vault), "max_allocation_gb": 12.0}).encode(),
                        headers={"Content-Type": "application/json"},
                        method="POST",
                    )
                    res = json.loads(urllib.request.urlopen(req, timeout=5).read())
                    self.assertTrue(res["ok"])
                    self.assertEqual(res["manifest"]["max_allocation_gb"], 12.0)
                    self.assertEqual(res["sync_plan"]["budget"]["max_allocation_gb"], 12.0)
                finally:
                    httpd.shutdown()
                    httpd.server_close()

    def test_multimodel_tight_drive_evicts_previous_family_versions_and_keeps_unrelated_or_ample(self):
        with tempfile.TemporaryDirectory() as td:
            vp = Path(td)
            (vp / "ai").mkdir()
            entries = [
                {
                    "id": "llm-qwen3-4b-2507-gguf", "name": "Qwen 3 4B", "category": "ai",
                    "format": "gguf", "url": "https://example.org/qwen3-4b.gguf",
                    "check": {"type": "http", "url": "https://example.org/qwen3-4b.gguf"},
                    "snapshot_seen": "2025-10", "size_bytes": 2_500_000_000, "tiers": [256],
                },
                {
                    "id": "llm-qwen35-4b-gguf", "name": "Qwen 3.5 4B", "category": "ai",
                    "format": "gguf", "url": "https://example.org/qwen35-4b.gguf",
                    "check": {"type": "http", "url": "https://example.org/qwen35-4b.gguf"},
                    "snapshot_seen": "2026-03", "size_bytes": 2_700_000_000, "tiers": [256],
                },
                {
                    "id": "llm-qwen4-9b-gguf", "name": "Qwen 4 9B (Latest)", "category": "ai",
                    "format": "gguf", "url": "https://example.org/qwen4-9b.gguf",
                    "check": {"type": "http", "url": "https://example.org/qwen4-9b.gguf"},
                    "snapshot_seen": "2026-12", "size_bytes": 5_600_000_000, "tiers": [1000],
                },
                {
                    "id": "llm-gemma4-e4b-gguf", "name": "Gemma 4 E4B", "category": "ai",
                    "format": "gguf", "url": "https://example.org/gemma4-e4b.gguf",
                    "check": {"type": "http", "url": "https://example.org/gemma4-e4b.gguf"},
                    "snapshot_seen": "2026-12", "size_bytes": 5_000_000_000, "tiers": [1000],
                },
                {
                    "id": "llm-pf-llama32-3b-uncensored-gguf", "name": "Llama 3.2 3B Uncensored", "category": "ai",
                    "format": "gguf", "url": "https://example.org/llama32-uncensored.gguf",
                    "check": {"type": "http", "url": "https://example.org/llama32-uncensored.gguf"},
                    "snapshot_seen": "2026-01", "size_bytes": 2_000_000_000, "tiers": [256],
                },
                {
                    "id": "img-flux2-klein-4b-gguf", "name": "FLUX.2 Klein 4B", "category": "ai",
                    "format": "GGUF (Image Gen)", "url": "https://example.org/flux2.gguf",
                    "check": {"type": "http", "url": "https://example.org/flux2.gguf"},
                    "snapshot_seen": "2026-06", "size_bytes": 2_600_000_000, "tiers": [4000],
                },
                {
                    "id": "img-flux3-klein-gguf", "name": "FLUX.3 Klein (Latest)", "category": "ai",
                    "format": "GGUF (Image Gen)", "url": "https://example.org/flux3.gguf",
                    "check": {"type": "http", "url": "https://example.org/flux3.gguf"},
                    "snapshot_seen": "2026-12", "size_bytes": 3_300_000_000, "tiers": [4000],
                },
            ]
            # Drive has 4 existing registered models across Qwen (2 older gens), Gemma, Llama uncensored, and FLUX.2
            for f in ("qwen3-4b.gguf", "qwen35-4b.gguf", "gemma4-e4b.gguf", "llama32-uncensored.gguf", "flux2.gguf"):
                (vp / "ai" / f).write_bytes(b"M" * 512)
            (vp / ".okv-state.json").write_text(json.dumps({
                "llm-qwen3-4b-2507-gguf": {"file": "ai/qwen3-4b.gguf", "version": "2025-10", "size_bytes": 2_500_000_000},
                "llm-qwen35-4b-gguf": {"file": "ai/qwen35-4b.gguf", "version": "2026-03", "size_bytes": 2_700_000_000},
                "llm-gemma4-e4b-gguf": {"file": "ai/gemma4-e4b.gguf", "version": "2026-12", "size_bytes": 5_000_000_000},
                "llm-pf-llama32-3b-uncensored-gguf": {"file": "ai/llama32-uncensored.gguf", "version": "2026-01", "size_bytes": 2_000_000_000},
                "img-flux2-klein-4b-gguf": {"file": "ai/flux2.gguf", "version": "2026-06", "size_bytes": 2_600_000_000},
            }), encoding="utf-8")
            (vp / ".okv-manifest.json").write_text(json.dumps({
                "kit": 1000,
                "selected_ids": [
                    "llm-qwen3-4b-2507-gguf", "llm-qwen35-4b-gguf", "llm-gemma4-e4b-gguf",
                    "llm-pf-llama32-3b-uncensored-gguf", "img-flux2-klein-4b-gguf",
                ],
                "include_win_linux_runtimes": False,
                "auto_upgrade_models": True,
            }), encoding="utf-8")
            rows = [{"id": e["id"], "status": "ok", "latest": e["snapshot_seen"], "size": e["size_bytes"]} for e in entries]

            # 1) Tight 2 TB drive (3.5 GB raw free -> 0 B usable under 5% reserve, safe_swap_floor=2 GB):
            #    - Qwen 4 (5.6 GB) cannot fit with just 1 old Qwen (3.5 + 2.5 - 2.0 = 4.0 < 5.6),
            #      so it MUST evict BOTH previous Qwen versions (2.5 + 2.7 = 5.2 GB -> 3.5 + 5.2 - 2.0 = 6.7 >= 5.6)!
            #    - FLUX.3 (3.3 GB) MUST replace FLUX.2 (2.6 GB)!
            #    - Gemma 4 & Llama uncensored MUST remain completely untouched!
            tight = drives.plan_drive_sync(
                vp, entries, rows,
                models_only=True,
                override_total_bytes=2_000_000_000_000,
                override_free_bytes=3_500_000_000,
            )
            self.assertIn("llm-qwen4-9b-gguf", tight["action_ids"])
            self.assertIn("img-flux3-klein-gguf", tight["action_ids"])
            self.assertEqual(
                set(tight["replaces_multi_map"]["llm-qwen4-9b-gguf"]),
                {"llm-qwen3-4b-2507-gguf", "llm-qwen35-4b-gguf"},
            )
            self.assertEqual(tight["replaces_multi_map"]["img-flux3-klein-gguf"], ["img-flux2-klein-4b-gguf"])
            self.assertEqual(tight["swap_modes"]["llm-qwen4-9b-gguf"], "prune_before_download")
            self.assertEqual(tight["counts"]["models_removed"], 3)
            all_removed = [x for vals in tight["replaces_multi_map"].values() for x in vals]
            self.assertNotIn("llm-gemma4-e4b-gguf", all_removed)
            self.assertNotIn("llm-pf-llama32-3b-uncensored-gguf", all_removed)

            # 2) Spacious 8 TB drive (2 TB free): grabs BOTH latest models WITHOUT removing previous versions!
            spacious = drives.plan_drive_sync(
                vp, entries, rows,
                models_only=True,
                override_total_bytes=8_000_000_000_000,
                override_free_bytes=2_000_000_000_000,
            )
            self.assertIn("llm-qwen4-9b-gguf", spacious["action_ids"])
            self.assertIn("img-flux3-klein-gguf", spacious["action_ids"])
            self.assertEqual(spacious["replaces_multi_map"], {})
            self.assertEqual(spacious["counts"]["models_removed"], 0)

    def test_tight_drive_same_id_hf_sha256_update_and_multi_eviction_e2e(self):
        new_qwen4 = b"QWEN4-LATEST-WEIGHTS" * 4096
        new_qwen4_sha = hashlib.sha256(new_qwen4).hexdigest()
        new_gemma = b"GEMMA4-REFRESHED-REV2" * 4096
        new_gemma_sha = hashlib.sha256(new_gemma).hexdigest()

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass
            def do_HEAD(self):
                body = new_gemma if "gemma4" in self.path else new_qwen4
                self.send_response(200)
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Last-Modified", "Mon, 14 Dec 2026 00:00:00 GMT")
                self.end_headers()
            def do_GET(self):
                body = new_gemma if "gemma4" in self.path else new_qwen4
                self.send_response(200)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        base = f"http://127.0.0.1:{srv.server_address[1]}"
        try:
            with tempfile.TemporaryDirectory() as td:
                root = Path(td) / "repo"
                vault = Path(td) / "vault"
                (root / "status").mkdir(parents=True)
                (vault / "ai").mkdir(parents=True)

                cat_doc = {
                    "schema_version": 1,
                    "entries": [
                        {
                            "id": "llm-gemma4-e4b-gguf", "name": "Gemma 4 E4B", "category": "ai",
                            "publisher": "Google", "format": "gguf", "url": f"{base}/gemma4-e4b.gguf",
                            "check": {"type": "http", "url": f"{base}/gemma4-e4b.gguf"},
                            "snapshot_seen": "2026-12-14", "size_bytes": len(new_gemma),
                            "cadence": "Periodic", "refresh": "Auto", "checksum": "sha256",
                            "license": "Gemma", "tiers": [1000], "verified_on": "2026-12-14",
                        },
                        {
                            "id": "llm-qwen3-4b-gguf", "name": "Qwen 3 4B", "category": "ai",
                            "publisher": "Qwen", "format": "gguf", "url": f"{base}/qwen3-4b.gguf",
                            "check": {"type": "http", "url": f"{base}/qwen3-4b.gguf"},
                            "snapshot_seen": "2025-10", "size_bytes": 40_000,
                            "cadence": "Periodic", "refresh": "Auto", "checksum": "sha256",
                            "license": "Apache-2.0", "tiers": [256], "verified_on": "2025-10-01",
                        },
                        {
                            "id": "llm-qwen35-4b-gguf", "name": "Qwen 3.5 4B", "category": "ai",
                            "publisher": "Qwen", "format": "gguf", "url": f"{base}/qwen35-4b.gguf",
                            "check": {"type": "http", "url": f"{base}/qwen35-4b.gguf"},
                            "snapshot_seen": "2026-03", "size_bytes": 45_000,
                            "cadence": "Periodic", "refresh": "Auto", "checksum": "sha256",
                            "license": "Apache-2.0", "tiers": [256], "verified_on": "2026-03-01",
                        },
                        {
                            "id": "llm-qwen4-9b-gguf", "name": "Qwen 4 9B", "category": "ai",
                            "publisher": "Qwen", "format": "gguf", "url": f"{base}/qwen4-9b.gguf",
                            "check": {"type": "http", "url": f"{base}/qwen4-9b.gguf"},
                            "snapshot_seen": "2026-12-14", "size_bytes": len(new_qwen4),
                            "cadence": "Periodic", "refresh": "Auto", "checksum": "sha256",
                            "license": "Apache-2.0", "tiers": [1000], "verified_on": "2026-12-14",
                        },
                    ],
                }
                catalog.save_catalog_doc(cat_doc, root / "catalog.yaml")
                # Same-filename existing gemma4 (older sha256) + two previous Qwen versions
                (vault / "ai" / "gemma4-e4b.gguf").write_bytes(b"OLD-GEMMA4" * 8000)
                (vault / "ai" / "qwen3-4b.gguf").write_bytes(b"OLD-QWEN3" * 4500)
                (vault / "ai" / "qwen35-4b.gguf").write_bytes(b"OLD-QWEN35" * 5000)
                (vault / ".okv-state.json").write_text(json.dumps({
                    "llm-gemma4-e4b-gguf": {
                        "file": "ai/gemma4-e4b.gguf", "version": "2026-12-14",
                        "sha256": "0" * 64, "size_bytes": 80_000,
                    },
                    "llm-qwen3-4b-gguf": {"file": "ai/qwen3-4b.gguf", "version": "2025-10", "size_bytes": 40_000},
                    "llm-qwen35-4b-gguf": {"file": "ai/qwen35-4b.gguf", "version": "2026-03", "size_bytes": 45_000},
                }), encoding="utf-8")
                (vault / ".okv-manifest.json").write_text(json.dumps({
                    "kit": 1000,
                    "selected_ids": ["llm-gemma4-e4b-gguf", "llm-qwen3-4b-gguf", "llm-qwen35-4b-gguf"],
                    "include_win_linux_runtimes": False,
                    "auto_upgrade_models": True,
                }), encoding="utf-8")

                rows = [
                    {"id": "llm-gemma4-e4b-gguf", "status": "ok", "latest": "2026-12-14", "sha256": new_gemma_sha, "size": len(new_gemma)},
                    {"id": "llm-qwen3-4b-gguf", "status": "ok", "latest": "2025-10", "size": 40_000},
                    {"id": "llm-qwen35-4b-gguf", "status": "ok", "latest": "2026-03", "size": 45_000},
                    {"id": "llm-qwen4-9b-gguf", "status": "ok", "latest": "2026-12-14", "sha256": new_qwen4_sha, "size": len(new_qwen4)},
                ]
                plan = drives.plan_drive_sync(
                    vault, cat_doc["entries"], rows,
                    models_only=True,
                    override_total_bytes=2_000_000,
                    override_free_bytes=120_000,
                )
                # Both same-ID sha256 update AND multi-version Qwen upgrade must be planned!
                self.assertIn("llm-gemma4-e4b-gguf", plan["action_ids"])
                self.assertIn("llm-qwen4-9b-gguf", plan["action_ids"])
                self.assertEqual(
                    set(plan["replaces_multi_map"]["llm-qwen4-9b-gguf"]),
                    {"llm-qwen3-4b-gguf", "llm-qwen35-4b-gguf"},
                )

                # Execute real TransferManager sync plan and verify BOTH previous Qwen files are deleted & gemma4 refreshed!
                tm = downloader.TransferManager(root)
                orig_resolve = downloader.resolve_entry
                def _resolve_with_sha(entry):
                    out = orig_resolve(entry)
                    if entry["id"] == "llm-gemma4-e4b-gguf":
                        out["sha256"] = new_gemma_sha
                    elif entry["id"] == "llm-qwen4-9b-gguf":
                        out["sha256"] = new_qwen4_sha
                    return out

                with mock.patch.object(downloader, "resolve_entry", side_effect=_resolve_with_sha), \
                     mock.patch.object(downloader, "stage_portable_bundle", return_value={"staged": []}):
                    job = tm.start_sync_plan(plan, prune=True, verify=True, notify=False)
                    for _ in range(120):
                        cur = tm.get_job(job["id"])
                        if cur and cur["status"] in ("completed", "failed", "cancelled"):
                            break
                        time.sleep(0.05)

                cur = tm.get_job(job["id"])
                self.assertEqual(cur["status"], "completed", cur.get("error") or cur.get("logs"))
                self.assertFalse((vault / "ai" / "qwen3-4b.gguf").exists(), "Previous Qwen 3 4B file was not removed!")
                self.assertFalse((vault / "ai" / "qwen35-4b.gguf").exists(), "Previous Qwen 3.5 4B file was not removed!")
                self.assertTrue((vault / "ai" / "qwen4-9b.gguf").exists())
                self.assertEqual((vault / "ai" / "gemma4-e4b.gguf").read_bytes(), new_gemma)
                st_after = catalog.load_state(vault)
                self.assertNotIn("llm-qwen3-4b-gguf", st_after)
                self.assertNotIn("llm-qwen35-4b-gguf", st_after)
                self.assertIn("llm-qwen4-9b-gguf", st_after)
                self.assertEqual(st_after["llm-gemma4-e4b-gguf"]["sha256"], new_gemma_sha)
                mf_after = json.loads((vault / ".okv-manifest.json").read_text(encoding="utf-8"))
                self.assertNotIn("llm-qwen3-4b-gguf", mf_after["selected_ids"])
                self.assertNotIn("llm-qwen35-4b-gguf", mf_after["selected_ids"])
                self.assertIn("llm-qwen4-9b-gguf", mf_after["selected_ids"])
                self.assertGreaterEqual(len(cur.get("removed_previous_models") or []), 2)

                # Also verify tight pre-download unlink works for SAME-FILENAME HF GGUF updates when cur_free < need_wire
                (vault / "ai" / "gemma4-e4b.gguf").write_bytes(b"OLD-SAME-FILE" * 10000)
                st_tight = catalog.load_state(vault)
                st_tight["llm-gemma4-e4b-gguf"]["sha256"] = "1" * 64
                catalog.save_state(vault, st_tight)
                plan_same = drives.plan_drive_sync(
                    vault, cat_doc["entries"], rows,
                    models_only=True,
                    override_total_bytes=2_000_000,
                    override_free_bytes=40_000,
                )
                self.assertIn("llm-gemma4-e4b-gguf", plan_same["action_ids"])
                self.assertEqual(plan_same["swap_modes"]["llm-gemma4-e4b-gguf"], "prune_before_download")
                # Force shutil.disk_usage to report low free space (40 KB < 86 KB new file, while old file is 130 KB)
                fake_usage = mock.Mock(total=2_000_000, used=1_960_000, free=40_000)
                with mock.patch.object(downloader, "resolve_entry", side_effect=_resolve_with_sha), \
                     mock.patch.object(downloader, "stage_portable_bundle", return_value={"staged": []}), \
                     mock.patch.object(downloader.shutil, "disk_usage", return_value=fake_usage):
                    job2 = tm.start_sync_plan(plan_same, prune=True, verify=True, notify=False)
                    for _ in range(120):
                        cur2 = tm.get_job(job2["id"])
                        if cur2 and cur2["status"] in ("completed", "failed", "cancelled"):
                            break
                        time.sleep(0.05)
                cur2 = tm.get_job(job2["id"])
                self.assertEqual(cur2["status"], "completed", cur2.get("logs"))
                self.assertEqual((vault / "ai" / "gemma4-e4b.gguf").read_bytes(), new_gemma)
                self.assertTrue(
                    any(m["phase"] == "pre_download_tight_space" for m in (cur2.get("removed_previous_models") or [])),
                    f"Expected pre_download_tight_space removal log: {cur2.get('removed_previous_models')}",
                )
        finally:
            srv.shutdown()
            srv.server_close()

    def test_periodic_refresh_connected_registered_drive(self):
        """Drives staying connected to the service are periodically re-checked for model updates."""
        with tempfile.TemporaryDirectory() as td:
            vault = Path(td) / "ConnectedVault"
            (vault / "ai").mkdir(parents=True)
            (vault / "ai" / "qwen35-4b.gguf").write_bytes(b"old")
            drives.save_manifest(vault, {
                "vault_id": "v-periodic",
                "kit": 256,
                "selected_ids": ["llm-qwen35-4b-gguf"],
                "auto_update": True,
                "auto_upgrade_models": True,
            })
            catalog.save_state(vault, {
                "llm-qwen35-4b-gguf": {"file": "ai/qwen35-4b.gguf", "version": "2026-03-01", "size_bytes": 2_900_000_000},
            })

            connected_evts: list[dict] = []
            periodic_evts: list[dict] = []
            fake_drive = {
                "id": "DRV-CON",
                "name": "E: (VAULT)",
                "path": str(vault),
                "serial": "SER-CON",
                "free_bytes": 5_000_000_000,
                "removable": True,
                "is_system": False,
                "existing_vault": drives.inspect_vault_dir(vault),
            }
            with mock.patch.object(drives, "list_drives", return_value=[fake_drive]), \
                 mock.patch.object(drives, "load_user_config", return_value={"known_vaults": []}):
                watcher = drives.DriveWatcher(
                    on_vault_connected=connected_evts.append,
                    on_periodic_refresh=periodic_evts.append,
                    poll_interval=0.05,
                    periodic_refresh_seconds=0.08,
                )
                watcher.scan_once(fire_initial=False)
                self.assertEqual(len(connected_evts), 0)
                refreshed = watcher.refresh_connected_vaults()
                self.assertEqual(len(refreshed), 1)
                self.assertEqual(len(periodic_evts), 1)
                self.assertEqual(periodic_evts[0]["vault_path"], str(vault))
                # Also verify background _loop triggers periodic refresh automatically while connected
                periodic_evts.clear()
                watcher.start()
                try:
                    deadline = time.monotonic() + 2.0
                    while time.monotonic() < deadline and not periodic_evts:
                        time.sleep(0.05)
                finally:
                    watcher.stop()
                self.assertGreaterEqual(len(periodic_evts), 1, "Background DriveWatcher did not periodically refresh connected vault")


if __name__ == "__main__":
    unittest.main()
