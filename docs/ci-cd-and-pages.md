# CI/CD, Persistent Auto-Updates & GitHub Pages

## Persistent Auto-Updating Catalog

The repository never stores dataset payloads — only verified metadata pointing to the newest upstream snapshots.

Every day at **06:17 UTC** (and on manual `workflow_dispatch`), [`.github/workflows/freshness.yml`](../.github/workflows/freshness.yml) executes:

```bash
python3 scripts/okv.py sync-catalog --workers 10 --build-site --summary-json /tmp/sync-summary.json
```

### Safety Guards
1. **Never modifies an entry on error:** transient network failures or HTTP 404/503 responses are reported in `STATUS.md` without touching `catalog.yaml`.
2. **Never accepts 0-byte upstream artifacts:** protects against half-written mirror syncs.
3. **Natural version comparison & prose preservation:** uses semver-aware natural sorting (`3.8.10 > 3.8.2`, `2026-11a > 2026-11`) and ignores formatting-only differences when the version tag already matches.
4. **History retention:** appends superseded versions to `previous_snapshots_seen` in `catalog.yaml` and records an append-only timeline in `status/history.json`.
5. **Post-sync validation gate:** runs `okv validate`, checks all 5 kit plans, and runs the full `unittest` suite **before** committing to `main`.
6. **Concurrency & rebase safety:** uses a single `freshness-sync` concurrency group and `git pull --rebase --autostash` before pushing.

## How Average Update Time Is Computed

[`okv/metrics.py`](../okv/metrics.py) distinguishes strictly between **observed** and **stated** update intervals:

- **`observed`:** Computed whenever a repository has **≥ 2 distinct snapshot dates** gathered from:
  - Kiwix directory multi-snapshot listings (`history_dates`)
  - GitHub Releases API multi-release history (`github_release` & `github_release_asset`)
  - Protomaps `builds.json` multi-build dates
  - Organic Maps mirror dated directories (`omaps`)
  - `previous_snapshots_seen` in `catalog.yaml`
  - Every new snapshot accumulated by daily CI runs in `status/history.json`
  - Reports exact **mean (`avg_update_days`)**, **median**, **min**, **max**, interval count, estimated **next expected release date**, and **cycle progress %**.
  - Deduplicates ≤ 4-day timezone/build-finish offsets on non-daily releases so a single static release is never misreported as updating every 1 day.
- **`stated`:** Shown with `~` and `(est)` when only 1 snapshot has been observed so far, derived from the publisher's stated cadence (e.g. `Monthly` → `~30 d (est)`).
- **`frozen`:** Discontinued archives such as the final CIA World Factbook edition.

## Enabling GitHub Pages (One-Time Repo Setting)

1. Open **Settings → Pages** in your GitHub repository.
2. Under **Build and deployment → Source**, select **GitHub Actions**.
3. Trigger **Deploy GitHub Pages** (or push to `main`).
4. The live dashboard, category browser, zero-install fallback search, PDF/PNG exporter, and average update velocity charts publish automatically to:
   `https://<owner>.github.io/offline-knowledge-vault/`

## Publishing Standalone Windows & Linux Releases

Tag a release to trigger [`.github/workflows/release.yml`](../.github/workflows/release.yml) (or trigger manually via `workflow_dispatch`):

```bash
git tag -a v2.0.0 -m "Release v2.0.0"
git push origin v2.0.0
```

GitHub Actions builds and smoke-tests:
- `okv-windows-x86_64.exe` & `okv-app-windows-x86_64.exe`
- `okv-linux-x86_64` & `okv-app-linux-x86_64`
- `okv-portable-starter-win-linux.zip` (both OS binaries + `vault.db` + `index.html` fallback + launchers)
- `SHA256SUMS.txt`
