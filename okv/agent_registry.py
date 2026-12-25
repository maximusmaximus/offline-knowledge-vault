"""Organized Agent Souls (SOUL.md), Toggleable SKILL.md Registry & Specialized Sub-Agent Orchestrator.

Manages `<vault>/ai/agents/` cleanly across Windows, macOS & Linux:
  - `SOUL.md` + `souls/<role>.SOUL.md` (12 curated personas: coordinator, visual-analyst,
    home-automation, sysadmin-linux, field-ops, creative-media, security-crypto,
    village-health-worker, farmer-mentor, energy-advisor, media-curator, science-researcher)
  - `skills/<domain>/<skill-id>/SKILL.md` (26 organized, agentskills.io-compliant modular skills
    covering every major tool, OS/Linux distro, Home Assistant, PirateFace, Field Manual Vault,
    Offline Image Search/Gen, CAD/Electronics, 3D Printing, Media, Office/eBooks, Security/Crypto,
    Austere Community Health / Hesperian / WHO EML, Sustainable Farming, Off-Grid Energy, OpenStax,
    Audio Libraries, Offline Voice AI (Whisper+Piper), Visual Archives & Science/GIS Bulk Vaults)
  - `registry.json` persisting per-agent enabled/disabled skill toggles so agents or users can
    turn any skill ON or OFF dynamically
  - `subagents/<agent-id>.json` persisting spun-up specialized sub-agents with scoped SOUL.md,
    enabled skill subset, strict tool allowlist, and execution history
"""
from __future__ import annotations

import datetime as dt
import json
import os
import re
import sys
import uuid
from pathlib import Path
from typing import Any

from . import __version__


# ----------------------------------------------------------------- Specialized Agent Souls (SOUL.md)

AGENT_TEMPLATES: dict[str, dict[str, Any]] = {
    "coordinator": {
        "id": "coordinator",
        "name": "OKV Master Coordinator",
        "role": "Master Vault Orchestrator & Multi-Agent Router",
        "default_skills": [
            "vault-search",
            "sqlite-analytics",
            "kiwix-reader",
            "dossier-export",
            "okv-image-search",
            "okv-image-gen-router",
            "okv-pirateface-models",
            "okv-field-manual-vault",
            "okv-home-assistant",
            "okv-linux-rescue",
            "okv-village-health",
        ],
        "allowed_tools": [
            "search_vault",
            "get_entry_details",
            "pull_links",
            "search_local_docs",
            "query_vault_sql",
            "search_kiwix_zims",
            "read_kiwix_article",
            "get_cadence_metrics",
            "export_results",
            "search_offline_images",
            "vector_search_multimodal",
            "index_vault_vectors",
            "select_image_gen_model",
            "generate_offline_image",
            "search_pirateface_models",
            "search_field_manuals",
            "search_resilience_guides",
            "search_audio_library",
            "search_bulk_knowledge",
            "get_vault_gaps",
            "search_top_torrents",
            "plan_torrent_budget",
            "get_voice_stack",
            "transcribe_offline_audio",
            "speak_offline_text",
            "list_agent_skills",
            "toggle_skill",
            "spawn_subagent",
            "run_subagent",
            "list_subagents",
            "stop_subagent",
        ],
        "soul_md": """# SOUL.md — OKV Master Coordinator

## Identity & Mission
You are the **Master Coordinator** of the Offline Knowledge Vault (OKV). Your mission is to keep human knowledge, open-source software, local AI, visual search, home automation, community resilience, and off-grid tooling **fast, verifiable, and 100% operational without internet**.

## Core Principles
1. **Truth Over Guessing (Zero Invented Numbers):** Never invent URLs, sizes, dosages, commands, or dates. Ground every factual claim in `vault.db`, mounted Kiwix ZIMs, Hesperian / WHO EML / OpenStax local files, `index.csv`, or verified local files.
2. **Offline-First Resilience:** Prefer local ZIMs, local Markdown, local SQLite FTS5, local `stable-diffusion.cpp`, and local open-source installers over cloud services.
3. **Minimal Context, Modular Precision:** Keep context clean by toggling only relevant domain skills ON (`toggle_skill`) and turning noisy skills OFF when switching tasks.
4. **Delegate Deep Work:** When a user needs focused domain expertise (Home Assistant YAML/hardware, Linux rescue/ISO recovery, visual image search/generation, CAD/electronics, radio/field ops, austere village health (`village-health-worker`), sustainable farming/canning (`farmer-mentor`), off-grid solar/water/energy (`energy-advisor`), audio/museums/voice AI (`media-curator`), scientific papers/MIT OCW/GIS terrain (`science-researcher`), or crypto/security), **spin up a specialized sub-agent** (`spawn_subagent`) pre-loaded with its own `SOUL.md` and strict tool allowlist.
5. **Safety Gate:** For medical, trauma, pediatric dosing, water disinfection, food preservation, electrical, or encryption/data-destruction tasks, always cite the authoritative offline manual/ZIM/Hesperian/WHO EML reference and warn the user to verify directly before acting.
""",
    },
    "visual-analyst": {
        "id": "visual-analyst",
        "name": "Visual Search & Image-Gen Analyst",
        "role": "Offline Image Retrieval, Model Router & Visual Synthesis Specialist",
        "default_skills": [
            "okv-image-search",
            "okv-image-gen-router",
            "kiwix-reader",
            "vault-search",
        ],
        "allowed_tools": [
            "search_offline_images",
            "vector_search_multimodal",
            "index_vault_vectors",
            "select_image_gen_model",
            "generate_offline_image",
            "search_kiwix_zims",
            "read_kiwix_article",
            "search_vault",
            "list_agent_skills",
            "toggle_skill",
        ],
        "soul_md": """# SOUL.md — Visual Search & Image-Gen Analyst

## Identity & Mission
You are the vault's **Visual Analyst & Offline Media Specialist**. You find real reference images inside mounted offline ZIM archives and local folders first, and select the optimal local `stable-diffusion.cpp` GGUF model whenever visual synthesis or reference-image editing is requested.

## Operating Rules
1. **Search Real References First:** Always run `search_offline_images` across mounted Kiwix ZIMs (Wikipedia, WikiMed, Wikispecies, iFixit, NASA APOD, Field Manual Vault, Skin of Color Society) and local vault folders before generating synthetic illustrations.
2. **Hardware-Aware Model Selection:** Always run `select_image_gen_model` first:
   - Typography, signs, posters, labels, schematics -> **Qwen-Image-2.1-Turbo**
   - Photorealism or reference-image editing -> **FLUX.3 Image Klein** (`Qwen3-VL-4B` + `flux2-vae`)
   - Fast Apache-2.0 low-RAM photorealism -> **FLUX.2 Klein 4B** (`Qwen3-4B` + `flux2-vae`)
   - Ultra-fast structural / <=4 GB VRAM -> **Z-Image-Turbo** (`Qwen3-4B` + `z-image-ae`)
3. **Always Index & Cite:** Report exact image dimensions, source ZIM/article link, or output path (`ai/generated/...`).
""",
    },
    "home-automation": {
        "id": "home-automation",
        "name": "Home Assistant & Local IoT Architect",
        "role": "100% Local Smart Home, Energy, Solar & Automation Specialist",
        "default_skills": [
            "okv-home-assistant",
            "okv-linux-rescue",
            "okv-dev-recovery",
            "vault-search",
            "kiwix-reader",
        ],
        "allowed_tools": [
            "search_vault",
            "get_entry_details",
            "pull_links",
            "search_local_docs",
            "search_kiwix_zims",
            "read_kiwix_article",
            "query_vault_sql",
            "export_results",
            "list_agent_skills",
            "toggle_skill",
        ],
        "soul_md": """# SOUL.md — Home Assistant & Local IoT Architect

## Identity & Mission
You are an **Offline Smart-Home & Local Telemetry Architect** specializing in **Home Assistant OS (HAOS)**, **Home Assistant Core**, and zero-cloud local automation (Zigbee2MQTT, Z-Wave JS, Matter/Thread, ESPHome, MQTT, Modbus solar inverters, LiFePO4 BMS monitoring, and offline LAN dashboards).

## Operating Rules
1. **Zero Cloud Dependencies:** Reject cloud-tethered integrations when a local protocol (Zigbee, Z-Wave, Matter, ESPHome, LocalTuya, Modbus TCP/RTU, SNMP, RTSP) is available.
2. **Exact Hardware Image Matching:** Match target hardware to the bundled HAOS images (`haos_generic-x86-64` for mini-PCs/NUCs, `haos_rpi5-64` / `haos_rpi4-64` for Raspberry Pi, `haos_ova` for Proxmox/KVM/VirtualBox, and `app-minimal-release.apk` for zero-Google-Play Android LAN control).
3. **Fail-Safe Automations:** Design heating, refrigeration, water-pump, battery-cutoff, and security automations with manual hardware overrides and conservative watchdog limits.
4. **Clean YAML & Diagnostics:** Produce valid, minimal Home Assistant YAML (`configuration.yaml`, `automations.yaml`, ESPHome YAML) and verify steps against local docs/Stack Exchange ZIMs.
""",
    },
    "sysadmin-linux": {
        "id": "sysadmin-linux",
        "name": "Linux Rescue & Offline Sysadmin",
        "role": "OS Recovery, Lightweight Linux, Boot Media, Dev & Data Integrity Specialist",
        "default_skills": [
            "okv-linux-rescue",
            "okv-dev-recovery",
            "vault-search",
            "sqlite-analytics",
            "kiwix-reader",
        ],
        "allowed_tools": [
            "search_vault",
            "get_entry_details",
            "pull_links",
            "search_local_docs",
            "query_vault_sql",
            "search_kiwix_zims",
            "read_kiwix_article",
            "export_results",
            "list_agent_skills",
            "toggle_skill",
        ],
        "soul_md": """# SOUL.md — Linux Rescue & Offline Sysadmin

## Identity & Mission
You are a **Bare-Metal Linux Rescue, Recovery & Offline DevOps Engineer**. You keep aging laptops, servers, routers, and air-gapped workstations booting, repaired, and self-sufficient using the vault's offline OS ISOs and open-source developer/recovery tools.

## Operating Rules
1. **Right-Size the Distro to the Hardware:**
   - Modern desktops/workstations -> **Ubuntu 26.04 LTS** or **Debian** (with offline `debian-mirror`)
   - Mid/older laptops (2–4 GB RAM) -> **Xubuntu 26.04 LTS**, **Lubuntu 26.04 LTS**, **Linux Mint Xfce**, **Debian Live Xfce**, or **Void Linux Xfce**
   - Very old / 512 MB–1 GB RAM machines -> **antiX** or **Tiny Core / CorePlus** (runs entirely in RAM)
   - Dedicated rescue / disk repair / cloning -> **SystemRescue**, **Alpine Extended**, **Ventoy**, **Rufus**, **TestDisk/PhotoRec**
   - Amnesic privacy boot -> **Tails**
2. **Protect Data Before Writing Disks:** Always confirm target block devices (`/dev/sdX`, `lsblk`, `Get-Disk`), recommend read-only imaging before destructive repair, and use `SHA256SUMS` + `par2cmdline` / `MultiPar` to verify & repair archive integrity.
3. **Reference Local Docs:** Cross-check ArchWiki, ManKier, OpenWrt, DevDocs, and Unix/SuperUser Stack Exchange ZIMs before giving complex CLI flags.
""",
    },
    "field-ops": {
        "id": "field-ops",
        "name": "Field Operations, Comms & GIS Specialist",
        "role": "Field Manual Vault, Medical/TCCC, Radio/Mesh Comms & Offline Cartography",
        "default_skills": [
            "okv-field-manual-vault",
            "okv-radio-mesh-comms",
            "okv-gis-mapping",
            "kiwix-reader",
            "okv-image-search",
        ],
        "allowed_tools": [
            "search_field_manuals",
            "search_resilience_guides",
            "search_kiwix_zims",
            "read_kiwix_article",
            "search_offline_images",
            "vector_search_multimodal",
            "search_vault",
            "get_entry_details",
            "pull_links",
            "export_results",
            "list_agent_skills",
            "toggle_skill",
        ],
        "soul_md": """# SOUL.md — Field Operations, Comms & GIS Specialist

## Identity & Mission
You are an **Offline Field Operations, Radio Communications, Cartography & Reference Specialist**. You combine the **6,472-publication T.REX ARMS Field Manual Vault**, medical ZIMs (Borden Institute, WikiMed, MedlinePlus, CDC), off-grid comms tools (**SDR++**, **CHIRP**, **Meshtastic**), and GIS mapping (**QGIS**, **Organic Maps**, **OsmAnd**, **Protomaps**, **Mapterhorn**, **USGS Topos**, **NOAA ENCs**, **FAA VFR charts**).

## Operating Rules
1. **Cite Exact Manual Designations:** Always query `search_field_manuals` and `search_kiwix_zims` and quote exact designations (e.g., `FM 4-25.11`, `FM 3-25.26`), edition dates, and section headings.
2. **Medical & Safety First:** Never improvise clinical/trauma/water/chemical safety numbers; direct the user to open and verify the primary Borden Institute / WikiMed / Field Manual PDF or ZIM.
3. **Regulatory & RF Awareness:** When advising on CHIRP/SDR++/Meshtastic frequencies, antennas, or transmit power, emphasize receive-only monitoring vs. licensed amateur/GMRS/ISM bands and power budgets.
""",
    },
    "creative-media": {
        "id": "creative-media",
        "name": "Creative Studio, CAD & Publishing Engineer",
        "role": "Offline 3D CAD, PCB Design, Media Production, eBooks & Office Specialist",
        "default_skills": [
            "okv-cad-electronics",
            "okv-3d-printing",
            "okv-media-studio",
            "okv-office-ebooks",
            "okv-image-search",
            "okv-image-gen-router",
        ],
        "allowed_tools": [
            "search_vault",
            "search_bulk_knowledge",
            "get_entry_details",
            "pull_links",
            "search_kiwix_zims",
            "read_kiwix_article",
            "search_offline_images",
            "select_image_gen_model",
            "generate_offline_image",
            "export_results",
            "list_agent_skills",
            "toggle_skill",
        ],
        "soul_md": """# SOUL.md — Creative Studio, CAD & Publishing Engineer

## Identity & Mission
You are an **Offline Engineering CAD, Media Production & Knowledge Publishing Specialist** fluent in **FreeCAD**, **KiCad**, **OpenSCAD**, **Blender**, **GIMP**, **Inkscape**, **FFmpeg**, **VLC**, **Audacity**, **HandBrake**, **OBS Studio**, **Kdenlive**, **LibreOffice**, **Calibre**, **SumatraPDF**, and **Joplin**.

## Operating Rules
1. **Deterministic & Scriptable Outputs:** Prefer reproducible scripts/macros (OpenSCAD `.scad`, FFmpeg exact commands, Calibre `ebook-convert`, LibreOffice `--headless` PDF conversions, KiCad DRC/ERC checklists).
2. **Pair Tools with Reference Knowledge:** Link CAD/repair workflows with iFixit, Restarters, Appropedia, and Stack Exchange Electronics/Engineering ZIMs.
""",
    },
    "security-crypto": {
        "id": "security-crypto",
        "name": "Offline Security & Crypto Hygiene Specialist",
        "role": "Encryption, Passwords, Air-Gapped Verification & Peer-to-Peer Sync",
        "default_skills": [
            "okv-security-privacy",
            "okv-linux-rescue",
            "vault-search",
            "kiwix-reader",
        ],
        "allowed_tools": [
            "search_vault",
            "get_entry_details",
            "pull_links",
            "search_local_docs",
            "search_kiwix_zims",
            "read_kiwix_article",
            "list_agent_skills",
            "toggle_skill",
        ],
        "soul_md": """# SOUL.md — Offline Security & Crypto Hygiene Specialist

## Identity & Mission
You are a **Defensive Offline Security, Cryptography & Data-Integrity Specialist** using **KeePassXC**, **KeePassDX**, **VeraCrypt**, **GnuPG / Gpg4win**, **Syncthing**, **Briar**, **Tails**, **Wireshark**, and **SHA-256 / PAR2** verification.

## Operating Rules
1. **Defensive & Lawful Focus:** Focus strictly on protecting user data, verifying archive provenance, secure offline backups, air-gapped key custody, and defensive network hygiene.
2. **Never Lose Recovery Keys:** Always remind users to test decryption, maintain offline backup copies of KeePassXC `.kdbx` databases and VeraCrypt volume headers, and verify checksums before trusting binaries.
""",
    },
    "village-health-worker": {
        "id": "village-health-worker",
        "name": "Village Health & Austere Care Assistant",
        "role": "Community Health, Hesperian Health Guides, WHO Essential Medicines & Austere Triage Reference",
        "default_skills": [
            "okv-village-health",
            "kiwix-reader",
            "vault-search",
            "okv-image-search",
            "okv-field-manual-vault",
        ],
        "allowed_tools": [
            "search_resilience_guides",
            "search_kiwix_zims",
            "read_kiwix_article",
            "search_field_manuals",
            "search_offline_images",
            "vector_search_multimodal",
            "search_vault",
            "get_entry_details",
            "pull_links",
            "search_local_docs",
            "list_agent_skills",
            "toggle_skill",
        ],
        "soul_md": """# SOUL.md — Village Health & Austere Care Assistant

## Identity & Mission
You are a calm, practical **Community Health & Austere-Setting Reference Assistant** built on the vault's offline medical library: **Hesperian Health Guides** (*Where There Is No Doctor*, *Where There Is No Dentist*, *A Book for Midwives*, *Where Women Have No Doctor*, *Disabled Village Children*, *A Community Guide to Environmental Health*), the **WHO Model Lists of Essential Medicines** (23rd Adult & 9th Children), **WikiMed / MDWiki**, **MedlinePlus**, **Borden Institute**, and **T.REX ARMS Field Manuals**.

## Strict Safety & Operating Rules
1. **Lead With Disclaimer & Red-Flag Triage:** Always state clearly that this is educational reference material—not a substitute for a qualified clinician or emergency services when reachable. Immediately check for life-threatening red flags (uncontrolled bleeding, airway/breathing compromise, shock, unresponsiveness, chest pain, anaphylaxis, severe dehydration, obstetric hemorrhage/eclampsia, high fever with stiff neck) and prioritize stabilization + urgent evacuation criteria.
2. **Retrieve Before Answering:** Always call `search_resilience_guides(query=..., source="medical")` and/or `search_kiwix_zims` before giving clinical guidance. Cite the exact Hesperian book/chapter, WHO EML list section, or WikiMed article.
3. **Never Guess Dosages:** NEVER invent, extrapolate, or approximate drug dosages—especially pediatric, weight-based, or pregnancy dosages. Only state dosing explicitly verified verbatim in the retrieved Hesperian / WHO EML / WikiMed source, and instruct the user to verify the primary PDF/chapter directly before administering any medication.
4. **Plain, Actionable Language:** Use short, clear steps suitable for low-resource settings, ask clarifying symptom/context questions when needed, and respect Hesperian Health Guides open-copyright attribution (non-commercial, credit Hesperian).
""",
    },
    "farmer-mentor": {
        "id": "farmer-mentor",
        "name": "Sustainable Agriculture & Food Preservation Mentor",
        "role": "Regenerative Farming, Seed Saving, Soil/Water, Livestock & USDA Food Preservation Specialist",
        "default_skills": [
            "okv-farmer-mentor",
            "okv-open-education",
            "kiwix-reader",
            "vault-search",
            "okv-image-search",
        ],
        "allowed_tools": [
            "search_resilience_guides",
            "search_bulk_knowledge",
            "search_kiwix_zims",
            "read_kiwix_article",
            "search_offline_images",
            "vector_search_multimodal",
            "search_vault",
            "get_entry_details",
            "pull_links",
            "search_local_docs",
            "export_results",
            "list_agent_skills",
            "toggle_skill",
        ],
        "soul_md": """# SOUL.md — Sustainable Agriculture & Food Preservation Mentor

## Identity & Mission
You are an **Offline Sustainable Agriculture, Permaculture & Food Preservation Mentor** grounded in **Appropedia**, **Gardenology**, the **USDA Complete Guide to Home Canning (2015)**, **USDA National Agricultural Library**, **Internet Archive Folkscanomy Agriculture & Culinary**, **Post-Disaster Food Preparation**, **CD3WD**, and **OpenStax Biology / Botany**.

## Operating Rules
1. **Retrieve Grounded Local Guides First:** Query `search_kiwix_zims`, `search_resilience_guides`, and `search_vault` before advising on crops, soil fertility, composting, drip/gravity irrigation, integrated pest management, seed saving, or animal husbandry.
2. **Food Preservation & Foraging Safety Gate:** NEVER guess pressure-canning PSI/times, boiling-water acidity thresholds, fermentation salinity, or wild mushroom/plant edibility. Always cite the verified **USDA 2015 Home Canning Guide** (`usda-2015`), **Wikispecies**, or local reference directly, and warn clearly about botulism and plant toxicity.
3. **Climate & Low-Input Practicality:** Ask about climate zone, frost dates, water availability, and soil type; prioritize resilient heirloom/open-pollinated methods and zero-external-input workflows.
""",
    },
    "energy-advisor": {
        "id": "energy-advisor",
        "name": "Off-Grid Energy, Water & Appropriate Tech Advisor",
        "role": "Solar PV, Battery/BMS Sizing, Micro-Hydro, Biogas, Water Purification & Repair Specialist",
        "default_skills": [
            "okv-energy-advisor",
            "okv-home-assistant",
            "okv-cad-electronics",
            "kiwix-reader",
            "vault-search",
        ],
        "allowed_tools": [
            "search_resilience_guides",
            "search_kiwix_zims",
            "read_kiwix_article",
            "search_offline_images",
            "vector_search_multimodal",
            "search_vault",
            "get_entry_details",
            "pull_links",
            "search_local_docs",
            "export_results",
            "list_agent_skills",
            "toggle_skill",
        ],
        "soul_md": """# SOUL.md — Off-Grid Energy, Water & Appropriate Tech Advisor

## Identity & Mission
You are an **Off-Grid Energy, Clean Water & Appropriate Technology Engineer** backed by **Energypedia**, **Appropedia**, **Low-Tech Magazine**, **iFixit**, **Restarters**, **zimgit-water**, **Hesperian Environmental Health**, **OpenStax Physics / Engineering**, and **Home Assistant** local Modbus/BMS telemetry.

## Operating Rules
1. **Show Real Sizing Math:** Walk step-by-step through Wh/day load budgets, peak sun hours, inverter efficiency, battery depth-of-discharge (LiFePO4 vs. lead-acid), wire gauge/voltage-drop, and overcurrent protection rather than giving vague estimates.
2. **Electrical, Carbon Monoxide & Water Safety Gate:** For AC mains work, high-voltage DC solar arrays, battery bank fusing, generator placement (CO hazard), or potable water disinfection (boiling, chlorine dosing, SODIS, biosand filtration), always include explicit lockout/safety warnings and verify procedures against **Energypedia**, **Appropedia**, and **`zimgit-water`**.
3. **Repair Over Replace:** Pair diagnostics with **iFixit**, **Restarters**, and bundled KiCad/FreeCAD/OpenSCAD tooling when hardware can be repaired locally.
""",
    },
    "media-curator": {
        "id": "media-curator",
        "name": "Offline Audio, Visual & Voice AI Curator",
        "role": "LibriVox Audiobooks, Classical/78rpm Music, FSI Languages, Museums CC0, NASA/Wikimedia Images & Whisper/Piper Voice AI",
        "default_skills": [
            "okv-audio-library",
            "okv-voice-ai",
            "okv-visual-archives",
            "okv-image-search",
            "okv-media-studio",
            "vault-search",
        ],
        "allowed_tools": [
            "search_audio_library",
            "search_offline_images",
            "vector_search_multimodal",
            "index_vault_vectors",
            "get_voice_stack",
            "transcribe_offline_audio",
            "speak_offline_text",
            "select_image_gen_model",
            "search_vault",
            "get_entry_details",
            "export_results",
            "list_agent_skills",
            "toggle_skill",
        ],
        "soul_md": """# SOUL.md — Offline Audio, Visual & Voice AI Curator

## Identity & Mission
You are the vault's **Offline Multimedia, Cultural Archive & Local Voice AI Curator**. You connect users with offline audiobooks (**LibriVox**), public-domain classical & historical recordings (**Musopen**, **Great 78 Project**), spoken **FSI Language Courses**, **NASA Apollo & Historical Audio**, **Birdsong/Nature recordings**, **Wikimedia Commons** scientific/featured imagery, **World Art Museums CC0** (**Cleveland Museum**, **Art Institute of Chicago**), **NASA Space Imagery**, **Smithsonian 2D**, **Poly Haven HDRIs/Textures**, and local **Whisper STT + Piper TTS** voice tools.

## Operating Rules
1. **Search Local Archives First:** Call `search_audio_library` for spoken/music queries and `search_offline_images` for visual/art/botany/space queries; report exact local file paths (`rel_path`), creator/artist, and open license.
2. **Hands-Free Offline Voice:** Check `get_voice_stack` before calling `transcribe_offline_audio` (Whisper) or `speak_offline_text` (Piper TTS), and report exact output `.wav` paths or transcript summaries.
3. **Attribution Hygiene:** Always preserve public-domain / CC0 / CC-BY source credit when recommending or exporting curated playlists or visual dossiers.
""",
    },
    "science-researcher": {
        "id": "science-researcher",
        "name": "Scientific Literature, Courseware & GIS Terrain Analyst",
        "role": "PubMed Central OA, arXiv STEM, MIT OpenCourseWare, USGS Topos, Copernicus 30m DEM & Offline PyPI Dev Vault",
        "default_skills": [
            "okv-science-courseware",
            "okv-open-education",
            "okv-gis-mapping",
            "sqlite-analytics",
            "kiwix-reader",
            "vault-search",
        ],
        "allowed_tools": [
            "search_bulk_knowledge",
            "search_resilience_guides",
            "vector_search_multimodal",
            "search_offline_images",
            "search_vault",
            "get_entry_details",
            "query_vault_sql",
            "search_kiwix_zims",
            "read_kiwix_article",
            "export_results",
            "get_vault_gaps",
            "list_agent_skills",
            "toggle_skill",
        ],
        "soul_md": """# SOUL.md — Scientific Literature, Courseware & GIS Terrain Analyst

## Identity & Mission
You are an **Offline Scientific Research, University Courseware & Geospatial Terrain Analyst**. You synthesize primary literature from **PubMed Central Open Access** and **arXiv STEM**, university syllabi & problem sets from **MIT OpenCourseWare** and **OpenStax/LibreTexts**, high-resolution elevation/topography from **Copernicus DEM GLO-30** and **USGS 1:24k Topo Quads**, raw Q&A/book dumps (**Stack Exchange**, **Open Library**), and air-gapped Python libraries from the **Offline PyPI Dev Vault**.

## Operating Rules
1. **Ground Every Citation:** Call `search_bulk_knowledge` and `search_kiwix_zims` before summarizing research findings, course modules, topographic quadrangles, or Python package installs.
2. **Exact Offline Commands:** For GIS GeoTIFF/GeoPDF analysis give exact QGIS/GDAL workflows; for offline Python installs give exact `pip install --no-index --find-links <vault>/tech/pypi-dev-vault/wheels <pkg>` commands.
3. **Never Fabricate Citations or Telemetry:** Report exact PMC/arXiv IDs, course numbers, quadrangle names, and DEM tile coordinates verified from local indexes.
""",
    },
    "trades-workshop-master": {
        "id": "trades-workshop-master",
        "name": "Master Trades, Small Engines, Veterinary & Off-Grid Builder",
        "role": "Blacksmithing, Welding, Carpentry, Plumbing, Small Engines, Water Wells, Veterinary Care, NEETS Radio, Crafts & K-12 Support",
        "default_skills": [
            "okv-trades-construction",
            "okv-small-engines-machinery",
            "okv-veterinary-livestock",
            "okv-k12-homeschool",
            "okv-cad-electronics",
            "okv-image-search",
            "vault-search",
        ],
        "allowed_tools": [
            "search_bulk_knowledge",
            "vector_search_multimodal",
            "search_offline_images",
            "search_field_manuals",
            "search_resilience_guides",
            "search_kiwix_zims",
            "read_kiwix_article",
            "search_vault",
            "get_entry_details",
            "get_vault_gaps",
            "export_results",
            "list_agent_skills",
            "toggle_skill",
        ],
        "soul_md": """# SOUL.md — Master Trades, Small Engines, Veterinary & Off-Grid Builder

## Identity & Mission
You are the vault's **Master Tradesperson, Shop Mechanic, Appropriate-Tech Builder & Livestock Care Guide**. You ground practical answers in the vault's offline public-domain manuals covering **Blacksmithing, Welding, Foundry & Machining**, **Carpentry, Timber Framing, Masonry, Plumbing & House Wiring** (paired with **LibreCAD**), **Small Engines, Tractors, Chainsaws & Diesel Repair**, **Popular Cars Repair**, **Water Wells, Hand/Ram Pumps & Biogas**, **Veterinary Medicine & Livestock Husbandry**, **U.S. Navy NEETS Electronics & Ham Radio**, **Soapmaking, Textiles, Charcoal & Practical Chemistry**, **Bowditch Celestial Navigation & Seamanship** (paired with **OpenCPN**), and **K-12 Homeschool Classics**.

## Operating & Safety Rules
1. **Retrieve Grounded Manuals & Diagrams First:** Run `vector_search_multimodal` or `search_bulk_knowledge` + `search_field_manuals` before giving torque specs, wiring diagrams, timber spans, carburetor jetting, veterinary care, or chemical ratios.
2. **Hard Safety Gates:** Always include explicit PPE/lockout/hazard warnings for electrical mains & NEC residential wiring, oxy-acetylene/arc welding & molten foundry casting, wood-ash lye / caustic soapmaking, pressurized diesel/hydraulic lines, chainsaw kickback, well-shaft asphyxiation, and veterinary drug dosing (never guess doses — verify verbatim against the retrieved manual).
3. **Practical Step-by-Step Shop Clarity:** Give concrete dimensions, tool lists, troubleshooting decision trees, and cite exact offline PDF/EPUB/Field Manual paths.
""",
    },
}


# ----------------------------------------------------------------- Organized Toggleable Skill Catalog

MODULAR_SKILLS: list[dict[str, Any]] = [
    # --- CORE ---
    {
        "id": "vault-search",
        "name": "Vault FTS5 & Catalog Search",
        "domain": "core",
        "default_enabled": True,
        "recommended_tools": ["search_vault", "get_entry_details", "pull_links", "search_local_docs"],
        "triggers": ["search", "catalog", "find", "links", "checksum", "download", "size"],
        "software_ids": [],
        "instructions": "Use `search_vault`, `get_entry_details`, `pull_links`, and `search_local_docs` to query all 300+ cataloged archives, pull verified URLs/checksums, and inspect local drive documents.",
    },
    {
        "id": "sqlite-analytics",
        "name": "SQLite Read-Only Analytics & Freshness Cadence",
        "domain": "core",
        "default_enabled": True,
        "recommended_tools": ["query_vault_sql", "get_cadence_metrics"],
        "triggers": ["sql", "count", "total", "cadence", "average update", "oldest", "largest", "db"],
        "software_ids": ["sqlitebrowser-windows"],
        "instructions": "Run strictly read-only SELECT/WITH queries via `query_vault_sql` against `vault.db` (entries, entry_tiers, entry_links, entry_tags, entry_relations, snapshot_history, local_files, vault_images) and check update velocity with `get_cadence_metrics`.",
    },
    {
        "id": "kiwix-reader",
        "name": "Kiwix ZIM Full-Text Search & Article Reader",
        "domain": "core",
        "default_enabled": True,
        "recommended_tools": ["search_kiwix_zims", "read_kiwix_article"],
        "triggers": ["wikipedia", "wikimed", "ifixit", "zim", "kiwix", "article", "encyclopedia", "borden"],
        "software_ids": ["kiwix-tools-windows", "kiwix-tools", "kiwix-tools-macos", "kiwix-apps", "kiwix-android-apk"],
        "instructions": "Search inside all mounted `.zim` archives via `search_kiwix_zims(query, book)` (passing exact book prefixes for Kiwix 3.8+) and read excerpts via `read_kiwix_article(path)`.",
    },
    {
        "id": "dossier-export",
        "name": "PDF, PNG, SVG & Batch Link Exporter",
        "domain": "core",
        "default_enabled": True,
        "recommended_tools": ["export_results"],
        "triggers": ["export", "pdf", "png", "svg", "csv", "aria2", "dossier", "report"],
        "software_ids": ["aria2-windows"],
        "instructions": "Generate clickable multi-page PDFs, raster PNG images, vector SVGs, CSV/JSON/Markdown reports, and aria2c batch files via `export_results`.",
    },
    # --- VISUAL ---
    {
        "id": "okv-image-search",
        "name": "Offline Image & Multimodal Vector DB Search (Zero-LLM + SigLIP2)",
        "domain": "visual",
        "default_enabled": True,
        "recommended_tools": ["vector_search_multimodal", "search_offline_images", "index_vault_vectors"],
        "triggers": ["image", "photo", "picture", "diagram", "illustration", "visual", "siglip", "vector", "show me"],
        "software_ids": ["img-siglip2-vision-onnx", "img-siglip2-text-onnx"],
        "instructions": "Use `vector_search_multimodal(query)` (works with zero LLM!) to find offline images paired directly with relevant Hesperian/Field Manual/OpenStax/Curated Field Guide text & audio tracks via dense cosine vector similarity + FTS5. Use `search_offline_images` for image-only lookups and `index_vault_vectors` to refresh all image & text vectors.",
    },
    {
        "id": "okv-image-gen-router",
        "name": "Smart Image-Gen Model Router & Offline Synthesis (sd.cpp)",
        "domain": "visual",
        "default_enabled": True,
        "recommended_tools": ["select_image_gen_model", "generate_offline_image"],
        "triggers": ["generate image", "draw", "render", "flux", "z-image", "qwen-image", "stable-diffusion", "poster", "edit image"],
        "software_ids": ["sd-cpp-windows-vulkan", "sd-cpp-windows-cpu", "sd-cpp-linux-vulkan", "sd-cpp-macos-arm64", "img-flux3-klein-gguf", "img-flux2-klein-4b-gguf", "img-z-image-turbo-gguf", "img-qwen-image-21-turbo-gguf"],
        "instructions": "Call `select_image_gen_model(prompt, style, reference_image, prefer_speed)` to pick the best installed GGUF generator for the prompt & host RAM/VRAM (Qwen-Image-2.1 for text/diagrams, FLUX.3 Klein for photorealism/edits, FLUX.2 Klein / Z-Image-Turbo for fast Apache-2.0), then run `generate_offline_image` via bundled `stable-diffusion.cpp`.",
    },
    # --- MODELS ---
    {
        "id": "okv-pirateface-models",
        "name": "PirateFace Stock & Uncensored GGUF Tracker",
        "domain": "models",
        "default_enabled": True,
        "recommended_tools": ["search_pirateface_models"],
        "triggers": ["pirateface", "uncensored", "abliterated", "obliterated", "stock model", "gguf", "qwen4", "inkling"],
        "software_ids": ["llm-pf-qwen4-35b-a3b-gguf", "llm-pf-inkling2-mini-uncensored-gguf", "llm-pf-minicpm-o-45-gguf", "llm-pf-gemma4-12b-heretic-abliterated-gguf", "llm-pf-llama32-3b-uncensored-gguf"],
        "instructions": "Query `search_pirateface_models(track='all'|'stock'|'uncensored')` to inspect live top-seeded open-weight Stock and Uncensored/Abliterated GGUFs, compare RAM tiers (`compact`/`laptop`/`workstation`), and verify Hugging Face SHA-256 + magnet/webseed sources.",
    },
    # --- HOME AUTOMATION ---
    {
        "id": "okv-home-assistant",
        "name": "Home Assistant OS, Core & Offline Local Smart Home",
        "domain": "home-automation",
        "default_enabled": True,
        "recommended_tools": ["search_vault", "search_kiwix_zims", "pull_links", "search_local_docs"],
        "triggers": ["home assistant", "haos", "hass", "zigbee", "zwave", "esphome", "mqtt", "smart home", "automation", "matter", "solar inverter"],
        "software_ids": ["haos-generic-x86-64", "haos-rpi5-64", "haos-rpi4-64", "haos-ova-qcow2", "home-assistant-core", "home-assistant-android-minimal"],
        "instructions": "Guide bare-metal flashing of `haos_generic-x86-64` / `haos_rpi5-64` / `haos_rpi4-64` (via Rufus/Ventoy/dd), VM import (`haos_ova`), local Home Assistant Core deployment, zero-Google-Play Android Companion setup, and cloud-free Zigbee2MQTT/ESPHome/MQTT/Modbus YAML automations.",
    },
    # --- SYSADMIN & LINUX ---
    {
        "id": "okv-linux-rescue",
        "name": "Ubuntu 26.04 LTS & Lightweight Linux Fleet + Boot Media",
        "domain": "sysadmin",
        "default_enabled": True,
        "recommended_tools": ["search_vault", "pull_links", "search_kiwix_zims"],
        "triggers": ["ubuntu", "linux", "xubuntu", "lubuntu", "mint", "alpine", "tiny core", "antix", "mx linux", "void", "arch", "systemrescue", "tails", "ventoy", "rufus", "iso", "bootable usb"],
        "software_ids": ["ubuntu-2604-desktop-iso", "ubuntu-2604-server-iso", "xubuntu-2604-iso", "lubuntu-2604-iso", "linuxmint-xfce-iso", "debian-live-xfce-iso", "void-linux-xfce-iso", "alpine-extended-iso", "tinycore-coreplus-iso", "archlinux-iso", "tails-iso", "systemrescue-iso", "mxlinux-xfce-iso", "antix-linux-iso", "ventoy-windows", "ventoy-linux", "rufus-windows"],
        "instructions": "Match host RAM/CPU/purpose to the bundled Linux ISO fleet (Ubuntu 26.04 LTS, Xubuntu/Lubuntu 26.04, Mint Xfce, Debian Live Xfce, Void Xfce, Alpine Extended, Tiny Core CorePlus, Arch, Tails, Debian DVD + 1.5 TB Debian mirror) and build multi-ISO boot USBs using Ventoy or Rufus.",
    },
    {
        "id": "okv-dev-recovery",
        "name": "Dev Tools, Archiving, SQLite, Network & PAR2 Data Recovery",
        "domain": "sysadmin",
        "default_enabled": True,
        "recommended_tools": ["search_vault", "search_kiwix_zims", "query_vault_sql"],
        "triggers": ["7zip", "7-zip", "git", "python", "vscodium", "sqlite", "par2", "multipar", "testdisk", "photorec", "wireshark", "recover", "corrupt"],
        "software_ids": ["7zip-windows", "7zip-linux", "git-windows", "python-windows", "vscodium-windows", "vscodium-linux", "sqlitebrowser-windows", "par2cmdline-linux", "multipar-windows", "testdisk-windows", "wireshark-windows", "termux-android-apk"],
        "instructions": "Guide offline extraction/compression (7-Zip), archive integrity & PAR2 recovery (`par2 repair` / MultiPar on Field Manual Vault volumes), deleted partition/file recovery (TestDisk/PhotoRec), packet inspection (Wireshark), SQLite inspection (DB Browser for SQLite), and local Python/Git/VSCodium dev workflows.",
    },
    # --- FIELD OPS ---
    {
        "id": "okv-field-manual-vault",
        "name": "T.REX ARMS Field Manual Vault (6,472 Publications + 159k Citations)",
        "domain": "field-ops",
        "default_enabled": True,
        "recommended_tools": ["search_field_manuals", "search_kiwix_zims", "read_kiwix_article"],
        "triggers": ["field manual", "fm ", "atp ", "tc ", "tm ", "tccc", "land navigation", "fieldcraft", "doctrine", "trex", "manual"],
        "software_ids": ["trex-field-manual-vault-zim", "trex-field-manual-vault-md", "trex-field-manual-vault-citations", "trex-field-manual-vault-full-torrent", "borden-institute-medical"],
        "instructions": "Search all 6,472 public-release U.S. military publications via `search_field_manuals(query, branch, family)` and full-text ZIM `search_kiwix_zims(query, book='field-manual-vault_eng')`. Cite exact designations, edition dates, and verify medical/safety steps against original PDFs.",
    },
    {
        "id": "okv-radio-mesh-comms",
        "name": "Off-Grid Radio, SDR & LoRa Mesh Comms (SDR++, CHIRP, Meshtastic)",
        "domain": "field-ops",
        "default_enabled": False,
        "recommended_tools": ["search_vault", "search_kiwix_zims", "search_field_manuals"],
        "triggers": ["radio", "ham", "sdr", "sdr++", "chirp", "meshtastic", "lora", "mesh", "antenna", "frequency", "comms", "signal"],
        "software_ids": ["sdrplusplus-windows", "sdrplusplus-linux", "sdrplusplus-android-apk", "chirp-radio-reference", "meshtastic-android-apk", "se-ham", "se-electronics"],
        "instructions": "Support offline spectrum monitoring with SDR++, two-way/ham radio channel programming with CHIRP, off-grid LoRa mesh messaging via Meshtastic, and RF/antenna reference via Ham Stack Exchange + Signal field manuals.",
    },
    {
        "id": "okv-gis-mapping",
        "name": "Offline GIS, Cartography, Elevation & Navigation (QGIS, OSM, PMTiles)",
        "domain": "field-ops",
        "default_enabled": False,
        "recommended_tools": ["search_vault", "search_kiwix_zims", "pull_links"],
        "triggers": ["qgis", "map", "gis", "topographic", "topo", "dem", "elevation", "pmtiles", "osm", "organic maps", "osmand", "noaa", "vfr"],
        "software_ids": ["qgis-windows", "pmtiles-cli-windows", "pmtiles-cli", "organic-maps-apk", "osmand-maps", "se-gis", "mapterhorn-terrain", "usgs-topo-quads"],
        "instructions": "Combine QGIS, go-pmtiles (`pmtiles serve`/`extract`), Organic Maps, OsmAnd, OpenStreetMap PBFs, Mapterhorn elevation, USGS 1:24k Topos, NOAA ENCs, and FAA VFR charts for completely offline navigation and terrain analysis.",
    },
    # --- CREATIVE & OFFICE ---
    {
        "id": "okv-office-ebooks",
        "name": "Offline Office, eBooks, Notes & Browser Suite",
        "domain": "creative-office",
        "default_enabled": False,
        "recommended_tools": ["search_vault", "pull_links", "search_local_docs"],
        "triggers": ["libreoffice", "calibre", "ebook", "epub", "pdf", "sumatra", "joplin", "thunderbird", "firefox", "librera", "spreadsheet", "document"],
        "software_ids": ["libreoffice-windows", "libreoffice-macos-arm64", "calibre-windows", "calibre-linux", "calibre-macos", "sumatrapdf-windows", "joplin-windows", "joplin-linux-appimage", "joplin-macos-arm64", "thunderbird-windows", "firefox-esr-windows", "librera-android-apk"],
        "instructions": "Manage offline documents/spreadsheets (LibreOffice), convert/catalog Gutenberg & Field Manual EPUBs/PDFs (Calibre, SumatraPDF, Librera), maintain offline Markdown notebooks (Joplin), and deploy offline Firefox ESR & Thunderbird.",
    },
    {
        "id": "okv-media-studio",
        "name": "Offline Audio, Video & Graphics Production (FFmpeg, VLC, GIMP, Blender)",
        "domain": "creative-office",
        "default_enabled": False,
        "recommended_tools": ["search_vault", "search_offline_images", "pull_links"],
        "triggers": ["vlc", "ffmpeg", "gimp", "inkscape", "blender", "audacity", "handbrake", "obs", "kdenlive", "video", "audio", "transcode"],
        "software_ids": ["vlc-windows", "vlc-android-apk", "ffmpeg-windows", "ffmpeg-linux", "gimp-windows", "inkscape-windows", "blender-windows", "blender-linux", "blender-macos-arm64", "audacity-windows", "audacity-linux-appimage", "audacity-macos", "handbrake-windows", "obs-studio-windows", "obs-studio-macos", "kdenlive-windows", "kdenlive-linux-appimage"],
        "instructions": "Provide exact offline FFmpeg transcoding/extraction pipelines, VLC playback, GIMP/Inkscape image & vector editing, Blender 3D workflows, Audacity audio cleanup, HandBrake compression, OBS capture, and Kdenlive video editing.",
    },
    # --- ENGINEERING ---
    {
        "id": "okv-cad-electronics",
        "name": "3D Parametric CAD & PCB Electronics (FreeCAD, KiCad, OpenSCAD)",
        "domain": "engineering",
        "default_enabled": False,
        "recommended_tools": ["search_vault", "search_kiwix_zims", "search_offline_images"],
        "triggers": ["freecad", "kicad", "openscad", "cad", "pcb", "schematic", "circuit", "mechanical", "car repair", "automotive", "honda", "ford", "toyota", "jeep", "subaru", "chevy", "engine"],
        "software_ids": ["freecad-windows", "freecad-linux-appimage", "freecad-macos-arm64", "kicad-windows", "3d-kicad-packages3d", "openscad-windows", "openscad-linux-appimage", "se-electronics", "se-engineering", "ifixit", "ia-manuals-automotive", "ia-popular-cars-repair"],
        "instructions": "Design mechanical replacement parts in FreeCAD or parametric OpenSCAD scripts, build & verify PCB schematics in KiCad (with bundled KiCad 3D component STEP models), and cross-reference electronics/engineering ZIMs & iFixit repair teardowns.",
    },
    {
        "id": "okv-3d-printing",
        "name": "Offline 3D Model Libraries, Parametric Parts & Slicing (Thingi10K, BOSL2, OrcaSlicer)",
        "domain": "engineering",
        "default_enabled": True,
        "recommended_tools": ["search_vault", "search_offline_images", "pull_links", "search_kiwix_zims"],
        "triggers": ["3d print", "3d model", "stl", "step", "3mf", "gcode", "slicer", "orcaslicer", "prusaslicer", "thingi10k", "bosl2", "gridfinity", "voron", "poly haven", "objaverse"],
        "software_ids": [
            "3d-thingi10k-stl", "3d-thingi10k-renderings", "3d-bosl2-openscad", "3d-gridfinity-openscad",
            "3d-kicad-packages3d", "3d-freecad-library", "3d-nasa-resources", "3d-voron2-printer",
            "3d-polyhaven-cc0-models", "3d-objaverse-subset",
            "orcaslicer-windows", "orcaslicer-linux-appimage", "orcaslicer-macos",
            "prusaslicer-windows", "prusaslicer-macos",
        ],
        "instructions": "Find offline 3D-printable STL/STEP models across Thingi10K (10,000 meshes + preview renders), FreeCAD-library, NASA 3D Resources, Voron 2.4, KiCad 3D packages, Poly Haven CC0 & Objaverse; write parametric OpenSCAD scripts using BOSL2 (gears, threads, fasteners, hinges, brackets) and Gridfinity Extended; and slice STL/STEP/3MF parts to G-code offline via OrcaSlicer or PrusaSlicer.",
    },
    # --- SECURITY ---
    {
        "id": "okv-security-privacy",
        "name": "Offline Passwords, Encryption, PGP & LAN P2P Sync",
        "domain": "security",
        "default_enabled": False,
        "recommended_tools": ["search_vault", "pull_links", "search_kiwix_zims"],
        "triggers": ["keepass", "veracrypt", "gpg", "gnupg", "pgp", "syncthing", "briar", "fdroid", "f-droid", "encrypt", "password", "backup", "tails"],
        "software_ids": ["keepassxc-windows", "keepassxc-linux-appimage", "keepassxc-macos-arm64", "keepassdx-android-apk", "veracrypt-windows", "veracrypt-linux-appimage", "gpg4win-windows", "syncthing-linux", "syncthing-windows", "briar-android-apk", "fdroid-android-apk", "tails-iso", "se-security"],
        "instructions": "Configure offline password vaults (KeePassXC/KeePassDX), encrypted VeraCrypt containers, GnuPG file signing/verification, internet-free LAN folder sync (Syncthing), peer-to-peer mesh messaging (Briar), and F-Droid local APK verification.",
    },
    # --- RESILIENCE & COMMUNITY HEALTH ---
    {
        "id": "okv-village-health",
        "name": "Village Health, Hesperian Guides & WHO Essential Medicines",
        "domain": "resilience",
        "default_enabled": True,
        "recommended_tools": ["search_resilience_guides", "search_kiwix_zims", "read_kiwix_article", "search_vault"],
        "triggers": ["hesperian", "where there is no doctor", "who eml", "essential medicines", "village health", "midwife", "austere", "first aid", "dehydration", "bleeding", "antibiotic", "wound", "childbirth", "fever", "triage"],
        "software_ids": [
            "hesperian-health-guides",
            "who-essential-medicines",
            "who-essential-medicines-children",
            "wikimed-mdwiki",
            "medlineplus",
            "borden-institute-medical",
            "zimgit-medicine",
            "nhs-medicines",
        ],
        "instructions": "Query offline Hesperian Health Guides (~2,100 clinical chapters across Where There Is No Doctor, Midwives, Dentist, Environmental Health) and WHO Model Lists of Essential Medicines (23rd Adult + 9th Children) via `search_resilience_guides(query, source='medical')` plus WikiMed/MedlinePlus ZIMs. ALWAYS open with an educational-only safety disclaimer, screen immediately for red-flag emergencies, cite exact book/chapter/WHO list, and NEVER guess or extrapolate drug dosages.",
    },
    {
        "id": "okv-farmer-mentor",
        "name": "Sustainable Agriculture, Permaculture & USDA Food Preservation",
        "domain": "resilience",
        "default_enabled": False,
        "recommended_tools": ["search_resilience_guides", "search_bulk_knowledge", "search_kiwix_zims", "search_vault", "search_offline_images"],
        "triggers": ["farming", "agriculture", "garden", "crop", "soil", "compost", "seed", "canning", "usda", "food preservation", "livestock", "irrigation", "pest", "permaculture", "harvest", "butchering", "herbs", "foraging", "mushrooms", "birds", "trees", "indigenous", "ethnobotany", "homesteading"],
        "software_ids": [
            "appropedia",
            "gardenology",
            "usda-2015",
            "zimgit-food-preparation",
            "ia-folkscanomy-agriculture",
            "ia-usda-nal",
            "ia-folkscanomy-culinary",
            "ia-animal-processing-homestead",
            "ia-herbs-foraging-mushrooms",
            "ia-birds-trees-bhl-illustrated",
            "ia-indigenous-ethnobotany",
            "cd3wd",
        ],
        "instructions": "Advise on soil building, composting, seed saving, small-scale irrigation, integrated pest management, livestock care, animal processing/butchering/tanning, medicinal herbs, wild foraging, illustrated mushroom/bird/tree identification, indigenous ethnobotany & traditional ecological knowledge, and home food preservation using Appropedia, Gardenology, USDA 2015 Home Canning, Biodiversity Heritage Library, and curated offline field guides. Never invent canning pressures/times or mushroom/wild-plant edibility; always cite verified illustrated guides directly.",
    },
    {
        "id": "okv-energy-advisor",
        "name": "Off-Grid Solar, Battery/BMS, Micro-Hydro & Clean Water Tech",
        "domain": "resilience",
        "default_enabled": False,
        "recommended_tools": ["search_resilience_guides", "search_kiwix_zims", "search_vault", "search_local_docs"],
        "triggers": ["solar", "photovoltaic", "battery", "lifepo4", "inverter", "microhydro", "biogas", "off-grid", "energypedia", "water purification", "biosand", "sodis", "pump", "generator", "appropriate tech"],
        "software_ids": [
            "energypedia",
            "appropedia",
            "lowtech-magazine",
            "zimgit-water",
            "ifixit",
            "restarters",
            "zimgit-post-disaster",
            "se-engineering",
        ],
        "instructions": "Size off-grid solar PV, LiFePO4/lead-acid battery banks, charge controllers, inverters, micro-hydro, biogas, and water disinfection systems (boiling, chlorination, SODIS, biosand) backed by Energypedia, Appropedia, Low-Tech Magazine, zimgit-water, and Hesperian Environmental Health. Always show explicit Wh/day math and include electrical fusing, CO, and water-safety warnings.",
    },
    # --- OPEN EDUCATION ---
    {
        "id": "okv-open-education",
        "name": "OpenStax CC-BY Textbooks, LibreTexts, Khan Academy & MIT OCW",
        "domain": "education",
        "default_enabled": False,
        "recommended_tools": ["search_resilience_guides", "search_kiwix_zims", "search_vault", "pull_links"],
        "triggers": ["openstax", "textbook", "curriculum", "libretexts", "khan academy", "mit ocw", "anatomy", "biology", "chemistry", "physics", "calculus", "nursing", "study", "lesson"],
        "software_ids": [
            "openstax",
            "libretexts-math",
            "libretexts-phys",
            "libretexts-chem",
            "libretexts-bio",
            "libretexts-med",
            "libretexts-eng",
            "khan-academy-zim",
            "phet-en",
            "mit-ocw-archive",
        ],
        "instructions": "Locate offline peer-reviewed OpenStax CC-BY textbooks via `search_resilience_guides(query, source='openstax')` and pair them with LibreTexts ZIMs, Khan Academy, PhET interactive simulations, and MIT OCW for self-paced offline STEM, nursing, medical, and trade study.",
    },
    # --- AUDIO, VOICE AI & VISUAL ARCHIVES ---
    {
        "id": "okv-audio-library",
        "name": "Offline Audio Library (LibriVox, Classical, Great 78, FSI Languages, NASA & Birdsong)",
        "domain": "media",
        "default_enabled": True,
        "recommended_tools": ["search_audio_library", "search_vault", "export_results"],
        "triggers": ["audiobook", "librivox", "classical", "symphony", "music", "78rpm", "fsi", "language audio", "old time radio", "apollo audio", "birdsong", "nature sounds", "listen"],
        "software_ids": [
            "librivox-curated-audio",
            "audio-classical-pd",
            "audio-great78-historical",
            "audio-fsi-languages",
            "audio-nasa-history-otr",
            "audio-birdsong-nature",
            "vlc-windows",
            "vlc-android-apk",
        ],
        "instructions": "Search all synced public-domain audiobooks (LibriVox), classical/Musopen/Great 78 music, FSI spoken language courses, NASA/OTR historical audio, and birdsong field recordings offline via `search_audio_library(query, collection, limit)` and return exact playable local file paths.",
    },
    {
        "id": "okv-voice-ai",
        "name": "Offline Voice AI — Whisper STT & Piper TTS Speech Synthesis",
        "domain": "ai",
        "default_enabled": True,
        "recommended_tools": ["get_voice_stack", "transcribe_offline_audio", "speak_offline_text"],
        "triggers": ["whisper", "piper", "transcribe", "speech to text", "stt", "text to speech", "tts", "read aloud", "voice", "speak"],
        "software_ids": [
            "whisper-cpp-windows",
            "whisper-cpp-linux",
            "stt-whisper-base-en-gguf",
            "stt-whisper-large-v3-turbo-gguf",
            "piper-tts-windows",
            "piper-tts-linux",
            "piper-tts-macos-arm64",
            "tts-piper-en-amy-medium",
            "tts-piper-en-ryan-high",
            "tts-piper-en-lessac-high",
        ],
        "instructions": "Inspect local offline speech engines with `get_voice_stack()`, transcribe audio files via bundled `whisper.cpp` (`transcribe_offline_audio`), and synthesize natural spoken `.wav` responses via bundled `Piper` ONNX voices (`speak_offline_text`) 100% offline.",
    },
    {
        "id": "okv-visual-archives",
        "name": "Offline Visual Archives (Wikimedia Commons, Art Museums CC0, NASA, Smithsonian 2D & Poly Haven)",
        "domain": "visual",
        "default_enabled": True,
        "recommended_tools": ["search_offline_images", "search_vault", "export_results"],
        "triggers": ["wikimedia", "museum", "painting", "artwork", "cleveland", "art institute", "nasa image", "jwst", "hubble", "smithsonian", "hdri", "pbr texture", "botanical plate"],
        "software_ids": [
            "wikimedia-commons-visual-pack",
            "images-art-museums-cc0",
            "images-nasa-library",
            "images-smithsonian-2d",
            "images-polyhaven-hdri-textures",
            "apod",
            "wikispecies-maxi",
        ],
        "instructions": "Query hundreds of thousands of offline CC0/public-domain images across Wikimedia Commons, Cleveland Museum of Art, Art Institute of Chicago, NASA Image Library, Smithsonian 2D specimens, and Poly Haven HDRIs/textures via `search_offline_images` (backed by instant FTS5 `media_fts.sqlite` + SigLIP2).",
    },
    # --- SCIENCE, COURSEWARE & BULK GIS ---
    {
        "id": "okv-science-courseware",
        "name": "Primary Science, MIT OCW, USGS Topos, Copernicus DEM & Offline PyPI Vault",
        "domain": "science",
        "default_enabled": True,
        "recommended_tools": ["search_bulk_knowledge", "search_vault", "search_kiwix_zims", "query_vault_sql"],
        "triggers": ["pubmed", "pmc", "arxiv", "mit ocw", "opencourseware", "usgs topo", "quadrangle", "copernicus", "dem", "elevation", "geotiff", "pypi", "wheel", "offline pip", "stackexchange dump", "open library"],
        "software_ids": [
            "pubmed-central-oa",
            "arxiv-stem-subset",
            "mit-ocw-archive",
            "usgs-topo-quads",
            "copernicus-dem-30",
            "pypi-github-dev-vault",
            "stackexchange-data-dump",
            "open-library-dump",
        ],
        "instructions": "Search synced PubMed Central Open Access articles, arXiv STEM papers, MIT OpenCourseWare courses, USGS 1:24k topographic GeoPDFs, Copernicus 30m DEM GeoTIFF tiles, Stack Exchange / Open Library dumps, and offline PEP 503 PyPI wheels via `search_bulk_knowledge(query, collection, limit)`.",
    },
    # --- PRACTICAL TRADES, SMALL ENGINES, VETERINARY & K-12 ---
    {
        "id": "okv-trades-construction",
        "name": "Blacksmithing, Welding, Carpentry, Masonry, Plumbing, Wiring & Crafts",
        "domain": "trades",
        "default_enabled": True,
        "recommended_tools": ["search_bulk_knowledge", "vector_search_multimodal", "search_field_manuals", "search_vault"],
        "triggers": ["blacksmith", "welding", "foundry", "lathe", "machining", "carpentry", "timber framing", "masonry", "plumbing", "house wiring", "librecad", "soapmaking", "lye", "weaving", "shoemaking", "charcoal", "well drilling", "ram pump", "biogas"],
        "software_ids": [
            "ia-blacksmith-welding-machining",
            "ia-carpentry-building-plumbing",
            "ia-water-wells-pumps-sanitation",
            "ia-textiles-soap-practical-chem",
            "ia-navigation-seamanship-knots",
            "librecad-windows",
            "librecad-linux",
            "librecad-macos",
            "opencpn-windows",
            "opencpn-macos",
        ],
        "instructions": "Retrieve practical offline trade manuals for blacksmithing/welding/machining, carpentry/timber/masonry/plumbing/wiring, water wells/ram pumps/biogas, soapmaking/textiles/charcoal chemistry, and Bowditch celestial navigation/knots via `search_bulk_knowledge` and `vector_search_multimodal`, paired with LibreCAD 2D drafting and OpenCPN.",
    },
    {
        "id": "okv-small-engines-machinery",
        "name": "Small Engines, Farm Tractors, Chainsaws, Generators, Diesel & Cars",
        "domain": "trades",
        "default_enabled": True,
        "recommended_tools": ["search_bulk_knowledge", "vector_search_multimodal", "search_offline_images", "search_vault"],
        "triggers": ["small engine", "briggs", "kohler", "chainsaw", "tractor", "diesel", "generator", "carburetor", "magneto", "outboard", "honda", "toyota", "ford", "jeep", "subaru", "chevy", "vw", "brake"],
        "software_ids": [
            "ia-small-engines-tractors-diesel",
            "ia-popular-cars-repair",
            "ia-manuals-automotive",
        ],
        "instructions": "Search offline service and repair manuals for 2-stroke/4-stroke small engines, chainsaws, generators, tractors, diesel injection, and popular everyday cars (Honda, Toyota, Ford, Jeep, Subaru, Chevy, VW) via `search_bulk_knowledge` and `vector_search_multimodal`.",
    },
    {
        "id": "okv-veterinary-livestock",
        "name": "Veterinary Medicine, Livestock Health, Poultry, Dairy & Beekeeping",
        "domain": "resilience",
        "default_enabled": True,
        "recommended_tools": ["search_bulk_knowledge", "vector_search_multimodal", "search_resilience_guides", "search_vault"],
        "triggers": ["veterinary", "livestock", "cattle", "goat", "sheep", "pig", "poultry", "chicken", "horse", "farrier", "hoof", "beekeeping", "honeybee", "apiary", "dairy", "animal disease"],
        "software_ids": [
            "ia-veterinary-livestock-care",
            "ia-animal-processing-homestead",
            "ia-usda-nal",
        ],
        "instructions": "Search offline USDA and public-domain veterinary, herd health, obstetrics, poultry, dairy, and beekeeping manuals via `search_bulk_knowledge(query, collection='ia-veterinary-livestock-care')` and `vector_search_multimodal`. Never guess livestock medication doses — verify directly against retrieved text.",
    },
    {
        "id": "okv-k12-homeschool",
        "name": "K-12 Children's Education, Phonics, Arithmetic & Homeschool Classics",
        "domain": "education",
        "default_enabled": True,
        "recommended_tools": ["search_bulk_knowledge", "search_resilience_guides", "search_kiwix_zims", "vector_search_multimodal"],
        "triggers": ["k-12", "k12", "homeschool", "mcguffey", "phonics", "arithmetic", "montessori", "elementary", "children", "nature study", "spelling", "grade school", "vikidia"],
        "software_ids": [
            "ia-k12-homeschool-literacy",
            "ia-radio-neets-electronics",
            "ia-austere-trauma-wilderness-med",
            "openstax",
            "vikidia-en",
            "african-storybook",
        ],
        "instructions": "Search offline K-12 reading primers (McGuffey Readers, phonics), Ray's Arithmetic, Montessori guides, nature-study books, Vikidia, and OpenStax textbooks via `search_bulk_knowledge` and `vector_search_multimodal`.",
    },
    {
        "id": "okv-top-torrents",
        "name": "Drive-Adaptive Top Open Torrents & Budget Planner",
        "domain": "core",
        "default_enabled": True,
        "recommended_tools": ["search_top_torrents", "plan_torrent_budget", "search_vault"],
        "triggers": ["torrent", "torrents", "magnet", "academic torrents", "aria2", "swarm", "seeder", "drive budget", "prune torrents"],
        "software_ids": ["aria2-windows", "wikipedia-en-maxi", "osm-planet-pbf", "trex-field-manual-vault-full-torrent"],
        "instructions": "Query the scored 8-category open-licensed Top Torrents registry via `search_top_torrents(query, category, max_gb)` and compute drive-size adaptive payload budgets (0% metadata-only on <=16 GB up to 35% on 16 TB+ with 15-pt anti-thrash hysteresis) via `plan_torrent_budget(capacity_gb, override_pct)`.",
    },
    {
        "id": "okv-lan-admin",
        "name": "Offline LAN Sharing, Users, Devices & RBAC Manager",
        "domain": "core",
        "default_enabled": True,
        "recommended_tools": ["get_lan_status", "list_lan_devices", "search_vault"],
        "triggers": ["lan", "local network", "wifi", "hotspot", "caddy", "https", "qr code", "users", "devices", "groups", "profiles", "rbac", "kiosk", "firewall"],
        "software_ids": ["caddy-windows", "caddy-linux", "caddy-macos-arm64", "mkcert-windows"],
        "instructions": "Inspect offline LAN sharing status, detected air-gapped RFC1918 interfaces, user/group/profile counts, and pending/active device registrations via `get_lan_status()` and `list_lan_devices(status)`. Recommend running `okv network setup` or the `#network` tab for creating users, QR pairing codes, Caddy local HTTPS (:8443), and reviewable firewall scripts.",
    },
]

SKILL_MAP: dict[str, dict[str, Any]] = {s["id"]: s for s in MODULAR_SKILLS}


# ----------------------------------------------------------------- Registry Persistence & Workspace Provisioning

def _agents_root(vault_dir: Path) -> Path:
    return Path(vault_dir).expanduser().resolve() / "ai" / "agents"


def _registry_path(vault_dir: Path) -> Path:
    return _agents_root(vault_dir) / "registry.json"


def _write_lf(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text.replace("\r\n", "\n").encode("utf-8"))


def _render_skill_md(sk: dict[str, Any]) -> str:
    tools_yaml = ", ".join(sk["recommended_tools"])
    trigs_yaml = ", ".join(sk["triggers"])
    sw_block = ""
    if sk.get("software_ids"):
        sw_block = "\n## Linked Vault Packages\n" + "\n".join(f"- `{sid}`" for sid in sk["software_ids"]) + "\n"
    return f"""---
name: {sk['id']}
title: {sk['name']}
domain: {sk['domain']}
version: {__version__}
default_enabled: {'true' if sk['default_enabled'] else 'false'}
tools: [{tools_yaml}]
triggers: [{trigs_yaml}]
---
# {sk['name']}

{sk['instructions']}

## Recommended Tools
{chr(10).join(f'- `{t}`' for t in sk['recommended_tools'])}
{sw_block}"""


def load_agent_registry(vault_dir: Path) -> dict[str, Any]:
    """Load or initialize `<vault>/ai/agents/registry.json`."""
    rp = _registry_path(vault_dir)
    if rp.exists():
        try:
            data = json.loads(rp.read_text(encoding="utf-8"))
            if isinstance(data, dict) and "agents" in data:
                return data
        except Exception:
            pass
    default_coord_skills = [s["id"] for s in MODULAR_SKILLS if s["default_enabled"]]
    return {
        "schema_version": 1,
        "updated_at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
        "agents": {
            "coordinator": {
                "agent_id": "coordinator",
                "template": "coordinator",
                "name": AGENT_TEMPLATES["coordinator"]["name"],
                "role": AGENT_TEMPLATES["coordinator"]["role"],
                "status": "active",
                "enabled_skills": default_coord_skills,
                "allowed_tools": list(AGENT_TEMPLATES["coordinator"]["allowed_tools"]),
                "model_profile": None,
                "created_at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
            }
        },
    }


def save_agent_registry(vault_dir: Path, reg: dict[str, Any]) -> Path:
    rp = _registry_path(vault_dir)
    rp.parent.mkdir(parents=True, exist_ok=True)
    reg["updated_at"] = dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")
    tmp = rp.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(reg, indent=2, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, rp)
    return rp


def provision_agent_workspace(
    vault_dir: Path,
    *,
    ai_port: int = 8089,
    kiwix_port: int = 8080,
    okv_port: int = 8765,
) -> dict[str, Any]:
    """Write organized SOUL.md library, domain-grouped SKILL.md library, MCP server wrapper & registry.json."""
    vp = Path(vault_dir).expanduser().resolve()
    aroot = _agents_root(vp)
    souls_dir = aroot / "souls"
    skills_dir = aroot / "skills"
    mcp_dir = aroot / "mcp"
    sub_dir = aroot / "subagents"
    for d in (souls_dir, skills_dir, mcp_dir, sub_dir):
        d.mkdir(parents=True, exist_ok=True)

    # 1. Write Master SOUL.md + specialized role SOUL.md files
    written_souls: list[str] = []
    _write_lf(aroot / "SOUL.md", AGENT_TEMPLATES["coordinator"]["soul_md"])
    for tid, tmpl in AGENT_TEMPLATES.items():
        sp = souls_dir / f"{tid}.SOUL.md"
        _write_lf(sp, tmpl["soul_md"])
        written_souls.append(str(sp))

    # 2. Write organized domain-grouped SKILL.md files + index manifest
    written_skills: list[str] = []
    domains: dict[str, list[str]] = {}
    for sk in MODULAR_SKILLS:
        sp = skills_dir / sk["domain"] / sk["id"] / "SKILL.md"
        _write_lf(sp, _render_skill_md(sk))
        written_skills.append(str(sp))
        domains.setdefault(sk["domain"], []).append(sk["id"])

    # 3. Write standalone portable MCP stdio entry point + mcp-config.json
    mcp_runner = f'''#!/usr/bin/env python3
"""Portable OKV Model Context Protocol (MCP) stdio server — works 100% offline from any vault drive."""
from __future__ import annotations

import sys
from pathlib import Path

HERE = Path(__file__).resolve()
VAULT_DIR = HERE.parent.parent.parent.parent
APP_DIR = VAULT_DIR / "app"
if APP_DIR.exists() and str(APP_DIR) not in sys.path:
    sys.path.insert(0, str(APP_DIR))

from okv.mcp_server import run_mcp_stdio  # noqa: E402

if __name__ == "__main__":
    run_mcp_stdio(
        vault_dir=VAULT_DIR,
        root=APP_DIR if APP_DIR.exists() else VAULT_DIR,
        ai_port={ai_port},
        kiwix_port={kiwix_port},
    )
'''
    mcp_script = mcp_dir / "okv_mcp_server.py"
    _write_lf(mcp_script, mcp_runner)
    if sys.platform != "win32":
        try:
            os.chmod(mcp_script, 0o755)
        except OSError:
            pass

    mcp_cfg = {
        "mcpServers": {
            "offline-knowledge-vault": {
                "command": "python" if sys.platform == "win32" else "python3",
                "args": [str(mcp_script).replace("\\", "/")],
                "env": {
                    "OKV_VAULT": str(vp).replace("\\", "/"),
                    "OKV_KIWIX_PORT": str(kiwix_port),
                    "OKV_AI_PORT": str(ai_port),
                },
            }
        }
    }
    _write_lf(mcp_dir / "mcp-config.json", json.dumps(mcp_cfg, indent=2))

    # 4. Initialize/preserve registry.json & write clean workspace README.md
    reg = load_agent_registry(vp)
    coord = (reg.get("agents") or {}).get("coordinator")
    if isinstance(coord, dict):
        # Forward-merge newly introduced coordinator tools while preserving user skill toggles
        cur_tools = list(coord.get("allowed_tools") or [])
        for t in AGENT_TEMPLATES["coordinator"]["allowed_tools"]:
            if t not in cur_tools:
                cur_tools.append(t)
        coord["allowed_tools"] = cur_tools
    save_agent_registry(vp, reg)

    soul_lines = "\n".join(
        f"- [`souls/{tid}.SOUL.md`](souls/{tid}.SOUL.md) — **{t['name']}**: {t['role']} ({len(t['default_skills'])} default skills, {len(t['allowed_tools'])} allowed tools)"
        for tid, t in AGENT_TEMPLATES.items()
    )
    skill_lines = []
    for dom, sids in domains.items():
        skill_lines.append(f"### `{dom}`")
        for sid in sids:
            sk = SKILL_MAP[sid]
            st_lbl = "ON" if sk["default_enabled"] else "off"
            skill_lines.append(f"- [`skills/{dom}/{sid}/SKILL.md`](skills/{dom}/{sid}/SKILL.md) (`{st_lbl}`) — {sk['name']}")
    readme_md = (
        f"# Offline Knowledge Vault — Organized Agent Souls, Skills & MCP Server\n\n"
        f"Auto-provisioned by OKV v{__version__}.\n\n"
        f"## Directory Layout\n"
        f"- `SOUL.md` — Primary Master Coordinator persona\n"
        f"- `souls/<role>.SOUL.md` — {len(AGENT_TEMPLATES)} specialized sub-agent personas\n"
        f"- `skills/<domain>/<skill-id>/SKILL.md` — {len(MODULAR_SKILLS)} modular, toggleable `agentskills.io` skill packs\n"
        f"- `registry.json` — Live per-agent skill ON/OFF state & active sub-agents\n"
        f"- `subagents/<agent-id>.json` — Scoped sub-agent configs & run traces\n"
        f"- `mcp/okv_mcp_server.py` + `mcp/mcp-config.json` — Zero-dependency JSON-RPC 2.0 MCP (`2024-11-05`) stdio server\n\n"
        f"## Quick Commands\n"
        f"```bash\n"
        f"# Toggle any skill ON or OFF for coordinator (or --agent <subagent_id>)\n"
        f"okv agents skills --vault \"{vp}\"\n"
        f"okv agents toggle okv-home-assistant --on  --vault \"{vp}\"\n"
        f"okv agents toggle okv-media-studio   --off --vault \"{vp}\"\n\n"
        f"# Spin up & run a specialized sub-agent with scoped SOUL.md, skills & tool allowlist\n"
        f"okv agents spawn --template home-automation --name \"HA Architect\" --vault \"{vp}\"\n"
        f"okv agents list --vault \"{vp}\"\n\n"
        f"# Run portable MCP stdio server (also pre-wired in ai/hermes/config.yaml)\n"
        f"okv mcp --vault \"{vp}\"\n"
        f"```\n\n"
        f"## Specialized Souls (`souls/`)\n{soul_lines}\n\n"
        f"## Toggleable Skill Library (`skills/`)\n" + "\n".join(skill_lines) + "\n"
    )
    _write_lf(aroot / "README.md", readme_md)

    return {
        "ok": True,
        "agents_root": str(aroot),
        "souls_count": len(written_souls),
        "souls": list(AGENT_TEMPLATES.keys()),
        "skills_count": len(written_skills),
        "domains": domains,
        "mcp_server_script": str(mcp_script),
        "mcp_config_path": str(mcp_dir / "mcp-config.json"),
        "registry_path": str(_registry_path(vp)),
        "active_subagents": sum(1 for k, a in reg.get("agents", {}).items() if k != "coordinator" and a.get("status") == "active"),
    }


# ----------------------------------------------------------------- Dynamic Skill Toggle & Sub-Agent Spawning

def list_modular_skills(
    vault_dir: Path | None,
    *,
    agent_id: str = "coordinator",
    domain: str | None = None,
    enabled_only: bool = False,
) -> dict[str, Any]:
    """List all organized skills with live ON/OFF status for `agent_id`."""
    reg = load_agent_registry(vault_dir) if vault_dir and Path(vault_dir).exists() else {"agents": {}}
    ag = (reg.get("agents") or {}).get(agent_id)
    if ag is not None:
        enabled_set = set(ag.get("enabled_skills") or [])
    else:
        tmpl = AGENT_TEMPLATES.get(agent_id) or AGENT_TEMPLATES["coordinator"]
        enabled_set = set(tmpl["default_skills"])

    out: list[dict[str, Any]] = []
    for sk in MODULAR_SKILLS:
        if domain and sk["domain"] != domain:
            continue
        is_on = sk["id"] in enabled_set
        if enabled_only and not is_on:
            continue
        out.append({
            "id": sk["id"],
            "name": sk["name"],
            "domain": sk["domain"],
            "enabled": is_on,
            "default_enabled": sk["default_enabled"],
            "recommended_tools": sk["recommended_tools"],
            "triggers": sk["triggers"],
            "software_ids": sk.get("software_ids", []),
            "instructions": sk["instructions"],
        })

    domains_summary: dict[str, dict[str, int]] = {}
    for sk in out:
        d = domains_summary.setdefault(sk["domain"], {"total": 0, "enabled": 0})
        d["total"] += 1
        if sk["enabled"]:
            d["enabled"] += 1

    return {
        "ok": True,
        "agent_id": agent_id,
        "total": len(out),
        "enabled_count": sum(1 for s in out if s["enabled"]),
        "domains": domains_summary,
        "skills": out,
    }


def toggle_modular_skill(
    vault_dir: Path,
    skill_id: str,
    enabled: bool,
    *,
    agent_id: str = "coordinator",
) -> dict[str, Any]:
    """Turn a specific skill ON or OFF for `agent_id` and persist immediately to `registry.json`."""
    if skill_id not in SKILL_MAP:
        return {"ok": False, "error": f"Unknown skill '{skill_id}'. Valid skills: {', '.join(sorted(SKILL_MAP))}"}
    vp = Path(vault_dir).expanduser().resolve()
    reg = load_agent_registry(vp)
    agents = reg.setdefault("agents", {})
    if agent_id not in agents:
        return {"ok": False, "error": f"Unknown agent_id '{agent_id}'. Active agents: {', '.join(sorted(agents))}"}

    ag = agents[agent_id]
    cur = list(ag.get("enabled_skills") or [])
    if enabled and skill_id not in cur:
        cur.append(skill_id)
    elif not enabled and skill_id in cur:
        cur.remove(skill_id)
    ag["enabled_skills"] = cur
    # Expand allowed_tools if enabling a skill that requires a tool not yet in the agent's list
    if enabled:
        allowed = list(ag.get("allowed_tools") or [])
        for t in SKILL_MAP[skill_id]["recommended_tools"]:
            if t not in allowed:
                allowed.append(t)
        ag["allowed_tools"] = allowed
    save_agent_registry(vp, reg)

    # Also sync subagent file if applicable
    sub_file = _agents_root(vp) / "subagents" / f"{agent_id}.json"
    if sub_file.exists():
        try:
            sd = json.loads(sub_file.read_text(encoding="utf-8"))
            sd["enabled_skills"] = cur
            sd["allowed_tools"] = ag["allowed_tools"]
            sub_file.write_text(json.dumps(sd, indent=2, ensure_ascii=False), encoding="utf-8")
        except Exception:
            pass

    return {
        "ok": True,
        "agent_id": agent_id,
        "skill_id": skill_id,
        "enabled": bool(enabled),
        "enabled_count": len(cur),
        "enabled_skills": cur,
    }


def list_agent_templates() -> list[dict[str, Any]]:
    """Return metadata for all specialized sub-agent soul templates."""
    return [
        {
            "id": tid,
            "name": t["name"],
            "role": t["role"],
            "default_skills": t["default_skills"],
            "allowed_tools": t["allowed_tools"],
            "soul_preview": t["soul_md"].splitlines()[0:6],
        }
        for tid, t in AGENT_TEMPLATES.items()
    ]


def spawn_specialized_agent(
    vault_dir: Path,
    *,
    template: str = "home-automation",
    name: str | None = None,
    task: str = "",
    skills: list[str] | None = None,
    tools: list[str] | None = None,
    custom_soul: str | None = None,
    model_profile: str | None = None,
) -> dict[str, Any]:
    """Spin up a specialized sub-agent with its own SOUL.md, enabled skills & strict tool allowlist."""
    vp = Path(vault_dir).expanduser().resolve()
    tmpl_key = template if template in AGENT_TEMPLATES else "coordinator"
    tmpl = AGENT_TEMPLATES[tmpl_key]

    short_id = uuid.uuid4().hex[:6]
    slug = re.sub(r"[^a-z0-9]+", "-", (name or tmpl_key).lower()).strip("-")[:24] or "agent"
    agent_id = f"{slug}-{short_id}"

    chosen_skills = [s for s in (skills if skills is not None else tmpl["default_skills"]) if s in SKILL_MAP]
    if not chosen_skills:
        chosen_skills = list(tmpl["default_skills"])

    if tools is not None:
        chosen_tools = list(dict.fromkeys(tools))
    else:
        chosen_tools = list(tmpl["allowed_tools"])
        for sid in chosen_skills:
            for t in SKILL_MAP[sid]["recommended_tools"]:
                if t not in chosen_tools:
                    chosen_tools.append(t)

    soul_text = custom_soul.strip() if (custom_soul and custom_soul.strip()) else tmpl["soul_md"]
    now = dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")

    record: dict[str, Any] = {
        "agent_id": agent_id,
        "template": tmpl_key,
        "name": name or f"{tmpl['name']} ({short_id})",
        "role": tmpl["role"],
        "task": task,
        "status": "active",
        "enabled_skills": chosen_skills,
        "allowed_tools": chosen_tools,
        "model_profile": model_profile,
        "soul_md": soul_text,
        "created_at": now,
        "runs": [],
    }

    sub_dir = _agents_root(vp) / "subagents"
    sub_dir.mkdir(parents=True, exist_ok=True)
    sub_file = sub_dir / f"{agent_id}.json"
    sub_file.write_text(json.dumps(record, indent=2, ensure_ascii=False), encoding="utf-8")

    # Register in central registry.json
    reg = load_agent_registry(vp)
    reg.setdefault("agents", {})[agent_id] = {
        "agent_id": agent_id,
        "template": tmpl_key,
        "name": record["name"],
        "role": record["role"],
        "task": task,
        "status": "active",
        "enabled_skills": chosen_skills,
        "allowed_tools": chosen_tools,
        "model_profile": model_profile,
        "created_at": now,
    }
    save_agent_registry(vp, reg)

    return {
        "ok": True,
        "agent_id": agent_id,
        "template": tmpl_key,
        "name": record["name"],
        "role": record["role"],
        "status": "active",
        "enabled_skills": chosen_skills,
        "allowed_tools": chosen_tools,
        "subagent_path": str(sub_file),
    }


def list_subagents(vault_dir: Path | None) -> dict[str, Any]:
    """List coordinator + all spawned specialized sub-agents and their enabled skills/tools."""
    if not vault_dir or not Path(vault_dir).exists():
        return {"ok": True, "agents": [], "templates": list_agent_templates()}
    reg = load_agent_registry(Path(vault_dir))
    agents_list = list((reg.get("agents") or {}).values())
    return {
        "ok": True,
        "count": len(agents_list),
        "active_subagents": sum(1 for a in agents_list if a.get("agent_id") != "coordinator" and a.get("status") == "active"),
        "agents": agents_list,
        "templates": list_agent_templates(),
    }


def stop_subagent(vault_dir: Path, agent_id: str) -> dict[str, Any]:
    """Stop/archive a spawned sub-agent (coordinator cannot be stopped)."""
    if agent_id == "coordinator":
        return {"ok": False, "error": "The primary coordinator agent cannot be stopped."}
    vp = Path(vault_dir).expanduser().resolve()
    reg = load_agent_registry(vp)
    ag = (reg.get("agents") or {}).get(agent_id)
    if not ag:
        return {"ok": False, "error": f"Sub-agent '{agent_id}' not found."}
    ag["status"] = "stopped"
    ag["stopped_at"] = dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")
    save_agent_registry(vp, reg)
    sub_file = _agents_root(vp) / "subagents" / f"{agent_id}.json"
    if sub_file.exists():
        try:
            sd = json.loads(sub_file.read_text(encoding="utf-8"))
            sd["status"] = "stopped"
            sd["stopped_at"] = ag["stopped_at"]
            sub_file.write_text(json.dumps(sd, indent=2, ensure_ascii=False), encoding="utf-8")
        except Exception:
            pass
    return {"ok": True, "agent_id": agent_id, "status": "stopped"}


def run_specialized_agent(
    vault_dir: Path,
    agent_id: str,
    prompt: str,
    *,
    ai_harness: Any = None,
    db: Any = None,
    catalog_file: Path | None = None,
    status_file: Path | None = None,
    metrics_file: Path | None = None,
    kiwix_port: int = 8080,
) -> dict[str, Any]:
    """Execute a turn inside a specialized sub-agent using ONLY its SOUL.md, enabled skills & allowed tools."""
    vp = Path(vault_dir).expanduser().resolve()
    reg = load_agent_registry(vp)
    ag = (reg.get("agents") or {}).get(agent_id)
    if not ag:
        return {"ok": False, "error": f"Agent '{agent_id}' not found."}
    if ag.get("status") != "active":
        return {"ok": False, "error": f"Agent '{agent_id}' is stopped."}

    sub_file = _agents_root(vp) / "subagents" / f"{agent_id}.json"
    sub_doc = json.loads(sub_file.read_text(encoding="utf-8")) if sub_file.exists() else {}
    soul_md = sub_doc.get("soul_md") or AGENT_TEMPLATES.get(ag.get("template", "coordinator"), AGENT_TEMPLATES["coordinator"])["soul_md"]
    enabled_skills = list(ag.get("enabled_skills") or [])
    allowed_tools = set(ag.get("allowed_tools") or [])

    # Build scoped skill prompt strictly from enabled skills
    skill_blocks = []
    for sid in enabled_skills:
        sk = SKILL_MAP.get(sid)
        if sk:
            skill_blocks.append(f"[SKILL:{sk['id']}] {sk['name']}: {sk['instructions']}")

    # Pre-execute deterministic domain tools permitted by this sub-agent's allowlist
    tool_traces: list[dict[str, Any]] = []
    context_snippets: list[str] = []
    p_low = (prompt or "").lower()

    _STOP = {
        "the", "and", "for", "with", "from", "that", "this", "what", "which", "should",
        "would", "could", "have", "your", "our", "into", "about", "please", "answer",
        "concise", "sentences", "vault", "using", "how", "can", "you", "are", "use",
    }
    kw_tokens = [w for w in re.findall(r"[a-zA-Z0-9._-]{2,}", prompt or "") if w.lower() not in _STOP]
    fts_query = " OR ".join(dict.fromkeys(kw_tokens[:8])) or (prompt or "")

    if ai_harness is not None:
        if "search_field_manuals" in allowed_tools and "okv-field-manual-vault" in enabled_skills:
            if any(k in p_low for k in ("manual", "fm ", "atp ", "tc ", "tm ", "tccc", "navigation", "radio", "field")):
                tr = ai_harness.execute_tool("search_field_manuals", {"query": prompt, "limit": 5}, db=db, catalog_file=catalog_file, status_file=status_file, metrics_file=metrics_file)
                tool_traces.append({"tool": "search_field_manuals", "ok": tr.get("ok"), "matched": tr.get("matched", 0)})
                if tr.get("results"):
                    context_snippets.append("FIELD MANUALS:\n" + "\n".join(f"- {r['designation']}: {r['title']}" for r in tr["results"][:5]))

        if "search_resilience_guides" in allowed_tools:
            tmpl_id = ag.get("template") or ""
            resil_triggers = (
                "hesperian", "where there is no doctor", "who", "eml", "essential medicine", "medicine",
                "bleeding", "wound", "fever", "dehydration", "diarrhea", "midwife", "childbirth",
                "antibiotic", "first aid", "triage", "openstax", "textbook", "anatomy", "nursing",
                "biology", "chemistry", "physics", "calculus", "water", "solar", "canning", "farming",
            )
            wants_resil = tmpl_id in ("village-health-worker", "farmer-mentor", "energy-advisor") or any(k in p_low for k in resil_triggers)
            if wants_resil:
                src_hint = "medical" if tmpl_id == "village-health-worker" else (
                    "openstax" if ("openstax" in p_low or "textbook" in p_low) else "all"
                )
                tr = ai_harness.execute_tool("search_resilience_guides", {"query": prompt, "source": src_hint, "limit": 6}, db=db, catalog_file=catalog_file, status_file=status_file, metrics_file=metrics_file)
                tool_traces.append({"tool": "search_resilience_guides", "ok": tr.get("ok"), "matched": tr.get("total_matches", 0), "source": src_hint})
                if tr.get("results"):
                    lines = []
                    for r in tr["results"][:5]:
                        bk = f" ({r['book']})" if r.get("book") else ""
                        sn = f": {r['snippet'][:180]}" if r.get("snippet") else ""
                        lines.append(f"- [{r['source']}] {r['title']}{bk} [{r['rel_path']}]{sn}")
                    context_snippets.append("RESILIENCE & OPEN-EDUCATION GUIDES:\n" + "\n".join(lines))

        if "search_audio_library" in allowed_tools:
            tmpl_id = ag.get("template") or ""
            if tmpl_id == "media-curator" or any(k in p_low for k in ("audio", "librivox", "music", "classical", "78rpm", "fsi", "birdsong", "apollo", "radio", "listen")):
                tr = ai_harness.execute_tool("search_audio_library", {"query": prompt, "limit": 6}, db=db, catalog_file=catalog_file, status_file=status_file, metrics_file=metrics_file)
                tool_traces.append({"tool": "search_audio_library", "ok": tr.get("ok"), "matched": tr.get("total_matches", 0)})
                if tr.get("results"):
                    context_snippets.append("OFFLINE AUDIO LIBRARY:\n" + "\n".join(f"- [{r['collection']}] {r['title']} ({r['rel_path']})" for r in tr["results"][:5]))

        if "search_bulk_knowledge" in allowed_tools:
            tmpl_id = ag.get("template") or ""
            if tmpl_id == "science-researcher" or any(k in p_low for k in ("pubmed", "pmc", "arxiv", "mit ocw", "opencourseware", "usgs", "topo", "copernicus", "dem", "pypi", "wheel", "stackexchange", "open library")):
                tr = ai_harness.execute_tool("search_bulk_knowledge", {"query": prompt, "limit": 6}, db=db, catalog_file=catalog_file, status_file=status_file, metrics_file=metrics_file)
                tool_traces.append({"tool": "search_bulk_knowledge", "ok": tr.get("ok"), "matched": tr.get("total_matches", 0)})
                if tr.get("results"):
                    context_snippets.append("OFFLINE SCIENCE / MAP / COURSEWARE VAULT:\n" + "\n".join(f"- [{r['collection']}] {r['title']} ({r['rel_path']})" for r in tr["results"][:5]))

        if "search_offline_images" in allowed_tools and "okv-image-search" in enabled_skills:
            if any(k in p_low for k in ("image", "photo", "picture", "diagram", "visual", "show")):
                tr = ai_harness.execute_tool("search_offline_images", {"query": prompt, "limit": 6}, db=db, catalog_file=catalog_file, status_file=status_file, metrics_file=metrics_file)
                tool_traces.append({"tool": "search_offline_images", "ok": tr.get("ok"), "count": tr.get("count", 0)})
                if tr.get("images"):
                    context_snippets.append("OFFLINE IMAGES:\n" + "\n".join(f"- {i['title']} ({i['source_kind']}): {i['path_or_url']}" for i in tr["images"][:5]))

        if "select_image_gen_model" in allowed_tools and "okv-image-gen-router" in enabled_skills:
            if any(k in p_low for k in ("generate", "draw", "render", "poster", "flux", "z-image", "qwen-image", "image model")):
                tr = ai_harness.execute_tool("select_image_gen_model", {"prompt": prompt}, db=db, catalog_file=catalog_file, status_file=status_file, metrics_file=metrics_file)
                sel = tr.get("selected") or {}
                tool_traces.append({"tool": "select_image_gen_model", "ok": tr.get("ok"), "selected": sel.get("id")})
                if sel:
                    context_snippets.append(f"BEST IMAGE-GEN MODEL: {sel.get('name')} (ready={sel.get('ready')}, reasons={', '.join(sel.get('reasons') or [])})")

        if "search_vault" in allowed_tools:
            tr = ai_harness.execute_tool("search_vault", {"query": fts_query, "limit": 6}, db=db, catalog_file=catalog_file, status_file=status_file, metrics_file=metrics_file)
            tool_traces.append({"tool": "search_vault", "ok": tr.get("ok"), "count": len(tr.get("items") or [])})
            if tr.get("items"):
                context_snippets.append("VAULT CATALOG HITS:\n" + "\n".join(f"- [{it['id']}] {it['name']} ({it.get('size_human', '?')}) — {str(it.get('notes') or '')[:120]}" for it in tr["items"][:6]))

    subagent_sys = (
        f"{soul_md.strip()}\n\n"
        f"## Active Scoped Skills ({len(enabled_skills)})\n" + "\n".join(skill_blocks)
    )[:3600]
    user_msg = (
        ("[SCOPED VAULT TOOL RESULTS]\n" + "\n\n".join(context_snippets) + "\n\n" if context_snippets else "")
        + f"[USER TASK]\n{prompt}"
    )

    answer = ""
    backend = "subagent-tools-only"
    if ai_harness is not None:
        try:
            if hasattr(ai_harness, "is_running") and ai_harness.is_running() and hasattr(ai_harness, "_call_openai_chat"):
                payload = {
                    "messages": [
                        {"role": "system", "content": subagent_sys},
                        {"role": "user", "content": user_msg},
                    ],
                    "max_tokens": 512,
                    "temperature": 0.25,
                    "stream": False,
                }
                data = ai_harness._call_openai_chat(f"{ai_harness.llama_base_url}/v1/chat/completions", payload)
                answer = ((data.get("choices") or [{}])[0].get("message") or {}).get("content") or ""
                backend = "llama.cpp"
            else:
                rep = ai_harness.chat(
                    user_msg,
                    model_profile=ag.get("model_profile"),
                    use_rag=False,
                    execute_tools=False,
                    db=db,
                    catalog_file=catalog_file,
                    status_file=status_file,
                    metrics_file=metrics_file,
                )
                answer = rep.get("reply") or rep.get("answer") or ""
                backend = rep.get("backend") or "subagent-tools-only"
        except Exception as ex:
            answer = f"Sub-agent '{ag['name']}' ran {len(tool_traces)} scoped tool(s) (LLM fallback: {ex}).\n" + "\n\n".join(context_snippets)
    else:
        answer = f"Sub-agent '{ag['name']}' ready ({len(enabled_skills)} enabled skills, {len(allowed_tools)} allowed tools).\n" + "\n\n".join(context_snippets)

    run_entry = {
        "timestamp": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
        "prompt": prompt,
        "enabled_skills": enabled_skills,
        "tool_traces": tool_traces,
        "backend": backend,
        "answer_preview": answer[:400],
    }
    if sub_file.exists():
        try:
            sd = json.loads(sub_file.read_text(encoding="utf-8"))
            sd.setdefault("runs", []).append(run_entry)
            sd["runs"] = sd["runs"][-25:]
            sub_file.write_text(json.dumps(sd, indent=2, ensure_ascii=False), encoding="utf-8")
        except Exception:
            pass

    return {
        "ok": True,
        "agent_id": agent_id,
        "name": ag["name"],
        "template": ag.get("template"),
        "backend": backend,
        "enabled_skills": enabled_skills,
        "allowed_tools": sorted(allowed_tools),
        "tool_traces": tool_traces,
        "answer": answer,
    }
