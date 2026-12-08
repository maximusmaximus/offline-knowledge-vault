# Snapshot cadence & refresh schedule

Verified against publisher pages on **2026-12-07**. Live values are in [STATUS.md](STATUS.md), regenerated weekly.

## 1. How often each publisher releases snapshots

### Kiwix / openZIM (all `.zim` files: Wikipedia, Wiktionary, Stack Exchange, Gutenberg, medical, survival, DevDocs...)
- **Policy:** In Nov 2025 openZIM made **quarterly** the default for every Zimfarm recipe ([zim-requests #1586](https://github.com/openzim/zim-requests/issues/1586): *"Decision has been made to move all recipes to quarterly updates for the time being, this being the new default"*). The openZIM content-team wiki adds that slow or resource-heavy recipes may run twice a year or yearly.
- **What we observed in the listings:** Most Wikipedia topic ZIMs and sister projects are three months apart (e.g. 2026-07 → 2026-10). The biggest builds lag: `wikipedia_en_all_maxi` went 2026-02 → 2026-08 and `stackoverflow.com_en_all` went 2023-11 → 2026-07. Gutenberg went 2023-08 → 2025-11. Khan Academy (2023-03) and some small zims haven't been rebuilt in years.
- **Many curated ZIMs are effectively static:** `zimgit-*` (2024), `usda-2015`, `armypubs` (2024-12), `medlineplus.gov` (2025-01), CDC travel (2024-11), several LibreTexts (2025-01). STATUS.md flags them *behind cadence*. The copy on the server is the newest that exists, so grab it once.
- **Retention:** Usually only the **two newest** versions of each ZIM stay in `download.kiwix.org/zim/<dir>/`. Older ones move to `archive.download.kiwix.org`, and not all of them are kept. **If you see a version you want, take it.**
- **The version in the filename (`_2026-08`) is the month the scrape started.** The file is often posted 2–6 weeks later.
- **Integrity:** Every file has `.sha256`, `.md5`, `.meta4` (Metalink), `.torrent` and `.magnet` sidecars.

### Wikimedia raw dumps (dumps.wikimedia.org)
- **XML/SQL dumps:** Wikitech documents a full-history run starting on the **1st** and a current-content-only run starting on the **20th**, each finishing within about two weeks. On 2026-12-07 the `enwiki/` index showed only `YYYYMM01` runs from June to December 2026, so treat it as **monthly** for enwiki.
- **New "MediaWiki Content File Exports":** **Monthly**, capturing the wiki at 00:00 UTC on the 1st and published about **7 days later**. `SHA256SUMS` appears once the export is ready.
- **Wikidata entity dumps:** **Weekly**.
- **Pull timing:** Wait about 10 days after the 1st, then check that the run says "done" in `dumpstatus.json`.

### OpenStreetMap
- **planet.openstreetmap.org:** **Weekly** full planet (PBF + XML). The filename carries the Monday date (e.g. `planet-261130`), and the file appears a few days later. Minutely, hourly and daily diffs live under `/replication/`.
- **Geofabrik:** Regional extracts are rebuilt **daily** ("normally updated every day"). Each region has a `/updates/state.txt` showing the data timestamp.
- **Protomaps:** **Daily** planet PMTiles builds. The bucket keeps every build from the last week, plus the last build of each patch version.
- **OsmAnd:** **Monthly** maps, *"released once a month, usually between the 2nd and 5th day, and include OpenStreetMap data up to the last day of the previous month"*. Live updates every 15 minutes to hourly are a Pro feature, free for active OSM mappers.
- **Organic Maps:** Map data refreshes about **twice a month** and is tied to app releases (App Store: "refreshed twice a month").
- **CoMaps:** About **weekly** map updates, decoupled from the app since May 2026.
- **Photon planet geocoder DB:** Rebuilt regularly (1.x DB 2026-12-01, master 2026-12-03). The exact schedule isn't published (*unverified*).
- **Mapterhorn terrain:** Irregular (planet file Last-Modified 2026-09-11). Elevation barely changes.
- **Natural Earth:** Irregular. The last release is **v5.1.2 (May 2022)**.
- **GeoNames:** **Daily**.
- **NOAA ENC:** Continuously corrected. The all-charts zip is rebuilt **daily**.
- **FAA VFR charts:** **56-day** cycle. New editions are posted 20 days before they take effect.

### Books & data
- **Project Gutenberg:** New books arrive **daily**. PG's own mirror crontab syncs daily. The `pgmarc` catalog regenerates daily (seen 2026-12-07). The `txt-files.tar.zip` and `pg_catalog.csv` files were last rebuilt 2026-11-08/09 (regeneration cadence *unverified*).
- **Open Library:** **Monthly** dumps, dated the last day of the month and published on the 1st or 2nd.
- **Stack Exchange data dump:** **Quarterly** community re-release on archive.org (cut-offs Mar 31 / Jun 30 / Sep 30 / Dec 31, posted 1–7 weeks later).
- **arXiv bulk:** Continuous (new monthly chunks).
- **CIA World Factbook:** **Discontinued 2026-02-04.** The Kiwix ZIM `theworldfactbook_en_all_2026-02` is the final edition.

### Software
- Kiwix tools and apps, Kolibri, Stellarium, Ollama, OSRM, Valhalla, GraphHopper, Photon and pmtiles all release several times a year. Debian point releases come about every two months.

## 2. Refresh calendar

The goal is a vault that's never more than about one quarter behind, without re-downloading terabytes every month.

| When | What to pull | Why then |
|---|---|---|
| **Every month, after the 5th** | `okv.py check --local /vault`. Update OsmAnd maps and Organic Maps/CoMaps on your devices. Refresh the Geofabrik extract for your home region. | OsmAnd's monthly maps are out by the 5th. Organic Maps ships twice a month. |
| **Every month, after the 10th** | Any Kiwix ZIM that `check` flags as **NEWER**. | Kiwix posts quarterly rebuilds on a rolling basis, so a monthly look catches each one and you can grab it before the older copy is archived. |
| **Quarterly: 2nd week of Jan / Apr / Jul / Oct** | Full tier refresh: `okv.py download --tier N --dest /vault --prune`. Then `okv.py verify` and `okv.py library`. | Lines up with the Kiwix quarterly cycle and the quarterly Stack Exchange dump. |
| **Twice a year (Jan / Jul)** | Protomaps planet, or re-extract your region. Photon DB. OSM planet (4 TB tier). Open Library. Wikidata (if you keep it). | Large map and data files change slowly enough. |
| **Yearly (January)** | Natural Earth, GeoNames, Argos models, Stellarium, LLMs, OpenStax PDFs, Standard Ebooks. Reader apps for **every** OS you own. Debian ISO at the latest point release. | Slow-moving or static. |
| **Never again** | CIA World Factbook final edition, Copernicus DEM / Mapterhorn terrain, Natural Earth v5.1.2 (until a new release). | Frozen or static. |
| **Each 56-day FAA cycle / before any voyage** | FAA charts, NOAA ENCs. | Outdated navigation charts are unsafe. |

## 3. "Going offline" checklist

**T-30 days**
- [ ] `python3 scripts/okv.py plan --tier N --disk-gb <disk>`. Buy or format drives (see [docs/hardware.md](docs/hardware.md)). Plan for **two copies**.
- [ ] `python3 scripts/okv.py check --tier N --local /vault`. Start the big downloads now; the 100+ GB files take days on slow links. Prefer torrents and Metalink (`aria2c`).
- [ ] Download installers for every device: Kiwix (Android APK, desktop AppImage/Windows/macOS), kiwix-tools, Organic Maps / CoMaps / OsmAnd APKs, Kolibri, Stellarium, Ollama, pmtiles, Recoll. Include ARM builds for a Raspberry Pi.

**T-7 days**
- [ ] Rerun `check --local`. Pull anything newer, especially Wikipedia, medical and Stack Exchange ZIMs.
- [ ] OsmAnd: update maps if the monthly release is out (2nd–5th). Organic Maps/CoMaps: update the app, then **Update all** maps. Download maps for every region you might reach.
- [ ] Re-extract the Protomaps region and refresh the Geofabrik PBF for your area (daily).
- [ ] Rebuild any routing graphs (OSRM/Valhalla/GraphHopper) and the Photon DB from that PBF.
- [ ] `python3 scripts/okv.py verify --dest /vault`. All files should hash correctly.

**T-1 day**
- [ ] Final `check --local`. Grab small daily-updated items: Geofabrik region, NOAA ENC, GeoNames.
- [ ] `python3 scripts/okv.py library --dest /vault`, then start `kiwix-serve` and **test a search in every ZIM**.
- [ ] Open each map app in airplane mode and test search plus a route.
- [ ] Clone the second copy: `rsync -aHAX --info=progress2 /vault/ /backup/vault/`. Copy `.okv-state.json` too, and print `STATUS.md` for reference.
- [ ] Save this repo itself (`git clone`) onto the vault drive.

## 4. Why we chose these intervals
- **Kiwix quarterly + 2-version retention** → check monthly, download on change, refresh everything quarterly.
- **OSM data is live, but most of the value is roads and places that change slowly** → monthly is plenty for regions, twice a year for the planet. Always do a final pull before you leave, because Geofabrik and OsmAnd make that cheap.
- **Raw dumps (Wikimedia, Wikidata, Open Library) are for rebuilding and analysis, not reading** → refresh rarely.
- **Navigation charts expire** → follow the official cycle if you actually navigate with them.

## 5. The 2 GB grab-and-go kit
Same publishers, same cadences, smaller files. Most items are Kiwix ZIMs (quarterly by default, but several small survival ZIMs are effectively static, see above). The Organic Maps APK and region file follow Organic Maps' roughly twice-monthly map data. Because a 2 GB stick leaves only ~0.44 GB free, **re-downloading an updated large file means the old one must go**: use `okv.py download --kit 2gb --dest <stick> --prune`, or delete the superseded ZIM by hand. Check with `okv.py check --kit 2gb --local <stick>`.
