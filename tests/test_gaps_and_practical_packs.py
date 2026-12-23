"""Tests for the 16 new gap-filling catalog packs/tools, Field Manual ZIP indexing,
EPUB embedded illustration extraction, living `gaps.yaml` tracker, and GitHub Pages Gaps build."""
from __future__ import annotations

import json
import struct
import subprocess
import sys
import tempfile
import threading
import unittest
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from okv import DEFAULT_DB_NAME  # noqa: E402
from okv.agent_registry import AGENT_TEMPLATES, SKILL_MAP  # noqa: E402
from okv.ai_harness import openai_tool_schemas  # noqa: E402
from okv.bulk_sync import list_bulk_collections  # noqa: E402
from okv.catalog import load_catalog, validate_catalog  # noqa: E402
from okv.gaps import evaluate_gaps, upsert_gap  # noqa: E402
from okv.hermes import search_field_manuals, setup_hermes_agent  # noqa: E402
from okv.mcp_server import OKVMCPServer  # noqa: E402
from okv.server import create_server  # noqa: E402
from okv.site_builder import build_static_site  # noqa: E402
from okv.vector_db import (  # noqa: E402
    extract_epub_illustrations,
    index_vault_vectors,
    vector_search_multimodal,
)


def _make_large_png_bytes(width: int = 400, height: int = 300, pad_bytes: int = 16_000) -> bytes:
    sig = b"\x89PNG\r\n\x1a\n"
    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    chunk = struct.pack(">I", len(ihdr)) + b"IHDR" + ihdr + b"\x00\x00\x00\x00"
    return sig + chunk + b"IDAT" + (b"\x7f" * pad_bytes)


class TestGapsAndPracticalPacks(unittest.TestCase):
    def test_catalog_contains_all_16_gap_packs_and_tools(self) -> None:
        entries = load_catalog(ROOT / "catalog.yaml")
        self.assertEqual(validate_catalog(entries), [])
        by_id = {e["id"]: e for e in entries}
        expected_ids = [
            "img-siglip2-tokenizer-json",
            "librecad-windows",
            "librecad-linux",
            "librecad-macos",
            "opencpn-windows",
            "opencpn-macos",
            "ia-blacksmith-welding-machining",
            "ia-carpentry-building-plumbing",
            "ia-veterinary-livestock-care",
            "ia-small-engines-tractors-diesel",
            "ia-water-wells-pumps-sanitation",
            "ia-radio-neets-electronics",
            "ia-textiles-soap-practical-chem",
            "ia-austere-trauma-wilderness-med",
            "ia-navigation-seamanship-knots",
            "ia-k12-homeschool-literacy",
        ]
        for eid in expected_ids:
            self.assertIn(eid, by_id, f"Missing gap-filling catalog entry: {eid}")

        bulk_ids = {c["id"] for c in list_bulk_collections(ROOT / "catalog.yaml")}
        for eid in expected_ids[6:]:
            self.assertIn(eid, bulk_ids)

    def test_field_manual_zip_reading_and_epub_illustration_vector_indexing(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            vp = Path(td)
            # 1. Create bundled FieldManualVault_MD_2026-11.zip WITHOUT unpacked index.csv
            surv = vp / "survival"
            surv.mkdir(parents=True)
            with zipfile.ZipFile(surv / "FieldManualVault_MD_2026-11.zip", "w") as zf:
                zf.writestr(
                    "FieldManualVault/index.csv",
                    "id,designation,title,branch,family,group,edition_date\n"
                    "tm-9-237,TM 9-237,Operator's Manual: Welding Theory and Application,army,TM,maintenance,1976\n"
                    "fm-5-426,FM 5-426,Carpentry and Timber Construction,army,FM,engineering,1995\n",
                )

            # Search directly from ZIP without unpacking
            fm_res = search_field_manuals("welding", vp)
            self.assertTrue(fm_res["ok"])
            self.assertTrue(fm_res["installed"])
            self.assertEqual(fm_res["total_indexed"], 2)
            self.assertEqual(fm_res["matched"], 1)
            self.assertIn("TM 9-237", fm_res["results"][0]["designation"])
            self.assertIn(".zip!", fm_res["index_source"])

            # 2. Create a synced `.epub` containing a real >12 KB illustration PNG
            bdir = surv / "blacksmith-welding-machining"
            bdir.mkdir(parents=True)
            epub_path = bdir / "Farm_Blacksmithing.epub"
            with zipfile.ZipFile(epub_path, "w") as zf:
                zf.writestr("OEBPS/images/anvil_forging_plate.png", _make_large_png_bytes(640, 480, 18_000))
                zf.writestr("OEBPS/images/tiny_icon.png", b"\x89PNG" + b"\x00" * 500)
            (bdir / ".okv-bulk-state.json").write_text(
                json.dumps({
                    "farm_blacksmith": {
                        "file": "Farm_Blacksmithing.epub",
                        "title": "Farm Blacksmithing and Anvil Forging Illustrated",
                        "creator": "J. M. Drew",
                        "subjects": ["blacksmithing", "forging", "anvil", "welding"],
                        "size_bytes": epub_path.stat().st_size,
                    }
                }),
                encoding="utf-8",
            )

            ex = extract_epub_illustrations(vp)
            self.assertTrue(ex["ok"])
            self.assertEqual(ex["books_scanned"], 1)
            self.assertEqual(ex["images_extracted"], 1)

            # 3. Vector-index entire vault -> must include BOTH Field Manual ZIP rows AND extracted EPUB plate!
            db_path = vp / DEFAULT_DB_NAME
            idx = index_vault_vectors(vp, db_path=db_path, catalog_file=ROOT / "catalog.yaml")
            self.assertTrue(idx["ok"])
            self.assertGreaterEqual(idx["image_vectors"], 1)
            self.assertEqual(idx["texts_by_source"].get("field_manual"), 2)

            mm = vector_search_multimodal(
                "blacksmith anvil forging welding",
                vault_dir=vp,
                db_path=db_path,
                catalog_file=ROOT / "catalog.yaml",
                live_kiwix_fallback=False,
            )
            self.assertGreaterEqual(mm["counts"]["images"], 1)
            self.assertIn("Blacksmithing", mm["images"][0]["title"])
            self.assertTrue(any(tx["source_kind"] == "field_manual" and "Welding" in tx["title"] for tx in mm["texts"]))

    def test_living_gaps_tracker_agentic_wiring_http_and_github_pages(self) -> None:
        # 1. Verify production gaps.yaml evaluates cleanly
        live_gaps = evaluate_gaps(root=ROOT)
        self.assertTrue(live_gaps["ok"])
        self.assertGreaterEqual(live_gaps["counts"]["total"], 8)
        self.assertGreaterEqual(live_gaps["counts"]["filled"], 4)
        self.assertGreaterEqual(live_gaps["counts"]["open"], 3)

        # 2. Verify new SOUL persona, 4 modular skills, OpenAI tool & MCP tool
        self.assertIn("trades-workshop-master", AGENT_TEMPLATES)
        for sid in ("okv-trades-construction", "okv-small-engines-machinery", "okv-veterinary-livestock", "okv-k12-homeschool"):
            self.assertIn(sid, SKILL_MAP)
        tool_names = {t["function"]["name"] for t in openai_tool_schemas(allow_sql=True)}
        self.assertIn("get_vault_gaps", tool_names)

        # 3. Test upsert_gap, HTTP /api/gaps + /api/gaps/update, MCP, Hermes, and build_static_site in temp dir
        with tempfile.TemporaryDirectory() as td:
            tmp_root = Path(td)
            (tmp_root / "catalog.yaml").write_text((ROOT / "catalog.yaml").read_text(encoding="utf-8"), encoding="utf-8")
            (tmp_root / "gaps.yaml").write_text((ROOT / "gaps.yaml").read_text(encoding="utf-8"), encoding="utf-8")

            add_res = upsert_gap(
                title="Offline Ham Digital Modes Reference",
                category="knowledge",
                status="open",
                priority="medium",
                summary="Bundle WSJT-X and fldigi offline operating guides.",
                root=tmp_root,
            )
            self.assertTrue(add_res["ok"])
            self.assertEqual(add_res["action"], "created")
            gid = add_res["gap"]["id"]

            upd_res = upsert_gap(gap_id=gid, status="filled", root=tmp_root)
            self.assertTrue(upd_res["ok"])
            self.assertEqual(upd_res["action"], "updated")
            self.assertEqual(upd_res["gap"]["status"], "filled")

            # Verify GitHub Pages static site builder emits site/data/gaps.json & embeds gaps in vault-data.js
            out_site = tmp_root / "site_out"
            build_static_site(out_dir=out_site, catalog_file=tmp_root / "catalog.yaml")
            gaps_json = out_site / "data" / "gaps.json"
            self.assertTrue(gaps_json.is_file())
            gj = json.loads(gaps_json.read_text(encoding="utf-8"))
            self.assertTrue(any(g["id"] == gid and g["status"] == "filled" for g in gj["gaps"]))
            vjs = (out_site / "vault-data.js").read_text(encoding="utf-8")
            self.assertIn('"gaps":{', vjs)
            idx_html = (out_site / "index.html").read_text(encoding="utf-8")
            self.assertIn("ovGapsSection", idx_html)
            self.assertIn("view-gaps", idx_html)

            # Verify MCP `get_vault_gaps` and Hermes 14 skills
            vp = tmp_root / "vault"
            vp.mkdir()
            mcp = OKVMCPServer(vault_dir=vp, root=tmp_root)
            mcp_res = mcp.call_tool("get_vault_gaps", {"status": "filled"})
            self.assertFalse(mcp_res["isError"])
            mcp_data = json.loads(mcp_res["content"][0]["text"])
            self.assertTrue(any(g["id"] == gid for g in mcp_data["gaps"]))

            hst = setup_hermes_agent(vp)
            self.assertIn("okv-trades-workshop", hst["skills"])
            self.assertIn("okv-k12-homeschool", hst["skills"])

            # Verify HTTP /api/gaps and POST /api/gaps/update
            server, _st, port = create_server(root=tmp_root, vault_dir=vp, port=0, start_watcher=False)
            th = threading.Thread(target=server.serve_forever, daemon=True)
            th.start()
            base = f"http://127.0.0.1:{port}"
            try:
                with urllib.request.urlopen(f"{base}/api/gaps", timeout=5) as r:
                    api_g = json.loads(r.read().decode("utf-8"))
                self.assertTrue(api_g["ok"])
                self.assertTrue(any(g["id"] == gid for g in api_g["gaps"]))

                req = urllib.request.Request(
                    f"{base}/api/gaps/update",
                    data=json.dumps({"id": gid, "status": "open"}).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with urllib.request.urlopen(req, timeout=5) as r:
                    ur = json.loads(r.read().decode("utf-8"))
                self.assertTrue(ur["ok"])
                self.assertEqual(ur["gap"]["status"], "open")
            finally:
                server.shutdown()
                server.server_close()

        # 4. Verify CLI `okv gaps list --json`
        p = subprocess.run(
            [sys.executable, str(ROOT / "scripts" / "okv.py"), "gaps", "list", "--json"],
            capture_output=True, text=True, timeout=20, check=True,
        )
        cj = json.loads(p.stdout)
        self.assertTrue(cj["ok"])
        self.assertGreaterEqual(cj["counts"]["total"], 8)


if __name__ == "__main__":
    unittest.main()
