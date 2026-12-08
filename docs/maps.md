# Maps offline

| Use case | Best option | Data source & cadence |
|---|---|---|
| Phone navigation (car/foot/bike) + address search | **Organic Maps** or **CoMaps** (free, no limits), **OsmAnd** (more features; the free version is limited to one region since v5.5) | OM: about twice a month with app releases. CoMaps: about weekly. OsmAnd: monthly (out on the 2nd–5th) |
| Browser map on the LAN, whole planet | **Protomaps PMTiles** + `pmtiles serve` + MapLibre | Daily builds (planet ≈ 140 GB, v4) |
| GIS / analysis / rebuilding anything | **OSM PBF** (planet weekly; Geofabrik regions daily) | ODbL |
| Terrain / hillshade / contours | Mapterhorn PMTiles (planet z0–12 ≈ 356 GB, or extract), Copernicus GLO-30 COGs, OsmAnd contour plugin | static |
| Search/geocoding server | Photon planet DB (1.x ≈ 63.5 GB) or GeoNames (0.4 GB) | Photon: regular rebuilds; GeoNames: daily |
| Routing server | OSRM / Valhalla / GraphHopper built from a Geofabrik PBF | rebuild when you refresh the PBF |
| Small-scale world/base maps | Natural Earth | v5.1.2 (2022) |
| Marine | NOAA ENC (S-57; OpenCPN reads them) | daily bundle |
| Aviation | FAA VFR sectionals (GeoTIFF) | 56-day cycle |

## Phones
1. Install Organic Maps or CoMaps (F-Droid/Play/App Store) and/or OsmAnd. **Keep the APKs in the vault** so you can reinstall offline.
2. Download every region you might need, including neighbouring states and countries.
3. Right before going offline: update the app, then use **Update all** maps.
4. OsmAnd extras worth grabbing: contour lines and hillshade (Maps+/Pro, or free for active OSM mappers), the Wikipedia and Wikivoyage map plugins, and nautical depth data.

## Protomaps planet / regional basemap
```bash
# go-pmtiles: https://github.com/protomaps/go-pmtiles/releases
LATEST=$(curl -s https://build-metadata.protomaps.dev/builds.json | python3 -c "import json,sys;print(sorted(json.load(sys.stdin),key=lambda b:b['key'])[-1]['key'])")
# whole planet (≈140 GB). Verify with b3sum against builds.json
aria2c -x8 https://build.protomaps.com/$LATEST
# or just a region, e.g. California to z15 (each zoom level roughly doubles the size)
pmtiles extract https://build.protomaps.com/$LATEST california.pmtiles --bbox=-124.48,32.53,-114.13,42.01 --maxzoom=15
pmtiles serve /mnt/vault/maps --port 8082 --cors='*'
```
Then open a MapLibre page using the `@protomaps/basemaps` style v4 (download the JS, CSS, fonts and sprites while online. The Protomaps docs list the "basemaps-assets" repo). Attribution: © OpenStreetMap contributors.

## OSM PBF + routing + geocoding
```bash
# Region (daily). okv.py resolves the dated filename and checks the .md5
python3 scripts/okv.py download --id geofabrik-california --dest /mnt/vault

# OSRM (car profile) via Docker
docker run -t -v /mnt/vault/maps:/data ghcr.io/project-osrm/osrm-backend osrm-extract -p /opt/car.lua /data/california-YYMMDD.osm.pbf
docker run -t -v /mnt/vault/maps:/data ghcr.io/project-osrm/osrm-backend osrm-partition /data/california-YYMMDD.osrm
docker run -t -v /mnt/vault/maps:/data ghcr.io/project-osrm/osrm-backend osrm-customize /data/california-YYMMDD.osrm
docker run -t -p 5000:5000 -v /mnt/vault/maps:/data ghcr.io/project-osrm/osrm-backend osrm-routed --algorithm mld /data/california-YYMMDD.osrm

# Valhalla and GraphHopper also build from the same PBF (see their READMEs). Build while online and save the images.
# Photon: download photon-db-planet-1.0-latest.tar.bz2 (or a continent dump) and the matching photon-1.x jar
```
Nobody publishes prebuilt routing graphs, so building them yourself is the only route (*verified: none of OSRM/Valhalla/GraphHopper offer public prebuilt graphs*).

## Elevation
- **Mapterhorn** `planet.pmtiles` (Terrarium RGB, ≈356 GB, Last-Modified 2026-09-11). Use `pmtiles extract` for just your area.
- **Copernicus GLO-30** on AWS (`s3://copernicus-dem-30m/`, public). The whole bucket summed to **1.384 TB across 423,204 objects** on 2026-12-07, including auxiliary layers. Fetch only the tiles you need: `aws s3 sync --no-sign-request s3://copernicus-dem-30m/ ./dem --exclude "*" --include "Copernicus_DSM_COG_10_N37_00_W12[0-3]*"`.
- SRTM is older and superseded by Copernicus for most uses. OpenTopography mirrors both.

## Marine & aviation
- NOAA ENCs: `https://charts.noaa.gov/ENCs/All_ENCs.zip` (≈762 MB, rebuilt daily), readable in **OpenCPN**. Not for navigation once outdated.
- FAA VFR sectionals and TACs: GeoTIFF zips from the FAA digital products page, on a 56-day cycle.

## 2 GB grab-and-go kit: the map
The 2 GB kit carries the **Organic Maps Android APK** (66.1 MB) and one **example region file**, `US_California_Sacramento_Sacramento.mwm` (74.3 MB, map data 261206). Swap in your own region: set `check.file` of `organic-maps-region-example` in `catalog.yaml` to a file name from https://omaps.webfreak.org/maps/<latest>/. The downloader then resolves the newest dated directory automatically.

For scale (Organic Maps mirror, 261206): whole California = 12 files, 1.14 GB. Single-file states: Delaware 30.6 MB, Hawaii 33.5 MB, Rhode Island 42.0 MB, Vermont 44.0 MB, New Hampshire 69.2 MB. The Geofabrik PBF for California (1.2 GB) and the Protomaps extracts do not belong in a 2 GB kit.
