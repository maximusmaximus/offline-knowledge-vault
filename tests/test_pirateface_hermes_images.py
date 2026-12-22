"""Unit & integration tests for 8 TB kit, PirateFace tracker, Offline Image Search, Image-Gen router & Hermes Agent."""
from __future__ import annotations

import http.server
import json
import struct
import sys
import tempfile
import threading
import unittest
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from okv import TIERS, entry_bytes  # noqa: E402
from okv.ai_harness import AIHarness, openai_tool_schemas  # noqa: E402
from okv.catalog import load_catalog, select_entries, validate_catalog  # noqa: E402
from okv.hermes import hermes_status, run_hermes_agent_task, search_field_manuals, setup_hermes_agent  # noqa: E402
from okv.image_search import (  # noqa: E402
    ImageSearchIndex,
    _read_image_dimensions,
    discover_image_gen_stack,
    index_vault_images,
    search_offline_images,
    select_best_image_model,
)
from okv.pirateface import (  # noqa: E402
    extract_magnet_webseed,
    infer_ram_tier,
    is_llm_candidate,
    is_uncensored_repo,
    pick_preferred_gguf,
    save_pirateface_cache,
    load_pirateface_cache,
)
from okv.server import OKVAppState, make_handler  # noqa: E402
from okv.skills import MODEL_PROFILES  # noqa: E402


def _make_minimal_png(width: int = 320, height: int = 240) -> bytes:
    """Create a valid minimal PNG header + padding (>1 KB) for dimension & indexing tests."""
    sig = b"\x89PNG\r\n\x1a\n"
    ihdr_data = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    ihdr = struct.pack(">I", len(ihdr_data)) + b"IHDR" + ihdr_data + b"\x00\x00\x00\x00"
    idat_payload = b"\x00" * 1200
    idat = struct.pack(">I", len(idat_payload)) + b"IDAT" + idat_payload + b"\x00\x00\x00\x00"
    iend = struct.pack(">I", 0) + b"IEND" + b"\xae\x42\x60\x82"
    return sig + ihdr + idat + iend


class TestEightTbCatalogAndPirateFace(unittest.TestCase):
    def test_8tb_kit_schema_and_budget(self):
        self.assertIn(8000, TIERS)
        entries = load_catalog(ROOT / "catalog.yaml")
        self.assertEqual(validate_catalog(entries), [])
        self.assertGreaterEqual(len(entries), 270)
        kit8 = select_entries(entries, tier="8tb")
        self.assertGreaterEqual(len(kit8), 200)
        tot_gb = sum((entry_bytes(e) or 0) for e in kit8) / 1e9
        self.assertLess(tot_gb, 7600.0, f"8 TB kit exceeds 7.6 TB usable budget: {tot_gb:.1f} GB")

        ids = {e["id"] for e in entries}
        for must in (
            "trex-field-manual-vault-zim",
            "trex-field-manual-vault-md",
            "trex-field-manual-vault-full-torrent",
            "llm-pf-qwen4-35b-a3b-gguf",
            "llm-pf-inkling2-mini-uncensored-gguf",
            "img-flux3-klein-gguf",
            "img-flux2-klein-4b-gguf",
            "img-z-image-turbo-gguf",
            "img-qwen-image-21-turbo-gguf",
            "img-siglip2-vision-onnx",
            "hermes-agent-src",
            "sd-cpp-windows-vulkan",
        ):
            self.assertIn(must, ids)
        for e in entries:
            if e["category"] == "ai":
                self.assertIn(e["id"], MODEL_PROFILES)

    def test_pirateface_classification_and_gguf_picker(self):
        self.assertTrue(is_uncensored_repo("AtomicChat/Inkling-2-Mini-Uncensored-GGUF"))
        self.assertTrue(is_uncensored_repo("bullerwins/Huihui-gemma-4-26B-A4B-it-abliterated-GGUF"))
        self.assertTrue(is_uncensored_repo("OBLITERATUS/Qwen4-35B-A3B-OBLITERATED"))
        self.assertFalse(is_uncensored_repo("unsloth/Qwen4-35B-A3B-GGUF"))

        self.assertTrue(is_llm_candidate("unsloth/Qwen4-35B-A3B-GGUF"))
        self.assertTrue(is_llm_candidate("openbmb/MiniCPM-o-4_5-gguf"))
        self.assertFalse(is_llm_candidate("lesliemore/z-image-turbo-nsfw-v2-GGUF"))
        self.assertFalse(is_llm_candidate("herald-dictation/silero-vad-v6.2-gguf"))
        self.assertFalse(is_llm_candidate("GCSA-AiLab/GLM-5.3-Flash-Abliterated-LoRA-GGUF"))

        mag = "magnet:?xt=urn:btih:abc&ws=https%3A%2F%2Fpirateface.co%2Fapi%2Fws%2Fu%2Fm%2Frev%2F"
        self.assertEqual(extract_magnet_webseed(mag), "https://pirateface.co/api/ws/u/m/rev/")
        self.assertEqual(infer_ram_tier("x/tiny-2b", 1_500_000_000), "compact")
        self.assertEqual(infer_ram_tier("x/mid-12b", 7_000_000_000), "laptop")
        self.assertEqual(infer_ram_tier("x/big-30b", 18_000_000_000), "workstation")

        tree = [
            {"type": "file", "path": "imatrix.gguf", "size": 500_000},
            {"type": "file", "path": "mmproj-F16.gguf", "size": 800_000_000},
            {"type": "file", "path": "Model-Q8_0.gguf", "size": 14_000_000_000},
            {"type": "file", "path": "Model-Q4_K_M.gguf", "size": 7_100_000_000},
            {"type": "file", "path": "Model-Q4_K_M-00002-of-00002.gguf", "size": 3_000_000_000},
        ]
        hit, mmproj = pick_preferred_gguf(tree)
        self.assertIsNotNone(hit)
        self.assertEqual(hit["path"], "Model-Q4_K_M.gguf")
        self.assertIsNotNone(mmproj)
        self.assertEqual(mmproj["path"], "mmproj-F16.gguf")

        with tempfile.TemporaryDirectory() as td:
            cp = Path(td) / "pf.json"
            save_pirateface_cache({"stock": [{"repo_id": "a/b"}], "uncensored": [{"repo_id": "c/d"}]}, cp)
            loaded = load_pirateface_cache(cp)
            self.assertEqual(loaded["stock"][0]["repo_id"], "a/b")


class TestOfflineImageSearchAndModelRouter(unittest.TestCase):
    def test_local_image_indexing_dimensions_and_kiwix_live_extraction(self):
        with tempfile.TemporaryDirectory() as td:
            vp = Path(td)
            img_dir = vp / "media" / "botany"
            img_dir.mkdir(parents=True)
            png = img_dir / "yarrow_achillea_millefolium.png"
            png.write_bytes(_make_minimal_png(640, 480))
            png.with_suffix(".json").write_text(
                json.dumps({"title": "Yarrow medicinal plant illustration", "tags": "herbal botany first aid"}),
                encoding="utf-8",
            )
            self.assertEqual(_read_image_dimensions(png), (640, 480))

            idx_res = index_vault_images(vp)
            self.assertTrue(idx_res["ok"])
            self.assertEqual(idx_res["indexed_local"], 1)

            res = search_offline_images("yarrow medicinal", vault_dir=vp, live_kiwix_fallback=False)
            self.assertEqual(res["count"], 1)
            self.assertEqual(res["images"][0]["width"], 640)
            self.assertEqual(res["images"][0]["height"], 480)

            # Test live Kiwix HTML image extraction via local mock HTTP server
            class _MockKiwix(http.server.BaseHTTPRequestHandler):
                def log_message(self, *a):
                    pass

                def do_GET(self):
                    if self.path.startswith("/search"):
                        html = '<ul><li><a href="/content/wiki/Solar_panel">Solar panel</a></li></ul>'
                    else:
                        html = '<html><body><img src="/content/wiki/I/solar_diagram.png" width="400" height="300" alt="Photovoltaic solar panel wiring diagram"></body></html>'
                    self.send_response(200)
                    self.send_header("Content-Type", "text/html")
                    self.end_headers()
                    self.wfile.write(html.encode("utf-8"))

            srv = http.server.HTTPServer(("127.0.0.1", 0), _MockKiwix)
            t = threading.Thread(target=srv.serve_forever, daemon=True)
            t.start()
            try:
                kurl = f"http://127.0.0.1:{srv.server_port}"
                kres = search_offline_images("solar panel", vault_dir=vp, kiwix_url=kurl, live_kiwix_fallback=True)
                self.assertTrue(kres["kiwix_live_used"])
                self.assertGreaterEqual(kres["count"], 1)
                self.assertEqual(kres["images"][0]["source_kind"], "kiwix_zim")
                self.assertIn("solar_diagram.png", kres["images"][0]["path_or_url"])
            finally:
                srv.shutdown()
                srv.server_close()

    def test_smart_image_gen_model_selection(self):
        with tempfile.TemporaryDirectory() as td:
            vp = Path(td)
            ig = vp / "ai" / "image-gen"
            ig.mkdir(parents=True)
            plat = "windows" if sys.platform == "win32" else ("macos" if sys.platform == "darwin" else "linux")
            sd_dir = vp / "runtime" / plat / "stable-diffusion.cpp" / "vulkan"
            sd_dir.mkdir(parents=True)
            sd_name = "sd-cli.exe" if sys.platform == "win32" else "sd-cli"
            (sd_dir / sd_name).write_bytes(b"mock-sd")

            for fn in (
                "flux3-image-klein-Q4_0.gguf",
                "flux-2-klein-4b-Q4_K_M.gguf",
                "z-image-turbo-Q4_K_M.gguf",
                "qwen-image-2.1-turbo-Q4_K_M.gguf",
                "flux2-vae.safetensors",
                "z-image-ae.safetensors",
                "qwen_image_vae.safetensors",
                "Qwen3VL-4B-Instruct-Q4_K_M.gguf",
                "Qwen3-4B-Instruct-2507-Q4_K_M.gguf",
            ):
                (ig / fn).write_bytes(b"weights")

            stack = discover_image_gen_stack(vp)
            self.assertTrue(stack["sd_cli"]["installed"])
            self.assertEqual(stack["ready_count"], 4)

            from unittest.mock import patch

            fake_hw = {"ram_gb": 32.0, "vram_gb": 12.0, "cpu_threads": 16, "recommended_backend": "vulkan", "gpu_name": "Test GPU"}
            with patch("okv.image_search.detect_image_hardware", return_value=fake_hw):
                sel_text = select_best_image_model("poster with bold typography saying WATER FILTER DIAGRAM", vault_dir=vp)
                self.assertEqual(sel_text["selected"]["id"], "img-qwen-image-21-turbo")
                self.assertTrue(sel_text["selected"]["ready"])

                sel_edit = select_best_image_model("edit lighting on reference photo", vault_dir=vp, reference_image="ref.png")
                self.assertEqual(sel_edit["selected"]["id"], "img-flux3-klein")
                self.assertIn("-r", sel_edit["command_preview"])

                sel_fast = select_best_image_model("photorealistic cabin in mountains", vault_dir=vp, prefer_speed=True)
                self.assertIn(sel_fast["selected"]["id"], ("img-flux2-klein-4b", "img-flux3-klein"))


class TestHermesAgentFieldManualsAndServerEndpoints(unittest.TestCase):
    def test_hermes_setup_field_manuals_and_http_api(self):
        with tempfile.TemporaryDirectory() as td:
            vp = Path(td)
            fm_dir = vp / "survival" / "field-manual-vault"
            fm_dir.mkdir(parents=True)
            (fm_dir / "index.csv").write_text(
                "id,designation,title,edition_date,status,collection,branch,pub_type,family,group,pdf_path,epub_path,md_path\n"
                "fm_4_25_11,FM 4-25.11,First Aid,2002-12,current,core,army,FM,Doctrine & Field Manuals,Medical & TCCC,a.pdf,a.epub,a.md\n"
                "tc_3_25_26,TC 3-25.26,Map Reading and Land Navigation,2013-11,current,core,army,TC,Doctrine & Field Manuals,Fieldcraft & Survival,b.pdf,b.epub,b.md\n",
                encoding="utf-8",
            )
            st = setup_hermes_agent(vp)
            self.assertTrue(st["configured"])
            self.assertGreaterEqual(len(st["skills"]), 8)
            self.assertIn("okv-village-health", st["skills"])
            self.assertTrue((vp / "ai" / "hermes" / "config.yaml").exists())
            self.assertTrue((vp / "ai" / "hermes" / "okv_hermes_tools.py").exists())
            self.assertNotIn(b"\r\n", (vp / "ai" / "run-hermes-linux.sh").read_bytes())
            self.assertNotIn(b"\r\n", (vp / "ai" / "run-hermes-macos.command").read_bytes())

            fm = search_field_manuals("land navigation", vp)
            self.assertTrue(fm["installed"])
            self.assertEqual(fm["total_indexed"], 2)
            self.assertEqual(fm["results"][0]["designation"], "TC 3-25.26")

            # Verify new OpenAI tools registered
            tool_names = {t["function"]["name"] for t in openai_tool_schemas(allow_sql=True)}
            for tn in ("search_offline_images", "select_image_gen_model", "generate_offline_image", "search_pirateface_models", "search_field_manuals"):
                self.assertIn(tn, tool_names)

            # Verify Hermes task runner routes multiple tools offline
            run_res = run_hermes_agent_task("Find field manuals on first aid and pick best image model for a diagram", vault_dir=vp)
            self.assertTrue(run_res["ok"])
            act_tools = {a["tool"] for a in run_res["actions"]}
            self.assertIn("search_field_manuals", act_tools)
            self.assertIn("select_image_gen_model", act_tools)

            # Verify live HTTP server endpoints
            state = OKVAppState(ROOT, vault_dir=vp, db_path=vp / "vault.db")
            srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), make_handler(state))
            th = threading.Thread(target=srv.serve_forever, daemon=True)
            th.start()
            try:
                base = f"http://127.0.0.1:{srv.server_port}"
                h = json.loads(urllib.request.urlopen(f"{base}/api/hermes/status", timeout=5).read())
                self.assertTrue(h["configured"])
                m = json.loads(urllib.request.urlopen(f"{base}/api/images/models", timeout=5).read())
                self.assertIn("models", m)
                sel = json.loads(urllib.request.urlopen(f"{base}/api/images/select?prompt=poster+sign", timeout=5).read())
                self.assertIn("selected", sel)
                fmr = json.loads(urllib.request.urlopen(f"{base}/api/field-manuals/search?q=First+Aid", timeout=5).read())
                self.assertEqual(fmr["results"][0]["designation"], "FM 4-25.11")
            finally:
                srv.shutdown()
                srv.server_close()

    def test_find_sd_cli_detects_extracted_sd_cpp_runtime_dirs(self):
        from okv.image_search import find_sd_cli
        plat = "windows" if sys.platform == "win32" else ("macos" if sys.platform == "darwin" else "linux")
        exe = "sd-cli.exe" if sys.platform == "win32" else "sd-cli"
        with tempfile.TemporaryDirectory() as td:
            vp = Path(td)
            (vp / "runtime" / plat / "sd.cpp").mkdir(parents=True)
            (vp / "runtime" / plat / "sd.cpp-cpu").mkdir(parents=True)
            (vp / "runtime" / plat / "sd.cpp" / exe).write_bytes(b"bin")
            (vp / "runtime" / plat / "sd.cpp-cpu" / exe).write_bytes(b"bin")
            found_gpu = find_sd_cli(vp)
            self.assertTrue(found_gpu["installed"])
            self.assertEqual(found_gpu["primary"]["backend"], "vulkan")
            found_cpu = find_sd_cli(vp, prefer_backend="cpu")
            self.assertTrue(found_cpu["installed"])
            self.assertEqual(found_cpu["primary"]["backend"], "cpu")


if __name__ == "__main__":
    unittest.main()
