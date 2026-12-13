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


if __name__ == "__main__":
    unittest.main()
