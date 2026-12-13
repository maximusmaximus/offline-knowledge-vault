"""Unit & integration tests for Organized Agent Souls (SOUL.md), Toggleable SKILL.md Packs,
Specialized Sub-Agent Orchestration, Zero-Dependency MCP stdio Server, and the
Top Open-Source Software / Ubuntu 26.04 LTS & Lightweight Linux / Home Assistant catalog expansion.
"""
from __future__ import annotations

import json
import tempfile
import threading
import unittest
import urllib.request
from pathlib import Path

from okv.agent_registry import (
    AGENT_TEMPLATES,
    MODULAR_SKILLS,
    list_modular_skills,
    list_subagents,
    provision_agent_workspace,
    run_specialized_agent,
    spawn_specialized_agent,
    stop_subagent,
    toggle_modular_skill,
)
from okv.catalog import TIERS, load_catalog, validate_catalog
from okv.hermes import setup_hermes_agent
from okv.mcp_server import OKVMCPServer
from okv.server import create_server

ROOT = Path(__file__).resolve().parent.parent


class TestAgentSoulsSkillsAndSubagents(unittest.TestCase):
    def test_provision_toggle_spawn_run_stop_lifecycle(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            vp = Path(td)
            res = provision_agent_workspace(vp, ai_port=8089, kiwix_port=8080, okv_port=8765)
            self.assertTrue(res["ok"])
            self.assertEqual(res["souls_count"], len(AGENT_TEMPLATES))
            self.assertEqual(res["skills_count"], len(MODULAR_SKILLS))
            self.assertTrue((vp / "ai" / "agents" / "SOUL.md").exists())
            self.assertTrue((vp / "ai" / "agents" / "souls" / "home-automation.SOUL.md").exists())
            self.assertTrue((vp / "ai" / "agents" / "skills" / "home-automation" / "okv-home-assistant" / "SKILL.md").exists())
            self.assertTrue((vp / "ai" / "agents" / "mcp" / "okv_mcp_server.py").exists())
            self.assertTrue((vp / "ai" / "agents" / "mcp" / "mcp-config.json").exists())

            # Verify skill listing and dynamic toggle ON -> OFF -> ON persistence
            sk0 = list_modular_skills(vp, agent_id="coordinator")
            self.assertEqual(sk0["total"], len(MODULAR_SKILLS))
            by_id = {s["id"]: s for s in sk0["skills"]}
            self.assertTrue(by_id["okv-home-assistant"]["enabled"])
            self.assertFalse(by_id["okv-cad-electronics"]["enabled"])

            t_off = toggle_modular_skill(vp, "okv-home-assistant", False, agent_id="coordinator")
            self.assertTrue(t_off["ok"])
            self.assertNotIn("okv-home-assistant", t_off["enabled_skills"])

            t_on = toggle_modular_skill(vp, "okv-cad-electronics", True, agent_id="coordinator")
            self.assertTrue(t_on["ok"])
            self.assertIn("okv-cad-electronics", t_on["enabled_skills"])

            # Verify unknown skill returns clean error
            bad = toggle_modular_skill(vp, "nonexistent-skill", True, agent_id="coordinator")
            self.assertFalse(bad["ok"])

            # Spawn specialized sub-agent
            sp = spawn_specialized_agent(
                vp,
                template="home-automation",
                name="HA Solar Specialist",
                task="Draft offline Zigbee2MQTT & LiFePO4 inverter dashboard",
            )
            self.assertTrue(sp["ok"])
            aid = sp["agent_id"]
            self.assertIn("okv-home-assistant", sp["enabled_skills"])
            self.assertTrue(Path(sp["subagent_path"]).exists())

            # Toggle skill specifically on the spawned sub-agent without affecting coordinator
            stog = toggle_modular_skill(vp, "okv-gis-mapping", True, agent_id=aid)
            self.assertTrue(stog["ok"])
            sub_skills = list_modular_skills(vp, agent_id=aid)
            self.assertTrue({s["id"]: s["enabled"] for s in sub_skills["skills"]}["okv-gis-mapping"])

            # Run sub-agent (tools-only offline fallback)
            run = run_specialized_agent(vp, aid, "List Home Assistant OS image options", ai_harness=None)
            self.assertTrue(run["ok"])
            self.assertEqual(run["agent_id"], aid)
            self.assertIn("okv-home-assistant", run["enabled_skills"])

            # List & stop sub-agent; verify coordinator cannot be stopped
            subs = list_subagents(vp)
            self.assertEqual(subs["active_subagents"], 1)
            self.assertFalse(stop_subagent(vp, "coordinator")["ok"])
            stopped = stop_subagent(vp, aid)
            self.assertTrue(stopped["ok"])
            self.assertEqual(stopped["status"], "stopped")
            self.assertEqual(list_subagents(vp)["active_subagents"], 0)

    def test_hermes_setup_wires_souls_and_mcp_server(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            vp = Path(td)
            out = setup_hermes_agent(vp, ai_port=8089, kiwix_port=8080)
            self.assertTrue(out["ok"])
            cfg = (vp / "ai" / "hermes" / "config.yaml").read_text(encoding="utf-8")
            self.assertIn("mcp_servers:", cfg)
            self.assertIn("offline-knowledge-vault:", cfg)
            self.assertIn("SOUL.md", cfg)
            self.assertTrue((vp / "ai" / "agents" / "mcp" / "okv_mcp_server.py").exists())


class TestMCPJsonRpcServer(unittest.TestCase):
    def test_mcp_protocol_tools_resources_prompts(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            vp = Path(td)
            provision_agent_workspace(vp)
            srv = OKVMCPServer(vault_dir=vp, root=ROOT)

            # Initialize + notification
            r_init = srv.handle_message({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}})
            self.assertIsNotNone(r_init)
            self.assertEqual(r_init["result"]["protocolVersion"], "2024-11-05")
            self.assertIsNone(srv.handle_message({"jsonrpc": "2.0", "method": "notifications/initialized"}))

            # Ping & tools/list
            self.assertEqual(srv.handle_message({"jsonrpc": "2.0", "id": 2, "method": "ping"})["result"], {})
            r_tools = srv.handle_message({"jsonrpc": "2.0", "id": 3, "method": "tools/list"})
            tool_names = {t["name"] for t in r_tools["result"]["tools"]}
            for required in (
                "search_vault",
                "search_offline_images",
                "select_image_gen_model",
                "search_field_manuals",
                "list_agent_skills",
                "toggle_skill",
                "spawn_subagent",
                "run_subagent",
                "list_subagents",
                "stop_subagent",
            ):
                self.assertIn(required, tool_names)

            # tools/call -> toggle_skill & spawn_subagent
            r_tog = srv.handle_message({
                "jsonrpc": "2.0",
                "id": 4,
                "method": "tools/call",
                "params": {"name": "toggle_skill", "arguments": {"skill_id": "okv-media-studio", "enabled": True}},
            })
            self.assertFalse(r_tog["result"]["isError"])
            payload = json.loads(r_tog["result"]["content"][0]["text"])
            self.assertTrue(payload["ok"])
            self.assertIn("okv-media-studio", payload["enabled_skills"])

            r_sp = srv.handle_message({
                "jsonrpc": "2.0",
                "id": 5,
                "method": "tools/call",
                "params": {"name": "spawn_subagent", "arguments": {"template": "sysadmin-linux", "name": "Rescue Ops"}},
            })
            self.assertFalse(r_sp["result"]["isError"])
            sp_data = json.loads(r_sp["result"]["content"][0]["text"])
            self.assertTrue(sp_data["ok"])
            self.assertEqual(sp_data["template"], "sysadmin-linux")

            # resources/list & resources/read
            r_res = srv.handle_message({"jsonrpc": "2.0", "id": 6, "method": "resources/list"})
            uris = {x["uri"] for x in r_res["result"]["resources"]}
            self.assertIn("okv://soul/home-automation", uris)
            self.assertIn("okv://skill/okv-home-assistant", uris)

            r_read = srv.handle_message({
                "jsonrpc": "2.0",
                "id": 7,
                "method": "resources/read",
                "params": {"uri": "okv://soul/home-automation"},
            })
            self.assertIn("Home Assistant", r_read["result"]["contents"][0]["text"])

            # prompts/list & prompts/get
            r_pl = srv.handle_message({"jsonrpc": "2.0", "id": 8, "method": "prompts/list"})
            self.assertEqual(len(r_pl["result"]["prompts"]), len(AGENT_TEMPLATES))
            r_pg = srv.handle_message({
                "jsonrpc": "2.0",
                "id": 9,
                "method": "prompts/get",
                "params": {"name": "agent-sysadmin-linux", "arguments": {"task": "Create Ventoy USB"}},
            })
            txt = r_pg["result"]["messages"][0]["content"]["text"]
            self.assertIn("Linux Rescue", txt)
            self.assertIn("Create Ventoy USB", txt)

            # Unknown method
            r_unk = srv.handle_message({"jsonrpc": "2.0", "id": 10, "method": "no/such/method"})
            self.assertEqual(r_unk["error"]["code"], -32601)


class TestSoftwareLinuxHomeAssistantCatalog(unittest.TestCase):
    def test_catalog_valid_and_all_skill_packages_present(self) -> None:
        entries = load_catalog(ROOT / "catalog.yaml")
        self.assertEqual(validate_catalog(entries), [])
        by_id = {e["id"]: e for e in entries}

        # Every linked package in MODULAR_SKILLS must exist in catalog.yaml
        for sk in MODULAR_SKILLS:
            for sid in sk.get("software_ids", []):
                self.assertIn(sid, by_id, f"Skill {sk['id']} references unknown catalog id '{sid}'")

        # Key Home Assistant, Ubuntu 26.04 LTS, Lightweight Linux & FOSS packages
        for must_have in (
            "haos-generic-x86-64",
            "haos-rpi5-64",
            "haos-rpi4-64",
            "haos-ova-qcow2",
            "home-assistant-core",
            "home-assistant-android-minimal",
            "ubuntu-2604-desktop-iso",
            "ubuntu-2604-server-iso",
            "xubuntu-2604-iso",
            "lubuntu-2604-iso",
            "linuxmint-xfce-iso",
            "debian-live-xfce-iso",
            "void-linux-xfce-iso",
            "alpine-extended-iso",
            "tinycore-coreplus-iso",
            "archlinux-iso",
            "tails-iso",
            "systemrescue-iso",
            "mxlinux-xfce-iso",
            "antix-linux-iso",
            "libreoffice-windows",
            "calibre-windows",
            "vlc-windows",
            "ffmpeg-windows",
            "gimp-windows",
            "blender-windows",
            "freecad-windows",
            "kicad-windows",
            "qgis-windows",
            "keepassxc-windows",
            "veracrypt-windows",
            "syncthing-windows",
            "vscodium-windows",
            "7zip-windows",
            "rufus-windows",
            "orcaslicer-windows",
            "prusaslicer-windows",
            "3d-thingi10k-stl",
            "3d-thingi10k-renderings",
            "3d-bosl2-openscad",
            "3d-gridfinity-openscad",
            "3d-kicad-packages3d",
            "3d-freecad-library",
            "3d-nasa-resources",
            "3d-voron2-printer",
            "3d-polyhaven-cc0-models",
            "3d-objaverse-subset",
        ):
            self.assertIn(must_have, by_id)
            self.assertEqual(by_id[must_have]["category"], "software")

        # Strict kit capacity budgets (10% filesystem headroom)
        for cap in TIERS:
            if cap < 64:
                continue
            tot = sum(float(e.get("size_gb") or 0) for e in entries if cap in (e.get("tiers") or []))
            self.assertLessEqual(tot * 1.10, cap, f"Kit {cap} exceeded budget: {tot:.2f} * 1.10 > {cap}")


class TestAgentsHttpEndpoints(unittest.TestCase):
    def test_http_agent_endpoints(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            vp = Path(td)
            srv, _state, port = create_server(root=ROOT, vault_dir=vp, host="127.0.0.1", port=0, start_watcher=False)
            t = threading.Thread(target=srv.serve_forever, daemon=True)
            t.start()
            base = f"http://127.0.0.1:{port}"
            try:
                def get_j(path: str) -> dict:
                    with urllib.request.urlopen(base + path, timeout=10) as r:
                        return json.loads(r.read().decode("utf-8"))

                def post_j(path: str, data: dict) -> dict:
                    req = urllib.request.Request(
                        base + path,
                        data=json.dumps(data).encode("utf-8"),
                        headers={"Content-Type": "application/json"},
                        method="POST",
                    )
                    with urllib.request.urlopen(req, timeout=10) as r:
                        return json.loads(r.read().decode("utf-8"))

                p = post_j("/api/agents/provision", {})
                self.assertTrue(p["ok"])
                st = get_j("/api/agents/status")
                self.assertTrue(st["provisioned"])
                self.assertEqual(len(st["templates"]), len(AGENT_TEMPLATES))

                soul = get_j("/api/agents/soul/home-automation")
                self.assertIn("Home Assistant", soul["soul_md"])

                tog = post_j("/api/agents/skills/toggle", {"skill_id": "okv-security-privacy", "enabled": True})
                self.assertTrue(tog["ok"])
                self.assertIn("okv-security-privacy", tog["enabled_skills"])

                sp = post_j("/api/agents/spawn", {"template": "field-ops", "name": "Comms Specialist"})
                self.assertTrue(sp["ok"])
                aid = sp["agent_id"]

                subs = get_j("/api/agents/subagents")
                self.assertEqual(subs["active_subagents"], 1)

                stopped = post_j("/api/agents/stop", {"agent_id": aid})
                self.assertTrue(stopped["ok"])
                self.assertEqual(get_j("/api/agents/subagents")["active_subagents"], 0)
            finally:
                srv.shutdown()
                srv.server_close()


if __name__ == "__main__":
    unittest.main()
