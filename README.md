# Offline Knowledge Vault

**A guide, catalog and toolkit for keeping the world's free public knowledge usable for months or years without internet:** Wikipedia, maps, books, medicine, repair and survival manuals, textbooks, Q&A sites, developer docs, and the software you need to read them.

The repo holds **no datasets**. It holds:

- **[`catalog.yaml`](catalog.yaml)**: one machine-readable list of **175 sources**. Each entry records its URL, format, size, publisher snapshot cadence, when to pull it, checksum method, license and the date it was verified.
- **[`CATALOG.md`](CATALOG.md)**: the same catalog as readable tables, grouped by category.
- **[`KITS.md`](KITS.md)**: exact item lists and totals for the 2 GB grab-and-go kit and the 64 GB, 256 GB, 1 TB and 4 TB kits.
- **[`SCHEDULE.md`](SCHEDULE.md)**: how often each publisher releases snapshots, a month-by-month refresh calendar, and a checklist to run just before you go offline.
- **[`STATUS.md`](STATUS.md)**: a freshness report. GitHub Actions regenerates it every week by checking every publisher live.
- **[`scripts/okv.py`](scripts/okv.py)**: one CLI. It plans disk usage, downloads with resume, verifies checksums, reports which local copies are stale, and builds a Kiwix library.
- **[`docs/`](docs/)**: how to serve and search everything offline, maps, hardware, integrity, and licensing.

> Verified live against the publishers' own listings on **2026-12-07**. Anything we could not confirm is marked *unverified* in the catalog. No numbers are invented.

---

## Quick start

```bash
git clone https://github.com/maximusmaximus/offline-knowledge-vault && cd offline-knowledge-vault
pip install pyyaml                       # the only dependency (or: apt install python3-yaml)

python3 scripts/okv.py list --kit 2gb    # what's in the 2 GB grab-and-go kit (smallest)
python3 scripts/okv.py plan --kit 2gb      # exact-byte total vs a 2 GB drive
python3 scripts/okv.py list --tier 64     # what's in the pocket kit
python3 scripts/okv.py plan --tier 256 --disk-gb 256   # will it fit?
python3 scripts/okv.py check             # newest snapshot of every source, live
python3 scripts/okv.py download --tier 256 --dest /mnt/vault --dry-run
python3 scripts/okv.py download --tier 256 --dest /mnt/vault          # resumable; verifies sha256/md5
python3 scripts/okv.py check --tier 256 --local /mnt/vault            # what's stale on MY disk?
python3 scripts/okv.py library --dest /mnt/vault                      # build library.xml
kiwix-serve --port 8080 --library /mnt/vault/library.xml              # search all ZIMs in one browser tab
```

Shell wrappers live in `scripts/` too (`download.sh`, `check-updates.sh`, `plan.sh`). Install `aria2c` if you can. The downloader then uses Kiwix Metalinks, pulling from several mirrors at once and checking pieces as they arrive. Without it, the downloader falls back to `wget -c` or `curl -C -`.

## How it stays searchable and manageable

| Need | Tool | Doc |
|---|---|---|
| Full-text search across every ZIM (Wikipedia, Stack Exchange, medical, manuals...) in one web UI on the LAN | `kiwix-serve --library library.xml` | [docs/search-and-serve.md](docs/search-and-serve.md) |
| Read on a phone or laptop with no server | Kiwix Android, iOS or desktop | same |
| Offline navigation and address search on a phone | Organic Maps / CoMaps / OsmAnd | [docs/maps.md](docs/maps.md) |
| Browser map of the whole planet from one file | Protomaps PMTiles + `pmtiles serve` + MapLibre | same |
| Search PDFs, EPUBs and text dumps | Recoll (GUI) or `ripgrep-all` | [docs/search-and-serve.md](docs/search-and-serve.md) |
| What do I have, and what's out of date? | `okv.py check --local DIR` reads `.okv-state.json` | [docs/integrity.md](docs/integrity.md) |

## Storage kits

| Kit | Items | Total | Highlights |
|---|---|---|---|
| **2 GB** grab-and-go | 17 | **1.553 GB** (exact bytes: 1,552,691,823; 0.447 GB free on a 2 GB drive) | Wikipedia EN top ~50k articles, intro only (297 MB); Wikipedia medicine subset, intro only (174 MB); Wikivoyage nopic (273 MB); Simple English Wiktionary (31 MB); first-aid/medical set (CDC travel, zimgit medicine, military medicine, NHS medicines: 331 MB); water, food preservation, USDA canning, knots, ScoutWiki, Restarters repair (210 MB); one example Organic Maps region (74 MB); Kiwix Android + Organic Maps APKs (165 MB) |
| **64 GB** pocket | 64 | **47.9 GB** | Wikipedia EN *mini* (13 GB), WikiMed, the Wikipedia medicine subset, MedlinePlus, CDC, iFixit, Wikivoyage, post-disaster/water/food/knots collections, USDA canning guide, Ready.gov, Appropedia, CD3WD, LibreTexts trades, PhET, practical Stack Exchange sites, DevDocs, ArchWiki, the CIA Factbook (final edition), maps of your state (Geofabrik + Organic Maps + OsmAnd + Protomaps extract), Natural Earth, reader apps |
| **256 GB** household | 92 | **216.2 GB** | Adds Wikipedia EN *maxi* with images (119 GB), Wiktionary EN (14 GB), Wikibooks, Wikiquote, Wikisource, Wikiversity, Wikispecies, LibreTexts, US Army publications, more Stack Exchange, GeoNames, NOAA charts, Gemma 3 4B LLM, Debian DVD |
| **1 TB** library | 109 | **813 GB** | Adds Project Gutenberg EN (206 GB), Stack Overflow (107 GB), Khan Academy via Kolibri (~61 GB), the Protomaps planet basemap (140 GB), the North America OSM extract, Python docs, more LLMs |
| **4 TB+** archive | 129 | **2.32 TB** | Adds the OSM planet PBF, Wikidata JSON, the enwiki XML dump, Mapterhorn global terrain (356 GB), the Photon planet geocoder, Gutenberg in all languages, TED (85 GB), Survivor Library (205 GB), the Stack Exchange data dump, Khan ZIM, Crash Course, APOD. About 1.3 TB is left free for a filtered Debian mirror or Copernicus DEM tiles for your continent |

Full item-by-item lists are in **[KITS.md](KITS.md)**. Totals for the 64 GB+ kits are catalog sizes (GiB-style); the 2 GB kit uses exact byte sizes.

### The 2 GB grab-and-go kit

```bash
python3 scripts/okv.py plan --kit 2gb                 # exact-byte total and free space on a 2 GB drive
python3 scripts/okv.py download --kit 2gb --dest /media/usb --dry-run
python3 scripts/okv.py download --kit 2gb --dest /media/usb
```
`--kit` and `--tier` are the same option; both accept `2gb`, `64`, `256`, `1tb`, `4tb`.

- **What's inside (17 items, 1.553 GB decimal):** see the table at the top of [KITS.md](KITS.md). Every size was rechecked with a 1-byte range request on 2026-12-07.
- **Readers:** install `software/org.kiwix.kiwixmobile.standalone-4.0.1.apk` (Kiwix for Android, universal) and open the `.zim` files from the stick or copy them to the phone. On a computer, use Kiwix Desktop or `kiwix-serve` (the 64 GB+ kits carry `kiwix-tools`; it is left out of the 2 GB kit to save ~22 MB, but fits in the spare space if you want it).
- **Map:** install `software/OrganicMaps-...apk`, then copy `maps/US_California_Sacramento_Sacramento.mwm` into Organic Maps' maps folder, or download your region in the app. **The Sacramento file is an example. Replace it with your own region** by editing `check.file` of `organic-maps-region-example` in `catalog.yaml` (file names are listed at https://omaps.webfreak.org/maps/).
- **Swap list** (sizes on 2026-12-07): CIA World Factbook final edition 407 MB (kit would become 1.960 GB), Appropedia 582 MB (2.137 GB, does not fit), post-disaster collection 615 MB, Wikipedia medicine *nopic* 1.05 GB, iFixit 3.3 GB, WikiMed 2.1 GB, Ready.gov 1.9 GB. Whole-California Organic Maps = 1.14 GB in 12 files. Small single-file US states: Delaware 30.6 MB, Hawaii 33.5 MB, Rhode Island 42.0 MB, Vermont 44.0 MB.
- **Budget:** 0.447 GB (22%) stays free on a 2 GB (decimal) drive. That covers formatting overhead and one small update, but not a second copy of the largest file.

Swap the example region (California) for your own in `catalog.yaml`. For non-English languages, add the matching `wikipedia_<lang>_all_*` ZIMs. Every language is in the same Kiwix directory.

## Master freshness table (headline sources)

*Cadence* is how often the publisher releases a new snapshot. *Pull* is our advice. *Seen* is the newest snapshot on 2026-12-07. All 175 sources are in [CATALOG.md](CATALOG.md), and this week's live values are in [STATUS.md](STATUS.md).

| Source | Publisher | Snapshot cadence | Seen (2026-12-07) | When to pull | Size | License |
|---|---|---|---|---|---|---|
| Wikipedia EN maxi (ZIM) | Kiwix/openZIM | Nominally **quarterly**. openZIM made quarterly the default for every recipe in Nov 2025, and big recipes can lag 6+ months (observed 2026-02 → 2026-08) | 2026-08 | Every new release; at least every 6 months; always in the final sync | 119 GB | CC BY-SA 4.0 |
| Wikipedia EN nopic / mini | Kiwix | Quarterly | 2026-06 / 2026-09 | Same | 49 / 13 GB | CC BY-SA 4.0 |
| Wikipedia topic ZIMs (medicine, history...) | Kiwix | Quarterly (observed 3-month spacing) | 2026-09 – 2026-11 | Same | 0.01–5 GB | CC BY-SA 4.0 |
| Wiktionary / Wikivoyage / Wikibooks / Wikisource / Wikiquote / Wikiversity | Kiwix | Quarterly | 2026-09 – 2026-11 | Same | 0.4–14 GB | CC BY-SA |
| WikiMed / MDWiki | Kiwix | Quarterly default (last 2025-11) | 2025-11 | Every release | 2.1 GB | CC BY-SA |
| Stack Exchange ZIMs | Kiwix | Quarterly (Stack Overflow observed 2023-11 → 2026-07) | 2026-07 – 2026-10 | Every release | 0.03–107 GB | CC BY-SA |
| Project Gutenberg ZIM | Kiwix | Irregular (observed 2023-08 → 2025-11) | 2025-11 | Every release; old books don't change | 206 GB | Public domain (US) |
| Project Gutenberg rsync | PGLAF | Continuous; new books daily | live | `rsync` monthly (incremental) | ~6 M files | Public domain (US) |
| Enwiki XML dump | Wikimedia | **Monthly**, run starts on the 1st (only 01 runs visible for Jun–Dec 2026) | 2026-12-01 run | Only if you need raw wikitext; ~10 days after the 1st | 27 GB | CC BY-SA 4.0 |
| Wikidata JSON | Wikimedia | **Weekly** | 2026-12-02 | Every few months at most | 104 GB | CC0 |
| OSM planet PBF | OSMF | **Weekly** (dated Monday, posted a few days later) | planet-261130 | Monthly for an archive; newest weekly file in the final sync | 96 GB | ODbL |
| Geofabrik regional extracts | Geofabrik | **Daily** | 2026-12-07 | Monthly; the day before going offline | 0.8–33 GB | ODbL |
| Protomaps planet PMTiles | Protomaps | **Daily** builds; the last 7 days are kept | 20261207 | Every 3–6 months, or `pmtiles extract` your region | 140 GB | ODbL |
| OsmAnd offline maps | OsmAnd | **Monthly**, out between the 2nd and 5th with data to month-end; hourly Live updates for Pro | 2026-12-01 | After the 5th; final sync | per region | ODbL |
| Organic Maps | Organic Maps | About **twice a month**, tied to app releases | app 2026.12.02 | Update the app + "Update all" just before going offline | per region | ODbL |
| CoMaps | CoMaps | About **weekly** (no longer tied to app releases since May 2026) | app 2026.11.07 | Final sync | per region | ODbL |
| NOAA ENC (all US charts) | NOAA | Continuous; bundle rebuilt **daily** | 2026-12-07 | Before any voyage | 0.76 GB | Public domain |
| FAA VFR charts | FAA | **56-day** cycle | – | Each cycle if flying | – | Public domain |
| GeoNames | GeoNames | **Daily** | 2026-12-08 | Every 6–12 months | 0.4 GB | CC BY 4.0 |
| Natural Earth | NACIS | Irregular (last v5.1.2, May 2022) | v5.1.2 | Once | 0.6 GB | Public domain |
| Open Library dump | Internet Archive | **Monthly** (end of month) | 2026-11-30 | Yearly | 18 GB | CC0 |
| Stack Exchange data dump | Community re-release on archive.org | **Quarterly** | 2026-09-30 | Optional | 99 GB | CC BY-SA |
| CIA World Factbook | CIA (via Kiwix) | **Frozen**: discontinued 2026-02-04 | 2026-02 | Once, keep forever | 0.39 GB | Public domain |
| Kiwix tools / apps | Kiwix | A few releases a year | kiwix-tools 3.8.2 | Final sync, for every OS you own | small | GPL-3.0 |

## Freshness automation

`.github/workflows/freshness.yml` runs **every Monday** (and on demand). It runs `okv.py check` against every publisher, then commits an updated `STATUS.md` and `status/status.json`. It only fetches metadata: directory listings, 1-byte range requests and JSON indexes. If a source is newer than the snapshot recorded in `catalog.yaml`, the report lists it at the top.

To refresh the catalog after a release, edit `catalog.yaml` (or rerun the research), then run `python3 scripts/okv.py catalog-md && python3 scripts/okv.py kits-md`.

## Repo map

```
catalog.yaml            single source of truth (175 entries)
CATALOG.md / KITS.md    generated views
SCHEDULE.md             cadence explanations, refresh calendar, pre-offline checklist
STATUS.md               weekly live freshness report (generated)
status/status.json      same, machine-readable
scripts/okv.py          CLI: list | plan | check | download | verify | library | catalog-md | kits-md
scripts/*.sh            thin wrappers
docs/                   search-and-serve, maps, hardware, integrity, licensing, sources-notes
.github/workflows/      weekly freshness check
```

## License

The scripts and docs are MIT ([LICENSE](LICENSE)). **Every dataset keeps its own license**, recorded per entry in the catalog. Read [docs/licensing.md](docs/licensing.md) before you redistribute anything.
