"""Resumable downloader with slow-mirror retry, transfer progress engine, runtime extractor & Win/macOS/Linux bundler."""
from __future__ import annotations

from collections import deque
import datetime as dt
import hashlib
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tarfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path
from typing import Any, Callable

from . import (
    CATEGORY_TITLES,
    MANIFEST_FILE,
    REPO_URL,
    STATE_FILE,
    UA,
    __version__,
    bundle_root,
    entry_bytes,
    human_bytes,
    is_frozen,
)
from .catalog import (
    get_ssl_context,
    http,
    is_entry_downloadable,
    load_catalog,
    load_state,
    resolve_entry,
    save_state,
)
from .database import build_database
from .drives import (
    DEFAULT_HEADROOM_PCT,
    check_fit,
    path_disk_info,
    register_known_vault,
    save_manifest,
    send_os_notification,
)
from .site_builder import build_static_site

CROSS_PLATFORM_RUNTIME_IDS = (
    "kiwix-tools",
    "kiwix-tools-windows",
    "llama-cpp-linux",
    "llama-cpp-windows",
)

MACOS_RUNTIME_IDS = (
    "kiwix-tools-macos",
    "llama-cpp-macos-arm64",
    "llama-cpp-macos-x64",
    "pmtiles-cli-macos-arm64",
    "pmtiles-cli-macos-x64",
)

DEFAULT_MIN_MIRROR_SPEED_BPS = 6_000_000.0   # 6 MB/s sustained floor before probing a faster mirror (falls back to fastest if none qualify)
DEFAULT_DEFER_SLOW_BPS = 1_000_000.0         # 1 MB/s floor below which queued items with no faster mirror are deferred to the end
DEFAULT_SLOW_GRACE_SECONDS = 14.0            # TCP warmup window before judging mirror throughput
DEFAULT_SPEED_WINDOW_SECONDS = 12.0          # Rolling throughput window
MIN_BYTES_FOR_MIRROR_SWITCH = 16 * 1024 * 1024  # Avoid pointless reconnects when < 16 MB remains
PRESERVE_PART_MIN_BYTES = 4 * 1024 * 1024    # Refuse 200-OK restart wiping > 4 MB .part while alt mirrors remain


def _sort_deferred_entries(deferred_items: list[tuple[bool, float, int, dict]]) -> list[dict]:
    """Order deferred slow items so multi-mirror/Metalink and faster hosts retry before slow single-mirror crawlers."""
    ordered = sorted(
        deferred_items,
        key=lambda tup: (not tup[0], -float(tup[1] or 0.0), int(tup[2] or 0)),
    )
    return [item[3] for item in ordered]


def _url_host(url: str) -> str:
    parsed = urllib.parse.urlparse(url)
    host = (parsed.hostname or "").lower()
    if parsed.port and parsed.port not in (80, 443):
        return f"{host}:{parsed.port}"
    return host


def _extract_metalink_urls_regex(raw: str) -> list[str]:
    """Fallback mirror URL extractor when a very large Metalink XML is truncated or malformed."""
    # Strip <publisher>...</publisher> so publisher homepage URLs are never treated as mirrors
    cleaned = re.sub(r"<publisher\b[^>]*>.*?</publisher>", "", raw, flags=re.IGNORECASE | re.DOTALL)
    ranked: list[tuple[int, int, str]] = []
    seen: set[str] = set()
    for idx, m in enumerate(re.finditer(r"<url\b([^>]*)>([^<]+)</url>", cleaned, flags=re.IGNORECASE)):
        attrs, body = m.group(1), m.group(2).strip()
        if not body.startswith(("http://", "https://")) or body in seen:
            continue
        seen.add(body)
        pm = re.search(r'priority\s*=\s*["\'](\d+)["\']', attrs, flags=re.IGNORECASE)
        prio = int(pm.group(1)) if pm else 9999
        ranked.append((prio, idx, body))
    ranked.sort(key=lambda x: (x[0], x[1]))
    return [u for _, _, u in ranked]


def fetch_metalink_mirrors(
    meta4_url: str,
    *,
    timeout: int = 20,
    max_bytes: int = 32 * 1024 * 1024,
    retries: int = 3,
    retry_delay: float = 1.5,
) -> list[str]:
    """Fetch and priority-sort HTTP(S) mirror URLs from an RFC 5854 Metalink v4 (.meta4) document.

    Large Kiwix archives (180-350+ GB) produce 2.5-5+ MB `.meta4` files full of piece hashes before
    the trailing `<url>` mirror tags, so we read up to `max_bytes` (default 32 MiB) in chunks,
    retry transient network blips (`retries=3`), and fall back to regex extraction if XML parsing fails.
    """
    if not meta4_url:
        return []
    raw: str | None = None
    attempts = max(1, int(retries))
    for idx in range(attempts):
        try:
            req = urllib.request.Request(meta4_url, headers={"User-Agent": UA})
            chunks: list[bytes] = []
            total = 0
            with urllib.request.urlopen(req, timeout=timeout, context=get_ssl_context()) as resp:
                while total < max_bytes:
                    buf = resp.read(min(262144, max_bytes - total))
                    if not buf:
                        break
                    chunks.append(buf)
                    total += len(buf)
            raw = b"".join(chunks).decode("utf-8", "replace")
            break
        except urllib.error.HTTPError as e:
            if e.code in (401, 403, 404, 410) or idx + 1 >= attempts:
                return []
            if retry_delay > 0:
                time.sleep(min(retry_delay * (idx + 1), 6.0))
        except Exception:
            if idx + 1 >= attempts:
                return []
            if retry_delay > 0:
                time.sleep(min(retry_delay * (idx + 1), 6.0))
    if not raw:
        return []

    try:
        root = ET.fromstring(raw)
    except Exception:
        return _extract_metalink_urls_regex(raw)

    ns = {"m": "urn:ietf:params:xml:ns:metalink"}
    nodes = root.findall(".//m:file/m:url", ns)
    if not nodes:
        nodes = root.findall(".//file/url")

    ranked: list[tuple[int, int, str]] = []
    seen: set[str] = set()
    for idx, el in enumerate(nodes):
        u = (el.text or "").strip()
        if not u.startswith(("http://", "https://")) or u in seen:
            continue
        seen.add(u)
        prio_raw = el.attrib.get("priority")
        try:
            prio = int(prio_raw) if prio_raw is not None else 9999
        except ValueError:
            prio = 9999
        ranked.append((prio, idx, u))
    ranked.sort(key=lambda x: (x[0], x[1]))
    return [u for _, _, u in ranked]


class MirrorHealthTracker:
    """Thread-safe cooldown tracker that deprioritizes slow or failing download mirror hosts."""

    def __init__(self, *, slow_cooldown: float = 1800.0, fail_cooldown: float = 900.0):
        self.slow_cooldown = slow_cooldown
        self.fail_cooldown = fail_cooldown
        self._lock = threading.Lock()
        self._hosts: dict[str, dict[str, Any]] = {}
        self._fast_bps: dict[str, float] = {}

    def _prune_unlocked(self, now: float) -> None:
        expired = [h for h, info in self._hosts.items() if info["until"] <= now]
        for h in expired:
            del self._hosts[h]

    def mark_slow(self, host: str, bps: float, *, cooldown: float | None = None) -> None:
        h = (host or "").lower()
        if not h:
            return
        now = time.monotonic()
        with self._lock:
            self._prune_unlocked(now)
            self._fast_bps.pop(h, None)
            prev = self._hosts.get(h)
            strikes = (prev["strikes"] + 1) if prev else 1
            base = self.slow_cooldown if cooldown is None else cooldown
            dur = min(7200.0, base * (2 ** min(strikes - 1, 2)))
            self._hosts[h] = {
                "host": h,
                "reason": "slow",
                "last_bps": float(bps),
                "strikes": strikes,
                "until": now + dur,
            }

    def mark_failed(self, host: str, reason: str = "error", *, cooldown: float | None = None) -> None:
        h = (host or "").lower()
        if not h:
            return
        now = time.monotonic()
        with self._lock:
            self._prune_unlocked(now)
            self._fast_bps.pop(h, None)
            prev = self._hosts.get(h)
            strikes = (prev["strikes"] + 1) if prev else 1
            base = self.fail_cooldown if cooldown is None else cooldown
            dur = min(3600.0, base * (2 ** min(strikes - 1, 2)))
            self._hosts[h] = {
                "host": h,
                "reason": reason[:80],
                "last_bps": prev["last_bps"] if prev else 0.0,
                "strikes": strikes,
                "until": now + dur,
            }

    def mark_healthy(self, host: str, bps: float | None = None) -> None:
        h = (host or "").lower()
        if not h:
            return
        with self._lock:
            self._hosts.pop(h, None)
            if bps is not None and bps > 0:
                self._fast_bps[h] = float(bps)

    def last_bps(self, host: str) -> float | None:
        h = (host or "").lower()
        if not h:
            return None
        with self._lock:
            info = self._hosts.get(h)
            if info:
                return float(info.get("last_bps", 0.0))
            return self._fast_bps.get(h)

    def is_penalized(self, host: str) -> bool:
        h = (host or "").lower()
        if not h:
            return False
        now = time.monotonic()
        with self._lock:
            self._prune_unlocked(now)
            return h in self._hosts

    def rank_urls(self, urls: list[str]) -> list[str]:
        """Put healthy mirrors first (preserving priority order), then penalized mirrors fastest-first."""
        now = time.monotonic()
        dedup: list[str] = []
        seen: set[str] = set()
        for u in urls:
            if u and u not in seen:
                seen.add(u)
                dedup.append(u)
        proven_fast: list[tuple[float, int, str]] = []
        healthy: list[str] = []
        penalized: list[tuple[float, float, int, str]] = []
        with self._lock:
            self._prune_unlocked(now)
            for idx, u in enumerate(dedup):
                host = _url_host(u)
                info = self._hosts.get(host)
                if not info:
                    fbps = self._fast_bps.get(host)
                    if fbps:
                        proven_fast.append((-fbps, idx, u))
                    else:
                        healthy.append(u)
                else:
                    # Prefer slow mirrors (fastest observed first) over errored mirrors
                    penalized.append((-info.get("last_bps", 0.0), info["until"], idx, u))
        proven_fast.sort(key=lambda x: (x[0], x[1]))
        penalized.sort(key=lambda x: (x[0], x[1], x[2]))
        return [u for _, _, u in proven_fast] + healthy + [u for _, _, _, u in penalized]

    def snapshot(self) -> list[dict[str, Any]]:
        now = time.monotonic()
        with self._lock:
            self._prune_unlocked(now)
            out = []
            for info in self._hosts.values():
                out.append({
                    "host": info["host"],
                    "reason": info["reason"],
                    "last_bps": round(info["last_bps"], 1),
                    "strikes": info["strikes"],
                    "remaining_seconds": max(0, int(info["until"] - now)),
                })
        out.sort(key=lambda x: x["host"])
        return out


DEFAULT_MIRROR_TRACKER = MirrorHealthTracker()


class DeferredSlowDownload(Exception):
    """Raised when every reachable mirror is below `defer_below_bps` so callers can queue the item last."""

    def __init__(self, host: str, bps: float):
        super().__init__(f"all mirrors slow (fastest {host} at {human_bytes(bps)}/s)")
        self.host = host
        self.bps = bps


class _SlowMirrorError(Exception):
    def __init__(self, host: str, bps: float):
        super().__init__(f"mirror {host} too slow ({human_bytes(bps)}/s)")
        self.host = host
        self.bps = bps


class _RangeUnsupportedError(Exception):
    def __init__(self, host: str):
        super().__init__(f"mirror {host} ignored HTTP Range header")
        self.host = host


def safe_download_filename(entry: dict, resolved: dict) -> str:
    """Return a non-empty, filesystem-safe filename for a resolved entry (never empty / category dir)."""
    raw = (
        resolved.get("file_name")
        or resolved.get("asset_name")
        or Path(urllib.parse.urlparse(str(resolved.get("url") or "")).path).name
    )
    name = urllib.parse.unquote(str(raw or "")).strip()
    name = Path(name).name if name else ""
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]+', "_", name).strip(" .")
    if not name or name in (".", ".."):
        fmt = str(entry.get("format") or "").lower()
        ext = ".bin"
        for tok, cand_ext in (
            ("exe", ".exe"), ("msi", ".msi"), ("apk", ".apk"), ("iso", ".iso"),
            ("zim", ".zim"), ("gguf", ".gguf"), ("pmtiles", ".pmtiles"),
            ("tar.xz", ".tar.xz"), ("tar.gz", ".tar.gz"), ("tar.bz2", ".tar.bz2"),
            ("zip", ".zip"), ("7z", ".7z"), ("dmg", ".dmg"), ("appimage", ".AppImage"),
        ):
            if tok in fmt:
                ext = cand_ext
                break
        safe_id = re.sub(r"[^A-Za-z0-9._-]+", "-", str(entry.get("id") or "download")).strip("-") or "download"
        name = f"{safe_id}{ext}"
    return name


def have_cmd(cmd: str) -> bool:
    return shutil.which(cmd) is not None


def file_hash(path: Path, algo: str, cancel_evt: threading.Event | None = None) -> str:
    h = hashlib.new(algo)
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(4 * 1024 * 1024), b""):
            if cancel_evt and cancel_evt.is_set():
                raise InterruptedError("cancelled")
            h.update(chunk)
    return h.hexdigest()


def published_checksum(r: dict) -> tuple[str, str] | None:
    if r.get("sha256") and len(str(r["sha256"])) == 64:
        return ("sha256", str(r["sha256"]).lower())
    u = r.get("checksum_url")
    if not u:
        return None
    try:
        txt = http(u, timeout=30, retries=2)[1].decode("utf-8", "replace").strip()
    except Exception:
        return None
    # Match exact asset filename if checksum file has multiple lines
    asset_name = r.get("asset_name") or Path(urllib.parse.urlparse(r.get("url") or "").path).name
    for line in txt.splitlines():
        if asset_name and asset_name in line:
            m = re.match(r"([0-9a-fA-F]{32,64})\b", line.strip())
            if m:
                hx = m.group(1).lower()
                return ("sha256" if len(hx) == 64 else "md5", hx)
    m = re.match(r"([0-9a-fA-F]{32,64})\b", txt)
    if not m:
        return None
    hx = m.group(1).lower()
    return ("sha256" if len(hx) == 64 else "md5", hx)


def _sanitize_http_url(url: str) -> str:
    """Percent-encode unescaped spaces or non-ASCII characters in URL path/query (e.g. NASA Artemis API URLs)."""
    if not url or not any(ord(ch) <= 0x20 or ord(ch) >= 0x7F for ch in url):
        return url
    sp = urllib.parse.urlsplit(url.strip())
    path = urllib.parse.quote(sp.path, safe="/:@!$&'()*+,;=-._~%")
    query = urllib.parse.quote(sp.query, safe="=&/:@!$'()*+,;?-._~%")
    return urllib.parse.urlunsplit((sp.scheme, sp.netloc, path, query, sp.fragment))


def stream_download_resumable(
    url: str,
    out: Path,
    *,
    expected_size: int | None = None,
    on_progress: Callable[[int, int | None, float], None] | None = None,
    cancel_evt: threading.Event | None = None,
    timeout: int = 45,
    retries: int = 6,
    meta4_url: str | None = None,
    mirror_urls: list[str] | None = None,
    mirror_tracker: MirrorHealthTracker | None = None,
    min_speed_bps: float = DEFAULT_MIN_MIRROR_SPEED_BPS,
    defer_below_bps: float = 0.0,
    slow_grace_seconds: float = DEFAULT_SLOW_GRACE_SECONDS,
    speed_window_seconds: float = DEFAULT_SPEED_WINDOW_SECONDS,
    min_switch_remaining_bytes: int = MIN_BYTES_FOR_MIRROR_SWITCH,
    max_mirror_switches: int = 10,
    progress_reset_bytes: int = 4 * 1024 * 1024,
    on_mirror: Callable[[str, int], None] | None = None,
    on_event: Callable[[str], None] | None = None,
    extra_headers: dict[str, str] | None = None,
) -> int:
    """Pure-Python resumable HTTP downloader with Metalink/redirect mirror retry, slow-mirror failover & cancellation."""
    out.parent.mkdir(parents=True, exist_ok=True)
    part = out.with_name(out.name + ".part")
    part_meta_file = out.with_name(out.name + ".part.meta")
    if out.exists() and not part.exists() and expected_size and out.stat().st_size == expected_size:
        part_meta_file.unlink(missing_ok=True)
        if on_progress:
            on_progress(expected_size, expected_size, 0.0)
        return expected_size

    tracker = mirror_tracker if mirror_tracker is not None else DEFAULT_MIRROR_TRACKER
    base_candidates: list[str] = []
    if mirror_urls:
        base_candidates.extend(u for u in mirror_urls if u)
    if meta4_url:
        m_list = fetch_metalink_mirrors(meta4_url, timeout=min(timeout, 25))
        if m_list:
            base_candidates.extend(m_list)
            if on_event:
                on_event(f"loaded {len(m_list)} mirror(s) from Metalink")
    base_candidates.append(url)
    # Sanitize raw spaces/non-ASCII (e.g. NASA image URLs) & deduplicate preserving priority order
    unique_candidates: list[str] = list(dict.fromkeys(_sanitize_http_url(u) for u in base_candidates if u))
    has_explicit_alts = len(unique_candidates) > 1
    tried_slow_hosts: dict[str, float] = {}
    tried_no_range_hosts: set[str] = set()
    exhausted_redirect_urls: set[str] = set()
    attempted_urls_count: dict[str, int] = {}
    last_redirect_host = ""
    same_redirect_hits = 0
    force_relaxed = False
    mirror_switches = 0
    max_attempts = max(retries, min(len(unique_candidates) + max_mirror_switches, 18))
    max_total_attempts = max(max_attempts * 4, 48)
    attempt = 0
    stalled_attempts = 0
    last_err: Exception | None = None

    while stalled_attempts < max_attempts and attempt < max_total_attempts:
        if cancel_evt and cancel_evt.is_set():
            raise InterruptedError("Download cancelled by user")

        ranked = tracker.rank_urls(unique_candidates)
        # Prefer URLs whose host was neither flagged slow, non-Range, nor a dead-end redirector to slow mirrors
        fresh = [
            u for u in ranked
            if _url_host(u) not in tried_slow_hosts
            and _url_host(u) not in tried_no_range_hosts
            and u not in exhausted_redirect_urls
        ]
        # Allow finishing on the single fastest observed mirror once all candidates were evaluated slow
        # or max_mirror_switches is reached (or defer if even the fastest mirror is below `defer_below_bps`).
        relaxed_speed_pass = False
        if fresh and not force_relaxed and mirror_switches < max_mirror_switches:
            # Among fresh candidates, pick the earliest with the lowest local attempt count
            fresh.sort(key=lambda u: attempted_urls_count.get(u, 0))
            target_url = fresh[0]
            can_switch_on_slow = (len(fresh) > 1) or (not has_explicit_alts and mirror_switches < max_mirror_switches) or (defer_below_bps > 0)
        else:
            range_ok = [u for u in ranked if _url_host(u) not in tried_no_range_hosts]
            pool = range_ok if range_ok else ranked
            non_exhausted = [u for u in pool if u not in exhausted_redirect_urls]
            if non_exhausted:
                pool = non_exhausted
            if tried_slow_hosts:
                pool = sorted(pool, key=lambda u: (-tried_slow_hosts.get(_url_host(u), -1.0), attempted_urls_count.get(u, 0)))
                best_host, best_bps = max(tried_slow_hosts.items(), key=lambda kv: kv[1])
                existing_now = part.stat().st_size if part.exists() else 0
                rem_est = (expected_size - existing_now) if expected_size is not None else min_switch_remaining_bytes
                if defer_below_bps > 0 and best_bps < defer_below_bps and rem_est >= min_switch_remaining_bytes:
                    raise DeferredSlowDownload(best_host, best_bps)
            target_url = pool[0]
            relaxed_speed_pass = True
            can_switch_on_slow = False
            if attempt > 0 and on_event and tried_slow_hosts:
                best_host, best_bps = max(tried_slow_hosts.items(), key=lambda kv: kv[1])
                on_event(
                    f"all {len(tried_slow_hosts)} mirror(s) below {human_bytes(min_speed_bps)}/s; "
                    f"continuing on fastest ({best_host} @ {human_bytes(best_bps)}/s)"
                )

        attempted_urls_count[target_url] = attempted_urls_count.get(target_url, 0) + 1
        existing = part.stat().st_size if part.exists() else 0
        part_meta: dict[str, Any] = {}
        if existing > 0 and part_meta_file.is_file():
            try:
                loaded_pm = json.loads(part_meta_file.read_text(encoding="utf-8"))
                if isinstance(loaded_pm, dict):
                    part_meta = loaded_pm
            except Exception:
                part_meta = {}
        hdrs = {"User-Agent": UA}
        if extra_headers:
            hdrs.update(extra_headers)
        sent_if_range = False
        if existing > 0:
            hdrs["Range"] = f"bytes={existing}-"
            # Guard mutable -latest URLs (e.g. europe-latest.osm.pbf) against cross-day byte splicing:
            # send RFC 9110 If-Range when resuming against the same host (or single-mirror URL).
            if_range_val = part_meta.get("etag") or part_meta.get("last_modified")
            if if_range_val and (not has_explicit_alts or part_meta.get("host") == _url_host(target_url)):
                hdrs["If-Range"] = str(if_range_val)
                sent_if_range = True
        if "huggingface.co" in target_url and os.environ.get("HF_TOKEN"):
            hdrs["Authorization"] = "Bearer " + os.environ["HF_TOKEN"]
        if "github.com" in target_url and os.environ.get("GITHUB_TOKEN"):
            hdrs["Authorization"] = "Bearer " + os.environ["GITHUB_TOKEN"]

        active_host = _url_host(target_url)
        try:
            req = urllib.request.Request(target_url, headers=hdrs)
            with urllib.request.urlopen(req, timeout=timeout, context=get_ssl_context()) as resp:
                final_url = resp.geturl() if hasattr(resp, "geturl") else target_url
                final_host = _url_host(final_url) or active_host
                redirected = final_host != active_host
                active_host = final_host

                # If a load-balancing redirector sent us to an already-penalized slow host and retries remain, re-roll immediately
                if (
                    redirected
                    and not relaxed_speed_pass
                    and (tracker.is_penalized(active_host) or active_host in tried_slow_hosts)
                    and mirror_switches < max_mirror_switches
                ):
                    if active_host == last_redirect_host:
                        same_redirect_hits += 1
                    else:
                        last_redirect_host = active_host
                        same_redirect_hits = 1
                    known_bps = tracker.last_bps(active_host)
                    if known_bps is not None:
                        tried_slow_hosts.setdefault(active_host, known_bps)
                    if same_redirect_hits >= 2:
                        if has_explicit_alts:
                            exhausted_redirect_urls.add(target_url)
                        else:
                            force_relaxed = True
                        continue
                    # If this redirector just sent us to a host already evaluated slow from explicit Metalink mirrors,
                    # retire the redirector immediately after 1 hit so we switch to the fastest direct mirror instead of looping.
                    if has_explicit_alts and active_host in tried_slow_hosts and any(_url_host(u) == active_host for u in unique_candidates):
                        exhausted_redirect_urls.add(target_url)
                        continue
                    mirror_switches += 1
                    if on_event:
                        on_event(f"skipping penalized redirect mirror {active_host} (switch #{mirror_switches})")
                    if on_mirror:
                        on_mirror(active_host, mirror_switches)
                    time.sleep(0.4)
                    continue

                if on_mirror:
                    on_mirror(active_host, mirror_switches)

                status = getattr(resp, "status", 200)
                resp_etag = (resp.headers.get("ETag") or "").strip() or None
                resp_lm = (resp.headers.get("Last-Modified") or "").strip() or None
                exact_total: int | None = None
                if status == 206:
                    mode = "ab"
                    cr = resp.headers.get("Content-Range") or ""
                    if "/" in cr and cr.split("/")[-1].isdigit():
                        exact_total = int(cr.split("/")[-1])
                    else:
                        cl2 = resp.headers.get("Content-Length")
                        if cl2 and cl2.isdigit():
                            exact_total = existing + int(cl2)
                    # Detect upstream mutable file rollover even if server ignored If-Range
                    saved_total = part_meta.get("total")
                    size_changed = bool(saved_total and exact_total is not None and int(saved_total) != int(exact_total))
                    etag_changed = bool(
                        part_meta.get("host") == active_host
                        and part_meta.get("etag")
                        and resp_etag
                        and resp_etag != part_meta.get("etag")
                    )
                    if size_changed or etag_changed:
                        part.unlink(missing_ok=True)
                        part_meta_file.unlink(missing_ok=True)
                        if on_event:
                            why = (
                                f"size changed ({human_bytes(int(saved_total))} -> {human_bytes(exact_total)})"
                                if size_changed
                                else "ETag changed"
                            )
                            on_event(f"upstream file changed on {active_host} ({why}); discarding stale .part and restarting")
                        continue
                    total = exact_total if exact_total is not None else expected_size
                    done = existing
                else:
                    # If we sent If-Range and the server replied 200 OK, the upstream mutable file genuinely changed:
                    # restart cleanly from byte 0 instead of raising _RangeUnsupportedError.
                    if sent_if_range and existing > 0:
                        part_meta_file.unlink(missing_ok=True)
                        if on_event:
                            on_event(f"upstream file changed on {active_host} (If-Range); restarting cleanly from byte 0")
                    else:
                        # Do not wipe a sizable partial file when another candidate mirror may honor HTTP Range.
                        # If a redirector keeps sending us back to the SAME non-Range host (e.g. github.com -> codeload.github.com),
                        # fall through to a clean full download instead of looping on _RangeUnsupportedError.
                        other_range_alts = [
                            u for u in unique_candidates
                            if u != target_url and _url_host(u) not in tried_no_range_hosts and _url_host(u) != active_host
                        ]
                        can_try_other_redirect = redirected and active_host not in tried_no_range_hosts and mirror_switches < max_mirror_switches
                        if existing >= PRESERVE_PART_MIN_BYTES and (other_range_alts or can_try_other_redirect):
                            raise _RangeUnsupportedError(active_host)
                    mode = "wb"
                    cl = resp.headers.get("Content-Length")
                    exact_total = int(cl) if cl and cl.isdigit() else None
                    total = exact_total if exact_total is not None else expected_size
                    done = 0

                if exact_total is not None or resp_etag or resp_lm:
                    try:
                        part_meta_file.write_text(
                            json.dumps({
                                "etag": resp_etag,
                                "last_modified": resp_lm,
                                "total": exact_total,
                                "host": active_host,
                            }),
                            encoding="utf-8",
                        )
                    except OSError:
                        pass

                if on_event and existing > 0 and status == 206 and attempt == 0:
                    on_event(f"resuming from {human_bytes(existing)} via {active_host}")
                elif on_event and attempt > 0:
                    pos_txt = f" at {human_bytes(done)}" if done > 0 else ""
                    on_event(f"switched to mirror {active_host}{pos_txt}")

                t_start = time.monotonic()
                t_first_byte: float | None = None
                window: deque[tuple[float, int]] = deque()
                window_bytes = 0
                bytes_this_run = 0
                last_cb = 0.0
                # Never abort a single-host non-Range / chunked dynamic archive stream (e.g. GitHub codeload zips)
                # for speed, since it has no alternate mirrors and cannot resume from partial bytes.
                is_resumable_or_multi = has_explicit_alts or (
                    active_host not in tried_no_range_hosts
                    and (status == 206 or bool(resp.headers.get("Content-Length")) or str(resp.headers.get("Accept-Ranges") or "").lower() == "bytes")
                )
                check_slow = (
                    min_speed_bps > 0
                    and not relaxed_speed_pass
                    and is_resumable_or_multi
                    and (can_switch_on_slow or redirected)
                    and mirror_switches < max_mirror_switches
                    and (total is None or (total - done) >= min_switch_remaining_bytes)
                )

                read_fn = getattr(resp, "read1", resp.read)
                with open(part, mode) as fh:
                    while True:
                        if cancel_evt and cancel_evt.is_set():
                            raise InterruptedError("Download cancelled by user")
                        chunk = read_fn(256 * 1024)
                        if not chunk:
                            break
                        fh.write(chunk)
                        n = len(chunk)
                        done += n
                        bytes_this_run += n
                        now = time.monotonic()
                        if t_first_byte is None:
                            t_first_byte = now
                        window.append((now, n))
                        window_bytes += n
                        cutoff = now - speed_window_seconds
                        while window and window[0][0] < cutoff:
                            _, old_n = window.popleft()
                            window_bytes -= old_n
                        win_span = max(0.25, now - window[0][0]) if len(window) > 1 else max(0.1, now - t_start)
                        rolling_bps = window_bytes / win_span

                        if on_progress and (now - last_cb >= 0.25 or (total and done >= total)):
                            on_progress(done, total, rolling_bps)
                            last_cb = now

                        if (now - t_first_byte) >= slow_grace_seconds:
                            remaining_now = (total - done) if total is not None else min_switch_remaining_bytes
                            if remaining_now >= min_switch_remaining_bytes:
                                if check_slow and rolling_bps < min_speed_bps:
                                    fh.flush()
                                    raise _SlowMirrorError(active_host, rolling_bps)
                                if relaxed_speed_pass and defer_below_bps > 0 and rolling_bps < defer_below_bps:
                                    fh.flush()
                                    raise DeferredSlowDownload(active_host, rolling_bps)

                # Guard against silent truncated HTTP body using authoritative Content-Length / Content-Range only
                # (never fail a valid chunked stream simply because catalog size_gb estimate was larger).
                if exact_total is not None and done < exact_total:
                    raise IOError(f"truncated stream from {active_host} ({done}/{exact_total} bytes)")

                if bytes_this_run >= 1024 * 1024:
                    avg_run_bps = bytes_this_run / max(0.1, time.monotonic() - t_start)
                    if avg_run_bps >= min_speed_bps or min_speed_bps <= 0:
                        tracker.mark_healthy(active_host, avg_run_bps)

            os.replace(part, out)
            part_meta_file.unlink(missing_ok=True)
            if on_progress:
                final_sz = out.stat().st_size
                on_progress(final_sz, total or final_sz, 0.0)
            return out.stat().st_size
        except (InterruptedError, DeferredSlowDownload):
            raise
        except _SlowMirrorError as sm:
            tracker.mark_slow(sm.host, sm.bps)
            tried_slow_hosts[sm.host] = max(tried_slow_hosts.get(sm.host, 0.0), sm.bps)
            mirror_switches += 1
            last_err = sm
            if on_mirror:
                on_mirror(sm.host, mirror_switches)
            if on_event:
                on_event(
                    f"mirror {sm.host} throttled at {human_bytes(sm.bps)}/s (< {human_bytes(min_speed_bps)}/s) — "
                    f"retrying another mirror (switch #{mirror_switches})"
                )
            continue
        except _RangeUnsupportedError as re_err:
            tried_no_range_hosts.add(re_err.host)
            mirror_switches += 1
            last_err = re_err
            if on_event:
                on_event(f"mirror {re_err.host} did not honor Range resume; keeping .part and switching mirror")
            continue
        except urllib.error.HTTPError as e:
            if e.code == 416 and part.exists() and expected_size and part.stat().st_size >= expected_size:
                os.replace(part, out)
                return out.stat().st_size
            if e.code in (401, 403, 404, 410) and not fresh[1:]:
                raise
            tracker.mark_failed(active_host, f"HTTP {e.code}")
            if has_explicit_alts:
                mirror_switches += 1
            last_err = e
            if on_event:
                on_event(f"HTTP {e.code} from {active_host}; trying fallback mirror/retry")
            if e.code == 429:
                ra = e.headers.get("Retry-After") if e.headers else None
                wait_s = float(ra) if (ra and ra.isdigit()) else min(4.0 * (stalled_attempts + 1), 15.0)
                time.sleep(min(wait_s, 15.0))
                continue
        except Exception as e:
            tracker.mark_failed(active_host, type(e).__name__)
            if has_explicit_alts:
                mirror_switches += 1
            last_err = e
            if on_event:
                on_event(f"{type(e).__name__} on {active_host} ({str(e)[:80]}); switching mirror/retrying")
        finally:
            attempt += 1
            cur_part_size = part.stat().st_size if part.exists() else 0
            if progress_reset_bytes > 0 and (cur_part_size - existing) >= progress_reset_bytes:
                stalled_attempts = 0
            else:
                stalled_attempts += 1
        time.sleep(min(1.5 * max(1, stalled_attempts), 8.0))
    assert last_err is not None
    raise last_err


def fetch_external(url: str, out: Path, dry: bool, meta4: str | None = None, connections: int = 4) -> list[str]:
    """Download using external tool (aria2c > wget > curl) when requested from CLI."""
    out.parent.mkdir(parents=True, exist_ok=True)
    if have_cmd("aria2c"):
        if meta4:
            cmd = [
                "aria2c", "--continue=true", f"--split={connections}",
                "--check-integrity=true", "--follow-metalink=mem",
                "--dir", str(out.parent), meta4,
            ]
        else:
            cmd = [
                "aria2c", "--continue=true", f"--split={connections}",
                "--max-connection-per-server=4", "--dir", str(out.parent),
                "--out", out.name, url,
            ]
    elif have_cmd("wget"):
        cmd = ["wget", "--continue", "--tries=20", "--waitretry=10", "--progress=dot:giga", "-O", str(out), url]
    elif have_cmd("curl"):
        cmd = ["curl", "-L", "--fail", "--retry", "20", "-C", "-", "-o", str(out), url]
    else:
        if not dry:
            stream_download_resumable(url, out)
        return ["python-builtin-downloader", url, str(out)]
    if not dry:
        subprocess.run(cmd, check=True)
    return cmd


def _safe_extract_zip(archive: Path, target_dir: Path) -> None:
    target_dir.mkdir(parents=True, exist_ok=True)
    base = target_dir.resolve()
    with zipfile.ZipFile(archive, "r") as zf:
        for member in zf.infolist():
            dest = (base / member.filename).resolve()
            if not str(dest).startswith(str(base)):
                continue
            zf.extract(member, base)


def _safe_extract_tar(archive: Path, target_dir: Path) -> None:
    target_dir.mkdir(parents=True, exist_ok=True)
    base = target_dir.resolve()
    with tarfile.open(archive, "r:*") as tf:
        for member in tf.getmembers():
            dest = (base / member.name).resolve()
            if not str(dest).startswith(str(base)):
                continue
            tf.extract(member, base, set_attrs=False)
            if member.isfile() and (member.mode & 0o111):
                try:
                    dest.chmod(dest.stat().st_mode | 0o755)
                except OSError:
                    pass


def extract_runtime_archive(entry_id: str, archive_path: Path, dest_vault: Path) -> Path | None:
    """Unpack downloaded Windows/macOS/Linux kiwix-tools, llama.cpp, or pmtiles into runtime/<os>/."""
    mapping = {
        "kiwix-tools": ("linux", "kiwix-tools"),
        "kiwix-tools-windows": ("windows", "kiwix-tools"),
        "kiwix-tools-macos": ("macos", "kiwix-tools"),
        "llama-cpp-linux": ("linux", "llama.cpp"),
        "llama-cpp-windows": ("windows", "llama.cpp"),
        "llama-cpp-macos-arm64": ("macos", "llama.cpp-arm64"),
        "llama-cpp-macos-x64": ("macos", "llama.cpp-x64"),
        "pmtiles-cli": ("linux", "pmtiles"),
        "pmtiles-cli-windows": ("windows", "pmtiles"),
        "pmtiles-cli-macos-arm64": ("macos", "pmtiles-arm64"),
        "pmtiles-cli-macos-x64": ("macos", "pmtiles-x64"),
        "aria2-windows": ("windows", "aria2"),
        "sd-cpp-windows-vulkan": ("windows", "sd.cpp"),
        "sd-cpp-windows-cpu": ("windows", "sd.cpp-cpu"),
        "sd-cpp-windows-cuda12": ("windows", "sd.cpp-cuda12"),
        "sd-cpp-linux-vulkan": ("linux", "sd.cpp"),
        "sd-cpp-macos-arm64": ("macos", "sd.cpp-arm64"),
        "whisper-cpp-windows": ("windows", "whisper.cpp"),
        "whisper-cpp-linux": ("linux", "whisper.cpp"),
        "piper-tts-windows": ("windows", "piper"),
        "piper-tts-linux": ("linux", "piper"),
        "piper-tts-macos-arm64": ("macos", "piper"),
    }
    spec = mapping.get(entry_id)
    if not spec or not archive_path.exists():
        return None
    os_name, tool_name = spec
    target = dest_vault / "runtime" / os_name / tool_name
    if target.exists():
        shutil.rmtree(target, ignore_errors=True)
    try:
        name_l = archive_path.name.lower()
        if name_l.endswith(".zip"):
            _safe_extract_zip(archive_path, target)
        elif name_l.endswith((".tar.gz", ".tgz", ".tar.xz", ".tar.bz2")):
            _safe_extract_tar(archive_path, target)
        return target
    except Exception:
        return None


def _make_executable(path: Path) -> None:
    try:
        mode = path.stat().st_mode
        path.chmod(mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    except OSError:
        pass


DATASET_ORPHAN_SUFFIXES = (
    ".part", ".tmp", ".aria2",
    ".zim", ".gguf", ".pmtiles", ".pbf", ".mwm",
    ".bz2", ".gz", ".xz", ".tgz", ".zip", ".7z", ".tar",
    ".apk", ".iso", ".pdf", ".epub", ".bin", ".sql", ".sqlite", ".db", ".csv", ".rdf",
)

PROTECTED_CATEGORY_FILES = {
    "run-ai-windows.cmd",
    "run-ai-linux.sh",
    "run-ai-macos.command",
}


def _is_temp_part_file(path: Path) -> bool:
    return path.name.lower().endswith((".part", ".part.meta", ".tmp", ".aria2"))


def _is_dataset_orphan_candidate(path: Path) -> bool:
    name_l = path.name.lower()
    if name_l in PROTECTED_CATEGORY_FILES or name_l.startswith("."):
        return False
    return name_l.endswith(DATASET_ORPHAN_SUFFIXES)


def _strip_part_suffix(name: str) -> str:
    low = name.lower()
    for suf in (".part", ".tmp", ".aria2"):
        if low.endswith(suf):
            return name[: -len(suf)]
    return name


def _version_stem_key(filename: str) -> str:
    """Normalize snapshot/version tokens so dated siblings like us-261208.osm.pbf & us-261209.osm.pbf match."""
    base = _strip_part_suffix(filename).lower()
    base = re.sub(r"\d{4}-\d{2}-\d{2}", "DATE", base)
    base = re.sub(r"\d{4}-\d{2}[a-z]?(?=[._-]|$)", "DATE", base)
    base = re.sub(r"(?<![a-z0-9])\d{6,8}(?=[._-]|$)", "DATE", base)
    base = re.sub(r"(?<![a-z0-9])b\d{4,}(?=[._-]|$)", "BUILD", base)
    base = re.sub(r"(?<![a-z0-9])v?\d+\.\d+(?:\.\d+)*(?:-\d+)?(?=[._-]|$)", "VER", base)
    return base


def prune_entry_stale_parts(dest: Path, out_file: Path, *, old_rel: str | None = None) -> list[dict[str, Any]]:
    """Remove leftover/superseded .part/.tmp files for a newly completed dataset entry."""
    removed: list[dict[str, Any]] = []
    if not out_file.parent.exists():
        return removed
    target_key = _version_stem_key(out_file.name)
    old_name = Path(old_rel).name if old_rel else None
    old_key = _version_stem_key(old_name) if old_name else None

    for cand in sorted(out_file.parent.iterdir()):
        if not cand.is_file() or not _is_temp_part_file(cand):
            continue
        base_name = _strip_part_suffix(cand.name)
        ckey = _version_stem_key(cand.name)
        if base_name == out_file.name or (old_name and base_name == old_name) or ckey == target_key or (old_key and ckey == old_key):
            try:
                sz = cand.stat().st_size
                cand.unlink()
                removed.append({
                    "path": cand.relative_to(dest).as_posix(),
                    "size_bytes": sz,
                    "reason": "superseded_part",
                })
            except OSError:
                pass
    return removed


def cleanup_orphaned_files(
    vault_dir: Path,
    *,
    dry_run: bool = False,
    parts_only: bool = False,
    prune_unselected: bool = False,
    active_part_paths: list[Path] | set[Path] | None = None,
    keep_parts_for_incomplete: bool = False,
) -> dict[str, Any]:
    """Safely remove orphaned .part/.tmp files and untracked/superseded dataset archives inside category folders.

    Never touches top-level portable launchers, vault.db, index.html, library.xml, runtime/, app/, scripts/,
    status/, ai/skills/, or ai/run-ai-* helper scripts.
    """
    dest = Path(vault_dir).expanduser().resolve()
    state = load_state(dest) if dest.exists() else {}
    manifest: dict[str, Any] = {}
    mf_path = dest / MANIFEST_FILE
    if mf_path.exists():
        try:
            manifest = json.loads(mf_path.read_text(encoding="utf-8"))
        except Exception:
            pass

    selected_ids = set(manifest.get("selected_ids") or [])
    active_resolved = {Path(p).expanduser().resolve() for p in (active_part_paths or [])}
    removed: list[dict[str, Any]] = []
    kept_parts: list[dict[str, Any]] = []
    removed_state_ids: list[str] = []

    # 1. Optionally remove files for entries removed from .okv-manifest.json
    if prune_unselected and selected_ids and state:
        state_changed = False
        for eid in list(state.keys()):
            if eid in selected_ids:
                continue
            rec = state[eid]
            rel = str(rec.get("file") or "")
            fp = (dest / rel) if rel else None
            if fp and fp.is_file():
                try:
                    sz = fp.stat().st_size
                    if not dry_run:
                        fp.unlink()
                    removed.append({"path": rel.replace("\\", "/"), "size_bytes": sz, "reason": "deselected_item"})
                except OSError:
                    pass
            removed_state_ids.append(eid)
            if not dry_run:
                del state[eid]
                state_changed = True
        if state_changed:
            save_state(dest, state)

    tracked_rel = {str(v.get("file") or "").replace("\\", "/") for v in state.values() if v.get("file")}
    tracked_keys_by_cat: dict[str, set[str]] = {}
    for rel in tracked_rel:
        rp = Path(rel)
        if len(rp.parts) >= 2:
            tracked_keys_by_cat.setdefault(rp.parts[0], set()).add(_version_stem_key(rp.name))
    has_incomplete_selected = bool(selected_ids and (selected_ids - set(state.keys())))

    # 2. Sweep only dataset category directories for stale .part files & untracked dataset archives
    for cat in CATEGORY_TITLES:
        cdir = dest / cat
        if not cdir.is_dir():
            continue
        cat_keys = tracked_keys_by_cat.get(cat, set())
        for p in sorted(cdir.iterdir()):
            if not p.is_file():
                continue
            rel = p.relative_to(dest).as_posix()
            if rel in tracked_rel:
                continue
            try:
                sz = p.stat().st_size
            except OSError:
                continue

            if _is_temp_part_file(p):
                if p.resolve() in active_resolved:
                    kept_parts.append({"path": rel, "size_bytes": sz, "reason": "active_transfer"})
                    continue
                is_superseded = (_strip_part_suffix(rel) in tracked_rel) or (_version_stem_key(p.name) in cat_keys)
                if keep_parts_for_incomplete and not is_superseded and has_incomplete_selected:
                    kept_parts.append({"path": rel, "size_bytes": sz, "reason": "resumable_incomplete"})
                    continue
                reason = "superseded_part" if is_superseded else "orphaned_part"
                if not dry_run:
                    try:
                        p.unlink()
                    except OSError:
                        continue
                removed.append({"path": rel, "size_bytes": sz, "reason": reason})
            elif not parts_only and state and _is_dataset_orphan_candidate(p):
                if not dry_run:
                    try:
                        p.unlink()
                    except OSError:
                        continue
                removed.append({"path": rel, "size_bytes": sz, "reason": "untracked_dataset"})

    reclaimed = sum(int(x["size_bytes"]) for x in removed)
    return {
        "vault_path": str(dest),
        "dry_run": dry_run,
        "removed": removed,
        "removed_count": len(removed),
        "reclaimed_bytes": reclaimed,
        "reclaimed_human": human_bytes(reclaimed),
        "kept_parts": kept_parts,
        "removed_state_ids": removed_state_ids,
    }


def stage_portable_bundle(
    dest: Path,
    root: Path,
    *,
    selected_ids: list[str] | None = None,
    kit: str | int | None = None,
    auto_update: bool = True,
    build_db: bool = True,
    build_fallback_ui: bool = True,
    merge_selected_ids: bool = False,
    remove_selected_ids: list[str] | None = None,
    max_allocation_gb: float | None = None,
    headroom_pct: float | None = None,
    auto_pull_new_items: bool | None = None,
    auto_upgrade_models: bool | None = None,
    include_macos_runtimes: bool | None = None,
) -> dict[str, Any]:
    """Copy all substantial files needed to run the vault offline on BOTH Windows and Linux + Browser Fallback."""
    dest = Path(dest).expanduser().resolve()
    dest.mkdir(parents=True, exist_ok=True)
    staged: list[str] = []

    # 1. Copy catalog & status metadata
    cat_src = root / "catalog.yaml"
    if not cat_src.exists():
        cat_src = bundle_root() / "catalog.yaml"
    if cat_src.exists() and cat_src.resolve() != (dest / "catalog.yaml").resolve():
        shutil.copy2(cat_src, dest / "catalog.yaml")
        staged.append("catalog.yaml")

    status_dst = dest / "status"
    status_dst.mkdir(parents=True, exist_ok=True)
    for fn in ("status.json", "history.json", "metrics.json"):
        src = root / "status" / fn
        if not src.exists():
            src = bundle_root() / "status" / fn
        if src.exists() and src.resolve() != (status_dst / fn).resolve():
            shutil.copy2(src, status_dst / fn)
            staged.append(f"status/{fn}")

    # 2. Copy Python toolkit package (`okv/` + `scripts/okv.py` + `requirements.txt`) so Linux & Windows with Python work natively
    pkg_src = Path(__file__).resolve().parent
    pkg_dst = dest / "app" / "okv"
    if pkg_src.exists() and pkg_src.resolve() != pkg_dst.resolve() and not is_frozen():
        if pkg_dst.exists():
            shutil.rmtree(pkg_dst, ignore_errors=True)
        shutil.copytree(
            pkg_src,
            pkg_dst,
            ignore=shutil.ignore_patterns("__pycache__", "*.pyc", "*.pyo"),
        )
        staged.append("app/okv/")

    scripts_dst = dest / "scripts"
    scripts_dst.mkdir(parents=True, exist_ok=True)
    for sf in ("okv.py", "okv.cmd", "okv.ps1", "okv-macos.command", "run-ai.sh", "download.sh", "check-updates.sh", "plan.sh"):
        src = root / "scripts" / sf
        if src.exists() and src.resolve() != (scripts_dst / sf).resolve():
            shutil.copy2(src, scripts_dst / sf)
            if sf.endswith((".sh", ".command")):
                _make_executable(scripts_dst / sf)
            staged.append(f"scripts/{sf}")

    # 3. Copy standalone compiled binaries if running frozen or present in root/dist/
    bin_win_dir = dest / "runtime" / "windows"
    bin_mac_dir = dest / "runtime" / "macos"
    bin_lin_dir = dest / "runtime" / "linux"
    bin_win_dir.mkdir(parents=True, exist_ok=True)
    bin_mac_dir.mkdir(parents=True, exist_ok=True)
    bin_lin_dir.mkdir(parents=True, exist_ok=True)
    if is_frozen():
        exe = Path(sys.executable).resolve()
        if sys.platform == "win32":
            shutil.copy2(exe, bin_win_dir / exe.name)
            staged.append(f"runtime/windows/{exe.name}")
        elif sys.platform == "darwin":
            out_bin = bin_mac_dir / exe.name
            shutil.copy2(exe, out_bin)
            _make_executable(out_bin)
            staged.append(f"runtime/macos/{exe.name}")
        else:
            out_bin = bin_lin_dir / exe.name
            shutil.copy2(exe, out_bin)
            _make_executable(out_bin)
            staged.append(f"runtime/linux/{exe.name}")
    dist_dir = root / "dist"
    if dist_dir.exists():
        for bfile in dist_dir.iterdir():
            if not bfile.is_file():
                continue
            bn = bfile.name.lower()
            if bfile.suffix.lower() == ".exe":
                shutil.copy2(bfile, bin_win_dir / bfile.name)
                staged.append(f"runtime/windows/{bfile.name}")
            elif "macos" in bn or "darwin" in bn:
                out_bin = bin_mac_dir / bfile.name
                shutil.copy2(bfile, out_bin)
                _make_executable(out_bin)
                staged.append(f"runtime/macos/{bfile.name}")
            elif "linux" in bn:
                out_bin = bin_lin_dir / bfile.name
                shutil.copy2(bfile, out_bin)
                _make_executable(out_bin)
                staged.append(f"runtime/linux/{bfile.name}")

    # 4. Write top-level one-click Windows, macOS & Linux launchers with pre-flight dependency & error diagnostics
    win_cmd = (
        "@echo off\r\n"
        "setlocal EnableDelayedExpansion\r\n"
        "set \"VAULT=%~dp0\"\r\n"
        "if \"%VAULT:~-1%\"==\"\\\" set \"VAULT=%VAULT:~0,-1%\"\r\n"
        "set \"OKV_ROOT=%VAULT%\"\r\n"
        "echo ============================================================\r\n"
        "echo   Offline Knowledge Vault - Portable Launcher (Windows)\r\n"
        "echo   Vault: %VAULT%\r\n"
        "echo ============================================================\r\n"
        "if exist \"%VAULT%\\runtime\\windows\\okv-app-windows-x86_64.exe\" (\r\n"
        "  echo [OK] Launching standalone Windows desktop app...\r\n"
        "  start \"\" \"%VAULT%\\runtime\\windows\\okv-app-windows-x86_64.exe\" --vault \"%VAULT%\" %*\r\n"
        "  exit /b 0\r\n"
        ")\r\n"
        "if exist \"%VAULT%\\runtime\\windows\\okv-app.exe\" (\r\n"
        "  echo [OK] Launching standalone Windows desktop app...\r\n"
        "  start \"\" \"%VAULT%\\runtime\\windows\\okv-app.exe\" --vault \"%VAULT%\" %*\r\n"
        "  exit /b 0\r\n"
        ")\r\n"
        "if exist \"%VAULT%\\runtime\\windows\\okv.exe\" (\r\n"
        "  echo [OK] Launching standalone OKV server...\r\n"
        "  \"%VAULT%\\runtime\\windows\\okv.exe\" serve --vault \"%VAULT%\" --onboarding %*\r\n"
        "  if not !ERRORLEVEL!==0 (\r\n"
        "    echo.\r\n"
        "    echo [ERROR] okv.exe exited with code !ERRORLEVEL!. Check port 8765 or drive permissions.\r\n"
        "    pause\r\n"
        "  )\r\n"
        "  exit /b !ERRORLEVEL!\r\n"
        ")\r\n"
        "where python >nul 2>nul\r\n"
        "if !ERRORLEVEL!==0 (\r\n"
        "  echo [CHECK] Checking Python 3.10+ and PyYAML dependencies...\r\n"
        "  python -c \"import sys, sqlite3; assert sys.version_info >= (3,10), sys.version\" 2>\"%TEMP%\\okv_py_err.txt\"\r\n"
        "  if not !ERRORLEVEL!==0 (\r\n"
        "    echo [ERROR] Python 3.10+ is required:\r\n"
        "    type \"%TEMP%\\okv_py_err.txt\"\r\n"
        "    goto :fallback\r\n"
        "  )\r\n"
        "  python -c \"import yaml\" 2>\"%TEMP%\\okv_yaml_err.txt\"\r\n"
        "  if not !ERRORLEVEL!==0 (\r\n"
        "    echo [WARN] Missing dependency: PyYAML ^(yaml^). Attempting quick install...\r\n"
        "    python -m pip install --user pyyaml>=6\r\n"
        "    python -c \"import yaml\" 2>\"%TEMP%\\okv_yaml_err.txt\"\r\n"
        "    if not !ERRORLEVEL!==0 (\r\n"
        "      echo [ERROR] Could not import PyYAML ^(offline or pip error^):\r\n"
        "      type \"%TEMP%\\okv_yaml_err.txt\"\r\n"
        "      echo Fix: Run `pip install pyyaml` when online, or open index.html below.\r\n"
        "      goto :fallback\r\n"
        "    )\r\n"
        "  )\r\n"
        "  set \"PYTHONPATH=%VAULT%\\app;%PYTHONPATH%\"\r\n"
        "  echo [OK] All dependencies verified. Starting OKV Server & Machine Setup Walkthrough...\r\n"
        "  python -m okv.cli serve --vault \"%VAULT%\" --onboarding %*\r\n"
        "  set \"RC=!ERRORLEVEL!\"\r\n"
        "  if not !RC!==0 (\r\n"
        "    echo.\r\n"
        "    echo [ERROR] OKV server stopped with exit code !RC!.\r\n"
        "    echo Diagnostic tip: run `python -m okv.cli doctor --vault \"%VAULT%\"` to inspect dependencies.\r\n"
        "    pause\r\n"
        "  )\r\n"
        "  exit /b !RC!\r\n"
        ")\r\n"
        "echo [MISSING] Python 3.10+ was not found on this Windows PC.\r\n"
        "for %%F in (\"%VAULT%\\software\\apps\\python-*.exe\") do (\r\n"
        "  echo [TIP] Offline Python installer is included on this drive: %%F\r\n"
        "  echo       Run it once ^(check 'Add python.exe to PATH'^), then re-run this launcher.\r\n"
        ")\r\n"
        ":fallback\r\n"
        "echo.\r\n"
        "echo Opening zero-install browser fallback ^(%VAULT%\\index.html^)...\r\n"
        "start \"\" \"%VAULT%\\index.html\"\r\n"
        "pause\r\n"
    )
    (dest / "OKV-START-WINDOWS.cmd").write_text(win_cmd, encoding="utf-8")
    staged.append("OKV-START-WINDOWS.cmd")

    win_ps1 = (
        "# Offline Knowledge Vault - PowerShell Launcher with Dependency Diagnostics (Windows)\n"
        "$Vault = $PSScriptRoot\n"
        "$env:OKV_ROOT = $Vault\n"
        "Write-Host '=== Offline Knowledge Vault (Windows PowerShell) ===' -ForegroundColor Cyan\n"
        "$cands = @(\n"
        "  (Join-Path $Vault 'runtime\\windows\\okv-app-windows-x86_64.exe'),\n"
        "  (Join-Path $Vault 'runtime\\windows\\okv-app.exe'),\n"
        "  (Join-Path $Vault 'runtime\\windows\\okv.exe')\n"
        ")\n"
        "foreach ($c in $cands) {\n"
        "  if (Test-Path $c) {\n"
        "    if ($c -like '*okv.exe') { & $c serve --vault $Vault --onboarding @args } else { & $c --vault $Vault @args }\n"
        "    exit $LASTEXITCODE\n"
        "  }\n"
        "}\n"
        "if (Get-Command python -ErrorAction SilentlyContinue) {\n"
        "  $yamlCheck = python -c 'import sys, yaml; assert sys.version_info >= (3,10)' 2>&1\n"
        "  if ($LASTEXITCODE -ne 0) {\n"
        "    Write-Warning \"Dependency check issue: $yamlCheck\"\n"
        "    Write-Host 'Attempting: python -m pip install --user pyyaml>=6' -ForegroundColor Yellow\n"
        "    python -m pip install --user pyyaml>=6\n"
        "    $yamlCheck2 = python -c 'import yaml' 2>&1\n"
        "    if ($LASTEXITCODE -ne 0) {\n"
        "      Write-Host \"[ERROR] PyYAML still unavailable: $yamlCheck2\" -ForegroundColor Red\n"
        "      Write-Host 'Opening zero-install browser fallback (index.html)...'\n"
        "      Start-Process (Join-Path $Vault 'index.html')\n"
        "      if ([Environment]::UserInteractive -and -not $env:CI) { Read-Host 'Press Enter to close' }\n"
        "      exit 1\n"
        "    }\n"
        "  }\n"
        "  $env:PYTHONPATH = (Join-Path $Vault 'app') + ';' + $env:PYTHONPATH\n"
        "  python -m okv.cli serve --vault $Vault --onboarding @args\n"
        "  if ($LASTEXITCODE -ne 0) {\n"
        "    Write-Host \"[ERROR] OKV exited with code $LASTEXITCODE. Run: python -m okv.cli doctor --vault '$Vault'\" -ForegroundColor Red\n"
        "    if ([Environment]::UserInteractive -and -not $env:CI) { Read-Host 'Press Enter to close' }\n"
        "  }\n"
        "  exit $LASTEXITCODE\n"
        "}\n"
        "$pyInst = Get-ChildItem (Join-Path $Vault 'software\\apps') -Filter 'python-*.exe' -ErrorAction SilentlyContinue | Select-Object -First 1\n"
        "if ($pyInst) { Write-Host \"[TIP] Offline Python installer on drive: $($pyInst.FullName)\" -ForegroundColor Yellow }\n"
        "Write-Host 'Opening zero-install browser fallback (index.html)...'\n"
        "Start-Process (Join-Path $Vault 'index.html')\n"
    )
    (dest / "OKV-START-WINDOWS.ps1").write_text(win_ps1, encoding="utf-8")
    staged.append("OKV-START-WINDOWS.ps1")

    linux_sh = (
        "#!/usr/bin/env bash\n"
        "set -uo pipefail\n"
        "VAULT=\"$(cd \"$(dirname \"$0\")\" && pwd)\"\n"
        "export OKV_ROOT=\"$VAULT\"\n"
        "echo '============================================================'\n"
        "echo '  Offline Knowledge Vault - Portable Launcher (Linux)'\n"
        "echo \"  Vault: $VAULT\"\n"
        "echo '============================================================'\n"
        "for bin in \\\n"
        "  \"$VAULT/runtime/linux/okv-app-linux-x86_64\" \\\n"
        "  \"$VAULT/runtime/linux/okv-app\" \\\n"
        "  \"$VAULT/runtime/linux/okv-linux-x86_64\" \\\n"
        "  \"$VAULT/runtime/linux/okv\"; do\n"
        "  if [[ -x \"$bin\" ]]; then\n"
        "    if [[ \"$bin\" == *okv-app* ]]; then\n"
        "      exec \"$bin\" --vault \"$VAULT\" \"$@\"\n"
        "    else\n"
        "      exec \"$bin\" serve --vault \"$VAULT\" --onboarding \"$@\"\n"
        "    fi\n"
        "  fi\n"
        "done\n"
        "if command -v python3 >/dev/null 2>&1; then\n"
        "  if ! python3 -c 'import sys; assert sys.version_info >= (3,10)' 2>/dev/null; then\n"
        "    echo \"[ERROR] Python 3.10+ required; found: $(python3 --version 2>&1)\"\n"
        "  else\n"
        "    if ! python3 -c 'import yaml' 2>/dev/null; then\n"
        "      echo '[WARN] PyYAML (yaml) not installed. Attempting pip install --user pyyaml...'\n"
        "      python3 -m pip install --user 'pyyaml>=6' || echo '[ERROR] Could not install PyYAML (offline? Install python3-yaml via apt/dnf/pacman).'\n"
        "    fi\n"
        "    if python3 -c 'import yaml' 2>/dev/null; then\n"
        "      export PYTHONPATH=\"$VAULT/app:${PYTHONPATH:-}\"\n"
        "      python3 -m okv.cli serve --vault \"$VAULT\" --onboarding \"$@\"\n"
        "      RC=$?\n"
        "      if [[ $RC -ne 0 ]]; then\n"
        "        echo \"[ERROR] OKV exited with code $RC. Debug with: PYTHONPATH=\\\"$VAULT/app\\\" python3 -m okv.cli doctor --vault \\\"$VAULT\\\"\"\n"
        "      fi\n"
        "      exit $RC\n"
        "    fi\n"
        "  fi\n"
        "else\n"
        "  echo '[MISSING] python3 not found. Install python3 + python3-yaml to unlock full SQLite FTS5 & Offline AI.'\n"
        "fi\n"
        "echo 'Opening zero-install browser fallback (index.html)...'\n"
        "if command -v xdg-open >/dev/null 2>&1; then\n"
        "  xdg-open \"$VAULT/index.html\"\n"
        "else\n"
        "  echo \"Open this file in any web browser: $VAULT/index.html\"\n"
        "fi\n"
    )
    lsh_path = dest / "okv-start-linux.sh"
    with open(lsh_path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(linux_sh)
    _make_executable(lsh_path)
    staged.append("okv-start-linux.sh")

    macos_cmd = (
        "#!/usr/bin/env bash\n"
        "set -uo pipefail\n"
        "VAULT=\"$(cd \"$(dirname \"$0\")\" && pwd)\"\n"
        "ARCH=\"$(uname -m)\"\n"
        "export OKV_ROOT=\"$VAULT\"\n"
        "echo '============================================================'\n"
        "echo '  Offline Knowledge Vault - Portable Launcher (macOS)'\n"
        "echo \"  Vault: $VAULT  (Arch: $ARCH)\"\n"
        "echo '============================================================'\n"
        "for bin in \\\n"
        "  \"$VAULT/runtime/macos/okv-app-macos-$ARCH\" \\\n"
        "  \"$VAULT/runtime/macos/okv-app-macos-arm64\" \\\n"
        "  \"$VAULT/runtime/macos/okv-app-macos-x86_64\" \\\n"
        "  \"$VAULT/runtime/macos/okv-app\" \\\n"
        "  \"$VAULT/runtime/macos/okv-macos-$ARCH\" \\\n"
        "  \"$VAULT/runtime/macos/okv\"; do\n"
        "  if [[ -x \"$bin\" ]]; then\n"
        "    if [[ \"$bin\" == *okv-app* ]]; then\n"
        "      exec \"$bin\" --vault \"$VAULT\" \"$@\"\n"
        "    else\n"
        "      exec \"$bin\" serve --vault \"$VAULT\" --onboarding \"$@\"\n"
        "    fi\n"
        "  fi\n"
        "done\n"
        "if command -v python3 >/dev/null 2>&1; then\n"
        "  if ! python3 -c 'import sys; assert sys.version_info >= (3,10)' 2>/dev/null; then\n"
        "    echo \"[ERROR] Python 3.10+ required; found: $(python3 --version 2>&1)\"\n"
        "    echo 'Fix: Install Python 3.12+ via python.org or `brew install python@3.12`.'\n"
        "  else\n"
        "    if ! python3 -c 'import yaml' 2>/dev/null; then\n"
        "      echo '[WARN] PyYAML (yaml) not installed. Attempting pip3 install --user pyyaml...'\n"
        "      python3 -m pip install --user 'pyyaml>=6' || echo '[ERROR] Could not install PyYAML (offline or PEP 668 externally-managed env; try `pip3 install --break-system-packages pyyaml`).'\n"
        "    fi\n"
        "    if python3 -c 'import yaml' 2>/dev/null; then\n"
        "      export PYTHONPATH=\"$VAULT/app:${PYTHONPATH:-}\"\n"
        "      python3 -m okv.cli serve --vault \"$VAULT\" --onboarding \"$@\"\n"
        "      RC=$?\n"
        "      if [[ $RC -ne 0 ]]; then\n"
        "        echo \"[ERROR] OKV exited with code $RC. Debug with: PYTHONPATH=\\\"$VAULT/app\\\" python3 -m okv.cli doctor --vault \\\"$VAULT\\\"\"\n"
        "        read -r -p 'Press Enter to close...' _ || true\n"
        "      fi\n"
        "      exit $RC\n"
        "    fi\n"
        "  fi\n"
        "else\n"
        "  echo '[MISSING] python3 not found. Install Python 3.10+ via python.org or Homebrew.'\n"
        "fi\n"
        "echo 'Opening zero-install browser fallback (index.html)...'\n"
        "open \"$VAULT/index.html\"\n"
        "read -r -p 'Press Enter to close...' _ || true\n"
    )
    mcmd_path = dest / "OKV-START-MACOS.command"
    with open(mcmd_path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(macos_cmd)
    _make_executable(mcmd_path)
    staged.append("OKV-START-MACOS.command")

    # 4b. Android Termux launcher (LF) + Native Android Companion APK (OKV-ANDROID.apk) if built/downloaded
    from .android_tools import find_okv_android_apk, generate_termux_launcher_script
    tsh_path = dest / "okv-start-android-termux.sh"
    with open(tsh_path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(generate_termux_launcher_script())
    _make_executable(tsh_path)
    staged.append("okv-start-android-termux.sh")

    apk_src = find_okv_android_apk(dest, root)
    if apk_src and apk_src.exists():
        rt_and = dest / "runtime" / "android"
        rt_and.mkdir(parents=True, exist_ok=True)
        rt_apk = rt_and / "okv-android-universal.apk"
        root_apk = dest / "OKV-ANDROID.apk"
        if apk_src.resolve() != rt_apk.resolve():
            shutil.copy2(apk_src, rt_apk)
        if apk_src.resolve() != root_apk.resolve():
            shutil.copy2(apk_src, root_apk)
        staged.extend(["runtime/android/okv-android-universal.apk", "OKV-ANDROID.apk"])

    # 5. Offline AI launcher helpers (Windows + Linux) inside ai/
    ai_dir = dest / "ai"
    ai_dir.mkdir(parents=True, exist_ok=True)
    ai_win_cmd = (
        "@echo off\r\n"
        "setlocal enabledelayedexpansion\r\n"
        "set \"VAULT=%~dp0..\"\r\n"
        "set \"MODEL=\"\r\n"
        "for /r \"%VAULT%\\ai\" %%F in (*.gguf) do if not defined MODEL set \"MODEL=%%F\"\r\n"
        "if not defined MODEL (\r\n"
        "  echo No .gguf model found in %VAULT%\\ai\\. Download one with the OKV app or CLI.\r\n"
        "  pause & exit /b 1\r\n"
        ")\r\n"
        "set \"SRV=\"\r\n"
        "for /r \"%VAULT%\\runtime\\windows\" %%B in (llama-server.exe) do if not defined SRV set \"SRV=%%B\"\r\n"
        "if not defined SRV (\r\n"
        "  echo Extracting or missing llama-server.exe under %VAULT%\\runtime\\windows\\.\r\n"
        "  echo Run OKV-START-WINDOWS.cmd or install llama.cpp Windows release zip.\r\n"
        "  pause & exit /b 1\r\n"
        ")\r\n"
        "echo Starting Offline AI server on http://127.0.0.1:8089 with !MODEL!\r\n"
        "\"!SRV!\" -m \"!MODEL!\" --host 127.0.0.1 --port 8089 -c 4096\r\n"
    )
    (ai_dir / "run-ai-windows.cmd").write_text(ai_win_cmd, encoding="utf-8")
    ai_lin_sh = (
        "#!/usr/bin/env bash\n"
        "set -euo pipefail\n"
        "VAULT=\"$(cd \"$(dirname \"$0\")/..\" && pwd)\"\n"
        "MODEL=\"$(find \"$VAULT/ai\" -maxdepth 3 -name '*.gguf' | head -n 1 || true)\"\n"
        "if [[ -z \"$MODEL\" ]]; then\n"
        "  echo \"No .gguf model found under $VAULT/ai\"\n"
        "  exit 1\n"
        "fi\n"
        "SRV=\"$(find \"$VAULT/runtime/linux\" -name 'llama-server' -type f | head -n 1 || true)\"\n"
        "if [[ -z \"$SRV\" ]]; then\n"
        "  SRV=\"$(command -v llama-server || true)\"\n"
        "fi\n"
        "if [[ -z \"$SRV\" ]]; then\n"
        "  echo \"llama-server not found under $VAULT/runtime/linux. Run okv-start-linux.sh or extract llama.cpp tar.gz.\"\n"
        "  exit 1\n"
        "fi\n"
        "chmod +x \"$SRV\" 2>/dev/null || true\n"
        "LIB_DIR=\"$(dirname \"$SRV\")\"\n"
        "export LD_LIBRARY_PATH=\"$LIB_DIR:${LD_LIBRARY_PATH:-}\"\n"
        "echo \"Starting Offline AI server on http://127.0.0.1:8089 with $MODEL\"\n"
        "exec \"$SRV\" -m \"$MODEL\" --host 127.0.0.1 --port 8089 -c 4096\n"
    )
    ai_lsh = ai_dir / "run-ai-linux.sh"
    with open(ai_lsh, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(ai_lin_sh)
    _make_executable(ai_lsh)
    ai_mac_cmd = (
        "#!/usr/bin/env bash\n"
        "set -euo pipefail\n"
        "VAULT=\"$(cd \"$(dirname \"$0\")/..\" && pwd)\"\n"
        "ARCH=\"$(uname -m)\"\n"
        "MODEL=\"$(find \"$VAULT/ai\" -maxdepth 3 -name '*.gguf' | head -n 1 || true)\"\n"
        "if [[ -z \"$MODEL\" ]]; then\n"
        "  echo \"No .gguf model found under $VAULT/ai\"\n"
        "  exit 1\n"
        "fi\n"
        "EXTRA_ARGS=()\n"
        "if [[ \"$ARCH\" == \"arm64\" ]]; then\n"
        "  SRV=\"$(find \"$VAULT/runtime/macos/llama.cpp-arm64\" \"$VAULT/runtime/macos\" -name 'llama-server' -type f 2>/dev/null | head -n 1 || true)\"\n"
        "  EXTRA_ARGS+=(-ngl 99)\n"
        "else\n"
        "  SRV=\"$(find \"$VAULT/runtime/macos/llama.cpp-x64\" \"$VAULT/runtime/macos\" -name 'llama-server' -type f 2>/dev/null | head -n 1 || true)\"\n"
        "fi\n"
        "if [[ -z \"$SRV\" ]]; then\n"
        "  for cand in /opt/homebrew/bin/llama-server /usr/local/bin/llama-server; do\n"
        "    [[ -x \"$cand\" ]] && SRV=\"$cand\" && break\n"
        "  done\n"
        "fi\n"
        "if [[ -z \"$SRV\" ]]; then\n"
        "  SRV=\"$(command -v llama-server || true)\"\n"
        "fi\n"
        "if [[ -z \"$SRV\" ]]; then\n"
        "  echo \"llama-server not found under $VAULT/runtime/macos. Download llama-cpp-macos-arm64/x64 or run: brew install llama.cpp\"\n"
        "  exit 1\n"
        "fi\n"
        "chmod +x \"$SRV\" 2>/dev/null || true\n"
        "export DYLD_LIBRARY_PATH=\"$(dirname \"$SRV\"):${DYLD_LIBRARY_PATH:-}\"\n"
        "echo \"Starting Offline AI server on http://127.0.0.1:8089 with $MODEL\"\n"
        "exec \"$SRV\" -m \"$MODEL\" --host 127.0.0.1 --port 8089 -c 4096 \"${EXTRA_ARGS[@]}\"\n"
    )
    ai_mcmd = ai_dir / "run-ai-macos.command"
    with open(ai_mcmd, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(ai_mac_cmd)
    _make_executable(ai_mcmd)
    staged += ["ai/run-ai-windows.cmd", "ai/run-ai-macos.command", "ai/run-ai-linux.sh"]

    # 5b. Hermes Agent offline config, image-search/image-gen skills, tool bridge & launchers
    try:
        from .hermes import setup_hermes_agent
        setup_hermes_agent(dest)
        staged += [
            "ai/hermes/config.yaml",
            "ai/hermes/okv_hermes_tools.py",
            "ai/run-hermes-windows.bat",
            "ai/run-hermes-linux.sh",
            "ai/run-hermes-macos.command",
        ]
    except Exception:
        pass

    # 6. Human-readable offline drive boot guide
    drive_readme = f"""# Offline Knowledge Vault — Portable Drive

Created with **Offline Knowledge Vault v{__version__}** ({dt.datetime.now(dt.timezone.utc).strftime('%Y-%m-%d %H:%M UTC')}).

## Quick Start (No Internet Required)

### Windows
- Double-click **`OKV-START-WINDOWS.cmd`** (or run `OKV-START-WINDOWS.ps1`).
- It launches the local web server with full SQLite FTS5 search, PDF/PNG export, Kiwix ZIM search, and Offline AI chat in your browser.

### macOS (Apple Silicon & Intel)
- Double-click **`OKV-START-MACOS.command`** (first run: right-click → Open if macOS Gatekeeper prompts, or run `./OKV-START-MACOS.command` in Terminal).
- Launches the local server in Safari/Chrome/Firefox with Apple Silicon Metal GPU offload ready when bundled `llama.cpp` macOS runtimes are present.
- *Filesystem note:* `exFAT` is read-write across Windows, macOS, and Linux. `NTFS` drives are natively read-only on macOS (browsing/search/AI still work offline).

### Linux
- Run **`./okv-start-linux.sh`** from a terminal.
- Works on Ubuntu, Debian, Fedora, Arch, Mint, and live USB environments.

### Zero-Install Browser Fallback (Any OS / Locked-down PC)
- If you cannot run applications on this machine, simply open **`index.html`** directly in Chrome, Edge, Firefox, Safari, or Brave.
- Browse all categories, search entries, pull links, check average update cadences, and export PDF/PNG summaries right from the browser.

### Offline AI Assistant
- Windows: run `ai\\run-ai-windows.cmd` (starts `llama-server` on `http://127.0.0.1:8089`).
- macOS: double-click `ai/run-ai-macos.command` (uses Metal acceleration automatically on Apple Silicon).
- Linux: run `./ai/run-ai-linux.sh`.
- Or use the **Offline AI** tab inside the OKV app for vault-grounded RAG answers with source citations.
- *Disclaimer: LLMs can hallucinate. Always verify medical, legal, and safety instructions against the bundled encyclopedias and manuals.*

### Auto-Updating When Reconnected
- Plug this drive back into any computer running the Offline Knowledge Vault app (`okv serve` or `okv watch --auto-update`).
- It reads `.okv-manifest.json` and `.okv-state.json`, detects updated upstream snapshots, verifies checksums, and updates the drive automatically.

Upstream project: {REPO_URL}
"""
    (dest / "README-DRIVE.md").write_text(drive_readme, encoding="utf-8")
    staged.append("README-DRIVE.md")

    # 7. Save manifest (preserve existing vault_id if updating)
    prev_manifest: dict[str, Any] = {}
    mf_path = dest / ".okv-manifest.json"
    if mf_path.exists():
        try:
            prev_manifest = json.loads(mf_path.read_text(encoding="utf-8"))
        except Exception:
            pass
    dinfo = path_disk_info(dest)
    prev_sel = list(prev_manifest.get("selected_ids") or [])
    if selected_ids is None:
        merged_sel = prev_sel
    elif merge_selected_ids and prev_sel:
        merged_sel = list(dict.fromkeys(prev_sel + list(selected_ids)))
    else:
        merged_sel = list(dict.fromkeys(selected_ids))
    if remove_selected_ids:
        rem_set = set(remove_selected_ids)
        merged_sel = [i for i in merged_sel if i not in rem_set]

    known_cat_ids = list(prev_manifest.get("known_catalog_ids") or [])
    if (dest / "catalog.yaml").exists():
        try:
            known_cat_ids = list(dict.fromkeys(known_cat_ids + [e["id"] for e in load_catalog(dest / "catalog.yaml")]))
        except Exception:
            pass

    eff_cap = max_allocation_gb if max_allocation_gb is not None else prev_manifest.get("max_allocation_gb")
    eff_headroom = headroom_pct if headroom_pct is not None else prev_manifest.get("headroom_pct", DEFAULT_HEADROOM_PCT)
    eff_mac_rt = (
        include_macos_runtimes
        if include_macos_runtimes is not None
        else prev_manifest.get("include_macos_runtimes", any(r in merged_sel for r in MACOS_RUNTIME_IDS))
    )
    manifest = {
        "schema_version": 2,
        "vault_id": prev_manifest.get("vault_id") or str(uuid.uuid4()),
        "created_at": prev_manifest.get("created_at") or dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
        "last_synced_at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
        "okv_version": __version__,
        "kit": kit if kit is not None else prev_manifest.get("kit"),
        "selected_ids": merged_sel,
        "known_catalog_ids": known_cat_ids,
        "excluded_ids": prev_manifest.get("excluded_ids", []),
        "auto_update": auto_update,
        "auto_pull_new_items": auto_pull_new_items if auto_pull_new_items is not None else prev_manifest.get("auto_pull_new_items", True),
        "auto_upgrade_models": auto_upgrade_models if auto_upgrade_models is not None else prev_manifest.get("auto_upgrade_models", True),
        "headroom_pct": eff_headroom,
        "max_allocation_gb": eff_cap,
        "include_win_linux_runtimes": prev_manifest.get("include_win_linux_runtimes", True),
        "include_macos_runtimes": bool(eff_mac_rt),
        "drive_serial": dinfo.get("drive_serial", ""),
        "drive_label": dinfo.get("drive_label", ""),
    }

    # 8. Build SQLite FTS5 database right on the drive
    db_stats = None
    if build_db and (dest / "catalog.yaml").exists():
        db_stats = build_database(
            dest / "vault.db",
            catalog_file=dest / "catalog.yaml",
            status_file=dest / "status" / "status.json",
            history_file=dest / "status" / "history.json",
            metrics_file=dest / "status" / "metrics.json",
            vault_dirs=[dest],
            index_local_docs=True,
        )
        staged.append("vault.db")

    # 9. Build custom per-model agent SKILL.md packs for EVERY item staged on this drive
    if (dest / "catalog.yaml").exists():
        from .skills import build_skill_pack, detect_models_in_selection, materialize_skill_pack
        from .metrics import load_metrics
        cat_entries = load_catalog(dest / "catalog.yaml")
        st_rows = []
        if (dest / "status" / "status.json").exists():
            try:
                st_rows = json.loads((dest / "status" / "status.json").read_text(encoding="utf-8")).get("rows") or []
            except Exception:
                pass
        met_data = load_metrics(dest / "status" / "metrics.json") if (dest / "status" / "metrics.json").exists() else {}
        sel_list = manifest.get("selected_ids") or []
        models_for_drive = detect_models_in_selection(sel_list)
        if not models_for_drive:
            # Pick sensible default profile for the drive's kit
            k_val = manifest.get("kit")
            default_mid = (
                "llm-gemma3-270m-gguf" if k_val in (2, "2gb", None)
                else ("llm-qwen35-2b-gguf" if k_val in (64, "64gb")
                      else ("llm-qwen35-4b-gguf" if k_val in (256, "256gb") else "llm-qwen3-8b"))
            )
            models_for_drive = [default_mid]
        for mid in models_for_drive:
            spack = build_skill_pack(
                cat_entries,
                model_ref=mid,
                kit=manifest.get("kit") if not sel_list else None,
                vault_dir=dest,
                entry_ids=sel_list or None,
                status_rows=st_rows,
                metrics=met_data,
            )
            materialize_skill_pack(spack, dest / "ai" / "skills" / spack["model_profile"]["id"])
            staged.append(f"ai/skills/{spack['model_profile']['id']}/ ({spack['counts']['total']} skills)")

    # 10. Build zero-install static browser fallback on drive root
    if build_fallback_ui and (dest / "catalog.yaml").exists():
        build_static_site(
            out_dir=dest,
            catalog_file=dest / "catalog.yaml",
            status_file=dest / "status" / "status.json",
            history_file=dest / "status" / "history.json",
            metrics_file=dest / "status" / "metrics.json",
            local_vault_dir=dest,
            is_drive_bundle=True,
        )
        staged += ["index.html", "vault-data.js"]

    # 10. Build Kiwix library.xml if ZIMs and kiwix-manage are available
    zims = sorted(dest.rglob("*.zim"))
    if zims:
        km = _find_kiwix_manage(dest)
        if km:
            lib = dest / "library.xml"
            if lib.exists():
                lib.unlink()
            for z in zims:
                try:
                    subprocess.run([str(km), str(lib), "add", str(z)], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                except Exception:
                    pass
            if lib.exists():
                staged.append("library.xml")

    # Save .okv-manifest.json last so DriveWatcher only observes a fully staged vault
    save_manifest(dest, manifest)
    staged.append(".okv-manifest.json")

    return {"dest": str(dest), "staged": staged, "db": db_stats, "manifest": manifest}


def _find_kiwix_manage(vault_dir: Path) -> Path | None:
    if sys.platform == "win32":
        for p in (vault_dir / "runtime" / "windows").rglob("kiwix-manage.exe"):
            return p
    elif sys.platform == "darwin":
        mac_rt = vault_dir / "runtime" / "macos"
        if mac_rt.exists():
            for p in mac_rt.rglob("kiwix-manage"):
                if p.is_file():
                    _make_executable(p)
                    return p
        for hb in ("/opt/homebrew/bin/kiwix-manage", "/usr/local/bin/kiwix-manage"):
            if os.path.isfile(hb):
                return Path(hb)
    else:
        for p in (vault_dir / "runtime" / "linux").rglob("kiwix-manage"):
            if p.is_file():
                _make_executable(p)
                return p
    w = shutil.which("kiwix-manage")
    return Path(w) if w else None


class TransferManager:
    """Thread-safe async job runner for first-run drive setup & plug-in auto-sync transfers."""

    def __init__(
        self,
        root: Path,
        on_event: Callable[[dict[str, Any]], None] | None = None,
        mirror_tracker: MirrorHealthTracker | None = None,
    ):
        self.root = Path(root)
        self._on_event = on_event
        self.mirror_tracker = mirror_tracker if mirror_tracker is not None else DEFAULT_MIRROR_TRACKER
        self._lock = threading.Lock()
        self._jobs: dict[str, dict[str, Any]] = {}
        self._cancels: dict[str, threading.Event] = {}

    def _emit(self, evt_type: str, job: dict[str, Any]) -> None:
        if self._on_event:
            try:
                self._on_event({"type": evt_type, "job": self._snapshot(job)})
            except Exception:
                pass

    def _snapshot(self, job: dict[str, Any]) -> dict[str, Any]:
        return json.loads(json.dumps(job))

    def _refresh_disk_unlocked(self, job: dict[str, Any], dest: Path) -> None:
        try:
            probe = dest
            while not probe.exists() and probe.parent != probe:
                probe = probe.parent
            u = shutil.disk_usage(probe)
            job["disk_total_bytes"] = u.total
            job["disk_used_bytes"] = u.used
            job["disk_free_bytes"] = u.free
        except OSError:
            pass

    def _update_totals_unlocked(self, job: dict[str, Any], cur_total_done: int, live_bps: float | None = None) -> None:
        planned = max(job["planned_bytes"], cur_total_done)
        rem_b = max(0, planned - cur_total_done)
        job["transferred_bytes"] = cur_total_done
        job["remaining_bytes"] = rem_b
        job["remaining_items"] = max(0, job["total_items"] - job["completed_items"])
        if live_bps is not None:
            job["speed_bps"] = live_bps
        eff_bps = job["speed_bps"] if job["speed_bps"] > 100 else job.get("avg_speed_bps", 0.0)
        job["eta_seconds"] = int(rem_b / eff_bps) if eff_bps > 100 else (0 if rem_b == 0 else None)
        if planned > 0:
            job["overall_pct"] = round(min(99.5, (cur_total_done / planned) * 100.0), 1)
        else:
            job["overall_pct"] = round(min(99.5, (job["completed_items"] / max(1, job["total_items"])) * 99.5), 1)
        job["slow_mirrors"] = self.mirror_tracker.snapshot()

    def list_jobs(self) -> list[dict[str, Any]]:
        with self._lock:
            return [self._snapshot(j) for j in sorted(self._jobs.values(), key=lambda x: x["started_at"], reverse=True)[:15]]

    def get_job(self, job_id: str) -> dict[str, Any] | None:
        with self._lock:
            j = self._jobs.get(job_id)
            return self._snapshot(j) if j else None

    def cancel_job(self, job_id: str) -> bool:
        with self._lock:
            ev = self._cancels.get(job_id)
            if not ev:
                return False
            ev.set()
            return True

    def has_running_job_for(self, dest: Path) -> bool:
        try:
            want = Path(dest).expanduser().resolve()
        except OSError:
            want = Path(dest).expanduser()
        with self._lock:
            for j in self._jobs.values():
                if j.get("status") != "running":
                    continue
                try:
                    jdest = Path(j["dest"]).expanduser().resolve()
                except OSError:
                    jdest = Path(j["dest"]).expanduser()
                if jdest == want:
                    return True
        return False

    def start_sync_plan(
        self,
        plan: dict[str, Any],
        *,
        prune: bool = True,
        verify: bool = True,
        auto_update: bool = True,
        notify: bool = True,
        dry_run: bool = False,
    ) -> dict[str, Any]:
        """Execute a prioritized, capacity-checked sync plan from `plan_drive_sync`."""
        action_ids = list(plan.get("action_ids") or [])
        if not action_ids:
            raise ValueError("Drive is already up to date — no sync actions planned.")
        return self.start_transfer(
            dest=Path(plan["vault_path"]),
            entry_ids=action_ids,
            kit=plan.get("kit"),
            include_win_linux_runtimes=False,
            include_macos_runtimes=False,
            prune=prune,
            verify=verify,
            auto_update=auto_update,
            dry_run=dry_run,
            stage_only=False,
            notify=notify,
            force=True,  # plan_drive_sync already enforced headroom, allocation cap & FAT32 limits
            replaces_map=dict(plan.get("replaces_multi_map") or plan.get("replaces_map") or {}),
            swap_modes=dict(plan.get("swap_modes") or {}),
            merge_manifest_ids=True,
            max_allocation_gb=(plan.get("budget") or {}).get("max_allocation_gb"),
            headroom_pct=(plan.get("budget") or {}).get("headroom_pct"),
        )

    def resume_job(self, job_id: str, *, failed_only: bool = False) -> dict[str, Any]:
        """Start a new resumable job reusing a previous job's destination, options & item list."""
        prev = self.get_job(job_id)
        if not prev:
            raise ValueError(f"Transfer job '{job_id}' not found")
        if prev.get("status") == "running":
            return prev
        if failed_only:
            ids = [it["id"] for it in prev.get("items", []) if it.get("status") == "error"]
            if not ids:
                raise ValueError("No failed items to retry in this job")
        else:
            ids = list(prev.get("selected_ids") or [it["id"] for it in prev.get("items", [])])
        return self.start_transfer(
            dest=Path(prev["dest"]),
            entry_ids=ids,
            kit=prev.get("kit"),
            include_win_linux_runtimes=False if failed_only else bool(prev.get("include_win_linux_runtimes", False)),
            include_macos_runtimes=False if failed_only else bool(prev.get("include_macos_runtimes", False)),
            prune=bool(prev.get("prune", True)),
            verify=bool(prev.get("verify", True)),
            auto_update=bool(prev.get("auto_update", True)),
            dry_run=bool(prev.get("dry_run", False)),
            stage_only=bool(prev.get("stage_only", False)),
            notify=bool(prev.get("notify", True)),
            min_speed_bps=float(prev.get("min_speed_bps", DEFAULT_MIN_MIRROR_SPEED_BPS)),
            defer_below_bps=float(prev.get("defer_below_bps", DEFAULT_DEFER_SLOW_BPS)),
        )

    def start_transfer(
        self,
        *,
        dest: Path,
        entry_ids: list[str],
        kit: str | int | None = None,
        include_win_linux_runtimes: bool = True,
        include_macos_runtimes: bool = False,
        prune: bool = True,
        verify: bool = True,
        auto_update: bool = True,
        dry_run: bool = False,
        stage_only: bool = False,
        notify: bool = True,
        force: bool = False,
        min_speed_bps: float = DEFAULT_MIN_MIRROR_SPEED_BPS,
        defer_below_bps: float = DEFAULT_DEFER_SLOW_BPS,
        replaces_map: dict[str, str | list[str]] | None = None,
        swap_modes: dict[str, str] | None = None,
        merge_manifest_ids: bool = False,
        max_allocation_gb: float | None = None,
        headroom_pct: float | None = None,
    ) -> dict[str, Any]:
        entries_all = load_catalog(self.root / "catalog.yaml")
        emap = {e["id"]: e for e in entries_all}

        final_ids = list(dict.fromkeys(entry_ids))
        if include_win_linux_runtimes:
            for rid in CROSS_PLATFORM_RUNTIME_IDS:
                if rid in emap and rid not in final_ids:
                    final_ids.append(rid)
        if include_macos_runtimes:
            for rid in MACOS_RUNTIME_IDS:
                if rid in emap and rid not in final_ids:
                    final_ids.append(rid)

        selected = [emap[eid] for eid in final_ids if eid in emap]
        dest_p = Path(dest).expanduser()
        state = load_state(dest_p) if dest_p.exists() else {}

        if not stage_only and not dry_run and not force:
            fit = check_fit(selected, dest_p, existing_state=state, include_portable_bundle=True)
            if not fit["can_proceed"]:
                raise ValueError("; ".join(fit["reasons"]))

        job_id = uuid.uuid4().hex[:10]
        planned_bytes = sum(int(entry_bytes(e) or 0) for e in selected if is_entry_downloadable(e))
        job: dict[str, Any] = {
            "id": job_id,
            "dest": str(dest_p),
            "kit": kit,
            "selected_ids": final_ids,
            "include_win_linux_runtimes": include_win_linux_runtimes,
            "include_macos_runtimes": include_macos_runtimes,
            "prune": prune,
            "verify": verify,
            "auto_update": auto_update,
            "notify": notify,
            "min_speed_bps": min_speed_bps,
            "defer_below_bps": defer_below_bps,
            "deferred_items": 0,
            "replaces_map": dict(replaces_map or {}),
            "removed_previous_models": [],
            "merge_manifest_ids": merge_manifest_ids,
            "max_allocation_gb": max_allocation_gb,
            "headroom_pct": headroom_pct,
            "status": "running",
            "phase": "initializing",
            "started_at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
            "finished_at": None,
            "dry_run": dry_run,
            "stage_only": stage_only,
            "total_items": len(selected),
            "completed_items": 0,
            "remaining_items": len(selected),
            "downloaded_items": 0,
            "skipped_items": 0,
            "manual_items": 0,
            "failed_items": 0,
            "planned_bytes": planned_bytes,
            "transferred_bytes": 0,
            "remaining_bytes": planned_bytes,
            "already_on_disk_bytes": 0,
            "session_downloaded_bytes": 0,
            "speed_bps": 0.0,
            "avg_speed_bps": 0.0,
            "eta_seconds": None,
            "overall_pct": 0.0,
            "current_item": None,
            "current_mirror": None,
            "current_item_bytes": 0,
            "current_item_total": 0,
            "current_item_remaining": 0,
            "current_item_pct": 0.0,
            "current_item_switches": 0,
            "mirror_switches": 0,
            "slow_mirrors": self.mirror_tracker.snapshot(),
            "disk_total_bytes": None,
            "disk_used_bytes": None,
            "disk_free_bytes": None,
            "items": [
                {
                    "id": e["id"],
                    "name": e["name"],
                    "category": e["category"],
                    "size_bytes": int(entry_bytes(e) or 0),
                    "transferred_bytes": 0,
                    "remaining_bytes": int(entry_bytes(e) or 0),
                    "mirror": "",
                    "speed_bps": 0.0,
                    "status": "queued",
                    "message": "",
                }
                for e in selected
            ],
            "logs": [],
            "error": None,
            "notification_sent": False,
        }
        self._refresh_disk_unlocked(job, dest_p)
        cancel_evt = threading.Event()
        with self._lock:
            self._jobs[job_id] = job
            self._cancels[job_id] = cancel_evt

        t = threading.Thread(
            target=self._run_job,
            args=(
                job_id, dest_p, selected, final_ids, kit, prune, verify, auto_update,
                dry_run, stage_only, notify, min_speed_bps, defer_below_bps,
                dict(replaces_map or {}), dict(swap_modes or {}), merge_manifest_ids,
                max_allocation_gb, headroom_pct, cancel_evt,
            ),
            name=f"okv-transfer-{job_id}",
            daemon=True,
        )
        t.start()
        return self._snapshot(job)

    def _log(self, job: dict[str, Any], msg: str) -> None:
        ts = dt.datetime.now(dt.timezone.utc).strftime("%H:%M:%S")
        job["logs"].append(f"[{ts}] {msg}")
        job["logs"] = job["logs"][-250:]

    def _resolve_with_retry(self, entry: dict, cancel_evt: threading.Event) -> dict:
        r = resolve_entry(entry)
        for attempt in range(2):
            if r.get("status") == "ok" and r.get("url"):
                return r
            err = str(r.get("error") or "")
            if not any(
                tok in err
                for tok in (
                    "429", "502", "503", "504", "timed out", "Timeout",
                    "Temporary failure", "CERTIFICATE_VERIFY_FAILED",
                    "ConnectionReset", "RemoteDisconnected", "EOFError", "URLError",
                )
            ):
                return r
            if cancel_evt.wait(2.5 * (attempt + 1)):
                raise InterruptedError("Cancelled by user")
            r = resolve_entry(entry)
        return r

    def _run_job(
        self,
        job_id: str,
        dest: Path,
        selected: list[dict],
        all_selected_ids: list[str],
        kit: str | int | None,
        prune: bool,
        verify: bool,
        auto_update: bool,
        dry_run: bool,
        stage_only: bool,
        notify: bool,
        min_speed_bps: float,
        defer_below_bps: float,
        replaces_map: dict[str, str | list[str]],
        swap_modes: dict[str, str],
        merge_manifest_ids: bool,
        max_allocation_gb: float | None,
        headroom_pct: float | None,
        cancel_evt: threading.Event,
    ) -> None:
        with self._lock:
            job = self._jobs[job_id]
        try:
            if not dry_run:
                dest.mkdir(parents=True, exist_ok=True)
            state = load_state(dest) if dest.exists() else {}
            completed_bytes_base = 0
            session_wire_base = 0
            active_dl_seconds = 0.0
            last_disk_refresh = time.monotonic()
            item_lookup = {it["id"]: it for it in job["items"]}
            deferred_once: set[str] = set()
            deferred_queue: list[tuple[bool, float, int, dict]] = []
            replaced_old_ids: set[str] = set()

            if not stage_only:
                pending: deque[dict] = deque(selected)
                while pending or deferred_queue:
                    if not pending and deferred_queue:
                        ordered_def = _sort_deferred_entries(deferred_queue)
                        deferred_queue.clear()
                        pending.extend(ordered_def)
                        with self._lock:
                            self._log(
                                job,
                                f"[defer] starting priority retry pass for {len(ordered_def)} item(s) "
                                f"(multi-mirror & fastest observed first: {', '.join(x['id'] for x in ordered_def[:5])}"
                                f"{'...' if len(ordered_def) > 5 else ''})",
                            )
                        self._emit("transfer_progress", job)
                    e = pending.popleft()
                    if cancel_evt.is_set():
                        raise InterruptedError("Cancelled by user")
                    eid = e["id"]
                    it_rec = item_lookup[eid]
                    with self._lock:
                        job["deferred_items"] = sum(1 for it in job["items"] if it["status"] == "deferred")
                        job["current_item"] = eid
                        job["current_mirror"] = None
                        job["current_item_bytes"] = 0
                        job["current_item_total"] = int(entry_bytes(e) or 0)
                        job["current_item_remaining"] = int(entry_bytes(e) or 0)
                        job["current_item_pct"] = 0.0
                        job["current_item_switches"] = 0

                    if not is_entry_downloadable(e):
                        with self._lock:
                            it_rec["status"] = "manual"
                            it_rec["remaining_bytes"] = 0
                            it_rec["message"] = f"Manual/app-managed: {e['url']}"
                            job["manual_items"] += 1
                            job["completed_items"] += 1
                            self._update_totals_unlocked(job, completed_bytes_base)
                            self._log(job, f"[manual] {eid} — see {e['url']}")
                        self._emit("transfer_progress", job)
                        continue

                    with self._lock:
                        job["phase"] = f"resolving {eid}"
                        it_rec["status"] = "resolving"
                    self._emit("transfer_progress", job)

                    r = self._resolve_with_retry(e, cancel_evt)
                    have_v = state.get(eid, {})
                    local_rel = str(have_v.get("file") or "")
                    local_path = (dest / local_rel) if local_rel else None
                    local_exists = bool(local_path and local_path.is_file())

                    if r["status"] != "ok" or not r.get("url"):
                        err_msg = r.get("error", "could not resolve URL")
                        if local_exists and local_path is not None and any(
                            tok in str(err_msg) for tok in ("429", "502", "503", "504", "timed out", "Timeout")
                        ):
                            sz = int(have_v.get("size_bytes") or local_path.stat().st_size or entry_bytes(e) or 0)
                            completed_bytes_base += sz
                            with self._lock:
                                it_rec["status"] = "up_to_date"
                                it_rec["size_bytes"] = sz
                                it_rec["transferred_bytes"] = sz
                                it_rec["remaining_bytes"] = 0
                                it_rec["message"] = f"Kept local {have_v.get('version', '?')} (re-check retry deferred: {err_msg[:60]})"
                                job["skipped_items"] += 1
                                job["already_on_disk_bytes"] += sz
                                job["completed_items"] += 1
                                self._update_totals_unlocked(job, completed_bytes_base)
                                self._log(job, f"[ok] {eid} kept verified local copy ({have_v.get('version', '?')}); upstream re-check: {err_msg}")
                            self._emit("transfer_progress", job)
                            continue
                        with self._lock:
                            it_rec["status"] = "error"
                            it_rec["message"] = err_msg
                            job["failed_items"] += 1
                            job["completed_items"] += 1
                            self._update_totals_unlocked(job, completed_bytes_base)
                            self._log(job, f"[error] {eid}: {it_rec['message']}")
                        self._emit("transfer_progress", job)
                        continue

                    ver = str(r["latest"])
                    split_parts = [p for p in (r.get("split_parts") or []) if isinstance(p, dict) and p.get("url") and p.get("path")]
                    all_shards_exist = True
                    if len(split_parts) > 1:
                        shard_dir = local_path.parent if local_path is not None else (dest / e["category"])
                        all_shards_exist = all((shard_dir / Path(str(sp["path"])).name).is_file() for sp in split_parts)
                    sha_changed = bool(r.get("sha256") and have_v.get("sha256") and str(r["sha256"]).lower() != str(have_v["sha256"]).lower())
                    if (
                        have_v.get("version") == ver
                        and str(have_v.get("verify") or "").upper() != "FAILED"
                        and not sha_changed
                        and local_exists
                        and local_path is not None
                        and all_shards_exist
                    ):
                        sz = int(r.get("size") or have_v.get("size_bytes") or local_path.stat().st_size or entry_bytes(e) or 0)
                        completed_bytes_base += sz
                        with self._lock:
                            it_rec["status"] = "up_to_date"
                            it_rec["size_bytes"] = sz
                            it_rec["transferred_bytes"] = sz
                            it_rec["remaining_bytes"] = 0
                            it_rec["message"] = f"Already at {ver}"
                            job["skipped_items"] += 1
                            job["already_on_disk_bytes"] += sz
                            job["completed_items"] += 1
                            self._update_totals_unlocked(job, completed_bytes_base)
                            self._log(job, f"[ok] {eid} already up to date ({ver})")
                        self._emit("transfer_progress", job)
                        continue

                    fname = safe_download_filename(e, r)
                    out_file = dest / e["category"] / fname
                    exp_sz = int(r["size"]) if r.get("size") else (int(entry_bytes(e) or 0) or None)
                    part_file = out_file.with_name(out_file.name + ".part")
                    initial_part_bytes = part_file.stat().st_size if part_file.exists() else 0

                    if dry_run:
                        with self._lock:
                            it_rec["status"] = "planned"
                            it_rec["message"] = f"Would download {human_bytes(exp_sz)} ({ver})"
                            job["completed_items"] += 1
                            self._update_totals_unlocked(job, completed_bytes_base)
                            self._log(job, f"[dry-run] {eid} -> {out_file.relative_to(dest)} ({human_bytes(exp_sz)})")
                        self._emit("transfer_progress", job)
                        continue

                    # Atomic-first space check: if drive is too tight to hold previous + latest simultaneously,
                    # free the superseded previous version(s) ONLY now that live URL & size resolution succeeded.
                    raw_rep = replaces_map.get(eid)
                    replaces_ids: list[str] = (
                        [x for x in raw_rep if x and x != eid]
                        if isinstance(raw_rep, (list, tuple))
                        else ([raw_rep] if raw_rep and raw_rep != eid else [])
                    )
                    superseded_targets: list[tuple[str | None, str, Path]] = []
                    seen_sup: set[str] = set()
                    for rid_old in replaces_ids:
                        s_rel = str(state.get(rid_old, {}).get("file") or "")
                        if s_rel and s_rel not in seen_sup:
                            sp = dest / s_rel
                            if sp.is_file():
                                seen_sup.add(s_rel)
                                superseded_targets.append((rid_old, s_rel, sp))
                    # Also allow freeing the previous copy of the SAME entry (including identical-filename HF GGUF revisions)
                    # because stream_download_resumable downloads to `.part` first before atomic replace.
                    own_old_rel = str(have_v.get("file") or "")
                    if own_old_rel and own_old_rel not in seen_sup:
                        own_old_p = dest / own_old_rel
                        if own_old_p.is_file():
                            seen_sup.add(own_old_rel)
                            superseded_targets.append((None, own_old_rel, own_old_p))

                    need_wire = max(0, (exp_sz or 0) - initial_part_bytes)
                    if need_wire > 0:
                        try:
                            cur_free = shutil.disk_usage(dest).free
                        except OSError:
                            cur_free = need_wire + 64 * 1024 * 1024
                        temp_buf = min(64 * 1024 * 1024, max(4096, int(need_wire * 0.01)))
                        if cur_free < need_wire + temp_buf:
                            want_tight_swap = (swap_modes.get(eid) == "prune_before_download") or bool(superseded_targets)
                            total_reclaim = sum(sp.stat().st_size for _, _, sp in superseded_targets if sp.is_file())
                            if want_tight_swap and superseded_targets and (cur_free + total_reclaim >= need_wire + temp_buf):
                                freed_now = 0
                                for rid_old, s_rel, sp in superseded_targets:
                                    if not sp.is_file():
                                        continue
                                    try:
                                        sz_f = sp.stat().st_size
                                        sp.unlink()
                                        freed_now += sz_f
                                        if rid_old:
                                            state.pop(rid_old, None)
                                            replaced_old_ids.add(rid_old)
                                        with self._lock:
                                            job["removed_previous_models"].append({
                                                "id": rid_old or eid,
                                                "file": s_rel,
                                                "size_bytes": sz_f,
                                                "replaced_by": eid,
                                                "phase": "pre_download_tight_space",
                                            })
                                            self._log(
                                                job,
                                                f"[swap] tight space ({human_bytes(cur_free)} free): verified live URL/size for {eid} first, "
                                                f"then removed previous {s_rel} ({human_bytes(sz_f)}) before download",
                                            )
                                    except OSError:
                                        pass
                                if freed_now > 0:
                                    save_state(dest, state)
                                    with self._lock:
                                        self._refresh_disk_unlocked(job, dest)
                            else:
                                with self._lock:
                                    it_rec["status"] = "warning"
                                    it_rec["message"] = (
                                        f"Skipped — needs {human_bytes(need_wire)} free, only {human_bytes(cur_free)} available"
                                    )
                                    job["completed_items"] += 1
                                    self._update_totals_unlocked(job, completed_bytes_base)
                                    self._log(job, f"[skip] {eid}: insufficient free space ({human_bytes(cur_free)} free vs {human_bytes(need_wire)} needed)")
                                self._emit("transfer_progress", job)
                                continue

                    with self._lock:
                        if exp_sz:
                            it_rec["size_bytes"] = exp_sz
                            it_rec["remaining_bytes"] = max(0, exp_sz - initial_part_bytes)
                        it_rec["transferred_bytes"] = initial_part_bytes
                        job["current_item_bytes"] = initial_part_bytes
                        job["current_item_total"] = exp_sz or initial_part_bytes
                        job["current_item_remaining"] = max(0, (exp_sz or initial_part_bytes) - initial_part_bytes)
                        job["phase"] = f"downloading {eid}"
                        it_rec["status"] = "downloading"
                        it_rec["message"] = (
                            f"Resuming {ver} from {human_bytes(initial_part_bytes)}..."
                            if initial_part_bytes > 0
                            else f"Fetching {ver}..."
                        )
                        self._log(job, f"[get] {eid} ({human_bytes(exp_sz)}, {ver})")
                    self._emit("transfer_progress", job)

                    item_dl_start = time.monotonic()
                    prev_switches = 0

                    def _on_mirror(host: str, switches: int) -> None:
                        nonlocal prev_switches
                        delta = max(0, switches - prev_switches)
                        prev_switches = switches
                        with self._lock:
                            job["current_mirror"] = host
                            job["current_item_switches"] = switches
                            job["mirror_switches"] += delta
                            it_rec["mirror"] = host
                            job["slow_mirrors"] = self.mirror_tracker.snapshot()

                    def _on_dl_event(msg: str) -> None:
                        with self._lock:
                            self._log(job, f"[mirror] {eid}: {msg}")
                            job["slow_mirrors"] = self.mirror_tracker.snapshot()
                        self._emit("transfer_progress", job)

                    def _cb(done: int, total: int | None, bps: float) -> None:
                        nonlocal last_disk_refresh
                        now = time.monotonic()
                        with self._lock:
                            tot = total or exp_sz or done
                            rem_item = max(0, tot - done)
                            job["current_item_bytes"] = done
                            job["current_item_total"] = tot
                            job["current_item_remaining"] = rem_item
                            job["current_item_pct"] = round((done / max(1, tot)) * 100.0, 1)
                            it_rec["size_bytes"] = tot
                            it_rec["transferred_bytes"] = done
                            it_rec["remaining_bytes"] = rem_item
                            it_rec["speed_bps"] = bps
                            if job["current_mirror"]:
                                it_rec["message"] = f"{ver} via {job['current_mirror']} ({human_bytes(bps)}/s)"
                            wire_this = max(0, done - initial_part_bytes)
                            cur_session_wire = session_wire_base + wire_this
                            tot_elapsed = active_dl_seconds + max(0.1, now - item_dl_start)
                            job["session_downloaded_bytes"] = cur_session_wire
                            job["avg_speed_bps"] = cur_session_wire / tot_elapsed if cur_session_wire > 0 else 0.0
                            self._update_totals_unlocked(job, completed_bytes_base + done, live_bps=bps)
                            if now - last_disk_refresh >= 5.0:
                                self._refresh_disk_unlocked(job, dest)
                                last_disk_refresh = now
                        self._emit("transfer_progress", job)

                    can_defer = defer_below_bps > 0 and eid not in deferred_once and (len(pending) > 0 or len(deferred_queue) > 0)
                    try:
                        actual_sz = stream_download_resumable(
                            r["url"],
                            out_file,
                            expected_size=exp_sz,
                            on_progress=_cb,
                            cancel_evt=cancel_evt,
                            meta4_url=r.get("meta4"),
                            mirror_tracker=self.mirror_tracker,
                            min_speed_bps=min_speed_bps,
                            defer_below_bps=defer_below_bps if can_defer else 0.0,
                            on_mirror=_on_mirror,
                            on_event=_on_dl_event,
                        )
                    except InterruptedError:
                        raise
                    except DeferredSlowDownload as df:
                        deferred_once.add(eid)
                        saved_part = part_file.stat().st_size if part_file.exists() else initial_part_bytes
                        rem_after = max(0, (exp_sz or saved_part) - saved_part)
                        has_multi = bool(r.get("meta4"))
                        deferred_queue.append((has_multi, float(df.bps or 0.0), rem_after, e))
                        session_wire_base += max(0, saved_part - initial_part_bytes)
                        with self._lock:
                            it_rec["status"] = "deferred"
                            it_rec["transferred_bytes"] = saved_part
                            it_rec["remaining_bytes"] = rem_after
                            it_rec["mirror"] = df.host
                            it_rec["speed_bps"] = df.bps
                            it_rec["message"] = (
                                f"Deferred to end ({human_bytes(df.bps)}/s via {df.host} < {human_bytes(defer_below_bps)}/s)"
                            )
                            job["deferred_items"] = sum(1 for it in job["items"] if it["status"] == "deferred")
                            self._refresh_disk_unlocked(job, dest)
                            self._update_totals_unlocked(job, completed_bytes_base, live_bps=0.0)
                            self._log(
                                job,
                                f"[defer] {eid}: {human_bytes(df.bps)}/s via {df.host} (< {human_bytes(defer_below_bps)}/s) — "
                                f"kept {human_bytes(saved_part)} .part & queued for priority retry ({len(pending)} main + {len(deferred_queue)} deferred)",
                            )
                        self._emit("transfer_progress", job)
                        continue
                    except Exception as dex:
                        with self._lock:
                            it_rec["status"] = "error"
                            it_rec["message"] = str(dex)[:180]
                            job["failed_items"] += 1
                            job["completed_items"] += 1
                            self._refresh_disk_unlocked(job, dest)
                            self._update_totals_unlocked(job, completed_bytes_base, live_bps=0.0)
                            self._log(job, f"[error] {eid} download failed: {dex}")
                        self._emit("transfer_progress", job)
                        continue

                    item_elapsed = max(0.1, time.monotonic() - item_dl_start)
                    active_dl_seconds += item_elapsed
                    session_wire_base += max(0, actual_sz - initial_part_bytes)
                    completed_bytes_base += actual_sz
                    rec: dict[str, Any] = {
                        "version": ver,
                        "date": r.get("date"),
                        "file": out_file.relative_to(dest).as_posix(),
                        "url": r["url"],
                        "size_bytes": actual_sz,
                        "downloaded": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
                    }

                    if verify:
                        with self._lock:
                            job["phase"] = f"verifying {eid}"
                            it_rec["status"] = "verifying"
                            it_rec["message"] = "Checking hash..."
                        self._emit("transfer_progress", job)
                        pc = published_checksum(r)
                        if pc:
                            algo, want = pc
                            got = file_hash(out_file, algo, cancel_evt)
                            rec[algo] = got
                            if got != want:
                                rec["verify"] = "FAILED"
                                # Never keep a corrupted / mismatched file on disk or mark it verified in state
                                try:
                                    out_file.unlink(missing_ok=True)
                                    out_file.with_name(out_file.name + ".part.meta").unlink(missing_ok=True)
                                except OSError:
                                    pass
                                completed_bytes_base = max(0, completed_bytes_base - actual_sz)
                                with self._lock:
                                    it_rec["status"] = "error"
                                    it_rec["remaining_bytes"] = actual_sz
                                    it_rec["message"] = f"Checksum mismatch ({algo}: got {got[:12]} != {want[:12]}); removed corrupted file"
                                    job["failed_items"] += 1
                                    job["completed_items"] += 1
                                    job["session_downloaded_bytes"] = session_wire_base
                                    job["avg_speed_bps"] = session_wire_base / active_dl_seconds if session_wire_base > 0 else 0.0
                                    self._refresh_disk_unlocked(job, dest)
                                    self._update_totals_unlocked(job, completed_bytes_base, live_bps=0.0)
                                    self._log(job, f"[error] checksum mismatch for {eid} ({algo}: got {got[:12]} != {want[:12]}); removed corrupted file")
                                self._emit("transfer_progress", job)
                                continue
                            else:
                                rec["verify"] = "ok"
                        else:
                            rec["sha256"] = file_hash(out_file, "sha256", cancel_evt)
                            rec["verify"] = "recorded (no published checksum)"
                    else:
                        rec["verify"] = "skipped"

                    # Extract Windows/macOS/Linux runtime tools automatically
                    extracted = extract_runtime_archive(eid, out_file, dest)
                    if extracted:
                        rec["extracted_to"] = extracted.relative_to(dest).as_posix()
                        with self._lock:
                            self._log(job, f"[extract] {eid} -> {rec['extracted_to']}")

                    # Multi-shard GGUF atomic sibling fetch (e.g. -00001-of-00002.gguf + -00002-of-00002.gguf)
                    if len(split_parts) > 1 and rec.get("verify") != "FAILED":
                        shard_records: list[dict[str, Any]] = [{
                            "file": out_file.relative_to(dest).as_posix(),
                            "size_bytes": actual_sz,
                            "sha256": rec.get("sha256"),
                            "verify": rec.get("verify"),
                        }]
                        shard_failed = False
                        for sp in split_parts:
                            sp_name = Path(str(sp["path"])).name
                            if sp_name == out_file.name:
                                continue
                            sp_out = out_file.parent / sp_name
                            sp_exp = int(sp.get("size") or 0) or None
                            sp_sha = str(sp.get("sha256") or "").lower()
                            if sp_out.is_file() and (not sp_exp or sp_out.stat().st_size == sp_exp):
                                sp_sz = sp_out.stat().st_size
                                sp_ver = "existing"
                                if verify and len(sp_sha) == 64:
                                    got_sp = file_hash(sp_out, "sha256", cancel_evt)
                                    sp_ver = "ok" if got_sp == sp_sha else "FAILED"
                                if sp_ver != "FAILED":
                                    shard_records.append({
                                        "file": sp_out.relative_to(dest).as_posix(),
                                        "size_bytes": sp_sz,
                                        "sha256": sp_sha or None,
                                        "verify": sp_ver,
                                    })
                                    continue
                                sp_out.unlink(missing_ok=True)
                            with self._lock:
                                job["phase"] = f"downloading shard {sp_name}"
                                it_rec["message"] = f"Fetching sibling shard {sp_name} ({human_bytes(sp_exp)})..."
                                self._log(job, f"[shard] {eid} -> {sp_name} ({human_bytes(sp_exp)})")
                            self._emit("transfer_progress", job)
                            try:
                                sp_sz = stream_download_resumable(
                                    str(sp["url"]),
                                    sp_out,
                                    expected_size=sp_exp,
                                    cancel_evt=cancel_evt,
                                    mirror_tracker=self.mirror_tracker,
                                    min_speed_bps=min_speed_bps,
                                    on_event=_on_dl_event,
                                )
                                sp_ver = "skipped"
                                got_sp_h = None
                                if verify:
                                    if len(sp_sha) == 64:
                                        got_sp_h = file_hash(sp_out, "sha256", cancel_evt)
                                        if got_sp_h != sp_sha:
                                            sp_out.unlink(missing_ok=True)
                                            raise RuntimeError(f"Shard SHA-256 mismatch ({got_sp_h[:12]} != {sp_sha[:12]})")
                                        sp_ver = "ok"
                                    else:
                                        got_sp_h = file_hash(sp_out, "sha256", cancel_evt)
                                        sp_ver = "recorded"
                                shard_records.append({
                                    "file": sp_out.relative_to(dest).as_posix(),
                                    "size_bytes": sp_sz,
                                    "sha256": got_sp_h or (sp_sha or None),
                                    "verify": sp_ver,
                                })
                                completed_bytes_base += sp_sz
                                session_wire_base += sp_sz
                            except InterruptedError:
                                raise
                            except Exception as sp_ex:
                                shard_failed = True
                                rec["verify"] = "FAILED"
                                with self._lock:
                                    it_rec["status"] = "error"
                                    it_rec["message"] = f"Incomplete split GGUF ({sp_name} failed: {str(sp_ex)[:120]})"
                                    job["failed_items"] += 1
                                    job["completed_items"] += 1
                                    self._log(job, f"[error] {eid} sibling shard {sp_name} failed: {sp_ex}")
                                self._emit("transfer_progress", job)
                                break
                        if shard_failed:
                            continue
                        rec["split_parts"] = shard_records
                        rec["total_size_bytes"] = sum(int(x.get("size_bytes") or 0) for x in shard_records)
                        actual_sz = int(rec["total_size_bytes"])

                    # Prune old superseded snapshot, replaced AI model(s) & stale .part files after verified update
                    old_rel = have_v.get("file")
                    if prune and rec.get("verify") != "FAILED":
                        if old_rel and old_rel != rec["file"]:
                            old_p = dest / old_rel
                            if old_p.exists():
                                try:
                                    sz_old = old_p.stat().st_size
                                    old_p.unlink()
                                    with self._lock:
                                        job["removed_previous_models"].append({
                                            "id": eid, "file": old_rel, "size_bytes": sz_old,
                                            "replaced_by": eid, "phase": "post_download_atomic",
                                        })
                                        self._log(job, f"[prune] removed old snapshot {old_rel} ({human_bytes(sz_old)})")
                                except OSError:
                                    pass
                        for rep_id in replaces_ids:
                            rep_rec = state.get(rep_id, {})
                            rep_rel = rep_rec.get("file")
                            if rep_rel and rep_rel != rec["file"]:
                                rep_p = dest / rep_rel
                                if rep_p.exists():
                                    try:
                                        sz_rep = rep_p.stat().st_size
                                        rep_p.unlink()
                                        with self._lock:
                                            job["removed_previous_models"].append({
                                                "id": rep_id, "file": rep_rel, "size_bytes": sz_rep,
                                                "replaced_by": eid, "phase": "post_download_atomic",
                                            })
                                            self._log(job, f"[replace] removed previous model {rep_id} ({rep_rel}, freed {human_bytes(sz_rep)})")
                                    except OSError:
                                        pass
                                for sp in prune_entry_stale_parts(dest, dest / rep_rel, old_rel=rep_rel):
                                    with self._lock:
                                        self._log(job, f"[prune] removed stale partial {sp['path']} ({human_bytes(sp['size_bytes'])})")
                            state.pop(rep_id, None)
                            replaced_old_ids.add(rep_id)
                        for sp in prune_entry_stale_parts(dest, out_file, old_rel=old_rel):
                            with self._lock:
                                self._log(job, f"[prune] removed stale partial {sp['path']} ({human_bytes(sp['size_bytes'])})")

                    state[eid] = rec
                    save_state(dest, state)
                    if replaces_ids and (dest / MANIFEST_FILE).exists():
                        try:
                            cur_mf = json.loads((dest / MANIFEST_FILE).read_text(encoding="utf-8"))
                            sel_now = [x for x in (cur_mf.get("selected_ids") or []) if x not in replaces_ids]
                            if eid not in sel_now:
                                sel_now.append(eid)
                            cur_mf["selected_ids"] = sel_now
                            save_manifest(dest, cur_mf)
                        except Exception:
                            pass

                    with self._lock:
                        it_rec["status"] = "done" if rec["verify"] != "FAILED" else "warning"
                        it_rec["size_bytes"] = actual_sz
                        it_rec["transferred_bytes"] = actual_sz
                        it_rec["remaining_bytes"] = 0
                        it_rec["speed_bps"] = max(0, actual_sz - initial_part_bytes) / item_elapsed
                        via = f" via {it_rec['mirror']}" if it_rec.get("mirror") else ""
                        it_rec["message"] = f"{ver} ({human_bytes(actual_sz)}{via}) — {rec['verify']}"
                        job["downloaded_items"] += 1
                        job["completed_items"] += 1
                        job["session_downloaded_bytes"] = session_wire_base
                        job["avg_speed_bps"] = session_wire_base / active_dl_seconds if session_wire_base > 0 else 0.0
                        self._refresh_disk_unlocked(job, dest)
                        self._update_totals_unlocked(job, completed_bytes_base)
                        self._log(job, f"[done] {eid} verified ({rec['verify']})")
                    self._emit("transfer_progress", job)

            # Clean orphaned .part / untracked superseded dataset files before staging vault.db & library.xml
            if not dry_run and prune:
                cleaned = cleanup_orphaned_files(
                    dest,
                    dry_run=False,
                    parts_only=False,
                    keep_parts_for_incomplete=(job["failed_items"] > 0),
                )
                if cleaned["removed_count"] > 0:
                    with self._lock:
                        self._refresh_disk_unlocked(job, dest)
                        self._log(
                            job,
                            f"[clean] removed {cleaned['removed_count']} orphaned file(s) "
                            f"({cleaned['reclaimed_human']} reclaimed)",
                        )
                    self._emit("transfer_progress", job)

            # Stage portable Windows + macOS + Linux runtimes, SQLite DB & zero-install browser fallback
            if not dry_run:
                with self._lock:
                    job["phase"] = "staging Windows, macOS & Linux launchers, SQLite database & browser fallback"
                    job["overall_pct"] = 99.5
                    self._log(job, "[stage] Building vault.db, browser fallback index.html & Win/macOS/Linux launchers...")
                self._emit("transfer_progress", job)

                stage_portable_bundle(
                    dest,
                    self.root,
                    selected_ids=all_selected_ids,
                    kit=kit,
                    auto_update=auto_update,
                    build_db=True,
                    build_fallback_ui=True,
                    merge_selected_ids=merge_manifest_ids,
                    remove_selected_ids=sorted(replaced_old_ids) if replaced_old_ids else None,
                    max_allocation_gb=max_allocation_gb,
                    headroom_pct=headroom_pct,
                )
                dinfo = path_disk_info(dest)
                register_known_vault(dest, drive_serial=dinfo.get("drive_serial", ""), label=dinfo.get("drive_label", ""))
                if job["downloaded_items"] > 0:
                    try:
                        from .vector_db import maybe_auto_reindex_vectors
                        def _vlog(msg: str) -> None:
                            with self._lock:
                                self._log(job, msg)
                        maybe_auto_reindex_vectors(dest, on_log=_vlog)
                    except Exception:
                        pass

            with self._lock:
                job["status"] = "completed"
                job["phase"] = "complete"
                job["overall_pct"] = 100.0
                job["remaining_bytes"] = 0
                job["remaining_items"] = 0
                job["current_item"] = None
                job["current_mirror"] = None
                job["eta_seconds"] = 0
                job["finished_at"] = dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")
                self._refresh_disk_unlocked(job, dest)
                summary_msg = (
                    f"Transfer complete to {dest}: {job['downloaded_items']} downloaded, "
                    f"{job['skipped_items']} already current, {job['failed_items']} errors. "
                    "Windows, macOS & Linux launchers, SQLite database, and browser fallback are ready."
                )
                self._log(job, summary_msg)

            if notify and not dry_run:
                sent = send_os_notification("Offline Knowledge Vault Ready", summary_msg)
                with self._lock:
                    job["notification_sent"] = sent

            self._emit("transfer_complete", job)
        except InterruptedError:
            with self._lock:
                job["status"] = "cancelled"
                job["phase"] = "cancelled"
                job["finished_at"] = dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")
                self._log(job, "Transfer cancelled. Partial downloads (.part) will resume next time.")
            self._emit("transfer_cancelled", job)
        except Exception as ex:
            with self._lock:
                job["status"] = "failed"
                job["phase"] = "failed"
                job["error"] = str(ex)
                job["finished_at"] = dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")
                self._log(job, f"[FATAL] {ex}")
            self._emit("transfer_failed", job)
