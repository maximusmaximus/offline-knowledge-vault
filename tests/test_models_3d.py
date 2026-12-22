"""Unit & E2E integration tests for 3D model collections (BOSL2, Poly Haven, Smithsonian 3D & Objaverse LVIS)."""
from __future__ import annotations

import gzip
import hashlib
import json
import subprocess
import sys
import tempfile
import threading
import unittest
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from okv import catalog, drives, models_3d, server


def _start_srv(handler_cls):
    srv = ThreadingHTTPServer(("127.0.0.1", 0), handler_cls)
    srv.daemon_threads = True
    port = srv.server_address[1]
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, port


class TestModels3DCatalogAndDriveSupport(unittest.TestCase):
    def test_bosl2_source_zip_downloadable_and_resolves_tag_archive(self):
        entries = catalog.load_catalog(ROOT / "catalog.yaml")
        self.assertEqual(catalog.validate_catalog(entries), [])
        bosl2 = next(e for e in entries if e["id"] == "3d-bosl2-openscad")
        self.assertTrue(catalog.is_entry_downloadable(bosl2))
        self.assertTrue((bosl2.get("check") or {}).get("source_zip"))

        fake_rels = json.dumps([{"tag_name": "v2.0.799", "published_at": "2026-12-22T00:00:00Z", "html_url": "https://github.com/BelfrySCAD/BOSL2/releases/tag/v2.0.799", "draft": False, "prerelease": False}])
        with mock.patch.object(catalog, "_get_text", return_value=fake_rels), \
             mock.patch.object(catalog, "_gh_api_rate_limited", False):
            r = catalog.r_github_release(bosl2["check"])
        self.assertEqual(r["latest"], "v2.0.799")
        self.assertEqual(r["url"], "https://github.com/BelfrySCAD/BOSL2/archive/refs/tags/v2.0.799.zip")
        self.assertEqual(r["file_name"], "BOSL2-v2.0.799.zip")

    def test_drive_support_gating_for_small_vs_large_drives(self):
        with tempfile.TemporaryDirectory() as td:
            vp = Path(td)
            # Tiny 16 GB USB stick with 1.2 GB free -> cannot support Poly Haven (3 GiB min) or Objaverse (10 GiB min)
            tiny = models_3d.list_3d_collections(
                ROOT / "catalog.yaml", vp,
                override_free_bytes=int(1.2 * 1024**3),
                override_total_bytes=int(16 * 1024**3),
                override_filesystem="EXFAT",
            )
            self.assertEqual(len(tiny), 3)
            self.assertTrue(all(c["drive_supports"] is False for c in tiny))

            # Mid-size 500 GB drive with 40 GiB free -> supports Poly Haven (full 20 GiB) & auto-caps Objaverse/Smithsonian cleanly
            mid = models_3d.list_3d_collections(
                ROOT / "catalog.yaml", vp,
                override_free_bytes=int(40 * 1024**3),
                override_total_bytes=int(500 * 1024**3),
                override_filesystem="EXFAT",
            )
            by_id_mid = {c["id"]: c for c in mid}
            self.assertTrue(by_id_mid["3d-polyhaven-cc0-models"]["drive_supports"])
            self.assertTrue(by_id_mid["3d-objaverse-subset"]["drive_supports"])
            self.assertLess(by_id_mid["3d-objaverse-subset"]["effective_max_gb"], 40.0)

            # Large 8 TB drive with 5 TB free -> full support for all 3 collections AND surfaced in plan_drive_sync
            drives.save_manifest(vp, {"kit": 8000, "selected_ids": []})
            plan = drives.plan_drive_sync(
                vp, catalog.load_catalog(ROOT / "catalog.yaml"), [],
                override_free_bytes=int(5000 * 1000**3),
                override_total_bytes=int(8000 * 1000**3),
                override_filesystem="EXFAT",
            )
            sup_ids = {c["id"] for c in plan.get("supported_3d_collections") or []}
            self.assertEqual(sup_ids, {"3d-polyhaven-cc0-models", "3d-objaverse-subset", "smithsonian-open-access-media"})


class TestModels3DE2ESync(unittest.TestCase):
    def test_e2e_polyhaven_sync_verifies_md5_and_resumes(self):
        gltf_bytes = b'{"asset":{"version":"2.0"},"buffers":[{"uri":"wrench.bin"}]}'
        bin_bytes = b"\x00\x01\x02\x03" * 2048
        tex_bytes = b"\xff\xd8\xff\xe0" + b"J" * 4096

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass
            def do_GET(self):
                routes = {
                    "/assets?t=models": json.dumps({
                        "Wrench_01": {"name": "Adjustable Wrench", "categories": ["tools"], "tags": ["wrench"], "download_count": 9000}
                    }).encode("utf-8"),
                    "/files/Wrench_01": json.dumps({
                        "gltf": {
                            "2k": {
                                "gltf": {
                                    "url": f"http://127.0.0.1:{self.server.server_address[1]}/dl/Wrench_01_2k.gltf",
                                    "size": len(gltf_bytes),
                                    "md5": hashlib.md5(gltf_bytes).hexdigest(),
                                    "include": {
                                        "wrench.bin": {
                                            "url": f"http://127.0.0.1:{self.server.server_address[1]}/dl/wrench.bin",
                                            "size": len(bin_bytes),
                                            "md5": hashlib.md5(bin_bytes).hexdigest(),
                                        },
                                        "textures/diff_2k.jpg": {
                                            "url": f"http://127.0.0.1:{self.server.server_address[1]}/dl/diff_2k.jpg",
                                            "size": len(tex_bytes),
                                            "md5": hashlib.md5(tex_bytes).hexdigest(),
                                        },
                                    },
                                }
                            }
                        }
                    }).encode("utf-8"),
                    "/dl/Wrench_01_2k.gltf": gltf_bytes,
                    "/dl/wrench.bin": bin_bytes,
                    "/dl/diff_2k.jpg": tex_bytes,
                }
                body = routes.get(self.path)
                if body is None:
                    self.send_response(404)
                    self.end_headers()
                    return
                self.send_response(200)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        srv, port = _start_srv(H)
        try:
            with tempfile.TemporaryDirectory() as td:
                vp = Path(td)
                with mock.patch.object(models_3d, "POLYHAVEN_API_BASE", f"http://127.0.0.1:{port}"), \
                     mock.patch.object(models_3d, "check_3d_drive_support", return_value={
                         "supported": True, "reason": "ok", "effective_cap_bytes": 1024**3,
                         "reserved_headroom_bytes": 0, "effective_max_gb": 1.0,
                     }):
                    rep = models_3d.sync_3d_collection("3d-polyhaven-cc0-models", vp, catalog_file=ROOT / "catalog.yaml", max_items=5)
                    self.assertTrue(rep["ok"], rep)
                    self.assertEqual(rep["downloaded"], 1)
                    self.assertEqual(rep["failed"], 0)
                    col_dir = Path(rep["dest_dir"])
                    self.assertTrue((col_dir / "Wrench_01" / "Wrench_01_2k.gltf").is_file())
                    self.assertTrue((col_dir / "Wrench_01" / "textures" / "diff_2k.jpg").is_file())
                    self.assertTrue((col_dir / "index.json").is_file())

                    # Resume skips already verified asset
                    rep2 = models_3d.sync_3d_collection("3d-polyhaven-cc0-models", vp, catalog_file=ROOT / "catalog.yaml", max_items=5)
                    self.assertEqual(rep2["downloaded"], 0)
                    self.assertEqual(rep2["skipped"], 1)
        finally:
            srv.shutdown()
            srv.server_close()

    def test_e2e_smithsonian_s3_xml_sync_picks_nondraco_glb_and_verifies_etag(self):
        glb_hi = b"glTF\x02\x00\x00\x00" + b"H" * 6000
        glb_lo = b"glTF\x02\x00\x00\x00" + b"L" * 1000
        meta_doc = b'{"title":"Apollo 11 Command Module"}'
        etag_hi = hashlib.md5(glb_hi).hexdigest()

        class S3Mock(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass
            def do_GET(self):
                if "delimiter=%2F" in self.path and "prefix=3d%2F" in self.path:
                    xml = (
                        '<?xml version="1.0" encoding="UTF-8"?>'
                        '<ListBucketResult xmlns="http://s3.amazonaws.com/doc/2006-03-01/">'
                        '<CommonPrefixes><Prefix>3d/aaaa1111-2222-3333-4444-555566667777/</Prefix></CommonPrefixes>'
                        '</ListBucketResult>'
                    ).encode("utf-8")
                    self.send_response(200)
                    self.send_header("Content-Length", str(len(xml)))
                    self.end_headers()
                    self.wfile.write(xml)
                elif "prefix=3d%2Faaaa1111" in self.path:
                    xml = (
                        '<?xml version="1.0" encoding="UTF-8"?>'
                        '<ListBucketResult xmlns="http://s3.amazonaws.com/doc/2006-03-01/">'
                        f'<Contents><Key>3d/aaaa1111-2222-3333-4444-555566667777/apollo-low.glb</Key><Size>{len(glb_lo)}</Size><ETag>"{hashlib.md5(glb_lo).hexdigest()}"</ETag></Contents>'
                        f'<Contents><Key>3d/aaaa1111-2222-3333-4444-555566667777/apollo-4096-high-nondraco.glb</Key><Size>{len(glb_hi)}</Size><ETag>"{etag_hi}"</ETag></Contents>'
                        f'<Contents><Key>3d/aaaa1111-2222-3333-4444-555566667777/document.json</Key><Size>{len(meta_doc)}</Size><ETag>"{hashlib.md5(meta_doc).hexdigest()}"</ETag></Contents>'
                        '</ListBucketResult>'
                    ).encode("utf-8")
                    self.send_response(200)
                    self.send_header("Content-Length", str(len(xml)))
                    self.end_headers()
                    self.wfile.write(xml)
                elif self.path.endswith("apollo-4096-high-nondraco.glb"):
                    self.send_response(200)
                    self.send_header("Content-Length", str(len(glb_hi)))
                    self.end_headers()
                    self.wfile.write(glb_hi)
                elif self.path.endswith("document.json"):
                    self.send_response(200)
                    self.send_header("Content-Length", str(len(meta_doc)))
                    self.end_headers()
                    self.wfile.write(meta_doc)
                else:
                    self.send_response(404)
                    self.end_headers()

        srv, port = _start_srv(S3Mock)
        try:
            with tempfile.TemporaryDirectory() as td:
                vp = Path(td)
                with mock.patch.object(models_3d, "SMITHSONIAN_S3_BASE", f"http://127.0.0.1:{port}"), \
                     mock.patch.object(models_3d, "check_3d_drive_support", return_value={
                         "supported": True, "reason": "ok", "effective_cap_bytes": 1024**3,
                         "reserved_headroom_bytes": 0, "effective_max_gb": 1.0,
                     }):
                    rep = models_3d.sync_3d_collection("smithsonian-open-access-media", vp, catalog_file=ROOT / "catalog.yaml", max_items=5)
                    self.assertTrue(rep["ok"], rep)
                    self.assertEqual(rep["downloaded"], 1)
                    self.assertEqual(rep["failed"], 0)
                    col_dir = Path(rep["dest_dir"])
                    self.assertTrue((col_dir / "aaaa1111__apollo-4096-high-nondraco.glb").is_file())
                    self.assertTrue((col_dir / "_meta" / "aaaa1111__meta.json").is_file())
                    self.assertTrue((col_dir / "index.json").is_file())
        finally:
            srv.shutdown()
            srv.server_close()

    def test_e2e_objaverse_lvis_round_robin_and_sync(self):
        lvis_gz = gzip.compress(json.dumps({"gear": ["u1", "u2"], "wrench": ["u3"]}).encode("utf-8"))
        paths_gz = gzip.compress(json.dumps({
            "u1": "glbs/000-000/u1.glb",
            "u2": "glbs/000-000/u2.glb",
            "u3": "glbs/000-001/u3.glb",
        }).encode("utf-8"))
        glb_data = b"glTF\x02\x00\x00\x00" + b"G" * 2048

        class HFMock(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass
            def do_GET(self):
                clean = self.path.split("?", 1)[0]
                if clean == "/lvis-annotations.json.gz":
                    body = lvis_gz
                elif clean == "/object-paths.json.gz":
                    body = paths_gz
                elif clean.endswith(".glb"):
                    body = glb_data
                else:
                    self.send_response(404)
                    self.end_headers()
                    return
                self.send_response(200)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        srv, port = _start_srv(HFMock)
        try:
            with tempfile.TemporaryDirectory() as td:
                vp = Path(td)
                with mock.patch.object(models_3d, "OBJAVERSE_HF_BASE", f"http://127.0.0.1:{port}"), \
                     mock.patch.object(models_3d, "check_3d_drive_support", return_value={
                         "supported": True, "reason": "ok", "effective_cap_bytes": 1024**3,
                         "reserved_headroom_bytes": 0, "effective_max_gb": 1.0,
                     }):
                    # Request max_items=2 -> round-robin must grab 1 gear + 1 wrench (both categories represented!)
                    rep = models_3d.sync_3d_collection("3d-objaverse-subset", vp, catalog_file=ROOT / "catalog.yaml", max_items=2)
                    self.assertTrue(rep["ok"], rep)
                    self.assertEqual(rep["downloaded"], 2)
                    cats = {it["category"] for it in rep["items"] if it["status"] == "done"}
                    self.assertEqual(cats, {"gear", "wrench"})
                    col_dir = Path(rep["dest_dir"])
                    self.assertTrue((col_dir / "gear" / "u1.glb").is_file())
                    self.assertTrue((col_dir / "wrench" / "u3.glb").is_file())
        finally:
            srv.shutdown()
            srv.server_close()

    def test_cli_3d_sync_list_and_http_api_endpoints(self):
        out = subprocess.check_output(
            [sys.executable, str(ROOT / "scripts" / "okv.py"), "3d-sync", "--list", "--json"],
            text=True,
            timeout=20,
        )
        data = json.loads(out)
        self.assertEqual(len(data["collections"]), 3)

        with tempfile.TemporaryDirectory() as td:
            srv, _st, port = server.create_server(root=ROOT, vault_dir=Path(td), host="127.0.0.1", port=0, start_watcher=False)
            threading.Thread(target=srv.serve_forever, daemon=True).start()
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/3d/collections", timeout=10) as r:
                    api_data = json.loads(r.read().decode("utf-8"))
                self.assertEqual(len(api_data["collections"]), 3)
                self.assertTrue(all("drive_supports" in c for c in api_data["collections"]))
            finally:
                srv.shutdown()
                srv.server_close()


if __name__ == "__main__":
    unittest.main()
