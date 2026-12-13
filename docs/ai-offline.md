# Offline AI Models & Cross-Platform Harness (Windows, macOS & Linux)

Every Offline Knowledge Vault storage kit now includes a **direct-downloadable GGUF AI model** plus **auto-updating `llama.cpp` binaries** for **Windows x64**, **macOS (Apple Silicon Metal & Intel x64)**, and **Linux x64** — zero cloud dependency, zero account, zero Ollama installation required (though Ollama is also supported automatically if installed).

> **Important Safety Reminder:** Local language models (especially ultra-compact 270M–4B models) can hallucinate dosages, procedures, and facts. Use the AI assistant to **search, summarize, brainstorm, and locate sources** — always verify medical, trauma, poison, legal, and emergency actions directly in your bundled ZIM encyclopedias and field manuals.

## Included Direct-Download GGUF Models (Verified 2026-12-08)

All entries below use the live `huggingface` catalog resolver, which automatically tracks repository commits, exact byte sizes, and **Git LFS SHA-256 checksums**:

| Catalog ID | Model (Quant) | Exact Size | License | Default Kits | Min RAM (CPU) |
|---|---|---:|---|---|---|
| `llm-gemma3-270m-gguf` | Gemma 3 270M IT (`Q4_K_M`) | **253.1 MB** | Gemma Terms | `2 GB` | ~1 GB |
| `llm-smollm2-360m-gguf` | SmolLM2 360M Instruct (`Q4_K_M`) | **270.6 MB** | Apache-2.0 | Optional 2 GB swap | ~1 GB |
| `llm-qwen35-0.8b-gguf` | Qwen 3.5 0.8B (`Q4_K_M`) | **532.5 MB** | Apache-2.0 | Optional 4–16 GB swap | ~1.5 GB |
| `llm-qwen35-2b-gguf` | Qwen 3.5 2B (`Q4_K_M`) | **1.28 GB** | Apache-2.0 | `64 GB`, `1 TB`, `4 TB` | ~3 GB |
| `llm-qwen35-4b-gguf` | Qwen 3.5 4B (`Q4_K_M`) | **2.74 GB** | Apache-2.0 | `256 GB`, `1 TB`, `4 TB` | ~5 GB |
| `llm-gemma4-e2b-gguf` | Gemma 4 E2B IT (`Q4_K_M`) | **3.11 GB** | Apache-2.0 | `256 GB`, `1 TB`, `4 TB` | ~6 GB |
| `llm-gemma4-e4b-gguf` | Gemma 4 E4B IT (`Q4_K_M`) | **4.98 GB** | Apache-2.0 | Optional / custom | ~8 GB |
| `llm-qwen35-9b-gguf` | Qwen 3.5 9B (`Q4_K_M`) | **5.68 GB** | Apache-2.0 | Optional / custom | ~10 GB |
| `llm-gemma4-12b-gguf` | Gemma 4 12B IT (`Q4_K_M`) | **7.12 GB** | Apache-2.0 | Optional / custom | ~12 GB |
| `llm-gpt-oss-20b-gguf` | gpt-oss 20B MoE (`Q4_K_M`) | **11.62 GB** | Apache-2.0 | Optional / custom | ~16 GB |
| `llm-qwen35-27b-gguf` | Qwen 3.5 27B (`Q4_K_M`) | **16.74 GB** | Apache-2.0 | Optional / custom | ~24 GB |
| `llm-gemma4-26b-a4b-gguf` | Gemma 4 26B-A4B MoE (`UD-Q4_K_M`) | **16.95 GB** | Apache-2.0 | Optional / custom | ~24 GB |

Larger Ollama models (`llama3.1:8b`, `qwen3:8b`, `gemma3:12b`, `phi4:14b`, `gpt-oss:20b`) remain in `catalog.yaml` for workstations with 16–32 GB+ RAM or GPUs.

## Auto-Updating Inference Runtimes (`ggml-org/llama.cpp`)

| Catalog ID | Platform | Archive Size | Resolver |
|---|---|---:|---|
| `llama-cpp-windows` | Windows x86_64 CPU | ~25.6 MB | `github_release_asset` (`^llama-b\d+-bin-win-cpu-x64\.zip$`) |
| `llama-cpp-macos-arm64` | macOS Apple Silicon (Metal GPU) | ~17.2 MB | `github_release_asset` (`^llama-b\d+-bin-macos-arm64\.tar\.gz$`) |
| `llama-cpp-macos-x64` | macOS Intel x86_64 CPU | ~12.8 MB | `github_release_asset` (`^llama-b\d+-bin-macos-x64\.tar\.gz$`) |
| `llama-cpp-linux` | Linux x86_64 CPU | ~23.8 MB | `github_release_asset` (`^llama-b\d+-bin-ubuntu-x64\.tar\.gz$`) |

Because CI runs `okv sync-catalog` daily, these entries automatically advance to the newest `llama.cpp` release tag and asset URL. When downloaded via the Setup Wizard or `okv download`, they are **automatically extracted** to:
- `<vault>/runtime/windows/llama.cpp/`
- `<vault>/runtime/macos/llama.cpp-arm64/` and `<vault>/runtime/macos/llama.cpp-x64/`
- `<vault>/runtime/linux/llama.cpp/`

## Custom Per-Model Agent Skills & Database Tools

Every AI model provisioned with the vault gets **tailored custom skills** for **every single item in its scope** (1-to-1 coverage for its storage kit or the exact items selected on your USB/SSD drive), scaled to that model's parameter size, context window, and tool-calling capability:

| Model Profile | Tier | Context | Skill Budget | Tool Protocol | Read-Only SQL | Default Kit Items → Total Skills |
|---|---|---:|---:|---|---|---|
| `llm-gemma3-270m-gguf` | `tiny` | 4,096 tok | 1,800 chars | `preroute_tag` (`[[TOOL:...]]`) | No (compact) | 22 items + domain + DB skills |
| `llm-smollm2-360m-gguf` | `tiny` | 4,096 tok | 2,000 chars | `preroute_tag` | No (compact) | 23 items + domain + DB skills |
| `llm-qwen35-0.8b-gguf` | `small` | 8,192 tok | 3,400 chars | `json_block` (```` ```tool ````) | No | 70 items + domain + DB skills |
| `llm-qwen35-2b-gguf` | `medium` | 8,192 tok | 5,400 chars | `openai_tools` (3 hops) | Yes | 69 items + domain + DB skills |
| `llm-qwen35-4b-gguf` | `capable` | 16,384 tok | 8,800 chars | `openai_tools` (4 hops) | Yes | 98 items + domain + DB skills |
| `llm-gemma4-e2b-gguf` | `capable` | 16,384 tok | 9,200 chars | `openai_tools` (4 hops) | Yes | 98 items + domain + DB skills |
| `llm-qwen3-8b` / `llama31-8b` / `mistral-7b` | `flagship` | 16k–32k tok | 12k–14k chars | `openai_tools` (5 hops) | Yes | 116 items + domain + DB skills |
| `llm-gemma3-12b` / `phi4-14b` / `gpt-oss-20b` | `flagship` | 16k–32k tok | 14.5k–18k chars | `openai_tools` (5 hops) | Yes | 136 items + domain + DB skills |

Custom user `.gguf` or Ollama models are automatically profiled from filename parameter tags or file size.

### Three Skill Layers (Indexed in `vault.db` + Exported as `SKILL.md`)
1. **Item Skills (`item-<entry-id>/SKILL.md`):** One per provisioned source with exact Kiwix `.zim` book prefix, content depth (`maxi` images vs `nopic` vs `mini` intro-only), format-specific recipes (`.zim`, `.mwm`, `.pmtiles`, `.osm.pbf`, `.gguf`, raw `.xml.bz2`/`.json.bz2` streaming), companion relations, triggers, 3 prompt densities (`prompt_tiny`, `prompt_compact`, `prompt_full`), and high-consequence safety protocols (medical dosing, water boiling, USDA pressure-canning botulism, electrical repair, marine/VFR charts).
2. **Database Interaction Skills (`databases/*.md`):** `db-sqlite-vault`, `db-kiwix-zim`, `db-local-documents`, `db-export-dossier`, `db-maps-geodata`, and `db-raw-dumps` (only emitted when matching formats exist on that drive).
3. **Domain Orchestration Skills (`domains/*.md`):** Category lookup priority order scoped strictly to items that model actually has.

When you stage or download a portable drive, OKV automatically writes `ai/skills/<model-id>/` (`MANIFEST.json`, `SYSTEM_PROMPT.md`, `databases/`, `domains/`, `items/<id>/SKILL.md`) AND indexes every skill into `agent_skills` + `skills_fts` inside `vault.db`.

### 9 Executable Local Agent Tools
- `search_vault` — SQLite FTS5 BM25 (or direct catalog fallback)
- `get_entry_details` — full metadata, links, snapshot history, relations & local disk status
- `pull_links` — verified URLs, SHA-256/MD5 checksums, `.meta4` Metalinks & `.torrent` links
- `search_local_docs` — full-text search inside local `.md`, `.txt`, `.html`, `.pdf` & archives (`documents_fts`)
- `search_kiwix_zims` — Xapian full-text search across mounted `.zim` books via local `kiwix-serve`
- `read_kiwix_article` — extracts clean text excerpt from a matched Kiwix article
- `get_cadence_metrics` — observed vs stated average update interval, age & next expected release date
- `query_vault_sql` — strictly read-only `SELECT` / `WITH` queries against `vault.db` (enforced via SQLite `mode=ro` URI + `set_authorizer` callback)
- `export_results` — generates downloadable PDF (clickable links), PNG image, SVG, CSV, JSON, Markdown, TXT, or `aria2c` dossiers directly inside chat

### Inspecting & Building Skills from CLI
```bash
okv skills profiles                                          # view all 14 profiles, budgets & protocols
okv skills list --model llm-gemma3-270m-gguf                 # list all 2 GB kit skills
okv skills show zimgit-water --model llm-gemma3-270m-gguf    # print generated SKILL.md
okv skills match "boil water and bandage wound" --model llm-gemma3-270m-gguf
okv skills build --model llm-gemma3-270m-gguf                # write ai/skills/ pack to disk
okv skills build --all-models                                # materialize packs for all 13 models
okv ai chat --profile llm-qwen35-2b-gguf --show-trace -p "Export a PDF of medical sources"
```

## Running the Offline AI Harness

### Inside the Web App (Recommended — Includes Vault RAG Citations)
1. Start the app (`OKV-START-WINDOWS.cmd`, `./okv-start-linux.sh`, or `okv serve`).
2. Open the **Offline AI** tab.
3. Choose a detected `.gguf` model (or any local Ollama model) and click **Start llama-server**.
4. Keep **Ground answers in vault database** checked so every question retrieves matching catalog entries & local docs and returns clickable `[entry-id]` citation chips.

### From the CLI
```bash
okv ai recommend --free-gb 1.5
okv ai status --vault /path/to/vault
okv ai start  --vault /path/to/vault
okv ai chat   --vault /path/to/vault -p "Which offline medical manuals fit under 100 MB?"
okv ai chat   --vault /path/to/vault          # interactive REPL
okv ai stop
```

### Standalone Drive Launchers (No Python Required)
- **Windows:** `ai\run-ai-windows.cmd` (or `.\scripts\run-ai.ps1 -Vault D:\Vault`)
- **Linux:** `./ai/run-ai-linux.sh` (or `./scripts/run-ai.sh /mnt/vault`)

Both start `llama-server` on `http://127.0.0.1:8089`, which also ships its own built-in OpenAI-compatible API (`/v1/chat/completions`) and minimalist chat page.
