# Offline Knowledge Vault

[![CI](https://github.com/maximusmaximus/offline-knowledge-vault/actions/workflows/ci.yml/badge.svg)](https://github.com/maximusmaximus/offline-knowledge-vault/actions/workflows/ci.yml)
[![Freshness & Auto-Sync](https://github.com/maximusmaximus/offline-knowledge-vault/actions/workflows/freshness.yml/badge.svg)](https://github.com/maximusmaximus/offline-knowledge-vault/actions/workflows/freshness.yml)
[![GitHub Pages](https://github.com/maximusmaximus/offline-knowledge-vault/actions/workflows/pages.yml/badge.svg)](https://maximusmaximus.github.io/offline-knowledge-vault/)
[![Releases](https://github.com/maximusmaximus/offline-knowledge-vault/actions/workflows/release.yml/badge.svg)](https://github.com/maximusmaximus/offline-knowledge-vault/releases/latest)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)

**A complete, cross-platform catalog, desktop app, CLI, database, offline AI harness, and portable-drive toolkit for keeping public knowledge searchable for months or years without internet:** Wikipedia, maps, books, medicine, survival & repair manuals, textbooks, Q&A sites, developer docs, local GGUF AI models, and the Windows, macOS, and Linux runtimes needed to use them.

> **Live Catalog & Update Velocity Dashboard:** [**maximusmaximus.github.io/offline-knowledge-vault**](https://maximusmaximus.github.io/offline-knowledge-vault/)
>
> Verified live against publishers' own listings (**379 entries**, **350 resolved live**, **0 errors**, **29 manual**). Automated CI/CD checks every publisher daily (including **PirateFace** top stock & uncensored GGUF models, **Home Assistant**, **Ubuntu 26.04 LTS + lightweight Linux ISOs**, **free 3D model libraries + slicers**, and **top open-source software**), updates `catalog.yaml` to verified newer releases, tracks real observed average update intervals, and redeploys GitHub Pages. No numbers are invented.

---

## Highlights

- **Standalone Apps, Android APK & CLI for Windows, macOS, Linux & Android** — Run locally as single-file executables (`okv-app`, `okv`), native **Android Companion APK (`OKV-ANDROID.apk` / `android/`)**, or directly with Python 3.10+ (`pyyaml` is the only runtime dependency). Includes pre-flight dependency-checked launchers for Windows (`OKV-START-WINDOWS.cmd` / `.ps1`), macOS (`OKV-START-MACOS.command` with Apple Silicon Metal support), Linux (`okv-start-linux.sh`), and Android Termux (`okv-start-android-termux.sh`).
- **Guided Machine Setup Walkthrough & Installation Error Debugger (`okv doctor` / `okv onboard`)** — On first connect to any machine, inspects host CPU/RAM/GPU/OS, drive filesystem & all 12 dependencies, lets you check/select dependencies & OS-matched offline installers, recommends the best local GGUF model & `SOUL.md` agent for that hardware, and records exact command/exit-code/stderr/fix-hint diagnostics to `install-diagnostics.json`.
- **Use Any Web Browser** — Opens in the browser of your choice (Chrome, Edge, Firefox, Brave, Safari, Arc, Vivaldi, Opera, Chromium, mobile over LAN) with a responsive, zero-CDN UI that works offline.
- **Zero-Install Browser Fallback** — Can't install apps on a locked-down PC? Open [GitHub Pages](https://maximusmaximus.github.io/offline-knowledge-vault/) or double-click `index.html` right off the USB drive (`file://` compatible, no CORS issues) to browse categories, search, inspect links, view update velocity, and export PDF/PNG dossiers. Clear in-app prompts show the extra capabilities unlocked by installing the app.
- **Secure Offline LAN Sharing, Users, Devices, Groups & Profiles ([`docs/lan-sharing.md`](docs/lan-sharing.md))** — Share any drive over an air-gapped Wi-Fi router, Ethernet switch, or PC hotspot (`okv network setup` / `#network` tab). Enforces deny-by-default `scrypt` authentication, `HttpOnly` cookies + CSRF + Bearer device tokens, QR/PIN device pairing with Pending Approval queue, 6 built-in groups (`admins`, `adults`, `kids`, `field_medic`, `workshop_ops`, `guests`), optional read-only kiosk toggle, bundled **Caddy** local HTTPS (:8443 for phone mic/Whisper STT) + **mkcert**, loopback-isolated `/kiwix/*` proxy, queued AI chat + `/v1/*`, scoped `/api/mcp` HTTP bridge, reviewable firewall scripts, printable PDF/SVG/PNG QR Join Cards, audit log, and encrypted portable config backups.
- **Sophisticated Database *or* Direct Search** — Install the relational **SQLite FTS5** database (`vault.db`: Porter-stemmed BM25 ranking, **1,007 extracted typed links**, **1,433 tags**, **1,541 cross-item relations**, **232 AI skills**, snapshot history, saved collections, and local document text indexing) **or** search `catalog.yaml` directly without installing a database (`--direct`).
- **One-Click Exports (PDF, PNG Image, SVG, Links)** — Pull all URLs, checksums, Metalinks, and torrents across matched items and download a **multi-page PDF with clickable hyperlinks**, a **high-DPI PNG image**, vector **SVG**, **CSV**, **JSON**, **Markdown**, or an **`aria2c`** batch input file.
- **Bundled Offline AI + Organized `SOUL.md`, Toggleable `SKILL.md` & Zero-Dependency MCP Server** — Every storage kit from **2 GB to 8 TB** includes a right-sized, SHA-256-verified **GGUF AI model**, auto-updating **`llama.cpp`** binaries (Windows x64, macOS Apple Silicon Metal / Intel, Linux x64), **7 curated `SOUL.md` personas** (`coordinator`, `visual-analyst`, `home-automation`, `sysadmin-linux`, `field-ops`, `creative-media`, `security-crypto`), **18 domain-grouped toggleable `SKILL.md` packs** (`ai/agents/skills/<domain>/<skill-id>/SKILL.md`), persistent per-agent skill ON/OFF toggling & specialized sub-agent spawning (`okv agents` / Web UI / AI tool calls), and a **zero-dependency JSON-RPC 2.0 MCP (`2024-11-05`) stdio server** (`okv mcp` + `ai/agents/mcp/mcp-config.json`) exposing all **20 OKV & orchestration tools**, `okv://soul/*` and `okv://skill/*` resources, and role prompts to Hermes Agent, Claude Desktop, VSCodium, or any MCP client.
- **Top Open-Source Software, 3D Printing & CAD Libraries, Latest Ubuntu 26.04 LTS & Lightweight Linux Fleet + Home Assistant** — Tracks & bundles **132 offline software/OS/smart-home/3D-printing packages** across Windows, macOS, Linux & Android: **Home Assistant OS** (Generic x86-64, RPi5, RPi4, KVM/Proxmox QCOW2), Home Assistant Core & FOSS Minimal Android APK; **Ubuntu 26.04.1 LTS** (Desktop & Live Server), **Xubuntu 26.04.1**, **Lubuntu 26.04.1**, **Linux Mint 22.3 Xfce**, **Debian Live 13.8 Xfce**, **Void Linux Xfce**, **Alpine Extended 3.25.0**, **Tiny Core 16.2 CorePlus**, **Arch Linux**, **Tails 7.19**, **SystemRescue 13.03**, **MX Linux 25.3 Xfce**, and **antiX 26.1**; **Offline 3D Model Libraries & Slicers** (**Thingi10K** 10,000 printable `.STL` meshes + preview renders, **BOSL2** & **Gridfinity** parametric OpenSCAD libraries, **KiCad 10.0.9** 3D component packages, **FreeCAD-library**, **NASA 3D Resources**, **Voron 2.4** printer CAD, **Poly Haven** CC0 3D models, **Objaverse** subset, **OrcaSlicer `v2.5.3`**, and **PrusaSlicer `v2.9.8`**); plus LibreOffice, Calibre, Firefox ESR, Thunderbird, Joplin, SumatraPDF, KeePassXC/DX, VeraCrypt, Gpg4win, Syncthing, Briar, F-Droid, Meshtastic, FreeCAD, KiCad, QGIS, OpenSCAD, SDR++, VLC, FFmpeg, GIMP, Blender, Audacity, HandBrake, OBS Studio, Kdenlive, 7-Zip, Git, Python, VSCodium, DB Browser for SQLite, MultiPar, par2cmdline, Rufus, Ventoy, TestDisk, Wireshark & Termux.
- **PirateFace Top Stock & Uncensored GGUF Auto-Sync** — Integrates live with [`pirateface.co/models`](https://pirateface.co/models) (`/api/models/top-seeded-ggufs` & `/api/launches/featured`) to continuously track and verify the **Top 5 Stock** and **Top 5 Uncensored/Abliterated** open-weight GGUF models with Hugging Face LFS SHA-256 checksums, BitTorrent magnets, and HTTP webseeds.
- **Hermes Agent + Offline Image Search & Local Image Generation** — Bundles **[`NousResearch/hermes-agent`](https://github.com/NousResearch/hermes-agent)** wired directly to local `llama-server` and the portable OKV MCP server with `agentskills.io` `SKILL.md` packs, **Offline Image Search** (SQLite FTS5 + live Kiwix ZIM illustration extraction + **SigLIP2** INT8 ONNX semantic embeddings), and **`stable-diffusion.cpp`** smart model routing across **FLUX.3 Image Klein**, **FLUX.2 Klein 4B**, **Z-Image-Turbo**, and **Qwen-Image-2.1-Turbo**.
- **T.REX ARMS Field Manual Vault** — Includes all 6,472 public-release U.S. military publications in every format: Kiwix ZIM (`21.8 GB`), AI-ready Markdown (`787 MB`), 159k-edge RDF citation graph + `index.csv`, and full OCR-searchable PDF (`66 GB`) + EPUB (`41 GB`) + PAR2 archive.
- **Guided First-Run Drive Setup Wizard & Live Transfer Monitor** — Detects real mounted drives (Windows Win32, macOS `diskutil`, Linux `lsblk`/`/proc/mounts`), lets you pick kits or individual items by size, **strictly verifies free space & FAT32 4 GiB file limits before proceeding**, features **automatic slow-mirror detection & Metalink/HTTP `Range` mirror retry** with slow-host cooldowns, shows a persistent **Live Transfer Monitor** (transferred vs remaining GB, items left, active mirror host, avoided slow mirrors, live speed/ETA, free drive space, filterable item queue, pause/resume/retry), stages **Windows, macOS & Linux** portable launchers + `vault.db` + browser fallback, and fires **desktop & browser notifications** when transfer finishes.
- **Plug-In Drive Auto-Updater** — Reconnect a configured USB/SSD drive later and the background watcher (Windows Startup folder / macOS `LaunchAgent` / Linux `systemd --user`) automatically detects it, pulls updated upstream repo metadata, verifies checksums, downloads newer snapshots, prunes superseded files, and rebuilds `vault.db` + `index.html`.
- **Real Observed Average Update Time** — Tracks persistent snapshot history in `status/history.json` and computes actual mean/median days between upstream releases across **188 multi-snapshot repos** (mean **125.0 d**, median **86.0 d**).

---

## Quick Start

### Option 1 — Standalone App (Windows, macOS & Linux, No Python Needed)

Download the latest release from [**GitHub Releases**](https://github.com/maximusmaximus/offline-knowledge-vault/releases/latest):

| Platform | Desktop App (launches UI + browser picker + auto-sync) | Standalone CLI |
|---|---|---|
| **Windows (x64)** | `okv-app-windows-x86_64.exe` | `okv-windows-x86_64.exe` |
| **macOS (Apple Silicon)** | `okv-app-macos-arm64` (`chmod +x`) | `okv-macos-arm64` (`chmod +x`) |
| **Linux (x64)** | `okv-app-linux-x86_64` (`chmod +x`) | `okv-linux-x86_64` (`chmod +x`) |
| **Portable Starter Kit** | `okv-portable-starter-win-macos-linux.zip` (all 3 OSes + `vault.db` + `index.html`) | Included |

On first run, the app opens the **First-Run Drive Setup Wizard** in your default browser (or choose Chrome / Edge / Firefox / Brave / Safari from the header bar).

### Option 2 — Run from Source (Windows, macOS & Linux)

```bash
git clone https://github.com/maximusmaximus/offline-knowledge-vault.git
cd offline-knowledge-vault
pip install -r requirements.txt    # pyyaml>=6 only!

# Launch the full web app + First-Run Setup Wizard + plug-in drive watcher
python scripts/okv.py serve --wizard

# Pick a specific browser or share on your local network (phones/tablets)
python scripts/okv.py serve --browser firefox --lan
```

On Windows PowerShell/CMD you can also use `scripts\okv.cmd` or `.\scripts\okv.ps1`, or install console commands globally with `pip install .` (`okv` and `okv-app`).

### Option 3 — Zero-Install Browser Fallback

Cannot install software?
- **Online:** Visit [**maximusmaximus.github.io/offline-knowledge-vault**](https://maximusmaximus.github.io/offline-knowledge-vault/)
- **Offline (cloned repo or USB drive):** Double-click `site/index.html` (or `index.html` on any configured OKV drive) in Chrome, Edge, Firefox, Safari, or Brave.

---

## Essential CLI Commands

```bash
# Search using installed SQLite FTS5 database — OR directly without installing a DB
okv db build                                          # install/rebuild vault.db (FTS5, links, relations)
okv search "first aid OR water" --links               # ranked BM25 FTS5 search + all extracted URLs
okv search "wikipedia" --direct --max-gb 25           # direct catalog search (zero DB required)

# Pull links & export results to PDF, PNG image, SVG, CSV, JSON, aria2c
okv links "medicine" --kit 64 --format raw -o urls.txt
okv export "survival" --format pdf  -o survival.pdf   # multi-page PDF with clickable hyperlinks
okv export "survival" --format png  -o survival.png   # standalone raster PNG dossier image
okv export "survival" --format svg  -o survival.svg   # scalable vector image
okv export --kit 2gb  --format aria2 -o kit2gb.aria2

# Drive planning, first-run wizard, downloads & plug-in auto-sync
okv drives                                            # inspect mounted Win/macOS/Linux drives & filesystems
okv plan --kit 2gb --disk-gb 2.0                      # exact-byte check against a 2 GB drive
okv wizard                                            # interactive terminal wizard (or --web)
okv download --kit 2gb --dest E:\Vault --prune        # resumable, verified, prunes orphans & stages bundle
okv stage --dest E:\Vault --kit 2gb                   # write Win/macOS/Linux launchers, vault.db & index.html
okv verify --dest E:\Vault                            # re-hash every file to catch bit rot
okv clean --dest E:\Vault --dry-run                   # preview/remove orphaned .part & superseded archives
okv sync --dest E:\Vault --dry-run                    # preview multi-drive smart sync (repairs, updates, AI models, new repo items)
okv watch --auto-update --sync-remote                 # auto-sync OKV drives on plug-in & invite Setup Wizard for blank drives
okv autostart install                                 # run plug-in watcher automatically at OS login

# Offline AI agent harness, Hermes Agent, PirateFace, Offline Image Search & Field Manuals
okv skills profiles                                   # compare all model tiers, budgets & tool counts
okv skills list --model llm-gemma3-270m-gguf          # inspect all custom skills for the 2 GB kit model
okv skills match "purify water" --model llm-gemma3-270m-gguf
okv skills build --model llm-gemma3-270m-gguf         # write ai/skills/<model>/ SKILL.md pack to disk
okv ai recommend --free-gb 2.0                        # best GGUF model for your spare space
okv ai status --vault E:\Vault                        # inspect detected .gguf models & llama-server
okv ai chat --profile llm-qwen35-2b-gguf --show-trace -p "Export a PDF of medical sources"
okv pirateface --refresh                              # live Top-5 Stock & Top-5 Uncensored GGUFs from pirateface.co
okv image-search "solar inverter diagram" --vault E:\Vault
okv image-gen "clean botanical diagram of yarrow" --vault E:\Vault --select-only
okv hermes --setup --vault E:\Vault                   # provision Hermes Agent config, SOUL.md, SKILL.md packs & MCP server
okv agents provision --vault E:\Vault                 # write 7 SOUL.md personas, 17 domain SKILL.md packs & MCP config
okv agents skills --vault E:\Vault                    # list all modular skills with ON/OFF state per agent
okv agents toggle okv-home-assistant --on --vault E:\Vault
okv agents spawn --template home-automation --name "HA Architect" --vault E:\Vault
okv mcp --vault E:\Vault                              # start zero-dependency JSON-RPC 2.0 MCP stdio server
okv field-manuals "land navigation" --vault E:\Vault  # search all 6,472 T.REX ARMS Field Manual Vault publications

# Live publisher freshness & persistent catalog auto-sync
okv check                                             # live check all 379 entries (metadata only)
okv sync-catalog --build-site                         # update catalog.yaml to verified latest + rebuild Pages
okv build-site --out site                             # rebuild static GitHub Pages & fallback bundle
```

---

## Storage Kits (Every Kit Includes Offline AI + Win, macOS & Linux Runtimes)

Every kit automatically includes **`kiwix-tools`** and **`llama.cpp`** for **Windows, macOS & Linux** — all auto-updating to the latest release — plus a right-sized direct-downloadable **GGUF AI model** verified with Git LFS SHA-256:

| Kit | Items | Total Size | Included Direct GGUF AI Model | Highlights |
|---|---|---|---|---|
| **2 GB** Grab-and-Go | 22 | **1.90 GB** decimal (`1.77 GiB`) | **Gemma 3 270M IT** (`253.1 MB`, Q4_K_M) | Wikipedia EN top ~50k mini, medicine mini, Wikivoyage nopic, Simple Wiktionary, CDC/NHS/military/zimgit medicine, water/food/knots/USDA canning/ScoutWiki/Restarters, example Organic Maps region, Android APKs, **Win + macOS + Linux `kiwix-tools` & `llama.cpp`** |
| **64 GB** Pocket | 74 | **49.22 GiB** (`54.14 GiB` w/ 10% headroom) | **Qwen 3.5 2B** (`1.28 GB`, Apache-2.0) | Full Wikipedia EN *mini* (13 GB), WikiMed, MedlinePlus, iFixit, Appropedia, Ready.gov, CD3WD, LibreTexts trades, PhET, practical Stack Exchange, DevDocs, ArchWiki, CIA Factbook (final frozen edition), regional maps, **`pmtiles-cli`, `kiwix-tools` & `llama.cpp`** |
| **256 GB** Household | 103 | **221.80 GiB** (`243.98 GiB` w/ headroom) | **Qwen 3.5 4B** (`2.74 GB`) + **Gemma 4 E2B** (`3.11 GB`) + Ollama Gemma 3 4B | Full Wikipedia EN *maxi* with images (119 GB), Wiktionary, Wikimedia sister projects, open textbooks, US Army publications, NOAA charts, GeoNames, Debian DVD |
| **1 TB** Library | 165 | **839.73 GiB** (`923.70 GiB` w/ headroom) | All direct GGUFs + Qwen 3 8B / Gemma 3 12B / gpt-oss 20B | Adds Project Gutenberg EN (206 GB), Stack Overflow (107 GB), Khan Academy (Kolibri), Protomaps planet basemap (140 GB), North America OSM, Home Assistant OS (x86-64/RPi5/Android), Tiny Core, BOSL2/Gridfinity + OrcaSlicer/PrusaSlicer, plus core FOSS security, comms, archiving & recovery utilities |
| **4 TB+** Archive | 259 | **2.60 TB** (`2.86 TB` w/ headroom) | Full offline AI + core PirateFace & Image-Gen suite | Adds OSM planet PBF, Wikidata JSON, enwiki XML dump, Mapterhorn terrain (382 GB), Photon geocoder, TED, Survivor Library, Field Manual Vault (all formats), Borden Institute medical, `stable-diffusion.cpp` + FLUX.3/FLUX.2/Z-Image/SigLIP2 + Hermes Agent, Ubuntu 26.04.1 LTS + lightweight Linux fleet, Home Assistant full suite, **Thingi10K 10,000 STLs + preview renders + KiCad 3D**, and desktop FOSS apps |
| **8 TB** Expedition Vault | 323 | **7.24 TB** decimal (`6.74 TiB` · `~758 GB` free headroom) | PirateFace Top-5 Stock + Top-5 Uncensored + Full Image-Gen & Vision Suite | Adds full Debian offline package mirror (1.5 TB), PubMed Central OA, arXiv STEM subset, OpenAlex, MIT OCW, LibriVox audio, Wikimedia Commons & Smithsonian visual packs, USGS Topos, all Geofabrik continents, complete Linux ISO fleet (incl. MX Linux & antiX), **FreeCAD-library, NASA 3D, Voron 2.4, Poly Haven CC0 & Objaverse 3D subset**, Wikispecies maxi, Qwen-Image-2.1, full multi-OS FOSS mirrors, and 10+ STEM/medical ZIMs |

> **Optional compact AI swaps:** `llm-smollm2-360m-gguf` (`270.6 MB`, Apache-2.0, also fits 2 GB sticks) and `llm-qwen35-0.8b-gguf` (`532.5 MB`, Apache-2.0, ideal for 4–16 GB sticks).
>
> Full item-by-item breakdowns live in **[KITS.md](KITS.md)** and **[CATALOG.md](CATALOG.md)**.

---

## Drive Formatting & Cross-Platform Requirements

### Host Requirements
- **Operating Systems:** Windows 10/11 (`x64`), macOS (`Apple Silicon` Metal or `Intel x64`), Linux (`x86_64`, kernel **5.7+** for native `exFAT`), and Android (USB-OTG for offline APKs, Kiwix, Organic Maps, OsmAnd, Meshtastic & Librera).
- **Running from Source:** Python **3.10+** and `pyyaml>=6` (`pip install -r requirements.txt`) — all SQLite FTS5, HTTP/Web UI, PDF/PNG/SVG exporters, Agent Souls/Skills, and the MCP stdio server use Python's standard library only.
- **Zero-Install Fallback:** Any modern browser (Chrome, Edge, Firefox, Safari, Brave) can open `index.html` directly off the drive (`file://`) with zero software installed.
- **RAM for Local AI:** `270M–2B` GGUFs run on **4 GB RAM**; `4B–8B` GGUFs (Gemma 4 E4B / Qwen 3.5 4B) run smoothly on **8–16 GB RAM**; `12B–35B` MoE models & local `FLUX.3` / `Qwen-Image-2.1` image generation recommend **16–32 GB RAM** (or GPU VRAM / Apple Silicon unified memory).

### Recommended Drive Format: **GPT + `exFAT` (128 KB Allocation Unit)**

To run this codebase, SQLite database (`vault.db`), AI models, agents, and large archives read/write across **Windows, macOS, Linux, and Android** without hitting the 4 GiB file-size cap:

| Filesystem | Windows | macOS | Linux | Android OTG | >4 GB Files | Crash Journaling |
|---|---|---|---|---|---|---|
| **`exFAT` (Recommended)** | Native R/W | Native R/W | Native R/W (kernel 5.7+) | Native R/W | Yes | No *(always Safely Eject)* |
| **NTFS** | Native R/W | **Read-only** by default | Native R/W (`ntfs3`) | Limited | Yes | Yes |
| **FAT32** | Native R/W | Native R/W | Native R/W | Native R/W | **No (4 GiB cap — breaks ZIMs/GGUFs/ISOs)** | No |
| **APFS / ext4** | No | APFS only | ext4 only | No | Yes | Yes |

- **Use Partition Table `GPT` (GUID Partition Table):** Required for drives >2 TB and supported on all modern UEFI/OS platforms.
- **Use `128 KB` (`131072` bytes) Allocation Unit / Cluster Size (not default 1–4 MB):** Multi-TB OKV drives store both huge archives (`1–120 GB` ZIMs, GGUFs, Linux ISOs) *and* thousands of small files (`SOUL.md`, `SKILL.md`, Hermes source, notes, docs). Default 1–4 MB clusters waste several GB to slack space; `128 KB` preserves full NVMe sequential speeds while keeping small-file overhead tiny.
- **Keep the Volume Label Short (No Spaces):** e.g., `OKV-8TB` or `OKV-VAULT` so mount paths stay clean across Windows, macOS (`/Volumes/OKV-8TB`), and Linux (`/media/$USER/OKV-8TB`).

#### Quick Formatting Commands
```powershell
# Windows (Admin PowerShell) — DOUBLE-CHECK the drive letter before running!
Format-Volume -DriveLetter E -FileSystem exFAT -AllocationUnitSize 131072 -NewFileSystemLabel "OKV-VAULT"
```
```bash
# Linux — after creating a single GPT partition (/dev/sdX1) via parted/gparted
sudo mkfs.exfat -L OKV-VAULT -c 128K /dev/sdX1
```
- **macOS (Disk Utility):** View → Show All Devices → select physical disk → **Erase** → Scheme: **GUID Partition Map**, Format: **ExFAT**. *(Formatting on Windows or Linux first lets you explicitly lock the 128 KB cluster size.)*

#### Practical Best Practices for Cross-Platform Drives
1. **Always Safely Eject / Unmount:** Because `exFAT` is non-journaled, stop the OKV server (`Ctrl+C`) and eject cleanly before unplugging to protect `vault.db` and `.okv-state.json`. Periodically run `okv verify --dest <drive>` to catch bit rot, and keep the bundled PAR2 recovery tools (`MultiPar` / `par2cmdline`) handy.
2. **Linux Execute Permissions on `exFAT`:** `exFAT` does not store POSIX `chmod +x` bits. On Linux, launch with `bash okv-start-linux.sh` (or mount with `umask=000` / `fmask=0000`). macOS mounts `exFAT` executable by default so double-clicking `OKV-START-MACOS.command` works immediately.
3. **Bootable Linux ISOs (Ventoy vs. Dedicated Archive Drive):**
   - **Safest for 2–8 TB archive drives:** Keep your main SSD as a pure **GPT + `exFAT`** data drive (so unknown PC BIOS/UEFI firmware never writes to it), and flash a cheap **32–64 GB USB stick** with **Ventoy** (bundled in `software/apps/`) loaded with your Linux ISOs from `software/linux/`.
   - **All-in-one option:** Initializing a drive with **Ventoy** (GPT + `exFAT` default on Partition 1) lets a single drive both boot every ISO in `software/linux/` *and* hold `OfflineKnowledgeVault/` readable/writable across Windows, macOS, and Linux.
4. **Windows/Linux-Only Drives:** If you never need write access on macOS, **GPT + `NTFS`** adds crash journaling and remains readable on macOS (read-only) while working full read/write on Windows and Linux.

See **[docs/hardware.md](docs/hardware.md)** for SSD/enclosure recommendations, power budgets, and 3-2-1 backup guidelines.

---

## Portable Drive Layout (Windows + macOS + Linux + Fallback)

When the Setup Wizard (or `okv download` / `okv stage`) prepares a drive, it creates a self-contained offline vault:

```text
<DRIVE>/
├── OKV-START-WINDOWS.cmd       # Double-click on Windows -> dependency check + Machine Setup UI
├── OKV-START-WINDOWS.ps1       # PowerShell launcher with dependency diagnostics
├── OKV-START-MACOS.command     # Double-click on macOS (Apple Silicon Metal & Intel)
├── okv-start-linux.sh          # Run on Linux -> bash okv-start-linux.sh
├── OKV-ANDROID.apk             # Native Android 8–16+ USB-C Companion APK (SQLite FTS5, LAN share & 1-tap APK installs)
├── okv-start-android-termux.sh # Android Termux launcher for full Python OKV CLI, Server & MCP
├── index.html                  # Zero-install browser fallback (works over file://)
├── vault-data.js               # Embedded catalog + links + cadence metrics (no CORS)
├── vault.db                    # Pre-built SQLite3 + FTS5 relational database
├── library.xml                 # Kiwix library index (auto-built when .zim files exist)
├── README-DRIVE.md             # Printed/offline emergency boot instructions
├── catalog.yaml                # Machine-readable catalog snapshot
├── .okv-manifest.json          # Tracks selected items, kit, auto-update preference
├── .okv-state.json             # Installed versions, paths & SHA-256/MD5 hashes
├── app/okv/ & scripts/         # Portable Python toolkit (fallback if exe absent)
├── runtime/
│   ├── windows/                # okv*.exe, kiwix-serve.exe, llama-server.exe, sd-cli.exe, aria2c.exe
│   ├── macos/                  # kiwix-serve, llama-server (Metal/Intel), sd-cli, pmtiles
│   └── linux/                  # okv-linux-x86_64, kiwix-serve, llama-server, sd-cli, pmtiles
├── ai/
│   ├── *.gguf / image-gen/     # Stock + PirateFace Uncensored LLMs, FLUX/Z-Image/Qwen-Image, SigLIP2
│   ├── agents/                 # SOUL.md + 7 souls/, 18 domain SKILL.md packs, registry.json, mcp/okv_mcp_server.py
│   └── hermes/                 # Hermes Agent source, config.yaml (wired to MCP + llama-server) & launchers
├── software/
│   ├── home-assistant/         # HAOS x86-64, RPi5, RPi4, KVM QCOW2 & Android FOSS Minimal APK
│   ├── linux/                  # Ubuntu 26.04.1 LTS + Lubuntu/Mint/Void/Alpine/TinyCore/Arch/Tails/SystemRescue
│   ├── 3d-models/              # Thingi10K (10,000 STLs + preview PNGs), BOSL2, Gridfinity, KiCad 3D, FreeCAD/NASA/Voron
│   └── apps/                   # Top open-source Win/macOS/Linux/Android installers, OrcaSlicer, PrusaSlicer & APKs
├── reference/ medical/ survival/ maps/ books/ education/ tech/ ...
```

---

## Average Update Cadence & Persistent CI/CD

GitHub Actions keeps this repository persistently up to date following CI/CD best practices (least-privilege permissions, concurrency guards, schema validation gates, unit tests across Windows & Linux, and atomic commits):

| Workflow | Trigger | What it does |
|---|---|---|
| [`.github/workflows/ci.yml`](.github/workflows/ci.yml) | PRs & pushes | Validates `catalog.yaml` & kit sizes, runs `unittest` suite on **Ubuntu + Windows** (Python 3.11 & 3.12), builds `vault.db`, tests PDF/PNG/SVG export, builds `site/`, checks JS syntax |
| [`.github/workflows/freshness.yml`](.github/workflows/freshness.yml) | **Daily 06:17 UTC** + manual | Live-checks every publisher (metadata only), **auto-updates `catalog.yaml` to verified newer snapshots**, appends to `status/history.json`, recalculates `status/metrics.json` (real observed average update days), regenerates `STATUS.md` / `CATALOG.md` / `KITS.md` / `site/`, commits & deploys GitHub Pages |
| [`.github/workflows/pages.yml`](.github/workflows/pages.yml) | UI / catalog push | Builds & deploys the clean interactive GitHub Pages site (`actions/deploy-pages@v4`) |
| [`.github/workflows/release.yml`](.github/workflows/release.yml) | Git tags (`v*`) + manual | Matrix-builds standalone **Windows `.exe`** and **Linux `x86_64`** executables with PyInstaller, smoke-tests them, packages the portable Win+Linux starter zip & `SHA256SUMS.txt`, publishes GitHub Release |

See **[STATUS.md](STATUS.md)** or the live **[GitHub Pages Freshness & Cadence Dashboard](https://maximusmaximus.github.io/offline-knowledge-vault/#cadence)** for current observed average update intervals by category and repository.

---

## Building Standalone Executables Locally

```bash
pip install -r requirements-dev.txt    # installs pyinstaller + pytest
python scripts/build_binaries.py       # outputs dist/okv-<os>-x86_64[.exe], dist/okv-app-<os>-x86_64[.exe] & SHA256SUMS
```

---

## Documentation

| Document | Topic |
|---|---|
| [CATALOG.md](CATALOG.md) | Full generated table of all 379 sources, sizes, average update time & licenses |
| [KITS.md](KITS.md) | Exact contents and byte totals for the 2 GB, 64 GB, 256 GB, 1 TB, 4 TB & 8 TB kits |
| [STATUS.md](STATUS.md) | Live freshness report & observed average update intervals by category |
| [SCHEDULE.md](SCHEDULE.md) | Publisher cadences, monthly refresh calendar & pre-offline checklist |
| [docs/apps-and-fallback.md](docs/apps-and-fallback.md) | Windows/Linux apps, browser choice, zero-install fallback, setup wizard & plug-in auto-sync |
| [docs/ai-offline.md](docs/ai-offline.md) | Bundled GGUF AI models, Win/Linux `llama.cpp` harness & vault RAG grounding |
| [docs/ci-cd-and-pages.md](docs/ci-cd-and-pages.md) | Persistent auto-updating CI/CD, snapshot history metrics & enabling GitHub Pages |
| [docs/search-and-serve.md](docs/search-and-serve.md) | Serving ZIMs via `kiwix-serve`, Kolibri, Recoll, `ripgrep-all` & port map |
| [docs/maps.md](docs/maps.md) | Offline maps: Protomaps PMTiles, Geofabrik, Organic Maps & OsmAnd |
| [docs/hardware.md](docs/hardware.md) | USB/SSD selection, exFAT vs FAT32, power & 3-2-1 backup notes |
| [docs/integrity.md](docs/integrity.md) | Checksum verification, `.okv-state.json` & bit-rot testing |
| [docs/licensing.md](docs/licensing.md) | Dataset licenses & redistribution notes |
| [docs/sources-notes.md](docs/sources-notes.md) | Publisher quirks & verification methodology |

---

## License

All scripts, application code, web UI, and documentation are licensed under the **MIT License** ([LICENSE](LICENSE)). **Every external dataset and AI model retains its own license**, recorded per entry in `catalog.yaml`. See [docs/licensing.md](docs/licensing.md) before redistributing downloaded bundles.
