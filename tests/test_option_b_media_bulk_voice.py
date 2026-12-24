"""Comprehensive tests for Option B: Audio/Visual archives, Bulk Science/GIS/Courseware/PyPI sync,
Offline Voice AI (Whisper STT + Piper TTS), and full agentic wiring (12 SOULs, 26 SKILLs, MCP, Hermes, HTTP, CLI).
"""
from __future__ import annotations

import hashlib
import json
import subprocess
import sys
import tempfile
import threading
import unittest
import urllib.request
import zipfile
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from okv.agent_registry import (
    AGENT_TEMPLATES,
    MODULAR_SKILLS,
    SKILL_MAP,
    provision_agent_workspace,
    run_specialized_agent,
    spawn_specialized_agent,
)
from okv.ai_harness import AIHarness, openai_tool_schemas
from okv.bulk_sync import list_bulk_collections, search_bulk_knowledge, sync_bulk_collection
from okv.catalog import entry_bytes, load_catalog, validate_catalog
from okv.downloader import extract_runtime_archive
from okv.drives import plan_drive_sync
from okv.hermes import run_hermes_agent_task, setup_hermes_agent
from okv.image_search import search_offline_images
from okv.mcp_server import OKVMCPServer
from okv.media_sync import list_media_collections, search_audio_library, search_visual_archives, sync_media_collection
from okv.server import create_server
from okv.skills import MODEL_PROFILES
from okv.voice import discover_voice_stack, speak_offline_text, transcribe_offline_audio


def _fake_download_factory(payload: bytes):
    def _dl(url: str, dest: Path, **_kw) -> int:
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(payload)
        return len(payload)
    return _dl


class TestOptionBCatalogAndSyncEngines(unittest.TestCase):
    def test_catalog_schema_voice_profiles_and_all_collections(self) -> None:
        entries = load_catalog(ROOT / "catalog.yaml")
        self.assertEqual(validate_catalog(entries), [])
        emap = {e["id"]: e for e in entries}

        # Every AI entry must have a MODEL_PROFILES record
        for e in entries:
            if e["category"] == "ai":
                self.assertIn(e["id"], MODEL_PROFILES)

        # 11 sync_media collections (6 audio + 5 visual)
        media_cols = list_media_collections(ROOT / "catalog.yaml")
        audio_ids = {c["id"] for c in media_cols if c["media_kind"] == "audio"}
        image_ids = {c["id"] for c in media_cols if c["media_kind"] == "image"}
        self.assertTrue({"librivox-curated-audio", "audio-classical-pd", "audio-great78-historical",
                         "audio-fsi-languages", "audio-nasa-history-otr", "audio-birdsong-nature"}.issubset(audio_ids))
        self.assertTrue({"wikimedia-commons-visual-pack", "images-art-museums-cc0", "images-nasa-library",
                         "images-smithsonian-2d", "images-polyhaven-hdri-textures"}.issubset(image_ids))

        # 8 sync_bulk collections
        bulk_ids = {c["id"] for c in list_bulk_collections(ROOT / "catalog.yaml")}
        self.assertTrue({"pubmed-central-oa", "arxiv-stem-subset", "mit-ocw-archive", "usgs-topo-quads",
                         "copernicus-dem-30", "pypi-github-dev-vault", "stackexchange-data-dump", "open-library-dump"}.issubset(bulk_ids))

        # 8 TB kit strictly under 7,600.0 GB decimal
        b_8tb = sum((entry_bytes(e) or 0) for e in entries if 8000 in (e.get("tiers") or []))
        self.assertLess(b_8tb / 1e9, 7600.0)

    def test_media_sync_audio_and_visual_fts_and_image_search_integration(self) -> None:
        mp3_bytes = b"ID3" + b"\x00" * 4096
        mp3_md5 = hashlib.md5(mp3_bytes).hexdigest()
        jpg_bytes = b"\xff\xd8\xff\xe0" + b"\x11" * 4096

        def fake_media_json(url: str, **_kw):
            if "advancedsearch.php" in url:
                return {"response": {"docs": [{
                    "identifier": "odyssey_librivox",
                    "title": "The Odyssey",
                    "creator": "Homer",
                    "subject": ["epic", "literature"],
                    "description": "Classic public domain audiobook of Homer's Odyssey.",
                    "collection": ["librivoxaudio"],
                }]}}
            if "/metadata/odyssey_librivox/files" in url:
                return {"result": [{"name": "odyssey_01_64kb.mp3", "size": str(len(mp3_bytes)), "md5": mp3_md5}]}
            if "images-api.nasa.gov" in url:
                return {"collection": {"items": [{
                    "data": [{"nasa_id": "PIA99999", "title": "James Webb Carina Nebula", "center": "STScI", "keywords": ["nebula", "jwst"], "description": "Deep infrared nebula view."}],
                    "links": [{"render": "image", "href": "https://images-assets.nasa.gov/image/PIA99999/PIA99999~thumb.jpg"}],
                }]}}
            return {}

        with tempfile.TemporaryDirectory() as td:
            vp = Path(td)
            with mock.patch("okv.media_sync._http_get_json", side_effect=fake_media_json), \
                 mock.patch("okv.media_sync.stream_download_resumable", side_effect=_fake_download_factory(mp3_bytes)), \
                 mock.patch("okv.media_sync.check_media_drive_support", return_value={
                     "supported": True, "usable_free_bytes": 500 * 1024**3, "reserved_headroom_bytes": 1024, "effective_max_gb": 250.0, "reason": "ok",
                 }):
                r_aud = sync_media_collection("librivox-curated-audio", vp, catalog_file=ROOT / "catalog.yaml", max_items=2)
                self.assertTrue(r_aud["ok"])
                self.assertEqual(r_aud["downloaded"], 1)
                self.assertTrue((vp / "books" / "librivox-audio" / "media_fts.sqlite").is_file())
                # Resume skips already synced file
                r_aud2 = sync_media_collection("librivox-curated-audio", vp, catalog_file=ROOT / "catalog.yaml", max_items=2)
                self.assertEqual(r_aud2["downloaded"], 0)
                self.assertEqual(r_aud2["skipped"], 1)

            with mock.patch("okv.media_sync._http_get_json", side_effect=fake_media_json), \
                 mock.patch("okv.media_sync.stream_download_resumable", side_effect=_fake_download_factory(jpg_bytes)), \
                 mock.patch("okv.media_sync.check_media_drive_support", return_value={
                     "supported": True, "usable_free_bytes": 500 * 1024**3, "reserved_headroom_bytes": 1024, "effective_max_gb": 75.0, "reason": "ok",
                 }):
                r_img = sync_media_collection("images-nasa-library", vp, catalog_file=ROOT / "catalog.yaml", max_items=2)
                self.assertTrue(r_img["ok"])
                self.assertEqual(r_img["downloaded"], 1)

            # Instant FTS5 search for audio & images + integration inside search_offline_images
            sa = search_audio_library("Odyssey Homer", vp, catalog_file=ROOT / "catalog.yaml")
            self.assertEqual(sa["total_matches"], 1)
            self.assertEqual(sa["results"][0]["collection"], "librivox-curated-audio")

            sv = search_visual_archives("Carina Nebula JWST", vp, catalog_file=ROOT / "catalog.yaml")
            self.assertEqual(sv["total_matches"], 1)

            soi = search_offline_images("Carina Nebula", vault_dir=vp, live_kiwix_fallback=False)
            self.assertGreaterEqual(soi["count"], 1)
            self.assertEqual(soi["images"][0]["source_kind"], "visual_archive")

    def test_bulk_sync_s3_pypi_and_fts_search(self) -> None:
        pdf_bytes = b"%PDF-1.7\n" + b"M" * 4096
        pdf_md5 = hashlib.md5(pdf_bytes).hexdigest()
        whl_bytes = b"PK\x03\x04" + b"W" * 4096
        whl_sha = hashlib.sha256(whl_bytes).hexdigest()

        s3_xml = (
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<ListBucketResult xmlns="http://s3.amazonaws.com/doc/2006-03-01/">'
            f'<Contents><Key>StagedProducts/Maps/USTopo/PDF/CA/CA_Yosemite_Valley_TM_geo.pdf</Key><Size>{len(pdf_bytes)}</Size><ETag>"{pdf_md5}"</ETag></Contents>'
            '</ListBucketResult>'
        )
        pypi_doc = {
            "info": {"version": "2.32.3", "summary": "Python HTTP for Humans.", "author": "Kenneth Reitz", "license": "Apache-2.0"},
            "urls": [{
                "filename": "requests-2.32.3-py3-none-any.whl",
                "packagetype": "bdist_wheel",
                "size": len(whl_bytes),
                "url": "https://files.pythonhosted.org/packages/requests-2.32.3-py3-none-any.whl",
                "digests": {"sha256": whl_sha},
            }],
        }

        with tempfile.TemporaryDirectory() as td:
            vp = Path(td)
            with mock.patch("okv.bulk_sync._http_get_text", return_value=s3_xml), \
                 mock.patch("okv.bulk_sync.stream_download_resumable", side_effect=_fake_download_factory(pdf_bytes)), \
                 mock.patch("okv.bulk_sync.check_bulk_drive_support", return_value={
                     "supported": True, "usable_free_bytes": 500 * 1024**3, "reserved_headroom_bytes": 1024, "effective_max_gb": 250.0, "reason": "ok",
                 }):
                r_s3 = sync_bulk_collection("usgs-topo-quads", vp, catalog_file=ROOT / "catalog.yaml", max_items=5)
                self.assertTrue(r_s3["ok"])
                self.assertEqual(r_s3["downloaded"], 1)
                self.assertTrue((vp / "maps" / "usgs-topo-quads" / "bulk_fts.sqlite").is_file())

            with mock.patch("okv.bulk_sync._http_get_json", return_value=pypi_doc), \
                 mock.patch("okv.bulk_sync.stream_download_resumable", side_effect=_fake_download_factory(whl_bytes)), \
                 mock.patch("okv.bulk_sync.check_bulk_drive_support", return_value={
                     "supported": True, "usable_free_bytes": 500 * 1024**3, "reserved_headroom_bytes": 1024, "effective_max_gb": 200.0, "reason": "ok",
                 }):
                r_py = sync_bulk_collection("pypi-github-dev-vault", vp, catalog_file=ROOT / "catalog.yaml", max_items=1)
                self.assertTrue(r_py["ok"])
                self.assertEqual(r_py["downloaded"], 1)
                self.assertTrue((vp / "tech" / "pypi-dev-vault" / "simple" / "index.html").is_file())

            sb1 = search_bulk_knowledge("Yosemite", vp, catalog_file=ROOT / "catalog.yaml")
            self.assertEqual(sb1["total_matches"], 1)
            self.assertEqual(sb1["results"][0]["collection"], "usgs-topo-quads")

            sb2 = search_bulk_knowledge("requests HTTP", vp, catalog_file=ROOT / "catalog.yaml")
            self.assertEqual(sb2["total_matches"], 1)
            self.assertEqual(sb2["results"][0]["collection"], "pypi-github-dev-vault")

            # plan_drive_sync surfaces media & bulk collections cleanly
            plan = plan_drive_sync(
                vp, load_catalog(ROOT / "catalog.yaml"), [],
                override_free_bytes=500 * 1024**3, override_total_bytes=2000 * 1024**3,
            )
            self.assertGreaterEqual(len(plan.get("supported_media_collections") or []), 11)
            self.assertGreaterEqual(len(plan.get("supported_bulk_collections") or []), 8)

    def test_voice_stack_extraction_and_full_agentic_wiring(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            vp = Path(td)
            # Test runtime zip extraction for whisper.cpp & piper
            w_zip = vp / "software" / "whisper-bin-x64.zip"
            w_zip.parent.mkdir(parents=True, exist_ok=True)
            with zipfile.ZipFile(w_zip, "w") as zf:
                zf.writestr("whisper-cli.exe" if sys.platform == "win32" else "whisper-cli", b"BIN")
            p_zip = vp / "software" / "piper_windows_amd64.zip"
            with zipfile.ZipFile(p_zip, "w") as zf:
                zf.writestr("piper/piper.exe" if sys.platform == "win32" else "piper/piper", b"BIN")
            if sys.platform == "darwin":
                extract_runtime_archive("piper-tts-macos-arm64", p_zip, vp)
                w_mac = vp / "runtime" / "macos" / "whisper.cpp" / "whisper-cli"
                w_mac.parent.mkdir(parents=True, exist_ok=True)
                w_mac.write_bytes(b"BIN")
            else:
                extract_runtime_archive("whisper-cpp-windows" if sys.platform == "win32" else "whisper-cpp-linux", w_zip, vp)
                extract_runtime_archive("piper-tts-windows" if sys.platform == "win32" else "piper-tts-linux", p_zip, vp)

            (vp / "ai").mkdir(parents=True, exist_ok=True)
            (vp / "ai" / "ggml-base.en.bin").write_bytes(b"MODEL" * 100)
            (vp / "ai" / "en_US-amy-medium.onnx").write_bytes(b"VOICE" * 100)
            (vp / "ai" / "en_US-amy-medium.onnx.json").write_text("{}", encoding="utf-8")

            vs = discover_voice_stack(vp)
            self.assertTrue(vs["stt"]["ready"])
            self.assertTrue(vs["tts"]["ready"])

            # Verify 12 SOULs, 26 SKILLs, MCP, Hermes, sub-agents, CLI & HTTP endpoints
            self.assertIn("media-curator", AGENT_TEMPLATES)
            self.assertIn("science-researcher", AGENT_TEMPLATES)
            catalog_ids = {e["id"] for e in load_catalog(ROOT / "catalog.yaml")}
            for sid in ("okv-audio-library", "okv-voice-ai", "okv-visual-archives", "okv-science-courseware"):
                self.assertIn(sid, SKILL_MAP)
                for pkg in SKILL_MAP[sid]["software_ids"]:
                    self.assertIn(pkg, catalog_ids, f"Missing catalog id '{pkg}' in skill '{sid}'")

            prov = provision_agent_workspace(vp)
            self.assertEqual(prov["souls_count"], len(AGENT_TEMPLATES))
            self.assertEqual(prov["skills_count"], len(MODULAR_SKILLS))

            sp = spawn_specialized_agent(vp, template="media-curator", name="Audio Curator")
            ai = AIHarness(ROOT, vp)
            rn = run_specialized_agent(vp, sp["agent_id"], "Find LibriVox audiobooks", ai_harness=ai, catalog_file=ROOT / "catalog.yaml")
            self.assertTrue(rn["ok"])
            self.assertIn("search_audio_library", [t["tool"] for t in rn["tool_traces"]])

            tool_names = {t["function"]["name"] for t in openai_tool_schemas(allow_sql=True)}
            for tn in ("search_audio_library", "search_bulk_knowledge", "get_voice_stack", "transcribe_offline_audio", "speak_offline_text"):
                self.assertIn(tn, tool_names)

            mcp = OKVMCPServer(vault_dir=vp, root=ROOT)
            r_vs = mcp.handle_message({"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "get_voice_stack", "arguments": {}}})
            self.assertTrue(json.loads(r_vs["result"]["content"][0]["text"])["stt"]["ready"])

            hst = setup_hermes_agent(vp)
            self.assertGreaterEqual(len(hst["skills"]), 12)
            self.assertIn("okv-audio-library", hst["skills"])
            self.assertIn("okv-voice-ai", hst["skills"])

            # CLI smoke checks
            for subcmd in (["media-sync", "--list", "--json"], ["bulk-sync", "--list", "--json"], ["voice", "--vault", str(vp), "--json"]):
                proc = subprocess.run([sys.executable, str(ROOT / "scripts" / "okv.py"), *subcmd], capture_output=True, text=True, check=True)
                self.assertTrue(json.loads(proc.stdout))

            # HTTP API smoke checks
            srv, _, port = create_server(root=ROOT, host="127.0.0.1", port=0, vault_dir=vp, start_watcher=False)
            t = threading.Thread(target=srv.serve_forever, daemon=True)
            t.start()
            try:
                mc = json.loads(urllib.request.urlopen(f"http://127.0.0.1:{port}/api/media/collections", timeout=5).read())
                self.assertGreaterEqual(len(mc["collections"]), 11)
                bc = json.loads(urllib.request.urlopen(f"http://127.0.0.1:{port}/api/bulk/collections", timeout=5).read())
                self.assertGreaterEqual(len(bc["collections"]), 8)
                v_http = json.loads(urllib.request.urlopen(f"http://127.0.0.1:{port}/api/voice/status", timeout=5).read())
                self.assertTrue(v_http["tts"]["ready"])
            finally:
                srv.shutdown()
                srv.server_close()

    def test_museum_cc0_artic_headers_and_nga_fallback(self) -> None:
        """Regression: ARTIC IIIF requires browser UA + Referer (else 403) and NGA CSV streams cleanly when CMA is down."""
        import http.server
        import socketserver
        from unittest import mock
        import okv.media_sync as ms

        fake_jpg = b"\xff\xd8\xff\xe0" + b"MUSEUM_IMG" * 200
        seen_artic_ref: list[str] = []

        class _MuseumHandler(http.server.BaseHTTPRequestHandler):
            def log_message(self, fmt, *args):
                return

            def do_GET(self):
                if self.path.startswith("/cma"):
                    self.send_error(504, "CMA Gateway Timeout")
                    return
                if self.path.startswith("/artic/search"):
                    body = json.dumps({
                        "data": [{"id": 28560, "title": "The Bedroom", "artist_display": "Vincent van Gogh",
                                  "date_display": "1889", "medium_display": "Oil on canvas",
                                  "department_title": "Painting", "image_id": "abc-123"}]
                    }).encode("utf-8")
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                    return
                if self.path.startswith("/iiif/abc-123/"):
                    ref = self.headers.get("Referer", "")
                    ua = self.headers.get("User-Agent", "")
                    seen_artic_ref.append(ref)
                    if "artic.edu" not in ref or "Mozilla/" not in ua:
                        self.send_error(403, "Forbidden")
                        return
                    self.send_response(200)
                    self.send_header("Content-Type", "image/jpeg")
                    self.send_header("Content-Length", str(len(fake_jpg)))
                    self.end_headers()
                    self.wfile.write(fake_jpg)
                    return
                if self.path.startswith("/nga/published_images.csv"):
                    base = f"http://127.0.0.1:{self.server.server_address[1]}/nga-iiif/uuid-99"
                    csv_body = (
                        "uuid,iiifurl,iiifthumburl,viewtype,sequence,width,height,maxpixels,openaccess,created,modified,depictstmsobjectid,assistivetext\n"
                        f'uuid-99,{base},{base}/thumb.jpg,primary,0,1200,900,,1,2020-01-01,2026-01-01,17387,"Blue ceramic jugs with painted birds."\n'
                    ).encode("utf-8")
                    self.send_response(200)
                    self.send_header("Content-Type", "text/plain; charset=utf-8")
                    self.send_header("Content-Length", str(len(csv_body)))
                    self.end_headers()
                    self.wfile.write(csv_body)
                    return
                if self.path.startswith("/nga-iiif/uuid-99/"):
                    self.send_response(200)
                    self.send_header("Content-Type", "image/jpeg")
                    self.send_header("Content-Length", str(len(fake_jpg)))
                    self.end_headers()
                    self.wfile.write(fake_jpg)
                    return
                self.send_error(404)

        httpd = socketserver.TCPServer(("127.0.0.1", 0), _MuseumHandler)
        port = httpd.server_address[1]
        th = threading.Thread(target=httpd.serve_forever, daemon=True)
        th.start()
        try:
            with tempfile.TemporaryDirectory() as td:
                vp = Path(td)
                with (
                    mock.patch.object(ms, "CLEVELAND_API", f"http://127.0.0.1:{port}/cma"),
                    mock.patch.object(ms, "ARTIC_API", f"http://127.0.0.1:{port}/artic/search"),
                    mock.patch.object(ms, "ARTIC_IIIF", f"http://127.0.0.1:{port}/iiif"),
                    mock.patch.object(ms, "NGA_OPENDATA_CSV", f"http://127.0.0.1:{port}/nga/published_images.csv"),
                ):
                    rep = sync_media_collection(
                        "images-art-museums-cc0", vp, catalog_file=ROOT / "catalog.yaml", max_items=6,
                    )
                self.assertTrue(rep["ok"])
                self.assertEqual(rep["downloaded"], 2)
                self.assertTrue(any("artic.edu" in r for r in seen_artic_ref))
                hits = search_visual_archives("ceramic jugs birds", vp, catalog_file=ROOT / "catalog.yaml")
                self.assertEqual(hits["total_matches"], 1)
                self.assertIn("National Gallery of Art", hits["results"][0]["creator"])
        finally:
            httpd.shutdown()
            httpd.server_close()


if __name__ == "__main__":
    unittest.main()
