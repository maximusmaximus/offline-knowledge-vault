# Storage kits - exact contents and totals

_Generated from `catalog.yaml` by `python3 scripts/okv.py kits-md`. From the 64 GB kit up, each kit includes everything in the smaller kits unless a larger, better variant replaces it. The 2 GB grab-and-go kit is curated separately: it uses smaller variants (Wikipedia top-articles mini, medicine mini, Wikivoyage nopic) and is not a subset of the 64 GB kit._

Sizes are catalog sizes (Kiwix listings use binary units, so add ~7% for real bytes) and change with every snapshot - run `python3 scripts/okv.py plan --tier N --disk-gb <your disk>` before buying a drive.
Download any kit with `python3 scripts/okv.py download --kit 2gb --dest /path/to/vault` (or `--tier 64`, `--kit 1tb` ...; add `--dry-run` first).

## Grab-and-go kit - 2 GB (USB stick / microSD / phone)

The smallest kit: the intro sections of Wikipedia's top ~50k articles, a medicine subset, Wikivoyage and Simple English Wiktionary without images, first-aid, water, food-preservation, knots, camping and repair guides, one example Organic Maps region (swap in your own), and the Android reader + maps APKs so a phone can use it with no other software.

**17 items, 1.553 GB** (1,552,691,823 bytes, decimal GB = 1.446 GiB). A 2 GB drive (2.0 GB) keeps **0.447 GB (22%) free**. Sizes are exact file sizes from 1-byte range requests, rechecked 2026-12-07.

| id | item | size (MB) | category |
|---|---|---|---|
| `wiktionary-en-simple` | Simple English Wiktionary | 31.1 MB | language |
| `organic-maps-region-example` | Organic Maps region map - Sacramento, California (EXAMPLE - swap in your own region) | 74.3 MB | maps |
| `cdc-travel` | CDC Travelers' Health (wwwnc.cdc.gov) | 178.2 MB | medical |
| `wikipedia-en-medicine-mini` | Wikipedia English - Medicine subset (WikiProject Medicine), intro + infobox only (mini) | 174.4 MB | medical |
| `zimgit-medicine` | Medicine survival collection (zimgit) | 69.8 MB | medical |
| `military-medicine` | FAS military medicine manuals | 65.5 MB | medical |
| `nhs-medicines` | NHS A-Z of medicines | 15.3 MB | medical |
| `wikipedia-en-top-mini` | Wikipedia English - top ~50k articles, intro + infobox only (mini) | 296.9 MB | reference |
| `wikivoyage-en-nopic` | Wikivoyage English (travel guide), no images | 272.5 MB | reference |
| `kiwix-android-apk` | Kiwix for Android APK - universal (reads every ZIM on a phone/tablet) | 98.7 MB | software |
| `organic-maps-apk` | Organic Maps Android APK (offline maps, search, routing) | 66.1 MB | software |
| `zimgit-food-preparation` | Food preparation & preservation collection (zimgit) | 97.7 MB | survival |
| `zimgit-knots` | Knots collection (zimgit) | 27.9 MB | survival |
| `scoutwiki-en` | ScoutWiki English (scouting, camping & outdoor skills) | 25.3 MB | survival |
| `zimgit-water` | Water treatment collection (zimgit) | 21.5 MB | survival |
| `usda-2015` | USDA Complete Guide to Home Canning (2015) | 20.4 MB | survival |
| `restarters` | Restarters repair wiki (community electronics repair) | 17.0 MB | survival |

**Left out on purpose (too big for 2 GB):** CIA World Factbook final edition (407 MB) and Appropedia (582 MB) - either one would push the kit to ~1.9-2.1 GB; Ready.gov (1.9 GB), iFixit (3.3 GB), WikiMed (2.1 GB), the post-disaster collection (615 MB), full Wikipedia mini (13 GB). With the Factbook added the kit would be 1.960 GB (40 MB free, too tight once a drive is formatted). If your own map region is bigger than the 74 MB example, see the swap list in the README.

## Pocket kit - 64 GB (phone / microSD / USB stick)

Intro-only Wikipedia plus every high-value medical, survival, repair and how-to collection, maps of your home region, and the reader apps.

**64 items, 47.9 GB** (catalog sizes; leave 10% free).

| id | item | size | category |
|---|---|---|---|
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
| `cdc-travel` | CDC Travelers' Health (wwwnc.cdc.gov) | 0.17 GB | medical |
| `zimgit-medicine` | Medicine survival collection (zimgit) | 0.07 GB | medical |
| `military-medicine` | FAS military medicine manuals | 0.06 GB | medical |
| `nhs-medicines` | NHS A-Z of medicines | 0.01 GB | medical |
| `wikipedia-en-mini` | Wikipedia English - intro + infobox only (mini) | 13.00 GB | reference |
| `wikivoyage-en` | Wikivoyage English (travel guide) | 1.00 GB | reference |
| `world-factbook` | CIA World Factbook - final edition (discontinued 4 Feb 2026) | 0.38 GB | reference |
| `stellarium` | Stellarium planetarium + star catalogs | 0.50 GB | science |
| `kiwix-apps` | Kiwix reader apps (desktop AppImage/Windows/macOS, Android APK) | 0.50 GB | software |
| `kiwix-tools` | kiwix-tools (kiwix-serve, kiwix-manage) Linux static build | 0.03 GB | software |
| `pmtiles-cli` | pmtiles CLI (go-pmtiles) - extract/serve/verify PMTiles | 0.02 GB | software |
| `ifixit` | iFixit repair guides (English) | 3.30 GB | survival |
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

Full English Wikipedia with images, Wiktionary, the Wikimedia sister projects, open textbooks, practical Stack Exchange sites, field manuals, regional maps, and a small local LLM.

**92 items, 216.2 GB** (catalog sizes; leave 10% free).

| id | item | size | category |
|---|---|---|---|
| `llm-gemma3-4b` | Offline LLM via Ollama - gemma3:4b | 3.40 GB | ai |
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
| `noaa-enc` | NOAA Electronic Navigational Charts - all US ENCs (S-57) | 0.76 GB | maps |
| `natural-earth-vector` | Natural Earth vector (all scales, all themes) | 0.59 GB | maps |
| `openstreetmap-wiki` | OpenStreetMap Wiki (mapping/tagging docs) | 0.50 GB | maps |
| `geonames` | GeoNames gazetteer (allCountries + cities + alternate names) | 0.40 GB | maps |
| `natural-earth-quickstart` | Natural Earth quick start kit (incl. raster shaded relief) | 0.22 GB | maps |
| `wikimed-mdwiki` | WikiMed / MDWiki medical encyclopedia (offline medical reference) | 2.10 GB | medical |
| `medlineplus` | MedlinePlus (US NLM consumer health) | 1.80 GB | medical |
| `wikipedia-en-medicine-maxi` | Wikipedia English - Medicine subset (WikiProject Medicine), with images | 1.70 GB | medical |
| `libretexts-med` | LibreTexts Medicine | 1.10 GB | medical |
| `quickguides-medicine` | Quick Guides for Medicine (videos) | 0.49 GB | medical |
| `cdc-travel` | CDC Travelers' Health (wwwnc.cdc.gov) | 0.17 GB | medical |
| `librepathology` | Libre Pathology | 0.07 GB | medical |
| `zimgit-medicine` | Medicine survival collection (zimgit) | 0.07 GB | medical |
| `military-medicine` | FAS military medicine manuals | 0.06 GB | medical |
| `nhs-medicines` | NHS A-Z of medicines | 0.01 GB | medical |
| `wikipedia-en-maxi` | Wikipedia English - full, with images (maxi) | 119.00 GB | reference |
| `wikivoyage-en` | Wikivoyage English (travel guide) | 1.00 GB | reference |
| `wikiquote-en` | Wikiquote English | 0.93 GB | reference |
| `world-factbook` | CIA World Factbook - final edition (discontinued 4 Feb 2026) | 0.38 GB | reference |
| `wikispecies` | Wikispecies (taxonomy of life), no images | 1.60 GB | science |
| `stellarium` | Stellarium planetarium + star catalogs | 0.50 GB | science |
| `debian-dvd-iso` | Debian install ISO (netinst + DVD-1) | 4.00 GB | software |
| `kiwix-apps` | Kiwix reader apps (desktop AppImage/Windows/macOS, Android APK) | 0.50 GB | software |
| `kiwix-tools` | kiwix-tools (kiwix-serve, kiwix-manage) Linux static build | 0.03 GB | software |
| `pmtiles-cli` | pmtiles CLI (go-pmtiles) - extract/serve/verify PMTiles | 0.02 GB | software |
| `armypubs` | US Army publications (field manuals, ATPs, TMs - public release) | 7.70 GB | survival |
| `ifixit` | iFixit repair guides (English) | 3.30 GB | survival |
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

Adds all of Project Gutenberg, Stack Overflow, Khan Academy (Kolibri), a whole-planet vector basemap, continent-scale OSM data and more models.

**109 items, 813.0 GB** (catalog sizes; leave 10% free).

| id | item | size | category |
|---|---|---|---|
| `llm-gpt-oss-20b` | Offline LLM via Ollama - gpt-oss:20b | 14.00 GB | ai |
| `llm-gemma3-12b` | Offline LLM via Ollama - gemma3:12b | 8.20 GB | ai |
| `llm-qwen3-8b` | Offline LLM via Ollama - qwen3:8b | 5.20 GB | ai |
| `llm-gemma3-4b` | Offline LLM via Ollama - gemma3:4b | 3.40 GB | ai |
| `gutenberg-en` | Project Gutenberg - all English books (ZIM, with covers) | 206.00 GB | books |
| `gutenberg-txt-zip` | Project Gutenberg - all plain-text books (single zip) | 11.33 GB | books |
| `mutopia` | Mutopia Project (public-domain sheet music) | 6.20 GB | books |
| `wikisource-en` | Wikisource English (public-domain source texts), no images | 3.60 GB | books |
| `gutenberg-catalog` | Project Gutenberg catalog (CSV + RDF metadata) | 0.01 GB | books |
| `kolibri-khan` | Kolibri (Learning Equality) + Khan Academy English channel | 61.00 GB | education |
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
| `protomaps-planet` | Protomaps basemap - whole planet vector tiles (PMTiles, z0-15) | 140.22 GB | maps |
| `geofabrik-north-america` | Geofabrik OSM extract - North America (PBF) | 18.20 GB | maps |
| `organic-maps` | Organic Maps app + offline regions (phone/desktop) | 2.00 GB | maps |
| `osmand-maps` | OsmAnd app + offline maps (.obf), contour lines, Wikipedia/Wikivoyage plugins | 1.00 GB | maps |
| `noaa-enc` | NOAA Electronic Navigational Charts - all US ENCs (S-57) | 0.76 GB | maps |
| `natural-earth-vector` | Natural Earth vector (all scales, all themes) | 0.59 GB | maps |
| `openstreetmap-wiki` | OpenStreetMap Wiki (mapping/tagging docs) | 0.50 GB | maps |
| `geonames` | GeoNames gazetteer (allCountries + cities + alternate names) | 0.40 GB | maps |
| `natural-earth-quickstart` | Natural Earth quick start kit (incl. raster shaded relief) | 0.22 GB | maps |
| `wikimed-mdwiki` | WikiMed / MDWiki medical encyclopedia (offline medical reference) | 2.10 GB | medical |
| `medlineplus` | MedlinePlus (US NLM consumer health) | 1.80 GB | medical |
| `wikipedia-en-medicine-maxi` | Wikipedia English - Medicine subset (WikiProject Medicine), with images | 1.70 GB | medical |
| `libretexts-med` | LibreTexts Medicine | 1.10 GB | medical |
| `quickguides-medicine` | Quick Guides for Medicine (videos) | 0.49 GB | medical |
| `cdc-travel` | CDC Travelers' Health (wwwnc.cdc.gov) | 0.17 GB | medical |
| `librepathology` | Libre Pathology | 0.07 GB | medical |
| `zimgit-medicine` | Medicine survival collection (zimgit) | 0.07 GB | medical |
| `military-medicine` | FAS military medicine manuals | 0.06 GB | medical |
| `nhs-medicines` | NHS A-Z of medicines | 0.01 GB | medical |
| `wikipedia-en-maxi` | Wikipedia English - full, with images (maxi) | 119.00 GB | reference |
| `wikivoyage-en` | Wikivoyage English (travel guide) | 1.00 GB | reference |
| `wikiquote-en` | Wikiquote English | 0.93 GB | reference |
| `world-factbook` | CIA World Factbook - final edition (discontinued 4 Feb 2026) | 0.38 GB | reference |
| `internet-encyclopedia-philosophy` | Internet Encyclopedia of Philosophy | 0.12 GB | reference |
| `apod` | NASA Astronomy Picture of the Day archive | 16.00 GB | science |
| `wikispecies` | Wikispecies (taxonomy of life), no images | 1.60 GB | science |
| `stellarium` | Stellarium planetarium + star catalogs | 0.50 GB | science |
| `debian-dvd-iso` | Debian install ISO (netinst + DVD-1) | 4.00 GB | software |
| `kiwix-apps` | Kiwix reader apps (desktop AppImage/Windows/macOS, Android APK) | 0.50 GB | software |
| `kiwix-tools` | kiwix-tools (kiwix-serve, kiwix-manage) Linux static build | 0.03 GB | software |
| `pmtiles-cli` | pmtiles CLI (go-pmtiles) - extract/serve/verify PMTiles | 0.02 GB | software |
| `armypubs` | US Army publications (field manuals, ATPs, TMs - public release) | 7.70 GB | survival |
| `lrnselfreliance` | Learn Self Reliance (videos) | 3.70 GB | survival |
| `ifixit` | iFixit repair guides (English) | 3.30 GB | survival |
| `ready-gov` | Ready.gov (FEMA emergency preparedness) | 1.90 GB | survival |
| `trueprepper` | TruePrepper (preparedness articles) | 1.30 GB | survival |
| `energypedia` | Energypedia (off-grid / renewable energy) | 0.74 GB | survival |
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

Adds raw data for rebuilding everything: OSM planet, Wikidata, the enwiki XML dump, global terrain, a planet geocoder, TED, Survivor Library, every remaining large ZIM.

**129 items, 2320.7 GB** (catalog sizes; leave 10% free).

| id | item | size | category |
|---|---|---|---|
| `llm-gpt-oss-20b` | Offline LLM via Ollama - gpt-oss:20b | 14.00 GB | ai |
| `llm-gemma3-12b` | Offline LLM via Ollama - gemma3:12b | 8.20 GB | ai |
| `llm-qwen3-8b` | Offline LLM via Ollama - qwen3:8b | 5.20 GB | ai |
| `llm-gemma3-4b` | Offline LLM via Ollama - gemma3:4b | 3.40 GB | ai |
| `gutenberg-mul` | Project Gutenberg - all languages (ZIM) | 236.00 GB | books |
| `gutenberg-en` | Project Gutenberg - all English books (ZIM, with covers) | 206.00 GB | books |
| `open-library-dump` | Open Library full data dump (editions, works, authors) | 18.38 GB | books |
| `gutenberg-txt-zip` | Project Gutenberg - all plain-text books (single zip) | 11.33 GB | books |
| `mutopia` | Mutopia Project (public-domain sheet music) | 6.20 GB | books |
| `onemorelibrary` | One More Library (free public-domain books) | 3.70 GB | books |
| `wikisource-en` | Wikisource English (public-domain source texts), no images | 3.60 GB | books |
| `gutenberg-catalog` | Project Gutenberg catalog (CSV + RDF metadata) | 0.01 GB | books |
| `gutenberg-rsync` | Project Gutenberg rsync mirror (raw collection, all formats) | app-managed / varies | books |
| `khan-academy-zim` | Khan Academy English (videos + exercises, ZIM) | 168.00 GB | education |
| `ted-mul` | TED talks - all (multi-language subtitles, video ZIM) | 85.00 GB | education |
| `kolibri-khan` | Kolibri (Learning Equality) + Khan Academy English channel | 61.00 GB | education |
| `crashcourse` | Crash Course (all series, video ZIM) | 23.00 GB | education |
| `wikibooks-en-maxi` | Wikibooks English, with images | 4.40 GB | education |
| `libretexts-bio` | LibreTexts Biology | 2.10 GB | education |
| `wikiversity-en` | Wikiversity English (learning resources) | 2.00 GB | education |
| `libretexts-chem` | LibreTexts Chemistry | 2.00 GB | education |
| `milne-open-textbooks` | Milne Open Textbooks (SUNY) | 1.50 GB | education |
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
| `mapterhorn-terrain` | Mapterhorn global terrain (Terrarium RGB elevation tiles, PMTiles, planet z0-12) | 355.58 GB | maps |
| `protomaps-planet` | Protomaps basemap - whole planet vector tiles (PMTiles, z0-15) | 140.22 GB | maps |
| `osm-planet-pbf` | OpenStreetMap full planet (PBF) | 96.21 GB | maps |
| `photon-planet` | Photon geocoder planet database (ready-to-run search index for OSM) | 63.50 GB | maps |
| `geofabrik-north-america` | Geofabrik OSM extract - North America (PBF) | 18.20 GB | maps |
| `organic-maps` | Organic Maps app + offline regions (phone/desktop) | 2.00 GB | maps |
| `osmand-maps` | OsmAnd app + offline maps (.obf), contour lines, Wikipedia/Wikivoyage plugins | 1.00 GB | maps |
| `noaa-enc` | NOAA Electronic Navigational Charts - all US ENCs (S-57) | 0.76 GB | maps |
| `natural-earth-vector` | Natural Earth vector (all scales, all themes) | 0.59 GB | maps |
| `openstreetmap-wiki` | OpenStreetMap Wiki (mapping/tagging docs) | 0.50 GB | maps |
| `geonames` | GeoNames gazetteer (allCountries + cities + alternate names) | 0.40 GB | maps |
| `natural-earth-quickstart` | Natural Earth quick start kit (incl. raster shaded relief) | 0.22 GB | maps |
| `wikimed-mdwiki` | WikiMed / MDWiki medical encyclopedia (offline medical reference) | 2.10 GB | medical |
| `medlineplus` | MedlinePlus (US NLM consumer health) | 1.80 GB | medical |
| `wikipedia-en-medicine-maxi` | Wikipedia English - Medicine subset (WikiProject Medicine), with images | 1.70 GB | medical |
| `libretexts-med` | LibreTexts Medicine | 1.10 GB | medical |
| `quickguides-medicine` | Quick Guides for Medicine (videos) | 0.49 GB | medical |
| `cdc-travel` | CDC Travelers' Health (wwwnc.cdc.gov) | 0.17 GB | medical |
| `librepathology` | Libre Pathology | 0.07 GB | medical |
| `zimgit-medicine` | Medicine survival collection (zimgit) | 0.07 GB | medical |
| `military-medicine` | FAS military medicine manuals | 0.06 GB | medical |
| `nhs-medicines` | NHS A-Z of medicines | 0.01 GB | medical |
| `wikipedia-en-maxi` | Wikipedia English - full, with images (maxi) | 119.00 GB | reference |
| `wikidata-json` | Wikidata full entity dump (JSON, bz2) | 104.19 GB | reference |
| `enwiki-dump-articles` | English Wikipedia raw XML dump (pages-articles-multistream, current revisions) | 27.13 GB | reference |
| `wikivoyage-en` | Wikivoyage English (travel guide) | 1.00 GB | reference |
| `wikiquote-en` | Wikiquote English | 0.93 GB | reference |
| `world-factbook` | CIA World Factbook - final edition (discontinued 4 Feb 2026) | 0.38 GB | reference |
| `internet-encyclopedia-philosophy` | Internet Encyclopedia of Philosophy | 0.12 GB | reference |
| `apod` | NASA Astronomy Picture of the Day archive | 16.00 GB | science |
| `wikispecies` | Wikispecies (taxonomy of life), no images | 1.60 GB | science |
| `stellarium` | Stellarium planetarium + star catalogs | 0.50 GB | science |
| `debian-dvd-iso` | Debian install ISO (netinst + DVD-1) | 4.00 GB | software |
| `kiwix-apps` | Kiwix reader apps (desktop AppImage/Windows/macOS, Android APK) | 0.50 GB | software |
| `kiwix-tools` | kiwix-tools (kiwix-serve, kiwix-manage) Linux static build | 0.03 GB | software |
| `pmtiles-cli` | pmtiles CLI (go-pmtiles) - extract/serve/verify PMTiles | 0.02 GB | software |
| `survivorlibrary` | Survivor Library (pre-industrial how-to books) | 205.00 GB | survival |
| `armypubs` | US Army publications (field manuals, ATPs, TMs - public release) | 7.70 GB | survival |
| `lrnselfreliance` | Learn Self Reliance (videos) | 3.70 GB | survival |
| `ifixit` | iFixit repair guides (English) | 3.30 GB | survival |
| `ready-gov` | Ready.gov (FEMA emergency preparedness) | 1.90 GB | survival |
| `trueprepper` | TruePrepper (preparedness articles) | 1.30 GB | survival |
| `energypedia` | Energypedia (off-grid / renewable energy) | 0.74 GB | survival |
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
| `se-stackoverflow` | Stack Exchange - stackoverflow.com | 107.00 GB | tech |
| `stackexchange-data-dump` | Stack Exchange data dump (all sites, XML 7z) - community re-release | 99.00 GB | tech |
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
