"""Comprehensive cross-platform unit & E2E tests for connected-drive onboarding,
hardware/drive inspection, selectable dependency installation, agent recommendation,
all 4 OS portable launchers, live HTTP API, CLI doctor/onboard, and error diagnostics.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tarfile
import tempfile
import threading
import unittest
import urllib.request
import zipfile
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from okv.agent_registry import AGENT_TEMPLATES
from okv.downloader import stage_portable_bundle
from okv.onboarding import (
    inspect_dependencies,
    inspect_host_system,
    install_selected_dependencies,
    launch_onboarding_session,
    load_last_diagnostics,
    recommend_agent_setup,
)
from okv.server import create_server


class TestCrossPlatformOnboarding(unittest.TestCase):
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

    def _make_sample_vault(self, name: str = "vault") -> Path:
        vp = self.tmp / name
        vp.mkdir(parents=True, exist_ok=True)
        (vp / ".okv-manifest.json").write_text(json.dumps({"kit": 1000, "selected_ids": ["wikipedia-en-mini"]}), encoding="utf-8")
        (vp / ".okv-state.json").write_text(json.dumps({"wikipedia-en-mini": {"file": "reference/wiki.zim"}}), encoding="utf-8")
        (vp / "reference").mkdir(exist_ok=True)
        (vp / "reference" / "wiki.zim").write_bytes(b"ZIM\x04dummy-zim-data")
        # Multi-OS offline installers in software/apps/
        apps = vp / "software" / "apps"
        apps.mkdir(parents=True, exist_ok=True)
        (apps / "7z2606-x64.exe").write_bytes(b"MZwin7z")
        (apps / "Firefox-ESR-Setup-win64.exe").write_bytes(b"MZwinff")
        (apps / "python-3.14.2-amd64.exe").write_bytes(b"MZwinpy")
        (apps / "LibreOffice-macos-arm64.dmg").write_bytes(b"macdmg")
        (apps / "VSCodium-linux-x86_64.AppImage").write_bytes(b"elfappimage")
        (apps / "keepassxc-linux.deb").write_bytes(b"debpkg")
        (apps / "org.kiwix.kiwixmobile.apk").write_bytes(b"apkfile")
        # Domain content markers
        (vp / "software" / "home-assistant").mkdir(parents=True, exist_ok=True)
        (vp / "software" / "home-assistant" / "haos_generic-x86-64.img.xz").write_bytes(b"haos")
        (vp / "software" / "linux").mkdir(parents=True, exist_ok=True)
        (vp / "software" / "linux" / "ubuntu-26.04.1-desktop-amd64.iso").write_bytes(b"iso")
        (vp / "software" / "3d-models").mkdir(parents=True, exist_ok=True)
        (vp / "software" / "3d-models" / "BOSL2-master.zip").write_bytes(b"stl")
        (vp / "survival" / "field-manual-vault").mkdir(parents=True, exist_ok=True)
        (vp / "survival" / "field-manual-vault" / "field-manual-vault.zim").write_bytes(b"fm")
        return vp

    def test_host_hardware_tiers_across_all_platforms(self) -> None:
        win = inspect_host_system(
            platform_override="win32",
            arch_override="AMD64",
            hw_override={"ram_gb": 16.0, "vram_gb": 0.0, "cpu_threads": 12, "recommended_backend": "vulkan_or_cpu", "gpu_name": "AMD Radeon"},
        )
        self.assertEqual(win["os_key"], "windows")
        self.assertEqual(win["hardware_tier"], "laptop")

        mac_arm = inspect_host_system(
            platform_override="darwin",
            arch_override="arm64",
            hw_override={"ram_gb": 32.0, "vram_gb": 24.0, "cpu_threads": 10, "recommended_backend": "metal", "gpu_name": "Apple M3 Pro"},
        )
        self.assertEqual(mac_arm["os_key"], "macos")
        self.assertEqual(mac_arm["hardware_tier"], "workstation")
        self.assertEqual(mac_arm["recommended_backend"], "metal")

        mac_intel = inspect_host_system(
            platform_override="darwin",
            arch_override="x86_64",
            hw_override={"ram_gb": 8.0, "vram_gb": 0.0, "cpu_threads": 4, "recommended_backend": "cpu", "gpu_name": "Intel Iris"},
        )
        self.assertEqual(mac_intel["os_key"], "macos")
        self.assertEqual(mac_intel["hardware_tier"], "mid")

        lin_low = inspect_host_system(
            platform_override="linux",
            arch_override="x86_64",
            hw_override={"ram_gb": 4.0, "vram_gb": 0.0, "cpu_threads": 2, "recommended_backend": "cpu", "gpu_name": "CPU-only"},
        )
        self.assertEqual(lin_low["os_key"], "linux")
        self.assertEqual(lin_low["hardware_tier"], "compact")

    def test_cross_platform_dependency_inspection_and_fs_warnings(self) -> None:
        vp = self._make_sample_vault("multi_os_vault")
        # Place Windows + macOS arm64 runtimes, intentionally omit Linux runtimes
        (vp / "runtime" / "windows" / "kiwix-tools").mkdir(parents=True, exist_ok=True)
        (vp / "runtime" / "windows" / "kiwix-tools" / "kiwix-serve.exe").write_bytes(b"kw")
        (vp / "runtime" / "windows" / "llama.cpp").mkdir(parents=True, exist_ok=True)
        (vp / "runtime" / "windows" / "llama.cpp" / "llama-server.exe").write_bytes(b"ll")
        (vp / "runtime" / "windows" / "sd.cpp").mkdir(parents=True, exist_ok=True)
        (vp / "runtime" / "windows" / "sd.cpp" / "sd-cli.exe").write_bytes(b"sd")
        (vp / "runtime" / "macos" / "llama.cpp-arm64").mkdir(parents=True, exist_ok=True)
        (vp / "runtime" / "macos" / "llama.cpp-arm64" / "llama-server").write_bytes(b"macll")
        (vp / "library.xml").write_text("<library/>", encoding="utf-8")
        (vp / "ai").mkdir(exist_ok=True)
        (vp / "ai" / "gemma-4-E4B-it-Q4_K_M.gguf").write_bytes(b"GGUF")

        # 1) Windows NTFS: Windows apps only, runtimes OK
        win_host = inspect_host_system(platform_override="win32", arch_override="AMD64", hw_override={"ram_gb": 16.0})
        win_insp = inspect_dependencies(
            ROOT, vp, host=win_host,
            drives_override=[{"path": str(vp), "filesystem": "NTFS", "name": "D: (Vault)", "read_only": False}],
        )
        dmap_w = {d["id"]: d for d in win_insp["dependencies"]}
        self.assertEqual(dmap_w["drive_filesystem"]["status"], "ok")
        self.assertEqual(dmap_w["kiwix_runtime"]["status"], "ok")
        self.assertEqual(dmap_w["llama_runtime"]["status"], "ok")
        win_app_names = [a["filename"] for a in win_insp["offline_apps"]]
        self.assertIn("7z2606-x64.exe", win_app_names)
        self.assertNotIn("LibreOffice-macos-arm64.dmg", win_app_names)
        self.assertNotIn("VSCodium-linux-x86_64.AppImage", win_app_names)
        self.assertNotIn("org.kiwix.kiwixmobile.apk", win_app_names)

        # 2) macOS arm64 on NTFS: warns read-only NTFS + suggests exFAT, finds macOS arm64 llama-server & .dmg only
        mac_host = inspect_host_system(platform_override="darwin", arch_override="arm64", hw_override={"ram_gb": 24.0, "recommended_backend": "metal"})
        mac_insp = inspect_dependencies(
            ROOT, vp, host=mac_host,
            drives_override=[{"path": str(vp), "filesystem": "NTFS", "name": "/Volumes/OKV", "read_only": True}],
        )
        dmap_m = {d["id"]: d for d in mac_insp["dependencies"]}
        self.assertEqual(dmap_m["drive_filesystem"]["status"], "warning")
        self.assertIn("NTFS", dmap_m["drive_filesystem"]["summary"])
        self.assertIn("exFAT", dmap_m["drive_filesystem"]["fix_hint"])
        self.assertFalse(mac_insp["drive"]["writable"])
        self.assertEqual(dmap_m["llama_runtime"]["status"], "ok")
        self.assertEqual(dmap_m["kiwix_runtime"]["status"], "missing")
        self.assertEqual([a["filename"] for a in mac_insp["offline_apps"]], ["LibreOffice-macos-arm64.dmg"])

        # 3) macOS x86_64 on FAT32: warns 4 GiB max file size
        mac_fat = inspect_dependencies(
            ROOT, vp, host=mac_host,
            drives_override=[{"path": str(vp), "filesystem": "FAT32", "name": "/Volumes/USB", "read_only": False}],
        )
        dmap_fat = {d["id"]: d for d in mac_fat["dependencies"]}
        self.assertEqual(dmap_fat["drive_filesystem"]["status"], "warning")
        self.assertIn("4 GiB", dmap_fat["drive_filesystem"]["summary"])

        # 4) Linux x86_64 with missing runtimes & missing DB & missing agent workspace -> defaults selected + Linux apps only
        lin_host = inspect_host_system(platform_override="linux", arch_override="x86_64", hw_override={"ram_gb": 16.0})
        lin_insp = inspect_dependencies(
            ROOT, vp, host=lin_host,
            drives_override=[{"path": str(vp), "filesystem": "EXFAT", "name": "/media/okv", "read_only": False}],
        )
        dmap_l = {d["id"]: d for d in lin_insp["dependencies"]}
        self.assertEqual(dmap_l["drive_filesystem"]["status"], "ok")
        self.assertEqual(dmap_l["vault_db"]["status"], "missing")
        self.assertTrue(dmap_l["vault_db"]["default_selected"])
        self.assertEqual(dmap_l["agent_workspace"]["status"], "missing")
        self.assertTrue(dmap_l["agent_workspace"]["default_selected"])
        self.assertEqual(dmap_l["llama_runtime"]["status"], "missing")
        self.assertTrue(dmap_l["llama_runtime"]["default_selected"])
        lin_apps = sorted(a["filename"] for a in lin_insp["offline_apps"])
        self.assertEqual(lin_apps, ["VSCodium-linux-x86_64.AppImage", "keepassxc-linux.deb"])

    def test_model_and_agent_recommendations_across_ram_tiers(self) -> None:
        vp = self._make_sample_vault("ram_vault")
        ai = vp / "ai"
        ai.mkdir(exist_ok=True)
        GB = 1024 ** 3
        fake_ggufs = [
            {"name": "gemma-4-26B-A4B-it-UD-Q4_K_M", "filename": "gemma-4-26B-A4B-it-UD-Q4_K_M.gguf", "path": str(ai / "gemma-4-26B-A4B-it-UD-Q4_K_M.gguf"), "size_bytes": int(16.9 * GB), "size_human": "16.9 GB"},
            {"name": "gemma-4-E4B-it-Q4_K_M", "filename": "gemma-4-E4B-it-Q4_K_M.gguf", "path": str(ai / "gemma-4-E4B-it-Q4_K_M.gguf"), "size_bytes": int(5.0 * GB), "size_human": "5.0 GB"},
            {"name": "flux-2-klein-4b-Q4_K_M", "filename": "flux-2-klein-4b-Q4_K_M.gguf", "path": str(ai / "flux-2-klein-4b-Q4_K_M.gguf"), "size_bytes": int(2.6 * GB), "size_human": "2.6 GB"},
            {"name": "Qwen3.5-2B-Q4_K_M", "filename": "Qwen3.5-2B-Q4_K_M.gguf", "path": str(ai / "Qwen3.5-2B-Q4_K_M.gguf"), "size_bytes": int(1.3 * GB), "size_human": "1.3 GB"},
            {"name": "MiniCPM-o-4_5-vision-F16", "filename": "MiniCPM-o-4_5-vision-F16.gguf", "path": str(ai / "MiniCPM-o-4_5-vision-F16.gguf"), "size_bytes": int(1.1 * GB), "size_human": "1.1 GB"},
            {"name": "mmproj-model-f16", "filename": "mmproj-model-f16.gguf", "path": str(ai / "mmproj-model-f16.gguf"), "size_bytes": int(0.5 * GB), "size_human": "512 MB"},
            {"name": "gemma-3-270m-it-Q4_K_M", "filename": "gemma-3-270m-it-Q4_K_M.gguf", "path": str(ai / "gemma-3-270m-it-Q4_K_M.gguf"), "size_bytes": int(0.25 * GB), "size_human": "256 MB"},
        ]

        with mock.patch("okv.onboarding._list_local_ggufs", return_value=fake_ggufs):
            # 4 GB RAM host: only 270M & 2B fit
            h4 = inspect_host_system(platform_override="linux", arch_override="x86_64", hw_override={"ram_gb": 4.0})
            r4 = recommend_agent_setup(vp, host=h4)
            names4 = [m["filename"] for m in r4["models"]]
            self.assertEqual(len(names4), 4)
            self.assertNotIn("mmproj-model-f16.gguf", names4)
            self.assertNotIn("MiniCPM-o-4_5-vision-F16.gguf", names4)
            self.assertNotIn("flux-2-klein-4b-Q4_K_M.gguf", names4)
            self.assertIn(r4["recommended_model"]["filename"], ("gemma-3-270m-it-Q4_K_M.gguf", "Qwen3.5-2B-Q4_K_M.gguf"))
            self.assertTrue(r4["recommended_model"]["fits_host"])
            m4_map = {m["filename"]: m for m in r4["models"]}
            self.assertFalse(m4_map["gemma-4-E4B-it-Q4_K_M.gguf"]["fits_host"])
            self.assertFalse(m4_map["gemma-4-26B-A4B-it-UD-Q4_K_M.gguf"]["fits_host"])

            # 16 GB RAM host: E4B fits and wins, 26B does not fit
            h16 = inspect_host_system(platform_override="win32", arch_override="AMD64", hw_override={"ram_gb": 16.0})
            r16 = recommend_agent_setup(vp, host=h16)
            self.assertEqual(r16["recommended_model"]["filename"], "gemma-4-E4B-it-Q4_K_M.gguf")
            self.assertTrue(r16["recommended_model"]["fits_host"])
            m16_map = {m["filename"]: m for m in r16["models"]}
            self.assertFalse(m16_map["gemma-4-26B-A4B-it-UD-Q4_K_M.gguf"]["fits_host"])

            # 32 GB RAM host: 26B fits too!
            h32 = inspect_host_system(platform_override="darwin", arch_override="arm64", hw_override={"ram_gb": 32.0, "recommended_backend": "metal"})
            r32 = recommend_agent_setup(vp, host=h32)
            m32_map = {m["filename"]: m for m in r32["models"]}
            self.assertTrue(m32_map["gemma-4-26B-A4B-it-UD-Q4_K_M.gguf"]["fits_host"])

            # All SOUL.md personas returned with drive-asset highlights
            self.assertEqual(len(r16["agents"]), len(AGENT_TEMPLATES))
            ag_map = {a["id"]: a for a in r16["agents"]}
            self.assertIn("6,472", ag_map["field-ops"]["highlights"][0])
            self.assertIn("Thingi10K", ag_map["creative-media"]["highlights"][0])
            self.assertIn("HAOS", ag_map["home-automation"]["highlights"][0])

    def test_selectable_installer_dryrun_and_offline_extraction_win_mac_linux(self) -> None:
        vp = self._make_sample_vault("install_vault")
        # Create fake bundled runtime archives in software/ for Windows (.zip), macOS (.tar.gz), Linux (.tar.gz)
        sw = vp / "software"
        with zipfile.ZipFile(sw / "llama-b9999-bin-win-cpu-x64.zip", "w") as zf:
            zf.writestr("llama-server.exe", b"fake-win-llama")
        with zipfile.ZipFile(sw / "kiwix-tools_win-i686.zip", "w") as zf:
            zf.writestr("kiwix-serve.exe", b"fake-win-kiwix")
        with tarfile.open(sw / "llama-b9999-bin-macos-arm64.tar.gz", "w:gz") as tf:
            p = self.tmp / "llama-server-mac"
            p.write_bytes(b"fake-mac-llama")
            tf.add(p, arcname="llama-server")
        with tarfile.open(sw / "llama-b9999-bin-ubuntu-x64.tar.gz", "w:gz") as tf:
            p = self.tmp / "llama-server-lin"
            p.write_bytes(b"fake-lin-llama")
            tf.add(p, arcname="llama-server")

        # 1) Dry-run leaves disk clean
        dry = install_selected_dependencies(
            ROOT, vp, ["agent_workspace", "hermes_config", "kiwix_runtime", "llama_runtime", "app:7z2606-x64.exe"],
            dry_run=True,
        )
        self.assertTrue(dry["ok"])
        self.assertTrue(all(r["status"] == "dry_run" for r in dry["results"]))
        self.assertFalse((vp / "ai" / "agents" / "SOUL.md").exists())

        # 2) Real install for Windows extracts zip runtimes offline, builds library.xml, provisions agents & Hermes
        win_host = inspect_host_system(platform_override="win32", arch_override="AMD64", hw_override={"ram_gb": 16.0})
        res_win = install_selected_dependencies(
            ROOT, vp, ["agent_workspace", "hermes_config", "kiwix_runtime", "llama_runtime", "app:7z2606-x64.exe"],
            host_override=win_host,
        )
        self.assertTrue(res_win["ok"], f"Windows install errors: {res_win['errors']}")
        self.assertEqual(res_win["error_count"], 0)
        self.assertTrue((vp / "ai" / "agents" / "SOUL.md").exists())
        self.assertTrue((vp / "ai" / "agents" / "mcp" / "okv_mcp_server.py").exists())
        self.assertTrue((vp / "ai" / "hermes" / "config.yaml").exists())
        self.assertTrue((vp / "library.xml").exists())
        self.assertTrue((vp / "runtime" / "windows" / "llama.cpp" / "llama-server.exe").exists())
        self.assertTrue((vp / "runtime" / "windows" / "kiwix-tools" / "kiwix-serve.exe").exists())
        self.assertTrue((vp / "install-diagnostics.json").exists())

        # 3) Real install for macOS arm64 extracts macOS tar.gz offline
        mac_host = inspect_host_system(platform_override="darwin", arch_override="arm64", hw_override={"ram_gb": 24.0})
        res_mac = install_selected_dependencies(ROOT, vp, ["llama_runtime"], host_override=mac_host)
        self.assertTrue(res_mac["ok"], f"macOS install errors: {res_mac['errors']}")
        self.assertTrue((vp / "runtime" / "macos" / "llama.cpp-arm64" / "llama-server").exists())

        # 4) Real install for Linux extracts Linux tar.gz offline
        lin_host = inspect_host_system(platform_override="linux", arch_override="x86_64", hw_override={"ram_gb": 16.0})
        res_lin = install_selected_dependencies(ROOT, vp, ["llama_runtime"], host_override=lin_host)
        self.assertTrue(res_lin["ok"], f"Linux install errors: {res_lin['errors']}")
        self.assertTrue((vp / "runtime" / "linux" / "llama.cpp" / "llama-server").exists())

    def test_installer_error_capturing_and_diagnostics_persistence(self) -> None:
        vp = self._make_sample_vault("err_vault")
        lin_host = inspect_host_system(platform_override="linux", arch_override="x86_64", hw_override={"ram_gb": 8.0})
        with mock.patch("shutil.which", return_value=None):
            res = install_selected_dependencies(
                ROOT, vp,
                ["kiwix_runtime", "llama_runtime", "sd_cpp_runtime", "app:missing-installer.AppImage", "unknown_pkg_xyz"],
                host_override=lin_host,
            )
        self.assertFalse(res["ok"])
        self.assertEqual(res["error_count"], 5)
        for err in res["errors"]:
            self.assertEqual(err["status"], "error")
            self.assertNotEqual(err["exit_code"], 0)
            self.assertTrue(err["message"])
            self.assertTrue(err["fix_hint"], f"Missing fix_hint on {err['id']}")
            self.assertTrue(err["stderr"], f"Missing stderr debug context on {err['id']}")

        # Verify persisted install-diagnostics.json reloads identically
        loaded = load_last_diagnostics(vp)
        self.assertEqual(loaded["error_count"], 5)
        self.assertFalse(loaded["ok"])

    def test_launch_onboarding_session_success_and_error_capture(self) -> None:
        vp = self._make_sample_vault("launch_vault")
        (vp / "ai").mkdir(exist_ok=True)
        model_f = vp / "ai" / "gemma-4-E4B-it-Q4_K_M.gguf"
        model_f.write_bytes(b"GGUF-fake")

        class FakeKiwixOK:
            def start(self, path: Path):
                return {"url": "http://127.0.0.1:8080", "zim_count": 1}

        class FakeAIOK:
            def start(self, model_path: str):
                return {"endpoint": "http://127.0.0.1:8089", "active_model": str(model_path)}

        ok_res = launch_onboarding_session(
            ROOT, vp,
            selected_deps=["agent_workspace", "hermes_config"],
            agent_template="field-ops",
            agent_name="Field Recon Starter",
            model_path=str(model_f),
            start_kiwix=True,
            start_ai=True,
            ai_harness=FakeAIOK(),  # type: ignore[arg-type]
            kiwix_mgr=FakeKiwixOK(),
        )
        self.assertTrue(ok_res["ok"], f"Unexpected errors: {ok_res['errors']}")
        self.assertEqual(ok_res["error_count"], 0)
        self.assertTrue(ok_res["kiwix"]["started"])
        self.assertTrue(ok_res["ai"]["started"])
        self.assertEqual(ok_res["agent"]["template"], "field-ops")

        # Failure-capture path: both Kiwix & AI fail -> must NOT raise, must capture full errors + tracebacks + fix hints!
        class FakeKiwixFail:
            def start(self, path: Path):
                raise RuntimeError("bind error: port 8080 already in use")

        class FakeAIFail:
            def start(self, model_path: str):
                raise RuntimeError("llama-server exited with code 137 (OOM)")

        fail_res = launch_onboarding_session(
            ROOT, vp,
            selected_deps=["agent_workspace"],
            agent_template="coordinator",
            model_path=str(model_f),
            start_kiwix=True,
            start_ai=True,
            ai_harness=FakeAIFail(),  # type: ignore[arg-type]
            kiwix_mgr=FakeKiwixFail(),
        )
        self.assertFalse(fail_res["ok"])
        self.assertEqual(fail_res["error_count"], 2)
        err_ids = {e["id"] for e in fail_res["errors"]}
        self.assertEqual(err_ids, {"kiwix_start", "ai_start"})
        for e in fail_res["errors"]:
            self.assertTrue(e.get("stderr"))
            self.assertTrue(e.get("fix_hint"))
        diag = load_last_diagnostics(vp)
        self.assertEqual(diag["error_count"], 2)

    def test_upgraded_portable_launchers_all_four_platforms(self) -> None:
        vp = self.tmp / "portable_bundle_vault"
        vp.mkdir()
        stage_portable_bundle(vp, ROOT, build_db=False, build_fallback_ui=False)

        # 1. Windows .cmd launcher
        cmd_txt = (vp / "OKV-START-WINDOWS.cmd").read_text(encoding="utf-8")
        self.assertIn("import yaml", cmd_txt)
        self.assertIn("python-*.exe", cmd_txt)
        self.assertIn("pause", cmd_txt.lower())
        self.assertIn("index.html", cmd_txt)
        self.assertIn("--onboarding", cmd_txt)
        self.assertNotIn("--open", cmd_txt)

        # 2. Windows PowerShell .ps1 launcher
        ps1_txt = (vp / "OKV-START-WINDOWS.ps1").read_text(encoding="utf-8")
        self.assertIn("import yaml", ps1_txt)
        self.assertIn("Read-Host", ps1_txt)
        self.assertIn("index.html", ps1_txt)
        self.assertIn("--onboarding", ps1_txt)
        self.assertNotIn("--open", ps1_txt)

        # 3. Linux shell launcher (MUST be strict LF!)
        sh_raw = (vp / "okv-start-linux.sh").read_bytes()
        self.assertNotIn(b"\r\n", sh_raw, "Linux launcher must use LF line endings")
        sh_txt = sh_raw.decode("utf-8")
        self.assertIn("import yaml", sh_txt)
        self.assertIn("pip install", sh_txt)
        self.assertIn("index.html", sh_txt)
        self.assertIn("--onboarding", sh_txt)
        self.assertNotIn("--open", sh_txt)

        # 4. macOS .command launcher (MUST be strict LF!)
        mac_raw = (vp / "OKV-START-MACOS.command").read_bytes()
        self.assertNotIn(b"\r\n", mac_raw, "macOS launcher must use LF line endings")
        mac_txt = mac_raw.decode("utf-8")
        self.assertIn("import yaml", mac_txt)
        self.assertIn("pip install", mac_txt)
        self.assertIn("read -r", mac_txt)
        self.assertIn("index.html", mac_txt)
        self.assertIn("--onboarding", mac_txt)
        self.assertNotIn("--open", mac_txt)

        # Verify `okv serve --onboarding` parses cleanly on CLI
        from okv.cli import build_parser
        ns = build_parser().parse_args(["serve", "--vault", str(vp), "--onboarding", "--no-open"])
        self.assertTrue(ns.onboarding)
        self.assertTrue(ns.no_open)

    def test_live_http_onboarding_api_and_cli_subprocesses(self) -> None:
        vp = self._make_sample_vault("e2e_api_vault")
        srv, _st, port = create_server(root=ROOT, vault_dir=vp, port=0, start_watcher=False)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        base = f"http://127.0.0.1:{port}"
        try:
            # GET /api/onboarding/inspect
            insp = json.loads(urllib.request.urlopen(f"{base}/api/onboarding/inspect", timeout=10).read())
            self.assertTrue(insp["ok"])
            self.assertEqual(len(insp["recommendation"]["agents"]), len(AGENT_TEMPLATES))
            self.assertGreaterEqual(len(insp["inspection"]["dependencies"]), 10)

            # POST /api/onboarding/install (1 success + 1 intentional error -> full diagnostics!)
            req = urllib.request.Request(
                f"{base}/api/onboarding/install",
                data=json.dumps({"selected_ids": ["agent_workspace", "hermes_config", "bad_dep_test"]}).encode(),
                headers={"Content-Type": "application/json"},
            )
            inst = json.loads(urllib.request.urlopen(req, timeout=15).read())
            self.assertFalse(inst["ok"])
            self.assertEqual(inst["installed_count"], 2)
            self.assertEqual(inst["error_count"], 1)
            self.assertEqual(inst["errors"][0]["id"], "bad_dep_test")
            self.assertTrue(inst["errors"][0]["fix_hint"])

            # GET /api/onboarding/diagnostics returns the persisted error report
            diag = json.loads(urllib.request.urlopen(f"{base}/api/onboarding/diagnostics", timeout=10).read())
            self.assertEqual(diag["error_count"], 1)

            # POST /api/onboarding/launch (spawns creative-media agent without starting external servers)
            req2 = urllib.request.Request(
                f"{base}/api/onboarding/launch",
                data=json.dumps({
                    "selected_deps": ["agent_workspace"],
                    "agent_template": "creative-media",
                    "agent_name": "3D Workshop Starter",
                    "start_kiwix": False,
                    "start_ai": False,
                }).encode(),
                headers={"Content-Type": "application/json"},
            )
            lnch = json.loads(urllib.request.urlopen(req2, timeout=15).read())
            self.assertTrue(lnch["ok"], f"Launch failed: {lnch['errors']}")
            self.assertEqual(lnch["agent"]["template"], "creative-media")
        finally:
            srv.shutdown()
            srv.server_close()

        # Real CLI subprocess tests: okv doctor & okv onboard
        cli = [sys.executable, str(ROOT / "scripts" / "okv.py")]
        cp_doc = subprocess.run(cli + ["doctor", "--vault", str(vp), "--json"], cwd=str(ROOT), capture_output=True, text=True, timeout=20)
        self.assertEqual(cp_doc.returncode, 0, cp_doc.stderr)
        doc_json = json.loads(cp_doc.stdout)
        self.assertEqual(len(doc_json["recommendation"]["agents"]), len(AGENT_TEMPLATES))

        cp_ok = subprocess.run(cli + ["onboard", "--vault", str(vp), "--install", "agent_workspace,hermes_config", "--json"], cwd=str(ROOT), capture_output=True, text=True, timeout=20)
        self.assertEqual(cp_ok.returncode, 0, cp_ok.stderr)
        self.assertTrue(json.loads(cp_ok.stdout)["ok"])

        cp_err = subprocess.run(cli + ["onboard", "--vault", str(vp), "--install", "invalid_dep_xyz", "--json"], cwd=str(ROOT), capture_output=True, text=True, timeout=20)
        self.assertEqual(cp_err.returncode, 1)
        err_json = json.loads(cp_err.stdout)
        self.assertFalse(err_json["ok"])
        self.assertEqual(err_json["error_count"], 1)


if __name__ == "__main__":
    unittest.main()
