# Research notes: what was verified, what wasn't, what's missing

All research was done on **2026-12-07** directly against publisher listings, APIs and docs. Methods:

- Kiwix: parsed the Apache directory listings at `download.kiwix.org/zim/<dir>/` (name, modified time, size) for 24 directories (3,509 distinct ZIM flavours). Note that `download.kiwix.org/zim/` itself now redirects to the Kiwix Hub downloads page, while subdirectories still list files.
- HTTP sources: 1-byte range requests (`Content-Range` gives the exact size; `Last-Modified` gives the date).
- Geofabrik: `index-v1-nogeom.json` (554 regions) plus `<region>/updates/state.txt`.
- Protomaps: `build-metadata.protomaps.dev/builds.json` (60 builds listed).
- OsmAnd: `download.osmand.net/get_indexes` (most regions dated 01.12.2026).
- archive.org advancedsearch for Open Library and the Stack Exchange dumps. GitHub releases API for software.
- Copernicus DEM: summed the anonymous S3 listing of `copernicus-dem-30m`.

## Unverified / estimates (marked in catalog.yaml)
- Photon DB rebuild schedule (dates observed, schedule not published).
- Mapterhorn update cadence. Mapterhorn data license summary.
- Gutenberg `txt-files.tar.zip` / `pg_catalog.csv` regeneration cadence.
- Kolibri Khan Academy EN channel size (~61 GB, from a user report in kolibri issue #13680).
- Protomaps regional extract size (5 GB placeholder), Organic Maps/OsmAnd per-region sizes, Argos model sizes, Stellarium catalog sizes, Debian DVD size.
- Standard Ebooks release pace.
- Some licenses: Crash Course, Internet Encyclopedia of Philosophy, NHS, UK Be Ready, OpenWrt docs, Gardenology, Low-tech Magazine, One More Library.

## Things that looked plausible but are NOT available
- **wikiHow ZIM:** no `wikihow` directory on download.kiwix.org (it returns no ZIM files). Not offered.
- **Official Stack Exchange data dump on archive.org:** discontinued. Community re-releases (e.g. `stackexchange_20260930`) replace it.
- **CIA World Factbook:** discontinued 2026-02-04. The Kiwix 2026-02 ZIM is the final edition.
- **Prebuilt routing graphs** (OSRM/Valhalla/GraphHopper): none are published. Build them from a PBF.
- **Standard Ebooks bulk zips:** only for Patrons Circle members. Single books are free.
- **Gutenberg big zip via www.gutenberg.org:** the CDN returns HTTP 503 ("Response object too large"). Use `gutenberg.pglaf.org` (the catalog URL does).
- **OpenStax:** no bulk endpoint. Download PDFs per book.
- **Wikimedia 20th-of-month runs for enwiki:** documented on Wikitech, but not visible in the enwiki index for Jun–Dec 2026.

## Adding a source
Add an entry to `catalog.yaml` with a `check:` block:
- `{type: kiwix, dir: <dir>, prefix: <name without _YYYY-MM.zim>}`
- `{type: http, url: ..., checksum_suffix: .md5}`
- `{type: dirlist, url: <index>, regex: '<capture group>', file_template: 'name-{latest}.ext'}`
- `{type: geofabrik, region: <id from index-v1-nogeom.json>}`
- `{type: protomaps}` · `{type: osmand}` · `{type: github_release, repo: owner/name}` · `{type: archive_org, query: 'identifier:foo_*'}` · `{type: none}` (manual)

Then run `python3 scripts/okv.py check --id <id>` and regenerate the views (`catalog-md`, `kits-md`).
