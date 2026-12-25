"""Comprehensive security, RBAC, pairing, proxy, QR, adaptive wizard, CLI, MCP & GitHub Pages
tests for Offline LAN Sharing (`okv/qr.py`, `okv/lan_auth.py`, `okv/lan_setup.py`, `okv/lan_http.py`)."""
from __future__ import annotations

import http.server
import json
import socketserver
import subprocess
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from okv.agent_registry import SKILL_MAP  # noqa: E402
from okv.ai_harness import openai_tool_schemas  # noqa: E402
from okv.hermes import setup_hermes_agent  # noqa: E402
from okv.lan_auth import (  # noqa: E402
    AIConcurrencyLimiter,
    LANAccessStore,
    evaluate_request_policy,
    hash_password,
    is_agent_allowed_for_principal,
    is_entry_allowed_for_principal,
    is_model_allowed_for_principal,
    verify_password,
)
from okv.lan_setup import (  # noqa: E402
    build_lan_config,
    generate_caddyfile,
    generate_firewall_scripts,
    generate_join_card_assets,
    generate_lan_launchers,
    get_adaptive_lan_questions,
    save_lan_config,
)
from okv.qr import encode_qr_matrix, qr_ascii, qr_png_bytes, qr_svg  # noqa: E402
from okv.server import create_server  # noqa: E402
from okv.site_builder import build_static_site  # noqa: E402


def _http_req(url: str, *, method: str = "GET", data: dict | None = None, headers: dict | None = None):
    hdrs = dict(headers or {})
    body = None
    if data is not None:
        body = json.dumps(data).encode("utf-8")
        hdrs.setdefault("Content-Type", "application/json")
    req = urllib.request.Request(url, data=body, headers=hdrs, method=method)
    try:
        with urllib.request.urlopen(req, timeout=8) as r:
            return r.status, dict(r.headers), r.read()
    except urllib.error.HTTPError as ex:
        return ex.code, dict(ex.headers), ex.read()


class TestOfflineLANSharingAndRBAC(unittest.TestCase):
    def test_qr_encoder_matrix_svg_png_and_ascii(self) -> None:
        url = "https://192.168.1.42:8443/#network?pair=AbCdEf123456"
        mat = encode_qr_matrix(url, ecc="M")
        n = len(mat)
        self.assertGreaterEqual(n, 29)
        # Verify top-left finder outer border + dark center
        self.assertTrue(all(mat[0][c] for c in range(7)))
        self.assertTrue(mat[3][3])
        self.assertFalse(mat[1][1])
        # Verify SVG, ASCII, and PNG signatures
        svg = qr_svg(url)
        self.assertTrue(svg.startswith("<svg ") and "</svg>" in svg)
        asc = qr_ascii(url)
        self.assertIn("█", asc)
        png = qr_png_bytes(url)
        self.assertTrue(png.startswith(b"\x89PNG\r\n\x1a\n"))

    def test_scrypt_users_groups_pairing_pending_revocation_and_encrypted_backup(self) -> None:
        digest = hash_password("vault-secret-42")
        self.assertTrue(verify_password("vault-secret-42", digest))
        self.assertFalse(verify_password("wrong-pass", digest))

        with tempfile.TemporaryDirectory() as td:
            vp = Path(td)
            store = LANAccessStore(vp)
            self.assertFalse(store.has_admin())
            admin = store.create_user("alice", "AdminPass99", groups=["admins"])
            self.assertTrue(store.has_admin())
            self.assertTrue(admin["recovery_code"].startswith("OKV-"))

            # Kids safe filtering
            kid = store.create_user("timmy", "1234", groups=["kids"])
            kid_auth = store.authenticate_user("timmy", "1234", client_ip="192.168.1.20")
            self.assertTrue(kid_auth["ok"])
            kid_p = kid_auth["principal"]
            self.assertFalse(is_entry_allowed_for_principal({"category": "survival", "name": "Tactical combat"}, kid_p))
            self.assertTrue(is_entry_allowed_for_principal({"category": "education", "name": "Vikidia Encyclopedia"}, kid_p))
            self.assertFalse(is_model_allowed_for_principal("Qwen3-Abliterated-Uncensored.gguf", kid_p))
            self.assertTrue(is_model_allowed_for_principal("gemma-4-E4B-it-Q4_K_M.gguf", kid_p))
            self.assertFalse(is_agent_allowed_for_principal("security-crypto", kid_p))
            self.assertTrue(is_agent_allowed_for_principal("science-researcher", kid_p))

            # Single-use invite -> Pending Approval queue (default)
            inv_pend = store.create_invite(label="Kitchen iPad", group_id="adults", auto_approve=False)
            pr = store.pair_device(code_or_pin=inv_pend["pin"], device_name="Kitchen iPad", client_ip="192.168.1.25")
            self.assertTrue(pr["ok"])
            self.assertEqual(pr["status"], "pending_approval")
            self.assertIsNone(pr["device_token"])
            # Single-use consumed
            pr_dup = store.pair_device(code_or_pin=inv_pend["pin"], device_name="Rogue Phone", client_ip="192.168.1.99")
            self.assertFalse(pr_dup["ok"])

            # Admin approves + rotates token -> Bearer works, then revoke kills instantly
            approved = store.set_device_status(pr["device_id"], "active", rotate_token=True)
            dev_tok = approved["new_device_token"]
            self.assertIsNotNone(store.resolve_bearer(dev_tok, client_ip="192.168.1.25"))
            store.set_device_status(pr["device_id"], "revoked")
            self.assertIsNone(store.resolve_bearer(dev_tok, client_ip="192.168.1.25"))

            # Encrypted backup round-trip
            env = store.export_encrypted_backup("strong-backup-key")
            with self.assertRaises(ValueError):
                store.import_encrypted_backup(env, "wrong-key")
            with tempfile.TemporaryDirectory() as td2:
                store2 = LANAccessStore(Path(td2))
                imp = store2.import_encrypted_backup(env, "strong-backup-key")
                self.assertEqual(imp["users"], 2)
                self.assertTrue(store2.authenticate_user("alice", "AdminPass99")["ok"])
            self.assertTrue(kid["id"])

    def test_adaptive_wizard_caddyfile_firewall_and_join_cards(self) -> None:
        q_default = get_adaptive_lan_questions({}, host_info={"ram_gb": 16.0})
        self.assertEqual(len(q_default["steps"]), 8)

        # Picking pc_hotspot + plain_http_only + voice + kids + guests adapts follow-ups & warnings!
        q_custom = get_adaptive_lan_questions(
            {
                "topology": "pc_hotspot",
                "access_mode": "manual_only",
                "enabled_groups": ["admins", "kids", "guests"],
                "tls_mode": "plain_http_only",
                "shared_services": ["kiwix_proxy", "voice_stt_tts"],
                "compute_profile": "power_server",
            },
            host_info={"ram_gb": 12.0},
        )
        self.assertGreaterEqual(len(q_custom["warnings"]), 2)  # plain HTTP mic warning + low RAM concurrency warning
        step3 = [s for s in q_custom["steps"] if s["id"] == "enabled_groups"][0]
        self.assertEqual({f["id"] for f in step3["follow_ups"]}, {"kids_quiet_hours", "guest_pass_ttl_hours"})
        step4 = [s for s in q_custom["steps"] if s["id"] == "onboarding_mode"][0]
        self.assertEqual(step4["options"][0]["value"], "admin_issued_only")

        cfg = build_lan_config({"tls_mode": "caddy_8443", "access_mode": "strict_plus_kiosk"})
        self.assertTrue(cfg["kiosk_mode"])
        self.assertTrue(cfg["host_only_destructive"])
        self.assertIn("tls internal", generate_caddyfile(cfg, lan_ip="192.168.1.42"))
        fw = generate_firewall_scripts(cfg)
        self.assertIn("New-NetFirewallRule", fw["windows_ps1"])
        self.assertIn("192.168.0.0/16", fw["linux_ufw_sh"])

        with tempfile.TemporaryDirectory() as td:
            vp = Path(td)
            files = generate_lan_launchers(vp, cfg)
            for p in files.values():
                self.assertTrue(Path(p).is_file())
            card = generate_join_card_assets(vp, cfg, lan_ip="192.168.1.42")
            self.assertTrue(Path(card["svg_path"]).is_file())
            self.assertTrue(Path(card["png_path"]).read_bytes().startswith(b"\x89PNG"))
            self.assertTrue(Path(card["pdf_path"]).read_bytes().startswith(b"%PDF-1.4"))

    def test_lan_http_rbac_kiosk_kiwix_proxy_mcp_csrf_and_ai_queue(self) -> None:
        # Spin up a tiny loopback mock kiwix-serve
        class _KiwixMock(http.server.BaseHTTPRequestHandler):
            def log_message(self, fmt, *args): return
            def do_GET(self):
                body = b'<html><body><a href="/wikipedia_en">Wiki</a></body></html>'
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        kw = socketserver.TCPServer(("127.0.0.1", 0), _KiwixMock)
        kw_port = kw.server_address[1]
        threading.Thread(target=kw.serve_forever, daemon=True).start()

        with tempfile.TemporaryDirectory() as td:
            vp = Path(td)
            store = LANAccessStore(vp)
            store.create_user("boss", "BossPass123", groups=["admins"])
            inv_auto = store.create_invite(label="Field Laptop", group_id="field_medic", auto_approve=True)
            pair_res = store.pair_device(code_or_pin=inv_auto["code"], device_name="Field Laptop", client_ip="192.168.1.55")
            dev_tok = pair_res["device_token"]

            inv_kid = store.create_invite(label="Kid Tablet", group_id="kids", auto_approve=True)
            kid_tok = store.pair_device(code_or_pin=inv_kid["code"], device_name="Kid Tablet", client_ip="192.168.1.56")["device_token"]

            srv, state, port = create_server(root=ROOT, vault_dir=vp, host="127.0.0.1", port=0, lan=False, start_watcher=False)
            state.lan = True  # Enforce strict LAN mode!
            state.kiwix.port = kw_port
            th = threading.Thread(target=srv.serve_forever, daemon=True)
            th.start()
            try:
                base = f"http://127.0.0.1:{port}"
                # Simulate remote LAN caller via X-Forwarded-For from Caddy loopback
                lan_hdr = {"X-Forwarded-For": "192.168.1.55"}

                # 1. Unauthenticated LAN caller hits / -> login HTML; hits /api/search -> 401
                st_root, _, body_root = _http_req(f"{base}/", headers=lan_hdr)
                self.assertEqual(st_root, 200)
                self.assertIn(b"Sign In", body_root)
                st_s, _, _ = _http_req(f"{base}/api/search?q=medicine", headers=lan_hdr)
                self.assertEqual(st_s, 401)
                # Physical host console (127.0.0.1, no X-Forwarded-For) stays reachable for owner setup/lockdown
                st_host, _, _ = _http_req(f"{base}/api/lan/status")
                self.assertEqual(st_host, 200)
                st_q, _, b_q = _http_req(f"{base}/api/lan/setup/questions", method="POST", data={"topology": "pc_hotspot", "enabled_groups": ["admins", "kids"]})
                self.assertEqual(st_q, 200)
                self.assertEqual(len(json.loads(b_q)["steps"]), 8)

                # 2. Field medic Bearer token -> allowed search, Kiwix proxy rewritten, MCP read_tools allowed, SQL & admin blocked!
                med_hdr = {**lan_hdr, "Authorization": f"Bearer {dev_tok}"}
                st_ok, _, _ = _http_req(f"{base}/api/search?q=medicine", headers=med_hdr)
                self.assertEqual(st_ok, 200)
                st_kw, _, b_kw = _http_req(f"{base}/kiwix/", headers=med_hdr)
                self.assertEqual(st_kw, 200)
                self.assertIn(b'href="/kiwix/wikipedia_en"', b_kw)
                st_sql, _, _ = _http_req(f"{base}/api/ai/tool", method="POST", data={"name": "query_vault_sql", "arguments": {"sql": "SELECT 1"}}, headers=med_hdr)
                self.assertEqual(st_sql, 403)
                st_adm, _, _ = _http_req(f"{base}/api/lan/users", headers=med_hdr)
                self.assertEqual(st_adm, 403)
                st_mcp, _, b_mcp = _http_req(f"{base}/api/mcp", method="POST", data={"jsonrpc": "2.0", "id": 1, "method": "tools/list"}, headers=med_hdr)
                self.assertEqual(st_mcp, 200)
                t_names = [t["name"] for t in json.loads(b_mcp)["result"]["tools"]]
                self.assertIn("search_vault", t_names)
                self.assertNotIn("query_vault_sql", t_names)

                # 3. Kid token blocked from MCP & exports
                kid_hdr = {**lan_hdr, "Authorization": f"Bearer {kid_tok}"}
                st_kmcp, _, _ = _http_req(f"{base}/api/mcp", method="POST", data={"jsonrpc": "2.0", "id": 1, "method": "tools/list"}, headers=kid_hdr)
                self.assertEqual(st_kmcp, 403)
                st_kexp, _, _ = _http_req(f"{base}/api/export?format=pdf", headers=kid_hdr)
                self.assertEqual(st_kexp, 403)

                # 4. Cookie login enforces CSRF & remote Admin still blocked from Host-Console destructive route!
                st_lg, lg_hdrs, lg_body = _http_req(f"{base}/api/auth/login", method="POST", data={"username": "boss", "password": "BossPass123"}, headers=lan_hdr)
                self.assertEqual(st_lg, 200)
                csrf = json.loads(lg_body)["csrf_token"]
                cookie_pair = (lg_hdrs.get("Set-Cookie") or "").split(";", 1)[0]
                st_nocsrf, _, _ = _http_req(f"{base}/api/lan/invites", method="POST", data={"label": "x"}, headers={**lan_hdr, "Cookie": cookie_pair})
                self.assertEqual(st_nocsrf, 403)
                st_withcsrf, _, _ = _http_req(f"{base}/api/lan/invites", method="POST", data={"label": "x"}, headers={**lan_hdr, "Cookie": cookie_pair, "X-OKV-CSRF": csrf})
                self.assertEqual(st_withcsrf, 200)
                st_dest, _, _ = _http_req(f"{base}/api/lan/lockdown", method="POST", data={}, headers={**lan_hdr, "Cookie": cookie_pair, "X-OKV-CSRF": csrf})
                self.assertEqual(st_dest, 403)

                # 5. Optional read-only kiosk toggle allows search & Kiwix, blocks AI/voice/admin
                save_lan_config(vp, {"kiosk_mode": True, "share_kiwix": True})
                st_ks, _, _ = _http_req(f"{base}/api/search?q=water", headers=lan_hdr)
                self.assertEqual(st_ks, 200)
                st_kai, _, _ = _http_req(f"{base}/api/ai/chat", method="POST", data={"prompt": "hi"}, headers=lan_hdr)
                self.assertEqual(st_kai, 403)
                st_kvoice, _, _ = _http_req(f"{base}/api/voice/status", headers=lan_hdr)
                self.assertEqual(st_kvoice, 403)
            finally:
                srv.shutdown()
                srv.server_close()
                kw.shutdown()
                kw.server_close()

        # Verify AI Concurrency Limiter respects max_concurrent=1 & zero-slot disabled
        lim = AIConcurrencyLimiter(max_concurrent=1, max_queue=1)
        with lim.slot(timeout=1.0) as got1:
            self.assertTrue(got1)
            with lim.slot(timeout=0.15) as got2:
                self.assertFalse(got2)
        lim.configure(0, 0)
        with lim.slot(timeout=0.1) as got0:
            self.assertFalse(got0)

    def test_cli_pages_site_skills_hermes_and_mcp_tools(self) -> None:
        # CLI smoke
        with tempfile.TemporaryDirectory() as td:
            p = subprocess.run([sys.executable, str(ROOT / "scripts" / "okv.py"), "network", "status", "--vault", td, "--json"], capture_output=True, text=True, check=True)
            d = json.loads(p.stdout)
            self.assertEqual(d["counts"]["groups"], 6)
            self.assertEqual(d["counts"]["profiles"], 6)

            # Static GitHub Pages build outputs network.json + docs/lan-sharing.md
            out = Path(td) / "site"
            build_static_site(out_dir=out, catalog_file=ROOT / "catalog.yaml")
            nj = json.loads((out / "data" / "network.json").read_text(encoding="utf-8"))
            self.assertEqual(len(nj["questions"]), 8)
            self.assertTrue((out / "docs" / "lan-sharing.md").is_file())

            # Agent tools, skills & Hermes wiring
            tool_names = {t["function"]["name"] for t in openai_tool_schemas(allow_sql=True)}
            self.assertIn("get_lan_status", tool_names)
            self.assertIn("list_lan_devices", tool_names)
            self.assertIn("okv-lan-admin", SKILL_MAP)
            hst = setup_hermes_agent(Path(td))
            self.assertIn("okv-lan-admin", hst["skills"])


if __name__ == "__main__":
    unittest.main()
