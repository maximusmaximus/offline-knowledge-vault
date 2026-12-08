# Integrity, verification & "what do I have?"

## Checksums by publisher (verified 2026-12-07)
| Publisher | What they publish | How okv uses it |
|---|---|---|
| Kiwix | `<file>.sha256`, `.md5`, `.meta4` (Metalink with per-mirror URLs + hashes), `.torrent`, `.magnet` | Downloads via Metalink when `aria2c` is installed (multi-mirror, checked pieces). Otherwise downloads with wget/curl, then compares sha256 |
| Geofabrik | `<file>.md5` | Resolves `*-latest` to the dated file (`california-261207.osm.pbf`) and compares md5 |
| planet.openstreetmap.org | `<file>.md5`, torrents | md5 |
| Protomaps | BLAKE3 + md5 in `builds.json` | Prints the expected b3sum. Run `b3sum file` to compare |
| Wikimedia | `*-sha1sums.txt`, `*-md5sums.txt` per run; `SHA256SUMS` for the new exports | manual |
| archive.org items | md5/sha1 per file in the item metadata | manual |
| Debian | GPG-signed `SHA256SUMS`/`SHA512SUMS` | manual (`gpg --verify`) |

When there's no published checksum, okv records its own sha256 at download time, so `okv.py verify` can detect later bit rot.

## Local state file
`<vault>/.okv-state.json` maps each entry id to its version, date, file, url, hash and verify status. Commands:
```bash
python3 scripts/okv.py check --local /vault          # flags: "STALE local (old version)", "not downloaded", "local up to date"
python3 scripts/okv.py verify --dest /vault          # rehash everything; exit code 1 on any mismatch/missing file
python3 scripts/okv.py download --tier 256 --dest /vault --prune   # update stale items, delete superseded snapshots
```

## Recommended routine
- After every download session: `verify`.
- Before going offline: `verify` on **both** copies.
- While offline: `verify` every few months (SSD charge loss, cable or controller faults).
