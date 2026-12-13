"""Comprehensive unit & integration test suite for Offline Knowledge Vault."""
from __future__ import annotations

import datetime as dt
import json
import os
import shutil
import tempfile
import threading
import unittest
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

import sys
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from okv import KIT_CAPACITY_BYTES, entry_bytes  # noqa: E402
from okv.ai_harness import AIHarness, recommend_model_for_bytes  # noqa: E402
from okv.catalog import (  # noqa: E402
    load_catalog,
    load_catalog_doc,
    natural_version_key,
    select_entries,
    short_cadence,
    sync_catalog_from_rows,
    validate_catalog,
)
from okv.database import VaultDatabase, build_database, direct_search, extract_entry_links  # noqa: E402
from okv.downloader import stage_portable_bundle  # noqa: E402
from okv.drives import FAT32_MAX_FILE_BYTES, check_fit, compute_vault_updates, list_drives  # noqa: E402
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
from okv.metrics import compute_metrics, parse_snapshot_date, update_history  # noqa: E402
from okv.server import create_server, detect_browsers  # noqa: E402
from okv.site_builder import build_static_site  # noqa: E402


class TestCatalogAndSync(unittest.TestCase):
    def test_catalog_valid(self):
        entries = load_catalog(ROOT / "catalog.yaml")
        self.assertGreaterEqual(len(entries), 190)
        errs = validate_catalog(entries)
        self.assertEqual(errs, [], f"Catalog validation errors: {errs}")

    def test_2gb_kit_fits_with_ai_and_runtimes(self):
        entries = load_catalog(ROOT / "catalog.yaml")
        kit2 = select_entries(entries, tier="2gb")
        ids = {e["id"] for e in kit2}
        self.assertIn("llm-gemma3-270m-gguf", ids)
        self.assertIn("llama-cpp-windows", ids)
        self.assertIn("llama-cpp-linux", ids)
        self.assertIn("kiwix-tools", ids)
        self.assertIn("kiwix-tools-windows", ids)
        total_b = sum(entry_bytes(e) or 0 for e in kit2)
        self.assertLess(total_b, KIT_CAPACITY_BYTES[2], "2 GB kit must stay under 2.0 GB decimal")

    def test_natural_version_sort(self):
        self.assertGreater(natural_version_key("3.8.10"), natural_version_key("3.8.2"))
        self.assertGreater(natural_version_key("2026-11a"), natural_version_key("2026-11"))
        self.assertGreater(natural_version_key("b13070"), natural_version_key("b9999"))

    def test_sync_catalog_safe_updates_and_guards(self):
        doc = {
            "entries": [
                {
                    "id": "demo-zim",
                    "name": "Demo ZIM",
                    "category": "reference",
                    "url": "https://download.kiwix.org/zim/other/demo_2026-06.zim",
                    "check": {"type": "kiwix", "dir": "other", "prefix": "demo"},
                    "snapshot_seen": "2026-06",
                    "size_gb": 1.0,
                    "verified_on": "2026-07-01",
                },
                {
                    "id": "broken-zero",
                    "name": "Zero Byte Guard",
                    "category": "reference",
                    "url": "https://example.com/a.zim",
                    "check": {"type": "kiwix", "dir": "other", "prefix": "a"},
                    "snapshot_seen": "2026-06",
                    "size_gb": 1.0,
                    "verified_on": "2026-07-01",
                },
                {
                    "id": "prose-same",
                    "name": "Prose Version",
                    "category": "software",
                    "url": "https://github.com/a/b",
                    "check": {"type": "github_release", "repo": "a/b"},
                    "snapshot_seen": "Tool v1.2.3 (2026-05-01)",
                    "verified_on": "2026-12-01",
                },
            ]
        }
        rows = [
            {
                "id": "demo-zim",
                "status": "ok",
                "latest": "2026-10",
                "date": "2026-10-15",
                "size": 1_500_000_000,
                "url": "https://download.kiwix.org/zim/other/demo_2026-10.zim",
                "history": ["2026-03", "2026-06", "2026-10"],
            },
            {
                "id": "broken-zero",
                "status": "ok",
                "latest": "2026-11",
                "date": "2026-11-01",
                "size": 0,
                "url": "https://example.com/a_2026-11.zim",
            },
            {
                "id": "prose-same",
                "status": "ok",
                "latest": "v1.2.3",
                "date": "2026-05-01",
                "size": None,
                "url": "https://github.com/a/b/releases/tag/v1.2.3",
            },
        ]
        new_doc, changes = sync_catalog_from_rows(doc, rows)
        self.assertEqual([c["id"] for c in changes], ["demo-zim"])
        e0 = new_doc["entries"][0]
        self.assertEqual(e0["snapshot_seen"], "2026-10")
        self.assertIn("2026-06", e0["previous_snapshots_seen"])
        self.assertEqual(new_doc["entries"][1]["snapshot_seen"], "2026-06")
        self.assertEqual(new_doc["entries"][2]["snapshot_seen"], "Tool v1.2.3 (2026-05-01)")


class TestMetrics(unittest.TestCase):
    def test_parse_dates(self):
        self.assertEqual(parse_snapshot_date("2026-08"), dt.date(2026, 8, 15))
        self.assertEqual(parse_snapshot_date("2026-11a"), dt.date(2026, 11, 20))
        self.assertEqual(parse_snapshot_date("2026-12-07"), dt.date(2026, 12, 7))
        self.assertEqual(parse_snapshot_date("20261207 (v1.5)"), dt.date(2026, 12, 7))
        self.assertEqual(parse_snapshot_date("map data 261206"), dt.date(2026, 12, 6))

    def test_observed_average_and_timezone_dedup(self):
        entries = [
            {"id": "q-repo", "name": "Q", "category": "reference", "cadence": "Quarterly", "snapshot_seen": "2026-09", "previous_snapshots_seen": ["2026-03", "2026-06"]},
            {"id": "static-tz", "name": "S", "category": "maps", "cadence": "Irregular (last v5.1.2)", "snapshot_seen": "v5.1.2 (2022-05-13)"},
            {"id": "frozen-one", "name": "F", "category": "reference", "cadence": "FROZEN: discontinued", "snapshot_seen": "2026-02"},
        ]
        rows = [
            {"id": "q-repo", "status": "ok", "latest": "2026-09", "date": "2026-09-15"},
            {"id": "static-tz", "status": "ok", "latest": "2022-05-14", "date": "2022-05-14"},
            {"id": "frozen-one", "status": "ok", "latest": "2026-02", "date": "2026-02-04"},
        ]
        hist = update_history({}, entries, rows)
        m = compute_metrics(entries, rows, hist, as_of=dt.date(2026, 12, 8))
        self.assertEqual(m["entries"]["q-repo"]["source"], "observed")
        self.assertAlmostEqual(m["entries"]["q-repo"]["avg_update_days"], 92.0, delta=1.5)
        self.assertNotEqual(m["entries"]["static-tz"]["source"], "observed")
        self.assertEqual(m["entries"]["frozen-one"]["source"], "frozen")
        self.assertEqual(short_cadence("Several releases per year"), "Periodic")


class TestDatabaseExportsAndStaging(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="okv_test_"))
        self.db_path = self.tmp / "vault.db"
        # Create sample local vault doc
        self.vault_dir = self.tmp / "sample_vault"
        (self.vault_dir / "notes").mkdir(parents=True)
        (self.vault_dir / "notes" / "water-guide.md").write_text(
            "# Emergency Boiling Guide\nBoil questionable stream water for at least 1 rolling minute (3 minutes above 2000 m).\n",
            encoding="utf-8",
        )
        self.stats = build_database(
            self.db_path,
            catalog_file=ROOT / "catalog.yaml",
            status_file=ROOT / "status" / "status.json",
            history_file=ROOT / "status" / "history.json",
            metrics_file=ROOT / "status" / "metrics.json",
            vault_dirs=[self.vault_dir],
            index_local_docs=True,
        )
        self.db = VaultDatabase(self.db_path)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_sqlite_fts_and_relations_and_docs(self):
        self.assertGreaterEqual(self.stats["entries"], 190)
        self.assertGreater(self.stats["links"], 700)
        self.assertGreater(self.stats["relations"], 500)
        self.assertGreaterEqual(self.stats["local_docs"], 1)

        res = self.db.search("medicine", limit=20)
        self.assertEqual(res["mode"], "sqlite-fts5")
        self.assertGreater(res["total"], 3)
        self.assertTrue(any(it.get("links") for it in res["items"]))

        doc_res = self.db.search("boiling rolling minute")
        self.assertGreaterEqual(len(doc_res["local_documents"]), 1)

        detail = self.db.get_entry_detail("wikipedia-en-maxi")
        self.assertIsNotNone(detail)
        self.assertTrue(any(r["relation_type"] == "variant" for r in detail["relations"]))
        self.assertTrue(any(r["relation_type"] == "requires_tool" for r in detail["relations"]))

        # Saved collections persist across rebuild
        self.db.save_collection("emergency", ["wikipedia-en-top-mini", "zimgit-water"], "Quick pack")
        cols = self.db.list_collections()
        self.assertEqual(len(cols), 1)
        self.assertEqual(set(cols[0]["entry_ids"]), {"wikipedia-en-top-mini", "zimgit-water"})

    def test_direct_search_without_db(self):
        res = direct_search(ROOT / "catalog.yaml", "wikipedia", status_file=ROOT / "status" / "status.json", tier=2)
        self.assertEqual(res["mode"], "direct-catalog")
        self.assertGreaterEqual(res["total"], 2)

    def test_exporters_pdf_png_svg_links(self):
        items = self.db.search("medicine", limit=8)["items"]
        pdf = export_pdf(items, title="Medical Offline Dossier", query="medicine")
        self.assertTrue(pdf.startswith(b"%PDF-1.4"))
        self.assertIn(b"/Subtype /Link", pdf)
        self.assertIn(b"%%EOF", pdf)

        png = export_png(items, title="Medical Dossier", query="medicine")
        self.assertTrue(png.startswith(b"\x89PNG\r\n\x1a\n"))
        self.assertIn(b"IHDR", png)
        self.assertIn(b"IEND", png)

        svg = export_svg(items, title="Medical SVG", query="medicine")
        self.assertIn(b"<svg", svg)
        self.assertIn(b"</svg>", svg)

        self.assertIn(b"id,name,category", export_csv(items))
        self.assertEqual(json.loads(export_json(items))["count"], len(items))
        self.assertIn(b"http", export_links_txt(items))
        self.assertIn(b"aria2c", export_aria2(items))
        self.assertIn(b"# ", export_markdown(items))

    def test_strict_fit_and_fat32_and_updates(self):
        entries = load_catalog(ROOT / "catalog.yaml")
        kit2 = select_entries(entries, tier="2gb")
        fit_ok = check_fit(kit2, self.vault_dir, override_free_bytes=2_500_000_000, override_filesystem="EXFAT")
        self.assertTrue(fit_ok["can_proceed"])
        fit_small = check_fit(kit2, self.vault_dir, override_free_bytes=500_000_000, override_filesystem="EXFAT")
        self.assertFalse(fit_small["can_proceed"])
        self.assertFalse(fit_small["fits_space"])

        big = select_entries(entries, ids=["wikipedia-en-maxi"])
        fit_fat32 = check_fit(big, self.vault_dir, override_free_bytes=500_000_000_000, override_filesystem="FAT32")
        self.assertFalse(fit_fat32["can_proceed"])
        self.assertFalse(fit_fat32["fits_fat32"])
        self.assertEqual(fit_fat32["fat32_too_large"][0]["id"], "wikipedia-en-maxi")

        # Reconnect stale detection
        fake_zim = self.vault_dir / "survival" / "zimgit-water_en_2020-01.zim"
        fake_zim.parent.mkdir(parents=True, exist_ok=True)
        fake_zim.write_bytes(b"fake")
        (self.vault_dir / ".okv-state.json").write_text(
            json.dumps({"zimgit-water": {"version": "2020-01", "file": "survival/zimgit-water_en_2020-01.zim", "date": "2020-01-10"}}),
            encoding="utf-8",
        )
        upd = compute_vault_updates(
            self.vault_dir,
            entries,
            [{"id": "zimgit-water", "status": "ok", "latest": "2024-08", "date": "2024-08-29", "size": 21500000}],
        )
        self.assertEqual(upd["updates_count"], 1)
        self.assertEqual(upd["updates"][0]["id"], "zimgit-water")

    def test_stage_portable_win_linux_bundle_and_site(self):
        dst = self.tmp / "usb_drive"
        res = stage_portable_bundle(dst, ROOT, selected_ids=["zimgit-water", "llm-gemma3-270m-gguf"], kit=2)
        for req in [
            "OKV-START-WINDOWS.cmd",
            "OKV-START-WINDOWS.ps1",
            "okv-start-linux.sh",
            "ai/run-ai-windows.cmd",
            "ai/run-ai-linux.sh",
            "README-DRIVE.md",
            "index.html",
            "styles.css",
            "app.js",
            "vault-data.js",
            "vault.db",
            "catalog.yaml",
            ".okv-manifest.json",
        ]:
            self.assertTrue((dst / req).exists(), f"Missing staged file: {req}")
        self.assertTrue((dst / "vault-data.js").read_text(encoding="utf-8").startswith("window.OKV_STATIC_DATA = "))

        site_dir = self.tmp / "gh_pages"
        sres = build_static_site(
            out_dir=site_dir,
            catalog_file=ROOT / "catalog.yaml",
            status_file=ROOT / "status" / "status.json",
            history_file=ROOT / "status" / "history.json",
            metrics_file=ROOT / "status" / "metrics.json",
        )
        self.assertGreaterEqual(sres["items"], 190)
        self.assertTrue((site_dir / ".nojekyll").exists())
        self.assertTrue((site_dir / "data" / "catalog.json").exists())

    def test_ai_harness_recommendation_and_rag_fallback(self):
        rec_tiny = recommend_model_for_bytes(315_000_000)
        self.assertIsNotNone(rec_tiny)
        self.assertEqual(rec_tiny["id"], "llm-gemma3-270m-gguf")
        rec_small = recommend_model_for_bytes(350_000_000)
        self.assertIsNotNone(rec_small)
        self.assertEqual(rec_small["id"], "llm-smollm2-360m-gguf")
        rec_big = recommend_model_for_bytes(4_500_000_000)
        self.assertEqual(rec_big["id"], "llm-gemma4-e2b-gguf")
        rec_flag = recommend_model_for_bytes(20_000_000_000)
        self.assertEqual(rec_flag["id"], "llm-gemma4-26b-a4b-gguf")

        h = AIHarness(ROOT, self.vault_dir, port=18089)
        ans = h.chat("water purification", db=self.db)
        self.assertIn("reply", ans)
        self.assertGreater(len(ans["citations"]), 0)

    def test_http_server_endpoints(self):
        server, state, port = create_server(root=ROOT, db_path=self.db_path, port=18765, start_watcher=False)
        t = threading.Thread(target=server.serve_forever, daemon=True)
        t.start()
        try:
            base = f"http://127.0.0.1:{port}"
            boot = json.loads(urllib.request.urlopen(f"{base}/api/bootstrap", timeout=5).read())
            self.assertTrue(boot["app_mode"])
            self.assertTrue(boot["db_installed"])

            sr = json.loads(urllib.request.urlopen(f"{base}/api/search?q=water&limit=5", timeout=5).read())
            self.assertEqual(sr["mode"], "sqlite-fts5")
            self.assertGreater(sr["total"], 0)

            pdf_b = urllib.request.urlopen(f"{base}/api/export?q=water&format=pdf", timeout=5).read()
            self.assertTrue(pdf_b.startswith(b"%PDF-1.4"))

            png_b = urllib.request.urlopen(f"{base}/api/export?q=water&format=png", timeout=5).read()
            self.assertTrue(png_b.startswith(b"\x89PNG"))

            # Strict fit POST check
            req = urllib.request.Request(
                f"{base}/api/drives/fit",
                data=json.dumps({"dest": str(self.tmp), "entry_ids": ["zimgit-water"]}).encode(),
                headers={"Content-Type": "application/json"},
            )
            fit = json.loads(urllib.request.urlopen(req, timeout=5).read())
            self.assertIn("can_proceed", fit)

            html = urllib.request.urlopen(f"{base}/", timeout=5).read()
            self.assertIn(b"Offline Knowledge Vault", html)

            self.assertGreaterEqual(len(list_drives()), 1)
            self.assertGreaterEqual(len(detect_browsers()), 1)
        finally:
            server.shutdown()
            server.server_close()


if __name__ == "__main__":
    unittest.main()
