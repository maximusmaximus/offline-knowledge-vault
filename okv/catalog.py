"""Catalog management, schema validation, live resolvers, auto-updating sync & Markdown generation."""
from __future__ import annotations

import concurrent.futures as cf
import copy
import datetime as dt
import gzip
import json
import os
import re
import socket
import ssl
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

try:
    import yaml
except ImportError:  # pragma: no cover
    sys.exit("PyYAML is required: pip install pyyaml  (or apt install python3-yaml)")

from . import (
    CATEGORY_TITLES,
    KIT_ALIASES,
    KIT_CAPACITY_BYTES,
    KIT_TEXT,
    RAW_BASE_URL,
    STATE_FILE,
    TIER_LABEL,
    TIERS,
    UA,
    entry_bytes,
    find_root,
    human_bytes,
    kit_name,
)

REQUIRED_ENTRY_KEYS = ("id", "name", "category", "url", "check")
DOWNLOADABLE_CHECK_TYPES = (
    "kiwix",
    "http",
    "geofabrik",
    "protomaps",
    "dirlist",
    "omaps",
    "github_release_asset",
    "huggingface",
    "pirateface",
)

_IPV4_ONLY = os.environ.get("OKV_IPV4") == "1"
_cache_lock = threading.Lock()
_cache: dict[str, str] = {}
_geofabrik_index: dict[str, dict] | None = None
_gh_api_rate_limited: bool = False


def _force_ipv4() -> None:
    """Prefer IPv4 when hosts publish AAAA records on IPv4-only CI runners."""
    global _IPV4_ONLY
    if getattr(socket, "_okv_patched", False):
        return
    orig = socket.getaddrinfo

    def v4(host, *a, **k):
        res = orig(host, *a, **k)
        only4 = [r for r in res if r[0] == socket.AF_INET]
        return only4 or res

    socket.getaddrinfo = v4  # type: ignore[assignment]
    socket._okv_patched = True  # type: ignore[attr-defined]
    _IPV4_ONLY = True


if _IPV4_ONLY:
    _force_ipv4()


def today() -> dt.date:
    return dt.datetime.now(dt.timezone.utc).date()


def clear_http_cache() -> None:
    global _geofabrik_index, _gh_api_rate_limited
    with _cache_lock:
        _cache.clear()
        _geofabrik_index = None
        _gh_api_rate_limited = False


_SSL_CTX: ssl.SSLContext | None = None
_SSL_LOCK = threading.Lock()


def get_ssl_context() -> ssl.SSLContext:
    """Return a strict TLS context enriched with OS intermediate CA certs on Windows.

    Python's default `ssl.create_default_context()` on Windows loads only the `ROOT` store and
    omits Windows's `CA` intermediate store, causing strict verification failures on legitimate
    servers (e.g. `ftp.gwdg.de` for Geofabrik Europe/North America) that rely on AIA / OS intermediates.
    """
    global _SSL_CTX
    if _SSL_CTX is not None:
        return _SSL_CTX
    with _SSL_LOCK:
        if _SSL_CTX is not None:
            return _SSL_CTX
        ctx = ssl.create_default_context()
        if sys.platform == "win32" and hasattr(ssl, "enum_certificates"):
            try:
                for cert, enc, _trust in ssl.enum_certificates("CA"):
                    if enc == "x509_asn":
                        try:
                            ctx.load_verify_locations(cadata=cert)
                        except Exception:
                            pass
            except Exception:
                pass
        _SSL_CTX = ctx
        return ctx


def http(url: str, *, data_range: str | None = None, timeout: int = 60, retries: int = 3):
    """Fetch URL with retry, GitHub/HF auth token support, and optional range header."""
    hdrs = {"User-Agent": UA}
    if data_range:
        hdrs["Range"] = data_range
    if "api.github.com" in url and os.environ.get("GITHUB_TOKEN"):
        hdrs["Authorization"] = "Bearer " + os.environ["GITHUB_TOKEN"]
    if "huggingface.co" in url and os.environ.get("HF_TOKEN"):
        hdrs["Authorization"] = "Bearer " + os.environ["HF_TOKEN"]
    last: Exception | None = None
    ssl_ctx = get_ssl_context()
    for i in range(retries):
        try:
            req = urllib.request.Request(url, headers=hdrs)
            resp = urllib.request.urlopen(req, timeout=timeout, context=ssl_ctx)
            body = resp.read() if not data_range else resp.read(1)
            return resp, body
        except urllib.error.HTTPError as e:
            if e.code in (401, 403, 404, 410):
                raise
            last = e
        except Exception as e:
            last = e
            if "Network is unreachable" in str(e) or "No route to host" in str(e):
                _force_ipv4()
        time.sleep(min(2 * (i + 1), 8))
    assert last is not None
    raise last


def _get_text(url: str) -> str:
    with _cache_lock:
        if url in _cache:
            return _cache[url]
    text = http(url)[1].decode("utf-8", "replace")
    with _cache_lock:
        _cache[url] = text
    return text


def kiwix_size(s: str) -> int:
    m = re.match(r"([\d.]+)([KMGT]?)", s.strip())
    if not m:
        return 0
    mult = {"": 1, "K": 1024, "M": 1024**2, "G": 1024**3, "T": 1024**4}[m.group(2)]
    return int(float(m.group(1)) * mult)


def parse_http_date(s: str | None) -> str | None:
    if not s:
        return None
    try:
        return dt.datetime.strptime(s, "%a, %d %b %Y %H:%M:%S %Z").strftime("%Y-%m-%d")
    except ValueError:
        return s


def natural_version_key(s: str) -> list[tuple[int, Any]]:
    """Sort versions naturally so 3.8.10 > 3.8.2 and 2026-11a > 2026-11."""
    parts = re.split(r"(\d+)", str(s))
    key: list[tuple[int, Any]] = []
    for p in parts:
        if not p:
            continue
        if p.isdigit():
            key.append((0, int(p)))
        else:
            key.append((1, p.lower()))
    return key


def catalog_path(root: Path | None = None) -> Path:
    return (root or find_root()) / "catalog.yaml"


def load_catalog_doc(path: Path | None = None) -> dict:
    p = path or catalog_path()
    with open(p, encoding="utf-8") as f:
        return yaml.safe_load(f)


def load_catalog(path: Path | None = None) -> list[dict]:
    return load_catalog_doc(path)["entries"]


def save_catalog_doc(doc: dict, path: Path | None = None) -> None:
    p = path or catalog_path()
    tmp = p.with_suffix(".yaml.tmp")
    dumped = yaml.safe_dump(doc, sort_keys=False, allow_unicode=True, width=140)
    tmp.write_text(dumped, encoding="utf-8")
    os.replace(tmp, p)


def validate_catalog(entries: list[dict]) -> list[str]:
    """Validate catalog integrity and return a list of human-readable errors (empty = valid)."""
    errors: list[str] = []
    seen: set[str] = set()
    if not isinstance(entries, list) or not entries:
        return ["catalog entries must be a non-empty list"]
    for idx, e in enumerate(entries):
        if not isinstance(e, dict):
            errors.append(f"entry #{idx} is not a mapping")
            continue
        eid = e.get("id")
        for k in REQUIRED_ENTRY_KEYS:
            if k not in e or e[k] in (None, ""):
                errors.append(f"entry '{eid or idx}' missing required key '{k}'")
        if eid:
            if eid in seen:
                errors.append(f"duplicate entry id '{eid}'")
            seen.add(eid)
        chk = e.get("check")
        if not isinstance(chk, dict) or not chk.get("type"):
            errors.append(f"entry '{eid}' has invalid check block")
        else:
            ctype = chk["type"]
            if ctype not in RESOLVERS and ctype != "none":
                errors.append(f"entry '{eid}' has unknown check.type '{ctype}'")
        tiers = e.get("tiers")
        if tiers is not None:
            if not isinstance(tiers, list) or any(t not in TIERS for t in tiers):
                errors.append(f"entry '{eid}' has invalid tiers: {tiers}")
        sb = e.get("size_bytes")
        if sb is not None and (not isinstance(sb, (int, float)) or sb < 0):
            errors.append(f"entry '{eid}' has invalid size_bytes: {sb}")
    return errors


def load_state(dest: Path) -> dict:
    f = dest / STATE_FILE
    if not f.exists():
        return {}
    try:
        return json.loads(f.read_text(encoding="utf-8"))
    except Exception:
        return {}


def save_state(dest: Path, st: dict) -> None:
    f = dest / STATE_FILE
    tmp = f.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(st, indent=2, sort_keys=True), encoding="utf-8")
    os.replace(tmp, f)


def is_entry_downloadable(e: dict) -> bool:
    chk = e.get("check") or {}
    t = chk.get("type", "none")
    if e.get("id") == "protomaps-region-extract":
        return False
    if t in DOWNLOADABLE_CHECK_TYPES:
        return True
    return t == "github_release" and bool(chk.get("source_zip"))


def short_cadence(c: str | None) -> str:
    c = c or ""
    low = c.lower()
    if "frozen" in low or "discontinued" in low:
        return "FROZEN"
    if "no prebuilt" in low:
        return "Self-built"
    # Pick the cadence keyword that appears EARLIEST in the publisher statement
    # (so "Weekly full dump; daily diffs" -> "Weekly", "Regenerated periodically (MARC daily)" -> "Periodic").
    patterns: list[tuple[str, str]] = [
        ("Daily", r"\bdaily\b"),
        ("Continuous", r"\bcontinuous\b"),
        ("Weekly", r"\bweekly\b"),
        ("Biweekly", r"\b(?:biweekly|twice a month)\b"),
        ("Monthly", r"\bmonthly\b"),
        ("56-day", r"\b56-day\b"),
        ("Quarterly", r"\bquarterly\b"),
        ("Irregular", r"\birregular\b"),
        ("Static", r"\bstatic\b"),
        ("Periodic", r"\b(?:periodic(?:ally)?|few releases|several releases|every few months|point release|recurring|errata)\b"),
    ]
    best: tuple[int, str] | None = None
    for label, pat in patterns:
        m = re.search(pat, low)
        if m:
            pos = m.start()
            if best is None or pos < best[0]:
                best = (pos, label)
    if best:
        return best[1]
    return c.split(";")[0][:24] if c else "Unknown"


def select_entries(
    entries: list[dict],
    ids: list[str] | None = None,
    tier: int | str | None = None,
    category: str | None = None,
) -> list[dict]:
    out = list(entries)
    if ids:
        want: set[str] = set()
        for i in ids:
            want |= {x.strip() for x in str(i).split(",") if x.strip()}
        missing = want - {e["id"] for e in entries}
        if missing:
            raise ValueError(f"unknown id(s): {', '.join(sorted(missing))}  (try: okv list)")
        out = [e for e in out if e["id"] in want]
    if tier is not None:
        t_val = KIT_ALIASES.get(str(tier).lower())
        if t_val is None:
            raise ValueError(f"unknown kit '{tier}' (use 2gb, 64, 256, 1tb, 4tb, 8tb)")
        out = [e for e in out if t_val in (e.get("tiers") or [])]
    if category:
        out = [e for e in out if e["category"] == category]
    return out


# ----------------------------------------------------------------- resolvers

class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None


def _redirect_target(url: str) -> str | None:
    try:
        urllib.request.build_opener(_NoRedirect).open(
            urllib.request.Request(url, method="HEAD", headers={"User-Agent": UA}),
            timeout=30,
        )
    except urllib.error.HTTPError as e:
        if e.code in (301, 302, 303, 307, 308):
            loc = e.headers.get("Location")
            return urllib.parse.urljoin(url, loc) if loc else None
    except Exception:
        return None
    return None


def r_kiwix(c: dict) -> dict:
    base = f"https://download.kiwix.org/zim/{c['dir']}/"
    txt = _get_text(base)
    rx = re.compile(
        r'<a href="('
        + re.escape(c["prefix"])
        + r'_(\d{4}-\d\d[a-z]?)\.zim)">.*?</a>\s+(\d{4}-\d\d-\d\d) \d\d:\d\d\s+(\S+)'
    )
    hits = sorted(rx.findall(txt), key=lambda h: natural_version_key(h[1]))
    if not hits:
        raise RuntimeError(f"no {c['prefix']}_YYYY-MM.zim in {base}")
    fname, ver, mdate, size = hits[-1]
    return dict(
        latest=ver,
        date=mdate,
        size=kiwix_size(size),
        url=base + fname,
        checksum_url=base + fname + ".sha256",
        meta4=base + fname + ".meta4",
        history=[h[1] for h in hits],
        history_dates=[{"version": h[1], "date": h[2], "size": kiwix_size(h[3])} for h in hits],
    )


def r_http(c: dict) -> dict:
    try:
        resp, _ = http(c["url"], data_range="bytes=0-0")
    except urllib.error.HTTPError as ex:
        if ex.code not in (416, 501, 503):
            raise
        req = urllib.request.Request(c["url"], method="HEAD", headers={"User-Agent": UA})
        resp = urllib.request.urlopen(req, timeout=60)
    size = None
    cr = resp.headers.get("Content-Range")
    if cr and "/" in cr:
        try:
            size = int(cr.split("/")[-1])
        except ValueError:
            size = None
    elif resp.headers.get("Content-Length") and resp.status == 200:
        try:
            size = int(resp.headers["Content-Length"])
        except ValueError:
            size = None
    d = parse_http_date(resp.headers.get("Last-Modified"))
    final = resp.geturl() if hasattr(resp, "geturl") else c["url"]
    req_name = urllib.parse.unquote(Path(urllib.parse.urlparse(c["url"]).path).name)
    final_name = urllib.parse.unquote(Path(urllib.parse.urlparse(final).path).name)
    cd = resp.headers.get("Content-Disposition") or ""
    cd_m = re.search(r'filename\*?=(?:UTF-8\'\')?"?([^";\r\n]+)"?', cd, re.I)
    cd_name = urllib.parse.unquote(Path(cd_m.group(1).strip()).name) if cd_m else ""
    best_name = cd_name or final_name or req_name
    latest = final_name if (final_name and final_name != req_name and "." in final_name) else (d or "?")
    out: dict[str, Any] = dict(latest=latest, date=d, size=size, url=c["url"])
    if best_name and best_name not in (".", ".."):
        out["file_name"] = best_name
    if c.get("checksum_suffix"):
        out["checksum_url"] = c["url"] + c["checksum_suffix"]
    return out


def _extract_iso_date(label: str) -> str | None:
    m = re.search(r"(\d{4})-?(\d\d)-?(\d\d)", label)
    if m:
        y, mo, da = int(m.group(1)), int(m.group(2)), int(m.group(3))
        if 1990 <= y <= 2100 and 1 <= mo <= 12 and 1 <= da <= 31:
            return f"{y:04d}-{mo:02d}-{da:02d}"
    m6 = re.fullmatch(r"(\d\d)(\d\d)(\d\d)", label)
    if m6:
        return f"20{m6.group(1)}-{m6.group(2)}-{m6.group(3)}"
    return None


def r_dirlist(c: dict) -> dict:
    txt = _get_text(c["url"])
    raw_hits = re.findall(c["regex"], txt)
    hits = sorted({h[0] if isinstance(h, tuple) else h for h in raw_hits}, key=natural_version_key)
    if not hits:
        raise RuntimeError(f"no match in listing {c['url']}")
    latest = hits[-1]
    date = _extract_iso_date(latest)
    url = None
    if c.get("file_template"):
        url = urllib.parse.urljoin(c["url"], c["file_template"].format(latest=latest))
    elif re.search(r"\.(iso|pbf|zim|zip|bz2|gz|apk|tar\.gz|tar\.xz|txz|xz|exe|msi|dmg|appimage|deb|rpm|ova)$", latest, re.I):
        url = urllib.parse.urljoin(c["url"], latest)
    size = None
    if url and c.get("probe_size"):
        try:
            hr = urllib.request.urlopen(
                urllib.request.Request(url, method="HEAD", headers={"User-Agent": UA}),
                timeout=30,
            )
            if hr.headers.get("Content-Length"):
                size = int(hr.headers["Content-Length"])
            if not date:
                date = parse_http_date(hr.headers.get("Last-Modified"))
        except Exception:
            pass
    out: dict[str, Any] = dict(latest=latest, date=date, size=size, url=url, history=hits[-20:])
    if url and c.get("checksum_suffix"):
        out["checksum_url"] = url + c["checksum_suffix"]
    return out


def r_geofabrik(c: dict) -> dict:
    global _geofabrik_index
    with _cache_lock:
        idx = _geofabrik_index
    if idx is None:
        raw = json.loads(_get_text("https://download.geofabrik.de/index-v1-nogeom.json"))
        idx = {f["properties"]["id"]: f["properties"] for f in raw["features"]}
        with _cache_lock:
            _geofabrik_index = idx
    p = idx[c["region"]]
    state = _get_text(p["urls"]["updates"] + "/state.txt")
    m = re.search(r"timestamp=(\S+)", state)
    if not m:
        raise RuntimeError("missing timestamp in geofabrik state.txt")
    ts = m.group(1).replace("\\:", ":")
    url = p["urls"]["pbf"]
    dated = _redirect_target(url)
    if dated:
        url = dated.replace("http://", "https://", 1)
    return dict(latest=ts, date=ts[:10], size=None, url=url, checksum_url=url + ".md5")


def r_protomaps(c: dict) -> dict:
    builds = sorted(
        json.loads(_get_text("https://build-metadata.protomaps.dev/builds.json")),
        key=lambda x: x["key"],
    )
    b = builds[-1]
    k = b["key"].split(".")[0]
    hist_dates = []
    for item in builds[-14:]:
        ik = item["key"].split(".")[0]
        if len(ik) >= 8 and ik[:8].isdigit():
            hist_dates.append({
                "version": ik,
                "date": f"{ik[:4]}-{ik[4:6]}-{ik[6:8]}",
                "size": item.get("size"),
            })
    return dict(
        latest=f"{k} (v{b.get('version')})",
        date=f"{k[:4]}-{k[4:6]}-{k[6:8]}",
        size=b["size"],
        url="https://build.protomaps.com/" + b["key"],
        b3sum=b.get("b3sum"),
        history=[h["version"] for h in hist_dates],
        history_dates=hist_dates,
    )


def _github_web_tags(repo: str, include_prerelease: bool = False) -> tuple[str, str | None, list[tuple[str, str | None]]]:
    """Rate-limit-free fallback using GitHub web release pages when api.github.com returns 403."""
    eff_repo = repo
    latest_tag: str | None = None
    url_latest = f"https://github.com/{repo}/releases/latest"
    for _ in range(3):
        redir = _redirect_target(url_latest)
        if not redir:
            break
        m_repo = re.search(r"github\.com/([^/]+/[^/]+)/releases", redir)
        if m_repo:
            eff_repo = m_repo.group(1)
        if "/releases/tag/" in redir:
            latest_tag = urllib.parse.unquote(redir.split("/releases/tag/", 1)[1].split("?", 1)[0].rstrip("/"))
            break
        url_latest = redir
    html = _get_text(f"https://github.com/{eff_repo}/releases")
    tags: list[tuple[str, str | None]] = []
    seen: set[str] = set()
    # Extract release tags in page order alongside nearby <relative-time datetime="...">
    for m in re.finditer(re.escape(f"/{eff_repo}/releases/tag/") + r'([^"\'#?<>]+)', html):
        tag = urllib.parse.unquote(m.group(1).rstrip("/"))
        if tag in seen:
            continue
        seen.add(tag)
        if not include_prerelease and re.search(r"(?:^|[-_.])(alpha|beta|rc\d*|pre|snapshot|continuous|dev)(?:$|[-_.\d])", tag, re.I):
            if tag != latest_tag:
                continue
        window = html[m.start() : m.start() + 3500]
        dm = re.search(r'datetime="(\d{4}-\d{2}-\d{2})', window)
        tags.append((tag, dm.group(1) if dm else None))
    if latest_tag and latest_tag not in {t for t, _ in tags}:
        tags.insert(0, (latest_tag, None))
    elif latest_tag:
        # Ensure latest_tag is tried first
        tags = sorted(tags, key=lambda x: 0 if x[0] == latest_tag else 1)
    return eff_repo, latest_tag, tags


def _probe_content_length(url: str) -> int | None:
    try:
        hr = urllib.request.urlopen(
            urllib.request.Request(url, method="HEAD", headers={"User-Agent": UA}),
            timeout=25,
        )
        if hr.headers.get("Content-Length"):
            return int(hr.headers["Content-Length"])
    except Exception:
        pass
    return None


def _apply_github_source_zip(res: dict, repo: str, c: dict) -> dict:
    """When `source_zip: true` is set on a github_release check, resolve directly to the tagged source .zip."""
    if not c.get("source_zip"):
        return res
    tag = str(res.get("latest") or "").strip()
    if not tag:
        return res
    repo_name = repo.rstrip("/").split("/")[-1]
    res["url"] = f"https://github.com/{repo}/archive/refs/tags/{urllib.parse.quote(tag)}.zip"
    res["file_name"] = f"{repo_name}-{tag}.zip"
    return res


def r_github_release(c: dict) -> dict:
    global _gh_api_rate_limited
    repo = c["repo"]
    if not _gh_api_rate_limited:
        try:
            rels = json.loads(_get_text(f"https://api.github.com/repos/{repo}/releases?per_page=10"))
            stable = [r for r in rels if not r.get("draft") and (c.get("include_prerelease") or not r.get("prerelease"))]
            if stable:
                d = stable[0]
                hist_dates = [
                    {"version": r["tag_name"], "date": (r.get("published_at") or "")[:10]}
                    for r in reversed(stable)
                    if r.get("published_at")
                ]
                return _apply_github_source_zip(dict(
                    latest=d["tag_name"],
                    date=(d.get("published_at") or "")[:10],
                    size=None,
                    url=d["html_url"],
                    history=[h["version"] for h in hist_dates],
                    history_dates=hist_dates,
                ), repo, c)
        except urllib.error.HTTPError as ex:
            if ex.code == 403:
                _gh_api_rate_limited = True
        except Exception:
            pass
    if not _gh_api_rate_limited:
        try:
            d = json.loads(_get_text(f"https://api.github.com/repos/{repo}/releases/latest"))
            return _apply_github_source_zip(
                dict(latest=d["tag_name"], date=d["published_at"][:10], size=None, url=d["html_url"]),
                repo, c,
            )
        except urllib.error.HTTPError as ex:
            if ex.code == 403:
                _gh_api_rate_limited = True
            else:
                raise
    eff_repo, latest_tag, tags = _github_web_tags(repo, include_prerelease=bool(c.get("include_prerelease")))
    if not tags:
        raise RuntimeError(f"no releases found in {repo}")
    tag, dstr = tags[0]
    hist_dates = [{"version": t, "date": dt_s} for t, dt_s in reversed(tags[:10]) if dt_s]
    return _apply_github_source_zip(dict(
        latest=tag,
        date=dstr,
        size=None,
        url=f"https://github.com/{eff_repo}/releases/tag/{urllib.parse.quote(tag)}",
        history=[h["version"] for h in hist_dates],
        history_dates=hist_dates,
    ), eff_repo, c)


def r_github_release_asset(c: dict) -> dict:
    """Resolve the newest GitHub release containing an asset matching `asset_regex`."""
    global _gh_api_rate_limited
    repo = c["repo"]
    rx = re.compile(c["asset_regex"])
    per_page = int(c.get("per_page", 15))
    ck_rx = re.compile(c["checksum_regex"]) if c.get("checksum_regex") else None
    rels = None
    if not _gh_api_rate_limited:
        try:
            rels = json.loads(_get_text(f"https://api.github.com/repos/{repo}/releases?per_page={per_page}"))
        except urllib.error.HTTPError as ex:
            if ex.code == 403:
                _gh_api_rate_limited = True
            else:
                raise
    if rels is not None:
        matched_rel = None
        matched_asset = None
        hist_dates: list[dict] = []
        checksum_url = None
        for r in rels:
            if r.get("draft"):
                continue
            if r.get("prerelease") and not c.get("include_prerelease"):
                continue
            hit = next((a for a in r.get("assets", []) if rx.search(a["name"])), None)
            if hit:
                pub = (r.get("published_at") or "")[:10]
                if pub:
                    hist_dates.append({"version": r["tag_name"], "date": pub, "size": hit.get("size")})
                if matched_rel is None:
                    matched_rel = r
                    matched_asset = hit
                    if ck_rx:
                        ck_hit = next((a for a in r.get("assets", []) if ck_rx.search(a["name"])), None)
                        if ck_hit:
                            checksum_url = ck_hit["browser_download_url"]
        if not matched_rel or not matched_asset:
            raise RuntimeError(f"no release asset matching {c['asset_regex']} in {repo}")
        hist_dates.reverse()
        out: dict[str, Any] = dict(
            latest=matched_rel["tag_name"],
            date=(matched_rel.get("published_at") or "")[:10],
            size=matched_asset.get("size"),
            url=matched_asset["browser_download_url"],
            asset_name=matched_asset["name"],
            release_url=matched_rel["html_url"],
            history=[h["version"] for h in hist_dates],
            history_dates=hist_dates,
        )
        if checksum_url:
            out["checksum_url"] = checksum_url
        return out

    # Rate-limit-free fallback via GitHub expanded_assets HTML
    eff_repo, _, tags = _github_web_tags(repo, include_prerelease=bool(c.get("include_prerelease")))
    for tag, dstr in tags[:8]:
        try:
            ahtml = _get_text(f"https://github.com/{eff_repo}/releases/expanded_assets/{urllib.parse.quote(tag)}")
        except Exception:
            continue
        hrefs = re.findall(r'href="(/' + re.escape(eff_repo) + r'/releases/download/[^"]+)"', ahtml)
        names_urls = [(urllib.parse.unquote(h.rsplit("/", 1)[-1]), "https://github.com" + h) for h in hrefs]
        hit = next(((n, u) for n, u in names_urls if rx.search(n)), None)
        if hit:
            aname, aurl = hit
            ck_url = next((u for n, u in names_urls if ck_rx and ck_rx.search(n)), None) if ck_rx else None
            sz = _probe_content_length(aurl)
            out_fb: dict[str, Any] = dict(
                latest=tag,
                date=dstr,
                size=sz,
                url=aurl,
                asset_name=aname,
                release_url=f"https://github.com/{eff_repo}/releases/tag/{urllib.parse.quote(tag)}",
                history=[tag],
                history_dates=[{"version": tag, "date": dstr, "size": sz}] if dstr else [],
            )
            if ck_url:
                out_fb["checksum_url"] = ck_url
            return out_fb
    raise RuntimeError(f"no release asset matching {c['asset_regex']} in {repo}")


def r_huggingface(c: dict) -> dict:
    """Resolve a direct-downloadable file (GGUF, VAE, ONNX, or dataset tarball) from Hugging Face Hub with LFS sha256."""
    repo = c["repo"]
    rev = c.get("revision", "main")
    is_dataset = str(c.get("repo_type") or "model").lower() == "dataset"
    api_base = f"https://huggingface.co/api/{'datasets' if is_dataset else 'models'}/{repo}"
    web_base = f"https://huggingface.co/{'datasets/' if is_dataset else ''}{repo}"
    info = json.loads(_get_text(api_base))
    want_file = c.get("file")
    if want_file and "/" in str(want_file):
        parent_dir = str(want_file).rsplit("/", 1)[0]
        tree_url = f"{api_base}/tree/{rev}/{urllib.parse.quote(parent_dir)}"
    else:
        need_recursive = bool(c.get("recursive"))
        tree_url = f"{api_base}/tree/{rev}" + ("?recursive=true" if need_recursive else "")
    tree = json.loads(_get_text(tree_url))
    rx = re.compile(c["file_regex"]) if c.get("file_regex") else None
    hit = None
    for item in tree:
        path = item.get("path", "")
        if want_file and path == want_file:
            hit = item
            break
        if rx and rx.search(path):
            hit = item
            break
    if not hit:
        raise RuntimeError(f"file not found in huggingface repo {repo}: {want_file or c.get('file_regex')}")
    fname = hit["path"]
    lfs = hit.get("lfs") or {}
    size = lfs.get("size") or hit.get("size")
    sha256 = lfs.get("oid")
    mod = (info.get("lastModified") or "")[:10] or None
    commit = (info.get("sha") or "")[:12]
    ver = f"{mod} ({commit})" if (mod and commit) else (commit or mod or "main")
    dl_url = f"{web_base}/resolve/{rev}/{urllib.parse.quote(fname)}?download=true"
    out: dict[str, Any] = dict(
        latest=ver,
        date=mod,
        size=int(size) if size is not None else None,
        url=dl_url,
        file_name=Path(fname).name,
        model_url=web_base,
    )
    if sha256 and len(sha256) == 64:
        out["sha256"] = sha256.lower()
    return out


def r_archive_org(c: dict) -> dict:
    q = urllib.parse.urlencode(
        {
            "q": c["query"],
            "fl[]": ["identifier", "publicdate"],
            "rows": 10,
            "sort[]": "publicdate desc",
            "output": "json",
        },
        doseq=True,
    )
    docs = json.loads(_get_text("https://archive.org/advancedsearch.php?" + q))["response"]["docs"]
    if not docs:
        raise RuntimeError(f"no archive.org docs for query {c['query']}")
    d = docs[0]
    hist_dates = [
        {"version": x["identifier"], "date": (x.get("publicdate") or "")[:10]}
        for x in reversed(docs)
        if x.get("publicdate")
    ]
    return dict(
        latest=d["identifier"],
        date=d["publicdate"][:10],
        size=None,
        url="https://archive.org/details/" + d["identifier"],
        history=[h["version"] for h in hist_dates],
        history_dates=hist_dates,
    )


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
    latest = max(set(recent), key=recent.count)
    return dict(latest=f"monthly maps {latest}", date=latest, size=None, url="https://download.osmand.net/")


def r_omaps(c: dict) -> dict:
    """Organic Maps community mirror: /maps/<YYMMDD>/<file>.mwm."""
    base = "https://omaps.webfreak.org/maps/"
    dirs = sorted(set(re.findall(r'href="\./(\d{6})/"', _get_text(base))))
    hist_dates = [
        {"version": f"map data {d}", "date": f"20{d[:2]}-{d[2:4]}-{d[4:]}"}
        for d in dirs[-12:]
    ]
    for d in reversed(dirs):
        txt = _get_text(f"{base}{d}/")
        m = re.search(
            r'href="\./' + re.escape(urllib.parse.quote(c["file"])) + r'">.*?</a></td>\s*<td title="(\d+) B"',
            txt,
        )
        if m:
            return dict(
                latest=f"map data {d}",
                date=f"20{d[:2]}-{d[2:4]}-{d[4:]}",
                size=int(m.group(1)),
                url=f"{base}{d}/" + urllib.parse.quote(c["file"]),
                history=[h["version"] for h in hist_dates],
                history_dates=hist_dates,
            )
    raise RuntimeError(f"{c['file']} not found on {base}")


def r_pirateface(c: dict) -> dict:
    """Resolve PirateFace-tracked stock/uncensored GGUF models with HF SHA-256 + magnet/webseed."""
    from .pirateface import resolve_pirateface_entry
    return resolve_pirateface_entry(c)


RESOLVERS = {
    "kiwix": r_kiwix,
    "omaps": r_omaps,
    "http": r_http,
    "dirlist": r_dirlist,
    "geofabrik": r_geofabrik,
    "protomaps": r_protomaps,
    "github_release": r_github_release,
    "github_release_asset": r_github_release_asset,
    "huggingface": r_huggingface,
    "pirateface": r_pirateface,
    "archive_org": r_archive_org,
    "osmand": r_osmand,
}


def resolve_entry(e: dict) -> dict:
    """Resolve the newest live snapshot of a catalog entry (never throws)."""
    t = (e.get("check") or {}).get("type", "none")
    if t not in RESOLVERS:
        return dict(status="manual", latest=None)
    try:
        r = RESOLVERS[t](e["check"])
        r["status"] = "ok"
        return r
    except Exception as ex:
        return dict(status="error", error=f"{type(ex).__name__}: {ex}"[:220], latest=None)


def check_entries(
    entries: list[dict],
    *,
    local_dir: Path | None = None,
    workers: int = 8,
) -> list[dict]:
    """Run live checks across entries concurrently and build structured status rows."""
    state = load_state(local_dir) if local_dir else {}
    results: dict[str, dict] = {}
    with cf.ThreadPoolExecutor(max_workers=max(1, workers)) as ex:
        futs = {ex.submit(resolve_entry, e): e for e in entries}
        for f in cf.as_completed(futs):
            results[futs[f]["id"]] = f.result()

    rows: list[dict] = []
    now = today()
    for e in entries:
        r = results[e["id"]]
        ctype = (e.get("check") or {}).get("type", "none")
        row: dict[str, Any] = dict(
            id=e["id"],
            name=e["name"],
            category=e["category"],
            cadence=e.get("cadence"),
            refresh=e.get("refresh"),
            catalog_snapshot=e.get("snapshot_seen"),
            verified_on=str(e.get("verified_on") or ""),
            **r,
        )
        age = None
        if r.get("date"):
            try:
                age = (now - dt.date.fromisoformat(str(r["date"])[:10])).days
            except ValueError:
                pass
        row["age_days"] = age
        flag = ""
        if r["status"] == "ok":
            cat_snap = str(e.get("snapshot_seen") or "")
            lat = str(r.get("latest") or "")
            if ctype in ("kiwix", "github_release", "github_release_asset", "huggingface", "pirateface", "dirlist") and lat and lat != cat_snap:
                if ctype == "kiwix" or natural_version_key(lat) != natural_version_key(cat_snap):
                    flag = "NEWER than catalog"
            elif (
                ctype == "omaps"
                and lat
                and lat.replace("map data ", "") not in cat_snap
            ):
                flag = "NEWER than catalog"
            elif (
                r.get("date")
                and str(r["date"]) > str(e.get("verified_on") or "")
                and ctype not in ("geofabrik", "protomaps")
                and not re.match(r"(Daily|Continuous)", e.get("cadence") or "", re.I)
            ):
                flag = "updated since catalog"
            elif ctype in ("protomaps", "geofabrik", "osmand", "archive_org") and lat and lat != cat_snap:
                if r.get("date") and str(r["date"]) > str(e.get("verified_on") or ""):
                    flag = "updated since catalog"
        if local_dir:
            have = state.get(e["id"])
            if not have:
                flag = (flag + "; " if flag else "") + "not downloaded"
            elif (
                r.get("latest")
                and have.get("version") != r["latest"]
                and ctype in ("kiwix", "protomaps", "dirlist", "archive_org", "github_release_asset", "huggingface", "omaps")
            ):
                flag = (flag + "; " if flag else "") + f"STALE local ({have.get('version')})"
            elif r.get("date") and have.get("date") and str(have["date"]) < str(r["date"]):
                flag = (flag + "; " if flag else "") + f"STALE local ({have.get('date')})"
            else:
                flag = (flag + "; " if flag else "") + "local up to date"
        row["flag"] = flag
        rows.append(row)
    return rows


def sync_catalog_from_rows(
    doc: dict,
    rows: list[dict],
    *,
    only_ids: set[str] | None = None,
    dry_run: bool = False,
) -> tuple[dict, list[dict]]:
    """Safely update catalog entries to verified newer live snapshots without losing history.

    Returns (updated_doc, changes_list). Only modifies an entry when status == 'ok',
    the resolved version/date is verified newer, and size (when returned) is positive.
    """
    row_map = {r["id"]: r for r in rows}
    new_doc = copy.deepcopy(doc)
    today_str = today().isoformat()
    changes: list[dict] = []

    for e in new_doc["entries"]:
        eid = e["id"]
        if only_ids and eid not in only_ids:
            continue
        r = row_map.get(eid)
        if not r or r.get("status") != "ok":
            continue
        latest = r.get("latest")
        if not latest or latest == "?":
            continue
        r_size = r.get("size")
        if r_size is not None and r_size <= 0:
            continue  # guard against broken 0-byte upstream files

        ctype = (e.get("check") or {}).get("type", "none")
        old_snap = str(e.get("snapshot_seen") or "")
        old_url = str(e.get("url") or "")
        old_date = str(e.get("verified_on") or "")
        new_snap = str(latest)
        new_date = str(r.get("date") or "")

        should_update = False
        if new_snap == old_snap or (len(new_snap) >= 4 and new_snap in old_snap):
            should_update = False
        elif ctype == "kiwix":
            if new_snap != old_snap and natural_version_key(new_snap) > natural_version_key(old_snap):
                should_update = True
        elif ctype in ("github_release", "github_release_asset"):
            if new_snap != old_snap and (not new_date or new_date > old_date or natural_version_key(new_snap) > natural_version_key(old_snap)):
                should_update = True
        elif ctype == "huggingface":
            if new_snap != old_snap and (not new_date or new_date > old_date):
                should_update = True
        elif ctype == "dirlist":
            if new_snap != old_snap and natural_version_key(new_snap) > natural_version_key(old_snap):
                should_update = True
        elif ctype == "omaps":
            m_new = re.search(r"(\d{6})", new_snap)
            m_old = re.search(r"(\d{6})", old_snap)
            if m_new and (not m_old or m_new.group(1) > m_old.group(1)):
                should_update = True
        elif ctype in ("protomaps", "geofabrik", "osmand", "archive_org", "http"):
            if new_date and new_date > old_date and new_snap != old_snap:
                should_update = True

        if not should_update:
            continue

        change = {
            "id": eid,
            "name": e["name"],
            "old_snapshot": old_snap,
            "new_snapshot": new_snap,
            "old_url": old_url,
            "new_url": r.get("url") or old_url,
            "date": new_date or today_str,
            "size_bytes": r_size,
        }
        changes.append(change)
        if dry_run:
            continue

        prev = list(e.get("previous_snapshots_seen") or [])
        if old_snap and old_snap not in prev and old_snap != new_snap:
            prev.append(old_snap)
        # Also retain historical entries reported by upstream when compact
        for h in (r.get("history") or [])[-10:]:
            hs = str(h)
            if hs and hs != new_snap and hs not in prev:
                prev.append(hs)
        if prev:
            e["previous_snapshots_seen"] = prev[-12:]

        e["snapshot_seen"] = new_snap
        if r.get("url") and ctype in (
            "kiwix",
            "dirlist",
            "omaps",
            "github_release_asset",
            "huggingface",
            "protomaps",
            "archive_org",
        ):
            e["url"] = r["url"]
        if r_size and r_size > 0 and eid != "protomaps-region-extract":
            if e.get("size_bytes") is not None or 2 in (e.get("tiers") or []) or ctype in ("github_release_asset", "huggingface", "omaps"):
                e["size_bytes"] = int(r_size)
                e["sizes_rechecked_on"] = today_str
            gb = round(r_size / (1024**3), 3 if r_size < 10 * 1024**3 else 1)
            e["size_gb"] = gb
        e["verified_on"] = today_str

    if changes and not dry_run:
        new_doc["last_auto_synced_on"] = today_str
    return new_doc, changes


def fetch_remote_metadata(root: Path, *, timeout: int = 20, force: bool = False) -> dict[str, Any]:
    """Pull newer catalog.yaml, status/status.json, and status/metrics.json from GitHub main.

    Safely skips overwriting newer local catalogs or shrinking local entry counts
    (preserves user-customized or ahead-of-origin catalogs unless `force=True`).
    """
    updated: list[str] = []
    skipped: list[str] = []
    errors: list[str] = []
    targets = [
        ("catalog.yaml", root / "catalog.yaml", "yaml"),
        ("status/status.json", root / "status" / "status.json", "json_status"),
        ("status/metrics.json", root / "status" / "metrics.json", "json_metrics"),
    ]
    for rel, dst, kind in targets:
        try:
            _, raw = http(f"{RAW_BASE_URL}/{rel}", timeout=timeout, retries=2)
            text = raw.decode("utf-8")
            if kind == "yaml":
                parsed = yaml.safe_load(text)
                rem_entries = parsed.get("entries", [])
                errs = validate_catalog(rem_entries)
                if errs:
                    raise ValueError(f"invalid remote catalog: {errs[0]}")
                if not force and dst.exists():
                    local_doc = yaml.safe_load(dst.read_text(encoding="utf-8")) or {}
                    loc_entries = local_doc.get("entries") or []
                    loc_date = str(local_doc.get("last_auto_synced_on") or local_doc.get("generated_from_live_research_on") or "")
                    rem_date = str(parsed.get("last_auto_synced_on") or parsed.get("generated_from_live_research_on") or "")
                    if len(rem_entries) < len(loc_entries) or (loc_date and rem_date and rem_date < loc_date) or (loc_date and not rem_date):
                        skipped.append(f"{rel} (local has {len(loc_entries)} entries / {loc_date} vs remote {len(rem_entries)} / {rem_date or 'none'})")
                        continue
            elif kind == "json_status":
                parsed_j = json.loads(text)
                if not force and dst.exists():
                    loc_j = json.loads(dst.read_text(encoding="utf-8"))
                    if len(parsed_j.get("rows", [])) < len(loc_j.get("rows", [])) or str(parsed_j.get("checked_at", "")) <= str(loc_j.get("checked_at", "")):
                        skipped.append(f"{rel} (local status is equal or newer)")
                        continue
            else:
                parsed_m = json.loads(text)
                if not force and dst.exists():
                    loc_m = json.loads(dst.read_text(encoding="utf-8"))
                    rem_g = str((parsed_m.get("summary") or {}).get("generated_at", ""))
                    loc_g = str((loc_m.get("summary") or {}).get("generated_at", ""))
                    if loc_g and rem_g <= loc_g:
                        skipped.append(f"{rel} (local metrics equal or newer)")
                        continue
            dst.parent.mkdir(parents=True, exist_ok=True)
            tmp = dst.with_suffix(dst.suffix + ".tmp")
            tmp.write_text(text, encoding="utf-8")
            os.replace(tmp, dst)
            updated.append(rel)
        except Exception as ex:
            errors.append(f"{rel}: {ex}")
    return {
        "updated": updated,
        "skipped": skipped,
        "errors": errors,
        "fetched_at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
    }


# ----------------------------------------------------------------- markdown generators

def write_status_md(path: Path, rows: list[dict], metrics: dict | None = None) -> None:
    ts = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    ok = [r for r in rows if r["status"] == "ok"]
    err = [r for r in rows if r["status"] == "error"]
    newer = [r for r in ok if "catalog" in (r.get("flag") or "")]
    entry_metrics = (metrics or {}).get("entries", {})
    summary = (metrics or {}).get("summary", {})

    lines = [
        "# Freshness & Update Cadence Status",
        "",
        f"_Generated {ts} by `okv check` (automated CI/CD). Metadata only — nothing is downloaded._",
        "",
        f"- Entries checked live: **{len(ok)}** resolved, **{len(err)}** errors, **{len(rows) - len(ok) - len(err)}** manual (app-managed or no machine-readable listing).",
        f"- Entries newer than `catalog.yaml` at check time: **{len(newer)}** (auto-synced to `catalog.yaml` by CI when verified).",
    ]
    if summary:
        obs_cnt = summary.get("observed_count", 0)
        obs_avg = summary.get("observed_avg_days")
        obs_med = summary.get("observed_median_days")
        if obs_avg is not None:
            lines.append(
                f"- Observed update velocity (**{obs_cnt}** repos with multi-snapshot history): "
                f"mean **{obs_avg:.1f} days**, median **{obs_med:.1f} days** between new releases."
            )
    lines += [
        "",
        "Columns: **Age** = days since newest published snapshot. **Avg update** = observed mean days between snapshots "
        "(marked `obs`, `n` intervals) or stated publisher cadence (`est`) when only 1 snapshot has been observed so far.",
        "",
    ]

    if summary and (metrics or {}).get("categories"):
        lines += [
            "## Average update cadence by category",
            "",
            "| Category | Entries | With observed history | Avg observed interval | Avg current age |",
            "|---|---|---|---|---|",
        ]
        for cid, cm in (metrics or {})["categories"].items():
            title = CATEGORY_TITLES.get(cid, cid)
            avg_i = f"{cm['observed_avg_days']:.1f} d" if cm.get("observed_avg_days") is not None else "—"
            avg_a = f"{cm['avg_age_days']:.1f} d" if cm.get("avg_age_days") is not None else "—"
            lines.append(
                f"| {title} | {cm['total']} | {cm['observed_count']} | {avg_i} | {avg_a} |"
            )
        lines.append("")

    if newer:
        lines += [
            "## New snapshots detected since previous catalog sync",
            "",
            "| id | catalog had | now published | date | size |",
            "|---|---|---|---|---|",
        ]
        for r in newer:
            lines.append(
                f"| `{r['id']}` | {r['catalog_snapshot']} | {r['latest']} | {r.get('date') or ''} | {human_bytes(r.get('size'))} |"
            )
        lines.append("")

    expected = {"Daily": 3, "Weekly": 14, "Biweekly": 21, "Monthly": 45, "Quarterly": 135, "56-day": 70}
    for r in ok:
        exp = expected.get(short_cadence(r.get("cadence")))
        if exp and r.get("age_days") is not None and r["age_days"] > exp * 1.5 and r["category"] not in ("software", "ai"):
            if "behind cadence" not in (r.get("flag") or ""):
                r["flag"] = (r["flag"] + "; " if r.get("flag") else "") + f"behind cadence: {r['age_days']} d"

    cats = [c for c in CATEGORY_TITLES if any(r["category"] == c for r in rows)] + sorted(
        {r["category"] for r in rows} - set(CATEGORY_TITLES)
    )
    for c in cats:
        lines += [
            f"## {CATEGORY_TITLES.get(c, c)}",
            "",
            "| id | newest snapshot | published | age (d) | avg update | size | cadence | status |",
            "|---|---|---|---|---|---|---|---|",
        ]
        for r in [x for x in rows if x["category"] == c]:
            em = entry_metrics.get(r["id"], {})
            avg_lbl = em.get("avg_label", "—")
            if r["status"] == "ok":
                age_s = str(r["age_days"]) if r.get("age_days") is not None else ""
                lines.append(
                    f"| `{r['id']}` | {str(r['latest'])[:38]} | {r.get('date') or ''} | {age_s} | {avg_lbl} | "
                    f"{human_bytes(r.get('size'))} | {short_cadence(r.get('cadence'))} | {r.get('flag') or 'ok'} |"
                )
            elif r["status"] == "error":
                err_s = str(r.get("error", ""))[:60].replace("|", "/")
                lines.append(
                    f"| `{r['id']}` | - | - | - | {avg_lbl} | - | {short_cadence(r.get('cadence'))} | error: {err_s} |"
                )
            else:
                lines.append(
                    f"| `{r['id']}` | {str(r.get('catalog_snapshot'))[:38]} (catalog) | - | - | {avg_lbl} | - | "
                    f"{short_cadence(r.get('cadence'))} | manual |"
                )
        lines.append("")
    path.write_text("\n".join(lines), encoding="utf-8")


def write_catalog_md(entries: list[dict], out_path: Path, metrics: dict | None = None) -> None:
    def md(x: Any) -> str:
        return str(x if x is not None else "").replace("|", "/").replace("\n", " ")

    em_map = (metrics or {}).get("entries", {})
    lines = [
        "# Catalog — every source, snapshot cadence & average update time",
        "",
        "_Generated from `catalog.yaml` by `okv catalog-md`. Do not edit by hand — edit `catalog.yaml`._",
        "",
        f"**{len(entries)} sources.** Sizes and snapshots are verified live; see [STATUS.md](STATUS.md) and the "
        "[GitHub Pages dashboard](https://maximusmaximus.github.io/offline-knowledge-vault/) for live freshness and average update velocity.",
        "",
        "Tier badges: `2G` (2 GB grab-and-go) / `64G` / `256G` / `1T` / `4T`.",
        "",
    ]
    slug = lambda t: re.sub(r"[^a-z0-9 -]", "", t.lower()).replace(" ", "-")
    lines.append(
        "Jump to: "
        + " - ".join(
            f"[{t}](#{slug(t)})"
            for c, t in CATEGORY_TITLES.items()
            if any(e["category"] == c for e in entries)
        )
    )
    lines.append("")
    for c, title in CATEGORY_TITLES.items():
        rows = [e for e in entries if e["category"] == c]
        if not rows:
            continue
        lines += [
            f"## {title}",
            "",
            "| Source | Snapshot seen | Size | Avg update | Publisher cadence | License | Tiers | Verified |",
            "|---|---|---|---|---|---|---|---|",
        ]
        for e in rows:
            if e.get("size_bytes") and (e.get("size_gb") or 0) < 1:
                size = f"{e['size_bytes'] / 1e6:.1f} MB"
            elif e.get("size_gb") is not None:
                size = f"{e['size_gb']:.0f} GB" if e["size_gb"] >= 10 else f"{e['size_gb']:.2f} GB"
            else:
                size = "?"
            tiers = " ".join(TIER_LABEL[t] for t in (e.get("tiers") or [])) or "-"
            name = (
                f"[{md(e['name'])}]({e['url']})"
                if str(e.get("url", "")).startswith("http")
                else md(e["name"])
            )
            extra = []
            if e.get("size_note"):
                extra.append(str(e["size_note"]))
            if e.get("notes"):
                extra.append(str(e["notes"]))
            nm = name + (f"<br><sub>{md(' '.join(extra))}</sub>" if extra else "") + f"<br><sub>`{e['id']}`</sub>"
            avg_lbl = em_map.get(e["id"], {}).get("avg_label", short_cadence(e.get("cadence")))
            lines.append(
                f"| {nm} | {md(e.get('snapshot_seen'))} | {size} | {md(avg_lbl)} | "
                f"{md(short_cadence(e.get('cadence')))} | {md(e.get('license'))} | {tiers} | {e.get('verified_on')} |"
            )
        lines.append("")
    out_path.write_text("\n".join(lines), encoding="utf-8")


def write_kits_md(entries: list[dict], out_path: Path) -> None:
    lines = [
        "# Storage kits — exact contents and totals",
        "",
        "_Generated from `catalog.yaml` by `okv kits-md`. Every kit now includes cross-platform offline readers "
        "(`kiwix-tools` for Windows + Linux), an auto-updating offline AI runtime (`llama.cpp` for Windows + Linux), "
        "and a right-sized local GGUF AI model that fits cleanly on the drive._",
        "",
        "Download any kit interactively with the Setup Wizard (`okv serve` / `okv-app`) or via CLI: "
        "`okv download --kit 2gb --dest <drive>` (add `--dry-run` first).",
        "",
    ]
    for t in TIERS:
        rows = [e for e in entries if t in (e.get("tiers") or [])]
        title, blurb = KIT_TEXT[t]
        if t in KIT_CAPACITY_BYTES:
            tot_b = sum(entry_bytes(e) or 0 for e in rows)
            cap = KIT_CAPACITY_BYTES[t]
            free_b = cap - tot_b
            lines += [
                f"## {title}",
                "",
                blurb,
                "",
                f"**{len(rows)} items, {tot_b / 1e9:.3f} GB** ({int(tot_b):,} bytes, decimal GB = {tot_b / 1024**3:.3f} GiB). "
                f"A {kit_name(t)} drive ({cap / 1e9:.1f} GB decimal) keeps **{free_b / 1e6:.1f} MB ({100 * free_b / cap:.1f}%) free** "
                "for filesystem overhead, SQLite `vault.db`, and browser fallback files.",
                "",
                "| id | item | size (MB) | category |",
                "|---|---|---|---|",
            ]
            for e in sorted(rows, key=lambda x: (x["category"], -(entry_bytes(x) or 0))):
                b_ = entry_bytes(e)
                sz = f"{b_ / 1e6:.1f} MB" if b_ else "?"
                lines.append(f"| `{e['id']}` | {e['name']} | {sz} | {e['category']} |")
            lines += [
                "",
                "**Note on very tight 2 GB sticks:** some formatted 2 GB sticks report ~1.90–1.94 GB usable. "
                "If yours is slightly smaller, drop either the optional AI model (`llm-gemma3-270m-gguf`, 253.1 MB) or swap to a smaller map region in the Setup Wizard.",
                "",
            ]
            continue
        tot = sum(e.get("size_gb") or 0 for e in rows)
        lines += [
            f"## {title}",
            "",
            blurb,
            "",
            f"**{len(rows)} items, {tot:.1f} GB** (catalog sizes; leave 10% headroom for updates).",
            "",
            "| id | item | size | category |",
            "|---|---|---|---|",
        ]
        for e in sorted(rows, key=lambda x: (x["category"], -(x.get("size_gb") or 0))):
            if e.get("size_bytes") and (e.get("size_gb") or 0) < 0.5:
                sz = f"{e['size_bytes'] / 1e6:.1f} MB"
            elif e.get("size_gb") is not None:
                sz = f"{e['size_gb']:.2f} GB"
            else:
                sz = "app-managed / varies"
            lines.append(f"| `{e['id']}` | {e['name']} | {sz} | {e['category']} |")
        lines.append("")
    out_path.write_text("\n".join(lines), encoding="utf-8")
