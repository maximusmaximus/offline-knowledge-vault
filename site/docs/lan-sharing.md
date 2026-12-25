# Offline LAN Sharing, Users, Devices, Profiles & Groups

Share any Offline Knowledge Vault (OKV) drive safely across an **air-gapped Wi-Fi router, Ethernet switch, or PC hotspot** — with **strict authentication by default**, **device approval queues**, **child-safe/medic/trades/guest profiles**, **local HTTPS via Caddy** (unlocking phone microphones for Whisper STT), **Kiwix & AI loopback isolation**, and **printable QR Join Cards**.

> **Live Interactive Simulator & Guide:** Open the [**Network & Access (`#network`)**](https://maximusmaximus.github.io/offline-knowledge-vault/#network) tab on GitHub Pages to click through the adaptive 8-step setup wizard, preview generated Caddyfile & firewall rules, and inspect the Groups & Profiles permission matrix.

---

## Security Architecture (Default-Safe)

| Component | Default Bind | Auth & Protection |
|---|---|---|
| **OKV HTTP App (`okv serve`)** | `127.0.0.1:8765` | Zero-login on localhost by default |
| **OKV LAN Mode (`--lan` / `okv network serve`)** | `0.0.0.0:8765` | **Deny-by-default** `scrypt` passwords/PINs, SHA-256-hashed `HttpOnly; SameSite=Lax` cookies, CSRF header (`X-OKV-CSRF`), Bearer device tokens (`okv_dev_...`), failed-login backoff |
| **Caddy Local HTTPS Gateway** | `0.0.0.0:8443` | Terminates local TLS (`tls internal`) for `okv.local` + LAN IP so phones get microphone (Whisper STT) & clipboard access without port-443 privilege prompts |
| **`kiwix-serve` (ZIM Library)** | `127.0.0.1:8080` **only** | Proxied through `/kiwix/*` under OKV RBAC / optional kiosk |
| **`llama-server` (Local AI)** | `127.0.0.1:8088` **only** | Proxied through `/api/ai/chat` & `/v1/chat/completions` with daily quotas + concurrency queue |
| **Scoped MCP-over-HTTP** | `/api/mcp` | Requires device Bearer token with `read_tools` or `agent_tools` scope |
| **Destructive Host Routes** | `127.0.0.1` **only** | `drive clean`, `db remove`, `onboarding install`, `config`, `lockdown`, `backup import` blocked remotely even for Admins unless explicitly unlocked |

All identity, device, group, profile, invite, and audit data live in **`<vault>/lan/okv-access.sqlite`** — completely separate from rebuildable `vault.db`, so rebuilding or updating your knowledge index never wipes user accounts or paired devices.

---

## Quick Start (3 Minutes)

```bash
# 1. Run the adaptive 8-step setup wizard (generates lan-config.json, Caddyfile, firewall scripts, launchers & QR Join Card)
python scripts/okv.py network setup --vault D:\OfflineKnowledgeVault

# 2. Create your Admin account (prints a one-time offline recovery code!)
python scripts/okv.py network users add admin --password "<strong-pass>" --groups admins --vault D:\OfflineKnowledgeVault

# 3. Generate a single-use QR / 6-digit PIN pairing invite (default: waits in Pending Approval queue)
python scripts/okv.py network pair --group adults --label "Family Phone" --vault D:\OfflineKnowledgeVault

# 4. Launch in LAN mode (or double-click <vault>\lan\OKV-START-LAN.cmd / okv-start-lan.sh)
python scripts/okv.py network serve --vault D:\OfflineKnowledgeVault
```

### Air-Gapped Network Options
1. **Existing Wi-Fi Router (Recommended):** Leave the WAN/internet port unplugged. Connect host PC + phones to the router's Wi-Fi. OKV enumerates RFC1918 subnets locally (never probes `8.8.8.8`).
2. **Wired Ethernet Switch:** Best throughput for multi-laptop EOC/workshop deployments.
3. **PC-as-Hotspot (No Router):** Turn on Windows Mobile Hotspot (`192.168.137.x`), Linux NetworkManager AP (`10.42.0.x`), or macOS Internet Sharing. OKV detects hotspot subnets automatically.

---

## Built-In Groups & Profiles

| Group | Profile | Rating | DB Scope | AI Track | Kiwix | Voice | Image Gen | Exports | MCP | Daily AI Quota |
|---|---|---|---|---|---:|---:|---:|---:|---|---:|
| **`admins`** | `admin_full` | `all` | `readonly_sql` | `stock_and_uncensored` | Yes | Yes | Yes | Yes | `agent_tools` | 500 |
| **`adults`** | `member_standard` | `family` | `vector_search` | `stock_only` | Yes | Yes | Yes | Yes | `read_tools` | 120 |
| **`kids`** | `kids_safe` | `kids` | `fts_search` | `stock_only` | Yes | Yes | No | No | `none` | 40 |
| **`field_medic`** | `field_medic_ops` | `all` | `vector_search` | `stock_only` | Yes | Yes | No | Yes | `read_tools` | 200 |
| **`workshop_ops`** | `workshop_trades` | `all` | `vector_search` | `stock_only` | Yes | Yes | Yes | Yes | `read_tools` | 150 |
| **`guests`** | `guest_readonly` | `family` | `fts_search` | `none` | Yes | No | No | No | `none` | 0 |

### Optional Read-Only Kiosk Mode
Disabled by default. When toggled **ON** in the Setup Wizard (`strict_plus_kiosk`), unauthenticated guests on the LAN may access **Search + proxied Kiwix + approved reference packs only**. AI chat, voice, raw SQL, exports, MCP, and all admin routes remain strictly blocked.

---

## Local HTTPS & Phone Microphone Setup (Caddy + mkcert)

OKV bundles single-binary **Caddy** (`caddy-windows`, `caddy-linux`, `caddy-macos-arm64`, `caddy-macos-x64`) and **mkcert** (`mkcert-windows`, `mkcert-linux`, `mkcert-macos-arm64`) in `catalog.yaml`.

1. Run `caddy run --config <vault>/lan/Caddyfile` (generated automatically on port `8443`, no admin/root required!).
2. On any phone/tablet, download the Local Root CA from **`https://<host-ip>:8443/api/lan/root-ca`** (also linked on the sign-in screen and `#network` dashboard).
3. Trust the Root CA:
   - **iOS/iPadOS:** Install profile → *Settings → General → About → Certificate Trust Settings* → enable full trust.
   - **Android:** *Settings → Security → Encryption & credentials → Install a certificate → CA certificate*.
   - **Windows/macOS/Linux:** Import into Trusted Root Certification Authorities / Keychain / `update-ca-certificates`.

Once trusted, mobile browsers unlock microphone access (for Whisper STT), clipboard copy, and clean HTTPS URLs.

---

## Firewall Scripts (Reviewable — Never Auto-Executed)

Run `okv network firewall --vault <vault>` (or inspect `<vault>/lan/firewall-windows.ps1` / `firewall-linux-ufw.sh` / `firewall-macos.txt`). Rules strictly scope inbound TCP ports (`8443` and `8765`) to **Private** Windows profiles or **RFC1918 local subnets** (`192.168.0.0/16`, `10.0.0.0/8`, `172.16.0.0/12`).

---

## Printable QR Join Cards & Encrypted Backup

```bash
# Generate printable PDF, SVG & PNG QR Join Cards in <vault>/lan/
python scripts/okv.py network join-card --vault D:\OfflineKnowledgeVault

# Approve / pause / revoke devices & rotate Bearer tokens
python scripts/okv.py network devices --vault D:\OfflineKnowledgeVault
python scripts/okv.py network devices dev_abc123 --status active --vault D:\OfflineKnowledgeVault
python scripts/okv.py network devices dev_abc123 --status revoked --rotate-token --vault D:\OfflineKnowledgeVault

# Export / import an authenticated encrypted backup of all users, groups, profiles & devices
python scripts/okv.py network export --passphrase "<secret>" --vault D:\OfflineKnowledgeVault
python scripts/okv.py network import okv-access-backup.enc.json --passphrase "<secret>" --vault D:\OfflineKnowledgeVault
```

### Emergency Lockdown
From the **host console** (`127.0.0.1`) click **Lock Down All Sessions** in `#network` (or POST `/api/lan/lockdown`): instantly revokes every active browser session, pauses all paired devices, disables kiosk mode, and records an `emergency_lockdown` audit event.
