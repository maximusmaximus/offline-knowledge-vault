"""Unit & integration tests for smart mirror retry, transfer telemetry & macOS cross-platform support."""
from __future__ import annotations

import hashlib
import os
import plistlib
import sys
import tarfile
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import okv
from okv import ai_harness, downloader, drives, server


def _start_mock_server(handler_cls):
    srv = ThreadingHTTPServer(("127.0.0.1", 0), handler_cls)
    srv.daemon_threads = True
    port = srv.server_address[1]
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    return srv, port


class MirrorRetryTests(unittest.TestCase):
    def test_fetch_metalink_mirrors_priority_and_filters_publisher(self):
        xml = """<?xml version="1.0" encoding="UTF-8"?>
        <metalink xmlns="urn:ietf:params:xml:ns:metalink">
          <publisher><name>Kiwix</name><url>https://kiwix.org</url></publisher>
          <file name="demo.zim">
            <url location="dk" priority="5">https://dk.example.org/demo.zim</url>
            <url location="us" priority="1">https://us1.example.org/demo.zim</url>
            <url location="nl" priority="3">https://nl.example.org/demo.zim</url>
            <url location="us" priority="2">https://us2.example.org/demo.zim</url>
            <url location="ftp" priority="1">ftp://ignored.example.org/demo.zim</url>
          </file>
        </metalink>""".encode("utf-8")

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass
            def do_GET(self):
                self.send_response(200)
                self.send_header("Content-Type", "application/metalink4+xml")
                self.send_header("Content-Length", str(len(xml)))
                self.end_headers()
                self.wfile.write(xml)

        srv, port = _start_mock_server(H)
        try:
            urls = downloader.fetch_metalink_mirrors(f"http://127.0.0.1:{port}/demo.zim.meta4")
            self.assertEqual(urls, [
                "https://us1.example.org/demo.zim",
                "https://us2.example.org/demo.zim",
                "https://nl.example.org/demo.zim",
                "https://dk.example.org/demo.zim",
            ])
        finally:
            srv.shutdown()
            srv.server_close()

    def test_fetch_metalink_mirrors_handles_large_over_2mb_meta4_and_regex_fallback(self):
        """Regression: 180-350+ GB Kiwix ZIM .meta4 files exceed 2 MB of piece hashes before <url> mirrors."""
        pieces = "<hash>" + ("0" * 64) + "</hash>\n"
        # ~3.0 MB of piece hashes, exceeding the old 2 MiB cap
        padding = pieces * 40_000
        xml = (
            '<?xml version="1.0" encoding="UTF-8"?>\n'
            '<metalink xmlns="urn:ietf:params:xml:ns:metalink">\n'
            '  <publisher><name>Kiwix</name><url>https://kiwix.org</url></publisher>\n'
            '  <file name="khanacademy_en_all_2023-03.zim">\n'
            '    <pieces length="1048576" type="sha-256">\n'
            + padding
            + '    </pieces>\n'
            '    <url location="nl" priority="3">https://ftp.nluug.nl/khan.zim</url>\n'
            '    <url location="us" priority="1">https://ny.mirror.driftle.ss/khan.zim</url>\n'
            '    <url location="dk" priority="2">https://mirrors.dotsrc.org/khan.zim</url>\n'
            '  </file>\n'
            '</metalink>\n'
        ).encode("utf-8")
        self.assertGreater(len(xml), 2 * 1024 * 1024)

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass
            def do_GET(self):
                self.send_response(200)
                self.send_header("Content-Type", "application/metalink4+xml")
                self.send_header("Content-Length", str(len(xml)))
                self.end_headers()
                self.wfile.write(xml)

        srv, port = _start_mock_server(H)
        try:
            urls = downloader.fetch_metalink_mirrors(f"http://127.0.0.1:{port}/khan.zim.meta4")
            self.assertEqual(urls, [
                "https://ny.mirror.driftle.ss/khan.zim",
                "https://mirrors.dotsrc.org/khan.zim",
                "https://ftp.nluug.nl/khan.zim",
            ])
        finally:
            srv.shutdown()
            srv.server_close()

        # Verify regex fallback strips <publisher> URLs even on truncated/malformed XML
        broken = (
            '<metalink><publisher><url>https://kiwix.org</url></publisher>'
            '<file><url priority="2">https://b.example/x.zim</url>'
            '<url priority="1">https://a.example/x.zim</url><unclosed'
        )
        self.assertEqual(
            downloader._extract_metalink_urls_regex(broken),
            ["https://a.example/x.zim", "https://b.example/x.zim"],
        )

    def test_fetch_metalink_mirrors_retries_transient_503(self):
        """Regression: momentary Metalink server blips must retry instead of dropping all mirrors."""
        xml = (
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<metalink xmlns="urn:ietf:params:xml:ns:metalink">'
            '<file name="wiki.zim"><url priority="1">https://m1.example/wiki.zim</url></file>'
            '</metalink>'
        ).encode("utf-8")
        hits = {"n": 0}

        class FlakyMetaHandler(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass
            def do_GET(self):
                hits["n"] += 1
                if hits["n"] < 3:
                    self.send_response(503)
                    self.end_headers()
                    return
                self.send_response(200)
                self.send_header("Content-Length", str(len(xml)))
                self.end_headers()
                self.wfile.write(xml)

        srv, port = _start_mock_server(FlakyMetaHandler)
        try:
            urls = downloader.fetch_metalink_mirrors(
                f"http://127.0.0.1:{port}/wiki.zim.meta4",
                retries=3,
                retry_delay=0.05,
            )
            self.assertEqual(urls, ["https://m1.example/wiki.zim"])
            self.assertEqual(hits["n"], 3)
        finally:
            srv.shutdown()
            srv.server_close()

    def test_progress_resets_retry_budget_across_many_truncated_streams(self):
        """Regression: huge files making multi-GB forward progress before TCP drops must not exhaust max_attempts."""
        payload = os.urandom(256 * 1024)
        want_sha = hashlib.sha256(payload).hexdigest()
        req_count = {"n": 0}

        class ChoppyHandler(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass
            def do_GET(self):
                req_count["n"] += 1
                rng = self.headers.get("Range") or ""
                start = int(rng.split("=", 1)[1].split("-", 1)[0]) if rng.startswith("bytes=") else 0
                end = min(len(payload), start + 32 * 1024)  # Drop connection after every 32 KB (8 chunks total!)
                if start > 0:
                    self.send_response(206)
                    self.send_header("Content-Range", f"bytes {start}-{len(payload)-1}/{len(payload)}")
                    self.send_header("Content-Length", str(len(payload) - start))
                else:
                    self.send_response(200)
                    self.send_header("Content-Length", str(len(payload)))
                self.send_header("Accept-Ranges", "bytes")
                self.end_headers()
                self.wfile.write(payload[start:end])
                self.wfile.flush()

        srv, port = _start_mock_server(ChoppyHandler)
        try:
            with tempfile.TemporaryDirectory() as td:
                out = Path(td) / "big.zim"
                tr = downloader.MirrorHealthTracker()
                with mock.patch("okv.downloader.time.sleep", return_value=None):
                    sz = downloader.stream_download_resumable(
                        f"http://127.0.0.1:{port}/big.zim",
                        out,
                        expected_size=len(payload),
                        retries=3,
                        max_mirror_switches=2,
                        min_speed_bps=0,
                        progress_reset_bytes=16 * 1024,
                        mirror_tracker=tr,
                    )
                self.assertEqual(sz, len(payload))
                self.assertEqual(hashlib.sha256(out.read_bytes()).hexdigest(), want_sha)
                self.assertEqual(req_count["n"], 8)
        finally:
            srv.shutdown()
            srv.server_close()

    def test_deferred_priority_sort_puts_metalink_and_faster_mirrors_before_slow_single_hosts(self):
        """Regression: 150 KB/s single-mirror crawlers must not block 6-mirror Kiwix ZIMs in the deferred pass."""
        deferred = [
            (False, 180_000.0, 9_000_000_000, {"id": "gutenberg-txt-zip"}),
            (False, 940_000.0, 12_000_000_000, {"id": "geofabrik-europe"}),
            (True, 840_000.0, 170_000_000_000, {"id": "survivorlibrary"}),
            (True, 995_000.0, 3_200_000_000, {"id": "onemorelibrary-mul"}),
            (True, 995_000.0, 200_000_000, {"id": "open-textbook-library"}),
        ]
        ordered = [e["id"] for e in downloader._sort_deferred_entries(deferred)]
        self.assertEqual(
            ordered,
            [
                "open-textbook-library",
                "onemorelibrary-mul",
                "survivorlibrary",
                "geofabrik-europe",
                "gutenberg-txt-zip",
            ],
        )

    def test_mutable_latest_url_if_range_and_size_change_restarts_cleanly(self):
        """Regression: resuming a mutable -latest URL across a daily rebuild must never splice Day 1 + Day 2 bytes."""
        day1 = b"A" * (64 * 1024)
        day2 = b"B" * (80 * 1024)
        want_day2_sha = hashlib.sha256(day2).hexdigest()
        state = {"version": 1, "honor_if_range": True, "seen_if_range": []}

        class MutableLatestHandler(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass
            def do_GET(self):
                ver = state["version"]
                data = day1 if ver == 1 else day2
                etag = f'"v{ver}"'
                rng = self.headers.get("Range") or ""
                ifr = self.headers.get("If-Range")
                if ifr:
                    state["seen_if_range"].append(ifr)
                if rng.startswith("bytes=") and (not state["honor_if_range"] or not ifr or ifr == etag):
                    start = int(rng.split("=", 1)[1].split("-", 1)[0])
                    self.send_response(206)
                    self.send_header("ETag", etag)
                    self.send_header("Content-Range", f"bytes {start}-{len(data)-1}/{len(data)}")
                    self.send_header("Content-Length", str(len(data) - start))
                    self.end_headers()
                    self.wfile.write(data[start:])
                    return
                self.send_response(200)
                self.send_header("ETag", etag)
                self.send_header("Accept-Ranges", "bytes")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                if ver == 1:
                    # Drop halfway on Day 1 so .part + .part.meta remain
                    self.wfile.write(data[:32 * 1024])
                    self.wfile.flush()
                    state["version"] = 2
                else:
                    self.wfile.write(data)

        srv, port = _start_mock_server(MutableLatestHandler)
        try:
            # Case A: Server honors RFC 9110 If-Range -> 200 OK clean restart on Day 2
            with tempfile.TemporaryDirectory() as td:
                out = Path(td) / "europe-latest.osm.pbf"
                with mock.patch("okv.downloader.time.sleep", return_value=None):
                    sz = downloader.stream_download_resumable(
                        f"http://127.0.0.1:{port}/europe-latest.osm.pbf",
                        out,
                        min_speed_bps=0,
                        mirror_tracker=downloader.MirrorHealthTracker(),
                    )
                self.assertEqual(sz, len(day2))
                self.assertEqual(hashlib.sha256(out.read_bytes()).hexdigest(), want_day2_sha)
                self.assertIn('"v1"', state["seen_if_range"])
                self.assertFalse(out.with_name(out.name + ".part.meta").exists())

            # Case B: Server ignores If-Range and sends 206 with Day 2's different Content-Range total -> discard stale .part & restart cleanly
            state["version"] = 1
            state["honor_if_range"] = False
            with tempfile.TemporaryDirectory() as td:
                out = Path(td) / "europe-latest.osm.pbf"
                with mock.patch("okv.downloader.time.sleep", return_value=None):
                    sz = downloader.stream_download_resumable(
                        f"http://127.0.0.1:{port}/europe-latest.osm.pbf",
                        out,
                        min_speed_bps=0,
                        mirror_tracker=downloader.MirrorHealthTracker(),
                    )
                self.assertEqual(sz, len(day2))
                self.assertEqual(hashlib.sha256(out.read_bytes()).hexdigest(), want_day2_sha)
        finally:
            srv.shutdown()
            srv.server_close()

    def test_verify_failed_state_flagged_for_repair_in_drive_sync(self):
        """Regression: any item recorded with verify=FAILED must be flagged for re-download, never skipped as up-to-date."""
        with tempfile.TemporaryDirectory() as td:
            vp = Path(td)
            (vp / "maps").mkdir()
            bad = vp / "maps" / "europe-latest.osm.pbf"
            bad.write_bytes(b"corrupted")
            (vp / okv.STATE_FILE).write_text(
                '{"geofabrik-europe": {"version": "2026-12-15T21:21:14Z", "file": "maps/europe-latest.osm.pbf", "verify": "FAILED"}}',
                encoding="utf-8",
            )
            drives.save_manifest(vp, {"kit": 8000, "selected_ids": ["geofabrik-europe"]})
            entries = [{
                "id": "geofabrik-europe",
                "name": "Geofabrik Europe",
                "category": "maps",
                "url": "https://download.geofabrik.de/europe-latest.osm.pbf",
                "check": {"type": "geofabrik", "region": "europe"},
                "size_gb": 1.0,
                "tiers": [8000],
            }]
            rows = [{"id": "geofabrik-europe", "latest": "2026-12-15T21:21:14Z", "size": 1000000}]
            upd = drives.compute_vault_updates(vp, entries, rows)
            self.assertEqual(len(upd["missing"]), 1)
            self.assertEqual(upd["missing"][0]["reason"], "checksum_failed")
            plan = drives.plan_drive_sync(
                vp, entries, rows,
                override_free_bytes=50 * 1000**3,
                override_total_bytes=100 * 1000**3,
                override_filesystem="EXFAT",
            )
            self.assertEqual(len(plan["repairs"]), 1)
            self.assertEqual(plan["repairs"][0]["id"], "geofabrik-europe")
            self.assertEqual(plan["repairs"][0]["reason"], "checksum_failed")

    def test_mirror_health_tracker_ranking_and_recovery(self):
        tr = downloader.MirrorHealthTracker(slow_cooldown=600, fail_cooldown=300)
        u_a = "https://slow1.example.com/file.zim"
        u_b = "https://slow2.example.com/file.zim"
        u_c = "https://fast.example.com/file.zim"
        u_d = "https://dead.example.com/file.zim"
        tr.mark_slow("slow1.example.com", 200_000)
        tr.mark_slow("slow2.example.com", 900_000)
        tr.mark_failed("dead.example.com", "HTTP 503")
        ranked = tr.rank_urls([u_a, u_d, u_b, u_c])
        self.assertEqual(ranked, [u_c, u_b, u_a, u_d])
        self.assertTrue(tr.is_penalized("slow1.example.com"))
        snap = tr.snapshot()
        self.assertEqual(len(snap), 3)
        tr.mark_healthy("slow1.example.com", 25_000_000)
        self.assertFalse(tr.is_penalized("slow1.example.com"))

    def test_stream_download_fails_over_from_slow_mirror_with_range_resume(self):
        payload = os.urandom(256 * 1024)
        want_sha = hashlib.sha256(payload).hexdigest()
        fast_ranges: list[str] = []

        class SlowHandler(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass
            def do_GET(self):
                self.send_response(200)
                self.send_header("Content-Length", str(len(payload)))
                self.send_header("Accept-Ranges", "bytes")
                self.end_headers()
                pos = 0
                try:
                    while pos < len(payload):
                        chunk = payload[pos : pos + 8192]
                        self.wfile.write(chunk)
                        self.wfile.flush()
                        pos += len(chunk)
                        time.sleep(0.08)  # ~100 KB/s
                except OSError:
                    pass

        class FastHandler(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass
            def do_GET(self):
                rng = self.headers.get("Range") or ""
                fast_ranges.append(rng)
                start = 0
                if rng.startswith("bytes="):
                    start = int(rng.split("=", 1)[1].split("-", 1)[0])
                    body = payload[start:]
                    self.send_response(206)
                    self.send_header("Content-Range", f"bytes {start}-{len(payload)-1}/{len(payload)}")
                    self.send_header("Content-Length", str(len(body)))
                else:
                    body = payload
                    self.send_response(200)
                    self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        slow_srv, slow_port = _start_mock_server(SlowHandler)
        fast_srv, fast_port = _start_mock_server(FastHandler)
        try:
            with tempfile.TemporaryDirectory() as td:
                out = Path(td) / "sample.bin"
                tracker = downloader.MirrorHealthTracker(slow_cooldown=300)
                events: list[str] = []
                mirrors_seen: list[tuple[str, int]] = []
                sz = downloader.stream_download_resumable(
                    f"http://127.0.0.1:{slow_port}/sample.bin",
                    out,
                    expected_size=len(payload),
                    mirror_urls=[
                        f"http://127.0.0.1:{slow_port}/sample.bin",
                        f"http://127.0.0.1:{fast_port}/sample.bin",
                    ],
                    mirror_tracker=tracker,
                    min_speed_bps=500_000.0,
                    slow_grace_seconds=0.35,
                    speed_window_seconds=0.5,
                    min_switch_remaining_bytes=16 * 1024,
                    on_mirror=lambda h, s: mirrors_seen.append((h, s)),
                    on_event=events.append,
                )
                self.assertEqual(sz, len(payload))
                self.assertEqual(hashlib.sha256(out.read_bytes()).hexdigest(), want_sha)
                self.assertTrue(any(r.startswith("bytes=") and r != "bytes=0-" for r in fast_ranges), f"Expected non-zero Range resume, got {fast_ranges}")
                self.assertTrue(tracker.is_penalized(f"127.0.0.1:{slow_port}"))
                self.assertTrue(any(s >= 1 for _, s in mirrors_seen))
        finally:
            slow_srv.shutdown(); slow_srv.server_close()
            fast_srv.shutdown(); fast_srv.server_close()

    def test_preserves_large_part_when_mirror_ignores_range(self):
        payload = b"ABCD" * 32768  # 128 KiB
        prefix_len = 64 * 1024

        class NoRangeHandler(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass
            def do_GET(self):
                self.send_response(200)
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                try:
                    self.wfile.write(payload)
                except OSError:
                    pass

        seen_ranges: list[str] = []

        class RangeHandler(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass
            def do_GET(self):
                rng = self.headers.get("Range") or ""
                seen_ranges.append(rng)
                body = payload[prefix_len:]
                self.send_response(206)
                self.send_header("Content-Range", f"bytes {prefix_len}-{len(payload)-1}/{len(payload)}")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        nr_srv, nr_port = _start_mock_server(NoRangeHandler)
        r_srv, r_port = _start_mock_server(RangeHandler)
        try:
            with tempfile.TemporaryDirectory() as td, mock.patch.object(downloader, "PRESERVE_PART_MIN_BYTES", 16 * 1024):
                out = Path(td) / "big.bin"
                out.with_name("big.bin.part").write_bytes(payload[:prefix_len])
                tracker = downloader.MirrorHealthTracker()
                sz = downloader.stream_download_resumable(
                    f"http://127.0.0.1:{nr_port}/big.bin",
                    out,
                    expected_size=len(payload),
                    mirror_urls=[
                        f"http://127.0.0.1:{nr_port}/big.bin",
                        f"http://127.0.0.1:{r_port}/big.bin",
                    ],
                    mirror_tracker=tracker,
                    min_speed_bps=0,
                )
                self.assertEqual(sz, len(payload))
                self.assertEqual(out.read_bytes(), payload)
                self.assertTrue(any(r.startswith(f"bytes={prefix_len}-") for r in seen_ranges), seen_ranges)
        finally:
            nr_srv.shutdown(); nr_srv.server_close()
            r_srv.shutdown(); r_srv.server_close()

    def test_truncated_eof_resumes_to_completion(self):
        payload = os.urandom(100_000)
        calls = {"n": 0}

        class FlakyHandler(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass
            def do_GET(self):
                calls["n"] += 1
                rng = self.headers.get("Range") or ""
                if calls["n"] == 1:
                    self.send_response(200)
                    self.send_header("Content-Length", str(len(payload)))
                    self.end_headers()
                    self.wfile.write(payload[:40_000])
                else:
                    start = int(rng.split("=")[1].split("-")[0])
                    body = payload[start:]
                    self.send_response(206)
                    self.send_header("Content-Range", f"bytes {start}-{len(payload)-1}/{len(payload)}")
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)

        srv, port = _start_mock_server(FlakyHandler)
        try:
            with tempfile.TemporaryDirectory() as td:
                out = Path(td) / "trunc.bin"
                sz = downloader.stream_download_resumable(
                    f"http://127.0.0.1:{port}/trunc.bin",
                    out,
                    expected_size=len(payload),
                    mirror_tracker=downloader.MirrorHealthTracker(),
                    min_speed_bps=0,
                )
                self.assertEqual(sz, len(payload))
                self.assertEqual(out.read_bytes(), payload)
                self.assertGreaterEqual(calls["n"], 2)
        finally:
            srv.shutdown(); srv.server_close()

    def test_fast_mirror_remembered_and_prioritized(self):
        tr = downloader.MirrorHealthTracker()
        u_untested = "https://untested.example.com/a.zim"
        u_fast = "https://fast.example.com/a.zim"
        u_faster = "https://faster.example.com/a.zim"
        tr.mark_healthy("fast.example.com", 25_000_000)
        tr.mark_healthy("faster.example.com", 65_000_000)
        self.assertEqual(tr.rank_urls([u_untested, u_fast, u_faster]), [u_faster, u_fast, u_untested])
        tr.mark_slow("faster.example.com", 400_000)
        self.assertEqual(tr.rank_urls([u_untested, u_fast, u_faster]), [u_fast, u_untested, u_faster])

    def test_defer_slow_single_mirror_raises_and_keeps_part(self):
        payload = os.urandom(256 * 1024)

        class CrawlHandler(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass
            def do_GET(self):
                self.send_response(200)
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                pos = 0
                try:
                    while pos < len(payload):
                        self.wfile.write(payload[pos : pos + 4096])
                        self.wfile.flush()
                        pos += 4096
                        time.sleep(0.08)  # ~50 KB/s
                except OSError:
                    pass

        srv, port = _start_mock_server(CrawlHandler)
        try:
            with tempfile.TemporaryDirectory() as td:
                out = Path(td) / "crawl.bin"
                with self.assertRaises(downloader.DeferredSlowDownload) as ctx:
                    downloader.stream_download_resumable(
                        f"http://127.0.0.1:{port}/crawl.bin",
                        out,
                        expected_size=len(payload),
                        mirror_tracker=downloader.MirrorHealthTracker(),
                        min_speed_bps=10_000_000.0,
                        defer_below_bps=500_000.0,
                        slow_grace_seconds=0.3,
                        speed_window_seconds=0.4,
                        min_switch_remaining_bytes=16 * 1024,
                    )
                self.assertIn(str(port), ctx.exception.host)
                part = out.with_name("crawl.bin.part")
                self.assertTrue(part.exists() and part.stat().st_size > 0)
                self.assertFalse(out.exists())
        finally:
            srv.shutdown(); srv.server_close()

    def test_redirected_non_range_single_host_completes_cleanly(self):
        """Regression for github.com -> codeload.github.com dynamic ZIPs with no Range/Content-Length."""
        payload = os.urandom(128 * 1024)

        class DynamicZipHost(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass
            def do_GET(self):
                # Always return 200 OK without Content-Length (ignores Range like codeload.github.com)
                self.send_response(200)
                self.send_header("Content-Type", "application/zip")
                self.end_headers()
                pos = 0
                try:
                    while pos < len(payload):
                        self.wfile.write(payload[pos : pos + 8192])
                        self.wfile.flush()
                        pos += 8192
                        time.sleep(0.01)
                except OSError:
                    pass

        srv_dst, port_dst = _start_mock_server(DynamicZipHost)

        class Redirector(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass
            def do_GET(self):
                self.send_response(302)
                self.send_header("Location", f"http://localhost:{port_dst}/repo-main.zip")
                self.end_headers()

        srv_src, port_src = _start_mock_server(Redirector)
        try:
            with tempfile.TemporaryDirectory() as td:
                out = Path(td) / "repo-main.zip"
                # Seed an existing large .part file (> PRESERVE_PART_MIN_BYTES overridden to 16 KB)
                part = out.with_name("repo-main.zip.part")
                part.write_bytes(b"Z" * 32_768)
                orig_min = downloader.PRESERVE_PART_MIN_BYTES
                downloader.PRESERVE_PART_MIN_BYTES = 16_384
                try:
                    sz = downloader.stream_download_resumable(
                        f"http://127.0.0.1:{port_src}/archive/refs/heads/main.zip",
                        out,
                        expected_size=len(payload) * 2,  # Larger rough catalog estimate than real chunked ZIP body
                        mirror_tracker=downloader.MirrorHealthTracker(),
                        min_speed_bps=10_000_000.0,
                        defer_below_bps=0.0,
                        slow_grace_seconds=0.05,
                        speed_window_seconds=0.1,
                        min_switch_remaining_bytes=16 * 1024,
                    )
                finally:
                    downloader.PRESERVE_PART_MIN_BYTES = orig_min
                self.assertEqual(sz, len(payload))
                self.assertEqual(out.read_bytes(), payload)
        finally:
            srv_src.shutdown(); srv_src.server_close()
            srv_dst.shutdown(); srv_dst.server_close()

    def test_safe_download_filename_and_redirect_file_name(self):
        """Regression for query-string redirectors (e.g. download.mozilla.org/?product=...) returning empty URL path."""
        from okv import catalog

        class FinalExe(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass
            def do_GET(self):
                self.send_response(206)
                self.send_header("Content-Range", "bytes 0-0/1024")
                self.send_header("Content-Length", "1")
                self.end_headers()
                self.wfile.write(b"M")

        srv_dst, port_dst = _start_mock_server(FinalExe)

        class MozillaLikeRedirect(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass
            def do_GET(self):
                self.send_response(302)
                self.send_header("Location", f"http://127.0.0.1:{port_dst}/releases/Firefox%20Setup%20140.0esr.exe")
                self.end_headers()

        srv_src, port_src = _start_mock_server(MozillaLikeRedirect)
        try:
            r = catalog.r_http({"url": f"http://127.0.0.1:{port_src}/?product=firefox-esr-latest-ssl&os=win64"})
            self.assertEqual(r.get("file_name"), "Firefox Setup 140.0esr.exe")
            self.assertEqual(
                downloader.safe_download_filename({"id": "firefox-esr-windows", "format": "EXE"}, r),
                "Firefox Setup 140.0esr.exe",
            )
            # Even when file_name is absent on a query-only URL, never return empty string (category directory collision)
            fallback = downloader.safe_download_filename(
                {"id": "thunderbird-windows", "format": "EXE installer"},
                {"url": "https://download.mozilla.org/?product=thunderbird-latest-ssl&os=win64"},
            )
            self.assertEqual(fallback, "thunderbird-windows.exe")
        finally:
            srv_src.shutdown(); srv_src.server_close()
            srv_dst.shutdown(); srv_dst.server_close()

    def test_redirector_exhaustion_picks_fastest_direct_mirror(self):
        """Regression: GeoIP redirector -> slow mirror must retire & pick the fastest evaluated direct mirror."""
        payload = os.urandom(384 * 1024)
        hits = {"med": 0, "crawl": 0, "redir": 0}

        def _make_handler(key: str, delay_per_8k: float):
            class H(BaseHTTPRequestHandler):
                def log_message(self, *a):
                    pass
                def do_GET(self):
                    hits[key] += 1
                    rng = self.headers.get("Range") or ""
                    start = 0
                    if rng.startswith("bytes="):
                        start = int(rng.split("=")[1].split("-")[0])
                        body = payload[start:]
                        self.send_response(206)
                        self.send_header("Content-Range", f"bytes {start}-{len(payload)-1}/{len(payload)}")
                    else:
                        body = payload
                        self.send_response(200)
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    pos = 0
                    try:
                        while pos < len(body):
                            self.wfile.write(body[pos : pos + 8192])
                            self.wfile.flush()
                            pos += 8192
                            time.sleep(delay_per_8k)
                    except OSError:
                        pass
            return H

        # Medium mirror (~400 KB/s, below 2 MB/s threshold) vs Crawl mirror (~40 KB/s)
        srv_med, port_med = _start_mock_server(_make_handler("med", 0.018))
        srv_crawl, port_crawl = _start_mock_server(_make_handler("crawl", 0.18))

        class BadGeoRedirect(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass
            def do_GET(self):
                hits["redir"] += 1
                self.send_response(302)
                self.send_header("Location", f"http://127.0.0.1:{port_crawl}/file.zim")
                self.end_headers()

        srv_redir, port_redir = _start_mock_server(BadGeoRedirect)
        try:
            with tempfile.TemporaryDirectory() as td:
                out = Path(td) / "file.zim"
                events: list[str] = []
                sz = downloader.stream_download_resumable(
                    f"http://localhost:{port_redir}/file.zim",
                    out,
                    expected_size=len(payload),
                    mirror_urls=[
                        f"http://127.0.0.1:{port_crawl}/file.zim",
                        f"http://127.0.0.1:{port_med}/file.zim",
                    ],
                    mirror_tracker=downloader.MirrorHealthTracker(),
                    min_speed_bps=2_000_000.0,
                    defer_below_bps=0.0,
                    slow_grace_seconds=0.25,
                    speed_window_seconds=0.35,
                    min_switch_remaining_bytes=16 * 1024,
                    on_event=events.append,
                )
                self.assertEqual(sz, len(payload))
                self.assertEqual(out.read_bytes(), payload)
                # Must finish on the faster direct mirror (`med`) and NEVER get stuck looping on `redir`/`crawl`!
                self.assertLessEqual(hits["redir"], 2, f"Redirector hit too many times: {hits}")
                self.assertGreaterEqual(hits["med"], 2, f"Expected fallback to fastest direct mirror `med`: {hits}, events={events}")
                self.assertTrue(
                    any(f"127.0.0.1:{port_med}" in ev and "continuing on fastest" in ev for ev in events),
                    f"Expected fastest direct mirror selection log, got: {events}",
                )
        finally:
            srv_med.shutdown(); srv_med.server_close()
            srv_crawl.shutdown(); srv_crawl.server_close()
            srv_redir.shutdown(); srv_redir.server_close()

    def test_prune_entry_stale_parts_and_cleanup_orphaned_files(self):
        with tempfile.TemporaryDirectory() as td:
            vault = Path(td)
            (vault / "maps").mkdir()
            (vault / "ai" / "skills" / "demo").mkdir(parents=True)
            (vault / "medical").mkdir()

            # Tracked finalized files
            kept_map = vault / "maps" / "us-261210.osm.pbf"
            kept_map.write_bytes(b"X" * 1024)
            kept_med = vault / "medical" / "wikimed_en_2025-11.zim"
            kept_med.write_bytes(b"M" * 2048)

            # Superseded .part siblings + untracked stale .zim + protected AI launcher + root bundle files
            p1 = vault / "maps" / "us-261208.osm.pbf.part"
            p2 = vault / "maps" / "us-261209.osm.pbf.part"
            p1.write_bytes(b"1" * 512)
            p2.write_bytes(b"2" * 4096)
            stale_zim = vault / "medical" / "wikimed_en_2024-01.zim"
            stale_zim.write_bytes(b"S" * 1500)
            launcher = vault / "ai" / "run-ai-macos.command"
            launcher.write_text("#!/usr/bin/env bash\n", encoding="utf-8")
            skill_md = vault / "ai" / "skills" / "demo" / "SKILL.md"
            skill_md.write_text("# skill\n", encoding="utf-8")
            root_db = vault / "vault.db"
            root_db.write_bytes(b"SQLITE")

            import json
            (vault / ".okv-state.json").write_text(json.dumps({
                "geofabrik-us": {"file": "maps/us-261210.osm.pbf", "version": "261210"},
                "wikimed-mdwiki": {"file": "medical/wikimed_en_2025-11.zim", "version": "2025-11"},
            }), encoding="utf-8")
            (vault / ".okv-manifest.json").write_text(json.dumps({
                "selected_ids": ["geofabrik-us"],
            }), encoding="utf-8")

            # 1. Per-entry stale part pruning removes dated .part siblings immediately
            pruned = downloader.prune_entry_stale_parts(vault, kept_map)
            self.assertEqual({x["path"] for x in pruned}, {"maps/us-261208.osm.pbf.part", "maps/us-261209.osm.pbf.part"})
            self.assertFalse(p1.exists())
            self.assertFalse(p2.exists())

            # 2. Re-create one stale .part + one active .part; verify dry-run & active protection & protected files
            p2.write_bytes(b"2" * 4096)
            active_part = vault / "maps" / "planet-latest.osm.pbf.part"
            active_part.write_bytes(b"A" * 256)
            dry = downloader.cleanup_orphaned_files(vault, dry_run=True, active_part_paths=[active_part])
            self.assertEqual({x["path"] for x in dry["removed"]}, {"maps/us-261209.osm.pbf.part", "medical/wikimed_en_2024-01.zim"})
            self.assertEqual([x["path"] for x in dry["kept_parts"]], ["maps/planet-latest.osm.pbf.part"])
            self.assertTrue(p2.exists() and stale_zim.exists())

            real = downloader.cleanup_orphaned_files(vault, dry_run=False, active_part_paths=[active_part])
            self.assertEqual(real["removed_count"], 2)
            self.assertEqual(real["reclaimed_bytes"], 4096 + 1500)
            self.assertFalse(p2.exists())
            self.assertFalse(stale_zim.exists())
            self.assertTrue(active_part.exists())
            self.assertTrue(kept_map.exists() and kept_med.exists() and launcher.exists() and skill_md.exists() and root_db.exists())

            # 3. prune_unselected removes deselected manifest entry & updates .okv-state.json
            desel = downloader.cleanup_orphaned_files(vault, dry_run=False, prune_unselected=True, active_part_paths=[active_part])
            self.assertIn("wikimed-mdwiki", desel["removed_state_ids"])
            self.assertFalse(kept_med.exists())
            new_state = json.loads((vault / ".okv-state.json").read_text(encoding="utf-8"))
            self.assertNotIn("wikimed-mdwiki", new_state)
            self.assertIn("geofabrik-us", new_state)


class MacOSSupportTests(unittest.TestCase):
    def test_config_dir_darwin(self):
        with tempfile.TemporaryDirectory() as td:
            fake_home = Path(td)
            env = {k: v for k, v in os.environ.items() if k != "OKV_CONFIG_DIR"}
            with mock.patch.dict(os.environ, env, clear=True), \
                 mock.patch.object(sys, "platform", "darwin"), \
                 mock.patch.object(Path, "home", return_value=fake_home):
                cfg = okv.config_dir()
                self.assertEqual(cfg, fake_home / "Library" / "Application Support" / "OfflineKnowledgeVault")
                self.assertTrue(cfg.is_dir())

    def test_darwin_list_drives_parses_external_and_ntfs(self):
        with tempfile.TemporaryDirectory() as td:
            vols = Path(td)
            ext_exfat = vols / "VaultSSD"
            ext_ntfs = vols / "WinDrive"
            ext_exfat.mkdir()
            ext_ntfs.mkdir()

            def fake_info(mp: str):
                if mp.endswith("VaultSSD"):
                    return {
                        "VolumeName": "VaultSSD",
                        "FilesystemType": "exfat",
                        "Internal": False,
                        "BusProtocol": "USB",
                        "VolumeUUID": "UUID-EXFAT-1",
                    }
                if mp.endswith("WinDrive"):
                    return {
                        "VolumeName": "WinDrive",
                        "FilesystemType": "ntfs",
                        "Internal": False,
                        "BusProtocol": "Thunderbolt",
                        "VolumeUUID": "UUID-NTFS-2",
                    }
                return {
                    "VolumeName": "Macintosh HD",
                    "FilesystemType": "apfs",
                    "Internal": True,
                    "VolumeUUID": "UUID-ROOT",
                }

            fake_usage = os.statvfs if hasattr(os, "statvfs") else None
            _ = fake_usage
            with mock.patch.object(drives, "_darwin_diskutil_info", side_effect=fake_info):
                found = drives._darwin_list_drives(volumes_root=vols)
            by_label = {d["label"]: d for d in found}
            self.assertIn("VaultSSD", by_label)
            self.assertTrue(by_label["VaultSSD"]["removable"])
            self.assertEqual(by_label["VaultSSD"]["filesystem"], "EXFAT")
            self.assertFalse(by_label["VaultSSD"]["ntfs_readonly_warning"])
            self.assertTrue(by_label["WinDrive"]["ntfs_readonly_warning"])

    def test_generate_autostart_darwin_plist(self):
        with tempfile.TemporaryDirectory() as td:
            fake_home = Path(td)
            with mock.patch.object(sys, "platform", "darwin"), \
                 mock.patch.object(Path, "home", return_value=fake_home):
                info = drives.generate_autostart_files("/usr/local/bin/okv", root_dir=ROOT)
            self.assertEqual(info["platform"], "macos")
            self.assertTrue(info["target_path"].endswith("io.offlineknowledgevault.autosync.plist"))
            parsed = plistlib.loads(info["content"].encode("utf-8"))
            self.assertEqual(parsed["Label"], "io.offlineknowledgevault.autosync")
            self.assertTrue(parsed["RunAtLoad"])
            self.assertIn("watch", parsed["ProgramArguments"])

    def test_detect_and_open_browser_darwin(self):
        with mock.patch.object(sys, "platform", "darwin"), \
             mock.patch.object(os.path, "exists", side_effect=lambda p: p in ("/Applications/Safari.app", "/Applications/Google Chrome.app")), \
             mock.patch.object(server.subprocess, "Popen") as popen_mock:
            browsers = server.detect_browsers()
            ids = [b["id"] for b in browsers]
            self.assertIn("safari", ids)
            self.assertIn("chrome", ids)
            ok_open = server.open_in_browser("http://127.0.0.1:8765/", "safari")
            self.assertTrue(ok_open)
            popen_mock.assert_called_once()
            self.assertEqual(popen_mock.call_args[0][0][:2], ["open", "-a"])

    def test_extract_macos_runtime_and_find_llama_arm64(self):
        with tempfile.TemporaryDirectory() as td:
            vault = Path(td)
            arch_path = vault / "llama-b13098-bin-macos-arm64.tar.gz"
            dummy = vault / "llama-server"
            dummy.write_text("#!/bin/sh\necho ok\n", encoding="utf-8")
            with tarfile.open(arch_path, "w:gz") as tf:
                tf.add(dummy, arcname="build/bin/llama-server")
            out_dir = downloader.extract_runtime_archive("llama-cpp-macos-arm64", arch_path, vault)
            self.assertIsNotNone(out_dir)
            self.assertTrue((vault / "runtime" / "macos" / "llama.cpp-arm64" / "build" / "bin" / "llama-server").is_file())

            harness = ai_harness.AIHarness(ROOT, vault)
            with mock.patch.object(sys, "platform", "darwin"), \
                 mock.patch.object(ai_harness.platform, "machine", return_value="arm64"):
                found = harness.find_llama_server(auto_extract=False)
            self.assertIsNotNone(found)
            self.assertIn("llama.cpp-arm64", str(found))

    def test_stage_portable_bundle_writes_macos_command_lf(self):
        with tempfile.TemporaryDirectory() as td:
            dest = Path(td) / "vault"
            res = downloader.stage_portable_bundle(
                dest,
                ROOT,
                selected_ids=["zimgit-water"],
                kit=2,
                build_db=False,
                build_fallback_ui=False,
            )
            self.assertIn("OKV-START-MACOS.command", res["staged"])
            self.assertIn("ai/run-ai-macos.command", res["staged"])
            for rel in ("OKV-START-MACOS.command", "okv-start-linux.sh", "ai/run-ai-macos.command", "ai/run-ai-linux.sh"):
                raw = (dest / rel).read_bytes()
                self.assertNotIn(b"\r\n", raw, f"{rel} must use LF line endings for macOS/Linux")
                self.assertTrue(raw.startswith(b"#!/usr/bin/env bash\n"))


if __name__ == "__main__":
    unittest.main()
