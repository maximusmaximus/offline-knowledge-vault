"""Tests for Drive-Adaptive Top Open Torrents Registry, Scoring, Knapsack Planner,
Anti-Thrash Hysteresis Guard, Bencode Parser, CLI, HTTP API, GitHub Pages, MCP & Hermes."""
from __future__ import annotations

import hashlib
import json
import subprocess
import sys
import tempfile
import threading
import unittest
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from okv import DEFAULT_DB_NAME  # noqa: E402
from okv.agent_registry import AGENT_TEMPLATES, SKILL_MAP  # noqa: E402
from okv.ai_harness import openai_tool_schemas  # noqa: E402
from okv.hermes import setup_hermes_agent  # noqa: E402
from okv.mcp_server import OKVMCPServer  # noqa: E402
from okv.server import create_server  # noqa: E402
from okv.site_builder import build_static_site  # noqa: E402
from okv.torrents import (  # noqa: E402
    HYSTERESIS_MARGIN,
    TORRENT_CATEGORIES,
    load_top_torrents,
    parse_torrent_metadata,
    plan_adaptive_torrents,
    refresh_top_torrents,
    resolve_drive_torrent_policy,
    save_vault_torrent_state,
    score_torrent,
    search_top_torrents,
    set_torrent_pin,
    sync_adaptive_torrents,
)
from okv.vector_db import index_vault_vectors, vector_search_multimodal  # noqa: E402


def _bencode(val) -> bytes:
    if isinstance(val, int):
        return f"i{val}e".encode("ascii")
    if isinstance(val, bytes):
        return f"{len(val)}:".encode("ascii") + val
    if isinstance(val, str):
        b = val.encode("utf-8")
        return f"{len(b)}:".encode("ascii") + b
    if isinstance(val, list):
        return b"l" + b"".join(_bencode(x) for x in val) + b"e"
    if isinstance(val, dict):
        items = sorted((k.encode("utf-8") if isinstance(k, str) else k, v) for k, v in val.items())
        return b"d" + b"".join(_bencode(k) + _bencode(v) for k, v in items) + b"e"
    raise TypeError(type(val))


class TestAdaptiveTopTorrents(unittest.TestCase):
    def test_bencode_parser_extracts_infohash_size_webseeds_and_magnet(self) -> None:
        info = {"length": 12345678, "name": "wikimed_2026.zim", "piece length": 262144, "pieces": b"\x00" * 20}
        raw = _bencode({
            "announce": "https://tracker.kiwix.org/announce",
            "url-list": ["https://download.kiwix.org/zim/wikimed_2026.zim"],
            "info": info,
        })
        parsed = parse_torrent_metadata(raw)
        exp_hash = hashlib.sha1(_bencode(info)).hexdigest()
        self.assertEqual(parsed["infohash"], exp_hash)
        self.assertEqual(parsed["total_bytes"], 12345678)
        self.assertEqual(parsed["file_count"], 1)
        self.assertEqual(parsed["name"], "wikimed_2026.zim")
        self.assertEqual(len(parsed["webseeds"]), 1)
        self.assertIn(f"xt=urn:btih:{exp_hash}", parsed["magnet_uri"])

    def test_drive_tier_curve_scales_percentage_and_caps_per_drive_size(self) -> None:
        # 16 GB -> 0% metadata only
        p16 = plan_adaptive_torrents(capacity_gb=16, root=ROOT)
        self.assertEqual(p16["policy"]["mode"], "metadata_only")
        self.assertEqual(p16["policy"]["torrent_pct"], 0.0)
        self.assertEqual(p16["summary"]["selected_payload_count"], 0)
        self.assertGreaterEqual(p16["summary"]["metadata_only_count"], 35)

        # 64 GB -> 10%, max 2 GB/item, <= 5 items
        p64 = plan_adaptive_torrents(capacity_gb=64, root=ROOT)
        self.assertEqual(p64["policy"]["torrent_pct"], 10.0)
        self.assertLessEqual(p64["summary"]["selected_payload_count"], 5)
        self.assertGreaterEqual(p64["summary"]["selected_payload_count"], 3)
        for it in p64["download"]:
            self.assertLessEqual(it["size_gb"], 2.0)

        # 256 GB -> 15%, <= 12 items, <= 12 GB/item
        p256 = plan_adaptive_torrents(capacity_gb=256, root=ROOT)
        self.assertEqual(p256["policy"]["torrent_pct"], 15.0)
        self.assertLessEqual(p256["summary"]["selected_payload_count"], 12)
        for it in p256["download"]:
            self.assertLessEqual(it["size_gb"], 12.0)

        # 1 TB -> 20% | 4 TB -> 25% | 8 TB -> 30% | 16 TB -> 35%
        p1t = plan_adaptive_torrents(capacity_gb=1000, root=ROOT)
        p4t = plan_adaptive_torrents(capacity_gb=4000, root=ROOT)
        p8t = plan_adaptive_torrents(capacity_gb=8000, root=ROOT)
        p16t = plan_adaptive_torrents(capacity_gb=16000, root=ROOT)
        self.assertEqual(p1t["policy"]["torrent_pct"], 20.0)
        self.assertEqual(p4t["policy"]["torrent_pct"], 25.0)
        self.assertEqual(p8t["policy"]["torrent_pct"], 30.0)
        self.assertEqual(p16t["policy"]["torrent_pct"], 35.0)
        self.assertLess(p64["summary"]["selected_payload_count"], p256["summary"]["selected_payload_count"])
        self.assertLess(p256["summary"]["selected_payload_count"], p1t["summary"]["selected_payload_count"])
        self.assertLess(p1t["summary"]["selected_payload_count"], p4t["summary"]["selected_payload_count"])

        # Strict 5% safety floor caps budget when physical free space is tight
        pol_tight = resolve_drive_torrent_policy(int(1000e9), free_bytes=int(70e9))
        self.assertLessEqual(pol_tight["effective_budget_bytes"], int(20e9))

    def test_composite_scoring_pinning_upgrades_and_hysteresis_pruning(self) -> None:
        s_strong = score_torrent({
            "seeders": 600, "webseed_url": "https://example.org/a.zim", "torrent_url": "https://example.org/a.torrent",
            "cadence_days": 60, "snapshot_date": "2026-12-20", "size_gb": 1.7, "authority": 98,
            "infohash": "a" * 40, "publisher": "Kiwix", "license": "CC BY-SA 4.0",
        })
        s_weak = score_torrent({
            "seeders": 2, "cadence_days": 30, "snapshot_date": "2024-01-01", "size_gb": 200.0,
            "authority": 40, "publisher": "", "license": "Unknown",
        })
        self.assertGreater(s_strong["score"], s_weak["score"] + 30.0)

        with tempfile.TemporaryDirectory() as td:
            vp = Path(td)
            # Pre-seed vault state with 3 installed torrents:
            # 1. Pinned favorite (must NEVER be pruned even if big)
            # 2. Same-family older snapshot of wikimed-en (must trigger `upgrade`)
            # 3. Dead 0-seeder old torrent consuming budget (must trigger `prune`)
            reg_cur = {t["id"]: t for t in load_top_torrents(ROOT).get("torrents", [])}
            osm_cur_ver = str((reg_cur.get("tor-osm-planet-pbf") or {}).get("snapshot_version") or "2026-12-22")
            save_vault_torrent_state(vp, {
                "pinned": ["tor-osm-planet-pbf"],
                "installed": {
                    "tor-osm-planet-pbf": {
                        "id": "tor-osm-planet-pbf", "family": "osm-planet", "size_bytes": int(82e9),
                        "score_at_install": 85.0, "snapshot_version": osm_cur_ver,
                    },
                    "tor-wikimed-en-maxi": {
                        "id": "tor-wikimed-en-maxi", "family": "wikimed-en", "size_bytes": int(1.7e9),
                        "score_at_install": 90.0, "snapshot_version": "2024-01",
                    },
                    "tor-legacy-dead-pack": {
                        "id": "tor-legacy-dead-pack", "family": "dead-pack", "size_bytes": int(50e9),
                        "score_at_install": 25.0, "seeders": 0,
                    },
                },
            })
            # Plan on a 1 TB drive (20% = ~196 GB budget, osm-planet pinned takes 82 GB)
            plan = plan_adaptive_torrents(vault_dir=vp, capacity_gb=1000, root=ROOT)
            keep_ids = {x["id"] for x in plan["keep"]}
            upg_ids = {x["id"] for x in plan["upgrade"]}
            prune_ids = {x["id"] for x in plan["prune"]}
            self.assertIn("tor-osm-planet-pbf", keep_ids)
            self.assertIn("tor-wikimed-en-maxi", upg_ids)
            self.assertIn("tor-legacy-dead-pack", prune_ids)

            # Dry-run sync always writes lightweight offline metadata manifest & magnets.txt
            sr = sync_adaptive_torrents(vp, dry_run=True, root=ROOT)
            self.assertTrue(sr["ok"])
            self.assertTrue((vp / "torrents" / "torrents-manifest.json").is_file())
            self.assertTrue((vp / "torrents" / "magnets.txt").is_file())

    def test_http_cli_github_pages_vector_db_mcp_and_hermes(self) -> None:
        # 1. Verify all 8 categories represented & refresh works offline cleanly
        reg = refresh_top_torrents(root=ROOT, include_live_feeds=False, write_status=False)
        self.assertEqual(set(reg["categories"].keys()), set(TORRENT_CATEGORIES.keys()))
        for cid, meta in reg["categories"].items():
            self.assertGreaterEqual(meta["count"], 3, f"Category {cid} should have >=3 open torrents")

        # 2. Verify OpenAI schemas, Agent Registry skill & MCP tool
        self.assertIn("okv-top-torrents", SKILL_MAP)
        self.assertIn("search_top_torrents", AGENT_TEMPLATES["coordinator"]["allowed_tools"])
        self.assertIn("plan_torrent_budget", AGENT_TEMPLATES["coordinator"]["allowed_tools"])
        t_names = {t["function"]["name"] for t in openai_tool_schemas(allow_sql=True)}
        self.assertIn("search_top_torrents", t_names)
        self.assertIn("plan_torrent_budget", t_names)

        with tempfile.TemporaryDirectory() as td:
            vp = Path(td)
            # 3. Vector DB indexes top torrents cleanly!
            db_path = vp / DEFAULT_DB_NAME
            idx = index_vault_vectors(vp, db_path=db_path, catalog_file=ROOT / "catalog.yaml", extract_epub_images=False)
            self.assertGreaterEqual(idx["texts_by_source"].get("torrent", 0), 35)
            mm = vector_search_multimodal("OpenStreetMap planet torrent", vault_dir=vp, db_path=db_path, live_kiwix_fallback=False)
            self.assertTrue(any(tx["source_kind"] == "torrent" for tx in mm["texts"]))

            # 4. MCP & Hermes
            mcp = OKVMCPServer(vault_dir=vp, root=ROOT)
            m_plan = mcp.call_tool("plan_torrent_budget", {"capacity_gb": 256})
            self.assertFalse(m_plan["isError"])
            mp_json = json.loads(m_plan["content"][0]["text"])
            self.assertEqual(mp_json["policy"]["torrent_pct"], 15.0)

            hst = setup_hermes_agent(vp)
            self.assertIn("okv-top-torrents", hst["skills"])

            # 5. GitHub Pages static site emits site/data/torrents.json & UI view
            out_site = vp / "site_out"
            build_static_site(out_dir=out_site, catalog_file=ROOT / "catalog.yaml")
            self.assertTrue((out_site / "data" / "torrents.json").is_file())
            self.assertIn("view-torrents", (out_site / "index.html").read_text(encoding="utf-8"))

            # 6. Live HTTP endpoints
            server, _st, port = create_server(root=ROOT, vault_dir=vp, port=0, start_watcher=False)
            th = threading.Thread(target=server.serve_forever, daemon=True)
            th.start()
            base = f"http://127.0.0.1:{port}"
            try:
                with urllib.request.urlopen(f"{base}/api/torrents?category=os_foss", timeout=5) as r:
                    d_list = json.loads(r.read().decode("utf-8"))
                self.assertGreaterEqual(d_list["total_matches"], 5)

                with urllib.request.urlopen(f"{base}/api/torrents/plan?capacity_gb=8000", timeout=5) as r:
                    d_plan = json.loads(r.read().decode("utf-8"))
                self.assertEqual(d_plan["policy"]["torrent_pct"], 30.0)

                req_pin = urllib.request.Request(
                    f"{base}/api/torrents/pin",
                    data=json.dumps({"id": "tor-ubuntu-lts-desktop", "pinned": True}).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with urllib.request.urlopen(req_pin, timeout=5) as r:
                    d_pin = json.loads(r.read().decode("utf-8"))
                self.assertTrue(d_pin["ok"])
                self.assertIn("tor-ubuntu-lts-desktop", d_pin["pinned_ids"])

                req_sync = urllib.request.Request(
                    f"{base}/api/torrents/sync",
                    data=json.dumps({"dry_run": True}).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with urllib.request.urlopen(req_sync, timeout=5) as r:
                    d_sync = json.loads(r.read().decode("utf-8"))
                self.assertTrue(d_sync["ok"])
                self.assertTrue(d_sync["dry_run"])
            finally:
                server.shutdown()
                server.server_close()

        # 7. CLI subprocess smoke check
        p = subprocess.run(
            [sys.executable, str(ROOT / "scripts" / "okv.py"), "torrents", "plan", "--drive-gb", "256", "--json"],
            capture_output=True, text=True, timeout=20, check=True,
        )
        cj = json.loads(p.stdout)
        self.assertEqual(cj["policy"]["torrent_pct"], 15.0)
        self.assertLessEqual(cj["summary"]["selected_payload_count"], 12)


if __name__ == "__main__":
    unittest.main()
