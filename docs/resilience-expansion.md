# Resilience Knowledge Expansion & Specialized Agentic Support

Consolidated from community resilience proposals and integrated natively across `catalog.yaml`, `okv/resilience_sync.py`, `okv/agent_registry.py`, `okv/ai_harness.py`, `okv/mcp_server.py`, and `okv/hermes.py`.

## 1. Auto-Downloadable Resilience & Open-Education Additions

Items that were already present in OKV (`appropedia`, `energypedia`, `usda-2015`, `zimgit-water`, `zimgit-food-preparation`, `ifixit`, `restarters`, `gardenology`, `cd3wd`, `okv-radio-mesh-comms`, and 13 English `libretexts-*` ZIMs) were deduplicated rather than re-added. The genuine gaps are now **auto-downloadable**:

| Catalog ID | Mode | Upstream Source | License | Tiers |
| --- | --- | --- | --- | --- |
| `who-essential-medicines` | Direct `check: http` PDF (`926.6 KB`) | WHO IRIS 23rd Adult EML (`WHO-MHP-HPS-EML-2023.02-eng.pdf`) | CC BY-NC-SA 3.0 IGO (WHO) | 2 GB – 8 TB |
| `who-essential-medicines-children` | Direct `check: http` PDF (`635.4 KB`) | WHO IRIS 9th Children's EMLc (`WHO-MHP-HPS-EML-2023.03-eng.pdf`) | CC BY-NC-SA 3.0 IGO (WHO) | 2 GB – 8 TB |
| `hesperian-health-guides` | Resumable `okv resilience-sync` (`hesperian_wiki`) | Hesperian HealthWiki MediaWiki API (~2,100 English chapters + chapter PDFs + `LICENSE-HESPERIAN.txt`) | Hesperian Open Copyright (non-commercial, attribution required) | 64 GB – 8 TB |
| `openstax` *(upgraded from manual)* | Resumable `okv resilience-sync` (`openstax_pdfs`) | OpenStax Wagtail CMS API (84+ live peer-reviewed STEM, nursing & anatomy PDFs) | CC BY 4.0 | 1 TB – 8 TB |

### Quick CLI & API Commands
```bash
# Direct download WHO Adult & Children Essential Medicines Lists
okv download --id who-essential-medicines,who-essential-medicines-children --dest <VAULT_DIR>

# List & auto-sync Hesperian HealthWiki + OpenStax CC-BY textbooks
okv resilience-sync --list --vault <VAULT_DIR>
okv resilience-sync --all  --vault <VAULT_DIR>
```
HTTP API equivalents: `GET /api/resilience/collections`, `POST /api/resilience/sync`, and `GET /api/resilience/search?q=dehydration&source=medical`.

## 2. Full Agentic Support (SOULs, Toggleable SKILLs, RAG Tool, MCP & Hermes)

- **3 New Specialized `SOUL.md` Personas** (`okv/agent_registry.py`, bringing total from 7 → 10):
  - `village-health-worker` — Austere community health assistant grounded in Hesperian Health Guides, WHO EML Adult/Children, WikiMed, Borden Institute, and Field Manuals, with mandatory disclaimer, red-flag triage, and **strict refusal to guess/extrapolate drug dosages**.
  - `farmer-mentor` — Sustainable agriculture, seed saving, soil/irrigation, livestock, and USDA 2015 home canning mentor (with botulism & foraging safety gates).
  - `energy-advisor` — Off-grid solar PV, LiFePO4/lead-acid sizing, micro-hydro, biogas, potable water disinfection, and repair advisor (with explicit Wh/day math, electrical lockout, and CO warnings).
- **4 New `agentskills.io`-Compliant Modular Skills** (total 18 → 22):
  - `okv-village-health` (`resilience`, ON by default)
  - `okv-farmer-mentor` (`resilience`)
  - `okv-energy-advisor` (`resilience`)
  - `okv-open-education` (`education`)
- **Offline RAG Tool (`search_resilience_guides`)** wired identically into:
  - `AIHarness` OpenAI function schemas, execution, pre-routing (`okv/skills.py`), and offline fallback (`okv/ai_harness.py`)
  - Sub-agent runner (`run_specialized_agent` in `okv/agent_registry.py`)
  - Zero-dependency JSON-RPC 2.0 MCP stdio server (`okv/mcp_server.py`)
  - Hermes Agent (`SKILL.md` packs, `okv_hermes_tools.py resilience-search`, and `run_hermes_agent_task` in `okv/hermes.py`)
  - Connected-drive onboarding recommender (`okv/onboarding.py`) and sync planner (`okv/drives.py`)
