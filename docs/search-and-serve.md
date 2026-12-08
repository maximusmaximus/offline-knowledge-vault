# Searching & serving the vault offline

The aim is **one browser tab that full-text searches everything**, phones that work on their own, and a fallback for raw files.

## 1. Kiwix: every ZIM, one searchable library (tested)

ZIM files are compressed websites with a built-in full-text (Xapian) index. `kiwix-serve` serves any number of ZIMs from one `library.xml` and searches them all at once.

```bash
# Get kiwix-tools: a static build with no dependencies (also: apt install kiwix-tools)
curl -L https://download.kiwix.org/release/kiwix-tools/kiwix-tools_linux-x86_64.tar.gz | tar xz
# ARM (Raspberry Pi): kiwix-tools_linux-aarch64-<ver>.tar.gz or kiwix-tools_linux-armv8-<ver>.tar.gz in the same directory (also armhf, armv6, i586)

python3 scripts/okv.py library --dest /mnt/vault     # runs kiwix-manage for every *.zim under the vault
kiwix-serve --port 8080 --library /mnt/vault/library.xml
# open http://<this-machine>:8080 from any device on the LAN
```

We tested this on 2026-12-07 with kiwix-tools 3.8.2. A search for "bowline" returned 216 results across the knots ZIM and the water-treatment ZIM. The OPDS catalog at `/catalog/v2/entries` listed both.

Tips:
- Run `kiwix-serve` with `--monitorLibrary` (`-M`) to pick up ZIMs added to `library.xml` without restarting. Use `--threads` on a multi-core box.
- Run it as a systemd service so it starts at boot:
  ```ini
  # /etc/systemd/system/kiwix.service
  [Unit]
  Description=Kiwix offline library
  After=network.target
  [Service]
  ExecStart=/opt/kiwix/kiwix-serve --port 8080 --monitorLibrary --library /mnt/vault/library.xml
  Restart=always
  User=kiwix
  [Install]
  WantedBy=multi-user.target
  ```
- When you update a ZIM, rerun `okv.py library` (it rebuilds `library.xml` from what's on disk). With `--prune` the downloader deletes the superseded file.
- **Readers with no server:** Kiwix for Android (also on F-Droid), iOS/macOS (App Store), and Kiwix Desktop for Windows/Linux (AppImage). Copy ZIMs to the device or SD card and open them. Keep the installers in the vault (`kiwix-apps` entry).
- **Hotspot:** Any Linux box or Pi running kiwix-serve plus a Wi-Fi AP serves a household. Kiwix also sells ready-made "Kiwix Hotspot" images (imager.kiwix.org). They're optional, and we haven't tested them.

## 2. Kolibri (Khan Academy and other courses)
`pip install kolibri` (or the .deb/.exe from learningequality.org), then `kolibri start`. Import the Khan Academy channel from Studio while you're online, or from another Kolibri drive offline. It serves on port 8080 by default, so give kiwix-serve a different port.

## 3. Maps in the browser (Protomaps PMTiles)
See [maps.md](maps.md): `pmtiles serve` plus a static MapLibre page gives a pan/zoom planet map from one file.

## 4. PDFs, EPUBs and text dumps
- **Recoll** (`apt install recoll`): desktop full-text indexer for PDF, EPUB, DOCX and HTML, with a web UI (recoll-webui). Index `/mnt/vault/books`, `/mnt/vault/openstax` and similar.
- **ripgrep / ripgrep-all**: `rga "tourniquet" /mnt/vault` searches inside PDFs, EPUBs and zips from the shell.
- **Gutenberg txt zip:** unzip it, then `rg -il "moby dick" gutenberg/`. `pg_catalog.csv` maps IDs to titles and authors.
- **Calibre** (`calibre-server`) gives a browsable, searchable ebook library for Gutenberg/Standard Ebooks EPUBs.

## 5. Offline LLM (optional)
`ollama serve`, then `ollama run gemma3:4b`. Pull models while online (`ollama pull <tag>`). The blobs live in `~/.ollama/models`, so copy that directory into the vault. Open WebUI or llama.cpp's built-in server give a browser UI. **Never trust an LLM over the encyclopedia for medical or safety questions.**

## 6. Offline translation
`pip install argostranslate` and install `.argosmodel` files while online. LibreTranslate (`pip install libretranslate`) adds a local web UI and API.

## 7. Suggested port map
| Service | Port |
|---|---|
| kiwix-serve | 8080 |
| Kolibri | 8081 (`kolibri start --port 8081`) |
| pmtiles serve | 8082 |
| Open WebUI / Ollama | 3000 / 11434 |
| LibreTranslate | 5000 |
