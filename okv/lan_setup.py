"""Air-Gap LAN Discovery, Adaptive 8-Step Setup Questionnaire, Caddyfile / Firewall /
Launcher Generators, Printable QR Join Cards (SVG + PNG + PDF) & GitHub Pages Schema.

Zero external Python dependencies (uses stdlib + `okv.qr` + `okv.lan_auth`).
"""
from __future__ import annotations

import datetime as dt
import ipaddress
import json
import os
import re
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any

from .lan_auth import BUILTIN_GROUPS, BUILTIN_PROFILES
from .qr import encode_qr_matrix, qr_png_bytes, qr_svg

LAN_CONFIG_REL = Path("lan") / "lan-config.json"
_IFACE_CACHE_LOCK = threading.Lock()
_IFACE_CACHE: tuple[float, list[dict[str, Any]]] | None = None


def _is_private_ipv4(ip: str) -> bool:
    try:
        addr = ipaddress.ip_address(ip)
        return addr.version == 4 and (addr.is_private or addr.is_link_local) and not addr.is_loopback
    except ValueError:
        return False


def discover_local_interfaces(*, max_age_seconds: float = 30.0) -> list[dict[str, Any]]:
    """Enumerate local private IPv4 addresses completely offline (never probes 8.8.8.8 or slow mDNS hostname lookup)."""
    global _IFACE_CACHE
    now = time.monotonic()
    with _IFACE_CACHE_LOCK:
        if _IFACE_CACHE is not None and (now - _IFACE_CACHE[0]) < max_age_seconds:
            return [dict(x) for x in _IFACE_CACHE[1]]

    found: dict[str, dict[str, Any]] = {}

    def add_ip(ip: str, label: str = "LAN Interface", source: str = "system") -> None:
        s = str(ip or "").strip()
        if not _is_private_ipv4(s) or s in found:
            return
        is_hotspot = s.startswith(("192.168.137.", "10.42.0.", "172.20.10."))
        found[s] = {
            "ip": s,
            "label": "Local Wi-Fi Hotspot" if is_hotspot else label,
            "subnet": ".".join(s.split(".")[:3]) + ".0/24",
            "is_hotspot": is_hotspot,
            "source": source,
        }

    # 1. Non-routable RFC 5737 TEST-NET UDP route inspection (instant in-kernel; no packets leave host)
    for target in ("192.0.2.1", "10.255.255.1", "192.168.0.1"):
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
                s.connect((target, 80))
                add_ip(s.getsockname()[0], "Primary Route", "route")
        except Exception:
            continue

    # 2. OS-specific interface command fallback (fast, works on isolated air-gapped routers)
    if not found:
        try:
            if sys.platform == "win32":
                proc = subprocess.run(["ipconfig"], capture_output=True, text=True, timeout=2)
                cur_iface = "Windows Adapter"
                for line in (proc.stdout or "").splitlines():
                    if line.strip() and not line.startswith(" ") and line.rstrip().endswith(":"):
                        cur_iface = line.strip().rstrip(":")[:48]
                    m = re.search(r"IPv4 Address[^:]*:\s*(\d+\.\d+\.\d+\.\d+)", line)
                    if m:
                        add_ip(m.group(1), cur_iface, "ipconfig")
            else:
                cmd = ["ip", "-4", "addr", "show"] if sys.platform.startswith("linux") else ["ifconfig"]
                proc = subprocess.run(cmd, capture_output=True, text=True, timeout=2)
                for m in re.finditer(r"inet\s+(\d+\.\d+\.\d+\.\d+)", proc.stdout or ""):
                    add_ip(m.group(1), "Network Interface", cmd[0])
        except Exception:
            pass

    # Prefer non-link-local private LAN addresses first (192.168.* / 10.* / 172.16-31.*)
    ordered = sorted(
        found.values(),
        key=lambda x: (
            0 if not x["ip"].startswith("169.254.") else 2,
            0 if x["source"] == "route" else 1,
            0 if x["ip"].startswith("192.168.") else (1 if x["ip"].startswith("10.") else 2),
            x["ip"],
        ),
    )
    with _IFACE_CACHE_LOCK:
        _IFACE_CACHE = (now, ordered)
    return [dict(x) for x in ordered]


def primary_lan_ip() -> str | None:
    ifaces = discover_local_interfaces()
    for i in ifaces:
        if not i["ip"].startswith("169.254."):
            return i["ip"]
    return ifaces[0]["ip"] if ifaces else None


def default_lan_config() -> dict[str, Any]:
    return {
        "schema_version": 1,
        "topology": "existing_router",
        "access_mode": "strict_accounts",
        "kiosk_mode": False,
        "require_auth_localhost": False,
        "enabled_groups": ["admins", "adults", "kids", "field_medic", "workshop_ops", "guests"],
        "kids_safe_default": True,
        "kids_quiet_hours": "21:00-07:00",
        "guest_pass_ttl_hours": 24,
        "onboarding_mode": "qr_pending_approval",
        "tls_mode": "caddy_8443",
        "hostname": "okv.local",
        "http_port": 8765,
        "https_port": 8443,
        "kiwix_port": 8080,
        "maps_port": 8082,
        "shared_services": ["kiwix_proxy", "ai_chat", "vector_db", "voice_stt_tts", "mcp_http", "apk_downloads"],
        "share_kiwix": True,
        "host_only_destructive": True,
        "allow_remote_admin_destructive": False,
        "compute_profile": "conservative",
        "max_concurrent_ai": 1,
        "max_ai_queue": 6,
        "ai_max_tokens_cap": 1024,
        "generate_firewall_script": True,
        "startup_mode": "manual_launcher",
        "updated_at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
    }


def load_lan_config(vault_dir: Path | None) -> dict[str, Any]:
    base = default_lan_config()
    if not vault_dir:
        return base
    p = Path(vault_dir) / LAN_CONFIG_REL
    if not p.is_file():
        return base
    try:
        raw = json.loads(p.read_text(encoding="utf-8"))
        if isinstance(raw, dict):
            base.update(raw)
    except Exception:
        pass
    return base


def save_lan_config(vault_dir: Path, cfg: dict[str, Any]) -> Path:
    p = Path(vault_dir) / LAN_CONFIG_REL
    p.parent.mkdir(parents=True, exist_ok=True)
    merged = default_lan_config()
    merged.update(cfg)
    merged["updated_at"] = dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")
    p.write_text(json.dumps(merged, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return p


def _find_caddy_bin(vault_dir: Path | None) -> str | None:
    if not vault_dir or not Path(vault_dir).exists():
        return None
    exe = "caddy.exe" if sys.platform == "win32" else "caddy"
    for cand in (Path(vault_dir) / "software").rglob(exe):
        if cand.is_file():
            return str(cand)
    for cand in (Path(vault_dir) / "runtime").rglob(exe):
        if cand.is_file():
            return str(cand)
    return None


def get_adaptive_lan_questions(
    answers: dict[str, Any] | None = None,
    *,
    host_info: dict[str, Any] | None = None,
    vault_dir: Path | None = None,
    probe_interfaces: bool = True,
) -> dict[str, Any]:
    """Return the adaptive 8-step button-driven LAN Setup Wizard.

    Subsequent steps dynamically adjust labels, recommendations, conditional follow-up
    questions, and live security warnings based on prior button choices and host RAM/CPU.
    """
    ans = dict(default_lan_config())
    if answers:
        ans.update({k: v for k, v in answers.items() if v is not None})

    hi = host_info or {}
    ram_gb = float(hi.get("ram_gb") or 16.0)
    ifaces = discover_local_interfaces() if probe_interfaces else []
    detected_ip = ifaces[0]["ip"] if ifaces else "192.168.1.50"
    caddy_found = bool(_find_caddy_bin(vault_dir)) if vault_dir else False

    topo = str(ans.get("topology") or "existing_router")
    access = str(ans.get("access_mode") or "strict_accounts")
    groups = list(ans.get("enabled_groups") or ["admins", "adults", "kids", "field_medic", "workshop_ops", "guests"])
    tls = str(ans.get("tls_mode") or "caddy_8443")
    svcs = list(ans.get("shared_services") or [])
    comp = str(ans.get("compute_profile") or ("conservative" if ram_gb <= 18 else "balanced"))

    # Live contextual tips & warnings computed from current selections
    warnings: list[str] = []
    recommendations: list[str] = []
    if topo == "pc_hotspot":
        recommendations.append("PC Hotspot detected: use Windows Mobile Hotspot / Linux NetworkManager AP / macOS Internet Sharing, and leave upstream WAN unplugged for full air-gap.")
    if access == "strict_plus_kiosk":
        recommendations.append("Kiosk mode exposes ONLY Search + proxied Kiwix + approved reference packs without login; AI, voice, SQL, exports, and admin remain blocked.")
    if tls == "plain_http_only" and "voice_stt_tts" in svcs:
        warnings.append("Plain HTTP disables phone microphone access (`getUserMedia`) in Safari/Chrome. Switch Step 5 to Caddy HTTPS (:8443) to enable Whisper push-to-talk over LAN.")
    if tls == "caddy_443":
        warnings.append("Port 443 requires Administrator/root or `cap_net_bind_service`. Port 8443 works unprivileged on Windows, macOS & Linux.")
    if ram_gb <= 16 and comp == "power_server":
        warnings.append(f"This host reports {ram_gb:.1f} GB RAM. Running 3+ concurrent LLM generations risks OOM; `conservative` (1 concurrent, queued) is safer.")
    if "mcp_http" in svcs:
        recommendations.append("Scoped HTTP MCP (`/api/mcp`) requires a device Bearer token with `read_tools` or `agent_tools` scope — kids & guest profiles are blocked automatically.")
    if not ans.get("host_only_destructive", True):
        warnings.append("Remote Admin destructive routes are unlocked. Only keep this enabled over HTTPS (`caddy_8443` / `caddy_443`) on a trusted private subnet.")

    steps: list[dict[str, Any]] = [
        {
            "step": 1,
            "id": "topology",
            "title": "How are devices connected to this computer?",
            "subtitle": "Shapes interface discovery, air-gap guidance, and firewall subnet rules.",
            "input": "single_buttons",
            "value": topo,
            "options": [
                {"value": "existing_router", "label": "Existing Wi-Fi Router", "badge": "Recommended", "desc": "Host PC and phones share a home/shelter router (works with internet unplugged)."},
                {"value": "ethernet_switch", "label": "Wired Ethernet Switch", "badge": "Fastest", "desc": "Lab, workshop, or EOC LAN connected via switch / patch cables."},
                {"value": "pc_hotspot", "label": "This PC as Air-Gapped Hotspot", "badge": "No Router", "desc": "Broadcast Wi-Fi directly from this PC (e.g. Windows Hotspot / Linux AP)."},
                {"value": "multi_vlan", "label": "Segmented / Multi-VLAN", "badge": "Advanced", "desc": "Separate trusted admin, household, and guest subnets with CIDR rules."},
            ],
            "follow_ups": (
                [{"id": "subnet_hint", "label": "Detected hotspot subnet", "value": detected_ip, "info": "Clients should join your PC's Wi-Fi SSID and browse to the printed Join Card URL."}]
                if topo == "pc_hotspot" else
                [{"id": "vlan_hint", "label": "CIDR restriction tip", "value": "Set `allowed_cidrs` in Group Profiles once setup finishes.", "info": "Example: keep `admins` on `192.168.10.0/24` and `guests` on `192.168.20.0/24`."}]
                if topo == "multi_vlan" else []
            ),
        },
        {
            "step": 2,
            "id": "access_mode",
            "title": "What authentication level should LAN sharing enforce?",
            "subtitle": "Localhost (127.0.0.1) stays zero-friction; LAN always protects admin & AI.",
            "input": "single_buttons",
            "value": access,
            "options": [
                {"value": "strict_accounts", "label": "Strictly Require Login / Pairing", "badge": "Recommended", "desc": "Every LAN browser or app must sign in or pair via QR before viewing vault data."},
                {"value": "strict_plus_kiosk", "label": "Strict + Optional Read-Only Kiosk", "badge": "Shelter Ready", "desc": "Guests can search + browse Kiwix + approved reference packs only (AI/voice/SQL/exports blocked)."},
                {"value": "manual_only", "label": "Maximum Lockdown", "badge": "Zero Trust", "desc": "No kiosk, no auto-approved invites — every user & device requires manual Admin approval."},
            ],
        },
        {
            "step": 3,
            "id": "enabled_groups",
            "title": "Which household or team groups will use this vault?",
            "subtitle": "Selecting groups dynamically unlocks tailored safety & pass-expiry options below.",
            "input": "multi_buttons",
            "value": groups,
            "options": [
                {"value": "admins", "label": "Admins (Owners)", "badge": "Required", "locked": True, "desc": "Manage users, devices, backups, and vault sync."},
                {"value": "adults", "label": "Adults / Household", "badge": "Recommended", "desc": "Full search, Kiwix, media, exports, and stock AI agents."},
                {"value": "kids", "label": "Kids & K-12 Students", "badge": "Safe Filter", "desc": "Encyclopedias, K-12, nature & stories; blocks uncensored AI, SQL & mature/weapons manuals."},
                {"value": "field_medic", "label": "Field Medics & Ops", "badge": "Emergency", "desc": "Medical, Hesperian, WHO, Field Manuals, topos, voice STT/TTS & medic agents."},
                {"value": "workshop_ops", "label": "Workshop & Trades", "badge": "Builder", "desc": "Cars, small engines, blacksmithing, solar, electronics, 3D STLs & CAD."},
                {"value": "guests", "label": "Guests (Read-Only)", "badge": "Temporary", "desc": "Time-boxed read-only reference search & Kiwix browsing."},
            ],
            "follow_ups": [
                *([{
                    "id": "kids_quiet_hours",
                    "label": "Kids quiet hours",
                    "input": "single_buttons",
                    "value": str(ans.get("kids_quiet_hours") or "21:00-07:00"),
                    "options": [
                        {"value": "21:00-07:00", "label": "9 PM – 7 AM"},
                        {"value": "20:00-06:30", "label": "8 PM – 6:30 AM"},
                        {"value": "none", "label": "No quiet hours"},
                    ],
                }] if "kids" in groups else []),
                *([{
                    "id": "guest_pass_ttl_hours",
                    "label": "Default guest pass duration",
                    "input": "single_buttons",
                    "value": int(ans.get("guest_pass_ttl_hours") or 24),
                    "options": [
                        {"value": 4, "label": "4 hours"},
                        {"value": 24, "label": "24 hours"},
                        {"value": 168, "label": "7 days"},
                    ],
                }] if "guests" in groups else []),
            ],
        },
        {
            "step": 4,
            "id": "onboarding_mode",
            "title": "How should new phones, tablets & laptops join?",
            "subtitle": "Controls what happens when someone scans a pairing QR code or enters a 6-digit PIN.",
            "input": "single_buttons",
            "value": str(ans.get("onboarding_mode") or "qr_pending_approval"),
            "options": (
                [{"value": "admin_issued_only", "label": "Admin-Issued Accounts Only", "badge": "Lockdown Active", "desc": "Maximum Lockdown disables open pairing; Admins create users/tokens directly."}]
                if access == "manual_only" else [
                    {"value": "qr_pending_approval", "label": "QR -> Pending Approval Queue", "badge": "Recommended", "desc": "New devices wait in Devices -> Pending until Admin clicks Approve (auto-approve optional per invite)."},
                    {"value": "qr_auto_approve_invites", "label": "Valid Invite Auto-Approves", "badge": "Fast Onboarding", "desc": "Any device holding a fresh unexpired single-use QR/PIN activates immediately."},
                    {"value": "admin_issued_only", "label": "Admin-Issued Only", "badge": "Strictest", "desc": "Disable self-pairing completely; Admins create every account and device token."},
                ]
            ),
        },
        {
            "step": 5,
            "id": "tls_mode",
            "title": "Enable Local HTTPS for phone microphone & clipboard?",
            "subtitle": (
                f"Caddy binary {'detected on drive' if caddy_found else 'tracked in catalog.yaml (download caddy-windows/linux/macos)'}."
            ),
            "input": "single_buttons",
            "value": tls,
            "options": [
                {"value": "caddy_8443", "label": "Caddy Local HTTPS :8443 (okv.local)", "badge": "Recommended", "desc": "No admin rights needed; enables phone mic (Whisper STT), clipboard & encrypted LAN traffic. HTTP fallback on :8765."},
                {"value": "caddy_443", "label": "Caddy HTTPS :443 (Clean URLs)", "badge": "Requires Admin", "desc": "Standard https://okv.local with zero port suffix; needs elevated/root port binding."},
                {"value": "plain_http_only", "label": "Plain HTTP :8765 Only", "badge": "Simplest", "desc": "Zero certificate install on phones, but browsers block mic/clipboard over LAN."},
            ],
        },
        {
            "step": 6,
            "id": "shared_services",
            "title": "Which vault capabilities should LAN devices reach?",
            "subtitle": "Kiwix and llama-server stay private on 127.0.0.1 and are proxied through OKV RBAC.",
            "input": "multi_buttons",
            "value": svcs,
            "options": [
                {"value": "kiwix_proxy", "label": "Kiwix ZIMs (Auth-Proxied)", "badge": "Core", "desc": "Serves Wikipedia, WikiMed, manuals via `/kiwix/*` instead of exposing raw port 8080."},
                {"value": "vector_db", "label": "Images & Vector DB", "badge": "Zero-LLM", "desc": "Fast multimodal search returning paired images, books & audio clips."},
                {"value": "ai_chat", "label": "Local AI Chat & Agents", "badge": "Queued", "desc": "Runs `llama-server` on loopback behind OKV quotas & concurrency queue."},
                {"value": "voice_stt_tts", "label": "Voice STT (Whisper) & Piper TTS", "badge": "HTTPS Best" if tls != "plain_http_only" else "Needs HTTPS", "desc": "Read-aloud works everywhere; phone mic STT needs Caddy HTTPS."},
                {"value": "mcp_http", "label": "Scoped HTTP MCP (/api/mcp)", "badge": "Laptops/IDEs", "desc": "Lets LAN VSCodium, Claude Desktop or Hermes call OKV tools via Bearer token."},
                {"value": "apk_downloads", "label": "Client APK & Root CA Page", "badge": "Phone Setup", "desc": "Offers `OKV-ANDROID.apk`, Kiwix APK & Root CA certificate directly over LAN."},
            ],
            "follow_ups": [{
                "id": "host_only_destructive",
                "label": "Destructive routes (drive clean, DB remove, installer, firewall, config)",
                "input": "single_buttons",
                "value": bool(ans.get("host_only_destructive", True)),
                "options": [
                    {"value": True, "label": "Host Console (127.0.0.1) Only (Recommended)"},
                    {"value": False, "label": "Allow Authenticated Admins Over HTTPS LAN"},
                ],
            }],
        },
        {
            "step": 7,
            "id": "compute_profile",
            "title": f"Protect host PC performance (detected ~{ram_gb:.1f} GB RAM)",
            "subtitle": "Prevents multiple LAN devices from overwhelming RAM or CPU during AI generation.",
            "input": "single_buttons",
            "value": comp,
            "options": [
                {"value": "conservative", "label": "Conservative (1 AI job at a time)", "badge": "Recommended" if ram_gb <= 18 else "Safe", "desc": "Queues extra chats gracefully; ideal for laptops & <=16 GB RAM hosts."},
                {"value": "balanced", "label": "Balanced (2 concurrent AI jobs)", "badge": "Recommended" if 18 < ram_gb < 48 else "Mid-Range", "desc": "Smooth for 24–48 GB RAM desktops serving a busy household."},
                {"value": "power_server", "label": "Power Server (4 concurrent AI jobs)", "badge": "64+ GB RAM", "desc": "For dedicated workstation/server boxes with fast GPU & >=64 GB RAM."},
                {"value": "knowledge_only", "label": "Knowledge Only (0 LAN AI)", "badge": "Low Power", "desc": "Disable LAN AI compute completely; ultra-lightweight for Pi / battery backup."},
            ],
        },
        {
            "step": 8,
            "id": "startup_mode",
            "title": "Hostname, firewall script & startup mode",
            "subtitle": "OKV generates reviewable firewall scripts — it never silently alters OS firewall rules.",
            "input": "single_buttons",
            "value": str(ans.get("startup_mode") or "manual_launcher"),
            "options": [
                {"value": "manual_launcher", "label": "Manual Launch Script + Join Card", "badge": "Recommended", "desc": "Generates `OKV-START-LAN` scripts, Caddyfile, firewall script & printable QR Join Card."},
                {"value": "auto_start_lan", "label": "Start LAN Mode Automatically at Login", "badge": "Always-On", "desc": "Marks LAN hub config for home-server boot automation + generates Join Card."},
            ],
        },
    ]

    preview_cfg = build_lan_config(ans, host_info=hi)
    return {
        "steps": steps,
        "detected_interfaces": ifaces,
        "primary_ip": detected_ip,
        "caddy_binary_found": caddy_found,
        "warnings": warnings,
        "recommendations": recommendations,
        "computed_config": preview_cfg,
    }


def build_lan_config(answers: dict[str, Any], *, host_info: dict[str, Any] | None = None) -> dict[str, Any]:
    cfg = default_lan_config()
    cfg.update({k: v for k, v in (answers or {}).items() if v is not None})

    access = str(cfg.get("access_mode") or "strict_accounts")
    cfg["kiosk_mode"] = access == "strict_plus_kiosk"
    if access == "manual_only":
        cfg["onboarding_mode"] = "admin_issued_only"

    tls = str(cfg.get("tls_mode") or "caddy_8443")
    cfg["https_port"] = 443 if tls == "caddy_443" else 8443

    svcs = list(cfg.get("shared_services") or [])
    cfg["share_kiwix"] = "kiwix_proxy" in svcs

    comp_map = {
        "conservative": (1, 6, 1024),
        "balanced": (2, 10, 1536),
        "power_server": (4, 16, 2048),
        "knowledge_only": (0, 0, 0),
    }
    mc, mq, mt = comp_map.get(str(cfg.get("compute_profile") or "conservative"), (1, 6, 1024))
    cfg["max_concurrent_ai"] = mc
    cfg["max_ai_queue"] = mq
    cfg["ai_max_tokens_cap"] = mt

    grps = [str(g) for g in (cfg.get("enabled_groups") or []) if str(g) in BUILTIN_GROUPS]
    if "admins" not in grps:
        grps.insert(0, "admins")
    cfg["enabled_groups"] = grps

    cfg["host_only_destructive"] = bool(cfg.get("host_only_destructive", True))
    cfg["allow_remote_admin_destructive"] = not cfg["host_only_destructive"]
    return cfg


def generate_caddyfile(cfg: dict[str, Any], *, lan_ip: str | None = None) -> str:
    """Generate a single-binary Caddyfile terminating local HTTPS with internal CA."""
    ip = lan_ip or primary_lan_ip() or "192.168.1.50"
    host = str(cfg.get("hostname") or "okv.local").strip()
    https_port = int(cfg.get("https_port") or 8443)
    http_port = int(cfg.get("http_port") or 8765)
    hosts_line = f"https://{host}:{https_port}, https://{ip}:{https_port}" if https_port != 443 else f"https://{host}, https://{ip}"
    return (
        "# Offline Knowledge Vault — Local HTTPS Reverse Proxy (Caddy)\n"
        "# Keeps kiwix-serve and llama-server private on 127.0.0.1 behind OKV RBAC.\n"
        "# Run: caddy run --config Caddyfile\n"
        "{\n"
        "    local_certs\n"
        "    auto_https disable_redirects\n"
        "}\n\n"
        f"{hosts_line} {{\n"
        "    tls internal\n"
        "    encode zstd gzip\n"
        f"    reverse_proxy 127.0.0.1:{http_port} {{\n"
        "        header_up X-Forwarded-Proto https\n"
        "        header_up X-Forwarded-For {remote_host}\n"
        "        flush_interval -1\n"
        "    }\n"
        "}\n"
    )


def generate_firewall_scripts(cfg: dict[str, Any]) -> dict[str, str]:
    """Generate reviewable (never auto-run) OS firewall rule scripts."""
    http_p = int(cfg.get("http_port") or 8765)
    https_p = int(cfg.get("https_port") or 8443)
    tls_on = str(cfg.get("tls_mode") or "caddy_8443") != "plain_http_only"
    ports = [https_p, http_p] if tls_on else [http_p]

    win_lines = [
        "# Windows PowerShell (Run as Administrator ONLY if LAN clients cannot connect)",
        "# Allows ONLY Private network profile (blocks Public Wi-Fi!)",
    ]
    ufw_lines = [
        "#!/usr/bin/env bash",
        "# Linux UFW rules — restricts access to local RFC1918 subnets only",
        "set -euo pipefail",
    ]
    for p in ports:
        win_lines.append(
            f'New-NetFirewallRule -DisplayName "OKV LAN ({p})" -Direction Inbound -Action Allow '
            f'-Protocol TCP -LocalPort {p} -Profile Private'
        )
        ufw_lines.append(f'sudo ufw allow from 192.168.0.0/16 to any port {p} proto tcp comment "OKV LAN {p}"')
        ufw_lines.append(f'sudo ufw allow from 10.0.0.0/8 to any port {p} proto tcp comment "OKV LAN {p}"')
        ufw_lines.append(f'sudo ufw allow from 172.16.0.0/12 to any port {p} proto tcp comment "OKV LAN {p}"')
    mac_txt = (
        "# macOS Application Firewall\n"
        "1. System Settings -> Network -> Firewall -> Options\n"
        "2. Allow incoming connections for `python3` / `okv-app` and `caddy` (if using HTTPS).\n"
        f"3. Ensure ports {', '.join(str(p) for p in ports)} are reachable on your private Wi-Fi.\n"
    )
    return {
        "windows_ps1": "\n".join(win_lines) + "\n",
        "linux_ufw_sh": "\n".join(ufw_lines) + "\n",
        "macos_notes": mac_txt,
    }


def generate_lan_launchers(vault_dir: Path, cfg: dict[str, Any]) -> dict[str, str]:
    """Write ready-to-run LAN launch scripts + Caddyfile + firewall scripts under `<vault>/lan/`."""
    ldir = Path(vault_dir) / "lan"
    ldir.mkdir(parents=True, exist_ok=True)
    ip = primary_lan_ip() or "192.168.1.50"
    http_p = int(cfg.get("http_port") or 8765)
    tls_on = str(cfg.get("tls_mode") or "caddy_8443") != "plain_http_only"

    caddy_p = ldir / "Caddyfile"
    caddy_p.write_text(generate_caddyfile(cfg, lan_ip=ip), encoding="utf-8")

    fw = generate_firewall_scripts(cfg)
    (ldir / "firewall-windows.ps1").write_text(fw["windows_ps1"], encoding="utf-8")
    (ldir / "firewall-linux-ufw.sh").write_text(fw["linux_ufw_sh"], encoding="utf-8")
    (ldir / "firewall-macos.txt").write_text(fw["macos_notes"], encoding="utf-8")

    cmd_lines = [
        "@echo off",
        "setlocal",
        'set "VAULT=%~dp0.."',
        f'echo Starting Offline Knowledge Vault in LAN Mode (port {http_p})...',
    ]
    if tls_on:
        cmd_lines.append('where caddy >nul 2>nul && start "OKV Caddy HTTPS" caddy run --config "%~dp0Caddyfile"')
        cmd_lines.append('if exist "%VAULT%\\software\\caddy.exe" start "OKV Caddy HTTPS" "%VAULT%\\software\\caddy.exe" run --config "%~dp0Caddyfile"')
    cmd_lines.append(f'python "%VAULT%\\app\\scripts\\okv.py" serve --vault "%VAULT%" --lan --port {http_p}')
    cmd_p = ldir / "OKV-START-LAN.cmd"
    cmd_p.write_text("\r\n".join(cmd_lines) + "\r\n", encoding="utf-8")

    sh_lines = [
        "#!/usr/bin/env bash",
        "set -euo pipefail",
        'SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"',
        'VAULT="$(cd "$SCRIPT_DIR/.." && pwd)"',
    ]
    if tls_on:
        sh_lines.append('if command -v caddy >/dev/null 2>&1; then caddy start --config "$SCRIPT_DIR/Caddyfile" || true; fi')
    sh_lines.append(f'exec python3 "$VAULT/app/scripts/okv.py" serve --vault "$VAULT" --lan --port {http_p}')
    sh_p = ldir / "okv-start-lan.sh"
    sh_p.write_text("\n".join(sh_lines) + "\n", encoding="utf-8")
    try:
        sh_p.chmod(0o755)
    except Exception:
        pass

    return {
        "caddyfile": str(caddy_p),
        "firewall_windows": str(ldir / "firewall-windows.ps1"),
        "firewall_linux": str(ldir / "firewall-linux-ufw.sh"),
        "firewall_macos": str(ldir / "firewall-macos.txt"),
        "windows_launcher": str(cmd_p),
        "unix_launcher": str(sh_p),
    }


def _escape_pdf_str(s: str) -> str:
    return str(s or "").encode("latin-1", "replace").decode("latin-1").replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def _build_join_card_pdf(join_url: str, title: str, lines: list[str], mat: list[list[bool]]) -> bytes:
    """Build a crisp single-page US Letter PDF Join Card with vector QR modules (zero deps)."""
    pw, ph = 612, 792
    ops: list[str] = [
        "0.06 0.09 0.16 rg 0 0 612 792 re f",
        "0.11 0.16 0.27 rg 36 36 540 720 re f",
        "0.97 0.98 0.99 rg BT /F2 22 Tf 64 700 Td (" + _escape_pdf_str(title) + ") Tj ET",
        "0.58 0.64 0.72 rg BT /F1 11 Tf 64 676 Td (" + _escape_pdf_str(join_url) + ") Tj ET",
    ]
    # White quiet zone + vector QR modules centered near top-middle
    n = len(mat)
    box = 6.0 if n <= 33 else (4.5 if n <= 45 else 3.5)
    border = 4
    qdim = (n + border * 2) * box
    qx = (pw - qdim) / 2.0
    qy = 640.0 - qdim
    ops.append(f"1 1 1 rg {qx:.1f} {qy:.1f} {qdim:.1f} {qdim:.1f} re f")
    ops.append("0.06 0.09 0.16 rg")
    for r, row in enumerate(mat):
        py = qy + (n + border - 1 - r) * box
        for c, dark in enumerate(row):
            if dark:
                px = qx + (c + border) * box
                ops.append(f"{px:.1f} {py:.1f} {box:.1f} {box:.1f} re f")

    y_cur = qy - 34.0
    for ln in lines:
        if y_cur < 60:
            break
        ops.append(f"0.89 0.92 0.96 rg BT /F1 11 Tf 64 {y_cur:.1f} Td (" + _escape_pdf_str(ln) + ") Tj ET")
        y_cur -= 19.0

    stream = "\n".join(ops).encode("latin-1", "replace")
    objs: list[bytes] = [
        b"1 0 obj << /Type /Catalog /Pages 2 0 R >> endobj\n",
        b"2 0 obj << /Type /Pages /Kids [3 0 R] /Count 1 >> endobj\n",
        f"3 0 obj << /Type /Page /Parent 2 0 R /MediaBox [0 0 {pw} {ph}] /Resources << /Font << /F1 4 0 R /F2 5 0 R >> >> /Contents 6 0 R >> endobj\n".encode("ascii"),
        b"4 0 obj << /Type /Font /Subtype /Type1 /BaseFont /Helvetica >> endobj\n",
        b"5 0 obj << /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold >> endobj\n",
        f"6 0 obj << /Length {len(stream)} >> stream\n".encode("ascii") + stream + b"\nendstream endobj\n",
    ]
    out = bytearray(b"%PDF-1.4\n")
    offsets = [0]
    for obj in objs:
        offsets.append(len(out))
        out.extend(obj)
    xref_pos = len(out)
    out.extend(f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n".encode("ascii"))
    for off in offsets[1:]:
        out.extend(f"{off:010d} 00000 n \n".encode("ascii"))
    out.extend(
        f"trailer << /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{xref_pos}\n%%EOF\n".encode("ascii")
    )
    return bytes(out)


def generate_join_card_assets(
    vault_dir: Path,
    cfg: dict[str, Any],
    *,
    invite: dict[str, Any] | None = None,
    lan_ip: str | None = None,
) -> dict[str, Any]:
    """Write printable QR Join Card (`join-card.svg`, `join-card.png`, `join-card.pdf`) under `<vault>/lan/`."""
    ldir = Path(vault_dir) / "lan"
    ldir.mkdir(parents=True, exist_ok=True)
    ip = lan_ip or primary_lan_ip() or "192.168.1.50"
    tls_on = str(cfg.get("tls_mode") or "caddy_8443") != "plain_http_only"
    port = int(cfg.get("https_port") or 8443) if tls_on else int(cfg.get("http_port") or 8765)
    scheme = "https" if tls_on else "http"
    base_url = f"{scheme}://{ip}:{port}" if not (tls_on and port == 443) else f"https://{ip}"
    join_url = f"{base_url}/#network?pair={invite['code']}" if invite and invite.get("code") else base_url

    mat = encode_qr_matrix(join_url, ecc="M")
    svg_qr = qr_svg(join_url, box_size=6, border=4)
    png_qr = qr_png_bytes(join_url, box_size=8, border=4)

    lines = [
        f"Vault URL: {base_url}  (or {scheme}://{cfg.get('hostname', 'okv.local')}{'' if (tls_on and port == 443) else ':' + str(port)})",
        f"Access Mode: {'Strict + Read-Only Kiosk' if cfg.get('kiosk_mode') else 'Strict Login / Device Approval Required'}",
        f"Enabled Groups: {', '.join(cfg.get('enabled_groups') or [])}",
        f"Local HTTPS: {'Enabled via Caddy (download Root CA at /api/lan/root-ca for phone mic)' if tls_on else 'Plain HTTP (phone mic disabled)'}",
    ]
    if invite:
        lines.append(f"Pairing PIN: {invite.get('pin', '')}   |   Group: {invite.get('group_id', '')}   |   Expires: {invite.get('expires_at', '')}")
    lines.append("Steps: 1) Join local Wi-Fi  2) Scan QR or enter URL  3) Enter PIN or sign in")

    svg_doc = (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 640 760" width="640" height="760">'
        '<rect width="640" height="760" rx="18" fill="#0f172a"/>'
        '<rect x="28" y="28" width="584" height="704" rx="14" fill="#1e293b" stroke="#334155"/>'
        '<text x="320" y="76" text-anchor="middle" fill="#f8fafc" font-family="sans-serif" font-size="24" font-weight="700">Offline Knowledge Vault — LAN Join Card</text>'
        f'<text x="320" y="106" text-anchor="middle" fill="#38bdf8" font-family="monospace" font-size="14">{base_url}</text>'
        f'<g transform="translate(170,130)">{svg_qr.replace("width=", "data-w=").replace("height=", "data-h=")}</g>'
        + "".join(
            f'<text x="56" y="{490 + i * 28}" fill="#e2e8f0" font-family="sans-serif" font-size="13">{ln.replace("&", "&amp;").replace("<", "&lt;")}</text>'
            for i, ln in enumerate(lines)
        )
        + "</svg>"
    )
    pdf_bytes = _build_join_card_pdf(join_url, "Offline Knowledge Vault — LAN Join Card", lines, mat)

    (ldir / "join-card.svg").write_text(svg_doc, encoding="utf-8")
    (ldir / "join-card.png").write_bytes(png_qr)
    (ldir / "join-card.pdf").write_bytes(pdf_bytes)
    return {
        "join_url": join_url,
        "base_url": base_url,
        "svg_path": str(ldir / "join-card.svg"),
        "png_path": str(ldir / "join-card.png"),
        "pdf_path": str(ldir / "join-card.pdf"),
        "qr_svg": svg_qr,
    }


def network_schema_snapshot(root: Path | None = None) -> dict[str, Any]:
    """Static metadata published to GitHub Pages (`site/data/network.json`) for interactive simulator mode."""
    q = get_adaptive_lan_questions(default_lan_config(), host_info={"ram_gb": 16.0}, probe_interfaces=False)
    return {
        "schema_version": 1,
        "generated_at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
        "summary": (
            "Share any Offline Knowledge Vault drive safely across an air-gapped Wi-Fi router, Ethernet switch, "
            "or PC hotspot with strict scrypt authentication, user groups, device approvals, QR join cards, "
            "Caddy local HTTPS (for phone mic/Whisper STT), Kiwix auth proxy, and AI concurrency queues."
        ),
        "default_config": default_lan_config(),
        "questions": q["steps"],
        "groups": list(BUILTIN_GROUPS.values()),
        "profiles": list(BUILTIN_PROFILES.values()),
        "port_map": [
            {"service": "OKV HTTPS Gateway (Caddy)", "port": 8443, "bind": "0.0.0.0 (LAN)", "auth": "RBAC + Local Root CA (enables phone mic)"},
            {"service": "OKV HTTP App / Fallback", "port": 8765, "bind": "127.0.0.1 (or 0.0.0.0 --lan)", "auth": "Strict login/pairing (optional Kiosk toggle)"},
            {"service": "kiwix-serve (ZIM Library)", "port": 8080, "bind": "127.0.0.1 ONLY", "auth": "Proxied via /kiwix/* under OKV RBAC"},
            {"service": "llama-server (Local AI)", "port": 8088, "bind": "127.0.0.1 ONLY", "auth": "Proxied via /api/ai/chat & /v1/* + Queue"},
            {"service": "Scoped MCP HTTP Bridge", "port": 8765, "bind": "/api/mcp", "auth": "Device Bearer token (read_tools / agent_tools)"},
            {"service": "PMTiles Map Server", "port": 8082, "bind": "Optional LAN / Local", "auth": "Static tile server"},
        ],
        "bundled_tools": [
            {"id": "caddy-windows", "name": "Caddy HTTPS Reverse Proxy (Windows)", "purpose": "One-binary local Root CA + HTTPS :8443"},
            {"id": "caddy-linux", "name": "Caddy HTTPS Reverse Proxy (Linux)", "purpose": "One-binary local Root CA + HTTPS :8443"},
            {"id": "caddy-macos-arm64", "name": "Caddy HTTPS Reverse Proxy (macOS ARM64)", "purpose": "One-binary local Root CA + HTTPS :8443"},
            {"id": "mkcert-windows", "name": "mkcert Local CA Tool (Windows)", "purpose": "Generates trusted local Root CA PEM certs"},
            {"id": "mkcert-linux", "name": "mkcert Local CA Tool (Linux)", "purpose": "Generates trusted local Root CA PEM certs"},
            {"id": "mkcert-macos-arm64", "name": "mkcert Local CA Tool (macOS ARM64)", "purpose": "Generates trusted local Root CA PEM certs"},
        ],
        "cli_examples": [
            "okv network setup --vault D:\\OfflineKnowledgeVault",
            "okv network serve --vault D:\\OfflineKnowledgeVault",
            "okv network pair --group kids --label \"Family iPad\" --vault D:\\OfflineKnowledgeVault",
            "okv network users add alice --groups adults --vault D:\\OfflineKnowledgeVault",
            "okv network devices --vault D:\\OfflineKnowledgeVault",
            "okv network join-card --vault D:\\OfflineKnowledgeVault",
            "okv network firewall --vault D:\\OfflineKnowledgeVault",
        ],
        "docs_path": "docs/lan-sharing.md",
    }
