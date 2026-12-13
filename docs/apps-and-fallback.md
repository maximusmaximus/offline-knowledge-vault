# Standalone Apps, Browser Access, Fallback Mode & Drive Auto-Sync

Offline Knowledge Vault supports **three ways to run** across Windows and Linux using one unified interface.

## 1. Standalone Windows & Linux App (`okv-app` / `okv serve`)

- **Windows:** Double-click `okv-app-windows-x86_64.exe` (or run `python scripts\okv.py serve`).
- **Linux:** Run `./okv-app-linux-x86_64` (or `python3 scripts/okv.py serve`).
- The app runs a local HTTP + SSE server on `http://127.0.0.1:8765` (automatically selecting a free port if busy) and opens the interface in the **web browser of your choice** — Chrome, Edge, Firefox, Brave, Vivaldi, Opera, Safari, or Chromium.
- Switch browsers anytime using:
  - The native desktop control window's **Browser** dropdown,
  - The browser picker in the web UI top bar, or
  - CLI: `okv serve --list-browsers` and `okv serve --browser firefox`.
- Pass `--lan` to listen on `0.0.0.0` so phones and tablets on your local Wi-Fi can browse and search the vault too.

## 2. Database Search *vs* Direct Search

You choose whether to install a database:
- **Installed SQLite FTS5 Database (`vault.db`):** Click **Install DB** in the header or run `okv db build`. Builds a normalized ~1.6 MB SQLite database with:
  - Porter-stemmed FTS5 full-text search & BM25 ranking (`"exact phrase"`, `AND`, `OR`, `NOT`, prefix matching)
  - `entry_links` table extracting every primary URL, latest live URL, SHA-256/MD5 sidecar, Kiwix `.meta4` Metalink, `.torrent`, directory listing, GitHub/HF repo URL, and inline reference link
  - `entry_relations` graph linking size variants (e.g. Wikipedia `maxi`/`nopic`/`mini`), required reader/AI runtimes, and topic siblings
  - `entry_tags`, `snapshot_history`, `local_files`, `local_documents` (indexes `.md`, `.txt`, `.html`, `.pdf`, `.zim` filenames/text inside your vault), and `saved_collections`
- **Direct Catalog Search (No DB):** Works with zero database file (`okv search "water" --direct`, or select **Direct (No DB)** in the search dropdown). You can uninstall `vault.db` anytime with `okv db remove` or from the **Drives & Auto-Sync** tab.

## 3. Zero-Install Browser Fallback

When a user cannot install or execute an application (school/work machine, public kiosk, quick online preview, or opening directly from GitHub Pages):
- Open **`https://maximusmaximus.github.io/offline-knowledge-vault/`** online, **or**
- Double-click **`index.html`** directly from `site/` or from the root of any prepared OKV USB/SSD drive.
- Because `vault-data.js` embeds the catalog, links, relations, and cadence metrics as a script global, it works over `file://` in every major browser with zero CORS errors and zero CDN requests.
- Users can browse all categories, filter/search every item, inspect & copy all links, review live average update intervals, plan drive sizes, and export PDF / PNG / SVG / CSV / JSON / aria2c files.
- A dismissible banner and comparison modal clearly explain the extra features unlocked by installing the Windows or Linux desktop app.

## 4. Exporting Results (PDF, PNG Image, SVG & Links)

Every search result set (or checked subset of items) can be exported:
- **PDF (`.pdf`):** Multi-page PDF 1.4 dossier with summary KPIs, wrapped descriptions, update velocity stats, and **clickable hyperlink annotations** on every URL (pure Python on server/CLI, pure JS in fallback mode).
- **PNG Image (`.png`):** High-DPI 2× rasterized summary sheet (HTML5 Canvas in browser; pure-Python PNG writer in headless CLI).
- **SVG (`.svg`):** Crisp scalable vector sheet with embedded clickable `<a>` links.
- **Links / `aria2c` / CSV / JSON / Markdown:** Pull clean deduplicated URL lists filtered by link type (`primary`, `checksum`, `metalink`, `torrent`, `repository`, `directory`).

## 5. First-Run Drive Setup Wizard

On first launch, the app opens a 4-step wizard (`#wizard`, or `okv wizard` in terminal):
1. **Select Available Drive:** Lists real Windows volumes (letter, label, NTFS/exFAT/FAT32, serial, removable badge, free/total space, existing OKV vault detection) or Linux mounts (`/proc/mounts` + `lsblk`).
2. **Pick Items by Size:** Start from any kit (`2 GB`, `64 GB`, `256 GB`, `1 TB`, `4 TB`) or customize per item; shows the best offline AI model that fits remaining space and includes Windows + Linux portable runtimes by default.
3. **Strict Fit Verification Gate:** Checks exact required bytes (selected content + AI + Win/Linux runtimes + DB/fallback overhead + 2% headroom) against free disk space **and** flags any file > 4 GiB on **FAT32** drives (recommend formatting cross-platform drives as **exFAT**). The **Start Transfer** button remains disabled until the selection fits.
4. **Live Progress & Notification:** Streams real-time byte progress, speed (MB/s), ETA, checksum verification, automatic runtime extraction (`runtime/windows/` & `runtime/linux/`), portable bundle staging, and fires both a **native OS notification** (Windows tray balloon / Linux `notify-send`) and a **browser notification + chime** upon completion.

## 6. Plug-In Auto-Sync on Reconnect

- Every staged drive stores `.okv-manifest.json` (selected IDs, drive serial, `auto_update: true`) and `.okv-state.json` (installed snapshot versions, relative paths, SHA-256/MD5 hashes).
- Whenever `okv serve`, `okv-app`, or `okv watch --auto-update` is running and you plug the drive back in:
  1. OKV detects the newly mounted volume within ~4 seconds.
  2. When online, it pulls the latest `catalog.yaml` & `status/status.json` from GitHub.
  3. It compares each installed entry's version/date against the latest published version.
  4. It sends a desktop + in-app notification and (when auto-update is enabled) downloads the updated snapshots, verifies hashes, prunes old superseded files, and rebuilds `vault.db`, `library.xml`, and `index.html`.
- To run the watcher automatically at OS login without keeping the browser open:
  ```bash
  okv autostart install
  ```
  (Creates a Startup launcher on Windows or a `systemd --user` service on Linux.)
