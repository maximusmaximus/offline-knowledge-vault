"""Unit & integration tests for per-model custom agent skills, read-only SQL & tool-calling harness."""
from __future__ import annotations

import json
import shutil
import sys
import tempfile
import threading
import unittest
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from okv.ai_harness import AIHarness, openai_tool_schemas, parse_inline_tool_calls  # noqa: E402
from okv.catalog import fetch_remote_metadata, load_catalog, select_entries  # noqa: E402
from okv.database import VaultDatabase, build_database  # noqa: E402
from okv.downloader import stage_portable_bundle  # noqa: E402
from okv.metrics import load_metrics  # noqa: E402
from okv.server import create_server  # noqa: E402
from okv.skills import (  # noqa: E402
    MODEL_PROFILES,
    build_skill_pack,
    list_model_profiles,
    materialize_skill_pack,
    resolve_model_profile,
    route_skills,
)


def _start_mock_server(handler_cls: type[BaseHTTPRequestHandler]) -> tuple[ThreadingHTTPServer, str]:
    srv = ThreadingHTTPServer(("127.0.0.1", 0), handler_cls)
    srv.daemon_threads = True
    port = srv.server_address[1]
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    return srv, f"http://127.0.0.1:{port}"


class TestPerModelCustomSkills(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.entries = load_catalog(ROOT / "catalog.yaml")
        cls.status_rows = json.loads((ROOT / "status" / "status.json").read_text(encoding="utf-8"))["rows"]
        cls.metrics = load_metrics(ROOT / "status" / "metrics.json")

    def test_every_catalog_ai_model_has_explicit_profile(self):
        ai_entries = [e for e in self.entries if e["category"] == "ai"]
        self.assertGreaterEqual(len(ai_entries), 19)
        for e in ai_entries:
            self.assertIn(e["id"], MODEL_PROFILES, f"Missing MODEL_PROFILES entry for {e['id']}")

    def test_exact_item_skill_coverage_across_every_kit_and_model(self):
        profiles = list_model_profiles(self.entries)
        self.assertGreaterEqual(len(profiles), 14)

        expected_kits = {
            "llm-gemma3-270m-gguf": 2,
            "llm-qwen35-2b-gguf": 64,
            "llm-qwen35-4b-gguf": 256,
            "llm-gemma4-e2b-gguf": 256,
            "llm-qwen3-8b": 1000,
            "llm-gpt-oss-20b": 4000,
        }
        for mid, kit in expected_kits.items():
            kit_ids = {e["id"] for e in select_entries(self.entries, tier=kit)}
            pack = build_skill_pack(self.entries, model_ref=mid, status_rows=self.status_rows, metrics=self.metrics)
            item_skills = [s for s in pack["skills"] if s["kind"] == "item"]
            skill_entry_ids = {s["entry_id"] for s in item_skills}
            self.assertEqual(skill_entry_ids, kit_ids, f"1-to-1 item coverage mismatch for {mid}")
            self.assertGreater(pack["counts"]["domain"], 0)
            self.assertGreaterEqual(pack["counts"]["database"], 4)
            # Every ZIM item skill has a Kiwix book prefix & search_kiwix_zims recipe
            for sk in item_skills:
                self.assertTrue(sk["skill_md"].startswith("---\n"))
                self.assertIn(f"model_id: {mid}", sk["skill_md"])
                if sk["format"] == "zim":
                    self.assertTrue(sk["book_prefix"])
                    self.assertTrue(any(r["tool"] == "search_kiwix_zims" for r in sk["tool_recipes"]))

        # Full catalog agent has 1-to-1 skill for ALL 193 entries
        full = build_skill_pack(self.entries, model_ref="all-catalog", status_rows=self.status_rows, metrics=self.metrics)
        self.assertEqual(full["counts"]["item"], len(self.entries))

    def test_model_tier_prompt_sizing_and_strict_budget(self):
        prompts = [
            "How do I purify dirty stream water and treat a bleeding wound offline?",
            "Export a PDF with all links and checksums for Wikipedia and medical guides",
            "What is the average update cadence across maps and software repositories?",
            "How do I serve offline PMTiles basemaps and swap Organic Maps regions?",
        ]
        for mid in ("llm-gemma3-270m-gguf", "llm-qwen35-0.8b-gguf", "llm-qwen35-2b-gguf", "llm-gemma4-e2b-gguf", "llm-gpt-oss-20b"):
            pack = build_skill_pack(self.entries, model_ref=mid, status_rows=self.status_rows, metrics=self.metrics)
            budget = pack["model_profile"]["skill_budget_chars"]
            for p in prompts:
                r = route_skills(pack, p)
                self.assertLessEqual(r["used_chars"], budget, f"{mid} exceeded budget on: {p}")
                self.assertGreater(len(r["activated_skills"]), 0)

        # Tiny model prompt must be significantly shorter than flagship prompt for same item
        p_tiny = build_skill_pack(self.entries, model_ref="llm-gemma3-270m-gguf")
        p_big = build_skill_pack(self.entries, model_ref="llm-gpt-oss-20b")
        w_tiny = next(s for s in p_tiny["skills"] if s["entry_id"] == "zimgit-water")
        w_big = next(s for s in p_big["skills"] if s["entry_id"] == "zimgit-water")
        self.assertLess(len(w_tiny["active_prompt"]), len(w_big["active_prompt"]))
        self.assertEqual(w_tiny["safety_level"], "high")

    def test_custom_gguf_profile_inference(self):
        self.assertEqual(resolve_model_profile("gemma-3-270m-it-Q4_K_M.gguf")["id"], "llm-gemma3-270m-gguf")
        self.assertEqual(resolve_model_profile("Qwen3.5-2B-Q4_K_M.gguf")["id"], "llm-qwen35-2b-gguf")
        self.assertEqual(resolve_model_profile("ollama://qwen3:8b")["id"], "llm-qwen3-8b")
        self.assertEqual(resolve_model_profile("my-custom-350m.gguf")["tier"], "tiny")
        self.assertEqual(resolve_model_profile("my-custom-1.2b.gguf")["tier"], "small")
        self.assertEqual(resolve_model_profile("my-custom-3b.gguf")["tier"], "medium")
        self.assertEqual(resolve_model_profile("my-custom-14b.gguf")["tier"], "flagship")
        self.assertEqual(resolve_model_profile("mystery.gguf", size_bytes=250_000_000)["tier"], "tiny")

    def test_inline_tool_call_parsers(self):
        c1 = parse_inline_tool_calls("Let me look that up: [[TOOL:search_vault|query=water|limit=3]]")
        self.assertEqual(c1, [{"name": "search_vault", "arguments": {"query": "water", "limit": 3}}])
        c2 = parse_inline_tool_calls('```tool\n{"name": "pull_links", "arguments": {"entry_id": "zimgit-water"}}\n```')
        self.assertEqual(c2, [{"name": "pull_links", "arguments": {"entry_id": "zimgit-water"}}])

    def test_materialize_skill_pack_to_disk(self):
        tmp = Path(tempfile.mkdtemp(prefix="okv_skills_"))
        try:
            pack = build_skill_pack(self.entries, model_ref="llm-gemma3-270m-gguf", status_rows=self.status_rows, metrics=self.metrics)
            out = materialize_skill_pack(pack, tmp / "gemma270m")
            want_2gb = sum(1 for e in self.entries if 2 in (e.get("tiers") or []))
            self.assertEqual(out["counts"]["item"], want_2gb)
            self.assertTrue((tmp / "gemma270m" / "MANIFEST.json").exists())
            self.assertTrue((tmp / "gemma270m" / "SYSTEM_PROMPT.md").exists())
            self.assertTrue((tmp / "gemma270m" / "items" / "zimgit-water" / "SKILL.md").exists())
            self.assertTrue((tmp / "gemma270m" / "databases" / "db-sqlite-vault.md").exists())
            self.assertTrue((tmp / "gemma270m" / "databases" / "db-kiwix-zim.md").exists())
            self.assertTrue((tmp / "gemma270m" / "domains" / "domain-medical.md").exists())
            mf = json.loads((tmp / "gemma270m" / "MANIFEST.json").read_text(encoding="utf-8"))
            self.assertEqual(len(mf["skills"]), pack["counts"]["total"])
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


class TestAgentToolsMockServersAndSecurity(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="okv_agent_e2e_"))
        self.vault = self.tmp / "vault"
        (self.vault / "notes").mkdir(parents=True)
        (self.vault / "notes" / "camp-water.md").write_text(
            "# Camp Water Disinfection\nUse 2 drops of 6% unscented chlorine bleach per liter of clear water; wait 30 minutes.\n",
            encoding="utf-8",
        )
        self.db_path = self.tmp / "vault.db"
        self.db_stats = build_database(
            self.db_path,
            catalog_file=ROOT / "catalog.yaml",
            status_file=ROOT / "status" / "status.json",
            history_file=ROOT / "status" / "history.json",
            metrics_file=ROOT / "status" / "metrics.json",
            vault_dirs=[self.vault],
            index_local_docs=True,
        )
        self.db = VaultDatabase(self.db_path)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_db_skills_fts_and_readonly_sql_security(self):
        self.assertGreater(self.db_stats["skills"], 200)
        hits = self.db.search_skills("botulism canning", kind="item")
        self.assertTrue(any(h["entry_id"] == "usda-2015" for h in hits))

        # Valid read-only SELECT + WITH CTE
        ok_res = self.db.run_readonly_sql(
            "SELECT category, COUNT(*) AS cnt FROM entries GROUP BY category ORDER BY cnt DESC LIMIT 5"
        )
        self.assertEqual(ok_res["row_count"], 5)
        self.assertEqual(ok_res["columns"], ["category", "cnt"])

        cte_res = self.db.run_readonly_sql(
            "WITH obs AS (SELECT id, avg_update_days FROM entries WHERE update_interval_source='observed') "
            "SELECT COUNT(*) AS n FROM obs"
        )
        self.assertGreater(cte_res["rows"][0]["n"], 100)

        # Every dangerous statement MUST be rejected
        bad_queries = [
            "DROP TABLE entries",
            "DELETE FROM entries WHERE id='zimgit-water'",
            "UPDATE entries SET name='hacked'",
            "INSERT INTO meta VALUES ('x','y')",
            "PRAGMA table_info(entries)",
            "ATTACH DATABASE ':memory:' AS pwn",
            "SELECT 1; DROP TABLE entries",
            "VACUUM",
            "CREATE TABLE evil(a INT)",
        ]
        for bq in bad_queries:
            with self.assertRaises(ValueError, msg=f"Should reject SQL: {bq}"):
                self.db.run_readonly_sql(bq)

    def test_fetch_remote_metadata_downgrade_protection(self):
        fake_root = self.tmp / "fake_repo"
        fake_root.mkdir()
        shutil.copy2(ROOT / "catalog.yaml", fake_root / "catalog.yaml")
        smaller_remote = b"schema_version: 1\ngenerated_from_live_research_on: '2026-12-07'\nentries:\n- id: only-one\n  name: One\n  category: reference\n  url: https://example.com\n  check:\n    type: none\n"
        before_len = len(load_catalog(fake_root / "catalog.yaml"))
        with mock.patch("okv.catalog.http", return_value=(None, smaller_remote)):
            res = fetch_remote_metadata(fake_root)
        self.assertEqual(res["updated"], [])
        self.assertTrue(any("catalog.yaml" in s for s in res["skipped"]))
        self.assertEqual(len(load_catalog(fake_root / "catalog.yaml")), before_len)

    def test_e2e_mock_kiwix_and_openai_multihop_tool_loop(self):
        # 1. Mock local kiwix-serve
        class MockKiwix(BaseHTTPRequestHandler):
            def log_message(self, *a): pass
            def do_GET(self):
                if self.path.startswith("/search"):
                    body = (
                        '<html><body><ul>'
                        '<li><a href="/content/zimgit-water_en/A/Boiling">Water Boiling Protocol</a>'
                        '<cite>Bring water to a rolling boil for 1 full minute (3 min above 2000 m).</cite></li>'
                        '</ul></body></html>'
                    ).encode("utf-8")
                    self.send_response(200); self.send_header("Content-Type", "text/html"); self.send_header("Content-Length", str(len(body))); self.end_headers(); self.wfile.write(body)
                elif self.path == "/content/zimgit-water_en/A/Boiling":
                    body = b"<html><head><title>Water Boiling Protocol</title></head><body><h1>Boiling</h1><p>Filter cloudy water through cloth first, then boil for 1 minute (3 minutes above 6500 ft).</p></body></html>"
                    self.send_response(200); self.send_header("Content-Type", "text/html"); self.send_header("Content-Length", str(len(body))); self.end_headers(); self.wfile.write(body)
                else:
                    self.send_response(404); self.end_headers()

        # 2. Mock local llama-server (OpenAI-compatible multi-hop tool calling)
        seen_payloads: list[dict] = []

        class MockLlamaOpenAI(BaseHTTPRequestHandler):
            def log_message(self, *a): pass
            def do_GET(self):
                if self.path == "/health":
                    self.send_response(200); self.end_headers(); self.wfile.write(b'{"status":"ok"}')
                else:
                    self.send_response(404); self.end_headers()
            def do_POST(self):
                raw = self.rfile.read(int(self.headers.get("Content-Length", 0)))
                payload = json.loads(raw.decode("utf-8"))
                seen_payloads.append(payload)
                step = len(seen_payloads)
                if step == 1:
                    resp = {"choices": [{"message": {"role": "assistant", "content": "", "tool_calls": [
                        {"id": "c1", "type": "function", "function": {"name": "search_kiwix_zims", "arguments": json.dumps({"query": "boiling", "book": "zimgit-water_en"})}},
                        {"id": "c2", "type": "function", "function": {"name": "query_vault_sql", "arguments": json.dumps({"sql": "SELECT id, size_bytes FROM entries WHERE id='zimgit-water'"})}},
                        {"id": "c3", "type": "function", "function": {"name": "search_local_docs", "arguments": json.dumps({"query": "chlorine bleach drops"})}},
                    ]}}]}
                elif step == 2:
                    resp = {"choices": [{"message": {"role": "assistant", "content": "", "tool_calls": [
                        {"id": "c4", "type": "function", "function": {"name": "read_kiwix_article", "arguments": json.dumps({"path": "/content/zimgit-water_en/A/Boiling"})}},
                        {"id": "c5", "type": "function", "function": {"name": "export_results", "arguments": json.dumps({"entry_ids": ["zimgit-water"], "format": "pdf"})}},
                    ]}}]}
                else:
                    resp = {"choices": [{"message": {"role": "assistant", "content": "Per [zimgit-water], boil water for 1 minute (3 minutes above 2000 m). Per your local note camp-water.md, use 2 drops of 6% bleach per liter. PDF dossier generated."}}]}
                data = json.dumps(resp).encode("utf-8")
                self.send_response(200); self.send_header("Content-Type", "application/json"); self.send_header("Content-Length", str(len(data))); self.end_headers(); self.wfile.write(data)

        ksrv, kurl = _start_mock_server(MockKiwix)
        lsrv, lurl = _start_mock_server(MockLlamaOpenAI)
        try:
            h = AIHarness(ROOT, self.vault, llama_base_url=lurl, kiwix_base_url=kurl, exports_dir=self.tmp / "exports")
            out = h.chat("How do I boil water and export a PDF for zimgit-water?", model_profile="llm-gemma4-e2b-gguf", db=self.db)
            self.assertEqual(out["backend"], "llama.cpp")
            self.assertEqual(out["model_profile"]["tier"], "capable")
            self.assertIn("zimgit-water", out["reply"])
            self.assertEqual(len(out["tool_calls"]), 5)
            self.assertTrue(all(tc["ok"] for tc in out["tool_calls"]), f"Tool call failed: {out['tool_calls']}")
            self.assertEqual(len(out["exports"]), 1)
            pdf_file = Path(out["exports"][0]["path"])
            self.assertTrue(pdf_file.exists() and pdf_file.read_bytes().startswith(b"%PDF-1.4"))
            self.assertTrue(any("WATER SAFETY" in w for w in out["safety_warnings"]))
            # Verify tools schema was sent to llama-server
            self.assertIn("tools", seen_payloads[0])
            self.assertEqual(len(seen_payloads[0]["tools"]), len(openai_tool_schemas(allow_sql=True)))
        finally:
            ksrv.shutdown(); ksrv.server_close()
            lsrv.shutdown(); lsrv.server_close()

    def test_e2e_tiny_model_preroute_and_inline_tag_tool(self):
        calls = {"n": 0}
        sys_prompts: list[str] = []

        class MockTinyLlama(BaseHTTPRequestHandler):
            def log_message(self, *a): pass
            def do_GET(self):
                self.send_response(200); self.end_headers(); self.wfile.write(b'{"status":"ok"}')
            def do_POST(self):
                payload = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))))
                sys_prompts.append(payload["messages"][0]["content"])
                # Tiny model should NOT receive bulky OpenAI tool schemas
                assert "tools" not in payload
                calls["n"] += 1
                if calls["n"] == 1:
                    txt = "Checking details [[TOOL:get_entry_details|entry_id=zimgit-knots]]"
                else:
                    txt = "Use [zimgit-knots] (27.9 MB) for bowline and rope knots offline."
                data = json.dumps({"choices": [{"message": {"role": "assistant", "content": txt}}]}).encode("utf-8")
                self.send_response(200); self.send_header("Content-Type", "application/json"); self.send_header("Content-Length", str(len(data))); self.end_headers(); self.wfile.write(data)

        lsrv, lurl = _start_mock_server(MockTinyLlama)
        try:
            h = AIHarness(ROOT, self.vault, llama_base_url=lurl, kiwix_base_url="http://127.0.0.1:1", exports_dir=self.tmp / "exports")
            out = h.chat("How do I tie a bowline knot?", model_profile="llm-gemma3-270m-gguf", db=self.db)
            self.assertEqual(out["model_profile"]["tier"], "tiny")
            self.assertLessEqual(out["skill_budget"]["used_chars"], out["skill_budget"]["budget_chars"])
            self.assertTrue(any(tc["tool"] == "get_entry_details" and tc["ok"] for tc in out["tool_calls"]))
            self.assertTrue(any(tc["phase"] == "preroute" for tc in out["tool_calls"]))
            # Tiny model disallowed raw SQL
            sql_try = h.execute_tool("query_vault_sql", {"sql": "SELECT 1"}, db=self.db, allow_sql=False)
            self.assertFalse(sql_try["ok"])
        finally:
            lsrv.shutdown(); lsrv.server_close()

    def test_e2e_stage_portable_drive_creates_custom_skills(self):
        dst = self.tmp / "usb"
        sel = ["zimgit-water", "nhs-medicines", "llm-gemma3-270m-gguf", "kiwix-tools-windows", "llama-cpp-windows"]
        res = stage_portable_bundle(dst, ROOT, selected_ids=sel, kit=2)
        sk_root = dst / "ai" / "skills" / "llm-gemma3-270m-gguf"
        self.assertTrue((sk_root / "MANIFEST.json").exists())
        self.assertTrue((sk_root / "SYSTEM_PROMPT.md").exists())
        for eid in sel:
            self.assertTrue((sk_root / "items" / eid / "SKILL.md").exists(), f"Missing drive skill for {eid}")
        self.assertTrue(any("ai/skills/llm-gemma3-270m-gguf" in s for s in res["staged"]))

    def test_e2e_server_ai_skills_and_export_endpoints(self):
        srv, state, port = create_server(root=ROOT, vault_dir=self.vault, db_path=self.db_path, port=18781, start_watcher=False)
        state.ai.exports_dir = self.tmp / "srv_exports"
        state.ai.port = 18089  # Avoid colliding with any live user llama-server on 8089
        t = threading.Thread(target=srv.serve_forever, daemon=True)
        t.start()
        try:
            base = f"http://127.0.0.1:{port}"
            profs = json.loads(urllib.request.urlopen(f"{base}/api/ai/profiles", timeout=5).read())
            self.assertGreaterEqual(len(profs["profiles"]), 14)

            sk = json.loads(urllib.request.urlopen(f"{base}/api/ai/skills?model=llm-gemma3-270m-gguf", timeout=5).read())
            want_2gb = sum(1 for e in load_catalog(ROOT / "catalog.yaml") if 2 in (e.get("tiers") or []))
            self.assertEqual(sk["counts"]["item"], want_2gb)

            one = json.loads(urllib.request.urlopen(f"{base}/api/ai/skills/item-zimgit-water?model=llm-gemma3-270m-gguf", timeout=5).read())
            self.assertEqual(one["skill"]["entry_id"], "zimgit-water")
            self.assertIn("SKILL", one["skill"]["active_prompt"])

            # POST /api/ai/skills/match
            req = urllib.request.Request(
                f"{base}/api/ai/skills/match",
                data=json.dumps({"prompt": "pressure canning botulism usda", "model": "llm-gemma3-270m-gguf"}).encode(),
                headers={"Content-Type": "application/json"},
            )
            matched = json.loads(urllib.request.urlopen(req, timeout=5).read())
            self.assertTrue(any(s["entry_id"] == "usda-2015" for s in matched["activated_skills"]))
            self.assertTrue(any("BOTULISM" in w for w in matched["safety_warnings"]))

            # POST /api/ai/tool (read-only SQL allowed on 4B model, blocked on DROP)
            req_sql = urllib.request.Request(
                f"{base}/api/ai/tool",
                data=json.dumps({"name": "query_vault_sql", "model": "llm-qwen35-4b-gguf", "arguments": {"sql": "SELECT COUNT(*) AS n FROM agent_skills"}}).encode(),
                headers={"Content-Type": "application/json"},
            )
            sql_out = json.loads(urllib.request.urlopen(req_sql, timeout=5).read())
            self.assertTrue(sql_out["ok"])
            self.assertGreater(sql_out["rows"][0]["n"], 200)

            # POST /api/ai/chat triggering live PDF export & downloading it!
            req_chat = urllib.request.Request(
                f"{base}/api/ai/chat",
                data=json.dumps({"prompt": "Export a PDF dossier of medical sources", "model_profile": "llm-qwen35-2b-gguf"}).encode(),
                headers={"Content-Type": "application/json"},
            )
            chat_out = json.loads(urllib.request.urlopen(req_chat, timeout=10).read())
            self.assertEqual(len(chat_out["exports"]), 1)
            dl_url = base + chat_out["exports"][0]["download_url"]
            pdf_bytes = urllib.request.urlopen(dl_url, timeout=5).read()
            self.assertTrue(pdf_bytes.startswith(b"%PDF-1.4"))
        finally:
            srv.shutdown()
            srv.server_close()


if __name__ == "__main__":
    unittest.main()
