"""Unit & E2E tests for the native Offline Knowledge Vault Android Companion APK project,
Android USB-C vault inspection, Termux launcher staging, ADB sideloading & catalog entries.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import threading
import unittest
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from okv.android_tools import (
    find_okv_android_apk,
    generate_termux_launcher_script,
    inspect_android_vault,
    install_apks_via_adb,
)
from okv.catalog import load_catalog, validate_catalog
from okv.downloader import stage_portable_bundle
from okv.onboarding import inspect_dependencies, install_selected_dependencies
from okv.server import create_server


class TestAndroidApkAndTooling(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        self._prev_cfg = os.environ.get("OKV_CONFIG_DIR")
        os.environ["OKV_CONFIG_DIR"] = str(self.tmp / "cfg")

    def tearDown(self) -> None:
        if self._prev_cfg is None:
            os.environ.pop("OKV_CONFIG_DIR", None)
        else:
            os.environ["OKV_CONFIG_DIR"] = self._prev_cfg
        self._tmp.cleanup()

    def test_android_project_manifest_resources_and_java_sources(self) -> None:
        and_dir = ROOT / "android"
        manifest = and_dir / "AndroidManifest.xml"
        self.assertTrue(manifest.exists())
        tree = ET.parse(manifest)
        root_el = tree.getroot()
        self.assertEqual(root_el.attrib.get("package"), "io.offlineknowledgevault.app")
        m_txt = manifest.read_text(encoding="utf-8")
        for req in (
            "MANAGE_EXTERNAL_STORAGE",
            "REQUEST_INSTALL_PACKAGES",
            "USB_DEVICE_ATTACHED",
            "VaultFileProvider",
            "io.offlineknowledgevault.app.fileprovider",
        ):
            self.assertIn(req, m_txt)

        # Verify resources & fallback web UI
        for rel in (
            "res/values/strings.xml",
            "res/values/styles.xml",
            "res/xml/usb_device_filter.xml",
            "res/drawable/ic_launcher.xml",
            "assets/web/index.html",
            "build_apk.py",
            "README.md",
        ):
            p = and_dir / rel
            self.assertTrue(p.exists() and p.stat().st_size > 0, f"Missing Android asset: {rel}")
            if p.suffix == ".xml":
                ET.parse(p)  # Must be well-formed XML

        # Verify all 6 Java classes exist cleanly
        java_pkg = and_dir / "src" / "io" / "offlineknowledgevault" / "app"
        for cls in (
            "MainActivity.java",
            "VaultDetector.java",
            "VaultDbBridge.java",
            "VaultHttpServer.java",
            "CompanionApps.java",
            "VaultFileProvider.java",
        ):
            jf = java_pkg / cls
            self.assertTrue(jf.exists(), f"Missing Java source: {cls}")
            txt = jf.read_text(encoding="utf-8")
            self.assertIn("package io.offlineknowledgevault.app;", txt)

        # Verify build_apk.py imports cleanly
        sys.path.insert(0, str(and_dir))
        try:
            import build_apk  # type: ignore[import-not-found]
            self.assertTrue(callable(build_apk.build_apk))
        finally:
            sys.path.remove(str(and_dir))

    def test_android_tools_inventory_phone_ggufs_and_termux_launcher(self) -> None:
        vp = self.tmp / "android_vault"
        vp.mkdir()
        (vp / "OKV-ANDROID.apk").write_bytes(b"PK\x03\x04" + b"0" * 2048)
        (vp / "software" / "apps").mkdir(parents=True)
        (vp / "software" / "org.kiwix.kiwixmobile.standalone-4.0.1.apk").write_bytes(b"PK\x03\x04kiwix")
        (vp / "software" / "apps" / "app-prod-release.apk").write_bytes(b"PK\x03\x04pocketpal")
        (vp / "software" / "apps" / "maid-android-arm64-v8a.apk").write_bytes(b"PK\x03\x04maid")
        (vp / "software" / "apps" / "termux-app.apk").write_bytes(b"PK\x03\x04termux")
        (vp / "ai").mkdir()
        (vp / "ai" / "gemma-3-270m-it-Q4_K_M.gguf").write_bytes(b"GGUF" * 100)
        (vp / "ai" / "mmproj-model-f16.gguf").write_bytes(b"GGUF" * 100)

        tsh = generate_termux_launcher_script()
        self.assertNotIn("\r\n", tsh)
        self.assertIn("termux-setup-storage", tsh)
        self.assertIn("import yaml", tsh)
        self.assertIn("--onboarding", tsh)
        (vp / "okv-start-android-termux.sh").write_text(tsh, encoding="utf-8")

        st = inspect_android_vault(vp, ROOT)
        self.assertTrue(st["ok"])
        self.assertTrue(st["okv_android_apk_present"])
        self.assertTrue(st["termux_launcher_present"])
        self.assertEqual(st["companion_ready_count"], 5)
        cmap = {c["id"]: c for c in st["companions"]}
        self.assertTrue(cmap["okv-android-apk"]["bundled"])
        self.assertTrue(cmap["kiwix-android-apk"]["bundled"])
        self.assertTrue(cmap["pocketpal-ai-apk"]["bundled"])
        self.assertTrue(cmap["maid-ai-apk"]["bundled"])
        self.assertTrue(cmap["sw-termux-android"]["bundled"])
        gguf_names = [g["filename"] for g in st["phone_friendly_ggufs"]]
        self.assertIn("gemma-3-270m-it-Q4_K_M.gguf", gguf_names)
        self.assertNotIn("mmproj-model-f16.gguf", gguf_names)

    def test_stage_portable_bundle_stages_android_apk_and_termux_launcher(self) -> None:
        vp = self.tmp / "staged_android_vault"
        (vp / "runtime" / "android").mkdir(parents=True)
        (vp / "runtime" / "android" / "okv-android-universal.apk").write_bytes(b"PK\x03\x04" + b"A" * 4096)

        res = stage_portable_bundle(vp, ROOT, build_db=False, build_fallback_ui=False)
        self.assertIn("okv-start-android-termux.sh", res["staged"])
        self.assertIn("OKV-ANDROID.apk", res["staged"])
        self.assertTrue((vp / "OKV-ANDROID.apk").exists())
        sh_raw = (vp / "okv-start-android-termux.sh").read_bytes()
        self.assertNotIn(b"\r\n", sh_raw, "Android Termux script must use LF line endings")
        self.assertEqual(find_okv_android_apk(vp, ROOT), (vp / "OKV-ANDROID.apk"))

    def test_onboarding_checks_and_installs_android_companion(self) -> None:
        vp = self.tmp / "onb_android_vault"
        (vp / "runtime" / "android").mkdir(parents=True)
        (vp / "runtime" / "android" / "okv-android-universal.apk").write_bytes(b"PK\x03\x04" + b"B" * 4096)

        insp1 = inspect_dependencies(ROOT, vp)
        d1 = {d["id"]: d for d in insp1["dependencies"]}
        self.assertIn("android_companion", d1)
        self.assertEqual(d1["android_companion"]["status"], "warning")

        inst = install_selected_dependencies(ROOT, vp, ["android_companion"])
        self.assertTrue(inst["ok"], f"Errors: {inst['errors']}")
        self.assertTrue((vp / "OKV-ANDROID.apk").exists())
        self.assertTrue((vp / "okv-start-android-termux.sh").exists())

        insp2 = inspect_dependencies(ROOT, vp)
        d2 = {d["id"]: d for d in insp2["dependencies"]}
        self.assertEqual(d2["android_companion"]["status"], "ok")

    def test_adb_install_dry_run_and_error_capture(self) -> None:
        apk = self.tmp / "OKV-ANDROID.apk"
        apk.write_bytes(b"PK\x03\x04" + b"C" * 2048)

        dry = install_apks_via_adb([apk], serial="emulator-5554", dry_run=True)
        self.assertTrue(dry["ok"])
        self.assertEqual(dry["results"][0]["status"], "dry_run")
        self.assertIn("-s emulator-5554 install -r", dry["results"][0]["command"])

        with mock.patch("shutil.which", return_value=None):
            no_adb = install_apks_via_adb([apk], dry_run=False)
            self.assertFalse(no_adb["ok"])
            self.assertEqual(no_adb["errors"][0]["exit_code"], 127)
            self.assertTrue(no_adb["errors"][0]["fix_hint"])

        missing = install_apks_via_adb([self.tmp / "missing.apk"], dry_run=True)
        self.assertFalse(missing["ok"])
        self.assertEqual(missing["error_count"], 1)

    def test_http_android_api_and_cli_android_status(self) -> None:
        vp = self.tmp / "api_android_vault"
        vp.mkdir()
        (vp / "OKV-ANDROID.apk").write_bytes(b"PK\x03\x04" + b"D" * 2048)
        (vp / "okv-start-android-termux.sh").write_text(generate_termux_launcher_script(), encoding="utf-8")

        srv, _st, port = create_server(root=ROOT, vault_dir=vp, port=0, start_watcher=False)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        base = f"http://127.0.0.1:{port}"
        try:
            st = json.loads(urllib.request.urlopen(f"{base}/api/android/status", timeout=10).read())
            self.assertTrue(st["ok"] and st["okv_android_apk_present"] and st["termux_launcher_present"])
            req = urllib.request.Request(
                f"{base}/api/android/adb-install",
                data=json.dumps({"dry_run": True}).encode(),
                headers={"Content-Type": "application/json"},
            )
            adb = json.loads(urllib.request.urlopen(req, timeout=10).read())
            self.assertTrue(adb["ok"])
            self.assertEqual(adb["results"][0]["status"], "dry_run")
        finally:
            srv.shutdown()
            srv.server_close()

        cli = [sys.executable, str(ROOT / "scripts" / "okv.py")]
        cp = subprocess.run(cli + ["android", "status", "--vault", str(vp), "--json"], cwd=str(ROOT), capture_output=True, text=True, timeout=20)
        self.assertEqual(cp.returncode, 0, cp.stderr)
        data = json.loads(cp.stdout)
        self.assertTrue(data["okv_android_apk_present"])

    def test_catalog_includes_okv_android_pocketpal_and_maid_apks(self) -> None:
        entries = load_catalog(ROOT / "catalog.yaml")
        self.assertEqual(validate_catalog(entries), [])
        ids = {e["id"] for e in entries}
        self.assertIn("okv-android-apk", ids)
        self.assertIn("pocketpal-ai-apk", ids)
        self.assertIn("maid-ai-apk", ids)


if __name__ == "__main__":
    unittest.main()
