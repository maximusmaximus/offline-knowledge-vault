"""Tests for consolidated resilience auto-sync (Hesperian, OpenStax, WHO EML) & full agentic support."""
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import threading
import unittest
import urllib.request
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
    toggle_modular_skill,
)
from okv.ai_harness import AIHarness, openai_tool_schemas
from okv.catalog import entry_bytes, load_catalog
from okv.drives import plan_drive_sync
from okv.hermes import run_hermes_agent_task, setup_hermes_agent
from okv.mcp_server import OKVMCPServer
from okv.onboarding import recommend_agent_setup
from okv.resilience_sync import (
    _wikitext_to_markdown,
    list_resilience_collections,
    search_resilience_guides,
    sync_resilience_collection,
)
from okv.server import create_server


def _seed_sample_resilience_vault(vp: Path) -> None:
    """Create sample offline Hesperian chapters, OpenStax PDFs, and WHO EML PDFs in a temp vault."""
    hesp = vp / "medical" / "hesperian-health-guides"
    ch = hesp / "chapters" / "Where_There_Is_No_Doctor" / "Bleeding_and_Wounds.md"
    ch.parent.mkdir(parents=True, exist_ok=True)
    ch.write_text(
        "# Bleeding and Wounds\n"
        "**Book:** Where There Is No Doctor\n"
        "**Source:** Hesperian Health Guides\n\n---\n\n"
        "Apply firm direct pressure with a clean cloth to stop severe bleeding. "
        "For dehydration and diarrhea give oral rehydration solution (ORS) in small frequent sips.\n",
        encoding="utf-8",
    )
    (hesp / ".okv-resilience-state.json").write_text(
        json.dumps({
            "page:101": {
                "kind": "chapter_md",
                "title": "Bleeding and Wounds",
                "book": "Where There Is No Doctor",
                "revid": "101",
                "file": "chapters/Where_There_Is_No_Doctor/Bleeding_and_Wounds.md",
                "pdf_urls": ["https://hesperian.org/wp-content/uploads/pdf/en_wtnd/en_wtnd_ch04.pdf"],
                "size_bytes": ch.stat().st_size,
            }
        }),
        encoding="utf-8",
    )

    ost = vp / "education" / "openstax"
    ost.mkdir(parents=True, exist_ok=True)
    pdf_a = ost / "Anatomy_and_Physiology_2e.pdf"
    pdf_a.write_bytes(b"%PDF-1.7\n" + b"A" * 5000)
    (ost / ".okv-resilience-state.json").write_text(
        json.dumps({
            "anatomy-and-physiology-2e": {
                "title": "Anatomy and Physiology 2e",
                "slug": "anatomy-and-physiology-2e",
                "url": "https://assets.openstax.org/oscms-prodcms/media/documents/AnatomyandPhysiology2e-WEB.pdf",
                "file": "Anatomy_and_Physiology_2e.pdf",
                "size_bytes": pdf_a.stat().st_size,
                "license": "CC-BY 4.0 (OpenStax)",
            }
        }),
        encoding="utf-8",
    )

    med = vp / "medical"
    (med / "WHO-MHP-HPS-EML-2023.02-eng.pdf").write_bytes(b"%PDF-1.7\n" + b"W" * 6000)
    (med / "WHO-MHP-HPS-EML-2023.03-eng.pdf").write_bytes(b"%PDF-1.7\n" + b"C" * 5000)


class TestResilienceSyncAndCatalog(unittest.TestCase):
    def test_catalog_entries_and_kit_budgets(self) -> None:
        entries = load_catalog(ROOT / "catalog.yaml")
        emap = {e["id"]: e for e in entries}

        # WHO Adult & Children EMLs are direct-downloadable HTTP entries across all tiers
        for eid in ("who-essential-medicines", "who-essential-medicines-children"):
            self.assertIn(eid, emap)
            e = emap[eid]
            self.assertEqual((e.get("check") or {}).get("type"), "http")
            self.assertIn(2, e.get("tiers") or [])
            self.assertIn(8000, e.get("tiers") or [])

        # Hesperian & upgraded OpenStax expose sync_resilience specs
        cols = list_resilience_collections(ROOT / "catalog.yaml")
        col_ids = {c["id"] for c in cols}
        self.assertIn("hesperian-health-guides", col_ids)
        self.assertIn("openstax", col_ids)

        # Verify 2 GB and 8 TB kit budgets remain cleanly within caps
        b_2gb = sum((entry_bytes(e) or 0) for e in entries if 2 in (e.get("tiers") or []))
        self.assertLess(b_2gb, 2_000_000_000)
        b_8tb = sum((entry_bytes(e) or 0) for e in entries if 8000 in (e.get("tiers") or []))
        self.assertLess(b_8tb / 1e9, 7600.0)

    def test_wikitext_to_markdown_extracts_book_and_pdf(self) -> None:
        wt = (
            "{{bctrail|booktitle=New Where There Is No Doctor|chapterpdf=http://hesperian.org/wp-content/uploads/pdf/en_wtnd/ch1.pdf}}\n"
            "== Stopping Bleeding ==\n"
            "Use '''direct pressure''' on [[Wound Care|open wounds]].\n"
        )
        md, pdfs, book = _wikitext_to_markdown("Stopping Bleeding", wt)
        self.assertEqual(book, "New Where There Is No Doctor")
        self.assertEqual(pdfs, ["https://hesperian.org/wp-content/uploads/pdf/en_wtnd/ch1.pdf"])
        self.assertIn("## Stopping Bleeding", md)
        self.assertIn("**direct pressure**", md)
        self.assertIn("Hesperian Health Guides", md)

    def test_hesperian_wiki_mocked_sync_and_resume(self) -> None:
        fake_siteinfo = {
            "query": {
                "namespaces": {
                    "0": {"id": 0, "*": "", "content": ""},
                    "730": {"id": 730, "*": "Where There Is No Doctor", "content": ""},
                    "740": {"id": 740, "*": "A Book for Midwives", "content": ""},
                }
            }
        }
        fake_ns_pages = {
            "730": {
                "query": {
                    "pages": {
                        "42": {
                            "pageid": 42,
                            "title": "Where There Is No Doctor: Dehydration",
                            "revisions": [{
                                "revid": 9001,
                                "slots": {
                                    "main": {
                                        "*": (
                                            "{{bctrail|chapterpdf=https://hesperian.org/wp-content/uploads/pdf/en_wtnd/dehydration.pdf}}\n"
                                            "== Oral Rehydration ==\n"
                                            "Mix clean water, salt, and sugar carefully to treat dehydration from diarrhea. "
                                            "External broken ref https://example.org/ignored.pdf must not be downloaded.\n"
                                        )
                                    }
                                },
                            }],
                        }
                    }
                }
            },
            "740": {
                "query": {
                    "pages": {
                        "99": {
                            "pageid": 99,
                            "title": "A Book for Midwives: Bleeding After Birth",
                            "revisions": [{
                                "revid": 9002,
                                "slots": {
                                    "main": {
                                        "*": (
                                            "== Postpartum Hemorrhage ==\n"
                                            "Rub the womb firmly and check vital signs immediately; evacuate urgently if bleeding persists.\n"
                                        )
                                    }
                                },
                            }],
                        }
                    }
                }
            },
            "0": {"query": {"pages": {}}},
        }

        def fake_json(url: str, **_kw):
            if "siprop=namespaces" in url:
                return fake_siteinfo
            for ns_k, doc in fake_ns_pages.items():
                if f"gapnamespace={ns_k}" in url:
                    return doc
            return {"query": {"pages": {}}}

        def fake_dl(url: str, dest: Path, **_kw) -> int:
            self.assertIn("hesperian.org", url)
            dest.parent.mkdir(parents=True, exist_ok=True)
            data = b"%PDF-1.7\n" + b"X" * 4096
            dest.write_bytes(data)
            return len(data)

        with tempfile.TemporaryDirectory() as td:
            vp = Path(td)
            with mock.patch("okv.resilience_sync._http_get_json", side_effect=fake_json), \
                 mock.patch("okv.resilience_sync.stream_download_resumable", side_effect=fake_dl):
                r1 = sync_resilience_collection("hesperian-health-guides", vp, catalog_file=ROOT / "catalog.yaml", max_items=10)
                self.assertTrue(r1["ok"])
                self.assertEqual(r1["downloaded"], 3)  # 2 book chapters + 1 official hesperian.org pdf
                self.assertEqual(r1["failed"], 0)
                hesp_dir = vp / "medical" / "hesperian-health-guides"
                self.assertTrue((hesp_dir / "LICENSE-HESPERIAN.txt").is_file())
                self.assertTrue((hesp_dir / "index.json").is_file())
                self.assertTrue((hesp_dir / "resilience_fts.sqlite").is_file())
                self.assertTrue((hesp_dir / "chapters" / "A Book for Midwives" / "Bleeding After Birth.md").is_file())

                # FTS5-accelerated search must find both books cleanly
                r_fts = search_resilience_guides("postpartum hemorrhage bleeding", vp, source="hesperian")
                self.assertGreaterEqual(r_fts["total_matches"], 1)
                self.assertIn("Midwives", r_fts["results"][0]["book"])

                # Second run must resume cleanly without redownloading
                r2 = sync_resilience_collection("hesperian-health-guides", vp, catalog_file=ROOT / "catalog.yaml", max_items=10)
                self.assertTrue(r2["ok"])
                self.assertEqual(r2["downloaded"], 0)
                self.assertEqual(r2["skipped"], 3)

    def test_openstax_mocked_sync_and_resume(self) -> None:
        fake_cms = {
            "items": [
                {
                    "id": 10,
                    "title": "Biology 2e",
                    "book_state": "live",
                    "pdf_url": "https://assets.openstax.org/oscms-prodcms/media/documents/Biology2e-WEB.pdf",
                    "meta": {"slug": "biology-2e"},
                },
                {
                    "id": 11,
                    "title": "Deprecated Book",
                    "book_state": "deprecated",
                    "pdf_url": "https://assets.openstax.org/old.pdf",
                    "meta": {"slug": "deprecated-book"},
                },
            ]
        }

        def fake_dl(url: str, dest: Path, **_kw) -> int:
            dest.parent.mkdir(parents=True, exist_ok=True)
            data = b"%PDF-1.7\n" + b"B" * 8192
            dest.write_bytes(data)
            return len(data)

        with tempfile.TemporaryDirectory() as td:
            vp = Path(td)
            with mock.patch("okv.resilience_sync._http_get_json", return_value=fake_cms), \
                 mock.patch("okv.resilience_sync.stream_download_resumable", side_effect=fake_dl):
                r1 = sync_resilience_collection("openstax", vp, catalog_file=ROOT / "catalog.yaml", max_items=10)
                self.assertTrue(r1["ok"])
                self.assertEqual(r1["downloaded"], 1)  # deprecated excluded
                self.assertTrue((vp / "education" / "openstax" / "Biology 2e.pdf").is_file())
                self.assertTrue((vp / "education" / "openstax" / "index.json").is_file())

                r2 = sync_resilience_collection("openstax", vp, catalog_file=ROOT / "catalog.yaml", max_items=10)
                self.assertEqual(r2["downloaded"], 0)
                self.assertEqual(r2["skipped"], 1)

    def test_search_resilience_guides_offline_rag(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            vp = Path(td)
            _seed_sample_resilience_vault(vp)

            r_med = search_resilience_guides("severe bleeding dehydration", vp, source="medical")
            self.assertGreaterEqual(r_med["total_matches"], 1)
            self.assertEqual(r_med["results"][0]["source"], "hesperian")
            self.assertIn("Where There Is No Doctor", r_med["results"][0]["book"])

            r_who = search_resilience_guides("WHO essential medicines pediatric", vp, source="who")
            self.assertEqual(r_who["total_matches"], 2)
            self.assertTrue(all(x["source"] == "who_eml" for x in r_who["results"]))

            r_ost = search_resilience_guides("anatomy physiology", vp, source="openstax")
            self.assertEqual(r_ost["total_matches"], 1)
            self.assertEqual(r_ost["results"][0]["source"], "openstax")

    def test_plan_drive_sync_reports_resilience_collections(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            vp = Path(td)
            entries = load_catalog(ROOT / "catalog.yaml")
            plan = plan_drive_sync(
                vp, entries, [],
                override_free_bytes=20 * 1024**3,
                override_total_bytes=64 * 1024**3,
            )
            sup_ids = {c["id"] for c in plan.get("supported_resilience_collections") or []}
            self.assertIn("hesperian-health-guides", sup_ids)
            self.assertIn("openstax", sup_ids)


class TestResilienceAgenticSupport(unittest.TestCase):
    def test_souls_skills_and_subagents_wired(self) -> None:
        # 10 SOULs & 22 SKILLs including the 3 new personas and 4 new skills
        for tid in ("village-health-worker", "farmer-mentor", "energy-advisor"):
            self.assertIn(tid, AGENT_TEMPLATES)
            self.assertIn("search_resilience_guides", AGENT_TEMPLATES[tid]["allowed_tools"])
        self.assertIn("NEVER invent, extrapolate, or approximate drug dosages", AGENT_TEMPLATES["village-health-worker"]["soul_md"])

        catalog_ids = {e["id"] for e in load_catalog(ROOT / "catalog.yaml")}
        for sid in ("okv-village-health", "okv-farmer-mentor", "okv-energy-advisor", "okv-open-education"):
            self.assertIn(sid, SKILL_MAP)
            for pkg in SKILL_MAP[sid]["software_ids"]:
                self.assertIn(pkg, catalog_ids, f"Missing catalog id '{pkg}' in skill '{sid}'")

        with tempfile.TemporaryDirectory() as td:
            vp = Path(td)
            _seed_sample_resilience_vault(vp)
            prov = provision_agent_workspace(vp)
            self.assertEqual(prov["souls_count"], len(AGENT_TEMPLATES))
            self.assertEqual(prov["skills_count"], len(MODULAR_SKILLS))
            self.assertTrue((vp / "ai" / "agents" / "souls" / "village-health-worker.SOUL.md").is_file())
            self.assertTrue((vp / "ai" / "agents" / "skills" / "resilience" / "okv-village-health" / "SKILL.md").is_file())
            self.assertTrue((vp / "ai" / "agents" / "skills" / "education" / "okv-open-education" / "SKILL.md").is_file())

            # Toggle new skill dynamically
            tg = toggle_modular_skill(vp, "okv-farmer-mentor", True, agent_id="coordinator")
            self.assertTrue(tg["ok"])
            self.assertIn("okv-farmer-mentor", tg["enabled_skills"])

            # Spawn & execute village-health-worker sub-agent — must auto-run search_resilience_guides
            sp = spawn_specialized_agent(vp, template="village-health-worker", name="Clinic Helper")
            self.assertTrue(sp["ok"])
            ai = AIHarness(ROOT, vp)
            run = run_specialized_agent(
                vp, sp["agent_id"],
                "How should we treat severe bleeding and dehydration using Hesperian guides?",
                ai_harness=ai,
                catalog_file=ROOT / "catalog.yaml",
            )
            self.assertTrue(run["ok"])
            trace_tools = [t["tool"] for t in run["tool_traces"]]
            self.assertIn("search_resilience_guides", trace_tools)

            # Onboarding recommender recognizes all 10 agents + Hesperian/OpenStax/WHO presence
            rec = recommend_agent_setup(vp)
            self.assertEqual(len(rec["agents"]), len(AGENT_TEMPLATES))
            vhw = next(a for a in rec["agents"] if a["id"] == "village-health-worker")
            self.assertTrue(any("Hesperian" in h for h in vhw["highlights"]))

    def test_openai_mcp_hermes_cli_and_http_wiring(self) -> None:
        tool_names = {t["function"]["name"] for t in openai_tool_schemas(allow_sql=True)}
        self.assertIn("search_resilience_guides", tool_names)

        with tempfile.TemporaryDirectory() as td:
            vp = Path(td)
            _seed_sample_resilience_vault(vp)

            # MCP server exposes search_resilience_guides + new soul/skill resources & prompts
            mcp = OKVMCPServer(vault_dir=vp, root=ROOT)
            r_list = mcp.handle_message({"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
            mcp_names = {t["name"] for t in r_list["result"]["tools"]}
            self.assertIn("search_resilience_guides", mcp_names)

            r_call = mcp.handle_message({
                "jsonrpc": "2.0", "id": 2, "method": "tools/call",
                "params": {"name": "search_resilience_guides", "arguments": {"query": "bleeding", "source": "medical"}},
            })
            payload = json.loads(r_call["result"]["content"][0]["text"])
            self.assertTrue(payload["ok"])
            self.assertGreaterEqual(payload["total_matches"], 1)

            r_prompt = mcp.handle_message({
                "jsonrpc": "2.0", "id": 3, "method": "prompts/get",
                "params": {"name": "agent-village-health-worker", "arguments": {"task": "triage fever"}},
            })
            self.assertIn("Hesperian", r_prompt["result"]["messages"][0]["content"]["text"])

            # Hermes provisioning + auto-routed task
            hst = setup_hermes_agent(vp)
            for sk_name in ("okv-village-health", "okv-farmer-mentor", "okv-energy-advisor", "okv-open-education"):
                self.assertIn(sk_name, hst["skills"])
            htask = run_hermes_agent_task("Check Hesperian guide for dehydration", vault_dir=vp)
            self.assertTrue(htask["ok"])
            self.assertIsNotNone(htask["resilience_guides"])
            self.assertGreaterEqual(htask["resilience_guides"]["total_matches"], 1)

            # CLI `okv resilience-sync --list --json`
            proc = subprocess.run(
                [sys.executable, str(ROOT / "scripts" / "okv.py"), "resilience-sync", "--list", "--vault", str(vp), "--json"],
                capture_output=True, text=True, check=True,
            )
            cli_data = json.loads(proc.stdout)
            self.assertEqual({c["id"] for c in cli_data["collections"]}, {"hesperian-health-guides", "openstax"})

            # HTTP endpoints `/api/resilience/collections` & `/api/resilience/search`
            srv, _, port = create_server(root=ROOT, host="127.0.0.1", port=0, vault_dir=vp, start_watcher=False)
            t = threading.Thread(target=srv.serve_forever, daemon=True)
            t.start()
            try:
                cols = json.loads(urllib.request.urlopen(f"http://127.0.0.1:{port}/api/resilience/collections", timeout=5).read())
                self.assertEqual(len(cols["collections"]), 2)
                sres = json.loads(urllib.request.urlopen(f"http://127.0.0.1:{port}/api/resilience/search?q=anatomy&source=openstax", timeout=5).read())
                self.assertTrue(sres["ok"])
                self.assertEqual(sres["total_matches"], 1)
            finally:
                srv.shutdown()
                srv.server_close()


if __name__ == "__main__":
    unittest.main()
