"""Unit & integration tests for Package B (LibreTexts 13/13, Open Textbook Library & Internet Archive sync)."""
from __future__ import annotations

import hashlib
import json
import subprocess
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from okv import TIERS, archive_org, catalog, server


class TestPackageBCatalogAndBudgets(unittest.TestCase):
    def test_all_17_package_b_entries_valid_and_within_10pct_kit_budgets(self):
        entries = catalog.load_catalog(ROOT / "catalog.yaml")
        self.assertEqual(catalog.validate_catalog(entries), [])
        by_id = {e["id"]: e for e in entries}

        # All 13/13 English LibreTexts libraries present
        for lt in (
            "libretexts-bio", "libretexts-chem", "libretexts-eng", "libretexts-geo",
            "libretexts-k12", "libretexts-math", "libretexts-med", "libretexts-phys",
            "libretexts-workforce", "libretexts-human", "libretexts-socialsci",
            "libretexts-biz", "libretexts-stats",
        ):
            self.assertIn(lt, by_id, f"Missing LibreTexts library: {lt}")
            self.assertEqual((by_id[lt].get("check") or {}).get("type"), "kiwix")

        # Open library ZIMs present
        for zid in (
            "open-textbook-library", "onemorelibrary-mul", "african-storybook",
            "prunelle-interactive-books", "columbia-stacks-math", "planetmath",
        ):
            self.assertIn(zid, by_id)
            self.assertEqual((by_id[zid].get("check") or {}).get("type"), "kiwix")

        # All 7 curated Internet Archive public-domain collections present with archive_org metadata
        cols = archive_org.list_archive_collections(ROOT / "catalog.yaml")
        col_ids = {c["id"] for c in cols}
        for ia_id in (
            "ia-folkscanomy-electronics", "ia-folkscanomy-agriculture",
            "ia-folkscanomy-culinary", "ia-folkscanomy-science",
            "ia-manuals-automotive", "ia-bitsavers", "ia-usda-nal",
        ):
            self.assertIn(ia_id, col_ids)

        # Strict 10% headroom cap holds across every kit tier
        for cap in TIERS:
            if cap < 64:
                continue
            tot = sum(float(e.get("size_gb") or 0) for e in entries if cap in (e.get("tiers") or []))
            self.assertLessEqual(tot * 1.10, cap, f"Kit {cap} exceeded 10% headroom cap: {tot:.2f}")


class TestArchiveOrgSubsetSync(unittest.TestCase):
    def test_pick_open_file_and_e2e_sync_skips_drm_verifies_md5_and_resumes(self):
        pdf_a = b"%PDF-1.4\nSample Public Domain Electronics Handbook\n" + (b"A" * 8192)
        pdf_a_md5 = hashlib.md5(pdf_a).hexdigest()
        pdf_b = b"%PDF-1.4\nSecond Agriculture Bulletin\n" + (b"B" * 4096)
        pdf_b_md5 = hashlib.md5(pdf_b).hexdigest()

        class MockIAHandler(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass
            def do_GET(self):
                if self.path == "/download/item_a/handbook.pdf":
                    self.send_response(200)
                    self.send_header("Content-Length", str(len(pdf_a)))
                    self.end_headers()
                    self.wfile.write(pdf_a)
                elif self.path == "/download/item_b/bulletin.pdf":
                    self.send_response(200)
                    self.send_header("Content-Length", str(len(pdf_b)))
                    self.end_headers()
                    self.wfile.write(pdf_b)
                else:
                    self.send_response(404)
                    self.end_headers()

        srv = ThreadingHTTPServer(("127.0.0.1", 0), MockIAHandler)
        port = srv.server_address[1]
        threading.Thread(target=srv.serve_forever, daemon=True).start()

        seen_queries: list[str] = []

        def fake_get_json(url: str, *, timeout: int = 25):
            if "advancedsearch.php" in url:
                seen_queries.append(url)
                return {
                    "response": {
                        "docs": [
                            {"identifier": "item_drm_only", "title": "Borrow Only Book"},
                            {"identifier": "item_a", "title": "Electronics Handbook 1958"},
                            {"identifier": "item_b", "title": "Soil Bulletin 1924"},
                        ]
                    }
                }
            if "/metadata/item_drm_only/files" in url:
                return {
                    "result": [
                        {"name": "secret_encrypted.pdf", "size": "50000", "private": "true", "format": "Text PDF"},
                        {"name": "book.acsm", "size": "1200", "format": "ACS"},
                        {"name": "item_drm_only_meta.xml", "size": "900", "format": "Metadata"},
                    ]
                }
            if "/metadata/item_a/files" in url:
                return {
                    "result": [
                        {"name": "item_a_encrypted.pdf", "size": "100", "format": "Text PDF"},
                        {"name": "handbook.pdf", "size": str(len(pdf_a)), "md5": pdf_a_md5, "format": "Text PDF", "source": "original"},
                    ]
                }
            if "/metadata/item_b/files" in url:
                return {
                    "result": [
                        {"name": "bulletin.pdf", "size": str(len(pdf_b)), "md5": pdf_b_md5, "format": "Text PDF", "source": "original"},
                    ]
                }
            return {"result": []}

        orig_pick = archive_org.pick_open_file

        def local_pick(identifier, **kw):
            res = orig_pick(identifier, **kw)
            if res:
                res["url"] = res["url"].replace("https://archive.org", f"http://127.0.0.1:{port}")
            return res

        try:
            with tempfile.TemporaryDirectory() as td:
                vault = Path(td) / "vault"
                with mock.patch.object(archive_org, "_ia_get_json", side_effect=fake_get_json), \
                     mock.patch.object(archive_org, "pick_open_file", side_effect=local_pick):
                    # Dry-run first
                    dry = archive_org.sync_archive_collection(
                        "ia-folkscanomy-electronics", vault, catalog_file=ROOT / "catalog.yaml", max_gb=1.0, dry_run=True
                    )
                    self.assertTrue(dry["ok"])
                    self.assertEqual(dry["downloaded"], 0)
                    self.assertEqual(sum(1 for i in dry["items"] if i["status"] == "planned"), 2)
                    self.assertTrue(any("inlibrary" in q and "printdisabled" in q and "access-restricted-item" in q for q in seen_queries))

                    # Real download + MD5 verification
                    rep = archive_org.sync_archive_collection(
                        "ia-folkscanomy-electronics", vault, catalog_file=ROOT / "catalog.yaml", max_gb=1.0, dry_run=False, verify=True
                    )
                    self.assertTrue(rep["ok"], rep)
                    self.assertEqual(rep["downloaded"], 2)
                    self.assertEqual(rep["failed"], 0)
                    done_items = {i["identifier"]: i for i in rep["items"] if i["status"] == "done"}
                    self.assertEqual(done_items["item_a"]["verify"], "ok")
                    self.assertEqual(done_items["item_b"]["verify"], "ok")
                    self.assertTrue((Path(rep["dest_dir"]) / "item_a__handbook.pdf").is_file())
                    self.assertTrue((Path(rep["dest_dir"]) / ".okv-ia-state.json").is_file())

                    # Second run must skip both already-verified files
                    rep2 = archive_org.sync_archive_collection(
                        "ia-folkscanomy-electronics", vault, catalog_file=ROOT / "catalog.yaml", max_gb=1.0, dry_run=False
                    )
                    self.assertEqual(rep2["downloaded"], 0)
                    self.assertEqual(rep2["skipped"], 3)  # 2 on disk + 1 drm_only skipped

                # Verify list_archive_collections reports local files & bytes accurately
                cols = archive_org.list_archive_collections(ROOT / "catalog.yaml", vault_dir=vault)
                elec = next(c for c in cols if c["id"] == "ia-folkscanomy-electronics")
                self.assertEqual(elec["local_items"], 2)
                self.assertEqual(elec["local_bytes"], len(pdf_a) + len(pdf_b))
        finally:
            srv.shutdown()
            srv.server_close()

    def test_safe_filename_caps_length_for_windows_max_path_without_collisions(self):
        """Regression: long Internet Archive identifier__title filenames must stay under Windows MAX_PATH (260 chars)."""
        long_id = "Principles_of_Virology_4th_Edition_2_Vol_set_by_S._Jane_Flint_Lynn_W._Enquist_Vi"
        name_v1 = f"{long_id}__{long_id}_Vincent_R._Racaniello_Glenn_F._Rall_Anna-Marie_Skalka_Vol1.pdf"
        name_v2 = f"{long_id}__{long_id}_Vincent_R._Racaniello_Glenn_F._Rall_Anna-Marie_Skalka_Vol2.pdf"
        s1 = archive_org._safe_filename(name_v1, "fallback.pdf")
        s2 = archive_org._safe_filename(name_v2, "fallback.pdf")
        self.assertLessEqual(len(s1), 120)
        self.assertLessEqual(len(s2), 120)
        self.assertTrue(s1.endswith(".pdf"))
        self.assertTrue(s2.endswith(".pdf"))
        self.assertNotEqual(s1, s2)
        with tempfile.TemporaryDirectory() as td:
            deep = Path(td) / "survival" / "archive-org" / "usdanationalagriculturallibrary"
            deep.mkdir(parents=True)
            p1 = deep / (s1 + ".part.meta")
            p1.write_text("ok", encoding="utf-8")
            self.assertTrue(p1.is_file())

    def test_cli_and_http_archive_collections_endpoints(self):
        out = subprocess.check_output(
            [sys.executable, str(ROOT / "scripts" / "okv.py"), "archive-sync", "--list", "--json"],
            text=True,
            timeout=20,
        )
        data = json.loads(out)
        self.assertGreaterEqual(len(data["collections"]), 7)

        with tempfile.TemporaryDirectory() as td:
            srv, _st, port = server.create_server(root=ROOT, vault_dir=Path(td), host="127.0.0.1", port=0, start_watcher=False)
            threading.Thread(target=srv.serve_forever, daemon=True).start()
            try:
                import urllib.request
                with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/archive/collections", timeout=10) as r:
                    api_data = json.loads(r.read().decode("utf-8"))
                self.assertGreaterEqual(len(api_data["collections"]), 7)
            finally:
                srv.shutdown()
                srv.server_close()


if __name__ == "__main__":
    unittest.main()
