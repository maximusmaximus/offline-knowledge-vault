# Offline Knowledge Vault — Native Android Companion APK (`io.offlineknowledgevault.app`)

Lightweight, 100% offline, universal Android APK (`minSdk 26` / Android 8.0 → Android 16+) that turns any Android phone or tablet plugged into a USB-C **Offline Knowledge Vault** drive into a complete offline library, SQLite FTS5 search engine, companion-app installer, and Wi-Fi hotspot server.

## Key Features When Plugged Into an Android Device

1. **Auto-Detects Connected USB-C / SD Drives:** Recognizes USB Mass Storage attach events (`USB_DEVICE_ATTACHED`) and scans `/storage/*` for `OfflineKnowledgeVault` / `.okv-manifest.json` / `vault.db`.
2. **Native Android SQLite3 FTS5 Search + Embedded Local/LAN HTTP Server:** Queries `<vault>/vault.db` directly with BM25 full-text search, serves the drive's Web UI (`index.html`), and lets you toggle **Share on Wi-Fi Hotspot (LAN)** so nearby phones/laptops can browse your vault over local Wi-Fi.
3. **1-Tap Offline File & ZIM Opener (`VaultFileProvider`):** Browse ZIM encyclopedias, 6,472 Field Manuals, survival PDFs/EPUBs, 3D STL libraries, and offline images right off the USB-C drive and open them in **Kiwix**, **Librera**, or native viewers.
4. **Phone RAM-Aware Local AI GGUF Recommender:** Inspects Android RAM/CPU ABI (`arm64-v8a`) and highlights which `.gguf` models on your drive fit comfortably in phone memory (for **PocketPal AI** / **Maid AI**).
5. **1-Tap Companion APK Installer:** Checks which bundled Android APKs on your drive are already installed vs ready to install offline (**Kiwix**, **PocketPal AI**, **Maid AI**, **Organic Maps**, **Termux**, **Librera**, **KeePassDX**, **Briar**, **Meshtastic**, **Home Assistant FOSS**, **SDR++**, **VLC**, **F-Droid**).
6. **Termux Full OKV Server, CLI & MCP Bridge:** Pairs with `okv-start-android-termux.sh` on the drive so power users can run the full Python `okv doctor`, `okv serve`, `okv mcp`, and Hermes Agent natively on Android.
7. **Built-In Diagnostics & Error Debugger:** Surfaces exact permission state, storage mount errors (including clear GPT + exFAT guidance if an NTFS drive isn't mounted by stock Android), SQLite status, and copyable JSON debug reports.

## Building the APK

Requires JDK 11+ (`javac`, `keytool`) and Android SDK (`build-tools` + `platforms/android-34+`):

```bash
python3 android/build_apk.py --out dist/okv-android-universal.apk
```

GitHub Actions (`.github/workflows/android-apk.yml` and `.github/workflows/release.yml`) builds, signs, and verifies (`apksigner verify` + `aapt2 dump badging`) the universal APK automatically on `ubuntu-latest`.

## Drive Formatting Tip for Android USB-C

Format portable USB-C SSDs and flash drives as **GPT + `exFAT` (128 KB clusters)** so Android, Windows, macOS, and Linux all mount the drive natively with read/write support and zero 4 GiB file limits.
