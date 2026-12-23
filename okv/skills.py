"""Per-model custom agent skills generator, budget-aware router & SKILL.md pack builder.

Every catalog item provisioned for a given offline AI model (by storage kit, active vault
drive manifest/state, or full catalog) receives a dedicated custom skill formatted to match
that exact model's parameter scale, context window, and tool-calling protocol, together with
database interaction skills (`vault.db` SQLite FTS5/SQL, `kiwix-serve` ZIM Xapian search,
`documents_fts`, maps/geodata, raw dumps, and PDF/PNG export) and domain workflow skills.
"""
from __future__ import annotations

import datetime as dt
import json
import os
import re
from pathlib import Path
from typing import Any

from . import CATEGORY_TITLES, TIERS, __version__, entry_bytes, human_bytes, kit_name
from .catalog import is_entry_downloadable, load_catalog, load_state, short_cadence
from .database import _norm_format, compute_relations, extract_entry_tags
from .drives import inspect_vault_dir

# ----------------------------------------------------------------- Model Profiles

TIER_SPECS: dict[str, dict[str, Any]] = {
    "tiny": {
        "prompt_style": "tiny",
        "tool_protocol": "preroute_tag",
        "allow_sql": False,
        "max_tool_hops": 1,
        "max_item_skills": 2,
        "max_domain_skills": 1,
        "max_db_skills": 1,
        "rag_top_k": 3,
        "max_tokens": 384,
        "temperature": 0.2,
        "description": "Ultra-compact (<=0.5B): server pre-executes matched DB queries & injects razor-short facts; supports [[TOOL:name|arg=val]] tags.",
    },
    "small": {
        "prompt_style": "compact",
        "tool_protocol": "json_block",
        "allow_sql": False,
        "max_tool_hops": 2,
        "max_item_skills": 3,
        "max_domain_skills": 1,
        "max_db_skills": 2,
        "rag_top_k": 4,
        "max_tokens": 512,
        "temperature": 0.25,
        "description": "Small (0.5B-1.5B): compact skills + structured JSON tool blocks & pre-routing.",
    },
    "medium": {
        "prompt_style": "compact",
        "tool_protocol": "openai_tools",
        "allow_sql": True,
        "max_tool_hops": 3,
        "max_item_skills": 4,
        "max_domain_skills": 2,
        "max_db_skills": 2,
        "rag_top_k": 5,
        "max_tokens": 640,
        "temperature": 0.25,
        "description": "Medium (1.5B-3B): OpenAI tool-calling loop with SQLite FTS5, read-only SQL & Kiwix ZIM search.",
    },
    "capable": {
        "prompt_style": "full",
        "tool_protocol": "openai_tools",
        "allow_sql": True,
        "max_tool_hops": 4,
        "max_item_skills": 6,
        "max_domain_skills": 2,
        "max_db_skills": 3,
        "rag_top_k": 6,
        "max_tokens": 896,
        "temperature": 0.3,
        "description": "Capable (3B-6B): rich item skills, multi-hop SQLite SQL + Kiwix ZIM + local docs + PDF/PNG exports.",
    },
    "flagship": {
        "prompt_style": "full",
        "tool_protocol": "openai_tools",
        "allow_sql": True,
        "max_tool_hops": 5,
        "max_item_skills": 8,
        "max_domain_skills": 3,
        "max_db_skills": 4,
        "rag_top_k": 8,
        "max_tokens": 1200,
        "temperature": 0.3,
        "description": "Flagship (7B-20B+): deep multi-hop cross-referencing across full archive, SQL analytics & raw dumps.",
    },
}

MODEL_PROFILES: dict[str, dict[str, Any]] = {
    "llm-gemma3-270m-gguf": {
        "id": "llm-gemma3-270m-gguf",
        "label": "Gemma 3 270M IT (Q4_K_M · 2 GB Kit)",
        "tier": "tiny",
        "params_b": 0.27,
        "default_kit": 2,
        "context_tokens": 4096,
        "skill_budget_chars": 1800,
        "ram_gb": 1.0,
        "direct_gguf": True,
        "filename_hints": ["gemma-3-270m", "gemma3-270m"],
    },
    "llm-smollm2-360m-gguf": {
        "id": "llm-smollm2-360m-gguf",
        "label": "SmolLM2 360M Instruct (Q4_K_M · 2 GB Swap)",
        "tier": "tiny",
        "params_b": 0.36,
        "default_kit": 2,
        "context_tokens": 4096,
        "skill_budget_chars": 2000,
        "ram_gb": 1.0,
        "direct_gguf": True,
        "filename_hints": ["smollm2-360m", "smollm2"],
    },
    "llm-qwen35-0.8b-gguf": {
        "id": "llm-qwen35-0.8b-gguf",
        "label": "Qwen 3.5 0.8B (Q4_K_M · Small USB)",
        "tier": "small",
        "params_b": 0.8,
        "default_kit": 64,
        "context_tokens": 8192,
        "skill_budget_chars": 3400,
        "ram_gb": 1.5,
        "direct_gguf": True,
        "filename_hints": ["qwen3.5-0.8b", "qwen35-0.8b"],
    },
    "llm-qwen35-2b-gguf": {
        "id": "llm-qwen35-2b-gguf",
        "label": "Qwen 3.5 2B (Q4_K_M · 64 GB Kit)",
        "tier": "medium",
        "params_b": 2.0,
        "default_kit": 64,
        "context_tokens": 8192,
        "skill_budget_chars": 5400,
        "ram_gb": 3.0,
        "direct_gguf": True,
        "filename_hints": ["qwen3.5-2b", "qwen35-2b"],
    },
    "llm-qwen35-4b-gguf": {
        "id": "llm-qwen35-4b-gguf",
        "label": "Qwen 3.5 4B (Q4_K_M · 256 GB Kit)",
        "tier": "capable",
        "params_b": 4.0,
        "default_kit": 256,
        "context_tokens": 16384,
        "skill_budget_chars": 8800,
        "ram_gb": 5.0,
        "direct_gguf": True,
        "filename_hints": ["qwen3.5-4b", "qwen35-4b"],
    },
    "llm-gemma4-e2b-gguf": {
        "id": "llm-gemma4-e2b-gguf",
        "label": "Gemma 4 E2B IT (Q4_K_M · 256 GB Kit)",
        "tier": "capable",
        "params_b": 4.5,
        "default_kit": 256,
        "context_tokens": 16384,
        "skill_budget_chars": 9200,
        "ram_gb": 6.0,
        "direct_gguf": True,
        "filename_hints": ["gemma-4-e2b", "gemma4-e2b"],
    },
    "llm-gemma4-e4b-gguf": {
        "id": "llm-gemma4-e4b-gguf",
        "label": "Gemma 4 E4B IT (Q4_K_M · 16 GB RAM Fast)",
        "tier": "capable",
        "params_b": 8.0,
        "default_kit": 1000,
        "context_tokens": 32768,
        "skill_budget_chars": 12000,
        "ram_gb": 7.5,
        "direct_gguf": True,
        "filename_hints": ["gemma-4-e4b", "gemma4-e4b"],
    },
    "llm-qwen35-9b-gguf": {
        "id": "llm-qwen35-9b-gguf",
        "label": "Qwen 3.5 9B (Q4_K_M · 16 GB RAM Tool-Caller)",
        "tier": "flagship",
        "params_b": 9.0,
        "default_kit": 1000,
        "context_tokens": 32768,
        "skill_budget_chars": 14500,
        "ram_gb": 8.5,
        "direct_gguf": True,
        "filename_hints": ["qwen3.5-9b", "qwen35-9b"],
    },
    "llm-gemma4-12b-gguf": {
        "id": "llm-gemma4-12b-gguf",
        "label": "Gemma 4 12B IT (Q4_K_M · 16 GB RAM Max)",
        "tier": "flagship",
        "params_b": 12.0,
        "default_kit": 1000,
        "context_tokens": 32768,
        "skill_budget_chars": 16000,
        "ram_gb": 10.5,
        "direct_gguf": True,
        "filename_hints": ["gemma-4-12b", "gemma4-12b"],
    },
    "llm-gpt-oss-20b-gguf": {
        "id": "llm-gpt-oss-20b-gguf",
        "label": "gpt-oss 20B MoE (Direct GGUF Q4_K_M)",
        "tier": "flagship",
        "params_b": 20.0,
        "default_kit": 4000,
        "context_tokens": 32768,
        "skill_budget_chars": 18000,
        "ram_gb": 15.0,
        "direct_gguf": True,
        "filename_hints": ["gpt-oss-20b"],
    },
    "llm-gemma4-26b-a4b-gguf": {
        "id": "llm-gemma4-26b-a4b-gguf",
        "label": "Gemma 4 26B-A4B MoE (Direct GGUF · 24-32 GB RAM)",
        "tier": "flagship",
        "params_b": 26.0,
        "default_kit": 4000,
        "context_tokens": 32768,
        "skill_budget_chars": 20000,
        "ram_gb": 20.0,
        "direct_gguf": True,
        "filename_hints": ["gemma-4-26b", "gemma4-26b"],
    },
    "llm-qwen35-27b-gguf": {
        "id": "llm-qwen35-27b-gguf",
        "label": "Qwen 3.5 27B (Direct GGUF · 24-32 GB RAM)",
        "tier": "flagship",
        "params_b": 27.0,
        "default_kit": 4000,
        "context_tokens": 32768,
        "skill_budget_chars": 20000,
        "ram_gb": 22.0,
        "direct_gguf": True,
        "filename_hints": ["qwen3.5-27b", "qwen35-27b"],
    },
    # --- PirateFace Top-5 Stock GGUFs ---
    "llm-pf-qwen4-35b-a3b-gguf": {
        "id": "llm-pf-qwen4-35b-a3b-gguf",
        "label": "Qwen 4 35B-A3B MoE (PirateFace Top Stock #1)",
        "tier": "flagship",
        "params_b": 35.0,
        "default_kit": 8000,
        "context_tokens": 32768,
        "skill_budget_chars": 22000,
        "ram_gb": 28.0,
        "direct_gguf": True,
        "filename_hints": ["qwen4-35b-a3b"],
    },
    "llm-pf-inkling2-mini-gguf": {
        "id": "llm-pf-inkling2-mini-gguf",
        "label": "Inkling-2-Mini (PirateFace Featured Stock)",
        "tier": "flagship",
        "params_b": 24.0,
        "default_kit": 8000,
        "context_tokens": 32768,
        "skill_budget_chars": 20000,
        "ram_gb": 20.0,
        "direct_gguf": True,
        "filename_hints": ["inkling-2-mini-ud"],
    },
    "llm-pf-qwen38-27b-gguf": {
        "id": "llm-pf-qwen38-27b-gguf",
        "label": "Qwen 3.8 27B (PirateFace Top Stock Lineage)",
        "tier": "flagship",
        "params_b": 27.0,
        "default_kit": 8000,
        "context_tokens": 32768,
        "skill_budget_chars": 20000,
        "ram_gb": 22.0,
        "direct_gguf": True,
        "filename_hints": ["qwen3.8-27b"],
    },
    "llm-pf-muse-glimmer-30b-gguf": {
        "id": "llm-pf-muse-glimmer-30b-gguf",
        "label": "Muse Glimmer 30B (PirateFace Top Seeded Stock)",
        "tier": "flagship",
        "params_b": 30.0,
        "default_kit": 8000,
        "context_tokens": 32768,
        "skill_budget_chars": 20000,
        "ram_gb": 24.0,
        "direct_gguf": True,
        "filename_hints": ["muse-glimmer-30b"],
    },
    "llm-pf-minicpm-o-45-gguf": {
        "id": "llm-pf-minicpm-o-45-gguf",
        "label": "MiniCPM-o 4.5 Omnimodal Vision+Audio (PirateFace Stock · 16 GB RAM)",
        "tier": "flagship",
        "params_b": 8.0,
        "default_kit": 1000,
        "context_tokens": 32768,
        "skill_budget_chars": 15000,
        "ram_gb": 8.0,
        "direct_gguf": True,
        "filename_hints": ["minicpm-o-4_5", "minicpm-o-4.5"],
    },
    # --- PirateFace Top-5 Uncensored / Abliterated GGUFs ---
    "llm-pf-inkling2-mini-uncensored-gguf": {
        "id": "llm-pf-inkling2-mini-uncensored-gguf",
        "label": "Inkling-2-Mini Uncensored (PirateFace Top Uncensored #1)",
        "tier": "flagship",
        "params_b": 24.0,
        "default_kit": 8000,
        "context_tokens": 32768,
        "skill_budget_chars": 20000,
        "ram_gb": 18.0,
        "direct_gguf": True,
        "filename_hints": ["inkling-2-mini-uncensored"],
    },
    "llm-pf-ornith15-35b-abliterated-gguf": {
        "id": "llm-pf-ornith15-35b-abliterated-gguf",
        "label": "Ornith 1.5 35B-A3B Abliterated MoE (PirateFace Top Uncensored)",
        "tier": "flagship",
        "params_b": 35.0,
        "default_kit": 8000,
        "context_tokens": 32768,
        "skill_budget_chars": 20000,
        "ram_gb": 22.0,
        "direct_gguf": True,
        "filename_hints": ["ornith-1.5-35b-a3b-abliterated"],
    },
    "llm-pf-gemma4-26b-abliterated-gguf": {
        "id": "llm-pf-gemma4-26b-abliterated-gguf",
        "label": "Huihui Gemma 4 26B-A4B Abliterated (PirateFace Top Uncensored)",
        "tier": "flagship",
        "params_b": 26.0,
        "default_kit": 8000,
        "context_tokens": 32768,
        "skill_budget_chars": 20000,
        "ram_gb": 20.0,
        "direct_gguf": True,
        "filename_hints": ["huihui-gemma-4-26b-a4b-it-abliterated"],
    },
    "llm-pf-gemma4-12b-heretic-abliterated-gguf": {
        "id": "llm-pf-gemma4-12b-heretic-abliterated-gguf",
        "label": "Gemma 4 12B Heretic Abliterated (PirateFace Uncensored · 16 GB RAM)",
        "tier": "flagship",
        "params_b": 12.0,
        "default_kit": 4000,
        "context_tokens": 32768,
        "skill_budget_chars": 16000,
        "ram_gb": 10.5,
        "direct_gguf": True,
        "filename_hints": ["gemma-4-12b-heretic-abliterated"],
    },
    "llm-pf-llama32-3b-uncensored-gguf": {
        "id": "llm-pf-llama32-3b-uncensored-gguf",
        "label": "Llama 3.2 3B Uncensored (PirateFace Fast Laptop Uncensored)",
        "tier": "capable",
        "params_b": 3.0,
        "default_kit": 256,
        "context_tokens": 16384,
        "skill_budget_chars": 9000,
        "ram_gb": 4.0,
        "direct_gguf": True,
        "filename_hints": ["llama-3.2-3b-uncensored"],
    },
    # --- Vision / Multimodal Encoders, Offline Image Gen & SigLIP2 Image Search ---
    "llm-qwen3-vl-4b-gguf": {
        "id": "llm-qwen3-vl-4b-gguf",
        "label": "Qwen 3 VL 4B Instruct (Offline Vision VLM + FLUX.3 Encoder)",
        "tier": "capable",
        "params_b": 4.0,
        "default_kit": 256,
        "context_tokens": 16384,
        "skill_budget_chars": 9500,
        "ram_gb": 5.5,
        "direct_gguf": True,
        "filename_hints": ["qwen3vl-4b", "qwen3-vl-4b"],
    },
    "llm-qwen3-4b-2507-gguf": {
        "id": "llm-qwen3-4b-2507-gguf",
        "label": "Qwen 3 4B Instruct 2507 (LLM + Z-Image / FLUX.2 Text Encoder)",
        "tier": "capable",
        "params_b": 4.0,
        "default_kit": 256,
        "context_tokens": 16384,
        "skill_budget_chars": 9000,
        "ram_gb": 5.0,
        "direct_gguf": True,
        "filename_hints": ["qwen3-4b-instruct-2507"],
    },
    "img-flux3-klein-gguf": {
        "id": "img-flux3-klein-gguf",
        "label": "FLUX.3 Image Klein (Q4_0 · Photorealism & Multi-Image Editing)",
        "tier": "capable",
        "params_b": 4.0,
        "default_kit": 8000,
        "context_tokens": 4096,
        "skill_budget_chars": 6000,
        "ram_gb": 8.0,
        "direct_gguf": True,
        "filename_hints": ["flux3-image-klein"],
    },
    "img-flux2-klein-4b-gguf": {
        "id": "img-flux2-klein-4b-gguf",
        "label": "FLUX.2 Klein 4B (Q4_K_M · Apache-2.0 Fast Photorealism)",
        "tier": "capable",
        "params_b": 4.0,
        "default_kit": 8000,
        "context_tokens": 4096,
        "skill_budget_chars": 6000,
        "ram_gb": 6.0,
        "direct_gguf": True,
        "filename_hints": ["flux-2-klein-4b"],
    },
    "img-z-image-turbo-gguf": {
        "id": "img-z-image-turbo-gguf",
        "label": "Z-Image-Turbo 6B (Q4_K_M · Apache-2.0 Ultra-Fast Image Gen)",
        "tier": "capable",
        "params_b": 6.0,
        "default_kit": 8000,
        "context_tokens": 4096,
        "skill_budget_chars": 6000,
        "ram_gb": 7.0,
        "direct_gguf": True,
        "filename_hints": ["z-image-turbo"],
    },
    "img-qwen-image-21-turbo-gguf": {
        "id": "img-qwen-image-21-turbo-gguf",
        "label": "Qwen-Image-2.1-Turbo (Q4_K_M · Typography, Signs & Diagrams)",
        "tier": "capable",
        "params_b": 7.0,
        "default_kit": 8000,
        "context_tokens": 4096,
        "skill_budget_chars": 6000,
        "ram_gb": 8.0,
        "direct_gguf": True,
        "filename_hints": ["qwen-image-2.1-turbo"],
    },
    "img-siglip2-vision-onnx": {
        "id": "img-siglip2-vision-onnx",
        "label": "SigLIP2 Base Patch16-224 Vision Encoder (ONNX INT8 · Offline Image Search)",
        "tier": "small",
        "params_b": 0.4,
        "default_kit": 8000,
        "context_tokens": 4096,
        "skill_budget_chars": 3200,
        "ram_gb": 1.0,
        "direct_gguf": False,
        "filename_hints": ["vision_model_int8.onnx"],
    },
    "img-siglip2-text-onnx": {
        "id": "img-siglip2-text-onnx",
        "label": "SigLIP2 Base Patch16-224 Text Encoder (ONNX INT8 · Offline Image Search)",
        "tier": "small",
        "params_b": 0.4,
        "default_kit": 8000,
        "context_tokens": 4096,
        "skill_budget_chars": 3200,
        "ram_gb": 1.0,
        "direct_gguf": False,
        "filename_hints": ["text_model_int8.onnx"],
    },
    "img-siglip2-tokenizer-json": {
        "id": "img-siglip2-tokenizer-json",
        "label": "SigLIP2 Base Patch16-224 Tokenizer (tokenizer.json · Offline Image Search)",
        "tier": "small",
        "params_b": 0.4,
        "default_kit": 8000,
        "context_tokens": 4096,
        "skill_budget_chars": 3200,
        "ram_gb": 0.5,
        "direct_gguf": False,
        "filename_hints": ["tokenizer.json"],
    },
    # --- Offline Voice AI (Whisper STT + Piper TTS) ---
    "stt-whisper-base-en-gguf": {
        "id": "stt-whisper-base-en-gguf",
        "label": "Whisper Base EN (GGML · Fast 148 MB Offline Speech-to-Text)",
        "tier": "tiny",
        "params_b": 0.07,
        "default_kit": 64,
        "context_tokens": 4096,
        "skill_budget_chars": 2400,
        "ram_gb": 0.5,
        "direct_gguf": False,
        "filename_hints": ["ggml-base.en.bin"],
    },
    "stt-whisper-large-v3-turbo-gguf": {
        "id": "stt-whisper-large-v3-turbo-gguf",
        "label": "Whisper Large-v3-Turbo Q5_0 (GGML · Multilingual Offline STT)",
        "tier": "small",
        "params_b": 0.8,
        "default_kit": 256,
        "context_tokens": 4096,
        "skill_budget_chars": 3200,
        "ram_gb": 1.5,
        "direct_gguf": False,
        "filename_hints": ["ggml-large-v3-turbo-q5_0.bin"],
    },
    "tts-piper-en-amy-medium": {
        "id": "tts-piper-en-amy-medium",
        "label": "Piper TTS Voice — en_US Amy Medium (ONNX · Offline Speech Synthesis)",
        "tier": "tiny",
        "params_b": 0.03,
        "default_kit": 64,
        "context_tokens": 2048,
        "skill_budget_chars": 2000,
        "ram_gb": 0.3,
        "direct_gguf": False,
        "filename_hints": ["en_us-amy-medium.onnx"],
    },
    "tts-piper-en-ryan-high": {
        "id": "tts-piper-en-ryan-high",
        "label": "Piper TTS Voice — en_US Ryan High (ONNX · Studio Offline Speech)",
        "tier": "tiny",
        "params_b": 0.06,
        "default_kit": 256,
        "context_tokens": 2048,
        "skill_budget_chars": 2000,
        "ram_gb": 0.4,
        "direct_gguf": False,
        "filename_hints": ["en_us-ryan-high.onnx"],
    },
    "tts-piper-en-lessac-high": {
        "id": "tts-piper-en-lessac-high",
        "label": "Piper TTS Voice — en_US Lessac High (ONNX · Natural Offline Speech)",
        "tier": "tiny",
        "params_b": 0.06,
        "default_kit": 256,
        "context_tokens": 2048,
        "skill_budget_chars": 2000,
        "ram_gb": 0.4,
        "direct_gguf": False,
        "filename_hints": ["en_us-lessac-high.onnx"],
    },
    "llm-gemma3-4b": {
        "id": "llm-gemma3-4b",
        "label": "Gemma 3 4B (Ollama · 256 GB Kit)",
        "tier": "capable",
        "params_b": 4.0,
        "default_kit": 256,
        "context_tokens": 16384,
        "skill_budget_chars": 8500,
        "ram_gb": 5.0,
        "direct_gguf": False,
        "filename_hints": ["gemma3:4b", "gemma-3-4b"],
    },
    "llm-mistral-7b": {
        "id": "llm-mistral-7b",
        "label": "Mistral 7B (Ollama · 1 TB Kit)",
        "tier": "flagship",
        "params_b": 7.0,
        "default_kit": 1000,
        "context_tokens": 16384,
        "skill_budget_chars": 12000,
        "ram_gb": 8.0,
        "direct_gguf": False,
        "filename_hints": ["mistral:7b", "mistral-7b"],
    },
    "llm-llama31-8b": {
        "id": "llm-llama31-8b",
        "label": "Llama 3.1 8B (Ollama · 1 TB Kit)",
        "tier": "flagship",
        "params_b": 8.0,
        "default_kit": 1000,
        "context_tokens": 16384,
        "skill_budget_chars": 12500,
        "ram_gb": 8.0,
        "direct_gguf": False,
        "filename_hints": ["llama3.1", "llama-3.1-8b"],
    },
    "llm-qwen3-8b": {
        "id": "llm-qwen3-8b",
        "label": "Qwen 3 8B (Ollama · 1 TB Kit)",
        "tier": "flagship",
        "params_b": 8.0,
        "default_kit": 1000,
        "context_tokens": 32768,
        "skill_budget_chars": 14000,
        "ram_gb": 8.0,
        "direct_gguf": False,
        "filename_hints": ["qwen3:8b", "qwen3-8b"],
    },
    "llm-gemma3-12b": {
        "id": "llm-gemma3-12b",
        "label": "Gemma 3 12B (Ollama · 4 TB Archive)",
        "tier": "flagship",
        "params_b": 12.0,
        "default_kit": 4000,
        "context_tokens": 32768,
        "skill_budget_chars": 16000,
        "ram_gb": 12.0,
        "direct_gguf": False,
        "filename_hints": ["gemma3:12b", "gemma-3-12b"],
    },
    "llm-phi4-14b": {
        "id": "llm-phi4-14b",
        "label": "Phi-4 14B (Ollama · 4 TB Archive)",
        "tier": "flagship",
        "params_b": 14.0,
        "default_kit": 4000,
        "context_tokens": 16384,
        "skill_budget_chars": 14500,
        "ram_gb": 14.0,
        "direct_gguf": False,
        "filename_hints": ["phi4", "phi-4"],
    },
    "llm-gpt-oss-20b": {
        "id": "llm-gpt-oss-20b",
        "label": "gpt-oss 20B (Ollama · 4 TB Archive)",
        "tier": "flagship",
        "params_b": 20.0,
        "default_kit": 4000,
        "context_tokens": 32768,
        "skill_budget_chars": 18000,
        "ram_gb": 20.0,
        "direct_gguf": False,
        "filename_hints": ["gpt-oss"],
    },
    "all-catalog": {
        "id": "all-catalog",
        "label": "Full Catalog Agent (All 210 Sources)",
        "tier": "flagship",
        "params_b": 12.0,
        "default_kit": None,
        "context_tokens": 32768,
        "skill_budget_chars": 18000,
        "ram_gb": 10.5,
        "direct_gguf": False,
        "filename_hints": [],
    },
}

# Curated safety annotations & extra triggers for high-consequence items
_SAFETY_RULES: dict[str, tuple[str, str]] = {
    "medical": (
        "high",
        "MEDICAL SAFETY: Never substitute LLM output for verified clinical text. Quote/open the bundled medical ZIM directly and verify drug dosages, contraindications, and trauma steps.",
    ),
    "usda-2015": (
        "high",
        "FOOD SAFETY (BOTULISM): Always confirm exact pressure-canning PSI, processing minutes, jar size, and altitude adjustments inside the USDA guide directly.",
    ),
    "zimgit-food-preparation": (
        "medium",
        "FOOD SAFETY: Confirm safe preservation temperatures, pH/acidity, and storage durations directly in the bundled guide.",
    ),
    "zimgit-water": (
        "high",
        "WATER SAFETY: Verify exact boil duration (1 min rolling boil; 3 min above 2,000 m), bleach concentration drops/L, and filtration pore size inside zimgit-water.",
    ),
    "restarters": (
        "medium",
        "ELECTRICAL SAFETY: Unplug mains power, discharge high-voltage capacitors, and check battery swelling before disassembly.",
    ),
    "ifixit": (
        "medium",
        "REPAIR SAFETY: Disconnect power/battery and verify ESD, lithium-battery puncture, and high-voltage warnings in the iFixit guide.",
    ),
    "noaa-enc": (
        "high",
        "NAVIGATION SAFETY: Check ENC snapshot date (rebuilt daily). Electronic archive charts do not replace Notices to Mariners when navigating.",
    ),
    "faa-vfr": (
        "high",
        "AVIATION SAFETY: VFR charts expire on a 56-day cycle. Verify effective dates before flight.",
    ),
}

_DOMAIN_PRIORITY: dict[str, list[str]] = {
    "medical": [
        "wikimed-mdwiki", "wikipedia-en-medicine-maxi", "medlineplus", "nhs-medicines",
        "military-medicine", "cdc-travel", "zimgit-medicine", "wikipedia-en-medicine-mini",
        "libretexts-med", "se-medicalsciences",
    ],
    "survival": [
        "zimgit-water", "zimgit-food-preparation", "usda-2015", "ready-gov", "beready-uk",
        "zimgit-knots", "ifixit", "restarters", "appropedia", "scoutwiki-en", "post-disaster",
    ],
    "reference": [
        "wikipedia-en-maxi", "wikipedia-en-nopic", "wikipedia-en-mini", "wikipedia-en-top-mini",
        "wikivoyage-en-maxi", "wikivoyage-en-nopic", "cia-world-factbook",
    ],
    "maps": [
        "protomaps-planet", "osm-planet-pbf", "organic-maps-region-example", "noaa-enc", "geonames",
    ],
}

_EXTRA_TRIGGERS: dict[str, list[str]] = {
    "zimgit-water": ["water", "purify", "purification", "boil", "filter", "bleach", "chlorine", "potable", "hydration", "well", "rainwater"],
    "zimgit-food-preparation": ["food", "preserve", "preservation", "dehydrate", "ferment", "smoke", "salt", "cook", "storage", "ration"],
    "usda-2015": ["canning", "jar", "mason", "botulism", "pressure canner", "usda", "pickle", "jam"],
    "zimgit-knots": ["knot", "knots", "bowline", "hitch", "rope", "lashing", "rigging", "tie", "tautline"],
    "zimgit-medicine": ["first aid", "bandage", "wound", "burn", "splint", "cpr", "tourniquet", "bleeding", "shock", "fracture", "hypothermia"],
    "military-medicine": ["trauma", "tourniquet", "hemorrhage", "field medicine", "triage", "combat", "suturing", "infection", "shock"],
    "nhs-medicines": ["drug", "drugs", "medication", "medicine", "dosage", "dose", "ibuprofen", "paracetamol", "antibiotic", "side effect", "prescription"],
    "cdc-travel": ["vaccine", "malaria", "cholera", "yellow book", "travel health", "disease", "outbreak", "fever", "parasite", "diarrhea"],
    "scoutwiki-en": ["camping", "shelter", "fire", "compass", "hiking", "outdoor", "tent", "scout", "bushcraft"],
    "restarters": ["electronics", "repair", "solder", "laptop", "charger", "appliance", "fix", "battery", "circuit"],
    "ifixit": ["teardown", "repair", "disassemble", "screen", "battery", "screwdriver", "fix", "phone", "laptop", "car"],
    "wiktionary-en-simple": ["define", "definition", "meaning", "dictionary", "word", "spelling", "synonym"],
    "wikivoyage-en-nopic": ["travel", "city", "country", "route", "embassy", "phrasebook", "climate", "visa", "transit"],
    "organic-maps-region-example": ["map", "navigate", "navigation", "gps", "offline map", "street", "directions", "mwm", "sacramento", "region"],
    "wikipedia-en-top-mini": ["wikipedia", "encyclopedia", "overview", "history", "science", "biography", "summary", "facts"],
    "wikipedia-en-medicine-mini": ["medical", "symptom", "symptoms", "condition", "anatomy", "disease", "diagnosis", "treatment"],
    "kiwix-tools": ["kiwix", "kiwix-serve", "kiwix-manage", "zim", "linux", "library.xml", "serve"],
    "kiwix-tools-windows": ["kiwix", "kiwix-serve", "kiwix-manage", "zim", "windows", "exe", "library.xml"],
    "llama-cpp-windows": ["llama", "llama.cpp", "llama-server", "gguf", "windows", "ai", "inference", "cpu"],
    "llama-cpp-linux": ["llama", "llama.cpp", "llama-server", "gguf", "linux", "ai", "inference", "cpu"],
}


def resolve_model_profile(model_ref: str | None = None, *, size_bytes: int | None = None) -> dict[str, Any]:
    """Return full merged model profile (combining MODEL_PROFILES + TIER_SPECS) for any model ID or file."""
    ref = (model_ref or "").strip()
    if ref in MODEL_PROFILES:
        base = dict(MODEL_PROFILES[ref])
    else:
        low = ref.lower()
        matched = None
        for prof in MODEL_PROFILES.values():
            if low and any(h in low for h in prof.get("filename_hints", [])):
                matched = dict(prof)
                break
        if matched:
            base = matched
        elif ref:
            # Infer tier from parameter hint in name or file size
            tier = "medium"
            params_b = 2.0
            ctx = 8192
            budget = 5000
            m_b = re.search(r"(\d+(?:\.\d+)?)\s*b\b", low)
            m_m = re.search(r"(\d+(?:\.\d+)?)\s*m\b", low)
            if m_m and not m_b:
                params_b = float(m_m.group(1)) / 1000.0
            elif m_b:
                params_b = float(m_b.group(1))
            elif size_bytes:
                gb = size_bytes / 1e9
                params_b = 0.3 if gb < 0.4 else (0.8 if gb < 0.85 else (2.0 if gb < 2.0 else (4.0 if gb < 4.2 else 8.0)))
            if params_b <= 0.5:
                tier, ctx, budget = "tiny", 4096, 1900
            elif params_b <= 1.4:
                tier, ctx, budget = "small", 8192, 3400
            elif params_b <= 3.2:
                tier, ctx, budget = "medium", 8192, 5400
            elif params_b <= 6.0:
                tier, ctx, budget = "capable", 16384, 8800
            else:
                tier, ctx, budget = "flagship", 32768, 14000
            safe_id = re.sub(r"[^a-z0-9._-]+", "-", Path(ref.replace("ollama://", "")).stem.lower()).strip("-") or "custom-model"
            base = {
                "id": safe_id,
                "label": f"Custom Model ({Path(ref.replace('ollama://', '')).name})",
                "tier": tier,
                "params_b": round(params_b, 2),
                "default_kit": 2 if tier == "tiny" else (64 if tier in ("small", "medium") else (256 if tier == "capable" else 1000)),
                "context_tokens": ctx,
                "skill_budget_chars": budget,
                "ram_gb": max(1.0, round(params_b * 1.3, 1)),
                "direct_gguf": not ref.startswith("ollama://"),
                "filename_hints": [],
            }
        else:
            base = dict(MODEL_PROFILES["llm-gemma3-270m-gguf"])

    merged = {**TIER_SPECS[base["tier"]], **base}
    merged["estimated_skill_budget_tokens"] = merged["skill_budget_chars"] // 4
    return merged


def list_model_profiles(entries: list[dict] | None = None, *, vault_dir: Path | None = None) -> list[dict[str, Any]]:
    """Return all predefined model profiles enriched with exact item & skill counts."""
    out: list[dict[str, Any]] = []
    manifest_ids = None
    if vault_dir and vault_dir.exists():
        vi = inspect_vault_dir(vault_dir)
        if vi and vi.get("selected_ids"):
            manifest_ids = set(vi["selected_ids"])

    for mid in MODEL_PROFILES:
        prof = resolve_model_profile(mid)
        if entries is not None:
            scoped = scope_entries_for_model(entries, prof, kit=prof["default_kit"])
            cats = {e["category"] for e in scoped}
            db_cnt = len(_required_db_skill_ids(scoped))
            prof["kit_item_count"] = len(scoped)
            prof["domain_skill_count"] = len(cats)
            prof["database_skill_count"] = db_cnt
            prof["total_skill_count"] = len(scoped) + len(cats) + db_cnt
            prof["kit_label"] = kit_name(prof["default_kit"]) if prof["default_kit"] else "All 193"
            if manifest_ids is not None:
                prof["vault_item_count"] = sum(1 for e in entries if e["id"] in manifest_ids)
        out.append(prof)
    return out


def scope_entries_for_model(
    entries: list[dict],
    profile: dict[str, Any],
    *,
    kit: int | None = None,
    vault_dir: Path | None = None,
    entry_ids: list[str] | None = None,
) -> list[dict]:
    """Resolve the exact list of catalog items provisioned for a model/kit/drive."""
    if entry_ids:
        want = set(entry_ids)
        return [e for e in entries if e["id"] in want]
    if vault_dir and vault_dir.exists() and kit is None:
        vi = inspect_vault_dir(vault_dir)
        if vi and vi.get("selected_ids"):
            want = set(vi["selected_ids"])
            scoped = [e for e in entries if e["id"] in want]
            if scoped:
                return scoped
    target_kit = kit if kit is not None else profile.get("default_kit")
    if target_kit is None:
        return list(entries)
    scoped = [e for e in entries if int(target_kit) in (e.get("tiers") or [])]
    # Always include the model's own entry if it is in catalog (e.g. swap models like SmolLM2 360M)
    mid = profile.get("id")
    if mid and not any(e["id"] == mid for e in scoped):
        self_e = next((e for e in entries if e["id"] == mid), None)
        if self_e:
            scoped.append(self_e)
    return scoped


def _item_triggers(e: dict) -> list[str]:
    eid = e["id"]
    trigs: set[str] = {eid.lower(), e["category"].lower(), _norm_format(e.get("format"))}
    for t in extract_entry_tags(e):
        if t not in ("auto-download", "manual", "with-images"):
            trigs.add(t.lower())
    for w in re.findall(r"[a-z0-9]{3,}", f"{eid} {e['name']} {e.get('publisher') or ''}".lower()):
        if w not in {"the", "and", "for", "with", "all", "english", "offline", "via", "subset", "full", "only", "most", "top", "from", "into"}:
            trigs.add(w)
    for extra in _EXTRA_TRIGGERS.get(eid, []):
        trigs.add(extra.lower())
    return sorted(trigs)[:28]


def _item_safety(e: dict) -> tuple[str, str]:
    eid = e["id"]
    if eid in _SAFETY_RULES:
        return _SAFETY_RULES[eid]
    cat = e["category"]
    if cat in _SAFETY_RULES:
        return _SAFETY_RULES[cat]
    if cat == "ai":
        return ("medium", "AI OUTPUT CAUTION: Local models can hallucinate facts/numbers. Always cite and cross-check authoritative vault items.")
    return ("standard", "Cite snapshot date and entry ID so the user knows the exact age and provenance of offline data.")


def _depth_note(e: dict) -> str:
    eid = e["id"].lower()
    if "mini" in eid:
        return "Depth: INTRO + INFOBOX ONLY (mini). Good for definitions/quick facts; do not promise full long-form sub-sections or images."
    if "nopic" in eid:
        return "Depth: FULL TEXT, NO IMAGES (nopic). Complete articles without embedded diagrams/photos."
    if "maxi" in eid:
        return "Depth: FULL ARTICLES WITH IMAGES/DIAGRAMS (maxi)."
    return f"Format: {e.get('format') or 'archive'}."


def _build_tool_recipes(e: dict, fmt_norm: str, local_rel: str | None) -> tuple[list[dict[str, Any]], str]:
    """Generate concrete executable tool recipes & read-only SQL tailored to this item's data format."""
    eid = e["id"]
    chk = e.get("check") or {}
    recipes: list[dict[str, Any]] = []
    if fmt_norm == "zim":
        prefix = chk.get("prefix") or eid
        recipes.append({
            "tool": "search_kiwix_zims",
            "when": "Full-text search inside this ZIM when kiwix-serve is running",
            "args": {"query": "<topic>", "book": prefix, "limit": 5},
        })
        recipes.append({
            "tool": "get_entry_details",
            "when": "Inspect snapshot age, average update interval, notes & alternate variants",
            "args": {"entry_id": eid},
        })
        recipes.append({
            "tool": "pull_links",
            "when": "Get direct .zim download URL, .sha256, .meta4 Metalink & .torrent",
            "args": {"entry_id": eid},
        })
        sql = (
            f"SELECT id, name, latest_snapshot, latest_date, avg_label, size_bytes, latest_url "
            f"FROM entries WHERE id = '{eid}';"
        )
    elif fmt_norm in ("mwm", "obf", "pmtiles", "osm.pbf"):
        recipes.append({
            "tool": "get_entry_details",
            "when": "Inspect map coverage, snapshot date & companion reader/CLI tools",
            "args": {"entry_id": eid},
        })
        recipes.append({
            "tool": "pull_links",
            "when": "Fetch regional extract URL, mirror directory & checksum",
            "args": {"entry_id": eid},
        })
        if fmt_norm == "pmtiles":
            recipes.append({
                "tool": "cli_hint",
                "when": "Serve or crop a regional basemap offline with go-pmtiles",
                "command": f"pmtiles serve {local_rel or 'maps/'} --port 8082",
            })
        elif fmt_norm == "mwm":
            recipes.append({
                "tool": "cli_hint",
                "when": "Swap region or load into Organic Maps offline",
                "command": "Copy maps/<Region>.mwm into Organic Maps folder (swap check.file in catalog.yaml)",
            })
        sql = (
            f"SELECT e.id, e.latest_snapshot, e.latest_date, l.link_type, l.url "
            f"FROM entries e JOIN entry_links l ON l.entry_id=e.id WHERE e.id='{eid}';"
        )
    elif fmt_norm == "gguf":
        recipes.append({
            "tool": "get_entry_details",
            "when": "Check quantization size, Hugging Face commit, license & LFS SHA-256",
            "args": {"entry_id": eid},
        })
        recipes.append({
            "tool": "cli_hint",
            "when": "Run locally with bundled cross-platform llama.cpp harness",
            "command": f"okv ai start --model {local_rel or 'ai/' + eid + '.gguf'}",
        })
        sql = f"SELECT id, name, size_bytes, license, latest_snapshot FROM entries WHERE category='ai' ORDER BY effective_bytes;"
    elif fmt_norm in ("xml", "json", "archive") and e["category"] in ("reference", "books", "tech", "maps"):
        recipes.append({
            "tool": "get_entry_details",
            "when": "Check raw dump size, cadence & streaming decompression advice (never open multi-GB dumps in a GUI editor)",
            "args": {"entry_id": eid},
        })
        recipes.append({
            "tool": "search_local_docs",
            "when": "Search extracted text/notes inside the local vault",
            "args": {"query": "<topic>"},
        })
        recipes.append({
            "tool": "pull_links",
            "when": "Pull dump download URL & checksums",
            "args": {"entry_id": eid},
        })
        sql = f"SELECT id, format, effective_bytes, latest_snapshot, avg_label FROM entries WHERE id='{eid}';"
    else:
        recipes.append({
            "tool": "get_entry_details",
            "when": "Inspect version, install instructions, OS target & relations",
            "args": {"entry_id": eid},
        })
        recipes.append({
            "tool": "pull_links",
            "when": "Retrieve release download URL & checksum sidecar",
            "args": {"entry_id": eid},
        })
        recipes.append({
            "tool": "search_local_docs",
            "when": "Search matching local docs/READMEs on disk",
            "args": {"query": e["name"].split()[0]},
        })
        sql = f"SELECT id, name, latest_snapshot, avg_label, latest_url FROM entries WHERE id='{eid}';"
    return recipes, sql


def generate_item_skill(
    e: dict,
    profile: dict[str, Any],
    *,
    status_row: dict | None = None,
    metric_row: dict | None = None,
    local_rec: dict | None = None,
    companions: list[dict[str, str]] | None = None,
) -> dict[str, Any]:
    """Generate one custom, model-fitted agent skill for a single catalog entry."""
    eid = e["id"]
    r = status_row or {}
    m = metric_row or {}
    fmt_norm = _norm_format(e.get("format"))
    eb = entry_bytes(e)
    sz_h = human_bytes(e.get("size_bytes") or r.get("size") or eb)
    snap = str(r.get("latest") or e.get("snapshot_seen") or "?")
    avg_lbl = m.get("avg_label") or short_cadence(e.get("cadence"))
    chk = e.get("check") or {}
    if chk.get("type") == "kiwix":
        book_prefix = chk.get("prefix")
    elif fmt_norm == "zim":
        raw_url = str(chk.get("url") or e.get("url") or "")
        zname = Path(raw_url.split("?")[0]).name
        book_prefix = re.sub(r"_\d{4}-\d\d[a-z]?\.zim$", "", zname, flags=re.I) if zname.lower().endswith(".zim") else eid
    else:
        book_prefix = None
    local_rel = local_rec.get("file") if local_rec else None
    installed = bool(local_rec and local_rec.get("exists", False))
    safety_level, safety_note = _item_safety(e)
    triggers = _item_triggers(e)
    recipes, sql_recipe = _build_tool_recipes(e, fmt_norm, local_rel)
    depth = _depth_note(e)
    notes = (e.get("notes") or "").strip()
    comp_list = (companions or [])[:5]
    comp_ids = ", ".join(c["target_id"] for c in comp_list)

    # 3 prompt densities strictly tailored to model tier capacity
    kiwix_hint = f"kiwix book=`{book_prefix}`" if book_prefix else f"fmt={fmt_norm}"
    inst_tag = f"INSTALLED:{local_rel}" if installed else "CATALOG"
    prompt_tiny = (
        f"[SKILL:{eid}] {e['name']} ({sz_h}, {kiwix_hint}, snap {snap}, {inst_tag}). "
        + (f"Use search_kiwix_zims(book='{book_prefix}') or get_entry_details('{eid}'). " if book_prefix else f"Use get_entry_details('{eid}') / pull_links('{eid}'). ")
        + ("VERIFY IN SOURCE." if safety_level == "high" else "")
    ).strip()

    prompt_compact = (
        f"### Skill: {e['name']} (`{eid}`)\n"
        f"- Scope: {e['category']} | {sz_h} | {e.get('format') or fmt_norm} | Snapshot `{snap}` | Avg update: {avg_lbl} | Status: {inst_tag}\n"
        f"- {depth}\n"
        + (f"- Notes: {notes[:180]}\n" if notes else "")
        + (f"- Query inside ZIM: `search_kiwix_zims(query=..., book='{book_prefix}')`\n" if book_prefix else f"- Metadata/Links: `get_entry_details(entry_id='{eid}')`, `pull_links(entry_id='{eid}')`\n")
        + (f"- Safety ({safety_level}): {safety_note[:160]}\n" if safety_level != "standard" else "")
        + (f"- Companion items in kit: {comp_ids}\n" if comp_ids else "")
    ).strip()

    recipe_md = "\n".join(
        f"  - `{rc['tool']}` — {rc['when']}: `{json.dumps(rc.get('args') or rc.get('command'))}`"
        for rc in recipes
    )
    prompt_full = (
        f"### Custom Item Skill: {e['name']} (`item-{eid}`)\n"
        f"- **Entry ID:** `{eid}` | **Category:** {CATEGORY_TITLES.get(e['category'], e['category'])}\n"
        f"- **Publisher:** {e.get('publisher') or 'Unknown'} | **License:** {e.get('license') or 'See catalog'}\n"
        f"- **Size:** {sz_h} | **Snapshot:** `{snap}` ({r.get('date') or m.get('latest_date') or 'date n/a'}) | **Avg update:** {avg_lbl}\n"
        f"- **Local Drive State:** {('Installed at `' + str(local_rel) + '`') if installed else 'Not downloaded yet (query metadata or instruct download via Setup Wizard)'}\n"
        f"- **Content Coverage:** {depth}\n"
        + (f"- **Curator Notes:** {notes}\n" if notes else "")
        + f"- **Database & Tool Recipes:**\n{recipe_md}\n"
        + (f"- **SQLite Read-Only Recipe:** `{sql_recipe}`\n" if profile.get("allow_sql") else "")
        + (f"- **Companions / Variants / Runtimes:** {comp_ids}\n" if comp_ids else "")
        + f"- **Safety Protocol ({safety_level.upper()}):** {safety_note}\n"
    ).strip()

    desc_str = f"Interact with {e['name']} ({sz_h}, {fmt_norm}) fitted for {profile['label']}."
    skill_md = (
        "---\n"
        f"name: item-{eid}\n"
        f"entry_id: {eid}\n"
        f"kind: item\n"
        f"category: {e['category']}\n"
        f"format: {fmt_norm}\n"
        f"model_id: {profile['id']}\n"
        f"model_tier: {profile['tier']}\n"
        f"safety_level: {safety_level}\n"
        f"installed: {'true' if installed else 'false'}\n"
        f"description: {json.dumps(desc_str)}\n"
        f"triggers: {json.dumps(triggers[:16])}\n"
        "---\n\n"
        + prompt_full
        + "\n\n## Compact Prompt (for smaller context budgets)\n\n"
        + prompt_compact
        + "\n\n## Tiny Prompt (for 270M-360M models)\n\n"
        + prompt_tiny
        + "\n"
    )

    return {
        "skill_id": f"item-{eid}",
        "kind": "item",
        "entry_id": eid,
        "name": e["name"],
        "category": e["category"],
        "format": fmt_norm,
        "book_prefix": book_prefix,
        "size_human": sz_h,
        "snapshot": snap,
        "avg_label": avg_lbl,
        "installed": installed,
        "local_path": local_rel,
        "safety_level": safety_level,
        "safety_note": safety_note,
        "model_id": profile["id"],
        "model_tier": profile["tier"],
        "triggers": triggers,
        "tool_recipes": recipes,
        "sql_recipe": sql_recipe,
        "companions": comp_list,
        "prompt_tiny": prompt_tiny,
        "prompt_compact": prompt_compact,
        "prompt_full": prompt_full,
        "active_prompt": (
            prompt_tiny if profile["prompt_style"] == "tiny"
            else (prompt_compact if profile["prompt_style"] == "compact" else prompt_full)
        ),
        "skill_md": skill_md,
    }


def _required_db_skill_ids(scoped_entries: list[dict]) -> list[str]:
    fmts = {_norm_format(e.get("format")) for e in scoped_entries}
    ids = ["db-sqlite-vault", "db-local-documents", "db-export-dossier"]
    if "zim" in fmts:
        ids.append("db-kiwix-zim")
    if fmts & {"mwm", "obf", "pmtiles", "osm.pbf"}:
        ids.append("db-maps-geodata")
    if any(
        _norm_format(e.get("format")) in ("xml", "json", "archive") and e["category"] in ("reference", "books", "tech", "maps")
        for e in scoped_entries
    ):
        ids.append("db-raw-dumps")
    return ids


def generate_database_skills(scoped_entries: list[dict], profile: dict[str, Any]) -> list[dict[str, Any]]:
    """Generate database-specific interaction skills tailored to the model & available formats."""
    req = _required_db_skill_ids(scoped_entries)
    zims = [e for e in scoped_entries if _norm_format(e.get("format")) == "zim"]
    maps = [e for e in scoped_entries if _norm_format(e.get("format")) in ("mwm", "obf", "pmtiles", "osm.pbf")]
    dumps = [
        e for e in scoped_entries
        if _norm_format(e.get("format")) in ("xml", "json", "archive") and e["category"] in ("reference", "books", "tech", "maps")
    ]
    allow_sql = bool(profile.get("allow_sql"))
    skills: list[dict[str, Any]] = []

    def mk(sid: str, name: str, triggers: list[str], tiny: str, compact: str, full: str, recipes: list[dict]) -> dict[str, Any]:
        md = (
            f"---\nname: {sid}\nkind: database\nmodel_id: {profile['id']}\nmodel_tier: {profile['tier']}\n"
            f"triggers: {json.dumps(triggers)}\n---\n\n{full}\n"
        )
        return {
            "skill_id": sid,
            "kind": "database",
            "entry_id": None,
            "name": name,
            "category": "database",
            "format": "database",
            "book_prefix": None,
            "size_human": f"{len(scoped_entries)} scoped",
            "snapshot": "live",
            "avg_label": "local",
            "installed": True,
            "local_path": "vault.db" if sid == "db-sqlite-vault" else None,
            "safety_level": "standard",
            "safety_note": "Strictly read-only database operations.",
            "model_id": profile["id"],
            "model_tier": profile["tier"],
            "triggers": triggers,
            "tool_recipes": recipes,
            "sql_recipe": "SELECT category, COUNT(*) AS n, ROUND(SUM(effective_bytes)/1e9, 2) AS gb FROM entries GROUP BY category ORDER BY n DESC;",
            "companions": [],
            "prompt_tiny": tiny,
            "prompt_compact": compact,
            "prompt_full": full,
            "active_prompt": tiny if profile["prompt_style"] == "tiny" else (compact if profile["prompt_style"] == "compact" else full),
            "skill_md": md,
        }

    if "db-sqlite-vault" in req:
        skills.append(mk(
            "db-sqlite-vault",
            "SQLite FTS5 Vault Database (vault.db)",
            ["database", "sqlite", "fts5", "sql", "search", "catalog", "table", "count", "size", "compare", "cadence", "average", "update", "freshness", "links", "checksum", "total"],
            "[DB:vault.db] Query with search_vault(query), get_entry_details(id), pull_links(query), get_cadence_metrics().",
            "### DB Skill: SQLite FTS5 `vault.db`\n"
            "- Tools: `search_vault` (Porter BM25, supports AND/OR/NOT & quotes), `get_entry_details`, `pull_links`, `get_cadence_metrics`"
            + (", `query_vault_sql` (read-only SELECT over `entries`, `entry_tiers`, `entry_links`, `entry_tags`, `entry_relations`, `snapshot_history`, `local_files`, `agent_skills`)." if allow_sql else "."),
            "### Database Skill: SQLite3 + FTS5 Vault (`vault.db`)\n"
            "- **Tables:** `entries` (`id, name, category, publisher, format_norm, latest_snapshot, latest_date, effective_bytes, cadence_bucket, avg_update_days, update_interval_source, age_days, cycle_pct, next_expected_date, license_family, status, is_downloadable, notes`), "
            "`entry_tiers(entry_id, tier)`, `entry_links(entry_id, link_type, label, url, domain)`, `entry_tags(entry_id, tag)`, "
            "`entry_relations(source_id, target_id, relation_type, weight, reason)`, `snapshot_history(entry_id, version, observed_date, size_bytes)`, "
            "`local_files(entry_id, vault_path, rel_path, version, verify_status, is_stale)`, `local_documents`, `agent_skills`.\n"
            "- **FTS5 Indexes:** `entries_fts` (Porter-stemmed BM25), `documents_fts`, `skills_fts`.\n"
            "- **Direct No-DB Fallback:** When `vault.db` is uninstalled, `search_vault` seamlessly queries `catalog.yaml` in memory.\n"
            + ("- **Read-Only SQL Tool (`query_vault_sql`):** Only `SELECT` / `WITH` queries allowed (SQLite `mode=ro` + authorizer guard). Always add `LIMIT`.\n"
               "  Example: `SELECT id, name, avg_update_days, age_days FROM entries WHERE update_interval_source='observed' ORDER BY avg_update_days ASC LIMIT 10;`"
               if allow_sql else "- **Note:** For this compact model tier, prefer `search_vault` & `get_cadence_metrics` rather than raw SQL."),
            [{"tool": "search_vault", "when": "BM25 keyword/boolean search", "args": {"query": "<terms>", "limit": 6}}],
        ))

    if "db-kiwix-zim" in req:
        book_list = [((e.get("check") or {}).get("prefix") or e["id"]) for e in zims]
        sample_books = ", ".join(f"`{b}`" for b in book_list[:14]) + (f" (+{len(book_list) - 14} more)" if len(book_list) > 14 else "")
        skills.append(mk(
            "db-kiwix-zim",
            f"Kiwix ZIM Full-Text Xapian Server ({len(zims)} ZIMs)",
            ["zim", "kiwix", "article", "wikipedia", "wikimed", "read", "full-text", "xapian", "page", "manual", "how to", "lookup", "definition", "symptom"],
            f"[DB:kiwix-serve] {len(zims)} ZIM books available. Call search_kiwix_zims(query, book?) to read real articles offline.",
            f"### DB Skill: Kiwix ZIM Full-Text Search ({len(zims)} books in scope)\n"
            f"- Use `search_kiwix_zims(query, book?, limit?)` to run Xapian full-text search inside mounted `.zim` files.\n"
            f"- Use `read_kiwix_article(path)` to quote exact sections from a matched article.\n"
            f"- Key books in this kit: {sample_books}",
            f"### Database Skill: Kiwix ZIM Xapian Search (`kiwix-serve`, {len(zims)} books in model scope)\n"
            f"- ZIM files embed compressed HTML + images + a native Xapian full-text index served via `kiwix-serve` (port 8080 by default).\n"
            f"- **Step 1:** Call `search_kiwix_zims(query='<keywords>', book='<optional prefix>', limit=5)`.\n"
            f"- **Step 2:** Call `read_kiwix_article(path='<returned path>')` to extract verified text before quoting medical/survival procedures.\n"
            f"- **If `kiwix-serve` is offline:** Instruct the user to click **Start Kiwix Server** in *Drives & Auto-Sync* (or run `kiwix-serve --library library.xml --port 8080`).\n"
            f"- **Scoped ZIM Prefixes ({len(zims)}):** {sample_books}",
            [{"tool": "search_kiwix_zims", "when": "Full-text search inside downloaded ZIM files", "args": {"query": "<terms>", "limit": 5}}],
        ))

    if "db-local-documents" in req:
        skills.append(mk(
            "db-local-documents",
            "Local Vault Documents Index (documents_fts)",
            ["file", "local", "document", "pdf", "markdown", "txt", "note", "notes", "epub", "my drive", "downloaded", "installed"],
            "[DB:local_docs] Call search_local_docs(query) to search personal notes, READMEs, .md, .txt, .html & .pdf files on the drive.",
            "### DB Skill: Local Vault Documents (`documents_fts`)\n"
            "- Indexes `.md`, `.txt`, `.html`, `.pdf`, `.epub`, `.zim` metadata located on the mounted vault drive.\n"
            "- Call `search_local_docs(query)` whenever the user asks about files already saved on their drive.",
            "### Database Skill: Local Vault Document Text Index (`documents_fts`)\n"
            "- `vault.db` indexes readable `.md`, `.txt`, `.csv`, `.html`, and heuristic `.pdf` text alongside archive filenames.\n"
            "- Call `search_local_docs(query='<terms>', limit=8)` to surface user-added notes, emergency checklists, and downloaded guides.",
            [{"tool": "search_local_docs", "when": "Search files stored inside the vault directory", "args": {"query": "<terms>"}}],
        ))

    if "db-export-dossier" in req:
        skills.append(mk(
            "db-export-dossier",
            "Dossier & Link Exporter (PDF / PNG / SVG / CSV / aria2)",
            ["export", "download", "pdf", "png", "image", "picture", "screenshot", "svg", "csv", "json", "aria2", "report", "dossier", "printable", "print", "save list", "all links", "urls"],
            "[TOOL:export_results] Generate downloadable PDF (clickable links), PNG image, SVG, CSV, JSON, TXT, or aria2c list.",
            "### DB Skill: Export Search Dossiers & Links\n"
            "- When the user asks to export, download, print, or save results as a PDF, PNG image, SVG, CSV, JSON, or aria2 list, call `export_results(query=..., format='pdf'|'png'|'svg'|'csv'|'json'|'txt'|'aria2')`.\n"
            "- For raw URLs/checksums/torrents, call `pull_links(query=..., link_type=...)`.",
            "### Database Skill: Offline Dossier & Link Exporter\n"
            "- Generates valid multi-page PDF 1.4 documents with clickable `/URI` hyperlinks, raster PNG summary sheets, scalable SVG images, CSV spreadsheets, JSON bundles, link manifests, and `aria2c` input files.\n"
            "- Call `export_results(query='<topic>', entry_ids=[...], format='pdf'|'png'|'svg'|'csv'|'json'|'md'|'txt'|'aria2', title='...')`.\n"
            "- Always include the returned clickable download URL in your reply.",
            [{"tool": "export_results", "when": "Build a downloadable PDF/PNG/SVG/CSV/aria2 file", "args": {"query": "<topic>", "format": "pdf"}}],
        ))

    if "db-maps-geodata" in req:
        m_ids = ", ".join(f"`{e['id']}`" for e in maps[:10])
        skills.append(mk(
            "db-maps-geodata",
            f"Offline Maps & Geodata ({len(maps)} sources)",
            ["map", "maps", "gps", "navigation", "directions", "route", "routing", "pmtiles", "mwm", "obf", "pbf", "osm", "geofabrik", "chart", "terrain", "coordinates", "elevation", "geocoder"],
            f"[DB:maps] {len(maps)} map datasets in scope ({m_ids[:80]}). Use Organic Maps (.mwm), OsmAnd (.obf), or pmtiles serve (.pmtiles).",
            f"### DB Skill: Offline Maps & Geodata ({len(maps)} datasets)\n"
            f"- Formats: `.mwm` (Organic Maps), `.obf` (OsmAnd), `.pmtiles` (`pmtiles serve --port 8082`), `.osm.pbf` (Geofabrik/OSM).\n"
            f"- In scope: {m_ids}",
            f"### Database Skill: Offline Maps & Geodata ({len(maps)} datasets in model scope)\n"
            f"- **Phone navigation:** `.mwm` (Organic Maps / CoMaps) and `.obf` (OsmAnd) support offline address search & turn-by-turn routing.\n"
            f"- **Browser basemaps:** `.pmtiles` served from a single file with `pmtiles serve <dir> --port 8082` (Win + Linux binaries bundled).\n"
            f"- **Regional swaps:** Remind users that `organic-maps-region-example` (Sacramento, CA) can be swapped for any region at `https://omaps.webfreak.org/maps/`.\n"
            f"- **Scoped map entries:** {m_ids}",
            [{"tool": "search_vault", "when": "Find offline maps & geodata entries", "args": {"query": "map", "category": "maps"}}],
        ))

    if "db-raw-dumps" in req:
        d_ids = ", ".join(f"`{e['id']}`" for e in dumps[:10])
        skills.append(mk(
            "db-raw-dumps",
            f"Large Raw Archives & Dumps ({len(dumps)} datasets)",
            ["dump", "xml", "bz2", "wikidata", "multistream", "7z", "tsv", "geonames", "gutenberg", "openlibrary", "planet", "stream", "parse", "extract"],
            f"[DB:dumps] {len(dumps)} raw bulk dumps. Always stream with bzcat/7z/ripgrep — never load multi-GB dumps wholly into RAM.",
            f"### DB Skill: Raw Bulk Archives ({len(dumps)} datasets)\n"
            f"- Stream `.bz2`/`.gz`/`.7z` files incrementally (`bzcat`, `zgrep`, `7z x -so`, `rg`); use Wikipedia multistream index for O(1) article seek.\n"
            f"- In scope: {d_ids}",
            f"### Database Skill: Streaming Raw Knowledge Dumps ({len(dumps)} datasets)\n"
            f"- Multi-gigabyte dumps (Wikipedia `xml.bz2`, Wikidata `json.bz2`, Stack Exchange `.7z`, GeoNames TSV, Open Library) must be queried via streaming pipelines or converted to indexed tables.\n"
            f"- Provide cross-platform Python (`bz2.open`, `gzip.open`, `csv.DictReader`) or CLI (`rg`, `jq`, `7z`) snippets.\n"
            f"- **Scoped dumps:** {d_ids}",
            [{"tool": "get_entry_details", "when": "Check raw dump size, URL & checksum", "args": {"entry_id": dumps[0]["id"]}}],
        ))

    return skills


def generate_domain_skills(scoped_entries: list[dict], profile: dict[str, Any]) -> list[dict[str, Any]]:
    """Generate category-level orchestration skills citing ONLY items available to this model."""
    by_cat: dict[str, list[dict]] = {}
    for e in scoped_entries:
        by_cat.setdefault(e["category"], []).append(e)

    skills: list[dict[str, Any]] = []
    for cat, items in by_cat.items():
        title = CATEGORY_TITLES.get(cat, cat)
        prio = _DOMAIN_PRIORITY.get(cat, [])
        items_sorted = sorted(
            items,
            key=lambda x: (prio.index(x["id"]) if x["id"] in prio else 999, -(entry_bytes(x) or 0)),
        )
        top_ids = [x["id"] for x in items_sorted[:10]]
        top_str = ", ".join(f"`{i}`" for i in top_ids) + (f" (+{len(items) - 10} more)" if len(items) > 10 else "")
        safety_level, safety_note = _SAFETY_RULES.get(cat, ("standard", "Cite exact item IDs and snapshot dates."))
        total_b = sum(entry_bytes(x) or 0 for x in items)

        triggers = sorted({
            cat,
            *[w for w in re.findall(r"[a-z]{3,}", title.lower()) if w not in {"and", "you", "need", "offline"}],
            *({
                "medical": ["health", "first aid", "doctor", "hospital", "injury", "illness", "symptom", "drug", "medication", "wound", "trauma", "cpr"],
                "survival": ["emergency", "disaster", "prep", "water", "food", "canning", "knot", "repair", "shelter", "outage", "blackout", "camping"],
                "reference": ["wikipedia", "encyclopedia", "fact", "travel", "history", "wiki", "who", "what"],
                "maps": ["gps", "navigate", "route", "road", "chart", "atlas", "geography", "region"],
                "language": ["dictionary", "define", "translate", "grammar", "word", "meaning"],
                "tech": ["code", "programming", "linux", "python", "server", "network", "stackoverflow", "debug", "sysadmin"],
                "education": ["textbook", "course", "math", "physics", "chemistry", "biology", "khan", "study", "learn"],
                "books": ["ebook", "novel", "literature", "gutenberg", "epub", "read", "library"],
                "science": ["astronomy", "chemistry", "biology", "physics", "journal", "research", "paper"],
                "software": ["install", "windows", "linux", "android", "apk", "binary", "runtime", "kiwix", "llama"],
                "ai": ["llm", "model", "gguf", "ollama", "chat", "prompt", "quantization", "inference"],
            }.get(cat, [])),
        })

        tiny = f"[DOMAIN:{cat}] {len(items)} items ({human_bytes(total_b)}): {', '.join(top_ids[:5])}." + (f" {safety_note[:75]}" if safety_level == "high" else "")
        compact = (
            f"### Domain Skill: {title} (`domain-{cat}` · {len(items)} items, {human_bytes(total_b)})\n"
            f"- Priority order for this model: {top_str}\n"
            f"- Safety: {safety_note}"
        )
        full = (
            f"### Domain Orchestration Skill: {title} (`domain-{cat}`)\n"
            f"- **Model Scope:** {profile['label']} has **{len(items)}** `{cat}` source(s) totalling **{human_bytes(total_b)}**.\n"
            f"- **Recommended Lookup Order:** {top_str}\n"
            f"- **Workflow:** First search mounted ZIMs (`search_kiwix_zims`) if a `.zim` exists in this domain, otherwise pull exact catalog metadata (`search_vault` with `category='{cat}'`) and local documents (`search_local_docs`). Offer `export_results` if the user wants a printable checklist/PDF.\n"
            f"- **Safety Protocol ({safety_level.upper()}):** {safety_note}"
        )
        md = (
            f"---\nname: domain-{cat}\nkind: domain\ncategory: {cat}\nmodel_id: {profile['id']}\n"
            f"model_tier: {profile['tier']}\nitem_count: {len(items)}\nsafety_level: {safety_level}\n"
            f"triggers: {json.dumps(triggers)}\n---\n\n{full}\n"
        )
        skills.append({
            "skill_id": f"domain-{cat}",
            "kind": "domain",
            "entry_id": None,
            "name": f"{title} Domain Guide ({len(items)} items)",
            "category": cat,
            "format": "domain",
            "book_prefix": None,
            "size_human": human_bytes(total_b),
            "snapshot": f"{len(items)} items",
            "avg_label": "domain",
            "installed": True,
            "local_path": None,
            "safety_level": safety_level,
            "safety_note": safety_note,
            "model_id": profile["id"],
            "model_tier": profile["tier"],
            "triggers": triggers,
            "tool_recipes": [{"tool": "search_vault", "when": f"Browse all {cat} sources", "args": {"query": "", "category": cat}}],
            "sql_recipe": f"SELECT id, name, latest_snapshot, avg_label, effective_bytes FROM entries WHERE category='{cat}' ORDER BY effective_bytes DESC;",
            "companions": [{"target_id": i, "relation_type": "member"} for i in top_ids],
            "prompt_tiny": tiny,
            "prompt_compact": compact,
            "prompt_full": full,
            "active_prompt": tiny if profile["prompt_style"] == "tiny" else (compact if profile["prompt_style"] == "compact" else full),
            "skill_md": md,
        })
    return skills


def build_skill_pack(
    entries: list[dict],
    *,
    model_ref: str | None = None,
    kit: int | None = None,
    vault_dir: Path | None = None,
    entry_ids: list[str] | None = None,
    status_rows: list[dict] | None = None,
    metrics: dict[str, Any] | None = None,
    size_bytes: int | None = None,
) -> dict[str, Any]:
    """Generate the complete custom skill pack (item + domain + database) for a specific model & data scope."""
    profile = resolve_model_profile(model_ref, size_bytes=size_bytes)
    scoped = scope_entries_for_model(entries, profile, kit=kit, vault_dir=vault_dir, entry_ids=entry_ids)
    scoped_ids = {e["id"] for e in scoped}

    row_map = {r["id"]: r for r in (status_rows or [])}
    metric_map = (metrics or {}).get("entries", {})
    local_state = load_state(vault_dir) if (vault_dir and vault_dir.exists()) else {}

    # Compute companion graph restricted to items present in this model's scope
    all_rels = compute_relations(entries)
    comp_map: dict[str, list[dict[str, str]]] = {}
    name_map = {e["id"]: e["name"] for e in entries}
    for src, dst, rtype, _w, reason in all_rels:
        if src in scoped_ids and dst in scoped_ids:
            comp_map.setdefault(src, []).append({
                "target_id": dst,
                "target_name": name_map.get(dst, dst),
                "relation_type": rtype,
                "reason": reason,
            })

    item_skills: list[dict[str, Any]] = []
    for e in scoped:
        eid = e["id"]
        lrec = None
        if eid in local_state:
            raw_l = local_state[eid]
            fp = (vault_dir / str(raw_l.get("file") or "")) if vault_dir else None
            lrec = {**raw_l, "exists": bool(fp and fp.exists())}
        item_skills.append(
            generate_item_skill(
                e,
                profile,
                status_row=row_map.get(eid),
                metric_row=metric_map.get(eid),
                local_rec=lrec,
                companions=comp_map.get(eid),
            )
        )

    db_skills = generate_database_skills(scoped, profile)
    domain_skills = generate_domain_skills(scoped, profile)
    all_skills = db_skills + domain_skills + item_skills

    # Build a ready-to-use base system prompt strictly scaled to the model
    base_system_prompt = compile_base_system_prompt(profile, scoped, db_skills, domain_skills)

    return {
        "schema_version": 1,
        "okv_version": __version__,
        "generated_at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
        "model_profile": profile,
        "scope": {
            "kit": kit if kit is not None else profile.get("default_kit"),
            "vault_dir": str(vault_dir) if vault_dir else None,
            "item_count": len(scoped),
            "installed_count": sum(1 for s in item_skills if s["installed"]),
            "total_bytes": sum(int(entry_bytes(e) or 0) for e in scoped),
            "total_human": human_bytes(sum(int(entry_bytes(e) or 0) for e in scoped)),
        },
        "counts": {
            "total": len(all_skills),
            "item": len(item_skills),
            "domain": len(domain_skills),
            "database": len(db_skills),
        },
        "base_system_prompt": base_system_prompt,
        "skills": all_skills,
    }


def compile_base_system_prompt(
    profile: dict[str, Any],
    scoped: list[dict],
    db_skills: list[dict],
    domain_skills: list[dict],
) -> str:
    """Compile a concise base system prompt fitted to the model's exact tier & tool protocol."""
    tier = profile["tier"]
    proto = profile["tool_protocol"]
    kit_lbl = kit_name(profile["default_kit"]) if profile.get("default_kit") else "Full Catalog"
    if tier == "tiny":
        return (
            f"You are the Offline Knowledge Vault assistant ({profile['label']}, {len(scoped)} sources in {kit_lbl}). "
            "Answer briefly using ONLY the provided vault skills and pre-fetched database facts. "
            "Always cite [entry-id]. For medical, water, food-canning, or emergency topics, tell the user to verify inside the bundled ZIM manual. "
            "Optional tool call syntax: [[TOOL:search_vault|query=terms]] or [[TOOL:export_results|query=terms|format=pdf]]."
        )
    if proto == "json_block":
        return (
            f"You are the Offline Knowledge Vault Agent running on {profile['label']} with {len(scoped)} provisioned offline sources ({kit_lbl}). "
            "Ground every answer in real database results and cite exact [entry-id] tags and snapshot dates. "
            "You have custom skills for every item on this drive. To call a tool, output:\n"
            "```tool\n{\"name\": \"search_vault\", \"arguments\": {\"query\": \"...\"}}\n```\n"
            "Available tools: search_vault, get_entry_details, pull_links, search_local_docs, search_kiwix_zims, read_kiwix_article, get_cadence_metrics, export_results.\n"
            "SAFETY: For medical, poison, trauma, water purification, pressure canning, or navigation questions, always remind the user to verify inside the bundled authoritative source."
        )
    domains_line = ", ".join(f"{d['category']} ({len(d['companions'])}+)" for d in domain_skills[:11])
    dbs_line = ", ".join(d["skill_id"] for d in db_skills)
    return (
        f"You are the Offline Knowledge Vault Agent running locally on **{profile['label']}** "
        f"(tier: `{tier}`, context: {profile['context_tokens']} tok, tool hops: up to {profile['max_tool_hops']}).\n"
        f"You are provisioned with **{len(scoped)} custom item skills** across domains: {domains_line}.\n"
        f"Active database interfaces: {dbs_line}.\n\n"
        "Operating Rules:\n"
        "1. Always prefer live tool calls (`search_vault`, `get_entry_details`, `pull_links`, `search_local_docs`, "
        "`search_kiwix_zims`, `read_kiwix_article`, `get_cadence_metrics`, `query_vault_sql`, `export_results`) over guessing from memory.\n"
        "2. Cite exact `[entry-id]`, snapshot version/date, and size whenever referencing a source.\n"
        "3. When the user asks for links, checksums, torrents, or a downloadable PDF/PNG/SVG/CSV/aria2 report, invoke `pull_links` or `export_results` directly.\n"
        "4. Never fabricate observed update intervals — report `observed` vs `stated (est)` vs `frozen` accurately.\n"
        "5. SAFETY: For medical, drug dosage, trauma, water disinfection, pressure canning (botulism), electrical repair, marine/aviation navigation, or emergency queries, ALWAYS highlight the verification notice from the activated item skill."
    )


def route_skills(
    pack: dict[str, Any],
    prompt: str,
    *,
    pinned_skill_ids: list[str] | None = None,
) -> dict[str, Any]:
    """Select the highest-relevance skills for `prompt` strictly fitting `profile.skill_budget_chars`."""
    profile = pack["model_profile"]
    budget = int(profile["skill_budget_chars"])
    skills = pack["skills"]
    pinned_set = set(pinned_skill_ids or [])

    p_low = prompt.lower().strip()
    stop = {
        "the", "and", "for", "with", "how", "what", "where", "when", "why", "can", "you",
        "about", "from", "that", "this", "have", "does", "into", "your", "please", "tell",
        "need", "best", "which", "are", "is", "to", "in", "of", "a", "an", "me", "give",
        "do", "my", "it", "on", "at", "by", "or", "as", "if", "so", "up", "be", "we",
        "check", "time", "get", "use", "using", "also", "any", "all", "some", "make",
    }
    words = [w for w in re.findall(r"[a-z0-9._-]{2,}", p_low) if w not in stop]
    word_set = set(words)

    scored: list[tuple[float, list[str], dict[str, Any]]] = []
    for sk in skills:
        sid = sk["skill_id"]
        score = 0.0
        reasons: list[str] = []
        if sid in pinned_set or (sk.get("entry_id") and sk["entry_id"] in pinned_set):
            score += 200.0
            reasons.append("pinned")
        eid = (sk.get("entry_id") or "").lower()
        if eid and eid in p_low:
            score += 40.0
            reasons.append(f"exact id:{eid}")
        bp = (sk.get("book_prefix") or "").lower()
        if bp and bp in p_low:
            score += 32.0
            reasons.append("exact zim prefix")

        name_tokens = set(re.findall(r"[a-z0-9]+", sk["name"].lower()))
        trig_hits = []
        for tr in sk.get("triggers", []):
            if " " in tr:
                if tr in p_low:
                    score += 11.0
                    trig_hits.append(tr)
            elif tr in word_set:
                score += 6.5 if sk["kind"] == "item" else 5.0
                trig_hits.append(tr)
            elif len(tr) >= 5 and any(w.startswith(tr[:5]) or tr.startswith(w) for w in word_set if len(w) >= 5):
                score += 2.5
                trig_hits.append(tr)
        if trig_hits:
            reasons.append("triggers:" + ",".join(dict.fromkeys(trig_hits))[:40])

        for w in word_set:
            if len(w) >= 3 and w in name_tokens:
                score += 4.5

        if sk.get("installed") and sk["kind"] == "item" and score > 0:
            score += 3.0
            reasons.append("installed on drive")

        # Always keep baseline db-sqlite-vault slightly eligible so agent knows DB schema
        if sid == "db-sqlite-vault" and score == 0:
            score = 1.0
            reasons.append("core database skill")

        if score > 0:
            scored.append((score, reasons, sk))

    scored.sort(key=lambda x: (-x[0], 0 if x[2]["kind"] == "item" else (1 if x[2]["kind"] == "domain" else 2), x[2]["skill_id"]))

    max_items = int(profile["max_item_skills"])
    max_domains = int(profile["max_domain_skills"])
    max_dbs = int(profile["max_db_skills"])

    chosen: list[dict[str, Any]] = []
    counts = {"item": 0, "domain": 0, "database": 0}
    used_chars = 0
    blocks: list[str] = []
    safety_warnings: list[str] = []

    def try_add(score: float, reasons: list[str], sk: dict[str, Any], force_tiny: bool = False) -> bool:
        nonlocal used_chars
        k = sk["kind"]
        is_pinned = sk["skill_id"] in pinned_set or (sk.get("entry_id") in pinned_set)
        if not is_pinned:
            if k == "item" and counts["item"] >= max_items:
                return False
            if k == "domain" and counts["domain"] >= max_domains:
                return False
            if k == "database" and counts["database"] >= max_dbs:
                return False
        text = sk["prompt_tiny"] if force_tiny else sk["active_prompt"]
        if used_chars + len(text) + 2 > budget:
            # Step down prompt density gracefully to stay strictly within budget!
            for fallback_txt in (sk["prompt_compact"], sk["prompt_tiny"]):
                if len(fallback_txt) < len(text) and used_chars + len(fallback_txt) + 2 <= budget:
                    text = fallback_txt
                    break
            else:
                if not chosen:
                    text = text[: max(120, budget - 4)]
                else:
                    return False
        used_chars += len(text) + 2
        counts[k] += 1
        blocks.append(text)
        chosen.append({
            "skill_id": sk["skill_id"],
            "kind": k,
            "entry_id": sk.get("entry_id"),
            "name": sk["name"],
            "category": sk["category"],
            "format": sk["format"],
            "book_prefix": sk.get("book_prefix"),
            "score": round(score, 1),
            "reasons": reasons,
            "safety_level": sk["safety_level"],
            "installed": sk["installed"],
            "chars_used": len(text),
            "prompt_excerpt": text[:280],
        })
        if sk["safety_level"] == "high" and sk["safety_note"] not in safety_warnings:
            safety_warnings.append(sk["safety_note"])
        return True

    # Ensure matched DB / export / domain / item skills all get balanced slots
    for sc, rsn, sk in scored:
        if sk["kind"] == "database" and sc >= 5.0:
            try_add(sc, rsn, sk)
    for sc, rsn, sk in scored:
        if sk["kind"] == "item":
            try_add(sc, rsn, sk)
    for sc, rsn, sk in scored:
        if sk["kind"] == "domain":
            try_add(sc, rsn, sk)
    for sc, rsn, sk in scored:
        if sk["kind"] == "database" and not any(c["skill_id"] == sk["skill_id"] for c in chosen):
            try_add(sc, rsn, sk)

    # Detect deterministic recommended tool calls for tiny models / retrieval fallback
    pre_tools: list[dict[str, Any]] = []
    search_terms = " ".join(w for w in words if w not in {"export", "download", "pdf", "png", "svg", "csv", "json", "aria2", "image", "links", "urls", "show", "list", "find", "search", "average", "cadence", "update", "freshness"})[:80]
    item_hits = [c for c in chosen if c["kind"] == "item"]

    if any(k in p_low for k in ("export", "generate a pdf", "make a pdf", "download pdf", "download png", "save as pdf", "save as png", "printable", "create pdf", "create png", "aria2")):
        fmt = "png" if any(x in p_low for x in ("png", "image", "picture")) else (
            "svg" if "svg" in p_low else (
                "csv" if "csv" in p_low else (
                    "json" if "json" in p_low else (
                        "aria2" if "aria2" in p_low else "pdf"
                    )
                )
            )
        )
        if item_hits and len(item_hits) >= 1 and not search_terms:
            pre_tools.append({"name": "export_results", "arguments": {"entry_ids": [c["entry_id"] for c in item_hits], "format": fmt}})
        else:
            pre_tools.append({"name": "export_results", "arguments": {"query": search_terms or " ".join(words[:3]), "format": fmt}})

    if any(k in p_low for k in ("link", "url", "checksum", "sha256", "md5", "metalink", "meta4", "torrent")):
        if item_hits:
            pre_tools.append({"name": "pull_links", "arguments": {"entry_id": item_hits[0]["entry_id"]}})
        else:
            pre_tools.append({"name": "pull_links", "arguments": {"query": search_terms}})

    if any(k in p_low for k in ("average", "cadence", "how often", "freshness", "stale", "update time", "velocity", "next expected")):
        if item_hits and item_hits[0]["score"] >= 20:
            pre_tools.append({"name": "get_cadence_metrics", "arguments": {"entry_id": item_hits[0]["entry_id"]}})
        else:
            dom = next((c["category"] for c in chosen if c["kind"] == "domain"), None)
            pre_tools.append({"name": "get_cadence_metrics", "arguments": {"category": dom} if dom else {}})

    if any(k in p_low for k in ("my file", "my drive", "local doc", "local file", "note", "notes", "on disk", "boil")):
        pre_tools.append({"name": "search_local_docs", "arguments": {"query": search_terms or " ".join(words[:4]), "limit": 5}})

    if any(k in p_low for k in (
        "hesperian", "where there is no doctor", "who eml", "essential medicine", "village health",
        "midwife", "austere", "bleeding", "dehydration", "openstax", "textbook",
    )):
        src_hint = "openstax" if ("openstax" in p_low or "textbook" in p_low) else (
            "medical" if any(k in p_low for k in ("hesperian", "doctor", "who", "eml", "medicine", "health", "midwife", "bleeding", "dehydration")) else "all"
        )
        pre_tools.append({"name": "search_resilience_guides", "arguments": {"query": search_terms or " ".join(words[:5]), "source": src_hint, "limit": 6}})

    if any(k in p_low for k in ("audiobook", "librivox", "classical music", "symphony", "78rpm", "fsi language", "birdsong", "old time radio", "apollo audio", "listen")):
        pre_tools.append({"name": "search_audio_library", "arguments": {"query": search_terms or " ".join(words[:5]), "limit": 8}})

    if any(k in p_low for k in ("pubmed", "pmc", "arxiv", "mit ocw", "opencourseware", "usgs topo", "copernicus dem", "elevation tile", "pypi wheel", "offline pip")):
        pre_tools.append({"name": "search_bulk_knowledge", "arguments": {"query": search_terms or " ".join(words[:5]), "limit": 8}})

    # Always run vault search (and Kiwix search if a ZIM skill matched)
    if search_terms:
        pre_tools.append({"name": "search_vault", "arguments": {"query": " OR ".join(search_terms.split()[:6]), "limit": int(profile["rag_top_k"])}})
    elif item_hits:
        pre_tools.append({"name": "get_entry_details", "arguments": {"entry_id": item_hits[0]["entry_id"]}})

    zim_skill = next((c for c in item_hits if c.get("book_prefix")), None)
    if zim_skill and search_terms:
        pre_tools.append({"name": "search_kiwix_zims", "arguments": {"query": search_terms, "book": zim_skill["book_prefix"], "limit": 4}})

    compiled_block = "\n\n".join(blocks)
    return {
        "model_id": profile["id"],
        "model_tier": profile["tier"],
        "prompt": prompt,
        "budget_chars": budget,
        "used_chars": len(compiled_block),
        "budget_pct": round((len(compiled_block) / max(1, budget)) * 100.0, 1),
        "estimated_tokens": len(compiled_block) // 4,
        "activated_skills": chosen,
        "safety_warnings": safety_warnings,
        "compiled_skills_prompt": compiled_block,
        "recommended_tools": pre_tools,
    }


def materialize_skill_pack(pack: dict[str, Any], out_dir: Path) -> dict[str, Any]:
    """Write portable `SKILL.md` files, `SYSTEM_PROMPT.md`, and `MANIFEST.json` to `out_dir`."""
    out_dir = Path(out_dir)
    items_dir = out_dir / "items"
    domains_dir = out_dir / "domains"
    dbs_dir = out_dir / "databases"
    for d in (items_dir, domains_dir, dbs_dir):
        d.mkdir(parents=True, exist_ok=True)

    written = 0
    manifest_skills = []
    for sk in pack["skills"]:
        if sk["kind"] == "item":
            target = items_dir / str(sk["entry_id"]) / "SKILL.md"
            target.parent.mkdir(parents=True, exist_ok=True)
        elif sk["kind"] == "domain":
            target = domains_dir / f"{sk['skill_id']}.md"
        else:
            target = dbs_dir / f"{sk['skill_id']}.md"
        target.write_text(sk["skill_md"], encoding="utf-8")
        written += 1
        manifest_skills.append({
            "skill_id": sk["skill_id"],
            "kind": sk["kind"],
            "entry_id": sk.get("entry_id"),
            "name": sk["name"],
            "category": sk["category"],
            "format": sk["format"],
            "safety_level": sk["safety_level"],
            "installed": sk["installed"],
            "path": target.relative_to(out_dir).as_posix(),
            "triggers": sk["triggers"][:12],
        })

    (out_dir / "SYSTEM_PROMPT.md").write_text(pack["base_system_prompt"] + "\n", encoding="utf-8")
    manifest = {
        "schema_version": pack["schema_version"],
        "okv_version": pack["okv_version"],
        "generated_at": pack["generated_at"],
        "model_profile": pack["model_profile"],
        "scope": pack["scope"],
        "counts": pack["counts"],
        "system_prompt_file": "SYSTEM_PROMPT.md",
        "skills": manifest_skills,
    }
    mf_path = out_dir / "MANIFEST.json"
    tmp = mf_path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, mf_path)

    return {
        "out_dir": str(out_dir),
        "model_id": pack["model_profile"]["id"],
        "model_tier": pack["model_profile"]["tier"],
        "files_written": written + 2,
        "counts": pack["counts"],
        "manifest_path": str(mf_path),
    }


def detect_models_in_selection(entry_ids: list[str]) -> list[str]:
    """Return catalog AI model IDs present in a user's selected drive item list."""
    return [eid for eid in entry_ids if eid in MODEL_PROFILES and eid != "all-catalog"]
