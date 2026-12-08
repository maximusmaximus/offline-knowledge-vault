# Storage & hardware for a long offline period

## Drives
- **Two copies minimum, on different media, stored apart.** Example: an internal/USB SSD you use, plus an HDD backup kept in another room or building.
- **Sizing** (`okv.py plan`): 2 GB kit → a 2 GB stick (1.553 GB used, ~0.44 GB free). 64 GB kit → 128 GB card or stick. 256 GB kit → 512 GB SSD. 1 TB kit → 2 TB drive. 4 TB kit → 4 TB+ (two of them for redundancy). Real drives show ~7% less than the label (GB vs GiB), and you need headroom for updates (old and new snapshot side by side).
- **Filesystem:** ext4 or XFS on Linux-only drives. **exFAT** for drives shared with Windows/macOS. FAT32 can't hold files over 4 GB, and many ZIMs are bigger. ZFS or btrfs add checksumming and self-healing scrubs on a server.
- **Unpowered SSDs can lose charge over long periods.** Power them up every few months. HDDs tolerate shelf storage better but dislike shocks. Optical (M-DISC Blu-ray) suits a small "core" set that has to survive decades.
- **Verify regularly:** `okv.py verify --dest /vault`. Keep the `.okv-state.json` hashes on both copies.

## Serving hardware
- **Raspberry Pi 4/5 (4–8 GB) + USB SSD:** Runs kiwix-serve for a household on ~5 W, plus Kolibri and pmtiles serve. Use the aarch64 kiwix-tools build.
- **Old laptop:** Built-in UPS (the battery) and a screen. The simplest good option.
- **Power:** A small solar panel + battery bank (a 100 W panel and 12 V LiFePO4 easily run a Pi). Energypedia, Appropedia and Low-tech Magazine in the vault cover the details.
- **Phones/tablets with SD slots:** Kiwix + Organic Maps/OsmAnd make each device self-sufficient.

## Software to keep (all in the catalog's `software` category)
Kiwix (desktop/Android/tools), Organic Maps/CoMaps/OsmAnd APKs, Kolibri, pmtiles, Stellarium, Ollama/llama.cpp, Calibre, Recoll, OpenCPN, VLC (for video ZIM fallbacks), 7-Zip, and a Linux install ISO (Debian DVD-1) with a filtered apt mirror if you can spare the space.
