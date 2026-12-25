"""HTTP Middleware, Auth/Login Page, Kiwix Auth Proxy, Queued OpenAI Proxy,
Scoped MCP-over-HTTP Bridge (`/api/mcp`), and `/api/lan/*` Route Handlers.

Keeps `okv/server.py` lean while enforcing deny-by-default RBAC in `--lan` mode
and keeping `kiwix-serve` & `llama-server` isolated on `127.0.0.1`.
"""
from __future__ import annotations

import hmac
import http.cookies
import json
import os
import re
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

from . import __version__
from .lan_auth import (
    CSRF_HEADER_NAME,
    SESSION_COOKIE_NAME,
    evaluate_request_policy,
    host_console_principal,
    is_loopback_ip,
    is_model_allowed_for_principal,
    kiosk_guest_principal,
)
from .lan_setup import (
    LAN_CONFIG_REL,
    build_lan_config,
    discover_local_interfaces,
    generate_caddyfile,
    generate_firewall_scripts,
    generate_join_card_assets,
    generate_lan_launchers,
    get_adaptive_lan_questions,
    load_lan_config,
    primary_lan_ip,
    save_lan_config,
)
from .mcp_server import OKVMCPServer
from .onboarding import inspect_host_system
from .qr import qr_svg

# MCP read-only tools safe for `read_tools` scope
_MCP_READ_TOOLS = frozenset({
    "search_vault",
    "search_field_manuals",
    "search_offline_images",
    "search_vectors_multimodal",
    "search_audio_library",
    "search_bulk_knowledge",
    "search_resilience_guides",
    "search_top_torrents",
    "plan_torrent_budget",
    "get_entry_details",
    "get_vault_gaps",
    "get_voice_stack",
    "get_lan_status",
})

_MUTATING_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})


def _parse_cookies(raw: str | None) -> dict[str, str]:
    out: dict[str, str] = {}
    if not raw:
        return out
    try:
        c = http.cookies.SimpleCookie()
        c.load(raw)
        for k, v in c.items():
            out[k] = v.value
    except Exception:
        for part in raw.split(";"):
            if "=" in part:
                k, v = part.split("=", 1)
                out[k.strip()] = v.strip()
    return out


def _client_ip(handler: Any) -> str:
    # Only trust X-Forwarded-For when arriving from local Caddy reverse proxy on loopback
    remote = str(handler.client_address[0] if getattr(handler, "client_address", None) else "")
    xff = handler.headers.get("X-Forwarded-For")
    if xff and is_loopback_ip(remote):
        first = xff.split(",")[0].strip()
        if first:
            return first
    return remote


def _is_effective_loopback(handler: Any) -> bool:
    remote = str(handler.client_address[0] if getattr(handler, "client_address", None) else "")
    if not is_loopback_ip(remote):
        return False
    # Requests forwarded by Caddy from a LAN client carry X-Forwarded-For -> NOT loopback console!
    xff = handler.headers.get("X-Forwarded-For")
    if xff:
        first = xff.split(",")[0].strip()
        return is_loopback_ip(first)
    return True


def _is_https_req(handler: Any) -> bool:
    return str(handler.headers.get("X-Forwarded-Proto") or "").lower() == "https"


def _set_session_cookie_headers(handler: Any, session_token: str | None, *, clear: bool = False) -> None:
    if clear:
        val = f"{SESSION_COOKIE_NAME}=; Path=/; HttpOnly; SameSite=Lax; Max-Age=0"
    else:
        sec = "; Secure" if _is_https_req(handler) else ""
        val = f"{SESSION_COOKIE_NAME}={session_token}; Path=/; HttpOnly; SameSite=Lax; Max-Age=86400{sec}"
    handler.send_header("Set-Cookie", val)


def _send_json_with_cookie(handler: Any, obj: Any, status: int = 200, *, set_cookie: str | None = None, clear_cookie: bool = False) -> None:
    data = json.dumps(obj, ensure_ascii=False).encode("utf-8")
    handler.send_response(status)
    handler.send_header("Content-Type", "application/json; charset=utf-8")
    handler.send_header("Content-Length", str(len(data)))
    handler.send_header("Cache-Control", "no-store")
    handler.send_header("X-Content-Type-Options", "nosniff")
    if set_cookie:
        _set_session_cookie_headers(handler, set_cookie)
    elif clear_cookie:
        _set_session_cookie_headers(handler, None, clear=True)
    handler.end_headers()
    handler.wfile.write(data)


def ensure_lan_store(state: Any) -> Any:
    store = getattr(state, "lan_auth", None)
    vp = state.vault_dir or state.root
    if store is None or Path(store.vault_dir).resolve() != Path(vp).resolve():
        from .lan_auth import LANAccessStore

        store = LANAccessStore(vp)
        state.lan_auth = store
    return store


def get_active_lan_config(state: Any) -> dict[str, Any]:
    return load_lan_config(state.vault_dir or state.root)


def authorize_request(
    handler: Any,
    state: Any,
    method: str,
    path: str,
) -> tuple[bool, int, str, dict[str, Any] | None, bool, str]:
    """Authenticate caller, enforce CSRF on cookie mutations, and check RBAC policy."""
    cfg = get_active_lan_config(state)
    is_lb = _is_effective_loopback(handler)
    cip = _client_ip(handler)
    # Physical host console stays accessible unless `require_auth_localhost` is explicitly set.
    if is_lb and not bool(cfg.get("require_auth_localhost", False)):
        return True, 200, "host_console", host_console_principal(), True, cip

    store = ensure_lan_store(state)
    principal: dict[str, Any] | None = None

    # 1. Bearer token (`Authorization: Bearer okv_dev_...`)
    auth_hdr = str(handler.headers.get("Authorization") or "")
    if auth_hdr.lower().startswith("bearer "):
        tok = auth_hdr[7:].strip()
        principal = store.resolve_bearer(tok, client_ip=cip)

    # 2. Session cookie (`okv_session=...`)
    if principal is None:
        cookies = _parse_cookies(handler.headers.get("Cookie"))
        sess_tok = cookies.get(SESSION_COOKIE_NAME)
        if sess_tok:
            principal = store.resolve_session(sess_tok)

    allowed, status, reason = evaluate_request_policy(
        method,
        path,
        principal=principal,
        is_loopback=is_lb,
        lan_mode=bool(state.lan),
        lan_config=cfg,
    )

    if allowed and principal is None and bool(cfg.get("kiosk_mode", False)):
        principal = kiosk_guest_principal()

    # Enforce CSRF token check on cookie-authenticated state-changing requests (public login/pair excluded)
    if (
        allowed
        and method.upper() in _MUTATING_METHODS
        and principal is not None
        and principal.get("auth_via") == "cookie"
        and path not in ("/api/auth/login", "/api/auth/logout", "/api/lan/pair")
    ):
        csrf_sent = str(handler.headers.get(CSRF_HEADER_NAME) or "")
        csrf_exp = str(principal.get("csrf_token") or "")
        if not csrf_sent or not csrf_exp or not hmac.compare_digest(csrf_sent, csrf_exp):
            store.record_audit("csrf_blocked", actor_user=str(principal.get("username") or ""), client_ip=cip, method=method, path=path, outcome="denied")
            return False, 403, "Missing or invalid X-OKV-CSRF token", principal, is_lb, cip

    if not allowed and path.startswith("/api/"):
        store.record_audit(
            "access_denied",
            actor_user=str((principal or {}).get("username") or ""),
            client_ip=cip,
            method=method,
            path=path,
            outcome="denied",
            detail=reason,
        )

    return allowed, status, reason, principal, is_lb, cip


def sanitize_bootstrap_for_principal(payload: dict[str, Any], principal: dict[str, Any] | None, *, lan_mode: bool) -> dict[str, Any]:
    """Strip sensitive host filesystem paths & admin config for non-admin LAN callers."""
    if not principal or principal.get("kind") == "host_console":
        return {**payload, "principal": principal, "lan_mode": lan_mode}
    prof = principal.get("profile") or {}
    if prof.get("allow_admin"):
        return {**payload, "principal": principal, "lan_mode": lan_mode}
    clean = dict(payload)
    clean.pop("root", None)
    clean.pop("active_vault", None)
    clean.pop("connected_vaults", None)
    clean.pop("alerts", None)
    clean.pop("active_transfers", None)
    clean["config"] = {}
    clean["principal"] = {
        "kind": principal.get("kind"),
        "username": principal.get("username"),
        "display_name": principal.get("display_name"),
        "groups": principal.get("groups"),
        "csrf_token": principal.get("csrf_token"),
        "profile": prof,
    }
    clean["lan_mode"] = lan_mode
    return clean


def render_lan_login_html(info: dict[str, Any]) -> bytes:
    """Zero-CDN, dark-mode responsive Login & QR/PIN Device Pairing page for LAN clients."""
    kiosk_btn = (
        '<a href="/?kiosk=1" class="btn-ghost" style="display:block;text-align:center;margin-top:10px;">Continue as Read-Only Kiosk Guest →</a>'
        if info.get("kiosk_enabled") else ""
    )
    setup_note = (
        '<p class="warn">No Admin account created yet — finish setup on the host computer (<code>127.0.0.1</code>) or run <code>okv network setup</code>.</p>'
        if not info.get("has_admin") else ""
    )
    html = f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Sign In — Offline Knowledge Vault</title>
<style>
  :root {{ --bg:#0b1120; --card:#111b30; --bd:#263452; --fg:#f1f5f9; --dim:#94a3b8; --acc:#38bdf8; --ok:#34d399; --err:#fb7185; }}
  * {{ box-sizing:border-box; }}
  body {{ margin:0; font-family:system-ui,-apple-system,Segoe UI,Roboto,sans-serif; background:var(--bg); color:var(--fg); min-height:100vh; display:flex; align-items:center; justify-content:center; padding:18px; }}
  .card {{ width:100%; max-width:430px; background:var(--card); border:1px solid var(--bd); border-radius:14px; padding:26px; box-shadow:0 20px 60px rgba(0,0,0,.45); }}
  h1 {{ margin:0 0 6px; font-size:20px; }} p.sub {{ margin:0 0 18px; font-size:13px; color:var(--dim); }}
  .tabs {{ display:grid; grid-template-columns:1fr 1fr; gap:8px; margin-bottom:16px; }}
  .tab {{ padding:9px; border-radius:8px; border:1px solid var(--bd); background:#0f172a; color:var(--dim); cursor:pointer; font-weight:600; }}
  .tab.active {{ background:rgba(56,189,248,.16); border-color:var(--acc); color:var(--fg); }}
  label {{ display:block; font-size:12px; color:var(--dim); margin:10px 0 4px; }}
  input {{ width:100%; padding:10px 12px; border-radius:8px; border:1px solid var(--bd); background:#0b1325; color:var(--fg); font-size:14px; }}
  button.primary {{ width:100%; margin-top:16px; padding:11px; border:none; border-radius:8px; background:var(--acc); color:#041220; font-weight:700; font-size:14px; cursor:pointer; }}
  .btn-ghost {{ padding:10px; border-radius:8px; border:1px solid var(--bd); color:var(--fg); text-decoration:none; font-size:13px; }}
  .msg {{ margin-top:12px; font-size:13px; min-height:18px; }}
  .warn {{ background:rgba(251,191,36,.12); border:1px solid rgba(251,191,36,.4); padding:10px; border-radius:8px; font-size:12.5px; color:#fde68a; }}
  code {{ background:#0b1325; padding:1px 5px; border-radius:4px; }}
</style>
</head>
<body>
<div class="card">
  <h1>Offline Knowledge Vault</h1>
  <p class="sub">Local Network Access · v{__version__} · Sign in or pair this device with a PIN/QR code.</p>
  {setup_note}
  <div class="tabs">
    <button id="tLogin" class="tab active" type="button">Account Login</button>
    <button id="tPair" class="tab" type="button">Pair New Device</button>
  </div>
  <form id="fLogin">
    <label>Username</label><input id="lu" autocomplete="username" required>
    <label>Password or PIN</label><input id="lp" type="password" autocomplete="current-password" required>
    <button class="primary" type="submit">Sign In</button>
  </form>
  <form id="fPair" style="display:none;">
    <label>6-Digit Pairing PIN or Invite Code</label><input id="pc" placeholder="e.g. 482910" required>
    <label>Friendly Device Name</label><input id="pn" placeholder="e.g. Kitchen iPad" required>
    <button class="primary" type="submit">Request Device Pairing</button>
  </form>
  <div id="msg" class="msg"></div>
  {kiosk_btn}
  <div style="margin-top:16px;font-size:11.5px;color:var(--dim);text-align:center;">
    Need phone microphone (Whisper STT)? <a href="/api/lan/root-ca" style="color:var(--acc);">Download Local Root CA</a>
  </div>
</div>
<script>
  const tL=document.getElementById('tLogin'), tP=document.getElementById('tPair');
  const fL=document.getElementById('fLogin'), fP=document.getElementById('fPair'), m=document.getElementById('msg');
  tL.onclick=()=>{{tL.classList.add('active');tP.classList.remove('active');fL.style.display='block';fP.style.display='none';m.textContent='';}};
  tP.onclick=()=>{{tP.classList.add('active');tL.classList.remove('active');fP.style.display='block';fL.style.display='none';m.textContent='';}};
  const q=new URLSearchParams(location.search); const hq=location.hash.includes('pair=')?location.hash.split('pair=')[1].split('&')[0]:'';
  if (q.get('pair')||hq) {{ tP.click(); document.getElementById('pc').value=decodeURIComponent(q.get('pair')||hq); }}
  fL.onsubmit=async(e)=>{{
    e.preventDefault(); m.style.color='#94a3b8'; m.textContent='Signing in…';
    const r=await fetch('/api/auth/login',{{method:'POST',headers:{{'Content-Type':'application/json'}},body:JSON.stringify({{username:document.getElementById('lu').value,password:document.getElementById('lp').value}})}});
    const d=await r.json();
    if(r.ok && d.ok){{ if(d.csrf_token) sessionStorage.setItem('okv_csrf',d.csrf_token); location.href='/'; }}
    else{{ m.style.color='#fb7185'; m.textContent=d.error||'Login failed'; }}
  }};
  fP.onsubmit=async(e)=>{{
    e.preventDefault(); m.style.color='#94a3b8'; m.textContent='Pairing device…';
    const r=await fetch('/api/lan/pair',{{method:'POST',headers:{{'Content-Type':'application/json'}},body:JSON.stringify({{code:document.getElementById('pc').value,device_name:document.getElementById('pn').value,device_type:/Mobi|Android|iPhone|iPad/i.test(navigator.userAgent)?'phone':'laptop'}})}});
    const d=await r.json();
    if(r.ok && d.ok){{
      if(d.status==='active'){{ if(d.csrf_token) sessionStorage.setItem('okv_csrf',d.csrf_token); m.style.color='#34d399'; m.textContent='Approved! Redirecting…'; setTimeout(()=>location.href='/',600); }}
      else{{ m.style.color='#fde68a'; m.textContent=d.message||'Pending Admin approval — ask the vault owner to approve this device.'; }}
    }} else {{ m.style.color='#fb7185'; m.textContent=d.error||'Pairing failed'; }}
  }};
</script>
</body></html>"""
    return html.encode("utf-8")


# ── Authenticated Reverse Proxy for Loopback `kiwix-serve` ───────────────────

def proxy_kiwix_request(handler: Any, state: Any, raw_path_with_query: str) -> None:
    sub = raw_path_with_query[len("/kiwix"):]
    if not sub:
        sub = "/"
    target = f"http://127.0.0.1:{state.kiwix.port}{sub}"
    try:
        req = urllib.request.Request(target, method="GET", headers={"User-Agent": f"OKV-Proxy/{__version__}"})
        with urllib.request.urlopen(req, timeout=20) as resp:
            ctype = str(resp.headers.get("Content-Type") or "application/octet-stream")
            data = resp.read()
            if "text/html" in ctype.lower():
                text = data.decode("utf-8", "replace")
                text = re.sub(r'(href|src|action)="/(?!kiwix/)', r'\1="/kiwix/', text)
                data = text.encode("utf-8")
            handler.send_response(resp.status)
            handler.send_header("Content-Type", ctype)
            handler.send_header("Content-Length", str(len(data)))
            handler.send_header("Cache-Control", "no-store")
            handler.send_header("X-Content-Type-Options", "nosniff")
            handler.end_headers()
            handler.wfile.write(data)
    except urllib.error.HTTPError as ex:
        err_body = ex.read() or str(ex).encode("utf-8")
        handler._send_bytes(err_body, ex.headers.get("Content-Type") or "text/plain; charset=utf-8", status=ex.code)
    except Exception as ex:
        handler._send_json({"error": f"Kiwix loopback server unavailable on 127.0.0.1:{state.kiwix.port}: {ex}"}, 502)


# ── Queued OpenAI-Compatible Proxy (`/v1/models`, `/v1/chat/completions`) ────

def handle_openai_proxy(handler: Any, state: Any, method: str, path: str, body: dict[str, Any], principal: dict[str, Any] | None) -> None:
    if method == "GET" and path == "/v1/models":
        st = state.ai.status()
        models = [m for m in (st.get("local_models") or []) if is_model_allowed_for_principal(m.get("name", ""), principal)]
        handler._send_json({
            "object": "list",
            "data": [{"id": m.get("name") or m.get("id"), "object": "model", "owned_by": "okv-local"} for m in models],
        })
        return
    if method == "POST" and path == "/v1/chat/completions":
        msgs = body.get("messages") or []
        prompt = ""
        for m in reversed(msgs):
            if isinstance(m, dict) and m.get("role") == "user":
                prompt = str(m.get("content") or "")
                break
        if not prompt:
            handler._send_json({"error": "No user message supplied"}, 400)
            return
        req_model = str(body.get("model") or "")
        if req_model and not is_model_allowed_for_principal(req_model, principal):
            handler._send_json({"error": "Requested model track is blocked for your access profile"}, 403)
            return
        store = ensure_lan_store(state)
        ok_q, q_err = store.check_and_consume_ai_quota(principal or host_console_principal())
        if not ok_q:
            handler._send_json({"error": q_err}, 429)
            return
        with state.ai_limiter.slot(timeout=45.0) as acquired:
            if not acquired:
                handler._send_json({"error": "Local AI queue is full or disabled for LAN right now. Try again shortly."}, 503)
                return
            prof = (principal or {}).get("profile") or {}
            max_tok = min(int(body.get("max_tokens") or 512), int(prof.get("ai_max_tokens") or 1024))
            reply = state.ai.chat(
                prompt,
                history=msgs[:-1] if len(msgs) > 1 else None,
                model=req_model or None,
                max_tokens=max_tok,
                db=state.db if state.db.exists() else None,
                catalog_file=state.catalog_file,
                status_file=state.status_file,
                metrics_file=state.metrics_file,
            )
            handler._send_json({
                "id": "chatcmpl-okv",
                "object": "chat.completion",
                "model": reply.get("model") or req_model or "okv-local",
                "choices": [{
                    "index": 0,
                    "message": {"role": "assistant", "content": reply.get("reply") or reply.get("answer") or ""},
                    "finish_reason": "stop",
                }],
            })
        return
    handler._send_json({"error": "Unsupported /v1 endpoint"}, 404)


# ── Scoped HTTP MCP Bridge (`/api/mcp`) ──────────────────────────────────────

def handle_mcp_http(handler: Any, state: Any, body: dict[str, Any], principal: dict[str, Any] | None) -> None:
    prof = (principal or {}).get("profile") or {}
    scope = str(prof.get("mcp_scope") or ("agent_tools" if not principal or principal.get("kind") == "host_console" else "none"))
    if scope == "none":
        handler._send_json({"error": "MCP scope disabled for your profile"}, 403)
        return
    mcp = OKVMCPServer(vault_dir=state.vault_dir, root=state.root)
    method = str(body.get("method") or "")
    if method == "tools/call":
        tname = str((body.get("params") or {}).get("name") or "")
        if scope == "read_tools" and tname not in _MCP_READ_TOOLS:
            handler._send_json({
                "jsonrpc": "2.0",
                "id": body.get("id"),
                "error": {"code": -32003, "message": f"Tool '{tname}' requires mcp_scope='agent_tools'"},
            }, 403)
            return
        if tname == "query_vault_sql" and str(prof.get("db_access") or "") != "readonly_sql":
            handler._send_json({
                "jsonrpc": "2.0",
                "id": body.get("id"),
                "error": {"code": -32003, "message": "SQL tool requires db_access='readonly_sql'"},
            }, 403)
            return
    resp = mcp.handle_message(body)
    if method == "tools/list" and isinstance(resp, dict) and scope == "read_tools":
        tools = ((resp.get("result") or {}).get("tools") or [])
        resp["result"]["tools"] = [t for t in tools if t.get("name") in _MCP_READ_TOOLS]
    handler._send_json(resp or {"ok": True})


# ── `/api/auth/*` and `/api/lan/*` GET & POST Handlers ───────────────────────

def handle_lan_get(
    handler: Any,
    state: Any,
    path: str,
    qs: dict[str, str],
    principal: dict[str, Any] | None,
    is_loopback: bool,
) -> bool:
    if path == "/login":
        store = ensure_lan_store(state)
        cfg = get_active_lan_config(state)
        handler._send_bytes(
            render_lan_login_html({"kiosk_enabled": bool(cfg.get("kiosk_mode")), "has_admin": store.has_admin()}),
            "text/html; charset=utf-8",
        )
        return True

    if path == "/api/auth/me":
        handler._send_json({
            "ok": True,
            "authenticated": principal is not None and principal.get("kind") != "kiosk",
            "lan_mode": bool(state.lan),
            "is_loopback": is_loopback,
            "principal": principal,
        })
        return True

    if path == "/api/lan/info":
        store = ensure_lan_store(state)
        cfg = get_active_lan_config(state)
        handler._send_json({
            "ok": True,
            "version": __version__,
            "lan_mode": bool(state.lan),
            "kiosk_enabled": bool(cfg.get("kiosk_mode")),
            "hostname": cfg.get("hostname", "okv.local"),
            "https_port": int(cfg.get("https_port", 8443)),
            "http_port": int(cfg.get("http_port", 8765)),
            "tls_mode": cfg.get("tls_mode", "caddy_8443"),
            "has_admin": store.has_admin(),
            "primary_ip": primary_lan_ip(),
        })
        return True

    if path == "/api/lan/root-ca":
        vp = Path(state.vault_dir or state.root)
        candidates = [
            vp / "lan" / "rootCA.crt",
            vp / "lan" / "rootCA.pem",
            Path.home() / ".local" / "share" / "caddy" / "pki" / "authorities" / "local" / "root.crt",
        ]
        if os.environ.get("APPDATA"):
            candidates.append(Path(os.environ["APPDATA"]) / "Caddy" / "pki" / "authorities" / "local" / "root.crt")
        for c in candidates:
            if c.is_file():
                handler._send_bytes(c.read_bytes(), "application/x-x509-ca-cert", filename="okv-local-root-ca.crt")
                return True
        handler._send_json({"error": "No local Root CA certificate found yet. Start Caddy with the generated Caddyfile or run mkcert."}, 404)
        return True

    if path == "/api/lan/status":
        store = ensure_lan_store(state)
        cfg = get_active_lan_config(state)
        ifaces = discover_local_interfaces()
        prim_ip = next((i["ip"] for i in ifaces if not i["ip"].startswith("169.254.")), ifaces[0]["ip"] if ifaces else None)
        devs = store.list_devices()
        users = store.list_users()
        pending = sum(1 for d in devs if d["status"] == "pending_approval")
        active = sum(1 for d in devs if d["status"] == "active")
        handler._send_json({
            "ok": True,
            "lan_mode": bool(state.lan),
            "is_loopback": is_loopback,
            "has_admin": store.has_admin(),
            "primary_ip": prim_ip,
            "interfaces": ifaces,
            "config": cfg,
            "counts": {
                "users": len(users),
                "groups": len(store.list_groups()),
                "profiles": len(store.list_profiles()),
                "devices_active": active,
                "devices_pending": pending,
                "devices_total": len(devs),
            },
            "ai_queue": state.ai_limiter.status(),
            "config_file": str((state.vault_dir or state.root) / LAN_CONFIG_REL),
        })
        return True

    if path == "/api/lan/setup/questions":
        cfg = get_active_lan_config(state)
        hi = inspect_host_system()
        handler._send_json(get_adaptive_lan_questions(cfg, host_info=hi, vault_dir=state.vault_dir))
        return True

    if path == "/api/lan/users":
        handler._send_json({"ok": True, "users": ensure_lan_store(state).list_users()})
        return True
    if path == "/api/lan/groups":
        handler._send_json({"ok": True, "groups": ensure_lan_store(state).list_groups()})
        return True
    if path == "/api/lan/profiles":
        handler._send_json({"ok": True, "profiles": ensure_lan_store(state).list_profiles()})
        return True
    if path == "/api/lan/devices":
        handler._send_json({"ok": True, "devices": ensure_lan_store(state).list_devices()})
        return True
    if path == "/api/lan/invites":
        handler._send_json({"ok": True, "invites": ensure_lan_store(state).list_invites()})
        return True
    if path == "/api/lan/audit":
        lim = int(qs.get("limit") or 100)
        handler._send_json({"ok": True, "events": ensure_lan_store(state).list_audit(limit=lim, event_filter=qs.get("q") or "")})
        return True
    if path == "/api/lan/firewall":
        handler._send_json({"ok": True, **generate_firewall_scripts(get_active_lan_config(state))})
        return True
    if path == "/api/lan/caddyfile":
        cfg = get_active_lan_config(state)
        handler._send_json({"ok": True, "caddyfile": generate_caddyfile(cfg)})
        return True
    if path == "/api/lan/join-card":
        fmt = (qs.get("format") or "json").lower()
        cfg = get_active_lan_config(state)
        res = generate_join_card_assets(Path(state.vault_dir or state.root), cfg)
        if fmt == "svg":
            handler._send_bytes(Path(res["svg_path"]).read_bytes(), "image/svg+xml", filename="okv-join-card.svg")
        elif fmt == "png":
            handler._send_bytes(Path(res["png_path"]).read_bytes(), "image/png", filename="okv-join-card-qr.png")
        elif fmt == "pdf":
            handler._send_bytes(Path(res["pdf_path"]).read_bytes(), "application/pdf", filename="okv-join-card.pdf")
        else:
            handler._send_json({"ok": True, **res})
        return True

    return False


def handle_lan_post(
    handler: Any,
    state: Any,
    path: str,
    body: dict[str, Any],
    principal: dict[str, Any] | None,
    is_loopback: bool,
    client_ip: str,
) -> bool:
    store = ensure_lan_store(state)
    actor = str((principal or {}).get("username") or "host-console")

    if path == "/api/auth/login":
        ua = str(handler.headers.get("User-Agent") or "")
        res = store.authenticate_user(
            str(body.get("username") or ""),
            str(body.get("password") or ""),
            client_ip=client_ip,
            user_agent=ua,
        )
        if res.get("ok"):
            _send_json_with_cookie(
                handler,
                {"ok": True, "csrf_token": res["csrf_token"], "expires_at": res["expires_at"], "principal": res["principal"]},
                status=200,
                set_cookie=res["session_token"],
            )
        else:
            _send_json_with_cookie(handler, res, status=429 if res.get("retry_after") else 401)
        return True

    if path == "/api/auth/logout":
        cookies = _parse_cookies(handler.headers.get("Cookie"))
        if cookies.get(SESSION_COOKIE_NAME):
            store.revoke_session(cookies[SESSION_COOKIE_NAME])
        _send_json_with_cookie(handler, {"ok": True}, clear_cookie=True)
        return True

    if path == "/api/lan/pair":
        ua = str(handler.headers.get("User-Agent") or "")
        res = store.pair_device(
            code_or_pin=str(body.get("code") or body.get("pin") or ""),
            device_name=str(body.get("device_name") or ""),
            device_type=str(body.get("device_type") or "phone"),
            os_name=str(body.get("os_name") or ""),
            client_ip=client_ip,
            user_agent=ua,
        )
        if res.get("ok"):
            _send_json_with_cookie(
                handler,
                res,
                status=200,
                set_cookie=res.get("session_token"),
            )
        else:
            _send_json_with_cookie(handler, res, status=400)
        return True

    if path == "/api/lan/setup/questions":
        hi = inspect_host_system()
        handler._send_json(get_adaptive_lan_questions(body, host_info=hi, vault_dir=state.vault_dir))
        return True

    if path == "/api/lan/setup/apply":
        hi = inspect_host_system()
        cfg = build_lan_config(body.get("answers") or body, host_info=hi)
        vp = Path(state.vault_dir or state.root)
        cfg_path = save_lan_config(vp, cfg)
        state.ai_limiter.configure(int(cfg.get("max_concurrent_ai", 1)), int(cfg.get("max_ai_queue", 6)))
        files = generate_lan_launchers(vp, cfg)
        card = generate_join_card_assets(vp, cfg)
        admin_created = None
        if body.get("admin_username") and body.get("admin_password"):
            admin_created = store.create_user(
                str(body["admin_username"]),
                str(body["admin_password"]),
                display_name=str(body.get("admin_display_name") or body["admin_username"]),
                groups=["admins"],
                actor=actor,
                client_ip=client_ip,
            )
        store.record_audit("lan_setup_applied", actor_user=actor, client_ip=client_ip, detail=f"tls={cfg['tls_mode']} kiosk={cfg['kiosk_mode']}")
        handler._send_json({
            "ok": True,
            "config_path": str(cfg_path),
            "config": cfg,
            "generated_files": files,
            "join_card": {"join_url": card["join_url"], "svg_path": card["svg_path"], "png_path": card["png_path"], "pdf_path": card["pdf_path"], "qr_svg": card["qr_svg"]},
            "admin_created": admin_created,
        })
        return True

    if path == "/api/lan/users":
        action = str(body.get("action") or "create").lower()
        if action == "update":
            u = store.update_user(
                str(body.get("user_id") or body.get("username") or ""),
                display_name=body.get("display_name"),
                status=body.get("status"),
                password=body.get("password") or None,
                groups=body.get("groups"),
                profile_override=body["profile_override"] if "profile_override" in body else "__KEEP__",
                actor=actor,
                client_ip=client_ip,
            )
            handler._send_json({"ok": True, "user": u})
        else:
            u = store.create_user(
                str(body.get("username") or ""),
                str(body.get("password") or ""),
                display_name=body.get("display_name"),
                groups=body.get("groups") or ["adults"],
                profile_override=body.get("profile_override") or None,
                actor=actor,
                client_ip=client_ip,
            )
            handler._send_json({"ok": True, "user": u})
        return True

    if path == "/api/lan/groups":
        handler._send_json({"ok": True, "group": store.upsert_group(body, actor=actor, client_ip=client_ip)})
        return True

    if path == "/api/lan/profiles":
        handler._send_json({"ok": True, "profile": store.upsert_profile(body, actor=actor, client_ip=client_ip)})
        return True

    if path == "/api/lan/invites":
        inv = store.create_invite(
            label=str(body.get("label") or "Household Device"),
            group_id=str(body.get("group_id") or "adults"),
            profile_override=body.get("profile_override") or None,
            auto_approve=bool(body.get("auto_approve", False)),
            ttl_minutes=int(body.get("ttl_minutes") or 60),
            max_uses=int(body.get("max_uses") or 1),
            actor=actor,
            client_ip=client_ip,
        )
        cfg = get_active_lan_config(state)
        ip = primary_lan_ip() or "192.168.1.50"
        tls_on = str(cfg.get("tls_mode") or "caddy_8443") != "plain_http_only"
        port = int(cfg.get("https_port") or 8443) if tls_on else int(cfg.get("http_port") or 8765)
        scheme = "https" if tls_on else "http"
        join_url = f"{scheme}://{ip}:{port}/#network?pair={inv['code']}"
        inv["join_url"] = join_url
        inv["qr_svg"] = qr_svg(join_url, box_size=5, border=3)
        handler._send_json({"ok": True, "invite": inv})
        return True

    if path == "/api/lan/devices/status":
        d = store.set_device_status(
            str(body.get("device_id") or ""),
            str(body.get("status") or "active"),
            group_id=body.get("group_id") or None,
            rotate_token=bool(body.get("rotate_token", False)),
            actor=actor,
            client_ip=client_ip,
        )
        handler._send_json({"ok": True, "device": d})
        return True

    if path == "/api/lan/sessions/revoke-all":
        n = store.revoke_all_sessions(actor=actor, client_ip=client_ip)
        handler._send_json({"ok": True, "revoked_sessions": n})
        return True

    if path == "/api/lan/lockdown":
        n = store.revoke_all_sessions(actor=actor, client_ip=client_ip)
        for d in store.list_devices():
            if d["status"] == "active":
                store.set_device_status(d["id"], "paused", actor=actor, client_ip=client_ip)
        vp = Path(state.vault_dir or state.root)
        cfg = get_active_lan_config(state)
        cfg["kiosk_mode"] = False
        save_lan_config(vp, cfg)
        store.record_audit("emergency_lockdown", actor_user=actor, client_ip=client_ip, detail=f"revoked_sessions={n}")
        handler._send_json({"ok": True, "revoked_sessions": n, "message": "Lockdown complete: all sessions revoked, active devices paused, kiosk disabled."})
        return True

    if path == "/api/lan/backup/export":
        env = store.export_encrypted_backup(str(body.get("passphrase") or ""))
        handler._send_json({"ok": True, "backup": env})
        return True

    if path == "/api/lan/backup/import":
        res = store.import_encrypted_backup(body.get("backup") or {}, str(body.get("passphrase") or ""), actor=actor, client_ip=client_ip)
        handler._send_json(res)
        return True

    return False
