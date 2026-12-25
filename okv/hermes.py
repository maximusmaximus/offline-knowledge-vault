"""Hermes Agent (NousResearch/hermes-agent) offline bundle, skill pack, tool bridge & Field Manual Vault search.

Provisions a ready-to-run portable Hermes Agent environment on any OKV drive (Windows, Linux & macOS):
  - `ai/hermes/config.yaml` pointed at local `llama-server` (`http://127.0.0.1:8089/v1`)
  - `ai/hermes/skills/` (`agentskills.io` `SKILL.md` packs for Offline Image Search, Smart Image-Gen Model
    Selection via `stable-diffusion.cpp`, PirateFace Stock & Uncensored Models, and Field Manual Vault)
  - `ai/hermes/okv_hermes_tools.py` zero-dependency JSON tool bridge callable by Hermes Agent shell/MCP tools
  - Cross-platform launchers (`ai/run-hermes-windows.bat`, `ai/run-hermes-linux.sh`, `ai/run-hermes-macos.command`)
"""
from __future__ import annotations

import csv
import datetime as dt
import json
import os
import re
import shutil
import sys
from pathlib import Path
from typing import Any

from . import DEFAULT_DB_NAME, __version__, human_bytes
from .agent_registry import provision_agent_workspace
from .image_search import (
    discover_image_gen_stack,
    generate_offline_image,
    index_vault_images,
    search_offline_images,
    select_best_image_model,
)
from .bulk_sync import search_bulk_knowledge
from .media_sync import search_audio_library
from .pirateface import get_pirateface_models
from .resilience_sync import search_resilience_guides
from .voice import discover_voice_stack


# ----------------------------------------------------------------- Field Manual Vault Search

def search_field_manuals(
    query: str,
    vault_dir: Path | None,
    *,
    branch: str | None = None,
    family: str | None = None,
    pub_type: str | None = None,
    limit: int = 12,
) -> dict[str, Any]:
    """Search the T.REX ARMS Field Manual Vault (`index.csv`, 6,472 public-release U.S. manuals) offline."""
    if not vault_dir or not Path(vault_dir).exists():
        return {"ok": False, "error": "No active vault directory", "results": [], "total_indexed": 0}
    vp = Path(vault_dir)
    fm_dir = vp / "survival" / "field-manual-vault"
    csv_path = fm_dir / "index.csv"
    zim_candidates = sorted(vp.rglob("field-manual-vault*.zim"))
    zip_candidates = sorted(
        list((vp / "survival").glob("FieldManualVault_MD*.zip"))
        + list(fm_dir.glob("FieldManualVault_MD*.zip"))
    )
    md_zip = zip_candidates[-1] if zip_candidates else (fm_dir / "FieldManualVault_MD_2026-11.zip")
    full_dir = fm_dir / "full-archive"

    csv_text: str | None = None
    index_source = ""
    if csv_path.exists():
        csv_text = csv_path.read_text(encoding="utf-8", errors="replace")
        index_source = str(csv_path.relative_to(vp)).replace("\\", "/")
    elif md_zip.is_file():
        import zipfile
        try:
            with zipfile.ZipFile(md_zip, "r") as zf:
                cand = next((n for n in zf.namelist() if n.lower().endswith("index.csv")), None)
                if cand:
                    csv_text = zf.read(cand).decode("utf-8", errors="replace")
                    index_source = f"{str(md_zip.relative_to(vp)).replace(chr(92), '/')}!{cand}"
        except Exception:
            csv_text = None

    if csv_text is None:
        return {
            "ok": True,
            "installed": False,
            "zim_present": bool(zim_candidates),
            "md_zip_present": md_zip.is_file(),
            "full_archive_present": full_dir.exists() and any(full_dir.iterdir()) if full_dir.exists() else False,
            "total_indexed": 0,
            "results": [],
            "hint": "Field Manual Vault index.csv not found under survival/field-manual-vault/index.csv or inside survival/FieldManualVault_MD*.zip",
        }

    tokens = [t.lower() for t in re.findall(r"[A-Za-z0-9.\-]+", query or "") if len(t) >= 2]
    b_low = (branch or "").lower().strip()
    f_low = (family or "").lower().strip()
    t_low = (pub_type or "").lower().strip()

    import io
    scored: list[tuple[int, dict[str, Any]]] = []
    total = 0
    reader = csv.DictReader(io.StringIO(csv_text, newline=""))
    for row in reader:
        total += 1
        if b_low and b_low not in str(row.get("branch") or "").lower():
            continue
        if f_low and f_low not in str(row.get("family") or "").lower():
            continue
        if t_low and t_low != str(row.get("pub_type") or "").lower():
            continue

        desig = str(row.get("designation") or "")
        title = str(row.get("title") or "")
        fam = str(row.get("family") or "")
        grp = str(row.get("group") or "")
        hay = f"{desig} {title} {fam} {grp} {row.get('pub_type', '')} {row.get('branch', '')}".lower()

        if tokens:
            score = 0
            for tok in tokens:
                if tok in desig.lower():
                    score += 6
                elif tok in title.lower():
                    score += 4
                elif tok in hay:
                    score += 2
            if score == 0:
                continue
            if (query or "").strip().lower() in title.lower() or (query or "").strip().lower() in desig.lower():
                score += 10
        else:
            score = 1

        scored.append((score, {
            "id": row.get("id") or "",
            "designation": desig,
            "title": title,
            "edition_date": row.get("edition_date") or "",
            "status": row.get("status") or "",
            "branch": row.get("branch") or "",
            "pub_type": row.get("pub_type") or "",
            "family": fam,
            "group": grp,
            "pdf_path": row.get("pdf_path") or "",
            "epub_path": row.get("epub_path") or "",
            "md_path": row.get("md_path") or "",
        }))

    scored.sort(key=lambda x: (-x[0], x[1]["designation"]))
    lim = max(1, min(int(limit), 50))
    return {
        "ok": True,
        "installed": True,
        "query": query,
        "index_source": index_source,
        "total_indexed": total,
        "matched": len(scored),
        "zim_present": bool(zim_candidates),
        "zim_file": str(zim_candidates[-1].name) if zim_candidates else None,
        "md_zip_present": md_zip.is_file(),
        "full_archive_present": full_dir.exists() and any(full_dir.iterdir()) if full_dir.exists() else False,
        "results": [r for _, r in scored[:lim]],
    }


# ----------------------------------------------------------------- Hermes Agent Setup & Skills

def _write_lf(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text.replace("\r\n", "\n").encode("utf-8"))


def _write_crlf(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text.replace("\r\n", "\n").replace("\n", "\r\n").encode("utf-8"))


def _build_hermes_skills() -> dict[str, str]:
    """Return `agentskills.io`-compliant SKILL.md files installed into `<vault>/ai/hermes/skills/`."""
    return {
        "okv-image-search/SKILL.md": """---
name: okv-image-search
description: Search offline images across mounted Kiwix ZIM archives (Wikipedia, WikiMed, Wikispecies, iFixit, NASA APOD, Field Manuals) and local vault folders using SQLite FTS5 + SigLIP2 ONNX embeddings.
version: 2.0.0
tags: [image-search, offline, siglip2, kiwix, vision]
---
# OKV Offline Image Search Skill

Use this skill whenever the user asks to find, look up, compare, or verify images, diagrams, repair photos, botanical/wildlife references, anatomy charts, or historical figures **while offline**.

## Tools & CLI Commands
1. **Search offline images (FTS5 + live Kiwix ZIM extraction + SigLIP2):**
   - Tool: `search_offline_images(query="...", source="", book="", limit=12)`
   - Portable CLI: `python ai/hermes/okv_hermes_tools.py image-search --query "<query>" --limit 12`
2. **Re-index local vault media & generated images:**
   - Portable CLI: `python ai/hermes/okv_hermes_tools.py image-index`

## Workflow
- Always search offline vault images FIRST before generating a new synthetic image if the user asked for a real reference photo, diagram, or historical/medical illustration.
- Cite the exact `title`, `book` / `source_kind`, dimensions (`width x height`), and local URL (`path_or_url` or `article_url`).
- If `kiwix_live_used` returns illustrations from Wikipedia/WikiMed/iFixit/Field Manual Vault, surface both the image thumbnail URL and its parent offline article link.
""",
        "okv-image-gen-router/SKILL.md": """---
name: okv-image-gen-router
description: Select the optimal local GGUF image-generation model in the OKV stack (FLUX.3 Image Klein, FLUX.2 Klein 4B, Z-Image-Turbo, Qwen-Image-2.1-Turbo) based on prompt intent and host RAM/VRAM, and synthesize images offline via stable-diffusion.cpp.
version: 2.0.0
tags: [image-generation, stable-diffusion-cpp, flux3, z-image, qwen-image, model-router]
---
# OKV Smart Image-Gen Model Selection & Offline Synthesis

Use this skill whenever the user wants to **generate**, **render**, **illustrate**, or **edit** an image offline.

## Model Selection Matrix
1. **Typography, Signs, Posters, Schematics, Diagrams** -> `img-qwen-image-21-turbo` (Qwen-Image-2.1-Turbo Q4_K_M)
2. **Photorealism or Reference-Image Editing** -> `img-flux3-klein` (FLUX.3 Image Klein Q4_0 + Qwen3-VL-4B + FLUX.2 VAE)
3. **Low-RAM / Fast Apache-2.0 Photorealism** -> `img-flux2-klein-4b` (FLUX.2 Klein 4B Q4_K_M + Qwen3-4B + FLUX.2 VAE)
4. **Ultra-Fast General / Structural / Low-VRAM** -> `img-z-image-turbo` (Z-Image-Turbo 6B Q4_K_M + Qwen3-4B + FLUX.1 VAE)

## Tools & CLI Commands
1. **Inspect stack & pick the best model:**
   - Tool: `select_image_gen_model(prompt="...", style="", reference_image="", prefer_speed=false)`
   - Portable CLI: `python ai/hermes/okv_hermes_tools.py select-image-model --prompt "<prompt>"`
2. **Generate offline PNG and auto-index into offline image search:**
   - Tool: `generate_offline_image(prompt="...", model_id="", width=512, height=512)`
   - Portable CLI: `python ai/hermes/okv_hermes_tools.py image-gen --prompt "<prompt>"`

## Rules
- ALWAYS run `select_image_gen_model` first to confirm which weights and `sd-cli` backend (CUDA / Vulkan / Metal / CPU) are ready on the current machine.
- Report the chosen model, rationale, output path (`ai/generated/...`), and note that generated images are automatically added to the offline image search index.
""",
        "okv-pirateface-models/SKILL.md": """---
name: okv-pirateface-models
description: Track, compare, and select top Stock and top Uncensored/Abliterated open-weight GGUF models from PirateFace (pirateface.co/models) matched to host RAM/VRAM.
version: 2.0.0
tags: [pirateface, gguf, models, stock, uncensored, abliterated]
---
# OKV PirateFace Stock & Uncensored Model Tracker

Use this skill when the user asks which stock or uncensored/abliterated models are installed, trending on `pirateface.co/models`, or best suited for their current machine's RAM/VRAM.

## Tools & CLI Commands
- Tool: `search_pirateface_models(track="all", refresh=false)` (`track`: `all`, `stock`, or `uncensored`)
- Portable CLI: `python ai/hermes/okv_hermes_tools.py pirateface --track all`

## Rules
- Clearly distinguish **Stock** vs. **Uncensored / Abliterated** tracks, seeder counts, GGUF quantization size, and RAM tier (`compact`, `laptop`, `workstation`).
- Note that all cataloged PirateFace entries include Hugging Face direct download URLs + SHA-256 checksums as well as BitTorrent magnet / webseed links.
""",
        "okv-field-manual-vault/SKILL.md": """---
name: okv-field-manual-vault
description: Search 6,472 public-release U.S. military field manuals, technical manuals, medical/TCCC guides, comms/signal, engineering, and survival references from the T.REX ARMS Field Manual Vault (ZIM + Markdown + PDF + EPUB + citation map).
version: 2.0.0
tags: [field-manuals, survival, medical, comms, engineering, kiwix, markdown]
---
# T.REX ARMS Field Manual Vault Skill

Use this skill for fieldcraft, land navigation, radio/communications, engineering, medical/TCCC, sustainment, and public-domain U.S. military doctrine/history questions.

## Tools & CLI Commands
1. **Search catalog index (`index.csv`, 6,472 manuals):**
   - Tool: `search_field_manuals(query="...", branch="", family="", limit=10)`
   - Portable CLI: `python ai/hermes/okv_hermes_tools.py field-manuals --query "<query>"`
2. **Search full-text ZIM via Kiwix:**
   - Tool: `search_kiwix_zims(query="...", book="field-manual-vault_eng", limit=5)`

## Rules
- Cite exact manual designation (e.g. `FM 4-25.11`, `TC 3-25.26`), edition date, and family/group.
- Always advise verifying critical medical, electrical, or safety procedures directly against the original PDF/ZIM document.
""",
        "okv-village-health/SKILL.md": """---
name: okv-village-health
description: Offline austere community health & clinical reference using Hesperian Health Guides (~2,100 chapters), WHO Model Lists of Essential Medicines (23rd Adult & 9th Children), WikiMed, and Borden Institute manuals.
version: 2.0.0
tags: [medical, hesperian, who-eml, austere-medicine, village-health, triage]
---
# OKV Village Health & Austere Care Skill

Use this skill for austere-setting health questions, first aid, dehydration/ORS, wound care, maternal/newborn warning signs, and essential medicines lookup **while offline**.

## Tools & CLI Commands
1. **Search Hesperian chapters & WHO Essential Medicines Lists:**
   - Tool: `search_resilience_guides(query="...", source="medical", limit=8)`
   - Portable CLI: `python ai/hermes/okv_hermes_tools.py resilience-search --query "<query>" --source medical`
2. **Cross-check WikiMed / MedlinePlus ZIMs:**
   - Tool: `search_kiwix_zims(query="...", book="mdwiki_en", limit=5)`

## Mandatory Safety Rules
- Lead with a clear disclaimer: educational reference only, not a substitute for professional care when reachable.
- Screen immediately for life-threatening red flags (severe bleeding, airway/breathing failure, shock, unresponsiveness, chest pain, severe dehydration, obstetric hemorrhage/eclampsia, stiff neck with high fever).
- NEVER invent or extrapolate drug dosages (especially pediatric/weight-based); cite exact Hesperian book/chapter or WHO EML list and instruct the user to verify the primary PDF/chapter directly.
""",
        "okv-farmer-mentor/SKILL.md": """---
name: okv-farmer-mentor
description: Offline regenerative agriculture, soil fertility, seed saving, livestock, and USDA home food preservation mentor using Appropedia, Gardenology, USDA 2015 Canning, USDA NAL, and Folkscanomy Agriculture.
version: 2.0.0
tags: [agriculture, farming, permaculture, canning, usda, food-preservation, seed-saving]
---
# OKV Sustainable Agriculture & Food Preservation Mentor

Use this skill for crop planning, composting, irrigation, pest management, seed saving, livestock care, and home food preservation offline.

## Tools & CLI Commands
- Tool: `search_kiwix_zims(query="...", limit=6)` and `search_resilience_guides(query="...", source="all", limit=6)`
- Portable CLI: `python ai/hermes/okv_hermes_tools.py resilience-search --query "<query>" --source all`

## Safety Rules
- Never guess low-acid pressure-canning times/PSI or wild plant/mushroom edibility; cite the verified **USDA 2015 Complete Guide to Home Canning** (`usda-2015`) or local botanical ZIMs directly.
""",
        "okv-energy-advisor/SKILL.md": """---
name: okv-energy-advisor
description: Offline off-grid solar PV, LiFePO4/lead-acid battery sizing, micro-hydro, biogas, potable water disinfection, and appropriate tech guidance backed by Energypedia, Appropedia, Low-Tech Magazine, iFixit, and zimgit-water.
version: 2.0.0
tags: [solar, off-grid, battery, energypedia, appropedia, water-purification, repair]
---
# OKV Off-Grid Energy, Water & Appropriate Tech Advisor

Use this skill for solar PV/battery sizing, inverter/BMS wiring, micro-hydro, biogas, rainwater harvesting, water disinfection (boiling, chlorination, SODIS, biosand), and repair workflows.

## Tools & CLI Commands
- Tool: `search_kiwix_zims(query="...", limit=6)` and `search_resilience_guides(query="...", source="all", limit=6)`
- Portable CLI: `python ai/hermes/okv_hermes_tools.py resilience-search --query "<query>" --source all`

## Safety Rules
- Show explicit Wh/day and fusing math; always include AC/DC electrical lockout, generator CO setback, and potable water disinfection safety warnings.
""",
        "okv-open-education/SKILL.md": """---
name: okv-open-education
description: Offline peer-reviewed OpenStax CC-BY textbooks, LibreTexts ZIMs, Khan Academy, PhET simulations, and MIT OCW curriculum search & tutoring.
version: 2.0.0
tags: [openstax, textbooks, stem, libretexts, education, curriculum, cc-by]
---
# OKV Open Education & OpenStax Textbook Skill

Use this skill to find offline peer-reviewed college & K-12 textbooks across mathematics, physics, chemistry, biology, anatomy, nursing, engineering, and humanities.

## Tools & CLI Commands
- Tool: `search_resilience_guides(query="...", source="openstax", limit=8)`
- Portable CLI: `python ai/hermes/okv_hermes_tools.py resilience-search --query "<query>" --source openstax`
""",
        "okv-audio-library/SKILL.md": """---
name: okv-audio-library
description: Search offline public-domain audiobooks (LibriVox), classical/Great 78 music, FSI spoken language courses, NASA Apollo & Old Time Radio audio, and birdsong field recordings.
version: 2.0.0
tags: [audio, librivox, music, classical, fsi, languages, birdsong, radio]
---
# OKV Offline Audio Library Skill

Use this skill whenever the user wants to find audiobooks, classical/historical music, language audio courses, historical speeches, Apollo mission audio, or wildlife/birdsong recordings offline.

## Tools & CLI Commands
- Tool: `search_audio_library(query="...", collection="all", limit=12)`
- Portable CLI: `python ai/hermes/okv_hermes_tools.py audio-search --query "<query>"`
""",
        "okv-voice-ai/SKILL.md": """---
name: okv-voice-ai
description: 100% offline Speech-to-Text (whisper.cpp) and natural Text-to-Speech (Piper ONNX voices) for hands-free agent interaction and audio transcription.
version: 2.0.0
tags: [voice, whisper, piper, stt, tts, speech, audio]
---
# OKV Offline Voice AI Skill (Whisper STT + Piper TTS)

Use this skill to check offline voice readiness, transcribe local audio files, or generate spoken WAV responses offline.

## Tools & CLI Commands
- Tool: `get_voice_stack()`, `transcribe_offline_audio(audio_path="...")`, `speak_offline_text(text="...")`
- Portable CLI: `python ai/hermes/okv_hermes_tools.py voice-stack`
""",
        "okv-visual-archives/SKILL.md": """---
name: okv-visual-archives
description: Search hundreds of thousands of offline CC0/public-domain images across Wikimedia Commons, Cleveland Museum of Art, Art Institute of Chicago, NASA Images, Smithsonian 2D & Poly Haven HDRIs/Textures.
version: 2.0.0
tags: [images, museums, wikimedia, nasa, smithsonian, cc0, art, hdri, textures]
---
# OKV Offline Visual Archives Skill

Use this skill to locate high-resolution offline artworks, botanical/medical plates, NASA spaceflight photos, Smithsonian specimens, and Poly Haven HDRIs/PBR textures.

## Tools & CLI Commands
- Tool: `search_offline_images(query="...", source="visual_archive", limit=12)`
- Portable CLI: `python ai/hermes/okv_hermes_tools.py image-search --query "<query>" --source visual_archive`
""",
        "okv-science-courseware/SKILL.md": """---
name: okv-science-courseware
description: Search offline PubMed Central OA biomedical papers, arXiv STEM PDFs, MIT OpenCourseWare courses, USGS 1:24k Topo Quads, Copernicus 30m DEM elevation tiles, Stack Exchange/Open Library dumps & Offline PyPI wheels.
version: 2.0.0
tags: [pubmed, arxiv, mit-ocw, usgs, copernicus, dem, pypi, science, gis]
---
# OKV Science, Courseware, GIS Terrain & Dev Vault Skill

Use this skill to search primary biomedical & STEM literature, MIT university courses, topographic/elevation GIS datasets, and air-gapped Python wheels.

## Tools & CLI Commands
- Tool: `search_bulk_knowledge(query="...", collection="all", limit=12)`
- Portable CLI: `python ai/hermes/okv_hermes_tools.py bulk-search --query "<query>"`
""",
        "okv-trades-workshop/SKILL.md": """---
name: okv-trades-workshop
description: Search offline Blacksmithing, Welding, Machining, Carpentry, Masonry, Plumbing, Wiring, Small Engines, Tractors, Water Wells, Veterinary, U.S. Navy NEETS Radio, Soap/Textiles & Bowditch Navigation manuals.
version: 2.0.0
tags: [blacksmith, welding, carpentry, plumbing, small-engines, veterinary, water, neets, soap, navigation]
---
# OKV Master Trades, Small Engines, Veterinary & Off-Grid Crafts Skill

Use this skill to locate practical shop, building, mechanical, veterinary, water-system, radio/electronics, craft chemistry, and maritime navigation manuals plus paired diagrams offline.

## Tools & CLI Commands
- Tool: `search_bulk_knowledge(query="...", collection="all", limit=12)` and `vector_search_multimodal(query="...")`
- Portable CLI: `python ai/hermes/okv_hermes_tools.py vector-search --query "<query>"`
- Check remaining workflow gaps: `python ai/hermes/okv_hermes_tools.py gaps`
""",
        "okv-k12-homeschool/SKILL.md": """---
name: okv-k12-homeschool
description: Search offline K-12 children's education, McGuffey Readers, Ray's Arithmetic, Montessori pedagogy, phonics, nature study, and OpenStax textbooks.
version: 2.0.0
tags: [k12, homeschool, phonics, mcguffey, arithmetic, montessori, children, education]
---
# OKV K-12 Homeschool, Literacy & Open Education Skill

Use this skill to retrieve age-appropriate reading primers, arithmetic workbooks, nature study guides, and OpenStax STEM textbooks 100% offline.

## Tools & CLI Commands
- Tool: `search_bulk_knowledge(query="...", collection="ia-k12-homeschool-literacy", limit=12)` and `search_resilience_guides(query="...", source="openstax")`
- Portable CLI: `python ai/hermes/okv_hermes_tools.py bulk-search --query "<query>" --collection ia-k12-homeschool-literacy`
""",
        "okv-top-torrents/SKILL.md": """---
name: okv-top-torrents
description: Search top open-licensed torrents across 8 categories and compute drive-size adaptive torrent budgets (0% metadata-only on <=16 GB up to 35% on 16 TB+).
version: 2.0.0
tags: [torrents, magnet, academic-torrents, kiwix, osm, aria2, drive-budget]
---
# OKV Drive-Adaptive Top Open Torrents Skill

Use this skill to discover top-seeded open torrents (Kiwix ZIMs, Academic Torrents, official Linux ISOs, PirateFace GGUFs, OSM Planet, Internet Archive) and size them to fit any drive safely.

## Tools & CLI Commands
- Tools: `search_top_torrents(query="...", category="", max_gb=None)` and `plan_torrent_budget(capacity_gb=None, override_pct=None)`
- Portable CLI: `python ai/hermes/okv_hermes_tools.py torrents-search --query "<query>"` and `python ai/hermes/okv_hermes_tools.py torrents-plan --drive-gb 8000`
""",
        "okv-lan-admin/SKILL.md": """---
name: okv-lan-admin
description: Inspect offline LAN sharing status, RFC1918 interfaces, users, groups, profiles, and pending/active device approvals.
version: 2.0.0
tags: [lan, local-network, users, devices, groups, rbac, caddy, https, qr]
---
# OKV Offline LAN Sharing & Device Access

Inspect LAN sharing state and connected devices safely over offline Wi-Fi/Ethernet:
- Tools: `get_lan_status()` and `list_lan_devices(status="")`
- Portable CLI: `python ai/hermes/okv_hermes_tools.py lan-status`
""",
    }


def _build_hermes_tool_bridge_script() -> str:
    return '''#!/usr/bin/env python3
"""Standalone OKV <-> Hermes Agent JSON tool bridge (works 100% offline from any vault drive)."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve()
VAULT_DIR = HERE.parent.parent.parent
APP_DIR = VAULT_DIR / "app"
if APP_DIR.exists() and str(APP_DIR) not in sys.path:
    sys.path.insert(0, str(APP_DIR))

from okv.bulk_sync import search_bulk_knowledge  # noqa: E402
from okv.hermes import search_field_manuals  # noqa: E402
from okv.image_search import (  # noqa: E402
    discover_image_gen_stack,
    generate_offline_image,
    index_vault_images,
    search_offline_images,
    select_best_image_model,
)
from okv.media_sync import search_audio_library  # noqa: E402
from okv.gaps import evaluate_gaps  # noqa: E402
from okv.pirateface import get_pirateface_models  # noqa: E402
from okv.resilience_sync import search_resilience_guides  # noqa: E402
from okv.torrents import plan_adaptive_torrents, search_top_torrents  # noqa: E402
from okv.vector_db import index_vault_vectors, vector_db_status, vector_search_multimodal  # noqa: E402
from okv.voice import discover_voice_stack  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser(description="OKV Offline Tool Bridge for Hermes Agent")
    ap.add_argument("--vault", default=str(VAULT_DIR))
    ap.add_argument("--kiwix-url", default="http://127.0.0.1:8080")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p1 = sub.add_parser("image-search")
    p1.add_argument("--query", required=True)
    p1.add_argument("--source", default="")
    p1.add_argument("--book", default="")
    p1.add_argument("--limit", type=int, default=12)

    sub.add_parser("image-index")

    p3 = sub.add_parser("select-image-model")
    p3.add_argument("--prompt", required=True)
    p3.add_argument("--style", default="")
    p3.add_argument("--reference", default="")
    p3.add_argument("--fast", action="store_true")

    p4 = sub.add_parser("image-gen")
    p4.add_argument("--prompt", required=True)
    p4.add_argument("--model", default="")
    p4.add_argument("--width", type=int, default=512)
    p4.add_argument("--height", type=int, default=512)
    p4.add_argument("--steps", type=int, default=0)

    p5 = sub.add_parser("pirateface")
    p5.add_argument("--track", default="all")
    p5.add_argument("--refresh", action="store_true")

    p6 = sub.add_parser("field-manuals")
    p6.add_argument("--query", required=True)
    p6.add_argument("--branch", default="")
    p6.add_argument("--family", default="")
    p6.add_argument("--limit", type=int, default=12)

    p7 = sub.add_parser("resilience-search")
    p7.add_argument("--query", required=True)
    p7.add_argument("--source", default="all")
    p7.add_argument("--limit", type=int, default=8)

    p8 = sub.add_parser("audio-search")
    p8.add_argument("--query", required=True)
    p8.add_argument("--collection", default="all")
    p8.add_argument("--limit", type=int, default=12)

    p9 = sub.add_parser("bulk-search")
    p9.add_argument("--query", required=True)
    p9.add_argument("--collection", default="all")
    p9.add_argument("--limit", type=int, default=12)

    p10 = sub.add_parser("vector-search")
    p10.add_argument("--query", required=True)
    p10.add_argument("--source", default="")
    p10.add_argument("--limit", type=int, default=10)

    sub.add_parser("vector-index")
    sub.add_parser("vector-status")

    p11 = sub.add_parser("gaps")
    p11.add_argument("--status", default="")
    p11.add_argument("--category", default="")

    p12 = sub.add_parser("torrents-search")
    p12.add_argument("--query", default="")
    p12.add_argument("--category", default="")
    p12.add_argument("--limit", type=int, default=15)

    p14 = sub.add_parser("lan-status")

    p13 = sub.add_parser("torrents-plan")
    p13.add_argument("--drive-gb", type=float, default=None)
    p13.add_argument("--pct", type=float, default=None)

    sub.add_parser("voice-stack")

    sub.add_parser("stack")

    args = ap.parse_args()
    vp = Path(args.vault).expanduser().resolve()

    if args.cmd == "image-search":
        res = search_offline_images(args.query, vault_dir=vp, kiwix_url=args.kiwix_url, source=args.source or None, book=args.book or None, limit=args.limit)
    elif args.cmd == "image-index":
        res = index_vault_images(vp, kiwix_url=args.kiwix_url)
    elif args.cmd == "select-image-model":
        res = select_best_image_model(args.prompt, vault_dir=vp, style=args.style or None, reference_image=args.reference or None, prefer_speed=args.fast)
    elif args.cmd == "image-gen":
        res = generate_offline_image(args.prompt, vault_dir=vp, model_id=args.model or None, width=args.width, height=args.height, steps=args.steps or None)
    elif args.cmd == "pirateface":
        data = get_pirateface_models(refresh=args.refresh, root=APP_DIR if APP_DIR.exists() else None)
        if args.track == "stock":
            res = {"fetched_at": data.get("fetched_at"), "stock": data.get("stock", [])}
        elif args.track == "uncensored":
            res = {"fetched_at": data.get("fetched_at"), "uncensored": data.get("uncensored", [])}
        else:
            res = data
    elif args.cmd == "field-manuals":
        res = search_field_manuals(args.query, vp, branch=args.branch or None, family=args.family or None, limit=args.limit)
    elif args.cmd == "resilience-search":
        res = search_resilience_guides(args.query, vp, source=args.source, limit=args.limit)
    elif args.cmd == "audio-search":
        res = search_audio_library(args.query, vp, collection=args.collection, limit=args.limit)
    elif args.cmd == "bulk-search":
        res = search_bulk_knowledge(args.query, vp, collection=args.collection, limit=args.limit)
    elif args.cmd == "vector-search":
        res = vector_search_multimodal(args.query, vault_dir=vp, kiwix_url=args.kiwix_url, source=args.source or None, limit_images=args.limit, limit_texts=args.limit)
    elif args.cmd == "vector-index":
        res = index_vault_vectors(vp)
    elif args.cmd == "vector-status":
        res = vector_db_status(vp)
    elif args.cmd == "gaps":
        res = evaluate_gaps(root=APP_DIR if APP_DIR.exists() else None, vault_dir=vp, status_filter=args.status or None, category_filter=args.category or None)
    elif args.cmd == "torrents-search":
        res = search_top_torrents(args.query, root=APP_DIR if APP_DIR.exists() else None, category=args.category or None, limit=args.limit)
    elif args.cmd == "torrents-plan":
        res = plan_adaptive_torrents(vault_dir=vp, capacity_gb=args.drive_gb, override_pct=args.pct, root=APP_DIR if APP_DIR.exists() else None)
    elif args.cmd == "lan-status":
        from okv.lan_auth import LANAccessStore
        from okv.lan_setup import discover_local_interfaces, load_lan_config, primary_lan_ip
        st_l = LANAccessStore(vp)
        devs = st_l.list_devices()
        res = {"ok": True, "primary_ip": primary_lan_ip(), "interfaces": discover_local_interfaces(), "config": load_lan_config(vp), "devices": devs}
    elif args.cmd == "voice-stack":
        res = discover_voice_stack(vp)
    else:
        res = discover_image_gen_stack(vp)

    print(json.dumps(res, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
'''


def hermes_status(
    vault_dir: Path | None,
    *,
    ai_port: int = 8089,
    kiwix_port: int = 8080,
) -> dict[str, Any]:
    """Inspect bundled NousResearch/hermes-agent, generated config, skills, and image tooling readiness."""
    hermes_cli = shutil.which("hermes")
    vp = Path(vault_dir).expanduser().resolve() if vault_dir and Path(vault_dir).exists() else None
    hermes_dir = (vp / "ai" / "hermes") if vp else None
    source_dir = None
    tarball = None
    if hermes_dir and hermes_dir.exists():
        for cand in sorted(hermes_dir.glob("hermes-agent*")):
            if cand.is_dir():
                source_dir = str(cand)
            elif cand.is_file() and cand.name.endswith((".tar.gz", ".zip")):
                tarball = str(cand)

    config_path = (hermes_dir / "config.yaml") if hermes_dir else None
    bridge_path = (hermes_dir / "okv_hermes_tools.py") if hermes_dir else None
    skills_dir = (hermes_dir / "skills") if hermes_dir else None
    installed_skills = sorted(
        str(p.parent.name) for p in skills_dir.glob("*/SKILL.md")
    ) if (skills_dir and skills_dir.exists()) else []

    img_stack = discover_image_gen_stack(vp)
    return {
        "ok": True,
        "hermes_cli_path": hermes_cli,
        "hermes_source_dir": source_dir,
        "hermes_archive": tarball,
        "bundled": bool(source_dir or tarball or hermes_cli),
        "configured": bool(config_path and config_path.exists() and bridge_path and bridge_path.exists()),
        "config_path": str(config_path) if config_path and config_path.exists() else None,
        "tool_bridge_path": str(bridge_path) if bridge_path and bridge_path.exists() else None,
        "skills_dir": str(skills_dir) if skills_dir and skills_dir.exists() else None,
        "skills": installed_skills,
        "openai_base_url": f"http://127.0.0.1:{ai_port}/v1",
        "kiwix_url": f"http://127.0.0.1:{kiwix_port}",
        "image_gen_ready_models": img_stack["ready_count"],
        "sd_cli_installed": img_stack["sd_cli"]["installed"],
        "siglip2_weights_present": img_stack["siglip2"]["weights_present"],
        "siglip2_mode": img_stack["siglip2"]["active_mode"],
    }


def setup_hermes_agent(
    vault_dir: Path,
    *,
    ai_port: int = 8089,
    kiwix_port: int = 8080,
    okv_port: int = 8765,
    preferred_model: str = "local-gguf",
) -> dict[str, Any]:
    """Provision Hermes Agent config, agentskills.io SKILL.md packs, tool bridge, and OS launchers on `vault_dir`."""
    vp = Path(vault_dir).expanduser().resolve()
    hermes_dir = vp / "ai" / "hermes"
    skills_dir = hermes_dir / "skills"
    memory_dir = hermes_dir / "memory"
    skills_dir.mkdir(parents=True, exist_ok=True)
    memory_dir.mkdir(parents=True, exist_ok=True)

    # 0. Provision organized SOUL.md library, domain-grouped toggleable SKILL.md packs & MCP server
    ag_ws = provision_agent_workspace(vp, ai_port=ai_port, kiwix_port=kiwix_port, okv_port=okv_port)

    # 1. Hermes Agent config.yaml wired to OKV local llama-server (OpenAI-compatible) + SOUL.md + MCP
    soul_path = str(vp / "ai" / "agents" / "SOUL.md").replace("\\", "/")
    org_skills_dir = str(vp / "ai" / "agents" / "skills").replace("\\", "/")
    mcp_script_path = str(ag_ws["mcp_server_script"]).replace("\\", "/")
    cfg_yaml = f"""# Portable Hermes Agent configuration — auto-generated by Offline Knowledge Vault v{__version__}
# Connects Hermes Agent directly to OKV's offline llama-server, SOUL.md, organized toggleable skills & MCP server.
provider: openai-compatible
model: {preferred_model}
api_base: http://127.0.0.1:{ai_port}/v1
api_key: okv-local-offline
temperature: 0.3
max_tokens: 1536
soul_file: "{soul_path}"

skills:
  directories:
    - "{org_skills_dir}"
    - "{str(skills_dir).replace(chr(92), '/')}"
    - "{str(vp / 'ai' / 'skills').replace(chr(92), '/')}"
  auto_load: true
  registry: "{str(vp / 'ai' / 'agents' / 'registry.json').replace(chr(92), '/')}"

mcp_servers:
  offline-knowledge-vault:
    command: "{'python' if sys.platform == 'win32' else 'python3'}"
    args:
      - "{mcp_script_path}"
    env:
      OKV_VAULT: "{str(vp).replace(chr(92), '/')}"

memory:
  enabled: true
  directory: "{str(memory_dir).replace(chr(92), '/')}"

okv_integration:
  vault_dir: "{str(vp).replace(chr(92), '/')}"
  okv_api_url: "http://127.0.0.1:{okv_port}"
  kiwix_url: "http://127.0.0.1:{kiwix_port}"
  tool_bridge: "{str(hermes_dir / 'okv_hermes_tools.py').replace(chr(92), '/')}"
  mcp_config: "{str(ag_ws['mcp_config_path']).replace(chr(92), '/')}"
  offline_mode: true
"""
    _write_lf(hermes_dir / "config.yaml", cfg_yaml)

    # 2. Standalone zero-dependency tool bridge script
    bridge_file = hermes_dir / "okv_hermes_tools.py"
    _write_lf(bridge_file, _build_hermes_tool_bridge_script())
    if sys.platform != "win32":
        try:
            os.chmod(bridge_file, 0o755)
        except OSError:
            pass

    # 3. SKILL.md skill packs
    written_skills: list[str] = []
    for rel, content in _build_hermes_skills().items():
        sp = skills_dir / rel
        _write_lf(sp, content)
        written_skills.append(str(sp))

    # 4. Cross-platform portable Hermes launchers
    win_bat = f"""@echo off
setlocal
set "VAULT=%~dp0.."
set "OPENAI_BASE_URL=http://127.0.0.1:{ai_port}/v1"
set "OPENAI_API_KEY=okv-local-offline"
set "HERMES_HOME=%VAULT%\\ai\\hermes"
echo ============================================================
echo   Hermes Agent (Offline Knowledge Vault Edition)
echo   Local LLM API : %OPENAI_BASE_URL%
echo   Hermes Home   : %HERMES_HOME%
echo ============================================================
where hermes >nul 2>nul
if %ERRORLEVEL%==0 (
  hermes %*
) else (
  echo [INFO] Standalone 'hermes' CLI not installed in PATH yet.
  echo [INFO] Running OKV built-in Hermes Agent runner instead...
  python "%VAULT%\\app\\scripts\\okv.py" hermes --vault "%VAULT%" %*
)
"""
    _write_crlf(vp / "ai" / "run-hermes-windows.bat", win_bat)

    unix_sh = f"""#!/usr/bin/env bash
set -euo pipefail
VAULT="$(cd "$(dirname "$0")/.." && pwd)"
export OPENAI_BASE_URL="http://127.0.0.1:{ai_port}/v1"
export OPENAI_API_KEY="okv-local-offline"
export HERMES_HOME="$VAULT/ai/hermes"
echo "============================================================"
echo "  Hermes Agent (Offline Knowledge Vault Edition)"
echo "  Local LLM API : $OPENAI_BASE_URL"
echo "  Hermes Home   : $HERMES_HOME"
echo "============================================================"
if command -v hermes >/dev/null 2>&1; then
  exec hermes "$@"
else
  exec python3 "$VAULT/app/scripts/okv.py" hermes --vault "$VAULT" "$@"
fi
"""
    for lname in ("run-hermes-linux.sh", "run-hermes-macos.command"):
        lp = vp / "ai" / lname
        _write_lf(lp, unix_sh)
        if sys.platform != "win32":
            try:
                os.chmod(lp, 0o755)
            except OSError:
                pass

    st = hermes_status(vp, ai_port=ai_port, kiwix_port=kiwix_port)
    st["written_skills"] = written_skills
    st["agent_workspace"] = ag_ws
    st["generated_at"] = dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")
    return st


def run_hermes_agent_task(
    prompt: str,
    *,
    vault_dir: Path | None,
    ai_harness: Any = None,
    db: Any = None,
    catalog_file: Path | None = None,
    status_file: Path | None = None,
    metrics_file: Path | None = None,
    kiwix_port: int = 8080,
    execute_generation: bool = False,
) -> dict[str, Any]:
    """Run an agentic Hermes workflow combining image search, smart image-gen model routing, PirateFace & OKV AI."""
    p_low = (prompt or "").lower()
    kiwix_url = f"http://127.0.0.1:{kiwix_port}"
    actions: list[dict[str, Any]] = []

    wants_gen = bool(re.search(r"\b(generate|create|draw|render|make an image|make a picture|illustrate|design a poster|edit image)\b", p_low))
    wants_img_search = bool(re.search(r"\b(image|picture|photo|diagram|illustration|visual|show me|find images|search images|look like)\b", p_low))
    wants_pf = bool(re.search(r"\b(pirateface|uncensored|abliterated|obliterated|stock model|top models)\b", p_low))
    wants_fm = bool(re.search(r"\b(field manuals?|fm \d|atp \d|tc \d|tm \d|trex|t\.rex|tccc|doctrine|land nav|patrol|fieldcraft)\b", p_low))
    wants_resil = bool(re.search(
        r"\b(hesperian|where there is no doctor|who eml|essential medicines?|village health|midwife|childbirth|dehydration|bleeding|wound|antibiotic|triage|openstax|textbook|anatomy|nursing|canning|farming|solar|energypedia)\b",
        p_low,
    ))
    wants_audio = bool(re.search(r"\b(audiobooks?|librivox|classical music|symphony|78rpm|fsi language|birdsong|old time radio|apollo audio|listen)\b", p_low))
    wants_bulk = bool(re.search(r"\b(pubmed|pmc|arxiv|mit ocw|opencourseware|usgs topo|copernicus|dem|elevation|pypi|wheel|stackexchange dump|open library)\b", p_low))

    image_results = None
    image_selection = None
    generated_image = None
    pirateface_data = None
    field_manual_results = None
    resilience_results = None
    audio_results = None
    bulk_results = None

    if wants_img_search or wants_gen:
        # Clean search terms for image lookup
        q_clean = re.sub(r"\b(find|search|show me|generate|create|draw|render|images? of|pictures? of|photos? of|offline)\b", " ", prompt, flags=re.I)
        q_clean = re.sub(r"\s+", " ", q_clean).strip() or prompt
        image_results = search_offline_images(q_clean, vault_dir=vault_dir, kiwix_url=kiwix_url, limit=8)
        actions.append({"tool": "search_offline_images", "query": q_clean, "hits": image_results["count"]})

    if wants_gen or re.search(r"\b(best image|image model|flux|z-image|qwen-image|stable diffusion)\b", p_low):
        image_selection = select_best_image_model(prompt, vault_dir=vault_dir)
        actions.append({
            "tool": "select_image_gen_model",
            "selected": image_selection["selected"]["id"],
            "ready": image_selection["selected"]["ready"],
        })
        if execute_generation and wants_gen and vault_dir and image_selection["selected"]["ready"]:
            generated_image = generate_offline_image(prompt, vault_dir=vault_dir, model_id=image_selection["selected"]["id"])
            actions.append({"tool": "generate_offline_image", "ok": generated_image.get("ok"), "path": generated_image.get("rel_path")})

    if wants_pf:
        try:
            pirateface_data = get_pirateface_models(refresh=False, root=ai_harness.root if ai_harness else None)
            actions.append({
                "tool": "search_pirateface_models",
                "stock": len(pirateface_data.get("stock") or []),
                "uncensored": len(pirateface_data.get("uncensored") or []),
            })
        except Exception as ex:
            actions.append({"tool": "search_pirateface_models", "error": str(ex)})

    if wants_fm and vault_dir:
        q_fm = re.sub(r"\b(field manual|vault|search|find|manuals? on|about)\b", " ", prompt, flags=re.I)
        q_fm = re.sub(r"\s+", " ", q_fm).strip() or prompt
        field_manual_results = search_field_manuals(q_fm, vault_dir, limit=8)
        actions.append({"tool": "search_field_manuals", "query": q_fm, "matched": field_manual_results.get("matched", 0)})

    if wants_resil and vault_dir:
        src_hint = "openstax" if ("openstax" in p_low or "textbook" in p_low) else (
            "medical" if re.search(r"\b(hesperian|doctor|who|eml|medicine|health|midwife|bleeding|wound|dehydration|triage|antibiotic)\b", p_low) else "all"
        )
        resilience_results = search_resilience_guides(prompt, vault_dir, source=src_hint, limit=8)
        actions.append({
            "tool": "search_resilience_guides",
            "source": src_hint,
            "matched": resilience_results.get("total_matches", 0),
        })

    if wants_audio and vault_dir:
        audio_results = search_audio_library(prompt, vault_dir, limit=8)
        actions.append({"tool": "search_audio_library", "matched": audio_results.get("total_matches", 0)})

    if wants_bulk and vault_dir:
        bulk_results = search_bulk_knowledge(prompt, vault_dir, limit=8)
        actions.append({"tool": "search_bulk_knowledge", "matched": bulk_results.get("total_matches", 0)})

    # If local LLM harness is provided, synthesize a grounded Hermes response using tool context
    llm_reply = None
    if ai_harness is not None:
        context_bits: list[str] = []
        if image_results and image_results.get("images"):
            lines = [f"- [{im['source_kind']}] {im['title']} ({im.get('book') or ''}): {im['path_or_url']}" for im in image_results["images"][:6]]
            context_bits.append("OFFLINE IMAGE SEARCH RESULTS:\n" + "\n".join(lines))
        if image_selection:
            sel = image_selection["selected"]
            context_bits.append(
                f"RECOMMENDED IMAGE-GEN MODEL: {sel['name']} (id={sel['id']}, ready={sel['ready']}, score={sel['score']}, reasons={'; '.join(sel['reasons'])})"
            )
        if generated_image and generated_image.get("ok"):
            context_bits.append(f"GENERATED OFFLINE IMAGE: {generated_image['rel_path']} ({generated_image['width']}x{generated_image['height']}) using {generated_image['model_name']}")
        if field_manual_results and field_manual_results.get("results"):
            fml = [f"- {r['designation']} ({r['edition_date']}): {r['title']} [{r['family']}/{r['group']}]" for r in field_manual_results["results"][:6]]
            context_bits.append("FIELD MANUAL VAULT MATCHES:\n" + "\n".join(fml))
        if resilience_results and resilience_results.get("results"):
            rgl = [
                f"- [{r['source']}] {r['title']} ({r['rel_path']}): {(r.get('snippet') or '')[:160]}"
                for r in resilience_results["results"][:6]
            ]
            context_bits.append("RESILIENCE & OPEN-EDUCATION GUIDES:\n" + "\n".join(rgl))
        if pirateface_data:
            s_top = ", ".join(x["repo_id"] for x in (pirateface_data.get("stock") or [])[:5])
            u_top = ", ".join(x["repo_id"] for x in (pirateface_data.get("uncensored") or [])[:5])
            context_bits.append(f"PIRATEFACE TOP STOCK: {s_top}\nPIRATEFACE TOP UNCENSORED: {u_top}")

        aug_prompt = prompt
        if context_bits:
            aug_prompt = f"{prompt}\n\n[Hermes Agent Offline Tool Results]\n" + "\n\n".join(context_bits)
        try:
            llm_reply = ai_harness.chat(
                aug_prompt,
                use_rag=True,
                execute_tools=True,
                db=db,
                catalog_file=catalog_file,
                status_file=status_file,
                metrics_file=metrics_file,
            )
        except Exception as ex:
            llm_reply = {"answer": f"Hermes tool results ready (LLM backend offline: {ex})", "backend": "hermes-tools-only"}

    summary_lines: list[str] = []
    if llm_reply and (llm_reply.get("reply") or llm_reply.get("answer")):
        answer = llm_reply.get("reply") or llm_reply.get("answer")
    else:
        if vault_dir and not image_results:
            try:
                from .vector_db import vector_search_multimodal
                mm = vector_search_multimodal(prompt, vault_dir=vault_dir, kiwix_url=kiwix_url, limit_images=6, limit_texts=6, limit_audio=4)
                if mm.get("images") or mm.get("texts"):
                    image_results = {"query": prompt, "count": len(mm.get("images") or []), "images": mm.get("images") or []}
                    summary_lines.append(mm.get("spoken_summary") or "")
            except Exception:
                pass
        if image_results and not summary_lines:
            summary_lines.append(f"Found {image_results['count']} offline image(s) matching '{image_results['query']}'.")
        if image_selection:
            sel = image_selection["selected"]
            summary_lines.append(f"Selected image-gen model: {sel['name']} (ready={sel['ready']}; {', '.join(sel['reasons'])}).")
        if generated_image and generated_image.get("ok"):
            summary_lines.append(f"Generated offline image at {generated_image['rel_path']}.")
        if field_manual_results and field_manual_results.get("results"):
            summary_lines.append(f"Matched {field_manual_results['matched']} publication(s) in the Field Manual Vault.")
        if resilience_results and resilience_results.get("results"):
            summary_lines.append(
                f"Matched {resilience_results['total_matches']} resilience/open-education guide(s) across Hesperian, WHO EML & OpenStax."
            )
        if audio_results and audio_results.get("results"):
            summary_lines.append(f"Matched {audio_results['total_matches']} offline audio track(s).")
        if bulk_results and bulk_results.get("results"):
            summary_lines.append(f"Matched {bulk_results['total_matches']} offline science/courseware/GIS vault item(s).")
        if pirateface_data:
            summary_lines.append(
                f"PirateFace tracker loaded ({len(pirateface_data.get('stock', []))} stock, {len(pirateface_data.get('uncensored', []))} uncensored)."
            )
        answer = "\n".join(summary_lines) or "Hermes Agent ready. Ask to search offline images, pick/run an image-gen model, inspect PirateFace models, query Field Manuals, or search Hesperian/WHO EML/OpenStax/Audio/Science vaults."

    return {
        "ok": True,
        "agent": "hermes-okv",
        "prompt": prompt,
        "answer": answer,
        "actions": actions,
        "image_results": image_results,
        "image_selection": image_selection,
        "generated_image": generated_image,
        "pirateface": pirateface_data,
        "field_manuals": field_manual_results,
        "resilience_guides": resilience_results,
        "audio_library": audio_results,
        "bulk_knowledge": bulk_results,
        "llm_meta": {k: v for k, v in (llm_reply or {}).items() if k != "answer"},
    }
