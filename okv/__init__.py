"""Offline Knowledge Vault (okv) — cross-platform toolkit, database, AI harness & web app."""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

__version__ = "2.0.0"
REPO_SLUG = "maximusmaximus/offline-knowledge-vault"
REPO_URL = f"https://github.com/{REPO_SLUG}"
PAGES_URL = "https://maximusmaximus.github.io/offline-knowledge-vault/"
RAW_BASE_URL = f"https://raw.githubusercontent.com/{REPO_SLUG}/main"
UA = f"offline-knowledge-vault/{__version__} (+{REPO_URL})"

STATE_FILE = ".okv-state.json"
MANIFEST_FILE = ".okv-manifest.json"
DEFAULT_DB_NAME = "vault.db"
DEFAULT_VECTOR_DB_NAME = "vault_vectors.sqlite"

TIERS = [2, 64, 256, 1000, 4000, 8000]
KIT_ALIASES = {
    "2": 2, "2gb": 2, "2g": 2,
    "64": 64, "64gb": 64, "64g": 64,
    "256": 256, "256gb": 256, "256g": 256,
    "1000": 1000, "1tb": 1000, "1t": 1000,
    "4000": 4000, "4tb": 4000, "4t": 4000,
    "8000": 8000, "8tb": 8000, "8t": 8000,
}
KIT_CAPACITY_BYTES = {2: 2_000_000_000}  # decimal GB for the 2 GB grab-and-go stick
TIER_LABEL = {2: "2G", 64: "64G", 256: "256G", 1000: "1T", 4000: "4T", 8000: "8T"}

CATEGORY_TITLES = {
    "reference": "Encyclopedias & reference",
    "language": "Dictionaries & language",
    "maps": "Maps & geodata",
    "books": "Books & literature",
    "education": "Education",
    "medical": "Medical",
    "survival": "Practical, survival & repair",
    "tech": "Q&A, programming & sysadmin",
    "software": "Software you need offline",
    "ai": "Offline AI & harnesses",
    "science": "Science",
}

KIT_TEXT = {
    2: (
        "Grab-and-go kit - 2 GB (USB stick / microSD / phone)",
        "The smallest complete offline kit: Wikipedia top ~50k articles (intro), medicine subset, "
        "Wikivoyage & Simple English Wiktionary without images, first-aid, water, food preservation, "
        "knots, camping & repair guides, an example Organic Maps region, Android APKs, "
        "PLUS a compact Gemma 3 270M GGUF offline AI model and both Windows & Linux llama.cpp + kiwix-tools runtimes.",
    ),
    64: (
        "Pocket kit - 64 GB (phone / microSD / USB stick)",
        "Intro-only full Wikipedia plus every high-value medical, survival, repair & how-to collection, "
        "regional maps, Windows & Linux reader/map/AI runtimes, and Qwen 3.5 2B GGUF offline AI.",
    ),
    256: (
        "Household kit - 256 GB",
        "Full English Wikipedia with images, Wiktionary, Wikimedia sister projects, open textbooks, "
        "practical Stack Exchange sites, field manuals, regional maps, cross-platform runtimes, "
        "and Qwen 3.5 4B + Gemma 4 E2B GGUF local AI models.",
    ),
    1000: (
        "Library kit - 1 TB",
        "Adds all of Project Gutenberg, Stack Overflow, Khan Academy (Kolibri), whole-planet vector basemap, "
        "continent-scale OSM data, and the full offline AI model suite.",
    ),
    4000: (
        "Archive kit - 4 TB+",
        "Adds raw data for rebuilding everything: OSM planet, Wikidata, the enwiki XML dump, global terrain, "
        "planet geocoder, TED, Survivor Library, and every remaining large ZIM.",
    ),
    8000: (
        "Expedition Vault kit - 8 TB",
        "Complete multi-terabyte civilization & AI vault: all 4 TB archives plus Copernicus 30 m global DEM, "
        "full Debian offline package mirror, all Geofabrik continents, T.REX ARMS Field Manual Vault (all formats: "
        "ZIM + Markdown + PDFs + EPUBs), PirateFace Top-5 Stock & Top-5 Uncensored GGUFs, Hermes Agent + offline "
        "image search (SigLIP2) & local image generation (FLUX.3 Klein, FLUX.2 Klein, Z-Image-Turbo, Qwen-Image-2.1), "
        "visual/medical/STEM video ZIMs, multilingual Wikipedias, and Linux/recovery ISOs.",
    ),
}


def is_frozen() -> bool:
    """Return True when running from a PyInstaller standalone executable."""
    return bool(getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"))


def bundle_root() -> Path:
    """Directory holding bundled read-only resources (web assets, fallback catalog)."""
    if is_frozen():
        return Path(sys._MEIPASS)  # type: ignore[attr-defined]
    return Path(__file__).resolve().parent.parent


def find_root() -> Path:
    """Locate the active OKV root directory (env override, cwd/exe dir with catalog.yaml, or bundle)."""
    env = os.environ.get("OKV_ROOT")
    if env:
        p = Path(env).expanduser().resolve()
        if p.exists():
            return p
    if is_frozen():
        exe_dir = Path(sys.executable).resolve().parent
        for cand in (exe_dir, exe_dir.parent, Path.cwd()):
            if (cand / "catalog.yaml").exists():
                return cand
        return bundle_root()
    repo_root = Path(__file__).resolve().parent.parent
    if (repo_root / "catalog.yaml").exists():
        return repo_root
    if (Path.cwd() / "catalog.yaml").exists():
        return Path.cwd().resolve()
    return repo_root


def web_dir() -> Path:
    """Return path to the bundled web UI assets."""
    if is_frozen():
        cand = Path(sys._MEIPASS) / "okv" / "web"  # type: ignore[attr-defined]
        if cand.exists():
            return cand
    return Path(__file__).resolve().parent / "web"


def config_dir() -> Path:
    """Return per-user writable configuration directory (Windows, macOS & Linux)."""
    env = os.environ.get("OKV_CONFIG_DIR")
    if env:
        p = Path(env).expanduser()
    elif sys.platform == "win32":
        base = os.environ.get("LOCALAPPDATA") or os.environ.get("APPDATA") or str(Path.home())
        p = Path(base) / "OfflineKnowledgeVault"
    elif sys.platform == "darwin":
        p = Path.home() / "Library" / "Application Support" / "OfflineKnowledgeVault"
    else:
        base = os.environ.get("XDG_CONFIG_HOME") or str(Path.home() / ".config")
        p = Path(base) / "offline-knowledge-vault"
    p.mkdir(parents=True, exist_ok=True)
    return p


def load_user_config() -> dict:
    """Load persistent user config (known drives, preferred browser, auto-sync, first-run flag)."""
    cfg_path = config_dir() / "config.json"
    default = {
        "first_run_complete": False,
        "active_vault": None,
        "known_vaults": [],
        "auto_update_on_plugin": True,
        "preferred_browser": "default",
        "search_mode": "auto",  # auto | db | direct
        "theme": "dark",
        "port": 8765,
        "remote_catalog_sync": True,
        "ai_port": 8089,
        "kiwix_port": 8080,
    }
    if cfg_path.exists():
        try:
            data = json.loads(cfg_path.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                default.update(data)
        except Exception:
            pass
    return default


def save_user_config(cfg: dict) -> Path:
    """Atomically persist user config."""
    cfg_path = config_dir() / "config.json"
    tmp = cfg_path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(cfg, indent=2, sort_keys=True), encoding="utf-8")
    os.replace(tmp, cfg_path)
    return cfg_path


def kit_name(t: int) -> str:
    return f"{t} GB" if t < 1000 else f"{t // 1000} TB"


def human_bytes(nbytes: float | int | None, *, binary: bool = False) -> str:
    """Format byte counts clearly."""
    if nbytes is None:
        return "?"
    val = float(nbytes)
    step = 1024.0 if binary else 1000.0
    units = ["B", "KiB", "MiB", "GiB", "TiB"] if binary else ["B", "KB", "MB", "GB", "TB"]
    for unit in units:
        if abs(val) < step or unit == units[-1]:
            return f"{int(val)} B" if unit == "B" else f"{val:.1f} {unit}"
        val /= step
    return f"{val:.1f} {units[-1]}"


def entry_bytes(e: dict) -> float | None:
    """Exact bytes when recorded (size_bytes); otherwise size_gb converted from GiB."""
    if e.get("size_bytes"):
        return float(e["size_bytes"])
    if e.get("size_gb") is not None:
        return float(e["size_gb"]) * (1024 ** 3)
    return None
