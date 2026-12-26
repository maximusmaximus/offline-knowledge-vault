# Storage kits — exact contents and totals

_Generated from `catalog.yaml` by `okv kits-md`. Every kit now includes cross-platform offline readers (`kiwix-tools` for Windows + Linux), an auto-updating offline AI runtime (`llama.cpp` for Windows + Linux), and a right-sized local GGUF AI model that fits cleanly on the drive._

Download any kit interactively with the Setup Wizard (`okv serve` / `okv-app`) or via CLI: `okv download --kit 2gb --dest <drive>` (add `--dry-run` first).

## Grab-and-go kit - 2 GB (USB stick / microSD / phone)

The smallest complete offline kit: Wikipedia top ~50k articles (intro), medicine subset, Wikivoyage & Simple English Wiktionary without images, first-aid, water, food preservation, knots, camping & repair guides, an example Organic Maps region, Android APKs, PLUS a compact Gemma 3 270M GGUF offline AI model and both Windows & Linux llama.cpp + kiwix-tools runtimes.

**25 items, 1.920 GB** (1,920,446,554 bytes, decimal GB = 1.789 GiB). A 2 GB drive (2.0 GB decimal) keeps **79.6 MB (4.0%) free** for filesystem overhead, SQLite `vault.db`, and browser fallback files.

| id | item | size (MB) | category |
|---|---|---|---|
| `llm-gemma3-270m-gguf` | Gemma 3 270M Instruct (GGUF Q4_K_M) — Ultra-Compact 2 GB Kit AI | 253.1 MB | ai |
| `wiktionary-en-simple` | Simple English Wiktionary | 31.1 MB | language |
| `organic-maps-region-example` | Organic Maps region map - Sacramento, California (EXAMPLE - swap in your own region) | 73.5 MB | maps |
| `cdc-travel` | CDC Travelers' Health (wwwnc.cdc.gov) | 178.2 MB | medical |
| `wikipedia-en-medicine-mini` | Wikipedia English - Medicine subset (WikiProject Medicine), intro + infobox only (mini) | 174.4 MB | medical |
| `zimgit-medicine` | Medicine survival collection (zimgit) | 69.8 MB | medical |
| `military-medicine` | FAS military medicine manuals | 65.5 MB | medical |
| `nhs-medicines` | NHS A-Z of medicines | 15.3 MB | medical |
| `who-essential-medicines` | WHO Model List of Essential Medicines (23rd List, Adult PDF) | 0.9 MB | medical |
| `who-essential-medicines-children` | WHO Model List of Essential Medicines for Children (9th List, Pediatric PDF) | 0.6 MB | medical |
| `wikipedia-en-top-mini` | Wikipedia English - top ~50k articles, intro + infobox only (mini) | 296.9 MB | reference |
| `wikivoyage-en-nopic` | Wikivoyage English (travel guide), no images | 278.9 MB | reference |
| `kiwix-android-apk` | Kiwix for Android APK - universal (reads every ZIM on a phone/tablet) | 99.0 MB | software |
| `organic-maps-apk` | Organic Maps Android APK (offline maps, search, routing) | 66.1 MB | software |
| `kiwix-tools` | kiwix-tools (kiwix-serve, kiwix-manage) Linux static build | 35.6 MB | software |
| `llama-cpp-windows` | llama.cpp Offline AI Runtime (llama-server & llama-cli) — Windows x64 CPU | 27.8 MB | software |
| `llama-cpp-linux` | llama.cpp Offline AI Runtime (llama-server & llama-cli) — Linux x64 CPU | 24.8 MB | software |
| `kiwix-tools-windows` | kiwix-tools (kiwix-serve, kiwix-manage) Windows x86_64 | 18.4 MB | software |
| `okv-android-apk` | Offline Knowledge Vault Android Companion APK (USB-C Auto-Detect, SQLite FTS5 & LAN Hotspot) | 0.5 MB | software |
| `zimgit-food-preparation` | Food preparation & preservation collection (zimgit) | 97.7 MB | survival |
| `zimgit-knots` | Knots collection (zimgit) | 27.9 MB | survival |
| `scoutwiki-en` | ScoutWiki English (scouting, camping & outdoor skills) | 25.3 MB | survival |
| `zimgit-water` | Water treatment collection (zimgit) | 21.5 MB | survival |
| `usda-2015` | USDA Complete Guide to Home Canning (2015) | 20.4 MB | survival |
| `restarters` | Restarters repair wiki (community electronics repair) | 17.0 MB | survival |

**Note on very tight 2 GB sticks:** some formatted 2 GB sticks report ~1.90–1.94 GB usable. If yours is slightly smaller, drop either the optional AI model (`llm-gemma3-270m-gguf`, 253.1 MB) or swap to a smaller map region in the Setup Wizard.

## Pocket kit - 64 GB (phone / microSD / USB stick)

Intro-only full Wikipedia plus every high-value medical, survival, repair & how-to collection, regional maps, Windows & Linux reader/map/AI runtimes, and Qwen 3.5 2B GGUF offline AI.

**87 items, 50.7 GB** (catalog sizes; leave 10% headroom for updates).

| id | item | size | category |
|---|---|---|---|
| `llm-qwen35-2b-gguf` | Qwen 3.5 2B (GGUF Q4_K_M) — Direct Offline AI for 64 GB+ Kits | 1.19 GB | ai |
| `stt-whisper-base-en-gguf` | Whisper Base English Speech-to-Text Model (GGML 148 MB) | 148.0 MB | ai |
| `tts-piper-en-amy-medium` | Piper Offline Voice — en_US Amy Medium (ONNX 63 MB) | 63.2 MB | ai |
| `gutenberg-catalog` | Project Gutenberg catalog (CSV + RDF metadata) | 0.01 GB | books |
| `wikibooks-en-nopic` | Wikibooks English (open textbooks & manuals), no images | 3.30 GB | education |
| `libretexts-k12` | LibreTexts K-12 | 0.34 GB | education |
| `phet-en` | PhET interactive science & math simulations (English) | 0.11 GB | education |
| `vikidia-en` | Vikidia English (encyclopedia for 8-13 year olds) | 0.07 GB | education |
| `argos-translate` | Argos Translate offline translation models (~100 language pairs) | 1.00 GB | language |
| `wiktionary-en-simple` | Simple English Wiktionary | 0.03 GB | language |
| `protomaps-region-extract` | Protomaps regional extract (your area, via pmtiles extract) | 5.00 GB | maps |
| `organic-maps` | Organic Maps app + offline regions (phone/desktop) | 2.00 GB | maps |
| `geofabrik-california` | Geofabrik OSM extract - California (example US state) (PBF) | 1.20 GB | maps |
| `osmand-maps` | OsmAnd app + offline maps (.obf), contour lines, Wikipedia/Wikivoyage plugins | 1.00 GB | maps |
| `natural-earth-vector` | Natural Earth vector (all scales, all themes) | 0.59 GB | maps |
| `natural-earth-quickstart` | Natural Earth quick start kit (incl. raster shaded relief) | 0.22 GB | maps |
| `wikimed-mdwiki` | WikiMed / MDWiki medical encyclopedia (offline medical reference) | 2.10 GB | medical |
| `medlineplus` | MedlinePlus (US NLM consumer health) | 1.80 GB | medical |
| `wikipedia-en-medicine-maxi` | Wikipedia English - Medicine subset (WikiProject Medicine), with images | 1.70 GB | medical |
| `hesperian-health-guides` | Hesperian Health Guides (HealthWiki — Where There Is No Doctor, Midwives, Dentist & Environmental Health) | 0.35 GB | medical |
| `cdc-travel` | CDC Travelers' Health (wwwnc.cdc.gov) | 0.17 GB | medical |
| `zimgit-medicine` | Medicine survival collection (zimgit) | 0.07 GB | medical |
| `military-medicine` | FAS military medicine manuals | 0.06 GB | medical |
| `nhs-medicines` | NHS A-Z of medicines | 15.3 MB | medical |
| `who-essential-medicines` | WHO Model List of Essential Medicines (23rd List, Adult PDF) | 0.9 MB | medical |
| `who-essential-medicines-children` | WHO Model List of Essential Medicines for Children (9th List, Pediatric PDF) | 0.6 MB | medical |
| `wikipedia-en-mini` | Wikipedia English - intro + infobox only (mini) | 13.00 GB | reference |
| `wikivoyage-en` | Wikivoyage English (travel guide) | 1.00 GB | reference |
| `world-factbook` | CIA World Factbook - final edition (discontinued 4 Feb 2026) | 0.38 GB | reference |
| `stellarium` | Stellarium planetarium + star catalogs | 0.50 GB | science |
| `kiwix-apps` | Kiwix reader apps (desktop AppImage/Windows/macOS, Android APK) | 0.50 GB | software |
| `maid-ai-apk` | Maid AI Android APK (Compact llama.cpp + Hexagon NPU Local GGUF Chat) | 93.3 MB | software |
| `kiwix-tools` | kiwix-tools (kiwix-serve, kiwix-manage) Linux static build | 35.6 MB | software |
| `llama-cpp-windows` | llama.cpp Offline AI Runtime (llama-server & llama-cli) — Windows x64 CPU | 27.8 MB | software |
| `piper-tts-windows` | Piper Neural Text-to-Speech Engine (Windows x64 ZIP) | 0.03 GB | software |
| `piper-tts-linux` | Piper Neural Text-to-Speech Engine (Linux x86_64 tar.gz) | 0.03 GB | software |
| `llama-cpp-linux` | llama.cpp Offline AI Runtime (llama-server & llama-cli) — Linux x64 CPU | 24.8 MB | software |
| `caddy-windows` | Caddy HTTPS Reverse Proxy & Local CA — Windows (amd64 ZIP) | 18.4 MB | software |
| `caddy-linux` | Caddy HTTPS Reverse Proxy & Local CA — Linux (amd64 TAR.GZ) | 18.0 MB | software |
| `kiwix-tools-windows` | kiwix-tools (kiwix-serve, kiwix-manage) Windows x86_64 | 18.4 MB | software |
| `pmtiles-cli-windows` | pmtiles CLI (go-pmtiles) Windows x86_64 - extract/serve/verify PMTiles | 17.8 MB | software |
| `llama-cpp-macos-arm64` | llama.cpp Offline AI Runtime (llama-server & llama-cli) — macOS Apple Silicon (Metal) | 17.9 MB | software |
| `pmtiles-cli-macos-x64` | pmtiles CLI (go-pmtiles) macOS Intel (x86_64) - extract/serve/verify PMTiles | 18.1 MB | software |
| `pmtiles-cli` | pmtiles CLI (go-pmtiles) Linux x86_64 - extract/serve/verify PMTiles | 17.4 MB | software |
| `pmtiles-cli-macos-arm64` | pmtiles CLI (go-pmtiles) macOS Apple Silicon (arm64) - extract/serve/verify PMTiles | 16.0 MB | software |
| `whisper-cpp-windows` | whisper.cpp Offline Speech-to-Text Engine (Windows x64 ZIP) | 0.01 GB | software |
| `whisper-cpp-linux` | whisper.cpp Offline Speech-to-Text Engine (Linux x64 tar.gz) | 0.01 GB | software |
| `llama-cpp-macos-x64` | llama.cpp Offline AI Runtime (llama-server & llama-cli) — macOS Intel x64 | 12.9 MB | software |
| `kiwix-tools-macos` | kiwix-tools (kiwix-serve, kiwix-manage) macOS x86_64 (Intel + Rosetta 2) | 10.7 MB | software |
| `okv-android-apk` | Offline Knowledge Vault Android Companion APK (USB-C Auto-Detect, SQLite FTS5 & LAN Hotspot) | 0.5 MB | software |
| `ifixit` | iFixit repair guides (English) | 4.00 GB | survival |
| `ready-gov` | Ready.gov (FEMA emergency preparedness) | 1.90 GB | survival |
| `zimgit-post-disaster` | Post-disaster resources collection (zimgit) | 0.60 GB | survival |
| `appropedia` | Appropedia (sustainability & appropriate technology) | 0.54 GB | survival |
| `cd3wd` | CD3WD (developing-world appropriate technology docs) | 0.53 GB | survival |
| `libretexts-workforce` | LibreTexts Workforce (trades: welding, HVAC, electrical...) | 0.48 GB | survival |
| `gardenology` | Gardenology plant encyclopedia | 0.10 GB | survival |
| `zimgit-food-preparation` | Food preparation & preservation collection (zimgit) | 0.09 GB | survival |
| `zimgit-knots` | Knots collection (zimgit) | 0.03 GB | survival |
| `based-cooking` | Based.Cooking (recipes) | 0.02 GB | survival |
| `zimgit-water` | Water treatment collection (zimgit) | 0.02 GB | survival |
| `usda-2015` | USDA Complete Guide to Home Canning (2015) | 0.02 GB | survival |
| `publicdomainrecipes` | Public Domain Recipes | 0.02 GB | survival |
| `wikipedia-en-knots` | Wikipedia English - knots subset | 0.01 GB | survival |
| `se-diy` | Stack Exchange - diy.stackexchange.com | 1.90 GB | tech |
| `se-gardening` | Stack Exchange - gardening.stackexchange.com | 0.87 GB | tech |
| `mdn` | MDN Web Docs (developer.mozilla.org) | 0.55 GB | tech |
| `se-cooking` | Stack Exchange - cooking.stackexchange.com | 0.22 GB | tech |
| `mankier` | ManKier man pages | 0.17 GB | tech |
| `se-outdoors` | Stack Exchange - outdoors.stackexchange.com | 0.13 GB | tech |
| `se-medicalsciences` | Stack Exchange - medicalsciences.stackexchange.com | 0.06 GB | tech |
| `archwiki` | ArchWiki | 0.04 GB | tech |
| `devdocs-man` | DevDocs - man | 0.03 GB | tech |
| `se-sustainability` | Stack Exchange - sustainability.stackexchange.com | 0.03 GB | tech |
| `freecodecamp` | freeCodeCamp curriculum | 0.01 GB | tech |
| `devdocs-rust` | DevDocs - rust | 0.01 GB | tech |
| `devdocs-python` | DevDocs - python | 0.00 GB | tech |
| `devdocs-css` | DevDocs - css | 0.00 GB | tech |
| `devdocs-sqlite` | DevDocs - sqlite | 0.00 GB | tech |
| `devdocs-javascript` | DevDocs - javascript | 0.00 GB | tech |
| `devdocs-html` | DevDocs - html | 0.00 GB | tech |
| `devdocs-docker` | DevDocs - docker | 0.00 GB | tech |
| `devdocs-go` | DevDocs - go | 0.00 GB | tech |
| `devdocs-postgresql` | DevDocs - postgresql | 0.00 GB | tech |
| `devdocs-bash` | DevDocs - bash | 0.00 GB | tech |
| `devdocs-c` | DevDocs - c | 0.00 GB | tech |
| `devdocs-git` | DevDocs - git | 0.00 GB | tech |

## Household kit - 256 GB

Full English Wikipedia with images, Wiktionary, Wikimedia sister projects, open textbooks, practical Stack Exchange sites, field manuals, regional maps, cross-platform runtimes, and Qwen 3.5 4B + Gemma 4 E2B GGUF local AI models.

**125 items, 224.4 GB** (catalog sizes; leave 10% headroom for updates).

| id | item | size | category |
|---|---|---|---|
| `llm-gemma3-4b` | Offline LLM via Ollama - gemma3:4b | 3.40 GB | ai |
| `llm-gemma4-e2b-gguf` | Gemma 4 E2B Instruct (GGUF Q4_K_M) — Latest Apache-2.0 Offline AI | 2.89 GB | ai |
| `llm-qwen35-4b-gguf` | Qwen 3.5 4B (GGUF Q4_K_M) — Direct Offline AI for 256 GB+ Kits | 2.55 GB | ai |
| `stt-whisper-large-v3-turbo-gguf` | Whisper Large-v3-Turbo Q5_0 Multilingual STT Model (GGML 574 MB) | 0.57 GB | ai |
| `stt-whisper-base-en-gguf` | Whisper Base English Speech-to-Text Model (GGML 148 MB) | 148.0 MB | ai |
| `tts-piper-en-ryan-high` | Piper Offline Voice — en_US Ryan High (ONNX 121 MB) | 120.8 MB | ai |
| `tts-piper-en-lessac-high` | Piper Offline Voice — en_US Lessac High (ONNX 114 MB) | 113.9 MB | ai |
| `tts-piper-en-amy-medium` | Piper Offline Voice — en_US Amy Medium (ONNX 63 MB) | 63.2 MB | ai |
| `gutenberg-txt-zip` | Project Gutenberg - all plain-text books (single zip) | 11.33 GB | books |
| `wikisource-en` | Wikisource English (public-domain source texts), no images | 3.60 GB | books |
| `gutenberg-catalog` | Project Gutenberg catalog (CSV + RDF metadata) | 0.01 GB | books |
| `wikibooks-en-maxi` | Wikibooks English, with images | 4.40 GB | education |
| `libretexts-bio` | LibreTexts Biology | 2.10 GB | education |
| `wikiversity-en` | Wikiversity English (learning resources) | 2.00 GB | education |
| `libretexts-chem` | LibreTexts Chemistry | 2.00 GB | education |
| `libretexts-geo` | LibreTexts Geosciences | 1.10 GB | education |
| `libretexts-math` | LibreTexts Mathematics | 0.77 GB | education |
| `libretexts-eng` | LibreTexts Engineering | 0.63 GB | education |
| `libretexts-phys` | LibreTexts Physics | 0.52 GB | education |
| `libretexts-k12` | LibreTexts K-12 | 0.34 GB | education |
| `phet-en` | PhET interactive science & math simulations (English) | 0.11 GB | education |
| `vikidia-en` | Vikidia English (encyclopedia for 8-13 year olds) | 0.07 GB | education |
| `wiktionary-en` | Wiktionary English (dictionary + thesaurus, all languages defined in English) | 14.00 GB | language |
| `argos-translate` | Argos Translate offline translation models (~100 language pairs) | 1.00 GB | language |
| `wiktionary-en-simple` | Simple English Wiktionary | 0.03 GB | language |
| `protomaps-region-extract` | Protomaps regional extract (your area, via pmtiles extract) | 5.00 GB | maps |
| `organic-maps` | Organic Maps app + offline regions (phone/desktop) | 2.00 GB | maps |
| `osmand-maps` | OsmAnd app + offline maps (.obf), contour lines, Wikipedia/Wikivoyage plugins | 1.00 GB | maps |
| `noaa-enc` | NOAA Electronic Navigational Charts - all US ENCs (S-57) | 0.74 GB | maps |
| `natural-earth-vector` | Natural Earth vector (all scales, all themes) | 0.59 GB | maps |
| `openstreetmap-wiki` | OpenStreetMap Wiki (mapping/tagging docs) | 0.50 GB | maps |
| `geonames` | GeoNames gazetteer (allCountries + cities + alternate names) | 0.39 GB | maps |
| `natural-earth-quickstart` | Natural Earth quick start kit (incl. raster shaded relief) | 0.22 GB | maps |
| `wikimed-mdwiki` | WikiMed / MDWiki medical encyclopedia (offline medical reference) | 2.10 GB | medical |
| `medlineplus` | MedlinePlus (US NLM consumer health) | 1.80 GB | medical |
| `wikipedia-en-medicine-maxi` | Wikipedia English - Medicine subset (WikiProject Medicine), with images | 1.70 GB | medical |
| `libretexts-med` | LibreTexts Medicine | 1.10 GB | medical |
| `quickguides-medicine` | Quick Guides for Medicine (videos) | 0.49 GB | medical |
| `hesperian-health-guides` | Hesperian Health Guides (HealthWiki — Where There Is No Doctor, Midwives, Dentist & Environmental Health) | 0.35 GB | medical |
| `cdc-travel` | CDC Travelers' Health (wwwnc.cdc.gov) | 0.17 GB | medical |
| `librepathology` | Libre Pathology | 0.07 GB | medical |
| `zimgit-medicine` | Medicine survival collection (zimgit) | 0.07 GB | medical |
| `military-medicine` | FAS military medicine manuals | 0.06 GB | medical |
| `nhs-medicines` | NHS A-Z of medicines | 15.3 MB | medical |
| `who-essential-medicines` | WHO Model List of Essential Medicines (23rd List, Adult PDF) | 0.9 MB | medical |
| `who-essential-medicines-children` | WHO Model List of Essential Medicines for Children (9th List, Pediatric PDF) | 0.6 MB | medical |
| `wikipedia-en-maxi` | Wikipedia English - full, with images (maxi) | 119.00 GB | reference |
| `wikivoyage-en` | Wikivoyage English (travel guide) | 1.00 GB | reference |
| `wikiquote-en` | Wikiquote English | 0.93 GB | reference |
| `world-factbook` | CIA World Factbook - final edition (discontinued 4 Feb 2026) | 0.38 GB | reference |
| `wikispecies` | Wikispecies (taxonomy of life), no images | 1.60 GB | science |
| `stellarium` | Stellarium planetarium + star catalogs | 0.50 GB | science |
| `debian-dvd-iso` | Debian install ISO (netinst + DVD-1) | 4.00 GB | software |
| `kiwix-apps` | Kiwix reader apps (desktop AppImage/Windows/macOS, Android APK) | 0.50 GB | software |
| `pocketpal-ai-apk` | PocketPal AI Android APK (Offline Local GGUF LLM Runner — Gemma / Qwen / Llama) | 304.9 MB | software |
| `maid-ai-apk` | Maid AI Android APK (Compact llama.cpp + Hexagon NPU Local GGUF Chat) | 93.3 MB | software |
| `kiwix-tools` | kiwix-tools (kiwix-serve, kiwix-manage) Linux static build | 35.6 MB | software |
| `llama-cpp-windows` | llama.cpp Offline AI Runtime (llama-server & llama-cli) — Windows x64 CPU | 27.8 MB | software |
| `piper-tts-windows` | Piper Neural Text-to-Speech Engine (Windows x64 ZIP) | 0.03 GB | software |
| `piper-tts-linux` | Piper Neural Text-to-Speech Engine (Linux x86_64 tar.gz) | 0.03 GB | software |
| `piper-tts-macos-arm64` | Piper Neural Text-to-Speech Engine (macOS Apple Silicon tar.gz) | 0.03 GB | software |
| `llama-cpp-linux` | llama.cpp Offline AI Runtime (llama-server & llama-cli) — Linux x64 CPU | 24.8 MB | software |
| `caddy-windows` | Caddy HTTPS Reverse Proxy & Local CA — Windows (amd64 ZIP) | 18.4 MB | software |
| `caddy-linux` | Caddy HTTPS Reverse Proxy & Local CA — Linux (amd64 TAR.GZ) | 18.0 MB | software |
| `kiwix-tools-windows` | kiwix-tools (kiwix-serve, kiwix-manage) Windows x86_64 | 18.4 MB | software |
| `pmtiles-cli-windows` | pmtiles CLI (go-pmtiles) Windows x86_64 - extract/serve/verify PMTiles | 17.8 MB | software |
| `llama-cpp-macos-arm64` | llama.cpp Offline AI Runtime (llama-server & llama-cli) — macOS Apple Silicon (Metal) | 17.9 MB | software |
| `pmtiles-cli-macos-x64` | pmtiles CLI (go-pmtiles) macOS Intel (x86_64) - extract/serve/verify PMTiles | 18.1 MB | software |
| `caddy-macos-arm64` | Caddy HTTPS Reverse Proxy & Local CA — macOS (Apple Silicon TAR.GZ) | 17.2 MB | software |
| `pmtiles-cli` | pmtiles CLI (go-pmtiles) Linux x86_64 - extract/serve/verify PMTiles | 17.4 MB | software |
| `pmtiles-cli-macos-arm64` | pmtiles CLI (go-pmtiles) macOS Apple Silicon (arm64) - extract/serve/verify PMTiles | 16.0 MB | software |
| `whisper-cpp-windows` | whisper.cpp Offline Speech-to-Text Engine (Windows x64 ZIP) | 0.01 GB | software |
| `whisper-cpp-linux` | whisper.cpp Offline Speech-to-Text Engine (Linux x64 tar.gz) | 0.01 GB | software |
| `llama-cpp-macos-x64` | llama.cpp Offline AI Runtime (llama-server & llama-cli) — macOS Intel x64 | 12.9 MB | software |
| `kiwix-tools-macos` | kiwix-tools (kiwix-serve, kiwix-manage) macOS x86_64 (Intel + Rosetta 2) | 10.7 MB | software |
| `mkcert-windows` | mkcert Zero-Config Local CA & TLS Cert Generator — Windows (amd64 EXE) | 4.9 MB | software |
| `mkcert-linux` | mkcert Zero-Config Local CA & TLS Cert Generator — Linux (amd64) | 4.8 MB | software |
| `mkcert-macos-arm64` | mkcert Zero-Config Local CA & TLS Cert Generator — macOS (Apple Silicon) | 5.2 MB | software |
| `okv-android-apk` | Offline Knowledge Vault Android Companion APK (USB-C Auto-Detect, SQLite FTS5 & LAN Hotspot) | 0.5 MB | software |
| `armypubs` | US Army publications (field manuals, ATPs, TMs - public release) | 7.70 GB | survival |
| `ifixit` | iFixit repair guides (English) | 4.00 GB | survival |
| `ready-gov` | Ready.gov (FEMA emergency preparedness) | 1.90 GB | survival |
| `lowtech-magazine` | Low-tech Magazine (solar site) | 0.65 GB | survival |
| `zimgit-post-disaster` | Post-disaster resources collection (zimgit) | 0.60 GB | survival |
| `appropedia` | Appropedia (sustainability & appropriate technology) | 0.54 GB | survival |
| `cd3wd` | CD3WD (developing-world appropriate technology docs) | 0.53 GB | survival |
| `libretexts-workforce` | LibreTexts Workforce (trades: welding, HVAC, electrical...) | 0.48 GB | survival |
| `beready-uk` | UK Be Ready (government preparedness) | 0.15 GB | survival |
| `gardenology` | Gardenology plant encyclopedia | 0.10 GB | survival |
| `zimgit-food-preparation` | Food preparation & preservation collection (zimgit) | 0.09 GB | survival |
| `zimgit-knots` | Knots collection (zimgit) | 0.03 GB | survival |
| `based-cooking` | Based.Cooking (recipes) | 0.02 GB | survival |
| `zimgit-water` | Water treatment collection (zimgit) | 0.02 GB | survival |
| `usda-2015` | USDA Complete Guide to Home Canning (2015) | 0.02 GB | survival |
| `publicdomainrecipes` | Public Domain Recipes | 0.02 GB | survival |
| `wikipedia-en-knots` | Wikipedia English - knots subset | 0.01 GB | survival |
| `se-diy` | Stack Exchange - diy.stackexchange.com | 1.90 GB | tech |
| `se-unix` | Stack Exchange - unix.stackexchange.com | 1.20 GB | tech |
| `se-gardening` | Stack Exchange - gardening.stackexchange.com | 0.87 GB | tech |
| `mdn` | MDN Web Docs (developer.mozilla.org) | 0.55 GB | tech |
| `openwrt` | OpenWrt docs | 0.48 GB | tech |
| `se-bicycles` | Stack Exchange - bicycles.stackexchange.com | 0.47 GB | tech |
| `se-mechanics` | Stack Exchange - mechanics.stackexchange.com | 0.32 GB | tech |
| `se-cooking` | Stack Exchange - cooking.stackexchange.com | 0.22 GB | tech |
| `mankier` | ManKier man pages | 0.17 GB | tech |
| `se-outdoors` | Stack Exchange - outdoors.stackexchange.com | 0.13 GB | tech |
| `gentoo-wiki` | Gentoo Wiki | 0.09 GB | tech |
| `se-ham` | Stack Exchange - ham.stackexchange.com | 0.07 GB | tech |
| `se-medicalsciences` | Stack Exchange - medicalsciences.stackexchange.com | 0.06 GB | tech |
| `archwiki` | ArchWiki | 0.04 GB | tech |
| `devdocs-man` | DevDocs - man | 0.03 GB | tech |
| `se-sustainability` | Stack Exchange - sustainability.stackexchange.com | 0.03 GB | tech |
| `freecodecamp` | freeCodeCamp curriculum | 0.01 GB | tech |
| `devdocs-rust` | DevDocs - rust | 0.01 GB | tech |
| `devdocs-python` | DevDocs - python | 0.00 GB | tech |
| `devdocs-css` | DevDocs - css | 0.00 GB | tech |
| `devdocs-sqlite` | DevDocs - sqlite | 0.00 GB | tech |
| `devdocs-javascript` | DevDocs - javascript | 0.00 GB | tech |
| `devdocs-html` | DevDocs - html | 0.00 GB | tech |
| `devdocs-docker` | DevDocs - docker | 0.00 GB | tech |
| `devdocs-go` | DevDocs - go | 0.00 GB | tech |
| `devdocs-postgresql` | DevDocs - postgresql | 0.00 GB | tech |
| `devdocs-bash` | DevDocs - bash | 0.00 GB | tech |
| `devdocs-c` | DevDocs - c | 0.00 GB | tech |
| `devdocs-git` | DevDocs - git | 0.00 GB | tech |

## Library kit - 1 TB

Adds all of Project Gutenberg, Stack Overflow, Khan Academy (Kolibri), whole-planet vector basemap, continent-scale OSM data, and the full offline AI model suite.

**196 items, 851.8 GB** (catalog sizes; leave 10% headroom for updates).

| id | item | size | category |
|---|---|---|---|
| `llm-gpt-oss-20b` | Offline LLM via Ollama - gpt-oss:20b | 14.00 GB | ai |
| `llm-gemma3-12b` | Offline LLM via Ollama - gemma3:12b | 8.20 GB | ai |
| `llm-gemma4-12b-gguf` | Gemma 4 12B Instruct (GGUF Q4_K_M) — Heavyweight 16 GB RAM AI | 6.63 GB | ai |
| `llm-qwen35-9b-gguf` | Qwen 3.5 9B (GGUF Q4_K_M) — Strongest Tool-Calling 16 GB RAM AI | 5.29 GB | ai |
| `llm-qwen3-8b` | Offline LLM via Ollama - qwen3:8b | 5.20 GB | ai |
| `llm-gemma4-e4b-gguf` | Gemma 4 E4B Instruct (GGUF Q4_K_M) — Fast 16 GB RAM Sweet-Spot AI | 4.63 GB | ai |
| `llm-gemma3-4b` | Offline LLM via Ollama - gemma3:4b | 3.40 GB | ai |
| `llm-gemma4-e2b-gguf` | Gemma 4 E2B Instruct (GGUF Q4_K_M) — Latest Apache-2.0 Offline AI | 2.89 GB | ai |
| `llm-qwen35-4b-gguf` | Qwen 3.5 4B (GGUF Q4_K_M) — Direct Offline AI for 256 GB+ Kits | 2.55 GB | ai |
| `llm-qwen35-2b-gguf` | Qwen 3.5 2B (GGUF Q4_K_M) — Direct Offline AI for 64 GB+ Kits | 1.19 GB | ai |
| `stt-whisper-large-v3-turbo-gguf` | Whisper Large-v3-Turbo Q5_0 Multilingual STT Model (GGML 574 MB) | 0.57 GB | ai |
| `stt-whisper-base-en-gguf` | Whisper Base English Speech-to-Text Model (GGML 148 MB) | 148.0 MB | ai |
| `tts-piper-en-ryan-high` | Piper Offline Voice — en_US Ryan High (ONNX 121 MB) | 120.8 MB | ai |
| `tts-piper-en-lessac-high` | Piper Offline Voice — en_US Lessac High (ONNX 114 MB) | 113.9 MB | ai |
| `tts-piper-en-amy-medium` | Piper Offline Voice — en_US Amy Medium (ONNX 63 MB) | 63.2 MB | ai |
| `gutenberg-en` | Project Gutenberg - all English books (ZIM, with covers) | 206.00 GB | books |
| `gutenberg-txt-zip` | Project Gutenberg - all plain-text books (single zip) | 11.33 GB | books |
| `mutopia` | Mutopia Project (public-domain sheet music) | 6.20 GB | books |
| `wikisource-en` | Wikisource English (public-domain source texts), no images | 3.60 GB | books |
| `gutenberg-catalog` | Project Gutenberg catalog (CSV + RDF metadata) | 0.01 GB | books |
| `kolibri-khan` | Kolibri (Learning Equality) + Khan Academy English channel | 61.00 GB | education |
| `openstax` | OpenStax peer-reviewed CC-BY textbooks (auto-syncable STEM, medical & humanities PDFs) | 8.50 GB | education |
| `wikibooks-en-maxi` | Wikibooks English, with images | 4.40 GB | education |
| `libretexts-human` | LibreTexts Humanities — Open University Textbooks (History, Philosophy, Literature & Writing, ZIM) | 4.10 GB | education |
| `open-textbook-library` | Open Textbook Library — Peer-Reviewed Open College Textbooks (Univ. of Minnesota OEN, ZIM) | 3.10 GB | education |
| `libretexts-bio` | LibreTexts Biology | 2.10 GB | education |
| `wikiversity-en` | Wikiversity English (learning resources) | 2.00 GB | education |
| `libretexts-chem` | LibreTexts Chemistry | 2.00 GB | education |
| `libretexts-socialsci` | LibreTexts Social Sciences — Open University Textbooks (Economics, Psychology & Sociology, ZIM) | 1.90 GB | education |
| `libretexts-geo` | LibreTexts Geosciences | 1.10 GB | education |
| `libretexts-biz` | LibreTexts Business — Open University Textbooks (Accounting, Finance & Management, ZIM) | 0.78 GB | education |
| `libretexts-math` | LibreTexts Mathematics | 0.77 GB | education |
| `libretexts-eng` | LibreTexts Engineering | 0.63 GB | education |
| `libretexts-phys` | LibreTexts Physics | 0.52 GB | education |
| `libretexts-k12` | LibreTexts K-12 | 0.34 GB | education |
| `libretexts-stats` | LibreTexts Statistics — Open University Textbooks (Probability & Biostatistics, ZIM) | 216.0 MB | education |
| `phet-en` | PhET interactive science & math simulations (English) | 0.11 GB | education |
| `vikidia-en` | Vikidia English (encyclopedia for 8-13 year olds) | 0.07 GB | education |
| `wiktionary-en` | Wiktionary English (dictionary + thesaurus, all languages defined in English) | 14.00 GB | language |
| `argos-translate` | Argos Translate offline translation models (~100 language pairs) | 1.00 GB | language |
| `wiktionary-en-simple` | Simple English Wiktionary | 0.03 GB | language |
| `protomaps-planet` | Protomaps basemap - whole planet vector tiles (PMTiles, z0-15) | 130.90 GB | maps |
| `geofabrik-north-america` | Geofabrik OSM extract - North America (PBF) | 18.20 GB | maps |
| `organic-maps` | Organic Maps app + offline regions (phone/desktop) | 2.00 GB | maps |
| `osmand-maps` | OsmAnd app + offline maps (.obf), contour lines, Wikipedia/Wikivoyage plugins | 1.00 GB | maps |
| `noaa-enc` | NOAA Electronic Navigational Charts - all US ENCs (S-57) | 0.74 GB | maps |
| `natural-earth-vector` | Natural Earth vector (all scales, all themes) | 0.59 GB | maps |
| `openstreetmap-wiki` | OpenStreetMap Wiki (mapping/tagging docs) | 0.50 GB | maps |
| `geonames` | GeoNames gazetteer (allCountries + cities + alternate names) | 0.39 GB | maps |
| `natural-earth-quickstart` | Natural Earth quick start kit (incl. raster shaded relief) | 0.22 GB | maps |
| `wikimed-mdwiki` | WikiMed / MDWiki medical encyclopedia (offline medical reference) | 2.10 GB | medical |
| `medlineplus` | MedlinePlus (US NLM consumer health) | 1.80 GB | medical |
| `wikipedia-en-medicine-maxi` | Wikipedia English - Medicine subset (WikiProject Medicine), with images | 1.70 GB | medical |
| `libretexts-med` | LibreTexts Medicine | 1.10 GB | medical |
| `quickguides-medicine` | Quick Guides for Medicine (videos) | 0.49 GB | medical |
| `hesperian-health-guides` | Hesperian Health Guides (HealthWiki — Where There Is No Doctor, Midwives, Dentist & Environmental Health) | 0.35 GB | medical |
| `cdc-travel` | CDC Travelers' Health (wwwnc.cdc.gov) | 0.17 GB | medical |
| `librepathology` | Libre Pathology | 0.07 GB | medical |
| `zimgit-medicine` | Medicine survival collection (zimgit) | 0.07 GB | medical |
| `military-medicine` | FAS military medicine manuals | 0.06 GB | medical |
| `nhs-medicines` | NHS A-Z of medicines | 15.3 MB | medical |
| `who-essential-medicines` | WHO Model List of Essential Medicines (23rd List, Adult PDF) | 0.9 MB | medical |
| `who-essential-medicines-children` | WHO Model List of Essential Medicines for Children (9th List, Pediatric PDF) | 0.6 MB | medical |
| `wikipedia-en-maxi` | Wikipedia English - full, with images (maxi) | 119.00 GB | reference |
| `wikivoyage-en` | Wikivoyage English (travel guide) | 1.00 GB | reference |
| `wikiquote-en` | Wikiquote English | 0.93 GB | reference |
| `world-factbook` | CIA World Factbook - final edition (discontinued 4 Feb 2026) | 0.38 GB | reference |
| `internet-encyclopedia-philosophy` | Internet Encyclopedia of Philosophy | 0.12 GB | reference |
| `apod` | NASA Astronomy Picture of the Day archive | 16.00 GB | science |
| `wikispecies` | Wikispecies (taxonomy of life), no images | 1.60 GB | science |
| `stellarium` | Stellarium planetarium + star catalogs | 0.50 GB | science |
| `columbia-stacks-math` | Columbia Stacks Project — Graduate Algebraic Geometry Reference (ZIM) | 154.1 MB | science |
| `planetmath` | PlanetMath — Collaborative Open Mathematics Encyclopedia (ZIM) | 22.0 MB | science |
| `debian-dvd-iso` | Debian install ISO (netinst + DVD-1) | 4.00 GB | software |
| `haos-generic-x86-64` | Home Assistant OS — Generic x86-64 Bare-Metal Image | 0.50 GB | software |
| `kiwix-apps` | Kiwix reader apps (desktop AppImage/Windows/macOS, Android APK) | 0.50 GB | software |
| `haos-rpi5-64` | Home Assistant OS — Raspberry Pi 5 (64-bit) Image | 342.2 MB | software |
| `pocketpal-ai-apk` | PocketPal AI Android APK (Offline Local GGUF LLM Runner — Gemma / Qwen / Llama) | 304.9 MB | software |
| `tinycore-coreplus-iso` | Tiny Core Linux CorePlus ISO (Ultra-Tiny RAM-Bootable Linux) | 287.3 MB | software |
| `ffmpeg-windows` | FFmpeg Static GPL Builds — Windows (x64 ZIP) | 206.2 MB | software |
| `orcaslicer-windows` | OrcaSlicer 3D Printer Slicer — Windows (x64 Portable ZIP) | 202.1 MB | software |
| `librera-android-apk` | Librera Reader FOSS — Android Universal APK (PDF/EPUB/DjVu) | 128.5 MB | software |
| `termux-android-apk` | Termux Linux Terminal Environment — Android Universal APK | 117.8 MB | software |
| `maid-ai-apk` | Maid AI Android APK (Compact llama.cpp + Hexagon NPU Local GGUF Chat) | 93.3 MB | software |
| `prusaslicer-windows` | PrusaSlicer 3D Printer Slicer — Windows (x64 Setup) | 96.7 MB | software |
| `firefox-esr-windows` | Mozilla Firefox ESR (Extended Support) — Windows (x64) | 90.2 MB | software |
| `home-assistant-android-minimal` | Home Assistant Companion — Android FOSS Minimal APK | 78.2 MB | software |
| `git-windows` | Git for Windows (64-bit Installer + Git Bash) | 75.2 MB | software |
| `keepassxc-windows` | KeePassXC Offline Password Manager — Windows (x64 MSI) | 69.4 MB | software |
| `sdrplusplus-android-apk` | SDR++ Software Defined Radio — Android APK (USB-OTG RTL-SDR) | 63.8 MB | software |
| `keepassxc-linux-appimage` | KeePassXC Offline Password Manager — Linux (x86_64 AppImage) | 52.1 MB | software |
| `briar-android-apk` | Briar Peer-to-Peer Bluetooth/Wi-Fi/Tor Messenger — Android APK | 50.7 MB | software |
| `vlc-android-apk` | VLC Media Player — Android (arm64-v8a APK) | 49.6 MB | software |
| `vlc-windows` | VLC Media Player — Windows (64-bit Installer) | 46.3 MB | software |
| `gpg4win-windows` | Gpg4win (GnuPG + Kleopatra OpenPGP) — Windows | 44.8 MB | software |
| `veracrypt-windows` | VeraCrypt Disk & Container Encryption — Windows (Setup EXE) | 44.5 MB | software |
| `meshtastic-android-apk` | Meshtastic Off-Grid LoRa Mesh Messenger — Android FOSS APK | 41.8 MB | software |
| `kiwix-tools` | kiwix-tools (kiwix-serve, kiwix-manage) Linux static build | 35.6 MB | software |
| `python-windows` | Python 3.14 Offline Installer — Windows (amd64) | 33.5 MB | software |
| `3d-bosl2-openscad` | BOSL2 OpenSCAD Parametric Mechanical Parts Library (Gears, Threads, Fasteners) | 0.03 GB | software |
| `llama-cpp-windows` | llama.cpp Offline AI Runtime (llama-server & llama-cli) — Windows x64 CPU | 27.8 MB | software |
| `testdisk-windows` | TestDisk & PhotoRec Partition/File Recovery — Windows (x64 ZIP) | 27.4 MB | software |
| `piper-tts-windows` | Piper Neural Text-to-Speech Engine (Windows x64 ZIP) | 0.03 GB | software |
| `piper-tts-linux` | Piper Neural Text-to-Speech Engine (Linux x86_64 tar.gz) | 0.03 GB | software |
| `piper-tts-macos-arm64` | Piper Neural Text-to-Speech Engine (macOS Apple Silicon tar.gz) | 0.03 GB | software |
| `llama-cpp-linux` | llama.cpp Offline AI Runtime (llama-server & llama-cli) — Linux x64 CPU | 24.8 MB | software |
| `openscad-windows` | OpenSCAD Scriptable Solid 3D CAD — Windows (x64 Installer) | 21.9 MB | software |
| `sqlitebrowser-windows` | DB Browser for SQLite — Windows (x64 MSI) | 19.9 MB | software |
| `caddy-windows` | Caddy HTTPS Reverse Proxy & Local CA — Windows (amd64 ZIP) | 18.4 MB | software |
| `caddy-linux` | Caddy HTTPS Reverse Proxy & Local CA — Linux (amd64 TAR.GZ) | 18.0 MB | software |
| `caddy-macos-x64` | Caddy HTTPS Reverse Proxy & Local CA — macOS (Intel amd64 TAR.GZ) | 18.5 MB | software |
| `kiwix-tools-windows` | kiwix-tools (kiwix-serve, kiwix-manage) Windows x86_64 | 18.4 MB | software |
| `pmtiles-cli-windows` | pmtiles CLI (go-pmtiles) Windows x86_64 - extract/serve/verify PMTiles | 17.8 MB | software |
| `llama-cpp-macos-arm64` | llama.cpp Offline AI Runtime (llama-server & llama-cli) — macOS Apple Silicon (Metal) | 17.9 MB | software |
| `pmtiles-cli-macos-x64` | pmtiles CLI (go-pmtiles) macOS Intel (x86_64) - extract/serve/verify PMTiles | 18.1 MB | software |
| `caddy-macos-arm64` | Caddy HTTPS Reverse Proxy & Local CA — macOS (Apple Silicon TAR.GZ) | 17.2 MB | software |
| `pmtiles-cli` | pmtiles CLI (go-pmtiles) Linux x86_64 - extract/serve/verify PMTiles | 17.4 MB | software |
| `pmtiles-cli-macos-arm64` | pmtiles CLI (go-pmtiles) macOS Apple Silicon (arm64) - extract/serve/verify PMTiles | 16.0 MB | software |
| `keepassdx-android-apk` | KeePassDX Libre — Android Offline Password Vault APK | 16.4 MB | software |
| `whisper-cpp-windows` | whisper.cpp Offline Speech-to-Text Engine (Windows x64 ZIP) | 0.01 GB | software |
| `whisper-cpp-linux` | whisper.cpp Offline Speech-to-Text Engine (Linux x64 tar.gz) | 0.01 GB | software |
| `syncthing-windows` | Syncthing Peer-to-Peer LAN Folder Sync — Windows (amd64 ZIP) | 14.6 MB | software |
| `veracrypt-linux-appimage` | VeraCrypt Disk & Container Encryption — Linux (x86_64 AppImage) | 13.8 MB | software |
| `syncthing-linux` | Syncthing Peer-to-Peer LAN Folder Sync — Linux (amd64 TAR.GZ) | 14.4 MB | software |
| `llama-cpp-macos-x64` | llama.cpp Offline AI Runtime (llama-server & llama-cli) — macOS Intel x64 | 12.9 MB | software |
| `fdroid-android-apk` | F-Droid Open-Source Android App Store Client APK | 12.8 MB | software |
| `kiwix-tools-macos` | kiwix-tools (kiwix-serve, kiwix-manage) macOS x86_64 (Intel + Rosetta 2) | 10.7 MB | software |
| `sumatrapdf-windows` | SumatraPDF Fast Offline PDF/EPUB/DjVu Reader — Windows (x64) | 11.1 MB | software |
| `3d-gridfinity-openscad` | Gridfinity Extended — Parametric Modular Storage & Workshop Organizers | 0.01 GB | software |
| `sdrplusplus-windows` | SDR++ Cross-Platform Software Defined Radio — Windows (x64 ZIP) | 8.5 MB | software |
| `mkcert-windows` | mkcert Zero-Config Local CA & TLS Cert Generator — Windows (amd64 EXE) | 4.9 MB | software |
| `mkcert-linux` | mkcert Zero-Config Local CA & TLS Cert Generator — Linux (amd64) | 4.8 MB | software |
| `mkcert-macos-arm64` | mkcert Zero-Config Local CA & TLS Cert Generator — macOS (Apple Silicon) | 5.2 MB | software |
| `multipar-windows` | MultiPar PAR2 Archive Repair & Bit-Rot Recovery — Windows | 2.9 MB | software |
| `sdrplusplus-linux` | SDR++ Cross-Platform Software Defined Radio — Linux (Debian amd64 DEB) | 2.2 MB | software |
| `7zip-windows` | 7-Zip Universal Archiver — Windows (x64 Installer) | 1.7 MB | software |
| `rufus-windows` | Rufus Bootable USB & OS Image Flasher — Windows (Portable EXE) | 2.0 MB | software |
| `7zip-linux` | 7-Zip Universal Archiver — Linux (x64 TAR.XZ) | 1.6 MB | software |
| `par2cmdline-linux` | par2cmdline PAR2 Integrity & Repair CLI — Linux (amd64 ZIP) | 1.2 MB | software |
| `okv-android-apk` | Offline Knowledge Vault Android Companion APK (USB-C Auto-Detect, SQLite FTS5 & LAN Hotspot) | 0.5 MB | software |
| `armypubs` | US Army publications (field manuals, ATPs, TMs - public release) | 7.70 GB | survival |
| `ifixit` | iFixit repair guides (English) | 4.00 GB | survival |
| `lrnselfreliance` | Learn Self Reliance (videos) | 3.70 GB | survival |
| `ready-gov` | Ready.gov (FEMA emergency preparedness) | 1.90 GB | survival |
| `trueprepper` | TruePrepper (preparedness articles) | 1.30 GB | survival |
| `energypedia` | Energypedia (off-grid / renewable energy) | 0.74 GB | survival |
| `trex-field-manual-vault-md` | T.REX ARMS Field Manual Vault — Full Markdown Text Bundle for AI/RAG (ZIP) | 0.73 GB | survival |
| `lowtech-magazine` | Low-tech Magazine (solar site) | 0.65 GB | survival |
| `zimgit-post-disaster` | Post-disaster resources collection (zimgit) | 0.60 GB | survival |
| `appropedia` | Appropedia (sustainability & appropriate technology) | 0.54 GB | survival |
| `cd3wd` | CD3WD (developing-world appropriate technology docs) | 0.53 GB | survival |
| `libretexts-workforce` | LibreTexts Workforce (trades: welding, HVAC, electrical...) | 0.48 GB | survival |
| `beready-uk` | UK Be Ready (government preparedness) | 0.15 GB | survival |
| `gardenology` | Gardenology plant encyclopedia | 0.10 GB | survival |
| `zimgit-food-preparation` | Food preparation & preservation collection (zimgit) | 0.09 GB | survival |
| `zimgit-knots` | Knots collection (zimgit) | 0.03 GB | survival |
| `based-cooking` | Based.Cooking (recipes) | 0.02 GB | survival |
| `zimgit-water` | Water treatment collection (zimgit) | 0.02 GB | survival |
| `usda-2015` | USDA Complete Guide to Home Canning (2015) | 0.02 GB | survival |
| `publicdomainrecipes` | Public Domain Recipes | 0.02 GB | survival |
| `wikipedia-en-knots` | Wikipedia English - knots subset | 0.01 GB | survival |
| `trex-field-manual-vault-citations` | T.REX ARMS Field Manual Vault — Citation Map RDF (159k Cross-References) & index.csv | 5.7 MB | survival |
| `se-stackoverflow` | Stack Exchange - stackoverflow.com | 107.00 GB | tech |
| `se-electronics` | Stack Exchange - electronics.stackexchange.com | 4.00 GB | tech |
| `se-superuser` | Stack Exchange - superuser.com | 3.70 GB | tech |
| `python-docs` | docs.python.org (full official Python docs) | 3.60 GB | tech |
| `se-askubuntu` | Stack Exchange - askubuntu.com | 2.60 GB | tech |
| `se-diy` | Stack Exchange - diy.stackexchange.com | 1.90 GB | tech |
| `se-unix` | Stack Exchange - unix.stackexchange.com | 1.20 GB | tech |
| `se-gardening` | Stack Exchange - gardening.stackexchange.com | 0.87 GB | tech |
| `mdn` | MDN Web Docs (developer.mozilla.org) | 0.55 GB | tech |
| `openwrt` | OpenWrt docs | 0.48 GB | tech |
| `se-bicycles` | Stack Exchange - bicycles.stackexchange.com | 0.47 GB | tech |
| `se-mechanics` | Stack Exchange - mechanics.stackexchange.com | 0.32 GB | tech |
| `se-cooking` | Stack Exchange - cooking.stackexchange.com | 0.22 GB | tech |
| `mankier` | ManKier man pages | 0.17 GB | tech |
| `se-outdoors` | Stack Exchange - outdoors.stackexchange.com | 0.13 GB | tech |
| `gentoo-wiki` | Gentoo Wiki | 0.09 GB | tech |
| `se-ham` | Stack Exchange - ham.stackexchange.com | 0.07 GB | tech |
| `se-medicalsciences` | Stack Exchange - medicalsciences.stackexchange.com | 0.06 GB | tech |
| `archwiki` | ArchWiki | 0.04 GB | tech |
| `devdocs-man` | DevDocs - man | 0.03 GB | tech |
| `se-sustainability` | Stack Exchange - sustainability.stackexchange.com | 0.03 GB | tech |
| `freecodecamp` | freeCodeCamp curriculum | 0.01 GB | tech |
| `devdocs-rust` | DevDocs - rust | 0.01 GB | tech |
| `devdocs-python` | DevDocs - python | 0.00 GB | tech |
| `devdocs-css` | DevDocs - css | 0.00 GB | tech |
| `devdocs-sqlite` | DevDocs - sqlite | 0.00 GB | tech |
| `devdocs-javascript` | DevDocs - javascript | 0.00 GB | tech |
| `devdocs-html` | DevDocs - html | 0.00 GB | tech |
| `devdocs-docker` | DevDocs - docker | 0.00 GB | tech |
| `devdocs-go` | DevDocs - go | 0.00 GB | tech |
| `devdocs-postgresql` | DevDocs - postgresql | 0.00 GB | tech |
| `devdocs-bash` | DevDocs - bash | 0.00 GB | tech |
| `devdocs-c` | DevDocs - c | 0.00 GB | tech |
| `devdocs-git` | DevDocs - git | 0.00 GB | tech |

## Archive kit - 4 TB+

Adds raw data for rebuilding everything: OSM planet, Wikidata, the enwiki XML dump, global terrain, planet geocoder, TED, Survivor Library, and every remaining large ZIM.

**304 items, 2727.8 GB** (catalog sizes; leave 10% headroom for updates).

| id | item | size | category |
|---|---|---|---|
| `llm-gemma4-26b-a4b-gguf` | Gemma 4 26B-A4B Instruct MoE (GGUF UD-Q4_K_M) — Flagship Archive AI | 15.78 GB | ai |
| `llm-qwen35-27b-gguf` | Qwen 3.5 27B (GGUF Q4_K_M) — Flagship Dense Archive AI | 15.59 GB | ai |
| `llm-gpt-oss-20b` | Offline LLM via Ollama - gpt-oss:20b | 14.00 GB | ai |
| `llm-gpt-oss-20b-gguf` | gpt-oss 20B (GGUF Q4_K_M) — Direct Download MoE AI | 10.83 GB | ai |
| `llm-gemma3-12b` | Offline LLM via Ollama - gemma3:12b | 8.20 GB | ai |
| `llm-pf-gemma4-12b-heretic-abliterated-gguf` | Gemma 4 12B Heretic Abliterated (PirateFace Uncensored #4 · 16 GB RAM Q4_K_M) | 6.87 GB | ai |
| `llm-gemma4-12b-gguf` | Gemma 4 12B Instruct (GGUF Q4_K_M) — Heavyweight 16 GB RAM AI | 6.63 GB | ai |
| `llm-qwen35-9b-gguf` | Qwen 3.5 9B (GGUF Q4_K_M) — Strongest Tool-Calling 16 GB RAM AI | 5.29 GB | ai |
| `llm-qwen3-8b` | Offline LLM via Ollama - qwen3:8b | 5.20 GB | ai |
| `llm-pf-minicpm-o-45-gguf` | MiniCPM-o 4.5 Omnimodal Vision+Audio (PirateFace Top Stock #5 · Q4_K_M) | 4.68 GB | ai |
| `llm-gemma4-e4b-gguf` | Gemma 4 E4B Instruct (GGUF Q4_K_M) — Fast 16 GB RAM Sweet-Spot AI | 4.63 GB | ai |
| `img-z-image-turbo-gguf` | Z-Image-Turbo 6B (GGUF Q4_K_M · Apache-2.0 Low-VRAM Turbo Image Gen) | 3.59 GB | ai |
| `llm-gemma3-4b` | Offline LLM via Ollama - gemma3:4b | 3.40 GB | ai |
| `img-flux3-klein-gguf` | FLUX.3 Image Klein (GGUF Q4_0 · Photorealism & Multi-Image Editing) | 3.27 GB | ai |
| `llm-gemma4-e2b-gguf` | Gemma 4 E2B Instruct (GGUF Q4_K_M) — Latest Apache-2.0 Offline AI | 2.89 GB | ai |
| `llm-qwen35-4b-gguf` | Qwen 3.5 4B (GGUF Q4_K_M) — Direct Offline AI for 256 GB+ Kits | 2.55 GB | ai |
| `img-flux2-klein-4b-gguf` | FLUX.2 Klein 4B (GGUF Q4_K_M · Apache-2.0 Fast Photorealism) | 2.43 GB | ai |
| `llm-qwen3-vl-4b-gguf` | Qwen 3 VL 4B Instruct (Offline Vision VLM + FLUX.3 Text Encoder · Q4_K_M) | 2.33 GB | ai |
| `llm-qwen3-4b-2507-gguf` | Qwen 3 4B Instruct 2507 (LLM + Z-Image / FLUX.2 Text Encoder · Q4_K_M) | 2.33 GB | ai |
| `llm-pf-llama32-3b-uncensored-gguf` | Llama 3.2 3B Uncensored (PirateFace Fast Uncensored #5 · Q4_K_M) | 1.88 GB | ai |
| `llm-qwen35-2b-gguf` | Qwen 3.5 2B (GGUF Q4_K_M) — Direct Offline AI for 64 GB+ Kits | 1.19 GB | ai |
| `stt-whisper-large-v3-turbo-gguf` | Whisper Large-v3-Turbo Q5_0 Multilingual STT Model (GGML 574 MB) | 0.57 GB | ai |
| `img-siglip2-text-onnx` | SigLIP2 Base Patch16-224 Text Encoder (ONNX INT8 · Offline Image Search) | 283.0 MB | ai |
| `stt-whisper-base-en-gguf` | Whisper Base English Speech-to-Text Model (GGML 148 MB) | 148.0 MB | ai |
| `tts-piper-en-ryan-high` | Piper Offline Voice — en_US Ryan High (ONNX 121 MB) | 120.8 MB | ai |
| `tts-piper-en-lessac-high` | Piper Offline Voice — en_US Lessac High (ONNX 114 MB) | 113.9 MB | ai |
| `img-siglip2-vision-onnx` | SigLIP2 Base Patch16-224 Vision Encoder (ONNX INT8 · Offline Image Search) | 95.0 MB | ai |
| `tts-piper-en-amy-medium` | Piper Offline Voice — en_US Amy Medium (ONNX 63 MB) | 63.2 MB | ai |
| `img-siglip2-tokenizer-json` | SigLIP2 Base Patch16-224 Tokenizer (tokenizer.json · Offline Image Search) | 34.4 MB | ai |
| `gutenberg-mul` | Project Gutenberg - all languages (ZIM) | 236.00 GB | books |
| `gutenberg-en` | Project Gutenberg - all English books (ZIM, with covers) | 206.00 GB | books |
| `open-library-dump` | Open Library full data dump (editions, works, authors) | 18.38 GB | books |
| `gutenberg-txt-zip` | Project Gutenberg - all plain-text books (single zip) | 11.33 GB | books |
| `african-storybook` | African Storybook — Multilingual Illustrated Children's Literacy Library (ZIM) | 8.10 GB | books |
| `onemorelibrary-mul` | OneMoreLibrary — Multilingual Public-Domain Classic Books (ZIM) | 6.40 GB | books |
| `mutopia` | Mutopia Project (public-domain sheet music) | 6.20 GB | books |
| `onemorelibrary` | One More Library (free public-domain books) | 3.70 GB | books |
| `wikisource-en` | Wikisource English (public-domain source texts), no images | 3.60 GB | books |
| `prunelle-interactive-books` | Prunelle — Accessible Interactive Books Collection (EN, ZIM) | 376.4 MB | books |
| `gutenberg-catalog` | Project Gutenberg catalog (CSV + RDF metadata) | 0.01 GB | books |
| `gutenberg-rsync` | Project Gutenberg rsync mirror (raw collection, all formats) | app-managed / varies | books |
| `khan-academy-zim` | Khan Academy English (videos + exercises, ZIM) | 168.00 GB | education |
| `ted-mul` | TED talks - all (multi-language subtitles, video ZIM) | 85.00 GB | education |
| `kolibri-khan` | Kolibri (Learning Equality) + Khan Academy English channel | 61.00 GB | education |
| `crashcourse` | Crash Course (all series, video ZIM) | 23.00 GB | education |
| `openstax` | OpenStax peer-reviewed CC-BY textbooks (auto-syncable STEM, medical & humanities PDFs) | 8.50 GB | education |
| `wikibooks-en-maxi` | Wikibooks English, with images | 4.40 GB | education |
| `libretexts-human` | LibreTexts Humanities — Open University Textbooks (History, Philosophy, Literature & Writing, ZIM) | 4.10 GB | education |
| `open-textbook-library` | Open Textbook Library — Peer-Reviewed Open College Textbooks (Univ. of Minnesota OEN, ZIM) | 3.10 GB | education |
| `libretexts-bio` | LibreTexts Biology | 2.10 GB | education |
| `wikiversity-en` | Wikiversity English (learning resources) | 2.00 GB | education |
| `libretexts-chem` | LibreTexts Chemistry | 2.00 GB | education |
| `libretexts-socialsci` | LibreTexts Social Sciences — Open University Textbooks (Economics, Psychology & Sociology, ZIM) | 1.90 GB | education |
| `milne-open-textbooks` | Milne Open Textbooks (SUNY) | 1.50 GB | education |
| `libretexts-geo` | LibreTexts Geosciences | 1.10 GB | education |
| `libretexts-biz` | LibreTexts Business — Open University Textbooks (Accounting, Finance & Management, ZIM) | 0.78 GB | education |
| `libretexts-math` | LibreTexts Mathematics | 0.77 GB | education |
| `libretexts-eng` | LibreTexts Engineering | 0.63 GB | education |
| `libretexts-phys` | LibreTexts Physics | 0.52 GB | education |
| `libretexts-k12` | LibreTexts K-12 | 0.34 GB | education |
| `libretexts-stats` | LibreTexts Statistics — Open University Textbooks (Probability & Biostatistics, ZIM) | 216.0 MB | education |
| `phet-en` | PhET interactive science & math simulations (English) | 0.11 GB | education |
| `vikidia-en` | Vikidia English (encyclopedia for 8-13 year olds) | 0.07 GB | education |
| `audio-fsi-languages` | Foreign Service Institute (FSI) Spoken Language Audio Courses (49 PD Courses) | 30.00 GB | language |
| `wiktionary-en` | Wiktionary English (dictionary + thesaurus, all languages defined in English) | 14.00 GB | language |
| `argos-translate` | Argos Translate offline translation models (~100 language pairs) | 1.00 GB | language |
| `wiktionary-en-simple` | Simple English Wiktionary | 0.03 GB | language |
| `mapterhorn-terrain` | Mapterhorn global terrain (Terrarium RGB elevation tiles, PMTiles, planet z0-12) | 355.58 GB | maps |
| `protomaps-planet` | Protomaps basemap - whole planet vector tiles (PMTiles, z0-15) | 130.90 GB | maps |
| `osm-planet-pbf` | OpenStreetMap full planet (PBF) | 96.21 GB | maps |
| `photon-planet` | Photon geocoder planet database (ready-to-run search index for OSM) | 59.30 GB | maps |
| `geofabrik-north-america` | Geofabrik OSM extract - North America (PBF) | 18.20 GB | maps |
| `organic-maps` | Organic Maps app + offline regions (phone/desktop) | 2.00 GB | maps |
| `osmand-maps` | OsmAnd app + offline maps (.obf), contour lines, Wikipedia/Wikivoyage plugins | 1.00 GB | maps |
| `noaa-enc` | NOAA Electronic Navigational Charts - all US ENCs (S-57) | 0.74 GB | maps |
| `natural-earth-vector` | Natural Earth vector (all scales, all themes) | 0.59 GB | maps |
| `openstreetmap-wiki` | OpenStreetMap Wiki (mapping/tagging docs) | 0.50 GB | maps |
| `geonames` | GeoNames gazetteer (allCountries + cities + alternate names) | 0.39 GB | maps |
| `natural-earth-quickstart` | Natural Earth quick start kit (incl. raster shaded relief) | 0.22 GB | maps |
| `borden-institute-medical` | Borden Institute — U.S. Army Emergency Trauma, Surgery & Clinical Textbooks (ZIM) | 5.70 GB | medical |
| `wikimed-mdwiki` | WikiMed / MDWiki medical encyclopedia (offline medical reference) | 2.10 GB | medical |
| `medlineplus` | MedlinePlus (US NLM consumer health) | 1.80 GB | medical |
| `wikipedia-en-medicine-maxi` | Wikipedia English - Medicine subset (WikiProject Medicine), with images | 1.70 GB | medical |
| `libretexts-med` | LibreTexts Medicine | 1.10 GB | medical |
| `quickguides-medicine` | Quick Guides for Medicine (videos) | 0.49 GB | medical |
| `hesperian-health-guides` | Hesperian Health Guides (HealthWiki — Where There Is No Doctor, Midwives, Dentist & Environmental Health) | 0.35 GB | medical |
| `cdc-travel` | CDC Travelers' Health (wwwnc.cdc.gov) | 0.17 GB | medical |
| `librepathology` | Libre Pathology | 0.07 GB | medical |
| `zimgit-medicine` | Medicine survival collection (zimgit) | 0.07 GB | medical |
| `military-medicine` | FAS military medicine manuals | 0.06 GB | medical |
| `nhs-medicines` | NHS A-Z of medicines | 15.3 MB | medical |
| `who-essential-medicines` | WHO Model List of Essential Medicines (23rd List, Adult PDF) | 0.9 MB | medical |
| `who-essential-medicines-children` | WHO Model List of Essential Medicines for Children (9th List, Pediatric PDF) | 0.6 MB | medical |
| `wikipedia-en-maxi` | Wikipedia English - full, with images (maxi) | 119.00 GB | reference |
| `wikidata-json` | Wikidata full entity dump (JSON, bz2) | 97.40 GB | reference |
| `enwiki-dump-articles` | English Wikipedia raw XML dump (pages-articles-multistream, current revisions) | 27.13 GB | reference |
| `wikivoyage-en` | Wikivoyage English (travel guide) | 1.00 GB | reference |
| `wikiquote-en` | Wikiquote English | 0.93 GB | reference |
| `world-factbook` | CIA World Factbook - final edition (discontinued 4 Feb 2026) | 0.38 GB | reference |
| `internet-encyclopedia-philosophy` | Internet Encyclopedia of Philosophy | 0.12 GB | reference |
| `ia-folkscanomy-science` | Internet Archive — Folkscanomy Science (Foundational Chemistry, Physics & Metallurgy) | 20.00 GB | science |
| `apod` | NASA Astronomy Picture of the Day archive | 16.00 GB | science |
| `wikispecies` | Wikispecies (taxonomy of life), no images | 1.60 GB | science |
| `stellarium` | Stellarium planetarium + star catalogs | 0.50 GB | science |
| `columbia-stacks-math` | Columbia Stacks Project — Graduate Algebraic Geometry Reference (ZIM) | 154.1 MB | science |
| `planetmath` | PlanetMath — Collaborative Open Mathematics Encyclopedia (ZIM) | 22.0 MB | science |
| `3d-thingi10k-stl` | Thingi10K — 10,000 3D-Printable STL Meshes Archive (Hugging Face) | 8.96 GB | software |
| `ubuntu-2604-desktop-iso` | Ubuntu 26.04 LTS Desktop Live/Install ISO (amd64) | 6.04 GB | software |
| `xubuntu-2604-iso` | Xubuntu 26.04 LTS (Lightweight Xfce Desktop ISO, amd64) | 4.83 GB | software |
| `debian-dvd-iso` | Debian install ISO (netinst + DVD-1) | 4.00 GB | software |
| `lubuntu-2604-iso` | Lubuntu 26.04 LTS (Ultra-Light LXQt Desktop ISO, amd64) | 3.66 GB | software |
| `debian-live-xfce-iso` | Debian Live Xfce ISO (amd64 Hybrid Bootable) | 3.58 GB | software |
| `linuxmint-xfce-iso` | Linux Mint 22.3 Xfce Edition (64-bit Live ISO) | 2.83 GB | software |
| `ubuntu-2604-server-iso` | Ubuntu 26.04 LTS Live Server ISO (amd64) | 2.73 GB | software |
| `tails-iso` | Tails Portable Amnesic Live Linux ISO (amd64) | 1.77 GB | software |
| `systemrescue-iso` | SystemRescue Live Recovery ISO (amd64) | 1.35 GB | software |
| `void-linux-xfce-iso` | Void Linux Xfce Live ISO (x86_64 · Non-Systemd Lightweight) | 1.35 GB | software |
| `archlinux-iso` | Arch Linux Live/Install ISO (x86_64) | 1.24 GB | software |
| `3d-kicad-packages3d` | KiCad Official 3D Electronic Component Models (STEP / WRL Library) | 1.10 GB | software |
| `minicpm-o-45-vision-mmproj` | MiniCPM-o 4.5 Vision Projector (MiniCPM-o-4_5-vision-F16.gguf) | 1.02 GB | software |
| `kicad-windows` | KiCad PCB Schematic & Layout EDA Suite — Windows (x64) | 0.91 GB | software |
| `3d-thingi10k-renderings` | Thingi10K — Preview PNG Renderings for All 10,000 3D Models | 0.76 GB | software |
| `freecad-linux-appimage` | FreeCAD Parametric 3D CAD Modeler — Linux (x86_64 AppImage) | 0.71 GB | software |
| `qgis-windows` | QGIS Geographic Information System — Windows (x64 MSI) | 0.59 GB | software |
| `freecad-macos-arm64` | FreeCAD Parametric 3D CAD Modeler — macOS (Apple Silicon DMG) | 0.56 GB | software |
| `haos-generic-x86-64` | Home Assistant OS — Generic x86-64 Bare-Metal Image | 0.50 GB | software |
| `kiwix-apps` | Kiwix reader apps (desktop AppImage/Windows/macOS, Android APK) | 0.50 GB | software |
| `haos-ova-qcow2` | Home Assistant OS — Virtual Machine Image (KVM / Proxmox QCOW2) | 508.5 MB | software |
| `freecad-windows` | FreeCAD Parametric 3D CAD Modeler — Windows (x64 Installer) | 451.8 MB | software |
| `qwen3-vl-4b-mmproj` | Qwen 3 VL 4B Vision Projector (mmproj-Qwen3VL-4B-Instruct-Q8_0.gguf) | 454.0 MB | software |
| `calibre-macos` | Calibre eBook Library & Converter — macOS (Universal DMG) | 419.1 MB | software |
| `blender-windows` | Blender 5.3 3D Creation Suite — Windows (x64 MSI) | 383.6 MB | software |
| `libreoffice-windows` | LibreOffice Full Office Suite — Windows (x64 MSI) | 376.3 MB | software |
| `joplin-windows` | Joplin Offline Markdown Note-Taking — Windows (Setup EXE) | 368.9 MB | software |
| `orcaslicer-macos` | OrcaSlicer 3D Printer Slicer — macOS (Universal DMG) | 359.7 MB | software |
| `haos-rpi5-64` | Home Assistant OS — Raspberry Pi 5 (64-bit) Image | 342.2 MB | software |
| `flux2-vae-safetensors` | FLUX.2 / FLUX.3 Shared VAE (flux2-vae.safetensors · Ungated) | 336.2 MB | software |
| `z-image-vae-safetensors` | Z-Image-Turbo / FLUX.1 Shared VAE (ae.safetensors · Ungated) | 335.3 MB | software |
| `haos-rpi4-64` | Home Assistant OS — Raspberry Pi 4 (64-bit) Image | 332.1 MB | software |
| `pocketpal-ai-apk` | PocketPal AI Android APK (Offline Local GGUF LLM Runner — Gemma / Qwen / Llama) | 304.9 MB | software |
| `libreoffice-macos-arm64` | LibreOffice Full Office Suite — macOS (Apple Silicon DMG) | 300.7 MB | software |
| `calibre-windows` | Calibre eBook Library & Converter — Windows (64-bit MSI) | 296.9 MB | software |
| `tinycore-coreplus-iso` | Tiny Core Linux CorePlus ISO (Ultra-Tiny RAM-Bootable Linux) | 287.3 MB | software |
| `calibre-linux` | Calibre eBook Library & Converter — Linux (x86_64 TXZ) | 249.7 MB | software |
| `kdenlive-linux-appimage` | Kdenlive Non-Linear Video Editor — Linux (x86_64 AppImage) | 214.3 MB | software |
| `joplin-macos-arm64` | Joplin Offline Markdown Note-Taking — macOS (Apple Silicon DMG) | 212.1 MB | software |
| `joplin-linux-appimage` | Joplin Offline Markdown Note-Taking — Linux (AppImage) | 207.4 MB | software |
| `ffmpeg-windows` | FFmpeg Static GPL Builds — Windows (x64 ZIP) | 206.2 MB | software |
| `orcaslicer-windows` | OrcaSlicer 3D Printer Slicer — Windows (x64 Portable ZIP) | 202.1 MB | software |
| `orcaslicer-linux-appimage` | OrcaSlicer 3D Printer Slicer — Linux (x86_64 AppImage) | 201.2 MB | software |
| `vscodium-linux` | VSCodium Telemetry-Free Code Editor — Linux (x86_64 AppImage) | 194.7 MB | software |
| `obs-studio-windows` | OBS Studio Screen Recording & Capture — Windows (x64 Installer) | 193.8 MB | software |
| `gimp-windows` | GIMP 3.2 GNU Image Manipulation Program — Windows (x64) | 185.8 MB | software |
| `vscodium-windows` | VSCodium Telemetry-Free Code Editor — Windows (x64 MSI) | 186.1 MB | software |
| `prusaslicer-macos` | PrusaSlicer 3D Printer Slicer — macOS (Universal DMG) | 153.9 MB | software |
| `kdenlive-windows` | Kdenlive Non-Linear Video Editor — Windows (Standalone EXE) | 134.7 MB | software |
| `librera-android-apk` | Librera Reader FOSS — Android Universal APK (PDF/EPUB/DjVu) | 128.5 MB | software |
| `hermes-agent-src` | Hermes Agent (NousResearch/hermes-agent · Autonomous Agent Framework) | 117.0 MB | software |
| `termux-android-apk` | Termux Linux Terminal Environment — Android Universal APK | 117.8 MB | software |
| `maid-ai-apk` | Maid AI Android APK (Compact llama.cpp + Hexagon NPU Local GGUF Chat) | 93.3 MB | software |
| `librecad-macos` | LibreCAD 2D CAD Drafting — macOS (Apple Silicon DMG) | 99.5 MB | software |
| `wireshark-windows` | Wireshark Network Protocol Analyzer — Windows (x64 Installer) | 98.6 MB | software |
| `prusaslicer-windows` | PrusaSlicer 3D Printer Slicer — Windows (x64 Setup) | 96.7 MB | software |
| `audacity-macos` | Audacity Multi-Track Audio Editor — macOS (Universal DMG) | 92.0 MB | software |
| `firefox-esr-windows` | Mozilla Firefox ESR (Extended Support) — Windows (x64) | 90.2 MB | software |
| `thunderbird-windows` | Mozilla Thunderbird Offline Email & Calendar — Windows (x64) | 90.0 MB | software |
| `opencpn-macos` | OpenCPN Offline Marine Navigation & ENC Chartplotter — macOS (Universal PKG) | 83.2 MB | software |
| `librecad-windows` | LibreCAD 2D Architectural & Mechanical CAD Drafting — Windows (x64 Installer) | 84.8 MB | software |
| `librecad-linux` | LibreCAD 2D CAD Drafting — Linux (x86_64 AppImage) | 84.7 MB | software |
| `home-assistant-android-minimal` | Home Assistant Companion — Android FOSS Minimal APK | 78.2 MB | software |
| `git-windows` | Git for Windows (64-bit Installer + Git Bash) | 75.2 MB | software |
| `audacity-linux-appimage` | Audacity Multi-Track Audio Editor — Linux (x86_64 AppImage) | 73.7 MB | software |
| `keepassxc-windows` | KeePassXC Offline Password Manager — Windows (x64 MSI) | 69.4 MB | software |
| `ffmpeg-linux` | FFmpeg Static GPL Builds — Linux (x64 TAR.XZ) | 64.8 MB | software |
| `sdrplusplus-android-apk` | SDR++ Software Defined Radio — Android APK (USB-OTG RTL-SDR) | 63.8 MB | software |
| `home-assistant-core` | Home Assistant Core — Source & Release Tracker | 0.05 GB | software |
| `keepassxc-linux-appimage` | KeePassXC Offline Password Manager — Linux (x86_64 AppImage) | 52.1 MB | software |
| `briar-android-apk` | Briar Peer-to-Peer Bluetooth/Wi-Fi/Tor Messenger — Android APK | 50.7 MB | software |
| `sd-cpp-linux-vulkan` | stable-diffusion.cpp — Linux x86_64 Vulkan | 48.9 MB | software |
| `vlc-android-apk` | VLC Media Player — Android (arm64-v8a APK) | 49.6 MB | software |
| `audacity-windows` | Audacity Multi-Track Audio Editor — Windows (x64 MSI) | 49.8 MB | software |
| `sd-cpp-macos-arm64` | stable-diffusion.cpp — macOS Apple Silicon (Metal arm64) | 48.8 MB | software |
| `keepassxc-macos-arm64` | KeePassXC Offline Password Manager — macOS (Apple Silicon DMG) | 47.3 MB | software |
| `vlc-windows` | VLC Media Player — Windows (64-bit Installer) | 46.3 MB | software |
| `gpg4win-windows` | Gpg4win (GnuPG + Kleopatra OpenPGP) — Windows | 44.8 MB | software |
| `veracrypt-windows` | VeraCrypt Disk & Container Encryption — Windows (Setup EXE) | 44.5 MB | software |
| `meshtastic-android-apk` | Meshtastic Off-Grid LoRa Mesh Messenger — Android FOSS APK | 41.8 MB | software |
| `opencpn-windows` | OpenCPN Offline Marine Navigation & ENC Chartplotter — Windows (Installer) | 39.4 MB | software |
| `openscad-linux-appimage` | OpenSCAD Scriptable Solid 3D CAD — Linux (x86_64 AppImage) | 40.8 MB | software |
| `kiwix-tools` | kiwix-tools (kiwix-serve, kiwix-manage) Linux static build | 35.6 MB | software |
| `sd-cpp-windows-vulkan` | stable-diffusion.cpp — Windows x64 Vulkan (Intel/AMD/NVIDIA GPU) | 33.0 MB | software |
| `python-windows` | Python 3.14 Offline Installer — Windows (amd64) | 33.5 MB | software |
| `3d-bosl2-openscad` | BOSL2 OpenSCAD Parametric Mechanical Parts Library (Gears, Threads, Fasteners) | 0.03 GB | software |
| `llama-cpp-windows` | llama.cpp Offline AI Runtime (llama-server & llama-cli) — Windows x64 CPU | 27.8 MB | software |
| `handbrake-windows` | HandBrake Video Transcoder — Windows (x64 Installer) | 26.8 MB | software |
| `testdisk-windows` | TestDisk & PhotoRec Partition/File Recovery — Windows (x64 ZIP) | 27.4 MB | software |
| `piper-tts-windows` | Piper Neural Text-to-Speech Engine (Windows x64 ZIP) | 0.03 GB | software |
| `piper-tts-linux` | Piper Neural Text-to-Speech Engine (Linux x86_64 tar.gz) | 0.03 GB | software |
| `piper-tts-macos-arm64` | Piper Neural Text-to-Speech Engine (macOS Apple Silicon tar.gz) | 0.03 GB | software |
| `llama-cpp-linux` | llama.cpp Offline AI Runtime (llama-server & llama-cli) — Linux x64 CPU | 24.8 MB | software |
| `openscad-windows` | OpenSCAD Scriptable Solid 3D CAD — Windows (x64 Installer) | 21.9 MB | software |
| `sd-cpp-windows-cpu` | stable-diffusion.cpp — Windows x64 CPU Fallback | 20.7 MB | software |
| `sqlitebrowser-windows` | DB Browser for SQLite — Windows (x64 MSI) | 19.9 MB | software |
| `caddy-windows` | Caddy HTTPS Reverse Proxy & Local CA — Windows (amd64 ZIP) | 18.4 MB | software |
| `caddy-linux` | Caddy HTTPS Reverse Proxy & Local CA — Linux (amd64 TAR.GZ) | 18.0 MB | software |
| `caddy-macos-x64` | Caddy HTTPS Reverse Proxy & Local CA — macOS (Intel amd64 TAR.GZ) | 18.5 MB | software |
| `kiwix-tools-windows` | kiwix-tools (kiwix-serve, kiwix-manage) Windows x86_64 | 18.4 MB | software |
| `pmtiles-cli-windows` | pmtiles CLI (go-pmtiles) Windows x86_64 - extract/serve/verify PMTiles | 17.8 MB | software |
| `llama-cpp-macos-arm64` | llama.cpp Offline AI Runtime (llama-server & llama-cli) — macOS Apple Silicon (Metal) | 17.9 MB | software |
| `pmtiles-cli-macos-x64` | pmtiles CLI (go-pmtiles) macOS Intel (x86_64) - extract/serve/verify PMTiles | 18.1 MB | software |
| `caddy-macos-arm64` | Caddy HTTPS Reverse Proxy & Local CA — macOS (Apple Silicon TAR.GZ) | 17.2 MB | software |
| `pmtiles-cli` | pmtiles CLI (go-pmtiles) Linux x86_64 - extract/serve/verify PMTiles | 17.4 MB | software |
| `pmtiles-cli-macos-arm64` | pmtiles CLI (go-pmtiles) macOS Apple Silicon (arm64) - extract/serve/verify PMTiles | 16.0 MB | software |
| `keepassdx-android-apk` | KeePassDX Libre — Android Offline Password Vault APK | 16.4 MB | software |
| `whisper-cpp-windows` | whisper.cpp Offline Speech-to-Text Engine (Windows x64 ZIP) | 0.01 GB | software |
| `whisper-cpp-linux` | whisper.cpp Offline Speech-to-Text Engine (Linux x64 tar.gz) | 0.01 GB | software |
| `syncthing-windows` | Syncthing Peer-to-Peer LAN Folder Sync — Windows (amd64 ZIP) | 14.6 MB | software |
| `veracrypt-linux-appimage` | VeraCrypt Disk & Container Encryption — Linux (x86_64 AppImage) | 13.8 MB | software |
| `syncthing-linux` | Syncthing Peer-to-Peer LAN Folder Sync — Linux (amd64 TAR.GZ) | 14.4 MB | software |
| `llama-cpp-macos-x64` | llama.cpp Offline AI Runtime (llama-server & llama-cli) — macOS Intel x64 | 12.9 MB | software |
| `fdroid-android-apk` | F-Droid Open-Source Android App Store Client APK | 12.8 MB | software |
| `kiwix-tools-macos` | kiwix-tools (kiwix-serve, kiwix-manage) macOS x86_64 (Intel + Rosetta 2) | 10.7 MB | software |
| `sumatrapdf-windows` | SumatraPDF Fast Offline PDF/EPUB/DjVu Reader — Windows (x64) | 11.1 MB | software |
| `3d-gridfinity-openscad` | Gridfinity Extended — Parametric Modular Storage & Workshop Organizers | 0.01 GB | software |
| `sdrplusplus-windows` | SDR++ Cross-Platform Software Defined Radio — Windows (x64 ZIP) | 8.5 MB | software |
| `mkcert-windows` | mkcert Zero-Config Local CA & TLS Cert Generator — Windows (amd64 EXE) | 4.9 MB | software |
| `mkcert-linux` | mkcert Zero-Config Local CA & TLS Cert Generator — Linux (amd64) | 4.8 MB | software |
| `mkcert-macos-arm64` | mkcert Zero-Config Local CA & TLS Cert Generator — macOS (Apple Silicon) | 5.2 MB | software |
| `multipar-windows` | MultiPar PAR2 Archive Repair & Bit-Rot Recovery — Windows | 2.9 MB | software |
| `aria2-windows` | aria2c Multi-Protocol Downloader & BitTorrent Engine — Windows x64 | 2.5 MB | software |
| `sdrplusplus-linux` | SDR++ Cross-Platform Software Defined Radio — Linux (Debian amd64 DEB) | 2.2 MB | software |
| `7zip-windows` | 7-Zip Universal Archiver — Windows (x64 Installer) | 1.7 MB | software |
| `rufus-windows` | Rufus Bootable USB & OS Image Flasher — Windows (Portable EXE) | 2.0 MB | software |
| `7zip-linux` | 7-Zip Universal Archiver — Linux (x64 TAR.XZ) | 1.6 MB | software |
| `par2cmdline-linux` | par2cmdline PAR2 Integrity & Repair CLI — Linux (amd64 ZIP) | 1.2 MB | software |
| `okv-android-apk` | Offline Knowledge Vault Android Companion APK (USB-C Auto-Detect, SQLite FTS5 & LAN Hotspot) | 0.5 MB | software |
| `survivorlibrary` | Survivor Library (pre-industrial how-to books) | 205.00 GB | survival |
| `trex-field-manual-vault-full-torrent` | T.REX ARMS Field Manual Vault — Full Archive Torrent (66 GB PDFs + 41 GB EPUBs + MD + PAR2) | 111.74 GB | survival |
| `trex-field-manual-vault-zim` | T.REX ARMS Field Manual Vault — 6,472 U.S. Military Manuals (Kiwix ZIM) | 20.29 GB | survival |
| `ia-folkscanomy-culinary` | Internet Archive — Folkscanomy Culinary Arts (Canning, Fermentation & Preservation) | 18.00 GB | survival |
| `ia-folkscanomy-agriculture` | Internet Archive — Folkscanomy Agriculture (Crops, Soil, Livestock & Homesteading) | 12.00 GB | survival |
| `armypubs` | US Army publications (field manuals, ATPs, TMs - public release) | 7.70 GB | survival |
| `ifixit` | iFixit repair guides (English) | 4.00 GB | survival |
| `lrnselfreliance` | Learn Self Reliance (videos) | 3.70 GB | survival |
| `ready-gov` | Ready.gov (FEMA emergency preparedness) | 1.90 GB | survival |
| `trueprepper` | TruePrepper (preparedness articles) | 1.30 GB | survival |
| `energypedia` | Energypedia (off-grid / renewable energy) | 0.74 GB | survival |
| `trex-field-manual-vault-md` | T.REX ARMS Field Manual Vault — Full Markdown Text Bundle for AI/RAG (ZIP) | 0.73 GB | survival |
| `lowtech-magazine` | Low-tech Magazine (solar site) | 0.65 GB | survival |
| `zimgit-post-disaster` | Post-disaster resources collection (zimgit) | 0.60 GB | survival |
| `appropedia` | Appropedia (sustainability & appropriate technology) | 0.54 GB | survival |
| `cd3wd` | CD3WD (developing-world appropriate technology docs) | 0.53 GB | survival |
| `libretexts-workforce` | LibreTexts Workforce (trades: welding, HVAC, electrical...) | 0.48 GB | survival |
| `beready-uk` | UK Be Ready (government preparedness) | 0.15 GB | survival |
| `gardenology` | Gardenology plant encyclopedia | 0.10 GB | survival |
| `zimgit-food-preparation` | Food preparation & preservation collection (zimgit) | 0.09 GB | survival |
| `zimgit-knots` | Knots collection (zimgit) | 0.03 GB | survival |
| `based-cooking` | Based.Cooking (recipes) | 0.02 GB | survival |
| `zimgit-water` | Water treatment collection (zimgit) | 0.02 GB | survival |
| `usda-2015` | USDA Complete Guide to Home Canning (2015) | 0.02 GB | survival |
| `publicdomainrecipes` | Public Domain Recipes | 0.02 GB | survival |
| `wikipedia-en-knots` | Wikipedia English - knots subset | 0.01 GB | survival |
| `trex-field-manual-vault-citations` | T.REX ARMS Field Manual Vault — Citation Map RDF (159k Cross-References) & index.csv | 5.7 MB | survival |
| `se-stackoverflow` | Stack Exchange - stackoverflow.com | 107.00 GB | tech |
| `stackexchange-data-dump` | Stack Exchange data dump (all sites, XML 7z) - community re-release | 99.00 GB | tech |
| `ia-folkscanomy-electronics` | Internet Archive — Folkscanomy Electronics (Circuits, Ham Radio & Repair Manuals Subset) | 25.00 GB | tech |
| `cheatography` | Cheatography cheat sheets | 11.00 GB | tech |
| `se-math` | Stack Exchange - math.stackexchange.com | 6.90 GB | tech |
| `se-electronics` | Stack Exchange - electronics.stackexchange.com | 4.00 GB | tech |
| `se-superuser` | Stack Exchange - superuser.com | 3.70 GB | tech |
| `python-docs` | docs.python.org (full official Python docs) | 3.60 GB | tech |
| `se-askubuntu` | Stack Exchange - askubuntu.com | 2.60 GB | tech |
| `se-diy` | Stack Exchange - diy.stackexchange.com | 1.90 GB | tech |
| `se-physics` | Stack Exchange - physics.stackexchange.com | 1.70 GB | tech |
| `se-serverfault` | Stack Exchange - serverfault.com | 1.50 GB | tech |
| `se-unix` | Stack Exchange - unix.stackexchange.com | 1.20 GB | tech |
| `se-gardening` | Stack Exchange - gardening.stackexchange.com | 0.87 GB | tech |
| `mdn` | MDN Web Docs (developer.mozilla.org) | 0.55 GB | tech |
| `openwrt` | OpenWrt docs | 0.48 GB | tech |
| `se-bicycles` | Stack Exchange - bicycles.stackexchange.com | 0.47 GB | tech |
| `se-chemistry` | Stack Exchange - chemistry.stackexchange.com | 0.39 GB | tech |
| `se-mechanics` | Stack Exchange - mechanics.stackexchange.com | 0.32 GB | tech |
| `se-cooking` | Stack Exchange - cooking.stackexchange.com | 0.22 GB | tech |
| `mankier` | ManKier man pages | 0.17 GB | tech |
| `se-outdoors` | Stack Exchange - outdoors.stackexchange.com | 0.13 GB | tech |
| `gentoo-wiki` | Gentoo Wiki | 0.09 GB | tech |
| `se-ham` | Stack Exchange - ham.stackexchange.com | 0.07 GB | tech |
| `se-medicalsciences` | Stack Exchange - medicalsciences.stackexchange.com | 0.06 GB | tech |
| `archwiki` | ArchWiki | 0.04 GB | tech |
| `devdocs-man` | DevDocs - man | 0.03 GB | tech |
| `se-sustainability` | Stack Exchange - sustainability.stackexchange.com | 0.03 GB | tech |
| `freecodecamp` | freeCodeCamp curriculum | 0.01 GB | tech |
| `devdocs-rust` | DevDocs - rust | 0.01 GB | tech |
| `devdocs-python` | DevDocs - python | 0.00 GB | tech |
| `devdocs-css` | DevDocs - css | 0.00 GB | tech |
| `devdocs-sqlite` | DevDocs - sqlite | 0.00 GB | tech |
| `devdocs-javascript` | DevDocs - javascript | 0.00 GB | tech |
| `devdocs-html` | DevDocs - html | 0.00 GB | tech |
| `devdocs-docker` | DevDocs - docker | 0.00 GB | tech |
| `devdocs-go` | DevDocs - go | 0.00 GB | tech |
| `devdocs-postgresql` | DevDocs - postgresql | 0.00 GB | tech |
| `devdocs-bash` | DevDocs - bash | 0.00 GB | tech |
| `devdocs-c` | DevDocs - c | 0.00 GB | tech |
| `devdocs-git` | DevDocs - git | 0.00 GB | tech |

## Expedition Vault kit - 8 TB

Complete multi-terabyte civilization & AI vault: all 4 TB archives plus Copernicus 30 m global DEM, full Debian offline package mirror, all Geofabrik continents, T.REX ARMS Field Manual Vault (all formats: ZIM + Markdown + PDFs + EPUBs), PirateFace Top-5 Stock & Top-5 Uncensored GGUFs, Hermes Agent + offline image search (SigLIP2) & local image generation (FLUX.3 Klein, FLUX.2 Klein, Z-Image-Turbo, Qwen-Image-2.1), visual/medical/STEM video ZIMs, multilingual Wikipedias, and Linux/recovery ISOs.

**371 items, 7063.3 GB** (catalog sizes; leave 10% headroom for updates).

| id | item | size | category |
|---|---|---|---|
| `llm-pf-qwen4-35b-a3b-gguf` | Qwen 4 35B-A3B MoE (PirateFace Top Stock #1 · UD-Q4_K_M) | 22.04 GB | ai |
| `llm-pf-muse-glimmer-30b-gguf` | Muse Glimmer 30B (PirateFace Top Seeded Stock #4 · UD-Q5_K_M) | 17.87 GB | ai |
| `llm-pf-ornith15-35b-abliterated-gguf` | Ornith 1.5 35B-A3B Abliterated MoE (PirateFace Top Uncensored #2 · UD-IQ4_XS) | 17.40 GB | ai |
| `llm-gemma4-26b-a4b-gguf` | Gemma 4 26B-A4B Instruct MoE (GGUF UD-Q4_K_M) — Flagship Archive AI | 15.78 GB | ai |
| `llm-pf-gemma4-26b-abliterated-gguf` | Huihui Gemma 4 26B-A4B Abliterated MoE (PirateFace Top Uncensored #3 · Q4_K_M) | 15.65 GB | ai |
| `llm-qwen35-27b-gguf` | Qwen 3.5 27B (GGUF Q4_K_M) — Flagship Dense Archive AI | 15.59 GB | ai |
| `llm-pf-inkling2-mini-gguf` | Inkling-2-Mini (PirateFace Featured Stock #2 · UD-Q4_K_M) | 15.47 GB | ai |
| `llm-pf-qwen38-27b-gguf` | Qwen 3.8 27B (PirateFace Top Lineage Stock #3 · UD-Q4_K_M) | 15.43 GB | ai |
| `llm-pf-inkling2-mini-uncensored-gguf` | Inkling-2-Mini Uncensored (PirateFace Top Uncensored #1 · AD-IQ4_XS) | 14.04 GB | ai |
| `llm-gpt-oss-20b` | Offline LLM via Ollama - gpt-oss:20b | 14.00 GB | ai |
| `llm-gpt-oss-20b-gguf` | gpt-oss 20B (GGUF Q4_K_M) — Direct Download MoE AI | 10.83 GB | ai |
| `llm-gemma3-12b` | Offline LLM via Ollama - gemma3:12b | 8.20 GB | ai |
| `llm-pf-gemma4-12b-heretic-abliterated-gguf` | Gemma 4 12B Heretic Abliterated (PirateFace Uncensored #4 · 16 GB RAM Q4_K_M) | 6.87 GB | ai |
| `llm-gemma4-12b-gguf` | Gemma 4 12B Instruct (GGUF Q4_K_M) — Heavyweight 16 GB RAM AI | 6.63 GB | ai |
| `llm-qwen35-9b-gguf` | Qwen 3.5 9B (GGUF Q4_K_M) — Strongest Tool-Calling 16 GB RAM AI | 5.29 GB | ai |
| `llm-qwen3-8b` | Offline LLM via Ollama - qwen3:8b | 5.20 GB | ai |
| `llm-pf-minicpm-o-45-gguf` | MiniCPM-o 4.5 Omnimodal Vision+Audio (PirateFace Top Stock #5 · Q4_K_M) | 4.68 GB | ai |
| `llm-gemma4-e4b-gguf` | Gemma 4 E4B Instruct (GGUF Q4_K_M) — Fast 16 GB RAM Sweet-Spot AI | 4.63 GB | ai |
| `img-qwen-image-21-turbo-gguf` | Qwen-Image-2.1-Turbo (GGUF Q4_K_M · Typography, Posters & Diagrams) | 3.91 GB | ai |
| `img-z-image-turbo-gguf` | Z-Image-Turbo 6B (GGUF Q4_K_M · Apache-2.0 Low-VRAM Turbo Image Gen) | 3.59 GB | ai |
| `llm-gemma3-4b` | Offline LLM via Ollama - gemma3:4b | 3.40 GB | ai |
| `img-flux3-klein-gguf` | FLUX.3 Image Klein (GGUF Q4_0 · Photorealism & Multi-Image Editing) | 3.27 GB | ai |
| `llm-gemma4-e2b-gguf` | Gemma 4 E2B Instruct (GGUF Q4_K_M) — Latest Apache-2.0 Offline AI | 2.89 GB | ai |
| `llm-qwen35-4b-gguf` | Qwen 3.5 4B (GGUF Q4_K_M) — Direct Offline AI for 256 GB+ Kits | 2.55 GB | ai |
| `img-flux2-klein-4b-gguf` | FLUX.2 Klein 4B (GGUF Q4_K_M · Apache-2.0 Fast Photorealism) | 2.43 GB | ai |
| `llm-qwen3-vl-4b-gguf` | Qwen 3 VL 4B Instruct (Offline Vision VLM + FLUX.3 Text Encoder · Q4_K_M) | 2.33 GB | ai |
| `llm-qwen3-4b-2507-gguf` | Qwen 3 4B Instruct 2507 (LLM + Z-Image / FLUX.2 Text Encoder · Q4_K_M) | 2.33 GB | ai |
| `llm-pf-llama32-3b-uncensored-gguf` | Llama 3.2 3B Uncensored (PirateFace Fast Uncensored #5 · Q4_K_M) | 1.88 GB | ai |
| `llm-qwen35-2b-gguf` | Qwen 3.5 2B (GGUF Q4_K_M) — Direct Offline AI for 64 GB+ Kits | 1.19 GB | ai |
| `stt-whisper-large-v3-turbo-gguf` | Whisper Large-v3-Turbo Q5_0 Multilingual STT Model (GGML 574 MB) | 0.57 GB | ai |
| `img-siglip2-text-onnx` | SigLIP2 Base Patch16-224 Text Encoder (ONNX INT8 · Offline Image Search) | 283.0 MB | ai |
| `stt-whisper-base-en-gguf` | Whisper Base English Speech-to-Text Model (GGML 148 MB) | 148.0 MB | ai |
| `tts-piper-en-ryan-high` | Piper Offline Voice — en_US Ryan High (ONNX 121 MB) | 120.8 MB | ai |
| `tts-piper-en-lessac-high` | Piper Offline Voice — en_US Lessac High (ONNX 114 MB) | 113.9 MB | ai |
| `img-siglip2-vision-onnx` | SigLIP2 Base Patch16-224 Vision Encoder (ONNX INT8 · Offline Image Search) | 95.0 MB | ai |
| `tts-piper-en-amy-medium` | Piper Offline Voice — en_US Amy Medium (ONNX 63 MB) | 63.2 MB | ai |
| `img-siglip2-tokenizer-json` | SigLIP2 Base Patch16-224 Tokenizer (tokenizer.json · Offline Image Search) | 34.4 MB | ai |
| `gutenberg-mul` | Project Gutenberg - all languages (ZIM) | 236.00 GB | books |
| `gutenberg-en` | Project Gutenberg - all English books (ZIM, with covers) | 206.00 GB | books |
| `librivox-curated-audio` | LibriVox Public-Domain Audiobooks — Curated Classics, History & Science (MP3/OGG) | 200.00 GB | books |
| `open-library-dump` | Open Library full data dump (editions, works, authors) | 18.38 GB | books |
| `gutenberg-txt-zip` | Project Gutenberg - all plain-text books (single zip) | 11.33 GB | books |
| `african-storybook` | African Storybook — Multilingual Illustrated Children's Literacy Library (ZIM) | 8.10 GB | books |
| `onemorelibrary-mul` | OneMoreLibrary — Multilingual Public-Domain Classic Books (ZIM) | 6.40 GB | books |
| `mutopia` | Mutopia Project (public-domain sheet music) | 6.20 GB | books |
| `onemorelibrary` | One More Library (free public-domain books) | 3.70 GB | books |
| `wikisource-en` | Wikisource English (public-domain source texts), no images | 3.60 GB | books |
| `prunelle-interactive-books` | Prunelle — Accessible Interactive Books Collection (EN, ZIM) | 376.4 MB | books |
| `gutenberg-catalog` | Project Gutenberg catalog (CSV + RDF metadata) | 0.01 GB | books |
| `gutenberg-rsync` | Project Gutenberg rsync mirror (raw collection, all formats) | app-managed / varies | books |
| `standard-ebooks` | Standard Ebooks (carefully typeset public-domain ebooks) | app-managed / varies | books |
| `mit-ocw-archive` | MIT OpenCourseWare — Complete Courseware Mirror (PDFs, Problem Sets & Lectures) | 220.00 GB | education |
| `khan-academy-zim` | Khan Academy English (videos + exercises, ZIM) | 168.00 GB | education |
| `ted-mul` | TED talks - all (multi-language subtitles, video ZIM) | 85.00 GB | education |
| `kolibri-khan` | Kolibri (Learning Equality) + Khan Academy English channel | 61.00 GB | education |
| `crashcourse` | Crash Course (all series, video ZIM) | 23.00 GB | education |
| `openstax` | OpenStax peer-reviewed CC-BY textbooks (auto-syncable STEM, medical & humanities PDFs) | 8.50 GB | education |
| `voa-learning-videos` | VOA Learning English — Video Education Series (ZIM) | 6.60 GB | education |
| `wikibooks-en-maxi` | Wikibooks English, with images | 4.40 GB | education |
| `libretexts-human` | LibreTexts Humanities — Open University Textbooks (History, Philosophy, Literature & Writing, ZIM) | 4.10 GB | education |
| `open-textbook-library` | Open Textbook Library — Peer-Reviewed Open College Textbooks (Univ. of Minnesota OEN, ZIM) | 3.10 GB | education |
| `libretexts-bio` | LibreTexts Biology | 2.10 GB | education |
| `wikiversity-en` | Wikiversity English (learning resources) | 2.00 GB | education |
| `libretexts-chem` | LibreTexts Chemistry | 2.00 GB | education |
| `libretexts-socialsci` | LibreTexts Social Sciences — Open University Textbooks (Economics, Psychology & Sociology, ZIM) | 1.90 GB | education |
| `milne-open-textbooks` | Milne Open Textbooks (SUNY) | 1.50 GB | education |
| `oer4schools-videos` | OER4Schools — Open Educational Video Curriculum (ZIM) | 1.15 GB | education |
| `libretexts-geo` | LibreTexts Geosciences | 1.10 GB | education |
| `libretexts-biz` | LibreTexts Business — Open University Textbooks (Accounting, Finance & Management, ZIM) | 0.78 GB | education |
| `libretexts-math` | LibreTexts Mathematics | 0.77 GB | education |
| `libretexts-eng` | LibreTexts Engineering | 0.63 GB | education |
| `libretexts-phys` | LibreTexts Physics | 0.52 GB | education |
| `blender-open-movies` | Blender Studio Open Movies — Creative Commons 3D Films (ZIM) | 441.5 MB | education |
| `libretexts-k12` | LibreTexts K-12 | 0.34 GB | education |
| `libretexts-stats` | LibreTexts Statistics — Open University Textbooks (Probability & Biostatistics, ZIM) | 216.0 MB | education |
| `phet-en` | PhET interactive science & math simulations (English) | 0.11 GB | education |
| `vikidia-en` | Vikidia English (encyclopedia for 8-13 year olds) | 0.07 GB | education |
| `audio-fsi-languages` | Foreign Service Institute (FSI) Spoken Language Audio Courses (49 PD Courses) | 30.00 GB | language |
| `wiktionary-en` | Wiktionary English (dictionary + thesaurus, all languages defined in English) | 14.00 GB | language |
| `argos-translate` | Argos Translate offline translation models (~100 language pairs) | 1.00 GB | language |
| `wiktionary-en-simple` | Simple English Wiktionary | 0.03 GB | language |
| `mapterhorn-terrain` | Mapterhorn global terrain (Terrarium RGB elevation tiles, PMTiles, planet z0-12) | 355.58 GB | maps |
| `usgs-topo-quads` | USGS US Topo & Historical Topographic Quadrangle Maps (GeoPDF / GeoTIFF) | 250.00 GB | maps |
| `protomaps-planet` | Protomaps basemap - whole planet vector tiles (PMTiles, z0-15) | 130.90 GB | maps |
| `osm-planet-pbf` | OpenStreetMap full planet (PBF) | 96.21 GB | maps |
| `photon-planet` | Photon geocoder planet database (ready-to-run search index for OSM) | 59.30 GB | maps |
| `geofabrik-europe` | Geofabrik OSM extract - Europe (PBF) | 33.20 GB | maps |
| `geofabrik-north-america` | Geofabrik OSM extract - North America (PBF) | 18.20 GB | maps |
| `geofabrik-asia` | Geofabrik OSM extract - Asia (PBF) | 15.40 GB | maps |
| `geofabrik-africa` | Geofabrik OSM extract - Africa (PBF) | 7.40 GB | maps |
| `geofabrik-south-america` | Geofabrik OSM extract - South America (PBF) | 3.90 GB | maps |
| `organic-maps` | Organic Maps app + offline regions (phone/desktop) | 2.00 GB | maps |
| `se-gis` | Stack Exchange — gis.stackexchange.com (ZIM) | 2.00 GB | maps |
| `geofabrik-australia-oceania` | Geofabrik OSM extract - Australia-Oceania (PBF) | 1.50 GB | maps |
| `osmand-maps` | OsmAnd app + offline maps (.obf), contour lines, Wikipedia/Wikivoyage plugins | 1.00 GB | maps |
| `geofabrik-central-america` | Geofabrik OSM extract - Central America (PBF) | 0.76 GB | maps |
| `noaa-enc` | NOAA Electronic Navigational Charts - all US ENCs (S-57) | 0.74 GB | maps |
| `natural-earth-vector` | Natural Earth vector (all scales, all themes) | 0.59 GB | maps |
| `openstreetmap-wiki` | OpenStreetMap Wiki (mapping/tagging docs) | 0.50 GB | maps |
| `geonames` | GeoNames gazetteer (allCountries + cities + alternate names) | 0.39 GB | maps |
| `natural-earth-quickstart` | Natural Earth quick start kit (incl. raster shaded relief) | 0.22 GB | maps |
| `osm-routing-osrm-valhalla-graphhopper` | Offline routing engines (OSRM / Valhalla / GraphHopper) - build from a Geofabrik extract | app-managed / varies | maps |
| `comaps` | CoMaps app + offline regions (community fork of Organic Maps) | app-managed / varies | maps |
| `faa-vfr-charts` | FAA VFR sectional / terminal area charts (GeoTIFF) | app-managed / varies | maps |
| `pubmed-central-oa` | PubMed Central (PMC) Open Access Biomedical Full-Text Bulk (S3 / FTP) | 450.00 GB | medical |
| `borden-institute-medical` | Borden Institute — U.S. Army Emergency Trauma, Surgery & Clinical Textbooks (ZIM) | 5.70 GB | medical |
| `wikimed-mdwiki` | WikiMed / MDWiki medical encyclopedia (offline medical reference) | 2.10 GB | medical |
| `medlineplus` | MedlinePlus (US NLM consumer health) | 1.80 GB | medical |
| `wikipedia-en-medicine-maxi` | Wikipedia English - Medicine subset (WikiProject Medicine), with images | 1.70 GB | medical |
| `skin-of-color-society` | Skin of Color Society — Clinical Dermatology Visual Reference (ZIM) | 1.31 GB | medical |
| `libretexts-med` | LibreTexts Medicine | 1.10 GB | medical |
| `genomics-education-videos` | NHS Genomics Education Programme — Video Library (ZIM) | 0.62 GB | medical |
| `quickguides-medicine` | Quick Guides for Medicine (videos) | 0.49 GB | medical |
| `hesperian-health-guides` | Hesperian Health Guides (HealthWiki — Where There Is No Doctor, Midwives, Dentist & Environmental Health) | 0.35 GB | medical |
| `cdc-travel` | CDC Travelers' Health (wwwnc.cdc.gov) | 0.17 GB | medical |
| `librepathology` | Libre Pathology | 0.07 GB | medical |
| `zimgit-medicine` | Medicine survival collection (zimgit) | 0.07 GB | medical |
| `military-medicine` | FAS military medicine manuals | 0.06 GB | medical |
| `nhs-medicines` | NHS A-Z of medicines | 15.3 MB | medical |
| `who-essential-medicines` | WHO Model List of Essential Medicines (23rd List, Adult PDF) | 0.9 MB | medical |
| `who-essential-medicines-children` | WHO Model List of Essential Medicines for Children (9th List, Pediatric PDF) | 0.6 MB | medical |
| `wikimedia-commons-visual-pack` | Wikimedia Commons Featured, Quality & Scientific Pictures Pack (Offline Image Search) | 180.00 GB | reference |
| `wikipedia-en-maxi` | Wikipedia English - full, with images (maxi) | 119.00 GB | reference |
| `wikidata-json` | Wikidata full entity dump (JSON, bz2) | 97.40 GB | reference |
| `enwiki-dump-articles` | English Wikipedia raw XML dump (pages-articles-multistream, current revisions) | 27.13 GB | reference |
| `wikivoyage-en` | Wikivoyage English (travel guide) | 1.00 GB | reference |
| `wikiquote-en` | Wikiquote English | 0.93 GB | reference |
| `world-factbook` | CIA World Factbook - final edition (discontinued 4 Feb 2026) | 0.38 GB | reference |
| `internet-encyclopedia-philosophy` | Internet Encyclopedia of Philosophy | 0.12 GB | reference |
| `arxiv-stem-subset` | arXiv Targeted CS / Physics / Math / Bio Bulk Subset (S3 / Kaggle) | 400.00 GB | science |
| `openalex-snapshot` | OpenAlex Global Scholarly Works & Citations Snapshot (AWS S3) | 380.00 GB | science |
| `smithsonian-open-access-media` | Smithsonian Open Access — CC0 Museum Specimens, Artifacts & 2D/3D Media (AWS S3) | 120.00 GB | science |
| `ia-folkscanomy-science` | Internet Archive — Folkscanomy Science (Foundational Chemistry, Physics & Metallurgy) | 20.00 GB | science |
| `audio-birdsong-nature` | Birdsong, Wildlife & Natural Soundscape Field Audio Archive | 20.00 GB | science |
| `apod` | NASA Astronomy Picture of the Day archive | 16.00 GB | science |
| `wikispecies-maxi` | Wikispecies Full Taxonomy of Life WITH Images (maxi ZIM) | 3.31 GB | science |
| `wikispecies` | Wikispecies (taxonomy of life), no images | 1.60 GB | science |
| `stellarium` | Stellarium planetarium + star catalogs | 0.50 GB | science |
| `se-biology` | Stack Exchange — biology.stackexchange.com (ZIM) | 424.0 MB | science |
| `se-space` | Stack Exchange — space.stackexchange.com (ZIM) | 399.0 MB | science |
| `se-astronomy` | Stack Exchange — astronomy.stackexchange.com (ZIM) | 197.0 MB | science |
| `columbia-stacks-math` | Columbia Stacks Project — Graduate Algebraic Geometry Reference (ZIM) | 154.1 MB | science |
| `se-earthscience` | Stack Exchange — earthscience.stackexchange.com (ZIM) | 133.0 MB | science |
| `planetmath` | PlanetMath — Collaborative Open Mathematics Encyclopedia (ZIM) | 22.0 MB | science |
| `debian-mirror` | Debian package mirror (amd64 + all + source) for offline installs | 1394.00 GB | software |
| `3d-objaverse-subset` | Objaverse Curated 3D Objects Subset (Hugging Face Creative Commons GLB) | 100.00 GB | software |
| `3d-polyhaven-cc0-models` | Poly Haven 3D Models — 522+ Studio-Grade CC0 Public-Domain Assets (API Sync) | 20.00 GB | software |
| `3d-thingi10k-stl` | Thingi10K — 10,000 3D-Printable STL Meshes Archive (Hugging Face) | 8.96 GB | software |
| `ubuntu-2404-desktop-iso` | Ubuntu 24.04 LTS Desktop Live/Install ISO (amd64) | 6.20 GB | software |
| `ubuntu-2604-desktop-iso` | Ubuntu 26.04 LTS Desktop Live/Install ISO (amd64) | 6.04 GB | software |
| `3d-freecad-library` | FreeCAD Community Parts Library (Mechanical, Structural, Fasteners & Plumbing CAD) | 5.35 GB | software |
| `xubuntu-2604-iso` | Xubuntu 26.04 LTS (Lightweight Xfce Desktop ISO, amd64) | 4.83 GB | software |
| `3d-nasa-resources` | NASA 3D Resources — Public-Domain Spacecraft, Rovers, Tools & Terrain (STL/OBJ/GLB) | 4.80 GB | software |
| `debian-dvd-iso` | Debian install ISO (netinst + DVD-1) | 4.00 GB | software |
| `ubuntu-2404-server-iso` | Ubuntu 24.04 LTS Live Server ISO (amd64) | 3.80 GB | software |
| `lubuntu-2604-iso` | Lubuntu 26.04 LTS (Ultra-Light LXQt Desktop ISO, amd64) | 3.66 GB | software |
| `debian-live-xfce-iso` | Debian Live Xfce ISO (amd64 Hybrid Bootable) | 3.58 GB | software |
| `linuxmint-xfce-iso` | Linux Mint 22.3 Xfce Edition (64-bit Live ISO) | 2.83 GB | software |
| `ubuntu-2604-server-iso` | Ubuntu 26.04 LTS Live Server ISO (amd64) | 2.73 GB | software |
| `mxlinux-xfce-iso` | MX Linux Xfce (64-bit Live ISO) | 2.30 GB | software |
| `3d-voron2-printer` | Voron 2.4 Open-Source CoreXY 3D Printer Full CAD, STLs & BOM | 2.10 GB | software |
| `antix-linux-iso` | antiX Linux Full (64-bit Ultra-Light Live ISO) | 1.80 GB | software |
| `tails-iso` | Tails Portable Amnesic Live Linux ISO (amd64) | 1.77 GB | software |
| `alpine-extended-iso` | Alpine Linux Extended ISO (x86_64 · Offline Rescue & Router OS) | 1.47 GB | software |
| `systemrescue-iso` | SystemRescue Live Recovery ISO (amd64) | 1.35 GB | software |
| `void-linux-xfce-iso` | Void Linux Xfce Live ISO (x86_64 · Non-Systemd Lightweight) | 1.35 GB | software |
| `archlinux-iso` | Arch Linux Live/Install ISO (x86_64) | 1.24 GB | software |
| `3d-kicad-packages3d` | KiCad Official 3D Electronic Component Models (STEP / WRL Library) | 1.10 GB | software |
| `minicpm-o-45-vision-mmproj` | MiniCPM-o 4.5 Vision Projector (MiniCPM-o-4_5-vision-F16.gguf) | 1.02 GB | software |
| `kicad-windows` | KiCad PCB Schematic & Layout EDA Suite — Windows (x64) | 0.91 GB | software |
| `3d-thingi10k-renderings` | Thingi10K — Preview PNG Renderings for All 10,000 3D Models | 0.76 GB | software |
| `freecad-linux-appimage` | FreeCAD Parametric 3D CAD Modeler — Linux (x86_64 AppImage) | 0.71 GB | software |
| `qgis-windows` | QGIS Geographic Information System — Windows (x64 MSI) | 0.59 GB | software |
| `freecad-macos-arm64` | FreeCAD Parametric 3D CAD Modeler — macOS (Apple Silicon DMG) | 0.56 GB | software |
| `haos-generic-x86-64` | Home Assistant OS — Generic x86-64 Bare-Metal Image | 0.50 GB | software |
| `kiwix-apps` | Kiwix reader apps (desktop AppImage/Windows/macOS, Android APK) | 0.50 GB | software |
| `haos-ova-qcow2` | Home Assistant OS — Virtual Machine Image (KVM / Proxmox QCOW2) | 508.5 MB | software |
| `freecad-windows` | FreeCAD Parametric 3D CAD Modeler — Windows (x64 Installer) | 451.8 MB | software |
| `qwen3-vl-4b-mmproj` | Qwen 3 VL 4B Vision Projector (mmproj-Qwen3VL-4B-Instruct-Q8_0.gguf) | 454.0 MB | software |
| `sd-cpp-windows-cuda12` | stable-diffusion.cpp — Windows x64 NVIDIA CUDA 12 | 450.3 MB | software |
| `calibre-macos` | Calibre eBook Library & Converter — macOS (Universal DMG) | 419.1 MB | software |
| `blender-linux` | Blender 5.3 3D Creation Suite — Linux (x64 TAR.XZ) | 405.9 MB | software |
| `blender-windows` | Blender 5.3 3D Creation Suite — Windows (x64 MSI) | 383.6 MB | software |
| `libreoffice-windows` | LibreOffice Full Office Suite — Windows (x64 MSI) | 376.3 MB | software |
| `joplin-windows` | Joplin Offline Markdown Note-Taking — Windows (Setup EXE) | 368.9 MB | software |
| `blender-macos-arm64` | Blender 5.3 3D Creation Suite — macOS (Apple Silicon DMG) | 359.9 MB | software |
| `orcaslicer-macos` | OrcaSlicer 3D Printer Slicer — macOS (Universal DMG) | 359.7 MB | software |
| `haos-rpi5-64` | Home Assistant OS — Raspberry Pi 5 (64-bit) Image | 342.2 MB | software |
| `flux2-vae-safetensors` | FLUX.2 / FLUX.3 Shared VAE (flux2-vae.safetensors · Ungated) | 336.2 MB | software |
| `z-image-vae-safetensors` | Z-Image-Turbo / FLUX.1 Shared VAE (ae.safetensors · Ungated) | 335.3 MB | software |
| `haos-rpi4-64` | Home Assistant OS — Raspberry Pi 4 (64-bit) Image | 332.1 MB | software |
| `pocketpal-ai-apk` | PocketPal AI Android APK (Offline Local GGUF LLM Runner — Gemma / Qwen / Llama) | 304.9 MB | software |
| `libreoffice-macos-arm64` | LibreOffice Full Office Suite — macOS (Apple Silicon DMG) | 300.7 MB | software |
| `calibre-windows` | Calibre eBook Library & Converter — Windows (64-bit MSI) | 296.9 MB | software |
| `tinycore-coreplus-iso` | Tiny Core Linux CorePlus ISO (Ultra-Tiny RAM-Bootable Linux) | 287.3 MB | software |
| `qwen-image-vae-safetensors` | Qwen-Image-2.1 Shared VAE (qwen_image_vae.safetensors · Ungated) | 254.0 MB | software |
| `calibre-linux` | Calibre eBook Library & Converter — Linux (x86_64 TXZ) | 249.7 MB | software |
| `kdenlive-linux-appimage` | Kdenlive Non-Linear Video Editor — Linux (x86_64 AppImage) | 214.3 MB | software |
| `joplin-macos-arm64` | Joplin Offline Markdown Note-Taking — macOS (Apple Silicon DMG) | 212.1 MB | software |
| `obs-studio-macos` | OBS Studio Screen Recording & Capture — macOS (Apple Silicon DMG) | 209.6 MB | software |
| `joplin-linux-appimage` | Joplin Offline Markdown Note-Taking — Linux (AppImage) | 207.4 MB | software |
| `ffmpeg-windows` | FFmpeg Static GPL Builds — Windows (x64 ZIP) | 206.2 MB | software |
| `orcaslicer-windows` | OrcaSlicer 3D Printer Slicer — Windows (x64 Portable ZIP) | 202.1 MB | software |
| `orcaslicer-linux-appimage` | OrcaSlicer 3D Printer Slicer — Linux (x86_64 AppImage) | 201.2 MB | software |
| `vscodium-linux` | VSCodium Telemetry-Free Code Editor — Linux (x86_64 AppImage) | 194.7 MB | software |
| `obs-studio-windows` | OBS Studio Screen Recording & Capture — Windows (x64 Installer) | 193.8 MB | software |
| `gimp-windows` | GIMP 3.2 GNU Image Manipulation Program — Windows (x64) | 185.8 MB | software |
| `vscodium-windows` | VSCodium Telemetry-Free Code Editor — Windows (x64 MSI) | 186.1 MB | software |
| `prusaslicer-macos` | PrusaSlicer 3D Printer Slicer — macOS (Universal DMG) | 153.9 MB | software |
| `kdenlive-windows` | Kdenlive Non-Linear Video Editor — Windows (Standalone EXE) | 134.7 MB | software |
| `librera-android-apk` | Librera Reader FOSS — Android Universal APK (PDF/EPUB/DjVu) | 128.5 MB | software |
| `inkscape-windows` | Inkscape Vector Graphics Editor — Windows (Reference Link) | 0.12 GB | software |
| `hermes-agent-src` | Hermes Agent (NousResearch/hermes-agent · Autonomous Agent Framework) | 117.0 MB | software |
| `termux-android-apk` | Termux Linux Terminal Environment — Android Universal APK | 117.8 MB | software |
| `maid-ai-apk` | Maid AI Android APK (Compact llama.cpp + Hexagon NPU Local GGUF Chat) | 93.3 MB | software |
| `librecad-macos` | LibreCAD 2D CAD Drafting — macOS (Apple Silicon DMG) | 99.5 MB | software |
| `wireshark-windows` | Wireshark Network Protocol Analyzer — Windows (x64 Installer) | 98.6 MB | software |
| `prusaslicer-windows` | PrusaSlicer 3D Printer Slicer — Windows (x64 Setup) | 96.7 MB | software |
| `audacity-macos` | Audacity Multi-Track Audio Editor — macOS (Universal DMG) | 92.0 MB | software |
| `firefox-esr-windows` | Mozilla Firefox ESR (Extended Support) — Windows (x64) | 90.2 MB | software |
| `thunderbird-windows` | Mozilla Thunderbird Offline Email & Calendar — Windows (x64) | 90.0 MB | software |
| `opencpn-macos` | OpenCPN Offline Marine Navigation & ENC Chartplotter — macOS (Universal PKG) | 83.2 MB | software |
| `librecad-windows` | LibreCAD 2D Architectural & Mechanical CAD Drafting — Windows (x64 Installer) | 84.8 MB | software |
| `librecad-linux` | LibreCAD 2D CAD Drafting — Linux (x86_64 AppImage) | 84.7 MB | software |
| `home-assistant-android-minimal` | Home Assistant Companion — Android FOSS Minimal APK | 78.2 MB | software |
| `git-windows` | Git for Windows (64-bit Installer + Git Bash) | 75.2 MB | software |
| `audacity-linux-appimage` | Audacity Multi-Track Audio Editor — Linux (x86_64 AppImage) | 73.7 MB | software |
| `keepassxc-windows` | KeePassXC Offline Password Manager — Windows (x64 MSI) | 69.4 MB | software |
| `ffmpeg-linux` | FFmpeg Static GPL Builds — Linux (x64 TAR.XZ) | 64.8 MB | software |
| `sdrplusplus-android-apk` | SDR++ Software Defined Radio — Android APK (USB-OTG RTL-SDR) | 63.8 MB | software |
| `home-assistant-core` | Home Assistant Core — Source & Release Tracker | 0.05 GB | software |
| `keepassxc-linux-appimage` | KeePassXC Offline Password Manager — Linux (x86_64 AppImage) | 52.1 MB | software |
| `briar-android-apk` | Briar Peer-to-Peer Bluetooth/Wi-Fi/Tor Messenger — Android APK | 50.7 MB | software |
| `sd-cpp-linux-vulkan` | stable-diffusion.cpp — Linux x86_64 Vulkan | 48.9 MB | software |
| `vlc-android-apk` | VLC Media Player — Android (arm64-v8a APK) | 49.6 MB | software |
| `audacity-windows` | Audacity Multi-Track Audio Editor — Windows (x64 MSI) | 49.8 MB | software |
| `sd-cpp-macos-arm64` | stable-diffusion.cpp — macOS Apple Silicon (Metal arm64) | 48.8 MB | software |
| `keepassxc-macos-arm64` | KeePassXC Offline Password Manager — macOS (Apple Silicon DMG) | 47.3 MB | software |
| `vlc-windows` | VLC Media Player — Windows (64-bit Installer) | 46.3 MB | software |
| `gpg4win-windows` | Gpg4win (GnuPG + Kleopatra OpenPGP) — Windows | 44.8 MB | software |
| `veracrypt-windows` | VeraCrypt Disk & Container Encryption — Windows (Setup EXE) | 44.5 MB | software |
| `meshtastic-android-apk` | Meshtastic Off-Grid LoRa Mesh Messenger — Android FOSS APK | 41.8 MB | software |
| `opencpn-windows` | OpenCPN Offline Marine Navigation & ENC Chartplotter — Windows (Installer) | 39.4 MB | software |
| `openscad-linux-appimage` | OpenSCAD Scriptable Solid 3D CAD — Linux (x86_64 AppImage) | 40.8 MB | software |
| `kiwix-tools` | kiwix-tools (kiwix-serve, kiwix-manage) Linux static build | 35.6 MB | software |
| `sd-cpp-windows-vulkan` | stable-diffusion.cpp — Windows x64 Vulkan (Intel/AMD/NVIDIA GPU) | 33.0 MB | software |
| `python-windows` | Python 3.14 Offline Installer — Windows (amd64) | 33.5 MB | software |
| `3d-bosl2-openscad` | BOSL2 OpenSCAD Parametric Mechanical Parts Library (Gears, Threads, Fasteners) | 0.03 GB | software |
| `llama-cpp-windows` | llama.cpp Offline AI Runtime (llama-server & llama-cli) — Windows x64 CPU | 27.8 MB | software |
| `handbrake-windows` | HandBrake Video Transcoder — Windows (x64 Installer) | 26.8 MB | software |
| `testdisk-windows` | TestDisk & PhotoRec Partition/File Recovery — Windows (x64 ZIP) | 27.4 MB | software |
| `piper-tts-windows` | Piper Neural Text-to-Speech Engine (Windows x64 ZIP) | 0.03 GB | software |
| `piper-tts-linux` | Piper Neural Text-to-Speech Engine (Linux x86_64 tar.gz) | 0.03 GB | software |
| `piper-tts-macos-arm64` | Piper Neural Text-to-Speech Engine (macOS Apple Silicon tar.gz) | 0.03 GB | software |
| `llama-cpp-linux` | llama.cpp Offline AI Runtime (llama-server & llama-cli) — Linux x64 CPU | 24.8 MB | software |
| `openscad-windows` | OpenSCAD Scriptable Solid 3D CAD — Windows (x64 Installer) | 21.9 MB | software |
| `chirp-radio-reference` | CHIRP Amateur/GMRS Radio Programming Tool (Reference Link) | 0.02 GB | software |
| `sd-cpp-windows-cpu` | stable-diffusion.cpp — Windows x64 CPU Fallback | 20.7 MB | software |
| `ventoy-linux` | Ventoy Multi-Boot USB Creator — Linux | 20.3 MB | software |
| `sqlitebrowser-windows` | DB Browser for SQLite — Windows (x64 MSI) | 19.9 MB | software |
| `caddy-windows` | Caddy HTTPS Reverse Proxy & Local CA — Windows (amd64 ZIP) | 18.4 MB | software |
| `caddy-linux` | Caddy HTTPS Reverse Proxy & Local CA — Linux (amd64 TAR.GZ) | 18.0 MB | software |
| `caddy-macos-x64` | Caddy HTTPS Reverse Proxy & Local CA — macOS (Intel amd64 TAR.GZ) | 18.5 MB | software |
| `kiwix-tools-windows` | kiwix-tools (kiwix-serve, kiwix-manage) Windows x86_64 | 18.4 MB | software |
| `pmtiles-cli-windows` | pmtiles CLI (go-pmtiles) Windows x86_64 - extract/serve/verify PMTiles | 17.8 MB | software |
| `llama-cpp-macos-arm64` | llama.cpp Offline AI Runtime (llama-server & llama-cli) — macOS Apple Silicon (Metal) | 17.9 MB | software |
| `pmtiles-cli-macos-x64` | pmtiles CLI (go-pmtiles) macOS Intel (x86_64) - extract/serve/verify PMTiles | 18.1 MB | software |
| `caddy-macos-arm64` | Caddy HTTPS Reverse Proxy & Local CA — macOS (Apple Silicon TAR.GZ) | 17.2 MB | software |
| `pmtiles-cli` | pmtiles CLI (go-pmtiles) Linux x86_64 - extract/serve/verify PMTiles | 17.4 MB | software |
| `ventoy-windows` | Ventoy Multi-Boot USB Creator — Windows | 16.6 MB | software |
| `pmtiles-cli-macos-arm64` | pmtiles CLI (go-pmtiles) macOS Apple Silicon (arm64) - extract/serve/verify PMTiles | 16.0 MB | software |
| `keepassdx-android-apk` | KeePassDX Libre — Android Offline Password Vault APK | 16.4 MB | software |
| `whisper-cpp-windows` | whisper.cpp Offline Speech-to-Text Engine (Windows x64 ZIP) | 0.01 GB | software |
| `whisper-cpp-linux` | whisper.cpp Offline Speech-to-Text Engine (Linux x64 tar.gz) | 0.01 GB | software |
| `syncthing-windows` | Syncthing Peer-to-Peer LAN Folder Sync — Windows (amd64 ZIP) | 14.6 MB | software |
| `veracrypt-linux-appimage` | VeraCrypt Disk & Container Encryption — Linux (x86_64 AppImage) | 13.8 MB | software |
| `syncthing-linux` | Syncthing Peer-to-Peer LAN Folder Sync — Linux (amd64 TAR.GZ) | 14.4 MB | software |
| `llama-cpp-macos-x64` | llama.cpp Offline AI Runtime (llama-server & llama-cli) — macOS Intel x64 | 12.9 MB | software |
| `fdroid-android-apk` | F-Droid Open-Source Android App Store Client APK | 12.8 MB | software |
| `kiwix-tools-macos` | kiwix-tools (kiwix-serve, kiwix-manage) macOS x86_64 (Intel + Rosetta 2) | 10.7 MB | software |
| `sumatrapdf-windows` | SumatraPDF Fast Offline PDF/EPUB/DjVu Reader — Windows (x64) | 11.1 MB | software |
| `3d-gridfinity-openscad` | Gridfinity Extended — Parametric Modular Storage & Workshop Organizers | 0.01 GB | software |
| `sdrplusplus-windows` | SDR++ Cross-Platform Software Defined Radio — Windows (x64 ZIP) | 8.5 MB | software |
| `mkcert-windows` | mkcert Zero-Config Local CA & TLS Cert Generator — Windows (amd64 EXE) | 4.9 MB | software |
| `mkcert-linux` | mkcert Zero-Config Local CA & TLS Cert Generator — Linux (amd64) | 4.8 MB | software |
| `mkcert-macos-arm64` | mkcert Zero-Config Local CA & TLS Cert Generator — macOS (Apple Silicon) | 5.2 MB | software |
| `multipar-windows` | MultiPar PAR2 Archive Repair & Bit-Rot Recovery — Windows | 2.9 MB | software |
| `aria2-windows` | aria2c Multi-Protocol Downloader & BitTorrent Engine — Windows x64 | 2.5 MB | software |
| `sdrplusplus-linux` | SDR++ Cross-Platform Software Defined Radio — Linux (Debian amd64 DEB) | 2.2 MB | software |
| `7zip-windows` | 7-Zip Universal Archiver — Windows (x64 Installer) | 1.7 MB | software |
| `rufus-windows` | Rufus Bootable USB & OS Image Flasher — Windows (Portable EXE) | 2.0 MB | software |
| `7zip-linux` | 7-Zip Universal Archiver — Linux (x64 TAR.XZ) | 1.6 MB | software |
| `par2cmdline-linux` | par2cmdline PAR2 Integrity & Repair CLI — Linux (amd64 ZIP) | 1.2 MB | software |
| `okv-android-apk` | Offline Knowledge Vault Android Companion APK (USB-C Auto-Detect, SQLite FTS5 & LAN Hotspot) | 0.5 MB | software |
| `survivorlibrary` | Survivor Library (pre-industrial how-to books) | 205.00 GB | survival |
| `trex-field-manual-vault-full-torrent` | T.REX ARMS Field Manual Vault — Full Archive Torrent (66 GB PDFs + 41 GB EPUBs + MD + PAR2) | 111.74 GB | survival |
| `ia-usda-nal` | Internet Archive — USDA National Agricultural Library Public-Domain Bulletins (Subset) | 55.00 GB | survival |
| `ia-manuals-automotive` | Internet Archive — Automotive & Engine Service Manuals (Curated Open Subset) | 40.00 GB | survival |
| `trex-field-manual-vault-zim` | T.REX ARMS Field Manual Vault — 6,472 U.S. Military Manuals (Kiwix ZIM) | 20.29 GB | survival |
| `ia-folkscanomy-culinary` | Internet Archive — Folkscanomy Culinary Arts (Canning, Fermentation & Preservation) | 18.00 GB | survival |
| `ia-folkscanomy-agriculture` | Internet Archive — Folkscanomy Agriculture (Crops, Soil, Livestock & Homesteading) | 12.00 GB | survival |
| `armypubs` | US Army publications (field manuals, ATPs, TMs - public release) | 7.70 GB | survival |
| `ifixit` | iFixit repair guides (English) | 4.00 GB | survival |
| `lrnselfreliance` | Learn Self Reliance (videos) | 3.70 GB | survival |
| `ready-gov` | Ready.gov (FEMA emergency preparedness) | 1.90 GB | survival |
| `trueprepper` | TruePrepper (preparedness articles) | 1.30 GB | survival |
| `energypedia` | Energypedia (off-grid / renewable energy) | 0.74 GB | survival |
| `trex-field-manual-vault-md` | T.REX ARMS Field Manual Vault — Full Markdown Text Bundle for AI/RAG (ZIP) | 0.73 GB | survival |
| `lowtech-magazine` | Low-tech Magazine (solar site) | 0.65 GB | survival |
| `zimgit-post-disaster` | Post-disaster resources collection (zimgit) | 0.60 GB | survival |
| `appropedia` | Appropedia (sustainability & appropriate technology) | 0.54 GB | survival |
| `cd3wd` | CD3WD (developing-world appropriate technology docs) | 0.53 GB | survival |
| `libretexts-workforce` | LibreTexts Workforce (trades: welding, HVAC, electrical...) | 0.48 GB | survival |
| `beready-uk` | UK Be Ready (government preparedness) | 0.15 GB | survival |
| `gardenology` | Gardenology plant encyclopedia | 0.10 GB | survival |
| `se-woodworking` | Stack Exchange — woodworking.stackexchange.com (ZIM) | 107.0 MB | survival |
| `zimgit-food-preparation` | Food preparation & preservation collection (zimgit) | 0.09 GB | survival |
| `zimgit-knots` | Knots collection (zimgit) | 0.03 GB | survival |
| `based-cooking` | Based.Cooking (recipes) | 0.02 GB | survival |
| `zimgit-water` | Water treatment collection (zimgit) | 0.02 GB | survival |
| `usda-2015` | USDA Complete Guide to Home Canning (2015) | 0.02 GB | survival |
| `publicdomainrecipes` | Public Domain Recipes | 0.02 GB | survival |
| `wikipedia-en-knots` | Wikipedia English - knots subset | 0.01 GB | survival |
| `trex-field-manual-vault-citations` | T.REX ARMS Field Manual Vault — Citation Map RDF (159k Cross-References) & index.csv | 5.7 MB | survival |
| `pypi-github-dev-vault` | Offline Developer Vault — Top PyPI Wheels, Linux Toolchains & Top Open-Source Git Repos | 200.00 GB | tech |
| `se-stackoverflow` | Stack Exchange - stackoverflow.com | 107.00 GB | tech |
| `stackexchange-data-dump` | Stack Exchange data dump (all sites, XML 7z) - community re-release | 99.00 GB | tech |
| `ia-bitsavers` | Internet Archive — Bitsavers Hardware, IC Datasheets & Systems Manuals (Curated Subset) | 75.00 GB | tech |
| `ia-folkscanomy-electronics` | Internet Archive — Folkscanomy Electronics (Circuits, Ham Radio & Repair Manuals Subset) | 25.00 GB | tech |
| `cheatography` | Cheatography cheat sheets | 11.00 GB | tech |
| `se-math` | Stack Exchange - math.stackexchange.com | 6.90 GB | tech |
| `se-electronics` | Stack Exchange - electronics.stackexchange.com | 4.00 GB | tech |
| `se-superuser` | Stack Exchange - superuser.com | 3.70 GB | tech |
| `python-docs` | docs.python.org (full official Python docs) | 3.60 GB | tech |
| `se-askubuntu` | Stack Exchange - askubuntu.com | 2.60 GB | tech |
| `se-diy` | Stack Exchange - diy.stackexchange.com | 1.90 GB | tech |
| `se-physics` | Stack Exchange - physics.stackexchange.com | 1.70 GB | tech |
| `se-serverfault` | Stack Exchange - serverfault.com | 1.50 GB | tech |
| `se-unix` | Stack Exchange - unix.stackexchange.com | 1.20 GB | tech |
| `se-gardening` | Stack Exchange - gardening.stackexchange.com | 0.87 GB | tech |
| `mdn` | MDN Web Docs (developer.mozilla.org) | 0.55 GB | tech |
| `openwrt` | OpenWrt docs | 0.48 GB | tech |
| `se-aviation` | Stack Exchange — aviation.stackexchange.com (ZIM) | 510.0 MB | tech |
| `se-bicycles` | Stack Exchange - bicycles.stackexchange.com | 0.47 GB | tech |
| `se-security` | Stack Exchange — security.stackexchange.com (ZIM) | 439.0 MB | tech |
| `se-chemistry` | Stack Exchange - chemistry.stackexchange.com | 0.39 GB | tech |
| `se-mechanics` | Stack Exchange - mechanics.stackexchange.com | 0.32 GB | tech |
| `se-engineering` | Stack Exchange — engineering.stackexchange.com (ZIM) | 259.0 MB | tech |
| `se-robotics` | Stack Exchange — robotics.stackexchange.com (ZIM) | 243.0 MB | tech |
| `se-cooking` | Stack Exchange - cooking.stackexchange.com | 0.22 GB | tech |
| `mankier` | ManKier man pages | 0.17 GB | tech |
| `se-outdoors` | Stack Exchange - outdoors.stackexchange.com | 0.13 GB | tech |
| `gentoo-wiki` | Gentoo Wiki | 0.09 GB | tech |
| `se-ham` | Stack Exchange - ham.stackexchange.com | 0.07 GB | tech |
| `se-medicalsciences` | Stack Exchange - medicalsciences.stackexchange.com | 0.06 GB | tech |
| `archwiki` | ArchWiki | 0.04 GB | tech |
| `devdocs-man` | DevDocs - man | 0.03 GB | tech |
| `se-sustainability` | Stack Exchange - sustainability.stackexchange.com | 0.03 GB | tech |
| `freecodecamp` | freeCodeCamp curriculum | 0.01 GB | tech |
| `devdocs-rust` | DevDocs - rust | 0.01 GB | tech |
| `devdocs-python` | DevDocs - python | 0.00 GB | tech |
| `devdocs-css` | DevDocs - css | 0.00 GB | tech |
| `devdocs-sqlite` | DevDocs - sqlite | 0.00 GB | tech |
| `devdocs-javascript` | DevDocs - javascript | 0.00 GB | tech |
| `devdocs-html` | DevDocs - html | 0.00 GB | tech |
| `devdocs-docker` | DevDocs - docker | 0.00 GB | tech |
| `devdocs-go` | DevDocs - go | 0.00 GB | tech |
| `devdocs-postgresql` | DevDocs - postgresql | 0.00 GB | tech |
| `devdocs-bash` | DevDocs - bash | 0.00 GB | tech |
| `devdocs-c` | DevDocs - c | 0.00 GB | tech |
| `devdocs-git` | DevDocs - git | 0.00 GB | tech |
