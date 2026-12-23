"""Tests for Zero-Dependency Multimodal Vector DB (Images + Paired Text + Audio/Hear)
and Zero-LLM standalone search across CLI, HTTP API, MCP, Hermes, and AIHarness."""
from __future__ import annotations

import json
import sqlite3
import struct
import subprocess
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from okv import DEFAULT_DB_NAME  # noqa: E402
from okv.agent_registry import AGENT_TEMPLATES  # noqa: E402
from okv.ai_harness import AIHarness, openai_tool_schemas  # noqa: E402
from okv.hermes import setup_hermes_agent  # noqa: E402
from okv.image_search import ImageSearchIndex, detect_siglip2_status, search_offline_images  # noqa: E402
from okv.mcp_server import OKVMCPServer  # noqa: E402
from okv.server import create_server  # noqa: E402
from okv.vector_db import (  # noqa: E402
    VECTOR_DIM,
    cosine_similarity,
    encode_dense_vector,
    index_vault_vectors,
    pack_vector,
    unpack_vector,
    vector_db_status,
    vector_search_multimodal,
)


def _make_tiny_png(path: Path, width: int = 320, height: int = 240) -> None:
    """Write a minimal valid PNG header (>= 600 bytes) readable by `_read_image_dimensions`."""
    path.parent.mkdir(parents=True, exist_ok=True)
    sig = b"\x89PNG\r\n\x1a\n"
    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    chunk = struct.pack(">I", len(ihdr)) + b"IHDR" + ihdr + b"\x00\x00\x00\x00"
    pad = b"IDAT" + (b"\x00" * 600)
    path.write_bytes(sig + chunk + pad)


def _build_fixture_vault(vp: Path) -> None:
    """Populate a realistic offline vault with images, Hesperian FTS, OpenStax, Field Manuals, Bulk, 3D & Audio."""
    # 1. Local & generated images
    _make_tiny_png(vp / "media" / "mushrooms" / "chanterelle_botanical_plate.png", 640, 480)
    (vp / "media" / "mushrooms" / "chanterelle_botanical_plate.json").write_text(
        json.dumps({
            "title": "Golden Chanterelle Fungi Illustration",
            "caption": "Botanical mycology plate showing gills, cap, and stem of edible chanterelle fungi",
            "tags": "mushroom fungi mycology foraging edible botanical",
        }),
        encoding="utf-8",
    )
    _make_tiny_png(vp / "ai" / "generated" / "honda_brake_caliper.png", 512, 512)
    (vp / "ai" / "generated" / "honda_brake_caliper.json").write_text(
        json.dumps({
            "title": "Automotive Disc Brake Caliper Diagram",
            "prompt": "Technical schematic of Honda Civic disc brake rotor, caliper piston, and brake pad replacement",
            "tags": "automotive car brake repair honda diagram",
        }),
        encoding="utf-8",
    )

    # 2. Synced visual archive (.okv-media-state.json)
    vis_dir = vp / "reference" / "wikimedia-commons"
    _make_tiny_png(vis_dir / "yarrow_herb_plate.png", 800, 600)
    (vis_dir / ".okv-media-state.json").write_text(
        json.dumps({
            "File:Yarrow_herb.png": {
                "file": "yarrow_herb_plate.png",
                "title": "Achillea millefolium (Yarrow) Medicinal Herb Plate",
                "description": "Wild medicinal herb botanical illustration used traditionally for wound poultice",
                "creator": "Public Domain Botanical Archive",
                "tags": ["herb", "medicinal", "plant", "botanical", "wound"],
                "size_bytes": 1024,
                "license": "CC0",
            }
        }),
        encoding="utf-8",
    )

    # 3. Poly Haven 3D asset with diffuse texture
    ph_dir = vp / "software" / "3d-models" / "polyhaven"
    _make_tiny_png(ph_dir / "oak_bark_01" / "textures" / "oak_bark_01_diff_2k.png", 1024, 1024)
    (ph_dir / ".okv-3d-state.json").write_text(
        json.dumps({
            "oak_bark_01": {
                "name": "Oak Tree Bark 01",
                "categories": ["nature", "tree", "wood"],
                "tags": ["oak", "bark", "forestry", "timber"],
                "main_file": "oak_bark_01/oak_bark_01.gltf",
                "files": ["oak_bark_01/textures/oak_bark_01_diff_2k.png"],
                "size_bytes": 4096,
            }
        }),
        encoding="utf-8",
    )

    # 4. Hesperian Health Guides (resilience_fts.sqlite with real clinical body text!)
    hesp_dir = vp / "medical" / "hesperian-health-guides"
    hesp_dir.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(str(hesp_dir / "resilience_fts.sqlite")) as hcon:
        hcon.execute(
            "CREATE VIRTUAL TABLE chapters_fts USING fts5("
            "item_key UNINDEXED, book, title, rel_path UNINDEXED, pdf_urls UNINDEXED, body, "
            "tokenize='porter unicode61')"
        )
        hcon.execute(
            "INSERT INTO chapters_fts VALUES (?, ?, ?, ?, ?, ?)",
            (
                "page:101",
                "Where There Is No Doctor",
                "Stopping Severe Bleeding and Wound Care",
                "chapters/WTND/Bleeding.md",
                "[]",
                "Apply firm direct pressure over the bleeding wound with a clean cloth or bandage. Elevate the injured limb. Use a tourniquet only for life-threatening arterial hemorrhage.",
            ),
        )
        hcon.execute(
            "INSERT INTO chapters_fts VALUES (?, ?, ?, ?, ?, ?)",
            (
                "page:102",
                "Where There Is No Doctor",
                "Medicinal Herbs and Oral Rehydration",
                "chapters/WTND/Rehydration.md",
                "[]",
                "Prepare clean boiled water with salt and sugar for dehydration and diarrhea treatment in remote communities.",
            ),
        )

    # 5. OpenStax textbook state
    os_dir = vp / "education" / "openstax"
    os_dir.mkdir(parents=True, exist_ok=True)
    (os_dir / ".okv-resilience-state.json").write_text(
        json.dumps({
            "biology-2e": {
                "title": "Biology 2e — Botany, Fungi, and Ecology",
                "file": "Biology_2e.pdf",
                "size_bytes": 52_000_000,
                "license": "CC-BY 4.0",
            }
        }),
        encoding="utf-8",
    )

    # 6. Bulk curated guides (Popular Cars + Animal Processing/Homestead)
    car_dir = vp / "survival" / "popular-cars-repair"
    car_dir.mkdir(parents=True, exist_ok=True)
    (car_dir / ".okv-bulk-state.json").write_text(
        json.dumps({
            "honda_civic_manual": {
                "title": "Honda Civic & Toyota Corolla Brake and Engine Service Manual",
                "file": "honda_civic_service.pdf",
                "creator": "Factory Service Archive",
                "subjects": ["automotive", "car repair", "brake caliper", "engine timing", "honda", "toyota"],
                "size_bytes": 18_500_000,
            }
        }),
        encoding="utf-8",
    )
    home_dir = vp / "survival" / "animal-processing-homestead"
    home_dir.mkdir(parents=True, exist_ok=True)
    (home_dir / ".okv-bulk-state.json").write_text(
        json.dumps({
            "meat_butchering": {
                "title": "Butchering, Processing and Preservation of Meat on the Homestead",
                "file": "Butchering_Meat.epub",
                "creator": "Frank Getz Ashbrook",
                "subjects": ["butchering", "meat curing", "smoking", "homesteading", "hide tanning"],
                "size_bytes": 12_000_000,
            }
        }),
        encoding="utf-8",
    )

    # 7. Field Manual Vault index.csv
    fm_dir = vp / "survival" / "field-manual-vault"
    fm_dir.mkdir(parents=True, exist_ok=True)
    (fm_dir / "index.csv").write_text(
        "id,designation,title,branch,family,group,edition_date\n"
        "fm-21-76,FM 21-76,Survival: Edible Wild Plants, Mushrooms and Water Procurement,army,FM,survival,1992\n"
        "fm-4-25-11,FM 4-25.11,First Aid: Control Bleeding and Field Trauma Dressings,army,FM,medical,2002\n",
        encoding="utf-8",
    )

    # 8. Audio Library (.okv-media-state.json + real tiny MP3 placeholder)
    aud_dir = vp / "language" / "fsi-audio"
    aud_dir.mkdir(parents=True, exist_ok=True)
    (aud_dir / "spanish_lesson_01.mp3").write_bytes(b"ID3" + b"\x00" * 256)
    (aud_dir / ".okv-media-state.json").write_text(
        json.dumps({
            "fsi_spanish_01": {
                "file": "spanish_lesson_01.mp3",
                "title": "FSI Spanish Basic Course — Lesson 01 Pronunciation Audio",
                "description": "Foreign Service Institute spoken Spanish audio drill",
                "creator": "FSI Public Domain",
                "tags": ["spanish", "language", "audio", "fsi"],
                "size_bytes": 259,
                "license": "Public Domain",
            }
        }),
        encoding="utf-8",
    )

    # 9. SigLIP2 ONNX weights directly in <vault>/ai/ (matching okv download layout!)
    ai_dir = vp / "ai"
    ai_dir.mkdir(parents=True, exist_ok=True)
    (ai_dir / "vision_model_int8.onnx").write_bytes(b"onnx-vision-stub")
    (ai_dir / "text_model_int8.onnx").write_bytes(b"onnx-text-stub")

    # 10. Synthesized Piper TTS output sample for /api/voice/file/ test
    vout = vp / "ai" / "voice_out"
    vout.mkdir(parents=True, exist_ok=True)
    (vout / "okv-tts-sample.wav").write_bytes(b"RIFF\x24\x00\x00\x00WAVEfmt " + b"\x00" * 64)


class TestVectorMultimodal(unittest.TestCase):
    def test_dense_vector_pack_unpack_and_semantic_synonyms(self) -> None:
        v_query = encode_dense_vector("toadstool", title="toadstool")
        v_fungi = encode_dense_vector("Golden chanterelle fungi mycology botanical plate", title="Chanterelle Fungi")
        v_car = encode_dense_vector("Automotive disc brake rotor and transmission repair", title="Car Brake Service")

        self.assertEqual(len(v_query), VECTOR_DIM)
        blob = pack_vector(v_query)
        self.assertEqual(len(blob), VECTOR_DIM * 4)
        rt = unpack_vector(blob)
        self.assertAlmostEqual(cosine_similarity(v_query, rt), 1.0, places=5)

        # Even with ZERO exact word overlap ("toadstool" vs "chanterelle fungi"), concept cluster similarity is high!
        sim_fungi = cosine_similarity(v_query, v_fungi)
        sim_car = cosine_similarity(v_query, v_car)
        self.assertGreater(sim_fungi, 0.25)
        self.assertGreater(sim_fungi, sim_car + 0.15)

        # Medical synonym check: "hemorrhage" matches "bleeding wound tourniquet"
        v_hem = encode_dense_vector("severe hemorrhage", title="hemorrhage")
        v_bleed = encode_dense_vector("Apply firm direct pressure to stop bleeding wound with tourniquet", title="Wound Care")
        self.assertGreater(cosine_similarity(v_hem, v_bleed), 0.25)

    def test_siglip2_detects_weights_in_vault_ai_root(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            vp = Path(td)
            (vp / "ai").mkdir(parents=True)
            (vp / "ai" / "vision_model_int8.onnx").write_bytes(b"v")
            (vp / "ai" / "text_model_int8.onnx").write_bytes(b"t")
            st = detect_siglip2_status(vp)
            self.assertTrue(st["weights_present"])
            self.assertTrue(st["onnx_weights_present"])
            self.assertTrue(st["semantic_ready"])
            self.assertEqual(st["builtin_vector_engine"], "okv-dense-256")
            self.assertIsNotNone(st["vision_onnx"])
            self.assertIsNotNone(st["text_onnx"])

            # Verify nested discover_voice_stack() structure propagates into vector_db_status()
            from unittest import mock
            from okv.vector_db import _STACK_PROBE_CACHE
            _STACK_PROBE_CACHE.clear()
            fake_voice = {
                "tts": {"ready": True, "voices": [{"filename": "en_US-lessac-high.onnx"}]},
                "stt": {"ready": True, "models": [{"filename": "ggml-base.en.bin"}]},
            }
            with mock.patch("okv.voice.discover_voice_stack", return_value=fake_voice):
                vst = vector_db_status(vp)
            self.assertTrue(vst["voice"]["tts_ready"])
            self.assertTrue(vst["voice"]["stt_ready"])
            self.assertEqual(vst["voice"]["default_voice"], "en_US-lessac-high.onnx")

    def test_index_and_zero_llm_multimodal_search(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            vp = Path(td)
            _build_fixture_vault(vp)
            db_path = vp / DEFAULT_DB_NAME

            idx_res = index_vault_vectors(vp, db_path=db_path, catalog_file=ROOT / "catalog.yaml")
            self.assertTrue(idx_res["ok"])
            self.assertFalse(idx_res["llm_required"])
            self.assertGreaterEqual(idx_res["image_vectors"], 4)
            self.assertGreaterEqual(idx_res["text_vectors"], 10)
            self.assertIn("hesperian", idx_res["texts_by_source"])
            self.assertIn("field_manual", idx_res["texts_by_source"])
            self.assertIn("bulk", idx_res["texts_by_source"])
            self.assertIn("audio", idx_res["texts_by_source"])

            # Verify vault_images_vec is genuinely populated via ImageSearchIndex.stats()
            img_stats = ImageSearchIndex(db_path).stats()
            self.assertEqual(img_stats["total_images"], idx_res["total_images"])
            self.assertEqual(img_stats["vector_count"], idx_res["image_vectors"])

            # 1. Semantic synonym search with ZERO exact keyword overlap ("toadstool" -> Chanterelle Fungi image + Biology/FM text!)
            res_mush = vector_search_multimodal(
                "toadstool",
                vault_dir=vp,
                db_path=db_path,
                catalog_file=ROOT / "catalog.yaml",
                live_kiwix_fallback=False,
            )
            self.assertTrue(res_mush["ok"])
            self.assertFalse(res_mush["llm_required"])
            self.assertGreaterEqual(len(res_mush["images"]), 1)
            self.assertIn("Chanterelle", res_mush["images"][0]["title"])
            self.assertGreater(res_mush["images"][0]["vector_score"], 0.15)
            self.assertTrue(res_mush["images"][0]["preview_url"].startswith("/api/images/file/"))
            self.assertGreaterEqual(len(res_mush["images"][0]["paired_texts"]), 1)
            self.assertGreaterEqual(len(res_mush["texts"]), 1)
            self.assertTrue(res_mush["spoken_summary"])

            # 2. Automotive brake query pairs Honda caliper diagram WITH Honda/Toyota service manual
            res_car = vector_search_multimodal(
                "Honda car brake caliper repair",
                vault_dir=vp,
                db_path=db_path,
                catalog_file=ROOT / "catalog.yaml",
                live_kiwix_fallback=False,
            )
            self.assertTrue(any("Brake" in im["title"] for im in res_car["images"]))
            self.assertTrue(any("Honda Civic" in tx["title"] for tx in res_car["texts"]))

            # 3. Medical bleeding query finds Hesperian clinical snippet + FM 4-25.11 + Yarrow wound herb plate!
            res_med = vector_search_multimodal(
                "severe hemorrhage tourniquet wound",
                vault_dir=vp,
                db_path=db_path,
                catalog_file=ROOT / "catalog.yaml",
                live_kiwix_fallback=False,
            )
            self.assertTrue(any(tx["source_kind"] == "hesperian" and "Bleeding" in tx["title"] for tx in res_med["texts"]))
            self.assertTrue(any("Yarrow" in im["title"] for im in res_med["images"]))

            # 4. Audio / Hear query returns playable Spanish FSI MP3
            res_aud = vector_search_multimodal(
                "Spanish language pronunciation audio",
                vault_dir=vp,
                db_path=db_path,
                catalog_file=ROOT / "catalog.yaml",
                live_kiwix_fallback=False,
            )
            self.assertGreaterEqual(len(res_aud["audio"]), 1)
            self.assertIn("Spanish", res_aud["audio"][0]["title"])
            self.assertTrue(res_aud["audio"][0]["audio_url"].startswith("/api/audio/file/"))

            # 5. Existing `search_offline_images()` seamlessly uses `vault_images_vec`!
            legacy_img = search_offline_images(
                "toadstool",
                vault_dir=vp,
                db_path=db_path,
                live_kiwix_fallback=False,
            )
            self.assertTrue(legacy_img["vector_search_used"])
            self.assertGreaterEqual(legacy_img["count"], 1)
            self.assertIn("Chanterelle", legacy_img["images"][0]["title"])

    def test_http_endpoints_and_file_serving(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            vp = Path(td)
            _build_fixture_vault(vp)
            db_path = vp / DEFAULT_DB_NAME
            server, _state, port = create_server(
                root=ROOT, vault_dir=vp, db_path=db_path, port=0, start_watcher=False,
            )
            th = threading.Thread(target=server.serve_forever, daemon=True)
            th.start()
            base = f"http://127.0.0.1:{port}"
            try:
                # 1. Status before index
                with urllib.request.urlopen(f"{base}/api/vectors/status", timeout=5) as r:
                    st0 = json.loads(r.read().decode("utf-8"))
                self.assertTrue(st0["ok"])
                self.assertFalse(st0["llm_required"])
                self.assertTrue(st0["needs_index"])

                # 2. Index via POST /api/vectors/index
                req = urllib.request.Request(
                    f"{base}/api/vectors/index",
                    data=json.dumps({"include_kiwix": False}).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with urllib.request.urlopen(req, timeout=15) as r:
                    ir = json.loads(r.read().decode("utf-8"))
                self.assertTrue(ir["ok"])
                self.assertGreaterEqual(ir["image_vectors"], 4)

                # 3. Search via GET /api/vectors/search
                qs = urllib.parse.urlencode({"q": "toadstool mushroom", "live": "0"})
                with urllib.request.urlopen(f"{base}/api/vectors/search?{qs}", timeout=5) as r:
                    sr = json.loads(r.read().decode("utf-8"))
                self.assertTrue(sr["ok"])
                self.assertGreaterEqual(sr["counts"]["images"], 1)
                self.assertGreaterEqual(sr["counts"]["texts"], 1)

                # 4. Serve matched image thumbnail, audio track, and Piper WAV safely
                img_url = sr["images"][0]["preview_url"]
                with urllib.request.urlopen(f"{base}{img_url}", timeout=5) as r:
                    self.assertEqual(r.status, 200)
                    self.assertTrue(r.read(8).startswith(b"\x89PNG"))

                with urllib.request.urlopen(f"{base}/api/audio/file/language/fsi-audio/spanish_lesson_01.mp3", timeout=5) as r:
                    self.assertEqual(r.status, 200)
                    self.assertTrue(r.read(3) == b"ID3")

                with urllib.request.urlopen(f"{base}/api/voice/file/okv-tts-sample.wav", timeout=5) as r:
                    self.assertEqual(r.status, 200)
                    self.assertTrue(r.read(4) == b"RIFF")

                # 5. Path traversal protection on file endpoints
                with self.assertRaises(urllib.error.HTTPError) as ctx:
                    urllib.request.urlopen(f"{base}/api/audio/file/../../etc/passwd", timeout=5)
                self.assertEqual(ctx.exception.code, 404)
            finally:
                server.shutdown()
                server.server_close()

    def test_cli_mcp_hermes_and_ai_harness_no_llm_fallback(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            vp = Path(td)
            _build_fixture_vault(vp)
            db_path = vp / DEFAULT_DB_NAME

            # 1. CLI `vector-index` and `vector-search --json`
            p_idx = subprocess.run(
                [sys.executable, str(ROOT / "scripts" / "okv.py"), "vector-index", "--vault", str(vp), "--json"],
                capture_output=True, text=True, timeout=30, check=True,
            )
            j_idx = json.loads(p_idx.stdout)
            self.assertTrue(j_idx["ok"])
            self.assertGreaterEqual(j_idx["image_vectors"], 4)

            p_srch = subprocess.run(
                [sys.executable, str(ROOT / "scripts" / "okv.py"), "vector-search", "butchering meat homestead", "--vault", str(vp), "--no-kiwix", "--json"],
                capture_output=True, text=True, timeout=30, check=True,
            )
            j_srch = json.loads(p_srch.stdout)
            self.assertTrue(j_srch["ok"])
            self.assertTrue(any("Butchering" in tx["title"] for tx in j_srch["texts"]))

            # 2. OpenAI Tool Schemas, Agent Registry & MCP Server
            tool_names = {t["function"]["name"] for t in openai_tool_schemas(allow_sql=True)}
            self.assertIn("vector_search_multimodal", tool_names)
            self.assertIn("index_vault_vectors", tool_names)
            for aid in ("coordinator", "visual-analyst", "media-curator", "farmer-mentor", "village-health-worker"):
                self.assertIn("vector_search_multimodal", AGENT_TEMPLATES[aid]["allowed_tools"])

            mcp = OKVMCPServer(vault_dir=vp, root=ROOT)
            mcp_names = {t["name"] for t in mcp.list_tools()}
            self.assertIn("vector_search_multimodal", mcp_names)
            mcp_out = mcp.call_tool("vector_search_multimodal", {"query": "Honda brake caliper"})
            self.assertFalse(mcp_out["isError"])
            payload = json.loads(mcp_out["content"][0]["text"])
            self.assertGreaterEqual(payload["counts"]["images"], 1)

            # 3. Hermes portable tool bridge (`vector-search` & `vector-status`)
            hst = setup_hermes_agent(vp)
            bridge_path = Path(hst["tool_bridge_path"])
            self.assertTrue(bridge_path.is_file())
            import os
            env = dict(os.environ)
            env["PYTHONPATH"] = str(ROOT) + (os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
            bridge = subprocess.run(
                [sys.executable, str(bridge_path), "--vault", str(vp), "vector-search", "--query", "oak bark forestry"],
                capture_output=True, text=True, timeout=30, check=True, env=env,
            )
            bj = json.loads(bridge.stdout)
            self.assertTrue(bj["ok"])
            self.assertTrue(any("Oak" in im["title"] for im in bj["images"]))

            # 4. AIHarness Path C (zero-LLM fallback) returns multimodal images + paired texts!
            harness = AIHarness(ROOT, vp)
            harness._list_ollama_models = lambda: []  # type: ignore[method-assign]
            chat_res = harness.chat("edible mushroom toadstool foraging", use_rag=True, execute_tools=True)
            self.assertEqual(chat_res["backend"], "skill-agent-fallback")
            self.assertIsNotNone(chat_res.get("multimodal"))
            self.assertGreaterEqual(chat_res["multimodal"]["counts"]["images"], 1)
            self.assertIn("Chanterelle", chat_res["reply"])


if __name__ == "__main__":
    unittest.main()
