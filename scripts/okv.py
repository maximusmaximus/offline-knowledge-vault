#!/usr/bin/env python3
"""okv - Offline Knowledge Vault toolkit.

One CLI for the catalog in catalog.yaml:
  list      show entries (filter by category / tier / id)
  plan      disk-usage planner for a tier or a set of ids
  check     resolve the newest published snapshot of every entry (live), compare
            with the catalog and with your local copies; write STATUS.md / JSON
  download  fetch entries (resumable; aria2c > wget > curl), verify checksums,
            record what you have in <dest>/.okv-state.json
  verify    re-hash local files against recorded / published checksums
  library   build a Kiwix library.xml for every ZIM in <dest> (for kiwix-serve)

Only the Python standard library + PyYAML are required.
"""
from __future__ import annotations

import argparse, concurrent.futures as cf, datetime as dt, gzip, hashlib, json, os, re, shutil, subprocess, sys, time
import urllib.error, urllib.parse, urllib.request
from pathlib import Path

try:
    import yaml
except ImportError:  # pragma: no cover
    sys.exit("PyYAML is required: pip install pyyaml  (or apt install python3-yaml)")

ROOT = Path(__file__).resolve().parent.parent
CATALOG = ROOT / "catalog.yaml"
UA = "offline-knowledge-vault/1.0 (+https://github.com/maximusmaximus/offline-knowledge-vault)"
STATE_FILE = ".okv-state.json"
TIERS = [2, 64, 256, 1000, 4000]
KIT_ALIASES = {"2": 2, "2gb": 2, "2g": 2, "64": 64, "64gb": 64, "256": 256, "256gb": 256,
               "1000": 1000, "1tb": 1000, "1t": 1000, "4000": 4000, "4tb": 4000, "4t": 4000}


def kit_arg(v: str):
    if str(v).lower() not in KIT_ALIASES:
        raise argparse.ArgumentTypeError(f"unknown kit '{v}' (use 2gb, 64, 256, 1tb, 4tb)")
    return KIT_ALIASES[str(v).lower()]


KIT_CAPACITY_BYTES = {2: 2_000_000_000}  # smallest kit: a "2 GB" drive, decimal GB
TIER_LABEL = {2: "2G", 64: "64G", 256: "256G", 1000: "1T", 4000: "4T"}


def kit_name(t: int) -> str:
    return f"{t} GB" if t < 1000 else f"{t // 1000} TB"


def entry_bytes(e: dict) -> float | None:
    """Exact bytes when recorded (size_bytes); otherwise size_gb converted from GiB (Kiwix listings use binary units)."""
    if e.get("size_bytes"):
        return float(e["size_bytes"])
    if e.get("size_gb") is not None:
        return float(e["size_gb"]) * 1024**3
    return None

# ----------------------------------------------------------------- helpers

def load_catalog(path: Path = CATALOG) -> list[dict]:
    with open(path) as f:
        return yaml.safe_load(f)["entries"]


_IPV4_ONLY = os.environ.get("OKV_IPV4") == "1"


def _force_ipv4():
    """Some hosts publish AAAA records but CI runners have no IPv6 route (ENETUNREACH). Prefer IPv4."""
    import socket
    global _IPV4_ONLY
    if getattr(socket, "_okv_patched", False):
        return
    orig = socket.getaddrinfo

    def v4(host, *a, **k):
        res = orig(host, *a, **k)
        only4 = [r for r in res if r[0] == socket.AF_INET]
        return only4 or res
    socket.getaddrinfo = v4
    socket._okv_patched = True
    _IPV4_ONLY = True


if _IPV4_ONLY:
    _force_ipv4()


def http(url: str, *, data_range: str | None = None, timeout: int = 60, retries: int = 3):
    hdrs = {"User-Agent": UA}
    if data_range:
        hdrs["Range"] = data_range
    if "api.github.com" in url and os.environ.get("GITHUB_TOKEN"):
        hdrs["Authorization"] = "Bearer " + os.environ["GITHUB_TOKEN"]
    last = None
    for i in range(retries):
        try:
            req = urllib.request.Request(url, headers=hdrs)
            resp = urllib.request.urlopen(req, timeout=timeout)
            body = resp.read() if not data_range else resp.read(1)
            return resp, body
        except urllib.error.HTTPError as e:
            if e.code in (404, 403, 410):
                raise
            last = e
        except Exception as e:  # network hiccup
            last = e
            if "Network is unreachable" in str(e) or "No route to host" in str(e):
                _force_ipv4()
        time.sleep(2 * (i + 1))
    raise last


def human(nbytes: float | None) -> str:
    if nbytes is None:
        return "?"
    for unit in ["B", "KB", "MB", "GB", "TB"]:
        if nbytes < 1000 or unit == "TB":
            return f"{nbytes:.1f} {unit}" if unit != "B" else f"{int(nbytes)} B"
        nbytes /= 1000


def kiwix_size(s: str) -> int:
    m = re.match(r"([\d.]+)([KMGT]?)", s)
    return int(float(m.group(1)) * {"": 1, "K": 1024, "M": 1024**2, "G": 1024**3, "T": 1024**4}[m.group(2)])


def parse_http_date(s: str | None) -> str | None:
    if not s:
        return None
    try:
        return dt.datetime.strptime(s, "%a, %d %b %Y %H:%M:%S %Z").strftime("%Y-%m-%d")
    except ValueError:
        return s


def today() -> dt.date:
    return dt.datetime.now(dt.timezone.utc).date()

# ----------------------------------------------------------------- resolvers
# Each returns dict(latest=<version label>, date=YYYY-MM-DD|None, size=bytes|None, url=download url|None, checksum_url=..)

_cache: dict[str, str] = {}


def _get_text(url: str) -> str:
    if url not in _cache:
        _cache[url] = http(url)[1].decode("utf-8", "replace")
    return _cache[url]


def r_kiwix(c: dict) -> dict:
    base = f"https://download.kiwix.org/zim/{c['dir']}/"
    txt = _get_text(base)
    rx = re.compile(r'<a href="(' + re.escape(c["prefix"]) + r'_(\d{4}-\d\d[a-z]?)\.zim)">.*?</a>\s+(\d{4}-\d\d-\d\d) \d\d:\d\d\s+(\S+)')
    hits = sorted(rx.findall(txt), key=lambda h: h[1])
    if not hits:
        raise RuntimeError(f"no {c['prefix']}_YYYY-MM.zim in {base}")
    fname, ver, mdate, size = hits[-1]
    return dict(latest=ver, date=mdate, size=kiwix_size(size), url=base + fname, checksum_url=base + fname + ".sha256",
                meta4=base + fname + ".meta4", history=[h[1] for h in hits])


def r_http(c: dict) -> dict:
    try:
        resp, _ = http(c["url"], data_range="bytes=0-0")
    except urllib.error.HTTPError as ex:  # some servers refuse ranges on huge files; fall back to HEAD
        if ex.code not in (416, 501, 503):
            raise
        req = urllib.request.Request(c["url"], method="HEAD", headers={"User-Agent": UA})
        resp = urllib.request.urlopen(req, timeout=60)
    size = None
    cr = resp.headers.get("Content-Range")
    if cr and "/" in cr:
        size = int(cr.split("/")[-1])
    elif resp.headers.get("Content-Length") and resp.status == 200:
        size = int(resp.headers["Content-Length"])
    d = parse_http_date(resp.headers.get("Last-Modified"))
    final = resp.geturl() if hasattr(resp, "geturl") else c["url"]
    req_name, final_name = Path(urllib.parse.urlparse(c["url"]).path).name, Path(urllib.parse.urlparse(final).path).name
    latest = final_name if (final_name != req_name and "." in final_name) else (d or "?")   # e.g. *-latest alias -> versioned file
    out = dict(latest=latest, date=d, size=size, url=c["url"])
    if c.get("checksum_suffix"):
        out["checksum_url"] = c["url"] + c["checksum_suffix"]
    return out


def r_dirlist(c: dict) -> dict:
    txt = _get_text(c["url"])
    hits = sorted(set(re.findall(c["regex"], txt)))
    if not hits:
        raise RuntimeError("no match in listing")
    latest = hits[-1]
    date = None
    m = re.search(r"(\d{4})-?(\d\d)-?(\d\d)", latest)
    m6 = re.fullmatch(r"(\d\d)(\d\d)(\d\d)", latest)
    if m6:
        date = f"20{m6.group(1)}-{m6.group(2)}-{m6.group(3)}"
    elif m:
        date = f"{m.group(1)}-{m.group(2)}-{m.group(3)}"
    url = None
    if c.get("file_template"):
        url = urllib.parse.urljoin(c["url"], c["file_template"].format(latest=latest))
    elif re.search(r"\.(iso|pbf|zim|zip|bz2|gz)$", latest):
        url = urllib.parse.urljoin(c["url"], latest)
    out = dict(latest=latest, date=date, size=None, url=url)
    if url and c.get("checksum_suffix"):
        out["checksum_url"] = url + c["checksum_suffix"]
    return out


_geofabrik_index = None


def r_geofabrik(c: dict) -> dict:
    global _geofabrik_index
    if _geofabrik_index is None:
        _geofabrik_index = {f["properties"]["id"]: f["properties"] for f in
                            json.loads(_get_text("https://download.geofabrik.de/index-v1-nogeom.json"))["features"]}
    p = _geofabrik_index[c["region"]]
    state = _get_text(p["urls"]["updates"] + "/state.txt")
    ts = re.search(r"timestamp=(\S+)", state).group(1).replace("\\:", ":")
    url = p["urls"]["pbf"]
    dated = _redirect_target(url)  # *-latest.osm.pbf -> *-YYMMDD.osm.pbf (stable name, resumable)
    if dated:
        url = dated.replace("http://", "https://", 1)
    return dict(latest=ts, date=ts[:10], size=None, url=url, checksum_url=url + ".md5")


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None


def _redirect_target(url: str) -> str | None:
    try:
        urllib.request.build_opener(_NoRedirect).open(urllib.request.Request(url, method="HEAD", headers={"User-Agent": UA}), timeout=30)
    except urllib.error.HTTPError as e:
        if e.code in (301, 302, 303, 307, 308):
            return urllib.parse.urljoin(url, e.headers.get("Location"))
    except Exception:
        return None
    return None


def r_protomaps(c: dict) -> dict:
    builds = json.loads(_get_text("https://build-metadata.protomaps.dev/builds.json"))
    b = sorted(builds, key=lambda x: x["key"])[-1]
    k = b["key"].split(".")[0]
    return dict(latest=f"{k} (v{b.get('version')})", date=f"{k[:4]}-{k[4:6]}-{k[6:8]}", size=b["size"],
                url="https://build.protomaps.com/" + b["key"], b3sum=b.get("b3sum"))


def r_github_release(c: dict) -> dict:
    d = json.loads(_get_text(f"https://api.github.com/repos/{c['repo']}/releases/latest"))
    return dict(latest=d["tag_name"], date=d["published_at"][:10], size=None, url=d["html_url"])


def r_archive_org(c: dict) -> dict:
    q = urllib.parse.urlencode({"q": c["query"], "fl[]": ["identifier", "publicdate"], "rows": 5,
                                "sort[]": "publicdate desc", "output": "json"}, doseq=True)
    docs = json.loads(_get_text("https://archive.org/advancedsearch.php?" + q))["response"]["docs"]
    d = docs[0]
    return dict(latest=d["identifier"], date=d["publicdate"][:10], size=None, url="https://archive.org/details/" + d["identifier"])


def r_osmand(c: dict) -> dict:
    raw = http("https://download.osmand.net/get_indexes?gzip=true")[1]
    try:
        raw = gzip.decompress(raw)
    except OSError:
        pass
    dates = re.findall(rb'<region type="map" date="(\d\d)\.(\d\d)\.(\d{4})"', raw)
    iso = [f"{y.decode()}-{m.decode()}-{d.decode()}" for d, m, y in dates]
    newest = dt.date.fromisoformat(max(iso))
    recent = [x for x in iso if (newest - dt.date.fromisoformat(x)).days <= 45]
    latest = max(set(recent), key=recent.count)  # the monthly release date most regions share
    return dict(latest=f"monthly maps {latest}", date=latest, size=None, url="https://download.osmand.net/")


def r_omaps(c: dict) -> dict:
    """Organic Maps community mirror: /maps/<YYMMDD>/<file>.mwm - pick the newest dated dir that has the file."""
    base = "https://omaps.webfreak.org/maps/"
    dirs = sorted(set(re.findall(r'href="\./(\d{6})/"', _get_text(base))))
    for d in reversed(dirs):
        txt = _get_text(f"{base}{d}/")
        m = re.search(r'href="\./' + re.escape(urllib.parse.quote(c["file"])) + r'">.*?</a></td>\s*<td title="(\d+) B"', txt)
        if m:
            return dict(latest=f"map data {d}", date=f"20{d[:2]}-{d[2:4]}-{d[4:]}", size=int(m.group(1)),
                        url=f"{base}{d}/" + urllib.parse.quote(c["file"]))
    raise RuntimeError(f"{c['file']} not found on {base}")


RESOLVERS = {"kiwix": r_kiwix, "omaps": r_omaps, "http": r_http, "dirlist": r_dirlist, "geofabrik": r_geofabrik, "protomaps": r_protomaps,
             "github_release": r_github_release, "archive_org": r_archive_org, "osmand": r_osmand}


def resolve(e: dict) -> dict:
    t = e.get("check", {}).get("type", "none")
    if t not in RESOLVERS:
        return dict(status="manual", latest=None)
    try:
        r = RESOLVERS[t](e["check"])
        r["status"] = "ok"
        return r
    except Exception as ex:  # report, never crash the whole run
        return dict(status="error", error=f"{type(ex).__name__}: {ex}"[:200], latest=None)

# ----------------------------------------------------------------- selection

def select(entries, ids=None, tier=None, category=None):
    out = entries
    if ids:
        want = set()
        for i in ids:
            want |= {x for x in i.split(",") if x}
        missing = want - {e["id"] for e in entries}
        if missing:
            sys.exit(f"unknown id(s): {', '.join(sorted(missing))}  (try: okv.py list)")
        out = [e for e in out if e["id"] in want]
    if tier:
        out = [e for e in out if KIT_ALIASES[str(tier).lower()] in (e.get("tiers") or [])]
    if category:
        out = [e for e in out if e["category"] == category]
    return out

# ----------------------------------------------------------------- commands

def cmd_list(a):
    es = select(load_catalog(), a.id, a.tier, a.category)
    for e in es:
        size = f"{e['size_gb']:.2f} GB" if e.get("size_gb") else "?"
        print(f"{e['id']:<38} {e['category']:<10} {size:>11}  {str(e.get('snapshot_seen'))[:28]:<28} {e['name']}")
    print(f"\n{len(es)} entries")


def cmd_plan(a):
    es = select(load_catalog(), a.id, a.tier, a.category)
    total, total_b, unknown, bycat, bycat_b = 0.0, 0.0, [], {}, {}
    for e in es:
        s_ = e.get("size_gb")
        b = entry_bytes(e)
        if s_ is None and b is None:
            unknown.append(e["id"]); continue
        if s_ is None:
            s_ = b / 1024**3
        total += s_
        total_b += b
        bycat[e["category"]] = bycat.get(e["category"], 0) + s_
        bycat_b[e["category"]] = bycat_b.get(e["category"], 0) + b
    tier = KIT_ALIASES.get(str(a.tier).lower()) if a.tier is not None else None
    label = f"{kit_name(tier)} kit" if tier else "selection"
    print(f"Disk plan for {label}: {len(es)} items")
    if tier in KIT_CAPACITY_BYTES:
        cap = KIT_CAPACITY_BYTES[tier]
        for c, s_ in sorted(bycat_b.items(), key=lambda x: -x[1]):
            print(f"  {c:<12} {s_ / 1e9:9.3f} GB")
        print(f"  {'TOTAL':<12} {total_b / 1e9:9.3f} GB  ({int(total_b):,} bytes, decimal GB) = {total_b / 1024**3:.3f} GiB")
        print(f"  Capacity of a {kit_name(tier)} drive: {cap / 1e9:.3f} GB -> free after kit: {(cap - total_b) / 1e9:.3f} GB ({100 * (cap - total_b) / cap:.1f}%)")
        print("  Note: a drive's usable space is a little less than its label after formatting; keep some room for updates.")
        if a.disk_gb and total_b * 1.0 > a.disk_gb * 1e9:
            sys.exit(1)
        if a.verbose:
            for e in sorted(es, key=lambda e: -(entry_bytes(e) or 0)):
                b = entry_bytes(e)
                print(f"    {e['id']:<38} {b / 1e6 if b else 0:9.1f} MB")
        return
    for c, s_ in sorted(bycat.items(), key=lambda x: -x[1]):
        print(f"  {c:<12} {s_:9.1f} GB")
    print(f"  {'TOTAL':<12} {total:9.1f} GB  (catalog sizes; Kiwix 'G' = GiB, so real bytes ~7% higher)")
    headroom = total * 1.10
    print(f"  Recommended free space incl. 10% headroom for re-downloads/overlap: {headroom:.1f} GB")
    if unknown:
        print(f"  Size unknown / app-managed (not counted): {', '.join(unknown)}")
    if a.disk_gb:
        ok = headroom <= a.disk_gb
        print(f"  Fits on {a.disk_gb} GB disk: {'YES' if ok else 'NO'}")
        if not ok:
            sys.exit(1)
    if a.verbose:
        for e in es:
            print(f"    {e['id']:<38} {e.get('size_gb') or '?':>9}")


def load_state(dest: Path) -> dict:
    f = dest / STATE_FILE
    return json.loads(f.read_text()) if f.exists() else {}


def save_state(dest: Path, st: dict):
    (dest / STATE_FILE).write_text(json.dumps(st, indent=2, sort_keys=True))


def short_cadence(c: str) -> str:
    c = c or ""
    for k in ["FROZEN", "Daily", "Weekly", "Monthly", "Quarterly", "quarterly", "Irregular", "Continuous", "Static", "56-day"]:
        if k in c:
            return {"quarterly": "Quarterly"}.get(k, k)
    return "Periodic" if "periodic" in c.lower() else c.split(";")[0][:30]


def cmd_check(a):
    entries = select(load_catalog(), a.id, a.tier, a.category)
    state = load_state(Path(a.local)) if a.local else {}
    results = {}
    with cf.ThreadPoolExecutor(max_workers=a.workers) as ex:
        futs = {ex.submit(resolve, e): e for e in entries}
        for f in cf.as_completed(futs):
            results[futs[f]["id"]] = f.result()
    rows, now = [], today()
    for e in entries:
        r = results[e["id"]]
        row = dict(id=e["id"], name=e["name"], category=e["category"], cadence=e.get("cadence"), refresh=e.get("refresh"),
                   catalog_snapshot=e.get("snapshot_seen"), verified_on=str(e.get("verified_on")), **r)
        age = None
        if r.get("date"):
            try:
                age = (now - dt.date.fromisoformat(r["date"][:10])).days
            except ValueError:
                pass
        row["age_days"] = age
        flag = ""
        if r["status"] == "ok":
            if e["check"]["type"] == "kiwix" and r["latest"] != str(e.get("snapshot_seen")):
                flag = "NEWER than catalog"
            elif e["check"]["type"] != "kiwix" and r.get("date") and r["date"] > str(e.get("verified_on")) and \
                    e["check"]["type"] not in ("geofabrik", "protomaps") and \
                    not re.match(r"(Daily|Continuous)", e.get("cadence") or ""):
                flag = "updated since catalog"
        if a.local:
            have = state.get(e["id"])
            if not have:
                flag = (flag + "; " if flag else "") + "not downloaded"
            elif r.get("latest") and have.get("version") != r["latest"] and e["check"]["type"] in ("kiwix", "protomaps", "dirlist", "archive_org"):
                flag = (flag + "; " if flag else "") + f"STALE local ({have.get('version')})"
            elif r.get("date") and have.get("date") and have["date"] < r["date"]:
                flag = (flag + "; " if flag else "") + f"STALE local ({have.get('date')})"
            else:
                flag = (flag + "; " if flag else "") + "local up to date"
        row["flag"] = flag
        rows.append(row)
    # console
    for r in rows:
        if r["status"] == "ok":
            print(f"{r['id']:<38} {str(r['latest'])[:30]:<30} {str(r.get('date')):<10} {human(r.get('size')):>9}  {r['flag']}")
        elif r["status"] == "error":
            print(f"{r['id']:<38} ERROR {r['error']}")
        elif a.verbose:
            print(f"{r['id']:<38} (manual check - see catalog)")
    ok = sum(r["status"] == "ok" for r in rows); err = sum(r["status"] == "error" for r in rows)
    print(f"\nresolved {ok}, errors {err}, manual {len(rows) - ok - err}")
    if a.json:
        Path(a.json).write_text(json.dumps(dict(checked_at=dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"), rows=rows), indent=1))
    if a.status_md:
        write_status_md(Path(a.status_md), rows)
    if a.fail_on_error and err:
        sys.exit(2)


def write_status_md(path: Path, rows: list[dict]):
    ts = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    ok = [r for r in rows if r["status"] == "ok"]
    err = [r for r in rows if r["status"] == "error"]
    newer = [r for r in ok if "catalog" in (r["flag"] or "")]
    L = ["# Freshness status", "",
         f"_Generated {ts} by `scripts/okv.py check` (GitHub Actions, weekly). Metadata only - nothing is downloaded._", "",
         f"- Entries checked live: **{len(ok)}** resolved, **{len(err)}** errors, **{len(rows) - len(ok) - len(err)}** manual (app-managed or no machine-readable listing).",
         f"- Entries with a snapshot newer than the one recorded in `catalog.yaml`: **{len(newer)}**", "",
         "Age = days since the newest published snapshot. *behind cadence* = no new snapshot for more than 1.5x the stated cadence: the recipe is failing or the content is effectively static. Either way, keep the copy you have - nothing newer exists.", ""]
    if newer:
        L += ["## New snapshots since the catalog was last verified", "", "| id | catalog had | now published | date | size |", "|---|---|---|---|---|"]
        for r in newer:
            L.append(f"| `{r['id']}` | {r['catalog_snapshot']} | {r['latest']} | {r.get('date') or ''} | {human(r.get('size'))} |")
        L.append("")
    expected = {"Daily": 3, "Weekly": 14, "Monthly": 45, "Quarterly": 135, "56-day": 70}
    for r in ok:
        exp = expected.get(short_cadence(r["cadence"]))
        if exp and r.get("age_days") is not None and r["age_days"] > exp * 1.5 and r["category"] not in ("software",):
            r["flag"] = (r["flag"] + "; " if r["flag"] else "") + f"behind cadence: no new snapshot in {r['age_days']} d"
    cats = [c for c in CATEGORY_TITLES if any(r["category"] == c for r in rows)] + sorted({r["category"] for r in rows} - set(CATEGORY_TITLES))
    for c in cats:
        L += [f"## {CATEGORY_TITLES.get(c, c)}", "", "| id | newest snapshot | published | age (d) | size | cadence | status |", "|---|---|---|---|---|---|---|"]
        for r in [x for x in rows if x["category"] == c]:
            if r["status"] == "ok":
                L.append(f"| `{r['id']}` | {str(r['latest'])[:40]} | {r.get('date') or ''} | {r['age_days'] if r['age_days'] is not None else ''} | {human(r.get('size'))} | {short_cadence(r['cadence'])} | {r['flag'] or 'ok'} |")
            elif r["status"] == "error":
                L.append(f"| `{r['id']}` | - | - | - | - | {short_cadence(r['cadence'])} | error: {r['error'][:60].replace('|', '/')} |")
            else:
                L.append(f"| `{r['id']}` | {str(r['catalog_snapshot'])[:40]} (catalog) | - | - | - | {short_cadence(r['cadence'])} | manual |")
        L.append("")
    path.write_text("\n".join(L))
    print(f"wrote {path}")


def have(cmd: str) -> bool:
    return shutil.which(cmd) is not None


def fetch(url: str, out: Path, dry: bool, meta4: str | None = None, connections: int = 4) -> list[str]:
    out.parent.mkdir(parents=True, exist_ok=True)
    if have("aria2c"):
        if meta4:
            cmd = ["aria2c", "--continue=true", "--max-connection-per-server=4", f"--split={connections}", "--check-integrity=true",
                   "--dir", str(out.parent), "--out", out.name, meta4] if False else \
                  ["aria2c", "--continue=true", f"--split={connections}", "--check-integrity=true", "--follow-metalink=mem",
                   "--dir", str(out.parent), meta4]
        else:
            cmd = ["aria2c", "--continue=true", f"--split={connections}", "--max-connection-per-server=4", "--dir", str(out.parent), "--out", out.name, url]
    elif have("wget"):
        cmd = ["wget", "--continue", "--tries=20", "--waitretry=10", "--progress=dot:giga", "-O", str(out), url]
    else:
        cmd = ["curl", "-L", "--fail", "--retry", "20", "-C", "-", "-o", str(out), url]
    print("  $ " + " ".join(cmd))
    if not dry:
        subprocess.run(cmd, check=True)
    return cmd


def file_hash(path: Path, algo: str) -> str:
    h = hashlib.new(algo)
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(8 * 1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def published_checksum(r: dict) -> tuple[str, str] | None:
    u = r.get("checksum_url")
    if not u:
        return None
    try:
        txt = http(u)[1].decode().strip()
    except Exception:
        return None
    m = re.match(r"([0-9a-fA-F]{32,64})", txt)
    if not m:
        return None
    hx = m.group(1).lower()
    return ("sha256" if len(hx) == 64 else "md5", hx)


def cmd_download(a):
    entries = select(load_catalog(), a.id, a.tier, a.category)
    if not entries:
        sys.exit("nothing selected: use --tier N and/or --id a,b,c")
    dest = Path(a.dest).expanduser()
    dest.mkdir(parents=True, exist_ok=True)
    state = load_state(dest)
    planned_b = sum(entry_bytes(e) or 0 for e in entries)
    planned = planned_b / 1024**3
    free = shutil.disk_usage(dest).free / 1e9
    print(f"Selected {len(entries)} entries, ~{planned_b / 1e9:.3f} GB (decimal; exact-byte sizes where recorded). Free on {dest}: {free:.1f} GB")
    if planned_b * 1.02 > free * 1e9 and not a.dry_run and not a.force:
        sys.exit("Not enough free space (use --force to try anyway, or pick a smaller tier).")
    manual = []
    for e in entries:
        t = e["check"]["type"]
        if t not in ("kiwix", "http", "geofabrik", "protomaps", "dirlist", "omaps") or (e["id"] == "protomaps-region-extract"):
            manual.append(e); continue
        r = resolve(e)
        if r["status"] != "ok" or not r.get("url"):
            print(f"[skip] {e['id']}: could not resolve ({r.get('error', 'no url')})"); continue
        ver = r["latest"]
        have_v = state.get(e["id"], {})
        if have_v.get("version") == ver and (dest / have_v.get("file", "")).exists() and not a.redownload:
            print(f"[ok]   {e['id']} already at {ver}"); continue
        fname = Path(urllib.parse.urlparse(r["url"]).path).name
        sub = e["category"]
        out = dest / sub / fname
        print(f"[get]  {e['id']} -> {out}  ({human(r.get('size'))}, snapshot {ver})")
        fetch(r["url"], out, a.dry_run, meta4=r.get("meta4") if t == "kiwix" else None)
        if a.dry_run:
            continue
        rec = dict(version=ver, date=r.get("date"), file=str(out.relative_to(dest)), url=r["url"],
                   downloaded=dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"))
        pc = published_checksum(r)
        if pc and not a.no_verify:
            algo, want = pc
            got = file_hash(out, algo)
            rec[algo] = got
            if got != want:
                print(f"  !! CHECKSUM MISMATCH for {out} ({algo}) expected {want} got {got}")
                rec["verify"] = "FAILED"
            else:
                print(f"  verified {algo} OK"); rec["verify"] = "ok"
        elif not a.no_verify:
            rec["sha256"] = file_hash(out, "sha256"); rec["verify"] = "recorded (no published checksum)"
            if r.get("b3sum"):
                rec["b3sum_published"] = r["b3sum"]
                print("  publisher gives BLAKE3: run `b3sum " + str(out) + "` and compare with " + r["b3sum"])
        # remove superseded file of the same entry
        old = have_v.get("file")
        if old and old != rec["file"] and (dest / old).exists() and a.prune:
            print(f"  pruning old snapshot {old}"); (dest / old).unlink()
        state[e["id"]] = rec
        save_state(dest, state)
    if manual:
        print("\nManual / app-managed items (see catalog `url` and docs/):")
        for e in manual:
            print(f"  - {e['id']}: {e['url']}")


def cmd_verify(a):
    dest = Path(a.dest).expanduser(); state = load_state(dest); bad = 0
    for k, rec in sorted(state.items()):
        f = dest / rec["file"]
        if not f.exists():
            print(f"[MISSING] {k}: {f}"); bad += 1; continue
        algo = "sha256" if "sha256" in rec else ("md5" if "md5" in rec else None)
        if not algo:
            print(f"[nohash] {k}"); continue
        got = file_hash(f, algo)
        if got == rec[algo]:
            print(f"[ok]     {k} ({algo})")
        else:
            print(f"[BAD]    {k}: {algo} mismatch"); bad += 1
    sys.exit(1 if bad else 0)


def cmd_library(a):
    dest = Path(a.dest).expanduser(); lib = Path(a.out or dest / "library.xml")
    zims = sorted(dest.rglob("*.zim"))
    if not zims:
        sys.exit(f"no .zim files under {dest}")
    if not have("kiwix-manage"):
        print("kiwix-manage not found. Install kiwix-tools (see docs/search-and-serve.md), then run:")
        for z in zims:
            print(f"  kiwix-manage {lib} add {z}")
        return
    if lib.exists():
        lib.unlink()
    for z in zims:
        subprocess.run(["kiwix-manage", str(lib), "add", str(z)], check=True)
    print(f"wrote {lib} with {len(zims)} ZIMs. Serve with:\n  kiwix-serve --port 8080 --library {lib}")


CATEGORY_TITLES = {"reference": "Encyclopedias & reference", "language": "Dictionaries & language", "maps": "Maps & geodata",
                   "books": "Books & literature", "education": "Education", "medical": "Medical", "survival": "Practical, survival & repair",
                   "tech": "Q&A, programming & sysadmin", "software": "Software you need offline", "ai": "Offline AI (optional)",
                   "science": "Science"}


def cmd_catalog_md(a):
    es = load_catalog()
    def md(x):
        return str(x if x is not None else "").replace("|", "/").replace("\n", " ")
    L = ["# Catalog - every source, its snapshot cadence and when to pull it", "",
         "_Generated from `catalog.yaml` by `python3 scripts/okv.py catalog-md`. Do not edit by hand - edit catalog.yaml._", "",
         f"**{len(es)} sources.** Sizes and 'snapshot seen' are as verified on the date in the last column; see [STATUS.md](STATUS.md) for this week's live values.", "",
         "Tier columns: which storage kit includes the item (2 GB / 64 GB / 256 GB / 1 TB / 4 TB). See README.", ""]
    slug = lambda t: re.sub(r"[^a-z0-9 -]", "", t.lower()).replace(" ", "-")  # GitHub heading anchors
    L.append("Jump to: " + " - ".join(f"[{t}](#{slug(t)})" for c, t in CATEGORY_TITLES.items() if any(e['category'] == c for e in es)))
    L.append("")
    for c, title in CATEGORY_TITLES.items():
        rows = [e for e in es if e["category"] == c]
        if not rows:
            continue
        L += [f"## {title}", "", "| Source | Snapshot seen | Size | Publisher cadence | When to pull | License | Tiers | Verified |", "|---|---|---|---|---|---|---|---|"]
        for e in rows:
            size = f"{e['size_gb']:.2f} GB" if e.get("size_gb") else "?"
            if e.get("size_gb") and e["size_gb"] >= 10:
                size = f"{e['size_gb']:.0f} GB"
            tiers = " ".join(TIER_LABEL[t] for t in e.get("tiers") or []) or "-"
            name = f"[{md(e['name'])}]({e['url']})" if str(e.get("url", "")).startswith("http") else md(e["name"])
            extra = []
            if e.get("size_note"): extra.append(e["size_note"])
            if e.get("notes"): extra.append(e["notes"])
            nm = name + (f"<br><sub>{md(' '.join(extra))}</sub>" if extra else "") + f"<br><sub>`{e['id']}`</sub>"
            L.append(f"| {nm} | {md(e.get('snapshot_seen'))} | {size} | {md(e.get('cadence'))} | {md(e.get('refresh'))} | {md(e.get('license'))} | {tiers} | {e.get('verified_on')} |")
        L.append("")
    Path(a.out).write_text("\n".join(L))
    print(f"wrote {a.out} ({len(es)} entries)")


KIT_TEXT = {
    2: ("Grab-and-go kit - 2 GB (USB stick / microSD / phone)",
        "The smallest kit: the intro sections of Wikipedia's top ~50k articles, a medicine subset, Wikivoyage and Simple English Wiktionary without images, "
        "first-aid, water, food-preservation, knots, camping and repair guides, one example Organic Maps region (swap in your own), "
        "and the Android reader + maps APKs so a phone can use it with no other software."),
    64: ("Pocket kit - 64 GB (phone / microSD / USB stick)", "Intro-only Wikipedia plus every high-value medical, survival, repair and how-to collection, maps of your home region, and the reader apps."),
    256: ("Household kit - 256 GB", "Full English Wikipedia with images, Wiktionary, the Wikimedia sister projects, open textbooks, practical Stack Exchange sites, field manuals, regional maps, and a small local LLM."),
    1000: ("Library kit - 1 TB", "Adds all of Project Gutenberg, Stack Overflow, Khan Academy (Kolibri), a whole-planet vector basemap, continent-scale OSM data and more models."),
    4000: ("Archive kit - 4 TB+", "Adds raw data for rebuilding everything: OSM planet, Wikidata, the enwiki XML dump, global terrain, a planet geocoder, TED, Survivor Library, every remaining large ZIM."),
}


def cmd_kits_md(a):
    es = load_catalog()
    L = ["# Storage kits - exact contents and totals", "",
         "_Generated from `catalog.yaml` by `python3 scripts/okv.py kits-md`. From the 64 GB kit up, each kit includes everything in the smaller kits unless a larger, better variant replaces it. "
         "The 2 GB grab-and-go kit is curated separately: it uses smaller variants (Wikipedia top-articles mini, medicine mini, Wikivoyage nopic) and is not a subset of the 64 GB kit._", "",
         "Sizes are catalog sizes (Kiwix listings use binary units, so add ~7% for real bytes) and change with every snapshot - run `python3 scripts/okv.py plan --tier N --disk-gb <your disk>` before buying a drive.",
         "Download any kit with `python3 scripts/okv.py download --kit 2gb --dest /path/to/vault` (or `--tier 64`, `--kit 1tb` ...; add `--dry-run` first).", ""]
    for t in TIERS:
        rows = [e for e in es if t in (e.get("tiers") or [])]
        title, blurb = KIT_TEXT[t]
        if t in KIT_CAPACITY_BYTES:
            tot_b = sum(entry_bytes(e) or 0 for e in rows)
            cap = KIT_CAPACITY_BYTES[t]
            L += [f"## {title}", "", blurb, "",
                  f"**{len(rows)} items, {tot_b / 1e9:.3f} GB** ({int(tot_b):,} bytes, decimal GB = {tot_b / 1024**3:.3f} GiB). "
                  f"A {kit_name(t)} drive ({cap / 1e9:.1f} GB) keeps **{(cap - tot_b) / 1e9:.3f} GB ({100 * (cap - tot_b) / cap:.0f}%) free**. "
                  "Sizes are exact file sizes from 1-byte range requests, rechecked 2026-12-07.", "",
                  "| id | item | size (MB) | category |", "|---|---|---|---|"]
            for e in sorted(rows, key=lambda e: (e["category"], -(entry_bytes(e) or 0))):
                b_ = entry_bytes(e)
                L.append(f"| `{e['id']}` | {e['name']} | {b_ / 1e6:.1f} MB | {e['category']} |" if b_ else f"| `{e['id']}` | {e['name']} | ? | {e['category']} |")
            L += ["", "**Left out on purpose (too big for 2 GB):** CIA World Factbook final edition (407 MB) and Appropedia (582 MB) - either one would push the kit to ~1.9-2.1 GB; "
                  "Ready.gov (1.9 GB), iFixit (3.3 GB), WikiMed (2.1 GB), the post-disaster collection (615 MB), full Wikipedia mini (13 GB). "
                  "With the Factbook added the kit would be 1.960 GB (40 MB free, too tight once a drive is formatted). "
                  "If your own map region is bigger than the 74 MB example, see the swap list in the README.", ""]
            continue
        tot = sum(e.get("size_gb") or 0 for e in rows)
        L += [f"## {title}", "", blurb, "", f"**{len(rows)} items, {tot:.1f} GB** (catalog sizes; leave 10% free).", "",
              "| id | item | size | category |", "|---|---|---|---|"]
        for e in sorted(rows, key=lambda e: (e["category"], -(e.get("size_gb") or 0))):
            sz = f"{e['size_gb']:.2f} GB" if e.get("size_gb") is not None else "app-managed / varies"
            L.append(f"| `{e['id']}` | {e['name']} | {sz} | {e['category']} |")
        L.append("")
    Path(a.out).write_text("\n".join(L))
    print(f"wrote {a.out}")


def main(argv=None):
    p = argparse.ArgumentParser(prog="okv", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)

    def sel(sp):
        sp.add_argument("--id", action="append", help="entry id(s), comma separated; repeatable")
        sp.add_argument("--tier", "--kit", dest="tier", type=kit_arg, metavar="KIT",
                        help="storage kit: 2gb, 64, 256, 1tb (=1000), 4tb (=4000)")
        sp.add_argument("--category")
    s = sub.add_parser("list"); sel(s); s.set_defaults(fn=cmd_list)
    s = sub.add_parser("plan"); sel(s); s.add_argument("--disk-gb", type=float); s.add_argument("-v", "--verbose", action="store_true"); s.set_defaults(fn=cmd_plan)
    s = sub.add_parser("check"); sel(s)
    s.add_argument("--local", help="your vault directory (compares with .okv-state.json)")
    s.add_argument("--json"); s.add_argument("--status-md"); s.add_argument("--workers", type=int, default=8)
    s.add_argument("--fail-on-error", action="store_true"); s.add_argument("-v", "--verbose", action="store_true"); s.set_defaults(fn=cmd_check)
    s = sub.add_parser("download"); sel(s)
    s.add_argument("--dest", required=True); s.add_argument("--dry-run", action="store_true"); s.add_argument("--force", action="store_true")
    s.add_argument("--redownload", action="store_true"); s.add_argument("--no-verify", action="store_true")
    s.add_argument("--prune", action="store_true", help="delete the superseded snapshot after a successful update"); s.set_defaults(fn=cmd_download)
    s = sub.add_parser("verify"); s.add_argument("--dest", required=True); s.set_defaults(fn=cmd_verify)
    s = sub.add_parser("library"); s.add_argument("--dest", required=True); s.add_argument("--out"); s.set_defaults(fn=cmd_library)
    s = sub.add_parser("catalog-md"); s.add_argument("--out", default=str(ROOT / "CATALOG.md")); s.set_defaults(fn=cmd_catalog_md)
    s = sub.add_parser("kits-md"); s.add_argument("--out", default=str(ROOT / "KITS.md")); s.set_defaults(fn=cmd_kits_md)
    a = p.parse_args(argv)
    a.fn(a)


if __name__ == "__main__":
    main()
