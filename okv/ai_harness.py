"""Cross-platform offline AI agent harness (llama.cpp GGUF + Ollama) with per-model custom skills & live DB tools."""
from __future__ import annotations

import datetime as dt
import html as html_lib
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

from . import config_dir, human_bytes
from .catalog import load_catalog
from .database import VaultDatabase, direct_search
from .downloader import extract_runtime_archive
from .exporters import (
    export_aria2,
    export_csv,
    export_json,
    export_links_txt,
    export_markdown,
    export_pdf,
    export_png,
    export_svg,
)
from .agent_registry import (
    list_agent_templates,
    list_modular_skills,
    list_subagents,
    run_specialized_agent,
    spawn_specialized_agent,
    stop_subagent,
    toggle_modular_skill,
)
from .bulk_sync import search_bulk_knowledge
from .hermes import search_field_manuals
from .image_search import generate_offline_image, search_offline_images, select_best_image_model
from .media_sync import search_audio_library
from .metrics import load_metrics
from .pirateface import get_pirateface_models
from .vector_db import index_vault_vectors, vector_search_multimodal
from .resilience_sync import search_resilience_guides
from .voice import discover_voice_stack, speak_offline_text, transcribe_offline_audio
from .skills import (
    build_skill_pack,
    list_model_profiles,
    materialize_skill_pack,
    resolve_model_profile,
    route_skills,
)

MODEL_RECOMMENDATIONS = [
    ("llm-gemma4-26b-a4b-gguf", 16_947_541_728, "Gemma 4 26B-A4B MoE (UD-Q4_K_M, 16.95 GB, Apache-2.0)"),
    ("llm-qwen35-27b-gguf", 16_740_812_704, "Qwen 3.5 27B (Q4_K_M, 16.74 GB, Apache-2.0)"),
    ("llm-gpt-oss-20b-gguf", 11_624_759_488, "gpt-oss 20B MoE (Q4_K_M, 11.62 GB, Apache-2.0)"),
    ("llm-gemma4-12b-gguf", 7_121_861_440, "Gemma 4 12B IT (Q4_K_M, 7.12 GB, Apache-2.0)"),
    ("llm-qwen35-9b-gguf", 5_680_522_464, "Qwen 3.5 9B (Q4_K_M, 5.68 GB, Apache-2.0)"),
    ("llm-gemma4-e4b-gguf", 4_977_171_584, "Gemma 4 E4B IT (Q4_K_M, 4.98 GB, Apache-2.0)"),
    ("llm-gemma4-e2b-gguf", 3_106_738_272, "Gemma 4 E2B IT (Q4_K_M, 3.11 GB, Apache-2.0)"),
    ("llm-qwen35-4b-gguf", 2_740_937_888, "Qwen 3.5 4B (Q4_K_M, 2.74 GB, Apache-2.0)"),
    ("llm-qwen35-2b-gguf", 1_280_835_840, "Qwen 3.5 2B (Q4_K_M, 1.28 GB, Apache-2.0)"),
    ("llm-qwen35-0.8b-gguf", 532_517_120, "Qwen 3.5 0.8B (Q4_K_M, 533 MB, Apache-2.0)"),
    ("llm-smollm2-360m-gguf", 270_590_880, "SmolLM2 360M Instruct (Q4_K_M, 271 MB, Apache-2.0)"),
    ("llm-gemma3-270m-gguf", 253_115_424, "Gemma 3 270M IT (Q4_K_M, 253 MB)"),
]


def recommend_model_for_bytes(remaining_bytes: int, *, reserve_runtime_bytes: int = 55_000_000) -> dict[str, Any] | None:
    """Pick the most capable direct-download GGUF model that fits in `remaining_bytes`."""
    budget = remaining_bytes - reserve_runtime_bytes
    for eid, size_b, label in MODEL_RECOMMENDATIONS:
        if size_b <= budget:
            return {"id": eid, "size_bytes": size_b, "size_human": human_bytes(size_b), "label": label}
    return None


def openai_tool_schemas(*, allow_sql: bool = True) -> list[dict[str, Any]]:
    """OpenAI-compatible function tool definitions exposed to local llama-server / Ollama models."""
    tools: list[dict[str, Any]] = [
        {
            "type": "function",
            "function": {
                "name": "search_vault",
                "description": "Search the Offline Knowledge Vault (SQLite FTS5 BM25 or direct catalog fallback). Supports phrases and AND/OR/NOT.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "query": {"type": "string", "description": "Search terms"},
                        "category": {"type": "string", "description": "Optional category slug (medical, survival, reference, maps, tech, books, education, science, language, software, ai)"},
                        "tier": {"type": "integer", "description": "Optional kit tier: 2, 64, 256, 1000, or 4000"},
                        "format": {"type": "string", "description": "Optional normalized format (zim, gguf, pmtiles, osm.pbf, mwm, pdf, iso)"},
                        "max_gb": {"type": "number", "description": "Optional maximum size in decimal GB"},
                        "limit": {"type": "integer", "description": "Max items (1-20)", "default": 6},
                    },
                    "required": ["query"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "get_entry_details",
                "description": "Get full metadata, notes, links, relations/variants, snapshot history & local status for one entry ID.",
                "parameters": {
                    "type": "object",
                    "properties": {"entry_id": {"type": "string", "description": "Exact catalog entry ID"}},
                    "required": ["entry_id"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "pull_links",
                "description": "Extract verified download URLs, SHA-256/MD5 checksums, Metalinks (.meta4), torrents, and repo links.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "entry_id": {"type": "string", "description": "Optional single entry ID"},
                        "query": {"type": "string", "description": "Optional search query"},
                        "link_type": {"type": "string", "description": "Optional filter: primary, latest_download, checksum, metalink, torrent, repository, directory"},
                    },
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "search_local_docs",
                "description": "Search full-text contents of local .md, .txt, .html, .pdf & archive files indexed inside the vault drive.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "query": {"type": "string"},
                        "limit": {"type": "integer", "default": 6},
                    },
                    "required": ["query"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "search_kiwix_zims",
                "description": "Run Xapian full-text search inside mounted .zim files (Wikipedia, WikiMed, CDC, iFixit, survival manuals) via local kiwix-serve.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "query": {"type": "string", "description": "Article search query"},
                        "book": {"type": "string", "description": "Optional ZIM book prefix filter (e.g. zimgit-water_en)"},
                        "limit": {"type": "integer", "default": 5},
                    },
                    "required": ["query"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "read_kiwix_article",
                "description": "Read plain-text excerpt of a specific article path returned by search_kiwix_zims.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "path": {"type": "string", "description": "Relative URL path from search_kiwix_zims"},
                        "max_chars": {"type": "integer", "default": 2400},
                    },
                    "required": ["path"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "get_cadence_metrics",
                "description": "Retrieve real observed vs stated average update interval (days), snapshot age, and next expected release date.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "entry_id": {"type": "string", "description": "Optional single repo ID"},
                        "category": {"type": "string", "description": "Optional category slug"},
                    },
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "export_results",
                "description": "Generate a downloadable PDF (with clickable hyperlinks), PNG image, SVG, CSV, JSON, Markdown, TXT, or aria2c file.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "query": {"type": "string", "description": "Search query for items to include"},
                        "entry_ids": {"type": "array", "items": {"type": "string"}, "description": "Explicit entry IDs"},
                        "category": {"type": "string"},
                        "format": {"type": "string", "enum": ["pdf", "png", "svg", "csv", "json", "md", "txt", "aria2"], "default": "pdf"},
                        "title": {"type": "string"},
                    },
                    "required": ["format"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "search_offline_images",
                "description": "Search offline images across mounted Kiwix ZIM illustrations, synced visual archives, 3D renders/textures, and local vault folders using hybrid Dense Vector DB + SQLite FTS5 + optional SigLIP2.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "query": {"type": "string", "description": "Visual search query"},
                        "source": {"type": "string", "description": "Optional filter: local, visual_archive, model_3d_texture, kiwix_zim, generated, field_manual"},
                        "book": {"type": "string", "description": "Optional ZIM book or collection prefix filter"},
                        "limit": {"type": "integer", "default": 10},
                    },
                    "required": ["query"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "vector_search_multimodal",
                "description": "Zero-LLM multimodal vector database search returning matching offline images paired directly with relevant text guides (Hesperian, Field Manuals, OpenStax, Curated Field Guides, Car Manuals, Kiwix) AND matching audio tracks + spoken summary.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "query": {"type": "string", "description": "Natural-language search query across images, text, and audio"},
                        "source": {"type": "string", "description": "Optional image source filter"},
                        "limit_images": {"type": "integer", "default": 8},
                        "limit_texts": {"type": "integer", "default": 8},
                        "limit_audio": {"type": "integer", "default": 4},
                        "include_audio": {"type": "boolean", "default": True},
                    },
                    "required": ["query"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "index_vault_vectors",
                "description": "Index all vault images, visual archives, 3D textures, medical/field/car guides, textbooks, and audio tracks into the offline SQLite dense vector database (zero external dependencies).",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "max_images": {"type": "integer", "default": 25000},
                        "max_texts": {"type": "integer", "default": 40000},
                    },
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "get_vault_gaps",
                "description": "Inspect the living workflow gaps & roadmap tracker (`gaps.yaml`) showing open, in-progress, and filled knowledge, media, tool, vector-DB, and workflow gaps.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "status": {"type": "string", "description": "Optional filter: open, in_progress, filled"},
                        "category": {"type": "string", "description": "Optional filter: knowledge, media, tools, ai-vector, workflow, hardware"},
                    },
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "search_top_torrents",
                "description": "Search the scored, open-licensed Top Torrents registry across 8 major categories (Reference, Medical/Survival, Open Science/Academic Torrents, Books/Education, Open-Weight AI, Maps/GIS, Rescue OS, Audio/Film/3D).",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "query": {"type": "string", "description": "Keyword search query"},
                        "category": {"type": "string", "description": "Optional category filter"},
                        "max_gb": {"type": "number", "description": "Optional maximum torrent size in GB"},
                        "limit": {"type": "integer", "default": 15},
                    },
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "plan_torrent_budget",
                "description": "Compute a drive-adaptive keep/download/upgrade/prune Top Torrents plan tailored to the connected vault's free space or a simulated drive capacity (2 GB to 16 TB+).",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "capacity_gb": {"type": "number", "description": "Optional simulated drive size in GB (e.g. 64, 256, 1000, 4000, 8000)"},
                        "override_pct": {"type": "number", "description": "Optional drive percentage override (0-85)"},
                    },
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "get_lan_status",
                "description": "Inspect offline LAN sharing configuration, detected RFC1918 interfaces, user/group/profile counts, pending device approvals, and Caddy HTTPS status.",
                "parameters": {"type": "object", "properties": {}},
            },
        },
        {
            "type": "function",
            "function": {
                "name": "list_lan_devices",
                "description": "List paired, active, paused, revoked, and pending-approval LAN devices registered on the offline vault.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "status": {"type": "string", "description": "Optional filter: pending_approval, active, paused, revoked"},
                    },
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "select_image_gen_model",
                "description": "Select the best installed local GGUF image-generation model (FLUX.3 Image Klein, FLUX.2 Klein 4B, Z-Image-Turbo, Qwen-Image-2.1-Turbo) based on prompt intent and host RAM/VRAM.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "prompt": {"type": "string", "description": "Image generation prompt"},
                        "style": {"type": "string", "description": "Optional style hint (photorealistic, diagram, poster, fast)"},
                        "reference_image": {"type": "string", "description": "Optional path to reference image for editing"},
                        "prefer_speed": {"type": "boolean", "default": False},
                    },
                    "required": ["prompt"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "generate_offline_image",
                "description": "Generate an image 100% offline using bundled stable-diffusion.cpp and the optimal local image-gen model, then auto-index it for offline image search.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "prompt": {"type": "string", "description": "Detailed image prompt"},
                        "model_id": {"type": "string", "description": "Optional explicit model id (img-flux3-klein, img-flux2-klein-4b, img-z-image-turbo, img-qwen-image-21-turbo)"},
                        "width": {"type": "integer", "default": 512},
                        "height": {"type": "integer", "default": 512},
                        "steps": {"type": "integer"},
                    },
                    "required": ["prompt"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "search_pirateface_models",
                "description": "Return top Stock and top Uncensored/Abliterated open-weight GGUF models tracked from pirateface.co/models with seeders, RAM tier, and direct download metadata.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "track": {"type": "string", "enum": ["all", "stock", "uncensored"], "default": "all"},
                        "refresh": {"type": "boolean", "default": False},
                    },
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "search_field_manuals",
                "description": "Search the 6,472 public-release U.S. military field manuals in the T.REX ARMS Field Manual Vault by designation, title, branch, or family.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "query": {"type": "string", "description": "Manual designation or topic (e.g. 'FM 4-25.11', 'land navigation', 'radio')"},
                        "branch": {"type": "string", "description": "Optional branch filter (army, usmc, af, navy, joint)"},
                        "family": {"type": "string", "description": "Optional family filter"},
                        "limit": {"type": "integer", "default": 10},
                    },
                    "required": ["query"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "search_resilience_guides",
                "description": "Search offline Hesperian Health Guides (~2,100 clinical chapters), WHO Model Lists of Essential Medicines (23rd Adult & 9th Children), and OpenStax CC-BY textbooks installed on the vault drive.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "query": {"type": "string", "description": "Clinical, resilience, or textbook search query (e.g. 'dehydration', 'bleeding', 'essential medicines', 'anatomy')"},
                        "source": {"type": "string", "enum": ["all", "hesperian", "medical", "who", "openstax", "education"], "default": "all", "description": "Optional source filter"},
                        "limit": {"type": "integer", "default": 8},
                    },
                    "required": ["query"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "search_audio_library",
                "description": "Search offline synced public-domain audiobooks (LibriVox), classical/Great 78 music, FSI spoken language courses, NASA/OTR historical audio, and birdsong field recordings.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "query": {"type": "string", "description": "Audio search query (title, author, composer, language, species, or mission)"},
                        "collection": {"type": "string", "default": "all", "description": "Optional collection ID filter"},
                        "limit": {"type": "integer", "default": 12},
                    },
                    "required": ["query"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "search_bulk_knowledge",
                "description": "Search synced PubMed Central OA biomedical papers, arXiv STEM papers, MIT OpenCourseWare courses, USGS 1:24k Topo Quads, Copernicus 30m DEM tiles, Stack Exchange/Open Library dumps, and Offline PyPI packages.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "query": {"type": "string", "description": "Paper, course, topographic quad, DEM tile, or Python package query"},
                        "collection": {"type": "string", "default": "all", "description": "Optional collection ID filter"},
                        "limit": {"type": "integer", "default": 12},
                    },
                    "required": ["query"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "get_voice_stack",
                "description": "Inspect bundled offline Whisper.cpp Speech-to-Text (STT) and Piper Text-to-Speech (TTS) binaries and neural voice models.",
                "parameters": {"type": "object", "properties": {}},
            },
        },
        {
            "type": "function",
            "function": {
                "name": "transcribe_offline_audio",
                "description": "Transcribe a local audio file 100% offline using bundled whisper.cpp and local Whisper GGML/GGUF models.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "audio_path": {"type": "string", "description": "Path to local WAV audio file"},
                        "model_hint": {"type": "string", "default": ""},
                        "language": {"type": "string", "default": "auto"},
                    },
                    "required": ["audio_path"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "speak_offline_text",
                "description": "Synthesize natural spoken WAV audio 100% offline using bundled Piper TTS and local ONNX voice models.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "text": {"type": "string", "description": "Text to synthesize into spoken offline WAV"},
                        "voice_hint": {"type": "string", "default": ""},
                    },
                    "required": ["text"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "list_agent_skills",
                "description": "List all organized modular OKV skills across domains with live ON/OFF status for the coordinator or a specialized sub-agent.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "agent_id": {"type": "string", "default": "coordinator"},
                        "domain": {"type": "string", "description": "Optional domain filter (core, visual, models, home-automation, sysadmin, field-ops, creative-office, engineering, security, resilience, education)"},
                        "enabled_only": {"type": "boolean", "default": False},
                    },
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "toggle_skill",
                "description": "Dynamically turn a modular OKV skill ON or OFF for the coordinator or any active sub-agent and persist immediately.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "skill_id": {"type": "string", "description": "Skill ID (e.g. okv-village-health, okv-farmer-mentor, okv-energy-advisor, okv-open-education, okv-home-assistant, okv-linux-rescue)"},
                        "enabled": {"type": "boolean", "description": "True to turn skill ON, False to turn skill OFF"},
                        "agent_id": {"type": "string", "default": "coordinator"},
                    },
                    "required": ["skill_id", "enabled"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "spawn_subagent",
                "description": "Spin up a new specialized sub-agent preloaded with a dedicated SOUL.md persona, scoped modular skills, and a specialized tool allowlist.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "template": {
                            "type": "string",
                            "enum": [
                                "visual-analyst", "home-automation", "sysadmin-linux", "field-ops",
                                "creative-media", "security-crypto", "village-health-worker",
                                "farmer-mentor", "energy-advisor", "media-curator",
                                "science-researcher", "coordinator",
                            ],
                            "description": "Specialized SOUL.md template",
                        },
                        "name": {"type": "string", "description": "Optional human-readable sub-agent name"},
                        "task": {"type": "string", "description": "Mission or task summary for the sub-agent"},
                        "skills": {"type": "array", "items": {"type": "string"}, "description": "Optional custom list of skill IDs to enable"},
                        "tools": {"type": "array", "items": {"type": "string"}, "description": "Optional explicit tool allowlist"},
                    },
                    "required": ["template"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "run_subagent",
                "description": "Execute a prompt inside an active spun-up specialized sub-agent using only its SOUL.md, enabled skills, and allowed tools.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "agent_id": {"type": "string", "description": "Agent ID returned by spawn_subagent"},
                        "prompt": {"type": "string", "description": "Task or question for the sub-agent"},
                    },
                    "required": ["agent_id", "prompt"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "list_subagents",
                "description": "List all active/stopped specialized sub-agents, available SOUL.md templates, and each agent's enabled skills & tools.",
                "parameters": {"type": "object", "properties": {}},
            },
        },
        {
            "type": "function",
            "function": {
                "name": "stop_subagent",
                "description": "Stop and archive a spawned specialized sub-agent by agent_id.",
                "parameters": {
                    "type": "object",
                    "properties": {"agent_id": {"type": "string"}},
                    "required": ["agent_id"],
                },
            },
        },
    ]
    if allow_sql:
        tools.append({
            "type": "function",
            "function": {
                "name": "query_vault_sql",
                "description": "Execute a strictly read-only SELECT/WITH SQL query against SQLite vault.db (tables: entries, entry_tiers, entry_links, entry_tags, entry_relations, snapshot_history, local_files, local_documents, agent_skills).",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "sql": {"type": "string", "description": "Read-only SELECT/WITH statement with LIMIT"},
                        "max_rows": {"type": "integer", "default": 25},
                    },
                    "required": ["sql"],
                },
            },
        })
    return tools


def parse_inline_tool_calls(text: str) -> list[dict[str, Any]]:
    """Parse tool invocations emitted by compact models via ```tool {...}``` or [[TOOL:name|k=v]]."""
    calls: list[dict[str, Any]] = []
    if not text:
        return calls
    # 1. Fenced ```tool / ```json tool blocks
    for m in re.finditer(r"```(?:tool|tool_call)\s*(\{.*?\})\s*```", text, re.S | re.I):
        try:
            obj = json.loads(m.group(1))
            if isinstance(obj, dict) and obj.get("name"):
                args = obj.get("arguments") or obj.get("args") or {}
                if isinstance(args, dict):
                    calls.append({"name": str(obj["name"]), "arguments": args})
        except Exception:
            continue
    # 2. Compact [[TOOL:name|key=val|key2=val2]] syntax for tiny 270M-360M models
    for m in re.finditer(r"\[\[TOOL:([a-zA-Z0-9_]+)((?:\|[^\]]*)?)\]\]", text):
        tname = m.group(1).strip()
        raw_args = m.group(2) or ""
        args: dict[str, Any] = {}
        for part in raw_args.split("|"):
            part = part.strip()
            if not part or "=" not in part:
                continue
            k, v = part.split("=", 1)
            k = k.strip()
            v = v.strip().strip("'\"")
            if v.isdigit():
                args[k] = int(v)
            else:
                args[k] = v
        calls.append({"name": tname, "arguments": args})
    return calls


class AIHarness:
    """Manages local `llama-server` (Windows & Linux) or Ollama + per-model custom skills & DB tools."""

    def __init__(
        self,
        root: Path,
        vault_dir: Path | None = None,
        *,
        port: int = 8089,
        kiwix_port: int = 8080,
        llama_base_url: str | None = None,
        kiwix_base_url: str | None = None,
        exports_dir: Path | None = None,
    ):
        self.root = Path(root)
        self.vault_dir = Path(vault_dir) if vault_dir else None
        self.port = port
        self.kiwix_port = kiwix_port
        self._llama_base_override = llama_base_url.rstrip("/") if llama_base_url else None
        self._kiwix_base_override = kiwix_base_url.rstrip("/") if kiwix_base_url else None
        self.exports_dir = Path(exports_dir) if exports_dir else (config_dir() / "agent_exports")
        self._proc: subprocess.Popen | None = None
        self._active_model: str | None = None
        self._lock = threading.Lock()
        self._pack_cache_key: tuple | None = None
        self._pack_cache: dict[str, Any] | None = None

    @property
    def llama_base_url(self) -> str:
        return self._llama_base_override or f"http://127.0.0.1:{self.port}"

    @property
    def kiwix_base_url(self) -> str:
        return self._kiwix_base_override or f"http://127.0.0.1:{self.kiwix_port}"

    def set_vault_dir(self, vault_dir: Path | None) -> None:
        self.vault_dir = Path(vault_dir) if vault_dir else None
        self._pack_cache = None

    def _search_roots(self) -> list[Path]:
        roots = []
        if self.vault_dir and self.vault_dir.exists():
            roots.append(self.vault_dir)
        if self.root.exists() and self.root not in roots:
            roots.append(self.root)
        return roots

    def discover_models(self) -> list[dict[str, Any]]:
        """Find all downloaded `.gguf` models across the vault and repo directories + Ollama."""
        found: list[dict[str, Any]] = []
        seen: set[str] = set()
        for base in self._search_roots():
            for sub in (base / "ai", base / "models", base):
                if not sub.exists():
                    continue
                pattern_iter = sub.glob("*.gguf") if sub == base else sub.rglob("*.gguf")
                for p in pattern_iter:
                    rp = str(p.resolve())
                    if rp in seen or not p.is_file():
                        continue
                    seen.add(rp)
                    sz = p.stat().st_size
                    prof = resolve_model_profile(p.name, size_bytes=sz)
                    found.append({
                        "name": p.stem,
                        "filename": p.name,
                        "path": rp,
                        "size_bytes": sz,
                        "size_human": human_bytes(sz),
                        "backend": "llama.cpp",
                        "profile_id": prof["id"],
                        "tier": prof["tier"],
                    })
        found.sort(key=lambda x: x["size_bytes"], reverse=True)
        found.extend(self._list_ollama_models())
        return found

    def _list_ollama_models(self) -> list[dict[str, Any]]:
        try:
            req = urllib.request.Request("http://127.0.0.1:11434/api/tags", method="GET")
            with urllib.request.urlopen(req, timeout=0.35) as r:
                data = json.loads(r.read().decode("utf-8"))
            out = []
            for m in data.get("models", []):
                sz = int(m.get("size") or 0)
                prof = resolve_model_profile(m["name"], size_bytes=sz)
                out.append({
                    "name": f"ollama:{m['name']}",
                    "filename": m["name"],
                    "path": f"ollama://{m['name']}",
                    "size_bytes": sz,
                    "size_human": human_bytes(sz),
                    "backend": "ollama",
                    "profile_id": prof["id"],
                    "tier": prof["tier"],
                })
            return out
        except Exception:
            return []

    def find_llama_server(self, *, auto_extract: bool = True) -> Path | None:
        exe_name = "llama-server.exe" if sys.platform == "win32" else "llama-server"
        os_dir = "windows" if sys.platform == "win32" else ("macos" if sys.platform == "darwin" else "linux")
        is_arm64 = platform.machine().lower() in ("arm64", "aarch64")
        for base in self._search_roots():
            rt = base / "runtime" / os_dir
            search_dirs = [rt]
            if sys.platform == "darwin":
                pref = rt / ("llama.cpp-arm64" if is_arm64 else "llama.cpp-x64")
                alt = rt / ("llama.cpp-x64" if is_arm64 else "llama.cpp-arm64")
                search_dirs = [pref, rt / "llama.cpp", alt, rt]
            for sdir in search_dirs:
                if not sdir.exists():
                    continue
                for cand in sdir.rglob(exe_name):
                    if cand.is_file():
                        if sys.platform != "win32":
                            try:
                                cand.chmod(cand.stat().st_mode | 0o755)
                            except OSError:
                                pass
                        return cand
            if auto_extract:
                for sw_dir in (base / "software", base / "ai"):
                    if not sw_dir.exists():
                        continue
                    if sys.platform == "win32":
                        specs = [("*llama*win*.zip", "llama-cpp-windows")]
                    elif sys.platform == "darwin":
                        specs = (
                            [("*llama*macos*arm64*.tar.gz", "llama-cpp-macos-arm64"), ("*llama*macos*x64*.tar.gz", "llama-cpp-macos-x64")]
                            if is_arm64
                            else [("*llama*macos*x64*.tar.gz", "llama-cpp-macos-x64")]
                        )
                    else:
                        specs = [("*llama*ubuntu*.tar.gz", "llama-cpp-linux")]
                    for glob_pat, eid in specs:
                        for arch in sorted(sw_dir.glob(glob_pat), reverse=True):
                            extract_runtime_archive(eid, arch, base)
                            for sdir in search_dirs:
                                if not sdir.exists():
                                    continue
                                for cand in sdir.rglob(exe_name):
                                    if cand.is_file():
                                        if sys.platform != "win32":
                                            try:
                                                cand.chmod(cand.stat().st_mode | 0o755)
                                            except OSError:
                                                pass
                                        return cand
        which = shutil.which(exe_name) or shutil.which("llama-server")
        if which:
            return Path(which)
        if sys.platform == "darwin":
            for hb in ("/opt/homebrew/bin/llama-server", "/usr/local/bin/llama-server"):
                if os.path.isfile(hb):
                    return Path(hb)
        return None

    def is_running(self) -> bool:
        try:
            with urllib.request.urlopen(f"{self.llama_base_url}/health", timeout=0.5) as r:
                return r.status == 200
        except Exception:
            return False

    def _active_catalog_files(
        self,
        catalog_file: Path | None = None,
        status_file: Path | None = None,
        metrics_file: Path | None = None,
    ) -> tuple[Path, Path, Path]:
        cf = catalog_file or (self.root / "catalog.yaml")
        sf = status_file or (self.root / "status" / "status.json")
        mf = metrics_file or (self.root / "status" / "metrics.json")
        return cf, sf, mf

    def get_skill_pack(
        self,
        *,
        model_ref: str | None = None,
        kit: int | None = None,
        catalog_file: Path | None = None,
        status_file: Path | None = None,
        metrics_file: Path | None = None,
        entry_ids: list[str] | None = None,
        force_rebuild: bool = False,
    ) -> dict[str, Any]:
        cf, sf, mf = self._active_catalog_files(catalog_file, status_file, metrics_file)
        cat_mtime = cf.stat().st_mtime if cf.exists() else 0
        key = (model_ref or self._active_model or "llm-gemma3-270m-gguf", kit, str(self.vault_dir), tuple(entry_ids or ()), cat_mtime)
        if not force_rebuild and self._pack_cache and self._pack_cache_key == key:
            return self._pack_cache
        entries = load_catalog(cf)
        status_rows = []
        if sf.exists():
            try:
                status_rows = json.loads(sf.read_text(encoding="utf-8")).get("rows") or []
            except Exception:
                pass
        metrics = load_metrics(mf) if mf.exists() else {}
        sz = None
        if model_ref and Path(model_ref).exists() and Path(model_ref).is_file():
            sz = Path(model_ref).stat().st_size
        pack = build_skill_pack(
            entries,
            model_ref=model_ref or self._active_model or "llm-gemma3-270m-gguf",
            kit=kit,
            vault_dir=self.vault_dir,
            entry_ids=entry_ids,
            status_rows=status_rows,
            metrics=metrics,
            size_bytes=sz,
        )
        self._pack_cache_key = key
        self._pack_cache = pack
        return pack

    def build_skills_to_disk(
        self,
        *,
        model_ref: str | None = None,
        all_models: bool = False,
        kit: int | None = None,
        out_root: Path | None = None,
    ) -> list[dict[str, Any]]:
        cf, sf, mf = self._active_catalog_files()
        base_out = Path(out_root) if out_root else ((self.vault_dir or self.root) / "ai" / "skills")
        targets = [p["id"] for p in list_model_profiles() if p["id"] != "all-catalog"] if all_models else [
            resolve_model_profile(model_ref or self._active_model)["id"]
        ]
        results = []
        for mid in targets:
            pack = self.get_skill_pack(model_ref=mid, kit=kit, catalog_file=cf, status_file=sf, metrics_file=mf, force_rebuild=True)
            results.append(materialize_skill_pack(pack, base_out / pack["model_profile"]["id"]))
        return results

    def status(self) -> dict[str, Any]:
        srv = self.find_llama_server(auto_extract=False)
        models = self.discover_models()
        running = self.is_running()
        ollama_models = [m for m in models if m["backend"] == "ollama"]
        cf, _, _ = self._active_catalog_files()
        entries = load_catalog(cf) if cf.exists() else None
        profiles = list_model_profiles(entries, vault_dir=self.vault_dir)
        active_prof = resolve_model_profile(self._active_model or (models[0]["path"] if models else "llm-gemma3-270m-gguf"))
        skills_dirs = []
        for base in self._search_roots():
            sd = base / "ai" / "skills"
            if sd.exists():
                for child in sorted(sd.iterdir()):
                    if (child / "MANIFEST.json").exists():
                        skills_dirs.append({"model_id": child.name, "path": str(child)})
        return {
            "platform": sys.platform,
            "llama_server_path": str(srv) if srv else None,
            "llama_server_installed": srv is not None,
            "running": running,
            "endpoint": self.llama_base_url if running else None,
            "active_model": self._active_model if running else None,
            "active_profile": active_prof,
            "ollama_available": len(ollama_models) > 0,
            "models": models,
            "profiles": profiles,
            "materialized_skill_packs": skills_dirs,
            "recommended_catalog_models": [
                {"id": eid, "size_bytes": sz, "size_human": human_bytes(sz), "label": lbl}
                for eid, sz, lbl in MODEL_RECOMMENDATIONS
            ],
        }

    def start(self, model_path: str | None = None, *, ctx_size: int | None = None, threads: int | None = None) -> dict[str, Any]:
        with self._lock:
            srv = self.find_llama_server(auto_extract=True)
            if not srv:
                raise RuntimeError(
                    "llama-server binary not found. Download 'llama-cpp-windows' (Windows), "
                    "'llama-cpp-macos-arm64' / 'llama-cpp-macos-x64' (macOS, or `brew install llama.cpp`), or "
                    "'llama-cpp-linux' (Linux) via the Setup Wizard or `okv download`."
                )
            models = [m for m in self.discover_models() if m["backend"] == "llama.cpp"]
            chosen = Path(model_path) if model_path else (Path(models[0]["path"]) if models else None)
            if not chosen or not chosen.exists():
                raise RuntimeError(
                    "No local .gguf model found. Download one (e.g. `llm-gemma3-270m-gguf` for 2 GB kits or "
                    "`llm-qwen35-2b-gguf` for 64 GB kits) via the Setup Wizard or `okv download`."
                )
            if self._proc and self._proc.poll() is None:
                if self._active_model == str(chosen.resolve()) and self.is_running():
                    return self.status()
                self._stop_unlocked()

            prof = resolve_model_profile(chosen.name, size_bytes=chosen.stat().st_size)
            c_sz = ctx_size or min(8192, int(prof["context_tokens"]))
            n_threads = threads or max(1, min(8, (os.cpu_count() or 4)))
            cmd = [
                str(srv),
                "-m", str(chosen),
                "--host", "127.0.0.1",
                "--port", str(self.port),
                "-c", str(c_sz),
                "-t", str(n_threads),
            ]
            if sys.platform == "darwin" and platform.machine().lower() in ("arm64", "aarch64"):
                cmd += ["-ngl", "99"]
            env = os.environ.copy()
            if sys.platform == "darwin":
                lib_dir = str(srv.parent)
                env["DYLD_LIBRARY_PATH"] = f"{lib_dir}:{env.get('DYLD_LIBRARY_PATH', '')}"
            elif sys.platform != "win32":
                lib_dir = str(srv.parent)
                env["LD_LIBRARY_PATH"] = f"{lib_dir}:{env.get('LD_LIBRARY_PATH', '')}"
            kwargs: dict[str, Any] = {
                "stdout": subprocess.DEVNULL,
                "stderr": subprocess.DEVNULL,
                "env": env,
                "cwd": str(srv.parent),
            }
            if sys.platform == "win32":
                kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
            self._proc = subprocess.Popen(cmd, **kwargs)
            self._active_model = str(chosen.resolve())

        deadline = time.monotonic() + 25.0
        while time.monotonic() < deadline:
            if self.is_running():
                break
            if self._proc and self._proc.poll() is not None:
                raise RuntimeError(f"llama-server exited early with code {self._proc.returncode}")
            time.sleep(0.4)
        return self.status()

    def _stop_unlocked(self) -> None:
        if self._proc and self._proc.poll() is None:
            self._proc.terminate()
            try:
                self._proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self._proc.kill()
        self._proc = None
        self._active_model = None

    def stop(self) -> dict[str, Any]:
        with self._lock:
            self._stop_unlocked()
        return self.status()

    # ----------------------------------------------------------------- Executable Local Database Tools

    def execute_tool(
        self,
        name: str,
        arguments: dict[str, Any],
        *,
        db: VaultDatabase | None = None,
        catalog_file: Path | None = None,
        status_file: Path | None = None,
        metrics_file: Path | None = None,
        allow_sql: bool = True,
    ) -> dict[str, Any]:
        """Run one safe, strictly local database/Kiwix/export tool and return structured output + timing."""
        t0 = time.monotonic()
        cf, sf, mf = self._active_catalog_files(catalog_file, status_file, metrics_file)
        args = arguments if isinstance(arguments, dict) else {}
        has_db = bool(db and db.exists())
        try:
            if name == "search_vault":
                q = str(args.get("query") or "").strip()
                cat = args.get("category") or None
                tier = int(args["tier"]) if args.get("tier") not in (None, "") else None
                fmt = args.get("format") or None
                max_gb = float(args["max_gb"]) if args.get("max_gb") not in (None, "") else None
                limit = max(1, min(25, int(args.get("limit") or 6)))
                if has_db and db is not None:
                    res = db.search(q, category=cat, tier=tier, format_norm=fmt, max_gb=max_gb, limit=limit, include_links=False)
                else:
                    res = direct_search(cf, q, status_file=sf, metrics_file=mf, local_dir=self.vault_dir, category=cat, tier=tier, format_norm=fmt, max_gb=max_gb, limit=limit)
                compact = [
                    {
                        "id": it["id"],
                        "name": it["name"],
                        "category": it["category"],
                        "format": it.get("format_norm") or it.get("format"),
                        "size_human": it.get("size_human"),
                        "latest_snapshot": it.get("latest_snapshot"),
                        "latest_date": it.get("latest_date"),
                        "avg_label": it.get("avg_label"),
                        "license": it.get("license_family") or it.get("license"),
                        "tiers": it.get("tiers", []),
                        "url": it.get("latest_url") or it.get("url"),
                        "notes": (it.get("notes") or "")[:200],
                    }
                    for it in res.get("items", [])
                ]
                out = {"ok": True, "mode": res["mode"], "total": res["total"], "items": compact}

            elif name == "get_entry_details":
                eid = str(args.get("entry_id") or args.get("id") or "").strip()
                if not eid:
                    raise ValueError("entry_id is required")
                detail = db.get_entry_details_safe(eid) if hasattr(db, "get_entry_details_safe") else (
                    db.get_entry_detail(eid) if (has_db and db is not None) else None
                )
                if detail is None:
                    dr = direct_search(cf, "", status_file=sf, metrics_file=mf, ids=[eid], limit=1)
                    detail = dr["items"][0] if dr["items"] else None
                if not detail:
                    out = {"ok": False, "error": f"Entry '{eid}' not found"}
                else:
                    out = {
                        "ok": True,
                        "entry": {
                            "id": detail["id"],
                            "name": detail["name"],
                            "category": detail["category"],
                            "publisher": detail.get("publisher"),
                            "format": detail.get("format"),
                            "size_human": detail.get("size_human"),
                            "size_bytes": detail.get("effective_bytes"),
                            "latest_snapshot": detail.get("latest_snapshot"),
                            "latest_date": detail.get("latest_date"),
                            "age_days": detail.get("age_days"),
                            "avg_label": detail.get("avg_label"),
                            "update_interval_source": detail.get("update_interval_source"),
                            "next_expected_date": detail.get("next_expected_date"),
                            "license": detail.get("license"),
                            "tiers": detail.get("tiers", []),
                            "notes": detail.get("notes", ""),
                            "links": (detail.get("links") or [])[:10],
                            "relations": (detail.get("relations") or [])[:8],
                            "history": (detail.get("history") or [])[-8:],
                            "local": detail.get("local") or [],
                        },
                    }

            elif name == "pull_links":
                eid = args.get("entry_id") or None
                q = str(args.get("query") or "").strip()
                ltype = args.get("link_type") or None
                ltypes = [x.strip() for x in str(ltype).split(",") if x.strip()] if ltype else None
                ids = [str(eid)] if eid else None
                if has_db and db is not None:
                    links = db.pull_links(query=q, ids=ids, link_types=ltypes)[:40]
                else:
                    res = direct_search(cf, q, status_file=sf, metrics_file=mf, ids=ids, limit=25)
                    links = []
                    for it in res["items"]:
                        for lk in (it.get("links") or []):
                            if ltypes and lk["link_type"] not in ltypes:
                                continue
                            links.append({"entry_id": it["id"], "entry_name": it["name"], **lk})
                    links = links[:40]
                out = {"ok": True, "count": len(links), "links": links}

            elif name == "search_local_docs":
                q = str(args.get("query") or "").strip()
                limit = max(1, min(20, int(args.get("limit") or 6)))
                if has_db and db is not None:
                    res = db.search(q, limit=1, include_links=False)
                    docs = res.get("local_documents", [])[:limit]
                    out = {"ok": True, "count": len(docs), "documents": docs}
                else:
                    out = {"ok": True, "count": 0, "documents": [], "note": "Install vault.db (`okv db build`) to full-text index local vault documents."}

            elif name == "query_vault_sql":
                if not allow_sql:
                    raise PermissionError("Raw SQL tool is disabled for this compact model tier; use search_vault or get_cadence_metrics.")
                if not (has_db and db is not None):
                    raise RuntimeError("SQLite database vault.db is not installed yet. Run `okv db build` first.")
                sql = str(args.get("sql") or "")
                max_rows = max(1, min(100, int(args.get("max_rows") or 25)))
                res = db.run_readonly_sql(sql, max_rows=max_rows)
                out = {"ok": True, **res}

            elif name == "search_kiwix_zims":
                q = str(args.get("query") or "").strip()
                book = str(args.get("book") or "").strip()
                limit = max(1, min(15, int(args.get("limit") or 5)))
                out = self._search_kiwix_http(q, book=book or None, limit=limit)

            elif name == "read_kiwix_article":
                path = str(args.get("path") or "").strip()
                max_chars = max(200, min(6000, int(args.get("max_chars") or 2400)))
                out = self._read_kiwix_article_http(path, max_chars=max_chars)

            elif name == "get_cadence_metrics":
                metrics = load_metrics(mf) if mf.exists() else {}
                eid = args.get("entry_id")
                cat = args.get("category")
                if eid:
                    em = (metrics.get("entries") or {}).get(str(eid))
                    out = {"ok": bool(em), "entry": em} if em else {"ok": False, "error": f"No metrics for '{eid}'"}
                elif cat:
                    cm = (metrics.get("categories") or {}).get(str(cat))
                    out = {"ok": bool(cm), "category": cat, "metrics": cm, "fleet_summary": metrics.get("summary", {})}
                else:
                    out = {"ok": True, "summary": metrics.get("summary", {}), "categories": metrics.get("categories", {})}

            elif name == "export_results":
                fmt = str(args.get("format") or "pdf").lower()
                q = str(args.get("query") or "").strip()
                cat = args.get("category") or None
                eids = args.get("entry_ids")
                if isinstance(eids, str):
                    eids = [x.strip() for x in eids.split(",") if x.strip()]
                if has_db and db is not None:
                    res = db.search(q, category=cat, ids=eids or None, limit=250, include_links=True)
                else:
                    res = direct_search(cf, q, status_file=sf, metrics_file=mf, category=cat, ids=eids or None, limit=250)
                items = res.get("items", [])
                title = str(args.get("title") or f"OKV Agent Dossier — {q or cat or 'Selected Items'}")
                ext_map = {
                    "pdf": (export_pdf(items, title=title, query=q), "pdf"),
                    "png": (export_png(items, title=title, query=q), "png"),
                    "svg": (export_svg(items, title=title, query=q), "svg"),
                    "csv": (export_csv(items), "csv"),
                    "json": (export_json(items, title=title, query=q), "json"),
                    "md": (export_markdown(items, title=title, query=q), "md"),
                    "txt": (export_links_txt(items), "txt"),
                    "aria2": (export_aria2(items), "aria2.txt"),
                }
                if fmt not in ext_map:
                    raise ValueError(f"Unsupported format: {fmt}")
                data, ext = ext_map[fmt]
                self.exports_dir.mkdir(parents=True, exist_ok=True)
                stamp = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%d-%H%M%S")
                slug = re.sub(r"[^a-z0-9]+", "-", (q or cat or "selection").lower()).strip("-")[:28] or "vault"
                fname = f"okv-agent-{slug}-{stamp}.{ext}"
                fpath = self.exports_dir / fname
                fpath.write_bytes(data)
                out = {
                    "ok": True,
                    "format": fmt,
                    "item_count": len(items),
                    "filename": fname,
                    "path": str(fpath),
                    "size_bytes": len(data),
                    "size_human": human_bytes(len(data)),
                    "download_url": f"/api/ai/exports/{fname}",
                }
            elif name == "search_offline_images":
                q = str(args.get("query") or "").strip()
                res = search_offline_images(
                    q,
                    vault_dir=self.vault_dir,
                    db_path=(db.db_path if (has_db and db is not None) else None),
                    kiwix_url=self.kiwix_base_url,
                    source=args.get("source") or None,
                    book=args.get("book") or None,
                    limit=max(1, min(25, int(args.get("limit") or 10))),
                )
                out = {"ok": True, **res}
            elif name == "vector_search_multimodal":
                q = str(args.get("query") or "").strip()
                out = vector_search_multimodal(
                    q,
                    vault_dir=self.vault_dir,
                    db_path=(db.db_path if (has_db and db is not None) else None),
                    catalog_file=cf,
                    kiwix_url=self.kiwix_base_url,
                    source=args.get("source") or None,
                    limit_images=max(1, min(25, int(args.get("limit_images") or 8))),
                    limit_texts=max(1, min(25, int(args.get("limit_texts") or 8))),
                    limit_audio=max(0, min(12, int(args.get("limit_audio") or 4))),
                    include_audio=bool(args.get("include_audio", True)),
                )
            elif name == "index_vault_vectors":
                if not self.vault_dir:
                    out = {"ok": False, "error": "No active vault directory mounted for vector indexing."}
                else:
                    out = index_vault_vectors(
                        self.vault_dir,
                        db_path=(db.db_path if (has_db and db is not None) else None),
                        catalog_file=cf,
                        max_images=max(100, min(100000, int(args.get("max_images") or 25000))),
                        max_texts=max(100, min(100000, int(args.get("max_texts") or 40000))),
                    )
            elif name == "get_vault_gaps":
                from .gaps import evaluate_gaps
                out = evaluate_gaps(
                    root=self.root,
                    catalog_file=cf,
                    vault_dir=self.vault_dir,
                    status_filter=args.get("status") or None,
                    category_filter=args.get("category") or None,
                )
            elif name == "search_top_torrents":
                from .torrents import search_top_torrents
                out = search_top_torrents(
                    str(args.get("query") or ""),
                    root=self.root,
                    category=args.get("category") or None,
                    max_gb=float(args["max_gb"]) if args.get("max_gb") not in (None, "") else None,
                    limit=max(1, min(50, int(args.get("limit") or 15))),
                )
            elif name == "plan_torrent_budget":
                from .torrents import plan_adaptive_torrents
                out = plan_adaptive_torrents(
                    vault_dir=self.vault_dir,
                    capacity_gb=float(args["capacity_gb"]) if args.get("capacity_gb") not in (None, "") else None,
                    override_pct=float(args["override_pct"]) if args.get("override_pct") not in (None, "") else None,
                    root=self.root,
                )
            elif name == "get_lan_status":
                from .lan_auth import LANAccessStore
                from .lan_setup import discover_local_interfaces, load_lan_config, primary_lan_ip
                vp_l = self.vault_dir or self.root
                st_l = LANAccessStore(vp_l)
                devs = st_l.list_devices()
                out = {
                    "ok": True,
                    "primary_ip": primary_lan_ip(),
                    "interfaces": discover_local_interfaces(),
                    "has_admin": st_l.has_admin(),
                    "config": load_lan_config(vp_l),
                    "counts": {
                        "users": len(st_l.list_users()),
                        "groups": len(st_l.list_groups()),
                        "profiles": len(st_l.list_profiles()),
                        "devices_active": sum(1 for d in devs if d["status"] == "active"),
                        "devices_pending": sum(1 for d in devs if d["status"] == "pending_approval"),
                    },
                }
            elif name == "list_lan_devices":
                from .lan_auth import LANAccessStore
                vp_l = self.vault_dir or self.root
                devs = LANAccessStore(vp_l).list_devices()
                filt = str(args.get("status") or "").strip()
                if filt:
                    devs = [d for d in devs if d["status"] == filt]
                out = {"ok": True, "count": len(devs), "devices": devs}
            elif name == "select_image_gen_model":
                sel = select_best_image_model(
                    str(args.get("prompt") or ""),
                    vault_dir=self.vault_dir,
                    style=args.get("style") or None,
                    reference_image=args.get("reference_image") or None,
                    prefer_speed=bool(args.get("prefer_speed", False)),
                )
                out = {"ok": True, **sel}
            elif name == "generate_offline_image":
                if not self.vault_dir:
                    out = {"ok": False, "error": "No active vault directory mounted for image generation."}
                else:
                    out = generate_offline_image(
                        str(args.get("prompt") or ""),
                        vault_dir=self.vault_dir,
                        model_id=args.get("model_id") or None,
                        width=int(args.get("width") or 512),
                        height=int(args.get("height") or 512),
                        steps=int(args["steps"]) if args.get("steps") else None,
                    )
            elif name == "search_pirateface_models":
                track = str(args.get("track") or "all").lower()
                pf = get_pirateface_models(refresh=bool(args.get("refresh", False)), root=self.root)
                if track == "stock":
                    out = {"ok": True, "fetched_at": pf.get("fetched_at"), "stock": pf.get("stock", [])}
                elif track == "uncensored":
                    out = {"ok": True, "fetched_at": pf.get("fetched_at"), "uncensored": pf.get("uncensored", [])}
                else:
                    out = {"ok": True, **pf}
            elif name == "search_field_manuals":
                out = search_field_manuals(
                    str(args.get("query") or ""),
                    self.vault_dir,
                    branch=args.get("branch") or None,
                    family=args.get("family") or None,
                    limit=max(1, min(25, int(args.get("limit") or 10))),
                )
            elif name == "search_resilience_guides":
                res_g = search_resilience_guides(
                    str(args.get("query") or ""),
                    self.vault_dir,
                    source=str(args.get("source") or "all"),
                    limit=max(1, min(25, int(args.get("limit") or 8))),
                )
                out = {"ok": True, **res_g}
            elif name == "search_audio_library":
                res_a = search_audio_library(
                    str(args.get("query") or ""),
                    self.vault_dir,
                    collection=str(args.get("collection") or "all"),
                    limit=max(1, min(30, int(args.get("limit") or 12))),
                    catalog_file=cf,
                )
                out = {"ok": True, **res_a}
            elif name == "search_bulk_knowledge":
                res_b = search_bulk_knowledge(
                    str(args.get("query") or ""),
                    self.vault_dir,
                    collection=str(args.get("collection") or "all"),
                    limit=max(1, min(30, int(args.get("limit") or 12))),
                    catalog_file=cf,
                )
                out = {"ok": True, **res_b}
            elif name == "get_voice_stack":
                out = discover_voice_stack(self.vault_dir)
            elif name == "transcribe_offline_audio":
                out = transcribe_offline_audio(
                    str(args.get("audio_path") or ""),
                    self.vault_dir,
                    model_hint=str(args.get("model_hint") or ""),
                    language=str(args.get("language") or "auto"),
                )
            elif name == "speak_offline_text":
                out = speak_offline_text(
                    str(args.get("text") or ""),
                    self.vault_dir,
                    voice_hint=str(args.get("voice_hint") or ""),
                )
            elif name == "list_agent_skills":
                out = list_modular_skills(
                    self.vault_dir,
                    agent_id=str(args.get("agent_id") or "coordinator"),
                    domain=args.get("domain") or None,
                    enabled_only=bool(args.get("enabled_only", False)),
                )
            elif name == "toggle_skill":
                if not self.vault_dir:
                    out = {"ok": False, "error": "No active vault directory mounted."}
                else:
                    out = toggle_modular_skill(
                        self.vault_dir,
                        str(args.get("skill_id") or ""),
                        bool(args.get("enabled", True)),
                        agent_id=str(args.get("agent_id") or "coordinator"),
                    )
            elif name == "spawn_subagent":
                if not self.vault_dir:
                    out = {"ok": False, "error": "No active vault directory mounted."}
                else:
                    out = spawn_specialized_agent(
                        self.vault_dir,
                        template=str(args.get("template") or "home-automation"),
                        name=args.get("name") or None,
                        task=str(args.get("task") or ""),
                        skills=args.get("skills") if isinstance(args.get("skills"), list) else None,
                        tools=args.get("tools") if isinstance(args.get("tools"), list) else None,
                    )
            elif name == "run_subagent":
                if not self.vault_dir:
                    out = {"ok": False, "error": "No active vault directory mounted."}
                else:
                    out = run_specialized_agent(
                        self.vault_dir,
                        str(args.get("agent_id") or ""),
                        str(args.get("prompt") or ""),
                        ai_harness=self,
                        db=db if (has_db and db is not None) else None,
                        catalog_file=cf,
                        status_file=sf,
                        metrics_file=mf,
                        kiwix_port=self.kiwix_port,
                    )
            elif name == "list_subagents":
                out = list_subagents(self.vault_dir)
            elif name == "stop_subagent":
                if not self.vault_dir:
                    out = {"ok": False, "error": "No active vault directory mounted."}
                else:
                    out = stop_subagent(self.vault_dir, str(args.get("agent_id") or ""))
            else:
                out = {"ok": False, "error": f"Unknown tool: {name}"}
        except Exception as ex:
            out = {"ok": False, "error": f"{type(ex).__name__}: {ex}"}

        out["_tool"] = name
        out["_elapsed_ms"] = round((time.monotonic() - t0) * 1000.0, 1)
        return out

    def _search_kiwix_http(self, query: str, *, book: str | None = None, limit: int = 5) -> dict[str, Any]:
        params = {"pattern": query, "pageLength": str(limit)}
        if book:
            # Match exact local ZIM filename stem (e.g. zimgit-water_en -> zimgit-water_en_2024-08) for kiwix-serve `content=`
            matched_stem = None
            if self.vault_dir and self.vault_dir.exists():
                for z in sorted(self.vault_dir.rglob("*.zim"), reverse=True):
                    if z.stem == book or z.stem.startswith(book):
                        matched_stem = z.stem
                        break
            if matched_stem:
                params["content"] = matched_stem
            else:
                params["books.name"] = book
        url = f"{self.kiwix_base_url}/search?{urllib.parse.urlencode(params)}"
        try:
            with urllib.request.urlopen(url, timeout=6.0) as resp:
                raw = resp.read().decode("utf-8", "replace")
                ctype = (resp.headers.get("Content-Type") or "").lower()
        except Exception as ex:
            return {
                "ok": False,
                "kiwix_online": False,
                "error": f"kiwix-serve not reachable at {self.kiwix_base_url} ({ex.__class__.__name__}: {ex}). Start it in Drives & Auto-Sync.",
                "results": [],
            }

        results: list[dict[str, str]] = []
        if "json" in ctype:
            try:
                data = json.loads(raw)
                for row in (data.get("results") or [])[:limit]:
                    results.append({
                        "title": str(row.get("title") or ""),
                        "path": str(row.get("path") or ""),
                        "snippet": str(row.get("snippet") or "")[:280],
                    })
            except Exception:
                pass
        else:
            # Parse kiwix-serve standard HTML search result list (<a href="/content/...">Title</a> + <cite>)
            for m in re.finditer(r'<li[^>]*>.*?<a[^>]+href="([^"]+)"[^>]*>(.*?)</a>(.*?)</li>', raw, re.S | re.I):
                href, title_html, rest = m.group(1), m.group(2), m.group(3)
                if not href.startswith(("/content/", "/")) or "search?" in href:
                    continue
                title = html_lib.unescape(re.sub(r"<[^>]+>", "", title_html)).strip()
                snip = html_lib.unescape(re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", rest))).strip()[:260]
                if title:
                    results.append({"title": title, "path": href, "snippet": snip})
                if len(results) >= limit:
                    break
        return {"ok": True, "kiwix_online": True, "query": query, "book": book, "count": len(results), "results": results}

    def _read_kiwix_article_http(self, path: str, *, max_chars: int = 2400) -> dict[str, Any]:
        if not path.startswith("/"):
            path = "/" + path
        if ".." in path:
            raise ValueError("Invalid article path")
        url = f"{self.kiwix_base_url}{path}"
        with urllib.request.urlopen(url, timeout=2.0) as resp:
            raw = resp.read(256_000).decode("utf-8", "replace")
        raw = re.sub(r"<(script|style|nav)[^>]*>.*?</\1>", " ", raw, flags=re.S | re.I)
        title_m = re.search(r"<title[^>]*>(.*?)</title>", raw, re.S | re.I)
        title = html_lib.unescape(title_m.group(1)).strip() if title_m else path
        text = html_lib.unescape(re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", raw))).strip()
        return {"ok": True, "path": path, "title": title, "excerpt": text[:max_chars], "truncated": len(text) > max_chars}

    # ----------------------------------------------------------------- Legacy helper preserved

    def retrieve_rag_context(
        self,
        prompt: str,
        *,
        db: VaultDatabase | None = None,
        catalog_file: Path | None = None,
        status_file: Path | None = None,
        metrics_file: Path | None = None,
        top_k: int = 6,
    ) -> list[dict[str, Any]]:
        stop = {"the", "and", "for", "with", "how", "what", "where", "when", "why", "can", "you", "about", "from", "that", "this", "have", "does", "into", "your", "find", "show", "offline", "please", "tell", "need", "best", "which", "are", "is", "to", "in", "of", "a", "an"}
        words = [w.lower() for w in re.findall(r"[A-Za-z0-9]{3,}", prompt) if w.lower() not in stop]
        if not words:
            return []
        res = self.execute_tool(
            "search_vault",
            {"query": " OR ".join(words[:6]), "limit": top_k},
            db=db, catalog_file=catalog_file, status_file=status_file, metrics_file=metrics_file,
        )
        return res.get("items", [])[:top_k]

    # ----------------------------------------------------------------- Skill-Routed Multi-Step Agent Chat

    def _call_openai_chat(self, url: str, payload: dict[str, Any], timeout: int = 120) -> dict[str, Any]:
        req = urllib.request.Request(
            url,
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"},
        )
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))

    def chat(
        self,
        prompt: str,
        *,
        history: list[dict[str, str]] | None = None,
        model: str | None = None,
        model_profile: str | None = None,
        kit: int | None = None,
        pinned_skills: list[str] | None = None,
        use_rag: bool = True,
        execute_tools: bool = True,
        max_tokens: int | None = None,
        temperature: float | None = None,
        db: VaultDatabase | None = None,
        catalog_file: Path | None = None,
        status_file: Path | None = None,
        metrics_file: Path | None = None,
    ) -> dict[str, Any]:
        """Run a custom-skill-routed, tool-enabled offline agent turn fitted to the chosen AI model."""
        cf, sf, mf = self._active_catalog_files(catalog_file, status_file, metrics_file)
        effective_model_ref = model_profile or model or self._active_model or "llm-gemma3-270m-gguf"
        pack = self.get_skill_pack(model_ref=effective_model_ref, kit=kit, catalog_file=cf, status_file=sf, metrics_file=mf)
        profile = pack["model_profile"]
        allow_sql = bool(profile["allow_sql"])
        proto = profile["tool_protocol"]
        max_tok = max_tokens or int(profile["max_tokens"])
        temp = temperature if temperature is not None else float(profile["temperature"])

        routed = route_skills(pack, prompt, pinned_skill_ids=pinned_skills)
        activated = routed["activated_skills"]
        safety_warnings = list(routed["safety_warnings"])

        tool_trace: list[dict[str, Any]] = []
        exports_created: list[dict[str, Any]] = []
        citations_map: dict[str, dict[str, Any]] = {}

        def record_citations(items: list[dict]) -> None:
            for it in items:
                eid = it.get("id")
                if eid and eid not in citations_map:
                    citations_map[eid] = {
                        "id": eid,
                        "name": it.get("name", eid),
                        "category": it.get("category", ""),
                        "size_human": it.get("size_human", ""),
                        "latest_snapshot": it.get("latest_snapshot", ""),
                        "avg_label": it.get("avg_label", ""),
                        "url": it.get("url", ""),
                    }

        def run_tool(tname: str, targs: dict[str, Any], phase: str) -> dict[str, Any]:
            res = self.execute_tool(
                tname, targs, db=db, catalog_file=cf, status_file=sf, metrics_file=mf, allow_sql=allow_sql
            )
            if tname == "search_vault" and res.get("items"):
                record_citations(res["items"])
            elif tname == "get_entry_details" and res.get("entry"):
                record_citations([res["entry"]])
            elif tname == "export_results" and res.get("ok"):
                exports_created.append({
                    "format": res["format"],
                    "filename": res["filename"],
                    "download_url": res["download_url"],
                    "size_human": res["size_human"],
                    "item_count": res["item_count"],
                    "path": res["path"],
                })
            summary_count = (
                res.get("row_count") if "row_count" in res else (
                    len(res["items"]) if "items" in res else (
                        res.get("count") if "count" in res else (res.get("item_count") if "item_count" in res else (1 if res.get("ok") else 0))
                    )
                )
            )
            tool_trace.append({
                "tool": tname,
                "arguments": targs,
                "phase": phase,
                "ok": bool(res.get("ok")),
                "elapsed_ms": res.get("_elapsed_ms", 0),
                "result_count": summary_count,
                "error": res.get("error"),
                "preview": self._compact_tool_preview(res),
            })
            return res

        # Build system prompt with budget-fitted custom skills
        sys_parts = [pack["base_system_prompt"]]
        if routed["compiled_skills_prompt"]:
            sys_parts.append("ACTIVATED CUSTOM SKILLS (fitted to model budget):\n" + routed["compiled_skills_prompt"])

        # Pre-route DB/Kiwix/export tools automatically when use_rag & (tiny/small OR no LLM running)
        llama_live = self.is_running()
        if not llama_live and not self._llama_base_override:
            ggufs = [m for m in self.discover_models() if m["backend"] == "llama.cpp"]
            if ggufs and self.find_llama_server(auto_extract=True):
                try:
                    self.start(model if (model and Path(model).exists()) else ggufs[0]["path"])
                    llama_live = self.is_running()
                except Exception:
                    pass

        ollama_ms = [] if (llama_live or self._llama_base_override) else self._list_ollama_models()
        use_ollama = bool((model and model.startswith("ollama://")) or (not llama_live and ollama_ms))
        prefetched_results: list[dict[str, Any]] = []

        should_preroute = use_rag and execute_tools and (
            proto in ("preroute_tag", "json_block") or (not llama_live and not use_ollama)
        )
        if should_preroute:
            for tc in routed["recommended_tools"]:
                if tc["name"] == "search_kiwix_zims" and proto == "preroute_tag":
                    r = run_tool(tc["name"], tc["arguments"], "preroute")
                    if r.get("ok") and r.get("results"):
                        prefetched_results.append(r)
                else:
                    r = run_tool(tc["name"], tc["arguments"], "preroute")
                    prefetched_results.append(r)
            if prefetched_results:
                # Strictly budget pre-fetched context for small models
                max_fact_chars = 1400 if profile["tier"] == "tiny" else 2800
                facts_txt = self._format_prefetched_facts(prefetched_results, max_chars=max_fact_chars)
                if facts_txt:
                    sys_parts.append("LIVE DATABASE FACTS:\n" + facts_txt)
        elif use_rag and not execute_tools:
            cits = self.retrieve_rag_context(prompt, db=db, catalog_file=cf, status_file=sf, metrics_file=mf, top_k=int(profile["rag_top_k"]))
            record_citations(cits)

        system_msg = "\n\n".join(sys_parts)
        messages: list[dict[str, Any]] = [{"role": "system", "content": system_msg}]
        hist_cap = 4 if profile["tier"] == "tiny" else 8
        for h in (history or [])[-hist_cap:]:
            if h.get("role") in ("user", "assistant") and h.get("content"):
                messages.append({"role": h["role"], "content": str(h["content"])[:1500]})
        messages.append({"role": "user", "content": prompt})

        base_meta = {
            "model_profile": {
                "id": profile["id"],
                "label": profile["label"],
                "tier": profile["tier"],
                "params_b": profile["params_b"],
                "context_tokens": profile["context_tokens"],
                "tool_protocol": proto,
                "allow_sql": allow_sql,
                "max_tool_hops": profile["max_tool_hops"],
                "scoped_items": pack["scope"]["item_count"],
                "total_skills": pack["counts"]["total"],
            },
            "skill_budget": {
                "budget_chars": routed["budget_chars"],
                "used_chars": routed["used_chars"],
                "budget_pct": routed["budget_pct"],
                "estimated_tokens": routed["estimated_tokens"],
            },
            "activated_skills": activated,
            "safety_warnings": safety_warnings,
        }

        # --- Path A: Local llama-server (OpenAI-compatible API) with multi-hop tool loop ---
        if llama_live and not (model and model.startswith("ollama://")):
            oai_tools = openai_tool_schemas(allow_sql=allow_sql) if (execute_tools and proto == "openai_tools") else None
            max_hops = int(profile["max_tool_hops"]) if execute_tools else 0
            reply_text = ""
            for hop in range(max_hops + 1):
                payload: dict[str, Any] = {
                    "messages": messages,
                    "max_tokens": max_tok,
                    "temperature": temp,
                    "stream": False,
                }
                if oai_tools and hop < max_hops:
                    payload["tools"] = oai_tools
                    payload["tool_choice"] = "auto"
                data = self._call_openai_chat(f"{self.llama_base_url}/v1/chat/completions", payload)
                choice_msg = data["choices"][0]["message"]
                content = choice_msg.get("content") or ""
                tc_list = choice_msg.get("tool_calls") or []

                if tc_list and execute_tools and hop < max_hops:
                    messages.append(choice_msg)
                    for tc in tc_list[:4]:
                        fn = tc.get("function") or {}
                        tname = str(fn.get("name") or "")
                        raw_a = fn.get("arguments") or "{}"
                        targs = json.loads(raw_a) if isinstance(raw_a, str) else (raw_a if isinstance(raw_a, dict) else {})
                        tres = run_tool(tname, targs, f"hop-{hop+1}")
                        messages.append({
                            "role": "tool",
                            "tool_call_id": tc.get("id") or f"call_{hop}_{tname}",
                            "name": tname,
                            "content": json.dumps(tres, ensure_ascii=False)[:3200],
                        })
                    continue

                inline_calls = parse_inline_tool_calls(content) if (execute_tools and hop < max_hops) else []
                if inline_calls:
                    messages.append({"role": "assistant", "content": content})
                    obs_parts = []
                    for ic in inline_calls[:3]:
                        tres = run_tool(ic["name"], ic["arguments"], f"inline-hop-{hop+1}")
                        obs_parts.append(f"TOOL RESULT ({ic['name']}): {json.dumps(tres, ensure_ascii=False)[:1800]}")
                    messages.append({"role": "user", "content": "\n".join(obs_parts) + "\nNow give a concise grounded final answer citing [entry-id]."})
                    continue

                reply_text = content
                break

            return {
                "backend": "llama.cpp",
                "model": Path(self._active_model).name if self._active_model else profile["id"],
                "reply": reply_text,
                "tool_calls": tool_trace,
                "exports": exports_created,
                "citations": list(citations_map.values())[:10],
                **base_meta,
            }

        # --- Path B: Local Ollama daemon ---
        if use_ollama:
            tag = model.replace("ollama://", "", 1) if (model and model.startswith("ollama://")) else ollama_ms[0]["filename"]
            payload = {"model": tag, "messages": messages, "stream": False}
            if execute_tools and proto == "openai_tools":
                payload["tools"] = openai_tool_schemas(allow_sql=allow_sql)
            data = self._call_openai_chat("http://127.0.0.1:11434/api/chat", payload)
            msg_obj = data.get("message") or {}
            if msg_obj.get("tool_calls") and execute_tools:
                messages.append(msg_obj)
                for tc in msg_obj["tool_calls"][:4]:
                    fn = tc.get("function") or {}
                    tres = run_tool(str(fn.get("name") or ""), fn.get("arguments") or {}, "ollama-hop-1")
                    messages.append({"role": "tool", "content": json.dumps(tres, ensure_ascii=False)[:3000]})
                data = self._call_openai_chat("http://127.0.0.1:11434/api/chat", {"model": tag, "messages": messages, "stream": False})
                msg_obj = data.get("message") or {}
            return {
                "backend": "ollama",
                "model": tag,
                "reply": msg_obj.get("content", ""),
                "tool_calls": tool_trace,
                "exports": exports_created,
                "citations": list(citations_map.values())[:10],
                **base_meta,
            }

        # --- Path C: Zero-LLM Multimodal Vector + Skill-Driven Grounded Fallback (no LLM running) ---
        mm_res: dict[str, Any] | None = None
        if execute_tools and self.vault_dir:
            mm_res = run_tool(
                "vector_search_multimodal",
                {"query": prompt, "limit_images": 6, "limit_texts": 6, "limit_audio": 4},
                "fallback_vector",
            )

        reply_lines = [
            f"**Standalone Zero-LLM Vector & Skill Agent** (`{profile['label']}` · {len(activated)} custom skill(s), {len(tool_trace)} offline DB/vector tool(s); works without any LLM — start `llama-server` optionally for generative answers):\n"
        ]
        if safety_warnings:
            for sw in safety_warnings:
                reply_lines.append(f"⚠️ {sw}")
            reply_lines.append("")

        if mm_res and mm_res.get("ok"):
            if mm_res.get("images"):
                reply_lines.append(f"**Vector-Matched Offline Images ({len(mm_res['images'])}):**")
                for im in mm_res["images"][:6]:
                    sc_txt = f" (sim {im['vector_score']:.2f})" if im.get("vector_score") else ""
                    reply_lines.append(f"- 🖼️ **{im.get('title') or 'Image'}** [{im.get('source_kind', 'local')}]{sc_txt} — `{im.get('path_or_url', '')}`")
                reply_lines.append("")
            if mm_res.get("texts"):
                reply_lines.append(f"**Vector-Matched Relevant Texts & Guides ({len(mm_res['texts'])}):**")
                for tx in mm_res["texts"][:6]:
                    col = f" · {tx['collection']}" if tx.get("collection") else ""
                    sn = f": {(tx.get('snippet') or '')[:170]}" if tx.get("snippet") else ""
                    reply_lines.append(f"- 📖 **[{tx.get('source_kind', 'text')}] {tx.get('title', '')}**{col} (`{tx.get('rel_path', '')}`){sn}")
                reply_lines.append("")
            if mm_res.get("audio"):
                reply_lines.append(f"**Matching Offline Audio / Hear Tracks ({len(mm_res['audio'])}):**")
                for au in mm_res["audio"][:4]:
                    reply_lines.append(f"- 🔊 **[{au.get('collection', 'audio')}] {au.get('title', '')}** — `{au.get('rel_path', '')}`")
                reply_lines.append("")

        for res in prefetched_results:
            tname = res.get("_tool")
            if tname == "export_results" and res.get("ok"):
                reply_lines.append(
                    f"📄 **Generated {res['format'].upper()} Dossier:** `{res['filename']}` "
                    f"({res['item_count']} items, {res['size_human']}) — download at `{res['download_url']}`\n"
                )
            elif tname == "search_kiwix_zims" and res.get("ok") and res.get("results"):
                reply_lines.append(f"**Kiwix ZIM Full-Text Hits ({res['count']}):**")
                for kr in res["results"]:
                    reply_lines.append(f"- **{kr['title']}** (`{kr['path']}`): {kr['snippet'][:180]}")
                reply_lines.append("")
            elif tname == "search_resilience_guides" and res.get("ok") and res.get("results"):
                reply_lines.append(f"**Resilience & Open-Education Guide Hits ({res.get('total_matches', len(res['results']))}):**")
                for rg in res["results"][:6]:
                    bk = f" ({rg['book']})" if rg.get("book") else ""
                    sn = f": {rg['snippet'][:180]}" if rg.get("snippet") else ""
                    reply_lines.append(f"- **[{rg['source']}] {rg['title']}**{bk} (`{rg['rel_path']}`){sn}")
                reply_lines.append("")
            elif tname == "search_audio_library" and res.get("ok") and res.get("results"):
                reply_lines.append(f"**Offline Audio Library Hits ({res.get('total_matches', len(res['results']))}):**")
                for ra in res["results"][:6]:
                    reply_lines.append(f"- **[{ra['collection']}] {ra['title']}** ({ra.get('creator') or 'PD'}) — `{ra['rel_path']}` ({ra.get('size_human', '')})")
                reply_lines.append("")
            elif tname == "search_bulk_knowledge" and res.get("ok") and res.get("results"):
                reply_lines.append(f"**Science / GIS / Courseware Vault Hits ({res.get('total_matches', len(res['results']))}):**")
                for rb in res["results"][:6]:
                    reply_lines.append(f"- **[{rb['collection']}] {rb['title']}** — `{rb['rel_path']}` ({rb.get('size_human', '')})")
                reply_lines.append("")
            elif tname == "search_local_docs" and res.get("ok") and res.get("documents"):
                reply_lines.append(f"**Local Vault Document Hits ({res['count']}):**")
                for ld in res["documents"]:
                    reply_lines.append(f"- `{ld['rel_path']}` ({ld['doc_type']}): {(ld.get('snippet') or ld.get('excerpt') or '')[:160]}")
                reply_lines.append("")
            elif tname == "pull_links" and res.get("ok") and res.get("links"):
                reply_lines.append(f"**Extracted Links ({res['count']}):**")
                for lk in res["links"][:10]:
                    reply_lines.append(f"- [{lk.get('link_type','url')}] `{lk['entry_id']}`: {lk['url']}")
                reply_lines.append("")
            elif tname == "get_cadence_metrics" and res.get("ok"):
                if res.get("entry"):
                    em = res["entry"]
                    reply_lines.append(
                        f"**Update Cadence (`{em['id']}`):** avg **{em.get('avg_label')}** "
                        f"(source: `{em.get('source')}`, snapshots: {em.get('observed_snapshots')}, "
                        f"age: {em.get('age_days')} d, next expected: {em.get('next_expected_date') or '—'})\n"
                    )
                elif res.get("metrics"):
                    cm = res["metrics"]
                    reply_lines.append(
                        f"**Category Cadence (`{res.get('category')}`):** {cm['total']} repos "
                        f"({cm['observed_count']} observed, avg **{cm.get('observed_avg_days')} d**, avg age **{cm.get('avg_age_days')} d**)\n"
                    )
                elif res.get("summary"):
                    sm = res["summary"]
                    reply_lines.append(
                        f"**Fleet Update Velocity:** {sm.get('observed_count')} repos with observed history — "
                        f"mean **{sm.get('observed_avg_days')} d**, median **{sm.get('observed_median_days')} d**, "
                        f"avg age **{sm.get('avg_age_days')} d**.\n"
                    )
            elif tname == "search_vault" and res.get("items"):
                reply_lines.append(f"**Matched Vault Sources ({res['total']} total via `{res['mode']}`):**")
                for it in res["items"]:
                    reply_lines.append(
                        f"- **{it['name']}** (`[{it['id']}]`) — {it['category']}, {it['size_human']}, "
                        f"snapshot `{it['latest_snapshot']}`, avg update `{it['avg_label']}`"
                    )
                    if it.get("notes"):
                        reply_lines.append(f"  _{it['notes']}_")
                reply_lines.append("")

        if not citations_map and not exports_created and len(reply_lines) <= 2:
            reply_lines.append(
                "No direct catalog records matched that phrasing. Try mentioning a topic (e.g. `water`, `medicine`, `maps`, `python`), "
                "pinning a custom skill from the sidebar, or asking to `export pdf of survival`."
            )

        return {
            "backend": "skill-agent-fallback",
            "model": None,
            "reply": "\n".join(reply_lines).strip(),
            "tool_calls": tool_trace,
            "exports": exports_created,
            "citations": list(citations_map.values())[:10],
            "multimodal": mm_res,
            "setup_hint": True,
            **base_meta,
        }

    def _compact_tool_preview(self, res: dict[str, Any]) -> str:
        if not res.get("ok"):
            return str(res.get("error") or "failed")[:140]
        t = res.get("_tool")
        if t == "vector_search_multimodal":
            cnts = res.get("counts") or {}
            return f"{cnts.get('images', 0)} img, {cnts.get('texts', 0)} text, {cnts.get('audio', 0)} audio ({res.get('elapsed_ms', 0)} ms)"
        if t == "index_vault_vectors":
            return f"{res.get('image_vectors', 0)} img vecs, {res.get('text_vectors', 0)} text vecs"
        if t == "get_vault_gaps":
            c = res.get("counts") or {}
            return f"{c.get('open', 0)} open, {c.get('in_progress', 0)} active, {c.get('filled', 0)} filled"
        if t == "search_top_torrents":
            return f"{res.get('total_matches', 0)} open torrent(s) matched"
        if t == "plan_torrent_budget":
            sm = res.get("summary") or {}
            pol = res.get("policy") or {}
            return f"{pol.get('tier_label','?')} ({pol.get('torrent_pct',0)}%): {sm.get('selected_payload_count',0)} kept ({sm.get('planned_payload_human','0 B')})"
        if t == "get_lan_status":
            c = res.get("counts") or {}
            return f"LAN IP={res.get('primary_ip') or 'none'}, {c.get('users', 0)} user(s), {c.get('devices_active', 0)} active / {c.get('devices_pending', 0)} pending device(s)"
        if t == "list_lan_devices":
            return f"{res.get('count', 0)} LAN device(s) listed"
        if t == "search_vault":
            return ", ".join(i["id"] for i in res.get("items", [])[:5]) or "0 matches"
        if t == "get_entry_details":
            e = res.get("entry") or {}
            return f"{e.get('id')} ({e.get('size_human')}, {e.get('latest_snapshot')})"
        if t == "pull_links":
            return f"{res.get('count', 0)} link(s) extracted"
        if t == "query_vault_sql":
            return f"{res.get('row_count', 0)} row(s): {', '.join(res.get('columns', [])[:5])}"
        if t == "search_kiwix_zims":
            return f"{res.get('count', 0)} ZIM article hit(s)"
        if t == "read_kiwix_article":
            return f"{res.get('title', '')[:60]} ({len(res.get('excerpt', ''))} chars)"
        if t == "search_local_docs":
            return f"{res.get('count', 0)} local document(s)"
        if t == "search_resilience_guides":
            return f"{res.get('total_matches', 0)} guide hit(s) ({res.get('source', 'all')})"
        if t == "search_audio_library":
            return f"{res.get('total_matches', 0)} audio track(s)"
        if t == "search_bulk_knowledge":
            return f"{res.get('total_matches', 0)} bulk vault item(s)"
        if t == "get_voice_stack":
            return f"stt_ready={(res.get('stt') or {}).get('ready')}, tts_ready={(res.get('tts') or {}).get('ready')}"
        if t == "get_cadence_metrics":
            if res.get("entry"):
                return f"{res['entry']['id']}: {res['entry'].get('avg_label')}"
            return f"avg {res.get('summary', {}).get('observed_avg_days', '—')} d"
        if t == "export_results":
            return f"{res.get('filename')} ({res.get('size_human')})"
        return "ok"

    def _format_prefetched_facts(self, results: list[dict[str, Any]], *, max_chars: int = 1600) -> str:
        parts: list[str] = []
        used = 0
        for r in results:
            if not r.get("ok"):
                continue
            t = r.get("_tool")
            chunk = ""
            if t == "search_vault" and r.get("items"):
                chunk = "\n".join(
                    f"- [{i['id']}] {i['name']} ({i['size_human']}, snap {i['latest_snapshot']}, avg {i['avg_label']}): {i.get('notes','')[:100]}"
                    for i in r["items"]
                )
            elif t == "search_kiwix_zims" and r.get("results"):
                chunk = "Kiwix articles: " + " | ".join(f"{x['title']}: {x['snippet'][:110]}" for x in r["results"])
            elif t == "search_local_docs" and r.get("documents"):
                chunk = "Local docs: " + " | ".join(f"{d['rel_path']}: {(d.get('snippet') or d.get('excerpt',''))[:100]}" for d in r["documents"])
            elif t == "search_resilience_guides" and r.get("results"):
                chunk = "Resilience guides: " + " | ".join(
                    f"[{x['source']}] {x['title']} ({x['rel_path']}): {(x.get('snippet') or '')[:110]}"
                    for x in r["results"][:5]
                )
            elif t == "search_audio_library" and r.get("results"):
                chunk = "Audio tracks: " + " | ".join(f"[{x['collection']}] {x['title']} ({x['rel_path']})" for x in r["results"][:5])
            elif t == "search_bulk_knowledge" and r.get("results"):
                chunk = "Science/GIS/OCW: " + " | ".join(f"[{x['collection']}] {x['title']} ({x['rel_path']})" for x in r["results"][:5])
            elif t == "pull_links" and r.get("links"):
                chunk = "Links: " + " ; ".join(f"[{l['link_type']}] {l['url']}" for l in r["links"][:6])
            elif t == "get_cadence_metrics":
                chunk = f"Cadence: {json.dumps(r.get('entry') or r.get('metrics') or r.get('summary', {}))[:320]}"
            elif t == "export_results":
                chunk = f"Export created: {r['filename']} ({r['item_count']} items) URL={r['download_url']}"
            if chunk and used + len(chunk) + 1 <= max_chars:
                parts.append(chunk)
                used += len(chunk) + 1
        return "\n".join(parts)
