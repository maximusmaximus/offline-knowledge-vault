"""Zero-dependency Multimodal Vector Database (Images + Relevant Text + Audio) for OKV.

Designed to work 100% offline on ANY hardware — including low-RAM / CPU-only machines
that cannot run agentic LLMs — with ZERO external Python dependencies beyond stdlib,
while automatically surfacing & upgrading to SigLIP2 ONNX neural embeddings whenever
`onnxruntime` + `numpy` + `Pillow` + SigLIP2 weights are available.

Core capabilities:
  1. Built-in 256-dim L2-normalized Dense Semantic Vector Encoder (`okv-dense-256`):
     - Combines word tokens, light stems, character 3/4-grams, and a curated offline
       cross-domain concept graph (medical/trauma, mushrooms/mycology, herbs/botany,
       birds/ornithology, trees/forestry, animal processing/homesteading, indigenous
       ethnobotany, automotive/car repair, solar/water/radio, 3D/CAD, space/art/STEM,
       and audio/languages).
     - Enables true semantic / concept-level cosine similarity even when exact keywords
       differ (e.g. "toadstool" -> mushrooms/fungi, "car brake" -> automotive manual,
       "hemorrhage" -> bleeding/wound care, "birdsong" -> avian audio & field guides).
  2. Unified SQLite Vector Store inside `vault.db`:
     - Populates existing `vault_images_vec` (`image_id, model_id, dim, vector_blob`)
       for EVERY local image, synced visual archive, 3D texture/render, generated image,
       and cached Kiwix ZIM illustration.
     - Populates `vault_text_vec` + `vault_text_vec_fts` for EVERY text & audio source:
       catalog entries, Hesperian Health Guides (2,176 chapters + clinical text), OpenStax
       textbooks, WHO EML PDFs, Field Manual Vault (6,472 manuals), Curated Illustrated
       Field Guides & Popular Car Manuals, Archive.org Package B books, Bulk Science/GIS,
       3D models, Local Vault Docs, and Offline Audio Library tracks.
  3. Zero-LLM Multimodal Search (`vector_search_multimodal`):
     - Hybrid Dense Vector Cosine + FTS5 BM25 (Reciprocal Rank Fusion) in <50 ms.
     - Returns matched **Images** paired directly with **Relevant Text** passages/manuals
       AND matching **Audio ("Hear")** tracks + a concise `spoken_summary` ready for
       offline Piper TTS read-aloud (`/api/voice/speak`).
"""
from __future__ import annotations

import array
import contextlib
import csv
import datetime as dt
import hashlib
import io
import json
import math
import operator
import os
import re
import socket
import sqlite3
import struct
import time
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path
from typing import Any

from . import DEFAULT_DB_NAME, DEFAULT_VECTOR_DB_NAME, find_root, human_bytes
from .catalog import load_catalog
from .image_search import (
    IMAGE_EXTS,
    IMAGE_INDEX_SCHEMA,
    ImageSearchIndex,
    SKIP_DIR_NAMES,
    _extract_kiwix_images_for_query,
    _mime_for_path,
    _read_image_dimensions,
    detect_siglip2_status,
)

VECTOR_DIM = 256
VECTOR_MODEL_ID = "okv-dense-256"

# Extended directory skips for fast vault-wide image scans (avoids non-image bloat dirs)
_EXTRA_IMAGE_SKIP_DIRS = {
    "pypi-github-dev-vault",
    "os",
    "maps",
    "zim",
    "audio",
    "fsi-audio",
    "librivox",
    "classical-pd",
    "great78",
    "objaverse",  # .glb binaries only (indexed in vault_text_vec via .okv-3d-state.json)
    "smithsonian-3d",
    "voice_out",
    "exports",
    "hermes",
    "agents",
    "skills",
    "android",
    "packages",
}

VECTOR_SCHEMA = """
CREATE TABLE IF NOT EXISTS vault_text_vec (
    doc_id TEXT PRIMARY KEY,
    source_kind TEXT NOT NULL,
    collection TEXT DEFAULT '',
    title TEXT NOT NULL,
    snippet TEXT DEFAULT '',
    rel_path TEXT DEFAULT '',
    url TEXT DEFAULT '',
    tags TEXT DEFAULT '',
    license TEXT DEFAULT '',
    size_human TEXT DEFAULT '',
    model_id TEXT NOT NULL,
    dim INTEGER NOT NULL,
    vector_blob BLOB NOT NULL,
    indexed_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_vtv_source ON vault_text_vec(source_kind);
CREATE INDEX IF NOT EXISTS idx_vtv_collection ON vault_text_vec(collection);

CREATE VIRTUAL TABLE IF NOT EXISTS vault_text_vec_fts USING fts5(
    doc_id UNINDEXED,
    title,
    snippet,
    tags,
    collection,
    rel_path,
    tokenize='porter unicode61'
);

CREATE TABLE IF NOT EXISTS vault_vector_meta (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
"""

# Curated cross-domain semantic concept clusters for zero-dependency vector retrieval.
# Any query or document token in a cluster projects shared concept weight into the vector space.
CONCEPT_CLUSTERS: dict[str, tuple[str, ...]] = {
    "med_trauma": (
        "bleed", "bleeding", "hemorrhage", "haemorrhage", "blood", "wound", "laceration",
        "tourniquet", "trauma", "bandage", "gauze", "suture", "stitches", "shock",
        "fracture", "splint", "dislocation", "burn", "burns", "cpr", "airway",
        "firstaid", "triage", "dressing", "compress", "amputation",
    ),
    "med_clinical": (
        "infection", "fever", "antibiotic", "antiseptic", "malaria", "diarrhea", "diarrhoea",
        "dehydration", "ors", "cholera", "sepsis", "vaccine", "childbirth", "midwife",
        "midwifery", "obstetric", "pregnancy", "labor", "labour", "hesperian", "doctor",
        "medicine", "medical", "medicines", "eml", "symptom", "dosage", "clinic", "health",
        "dentist", "dental", "tooth", "skin", "rash", "dermatology", "poison", "venom",
        "snakebite", "rabies", "tetanus", "sanitation", "hygiene",
    ),
    "mycology": (
        "mushroom", "mushrooms", "fungi", "fungus", "fungal", "toadstool", "mycology",
        "amanita", "morel", "chanterelle", "bolete", "boletus", "shiitake",
        "puffball", "polypore", "spore", "spores", "gill", "gills", "mycelium", "lichen",
        "agaric", "russula", "lactarius", "truffle",
    ),
    "botany_herbs": (
        "herb", "herbs", "herbal", "herbalism", "medicinal", "plant", "plants", "botany",
        "botanical", "flora", "materia", "medica", "apothecary", "tincture", "poultice",
        "salve", "infusion", "decoction", "tisane", "forage", "foraging", "edible",
        "wildflower", "wildflowers", "weed", "weeds", "root", "roots", "leaf", "leaves",
        "flower", "flowers", "seed", "seeds", "berry", "berries", "yarrow", "chamomile",
        "elderberry", "comfrey", "plantain", "dandelion", "nettle", "echinacea",
        "calendula", "ginseng", "mullein", "mugwort", "thyme", "rosemary", "sage", "mint",
        "garlic", "ginger", "turmeric", "aloe",
    ),
    "ornithology": (
        "bird", "birds", "avian", "ornithology", "audubon", "plumage", "feather", "feathers",
        "wing", "wings", "beak", "nest", "raptor", "owl", "hawk", "eagle", "falcon",
        "duck", "goose", "waterfowl", "songbird", "warbler", "sparrow", "finch", "thrush",
        "robin", "crow", "raven", "jay", "heron", "woodpecker", "hummingbird", "gull",
        "birdsong", "xenocanto", "chirp",
    ),
    "forestry_trees": (
        "tree", "trees", "forest", "forestry", "timber", "wood", "woodland", "bark",
        "conifer", "conifers", "pine", "oak", "maple", "birch", "cedar", "spruce", "fir",
        "hemlock", "ash", "elm", "walnut", "hickory", "chestnut", "aspen", "poplar",
        "dendrology", "silviculture", "orchard", "graft", "grafting", "pruning", "lumber",
        "sawmill", "acorn", "pinecone", "canopy", "foliage", "shrub", "shrubs",
    ),
    "animal_homestead": (
        "butcher", "butchering", "butchery", "slaughter", "slaughtering", "carcass", "meat",
        "venison", "deer", "elk", "pork", "hog", "swine", "beef", "cattle", "poultry",
        "chicken", "turkey", "rabbit", "fish", "fillet", "skinning",
        "curing", "smoke", "smoking", "smokehouse", "sausage", "jerky", "pemmican", "hide",
        "tanning", "leather", "rawhide", "tallow", "lard", "homestead", "homesteading",
        "canning", "preserve", "preservation", "pickle", "pickling", "ferment", "fermentation",
        "dairy", "cheese", "cheesemaking", "butter", "milk", "beekeeping", "apiary", "honey",
        "livestock", "goat", "sheep", "pig", "cow", "farm", "farming", "agriculture",
        "garden", "gardening", "compost", "soil", "crop", "crops", "harvest", "irrigation",
        "permaculture",
    ),
    "indigenous_skills": (
        "indigenous", "tribal", "aboriginal", "traditional", "ethnobotany",
        "ethnology", "bushcraft", "primitive", "basketry", "basket", "weaving", "loom",
        "flint", "knapping", "arrowhead", "cordage", "sinew", "pottery", "clay", "kiln",
        "tracking", "snare", "trap", "trapping", "wigwam", "tipi", "canoe",
        "firecraft", "bowdrill", "moccasin", "ancestral",
    ),
    "automotive": (
        "car", "cars", "auto", "automotive", "vehicle", "vehicles", "automobile", "engine",
        "motor", "brake", "brakes", "caliper", "rotor", "transmission",
        "gearbox", "clutch", "alternator", "starter", "ignition", "carburetor", "carburettor",
        "injector", "fuel", "spark", "timing", "belt", "suspension",
        "strut", "steering", "axle", "differential", "exhaust", "muffler", "radiator",
        "coolant", "thermostat", "gasket", "piston", "cylinder", "valve", "obd",
        "diagnostic", "mechanic", "chassis", "workshop", "service",
        "honda", "civic", "accord", "crv", "toyota", "camry", "corolla", "tacoma", "rav4",
        "ford", "mustang", "f150", "ranger", "chevrolet", "chevy", "silverado", "jeep",
        "wrangler", "cherokee", "subaru", "outback", "impreza", "forester", "volkswagen",
        "vw", "beetle", "golf", "nissan", "dodge", "truck", "diesel", "tractor",
        "motorcycle", "haynes", "chilton",
    ),
    "energy_solar": (
        "solar", "photovoltaic", "pv", "panel", "panels", "battery", "batteries", "lifepo4",
        "lithium", "leadacid", "inverter", "mppt", "controller", "generator",
        "wind", "turbine", "hydro", "microhydro", "electricity", "electrical", "wiring",
        "voltage", "amp", "watt", "kwh", "offgrid", "biogas", "woodgas",
        "methane", "stirling", "dynamo", "homeassistant", "zigbee", "mqtt",
    ),
    "water_sanitation": (
        "water", "purify", "purification", "filter", "filtration", "boil", "boiling",
        "chlorine", "chlorinate", "bleach", "sodis", "biosand", "ceramic", "distill",
        "distillation", "well", "borehole", "pump", "rainwater", "catchment",
        "cistern", "latrine", "composting", "greywater", "sewage", "aquifer", "watershed",
    ),
    "radio_comms": (
        "radio", "ham", "amateur", "hf", "vhf", "uhf", "shortwave", "antenna", "dipole",
        "yagi", "sdr", "rtlsdr", "meshtastic", "lora", "morse", "cw", "repeater",
        "transceiver", "walkie", "baofeng", "frequency", "spectrum", "propagation",
        "comms", "communications", "aprs", "winlink",
    ),
    "maps_gis": (
        "map", "maps", "topo", "topographic", "terrain", "elevation", "contour", "dem",
        "compass", "azimuth", "bearing", "navigation", "orienteering", "gps", "gis",
        "qgis", "osm", "openstreetmap", "chart", "nautical", "marine", "hydrography",
        "trail", "geology", "quadrangle", "usgs", "copernicus", "latitude", "longitude",
    ),
    "cad_3d": (
        "3d", "stl", "glb", "gltf", "obj", "mesh", "cad", "slicer", "freecad", "kicad",
        "openscad", "bosl2", "orcaslicer", "prusaslicer", "printer", "printing", "filament",
        "pla", "petg", "gear", "bracket", "hinge", "enclosure", "blueprint", "polyhaven",
        "smithsonian", "objaverse", "thingi10k", "texture", "textures", "hdri", "pbr",
        "material", "furniture",
    ),
    "electronics": (
        "electronics", "electronic", "circuit", "circuits", "schematic", "pcb", "resistor",
        "capacitor", "inductor", "transistor", "diode", "mosfet", "microcontroller",
        "arduino", "esp32", "raspberry", "solder", "soldering", "multimeter", "oscilloscope",
        "amplifier", "rectifier", "transformer", "relay", "sensor", "datasheet", "ifixit",
        "laptop", "appliance", "bitsavers",
    ),
    "astronomy_space": (
        "space", "nasa", "astronomy", "telescope", "galaxy", "galaxies", "nebula", "star",
        "stars", "constellation", "planet", "planets", "mars", "moon", "lunar", "apollo",
        "jwst", "webb", "hubble", "satellite", "orbit", "rocket", "launch", "eclipse",
        "comet", "asteroid", "cosmos", "astrophysics", "apod",
    ),
    "art_museum": (
        "art", "painting", "paintings", "artwork", "museum", "museums", "sculpture",
        "portrait", "landscape", "engraving", "lithograph", "etching", "illustration",
        "illustrations", "plate", "plates", "watercolor", "drawing", "sketch", "canvas",
        "architecture", "artifact", "manuscript", "cleveland",
        "chicago", "wikimedia", "commons", "photograph", "photo",
    ),
    "science_stem": (
        "science", "scientific", "physics", "chemistry", "chemical", "biology", "biological",
        "mathematics", "math", "calculus", "algebra", "geometry", "statistics", "genetics",
        "dna", "evolution", "ecology", "anatomy", "physiology", "microbiology", "cell",
        "thermodynamics", "mechanics", "optics", "quantum", "openstax", "arxiv", "pubmed",
        "mit", "course", "textbook", "engineering", "structural", "civil",
    ),
    "audio_language": (
        "audio", "audiobook", "audiobooks", "librivox", "music", "classical", "symphony",
        "concerto", "sonata", "piano", "violin", "orchestra", "song", "songs", "recording",
        "recordings", "78rpm", "language", "languages", "fsi", "spanish", "french", "german",
        "mandarin", "chinese", "arabic", "russian", "japanese", "korean", "italian",
        "portuguese", "swahili", "hindi", "lesson", "lessons", "voice", "speech", "tts",
        "piper", "whisper", "listen", "hear", "speak", "pronounce", "pronunciation",
        "broadcast", "podcast", "otr",
    ),
    "cooking_food": (
        "cook", "cooking", "culinary", "recipe", "recipes", "kitchen", "bread", "sourdough",
        "bake", "baking", "grain", "flour", "mill", "soup", "stew", "nutrition", "calorie",
        "ration", "spice", "spices", "salt", "sugar", "vinegar", "yeast", "starter",
    ),
    "survival_field": (
        "survival", "knot", "knots", "rope", "lashing", "tarp", "camp",
        "camping", "stove", "hypothermia", "heatstroke", "rescue", "evacuation",
        "disaster", "earthquake", "flood", "wildfire", "storm", "army", "marine",
        "military", "tactical", "fm", "tm", "mcwp", "afman", "ranger", "wilderness",
    ),
    "computing_os": (
        "linux", "ubuntu", "debian", "alpine", "kernel", "bash", "shell", "python", "pypi",
        "wheel", "code", "coding", "programming", "git", "docker", "server", "network",
        "ssh", "encrypt", "encryption", "crypto", "veracrypt", "keepass", "firewall",
        "recovery", "iso", "bios", "bootloader", "ventoy", "sqlite", "database",
    ),
    "trades_metalwork": (
        "blacksmith", "blacksmithing", "forging", "forge", "anvil", "welding", "weld",
        "oxyacetylene", "metallurgy", "foundry", "casting", "smelting", "lathe", "milling",
        "machining", "machinist", "toolmaking", "steel", "iron", "tempering", "quench",
        "brazing", "sheetmetal", "rivet",
    ),
    "trades_building": (
        "carpentry", "carpenter", "framing", "timber", "joinery", "masonry", "bricklaying",
        "concrete", "mortar", "plastering", "plumbing", "pipefitting", "roofing", "wiring",
        "electrician", "cabin", "adobe", "earthbag", "cob", "blueprint", "librecad",
    ),
    "veterinary_care": (
        "veterinary", "vet", "livestock", "farrier", "hoof", "udder", "mastitis",
        "calving", "lambing", "flock", "herd", "poultry", "apiary", "beekeeping", "hive",
        "honeybee", "equine", "bovine", "caprine", "ovine", "husbandry",
    ),
    "small_engines": (
        "smallengine", "chainsaw", "briggs", "stratton", "kohler", "outboard", "twostroke",
        "fourstroke", "magneto", "carburetor", "tractor", "tractors", "hydraulics", "pto",
        "generator", "diesel", "mower", "tiller",
    ),
    "crafts_chem": (
        "soapmaking", "soap", "lye", "potash", "tallow", "candle", "candles", "weaving",
        "handloom", "spinning", "sewing", "tailoring", "shoemaking", "cobbler", "charcoal",
        "biochar", "kiln", "lime", "distillation", "dyeing", "dyes",
    ),
    "maritime_nav": (
        "bowditch", "celestial", "sextant", "almanac", "seamanship", "boatbuilding",
        "sailmaking", "splicing", "rigging", "marlinespike", "opencpn", "enc", "nautical",
    ),
    "k12_education": (
        "mcguffey", "montessori", "phonics", "spelling", "arithmetic", "homeschool",
        "elementary", "primary", "kindergarten", "primer", "reader", "readers", "k12",
    ),
}

_STOP_WORDS = {
    "the", "and", "for", "with", "from", "that", "this", "into", "over", "under",
    "about", "what", "when", "where", "which", "how", "why", "who", "are", "was",
    "were", "been", "being", "have", "has", "had", "does", "did", "can", "could",
    "will", "would", "should", "may", "might", "must", "shall", "not", "but", "all",
    "any", "some", "more", "most", "other", "such", "only", "own", "same", "than",
    "too", "very", "just", "also", "then", "now", "here", "there", "out", "off",
    "show", "find", "give", "tell", "list", "get", "make", "use", "using", "via",
    "file", "files", "image", "images", "jpg", "jpeg", "png", "webp", "pdf", "epub",
    "mp3", "wav", "txt", "html", "json", "zip", "2k", "4k", "1k", "diff", "nor", "arm",
}

# Build O(1) token -> concept clusters lookup (both raw and stemmed)
def _stem_token(tok: str) -> str:
    if len(tok) <= 3:
        return tok
    if tok.endswith("ies") and len(tok) > 4:
        return tok[:-3] + "y"
    if tok.endswith("ied") and len(tok) > 4:
        return tok[:-3] + "y"
    if tok.endswith("ing") and len(tok) > 5:
        base = tok[:-3]
        if len(base) >= 3 and base[-1] == base[-2]:
            base = base[:-1]
        return base
    if tok.endswith("es") and len(tok) > 4 and tok[-3] in ("s", "x", "z", "h"):
        return tok[:-2]
    if tok.endswith("ed") and len(tok) > 4:
        return tok[:-2]
    if tok.endswith("s") and not tok.endswith("ss") and len(tok) > 3:
        return tok[:-1]
    return tok


_TOKEN_TO_CLUSTERS: dict[str, tuple[str, ...]] = {}
_tmp_clusters: dict[str, set[str]] = {}
for _cid, _words in CONCEPT_CLUSTERS.items():
    for _w in _words:
        _wl = _w.lower()
        _tmp_clusters.setdefault(_wl, set()).add(_cid)
        _st = _stem_token(_wl)
        _tmp_clusters.setdefault(_st, set()).add(_cid)
for _k, _v in _tmp_clusters.items():
    _TOKEN_TO_CLUSTERS[_k] = tuple(sorted(_v))


def _tokenize(text: str) -> list[str]:
    raw = re.findall(r"[A-Za-z0-9]{2,}", (text or "").lower())
    return [t for t in raw if t not in _STOP_WORDS]


def _project_feature(vec: list[float], key: str, weight: float, dim: int = VECTOR_DIM) -> None:
    """Project a feature deterministically into 2 signed buckets using BLAKE2b."""
    digest = hashlib.blake2b(key.encode("utf-8", "replace"), digest_size=8).digest()
    h1, h2 = struct.unpack("<II", digest)
    idx1 = h1 % dim
    sgn1 = 1.0 if (h1 & 0x80000000) == 0 else -1.0
    idx2 = h2 % dim
    sgn2 = 1.0 if (h2 & 0x80000000) == 0 else -1.0
    vec[idx1] += sgn1 * weight
    vec[idx2] += sgn2 * (weight * 0.7)


def encode_dense_vector(
    text: str,
    *,
    title: str = "",
    tags: str = "",
    dim: int = VECTOR_DIM,
) -> array.array:
    """Encode text + optional title/tags into an L2-normalized float32 vector (pure Python stdlib)."""
    vec = [0.0] * dim
    # Title & tags get stronger weighting than body/snippet text
    segments = (
        (title, 1.8),
        (tags, 1.25),
        (text, 1.0),
    )
    seen_clusters: dict[str, float] = {}
    token_counts: dict[str, float] = {}

    for seg, seg_w in segments:
        if not seg:
            continue
        toks = _tokenize(seg)
        # Cap long bodies to keep encoding O(1) fast per doc
        for tok in toks[:160]:
            # Sublinear TF damping
            prev = token_counts.get(tok, 0.0)
            if prev < 3.0:
                eff_w = seg_w / (1.0 + 0.5 * prev)
                token_counts[tok] = prev + 1.0
                _project_feature(vec, f"w:{tok}", eff_w, dim)
                st = _stem_token(tok)
                if st != tok:
                    _project_feature(vec, f"s:{st}", eff_w * 0.72, dim)
                # Character 4-grams for fuzzy/morphological matching (e.g. mycolog / carbur)
                if len(tok) >= 5:
                    for i in range(0, min(len(tok) - 3, 8)):
                        _project_feature(vec, f"g4:{tok[i:i+4]}", eff_w * 0.24, dim)
                # Concept cluster expansion
                cids = _TOKEN_TO_CLUSTERS.get(tok) or _TOKEN_TO_CLUSTERS.get(st)
                if cids:
                    for cid in cids:
                        if seg_w > seen_clusters.get(cid, 0.0):
                            seen_clusters[cid] = seg_w

    for cid, cw in seen_clusters.items():
        # Strong shared semantic axis for every matched concept cluster
        _project_feature(vec, f"c:{cid}:a", cw * 1.65, dim)
        _project_feature(vec, f"c:{cid}:b", cw * 1.25, dim)

    norm_sq = sum(x * x for x in vec)
    if norm_sq > 1e-12:
        inv = 1.0 / math.sqrt(norm_sq)
        vec = [x * inv for x in vec]
    return array.array("f", vec)


def pack_vector(vec: array.array) -> bytes:
    """Serialize float32 array to little-endian raw bytes for SQLite BLOB storage."""
    if vec.typecode != "f":
        vec = array.array("f", vec)
    if struct.pack("<f", 1.0) != array.array("f", [1.0]).tobytes():
        vec = array.array("f", vec)
        vec.byteswap()
    return vec.tobytes()


def unpack_vector(blob: bytes) -> array.array:
    """Deserialize little-endian float32 BLOB into a native Python `array('f')`."""
    arr = array.array("f")
    arr.frombytes(blob)
    if struct.pack("<f", 1.0) != array.array("f", [1.0]).tobytes():
        arr.byteswap()
    return arr


def cosine_similarity(a: array.array, b: array.array) -> float:
    """Fast C-level dot product on L2-normalized float32 arrays."""
    if len(a) != len(b) or not a:
        return 0.0
    return float(sum(map(operator.mul, a, b)))


# Lightweight in-process cache for decoded vectors keyed by (db_path, table, mtime_ns, count)
_VEC_CACHE: dict[tuple[str, str], tuple[int, int, list[tuple[str, array.array]]]] = {}
_NUMPY_CACHE: dict[tuple[str, str], tuple[int, int, list[str], Any]] = {}
_STACK_PROBE_CACHE: dict[str, tuple[float, dict[str, Any], dict[str, Any]]] = {}
_AUTO_REINDEX_LAST: dict[str, float] = {}
_LEGACY_MIGRATED_DBS: set[str] = set()
_PURE_PYTHON_SCAN_THRESHOLD = 25000


def default_vector_db_path(vault_dir: Path | None, db_path: Path | None = None) -> Path | None:
    """Return the persistent vector/image DB path (`vault_vectors.sqlite`), preserving explicit overrides."""
    if db_path is not None:
        return Path(db_path)
    if vault_dir is None:
        return None
    vp = Path(vault_dir).expanduser().resolve()
    vec_db = vp / DEFAULT_VECTOR_DB_NAME
    _migrate_legacy_vectors_if_needed(vp, vec_db)
    return vec_db


def _migrate_legacy_vectors_if_needed(vp: Path, vec_db: Path) -> None:
    """One-time copy of legacy vector/image tables from `vault.db` into persistent `vault_vectors.sqlite`."""
    key = str(vec_db)
    if key in _LEGACY_MIGRATED_DBS or vec_db.exists():
        _LEGACY_MIGRATED_DBS.add(key)
        return
    legacy_db = vp / DEFAULT_DB_NAME
    if not legacy_db.exists():
        _LEGACY_MIGRATED_DBS.add(key)
        return
    legacy_tables = (
        "vault_images",
        "vault_images_fts",
        "vault_images_vec",
        "vault_text_vec",
        "vault_text_vec_fts",
        "vault_vector_meta",
    )
    try:
        old = sqlite3.connect(str(legacy_db), timeout=5.0)
        present = {str(r[0]) for r in old.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        to_copy = [t for t in legacy_tables if t in present]
        has_rows = False
        if "vault_images_vec" in present:
            has_rows = has_rows or int(old.execute("SELECT COUNT(*) FROM vault_images_vec").fetchone()[0]) > 0
        if "vault_text_vec" in present:
            has_rows = has_rows or int(old.execute("SELECT COUNT(*) FROM vault_text_vec").fetchone()[0]) > 0
        old.close()
        if not to_copy or not has_rows:
            _LEGACY_MIGRATED_DBS.add(key)
            return
        with contextlib.closing(_connect_db(vec_db)) as dst:
            dst.execute("ATTACH DATABASE ? AS _legacy_vdb", (str(legacy_db),))
            try:
                with dst:
                    for t in to_copy:
                        cols = [str(r[1]) for r in dst.execute(f"PRAGMA _legacy_vdb.table_info({t})").fetchall()]
                        if not cols:
                            continue
                        col_csv = ", ".join(cols)
                        dst.execute(f"INSERT OR REPLACE INTO main.{t} ({col_csv}) SELECT {col_csv} FROM _legacy_vdb.{t}")
            finally:
                dst.execute("DETACH DATABASE _legacy_vdb")
    except Exception:
        pass
    _LEGACY_MIGRATED_DBS.add(key)


def _try_import_numpy() -> Any | None:
    try:
        import numpy as np  # type: ignore
        return np
    except Exception:
        return None


def _probe_siglip_and_voice(vp: Path | None) -> tuple[dict[str, Any], dict[str, Any]]:
    key = str(vp) if vp else ""
    now = time.monotonic()
    cached = _STACK_PROBE_CACHE.get(key)
    if cached and (now - cached[0]) < 60.0:
        return cached[1], cached[2]
    siglip = detect_siglip2_status(vp)
    voice_info: dict[str, Any] = {"tts_ready": False, "stt_ready": False, "default_voice": None, "piper_voices": [], "whisper_models": []}
    try:
        from .voice import discover_voice_stack
        vs = discover_voice_stack(vp)
        tts = vs.get("tts") or {}
        stt = vs.get("stt") or {}
        p_voices = tts.get("voices") or vs.get("piper_voices") or []
        w_models = stt.get("models") or vs.get("whisper_models") or []
        voice_info = {
            "tts_ready": bool(tts.get("ready") or vs.get("tts_ready")),
            "stt_ready": bool(stt.get("ready") or vs.get("stt_ready")),
            "piper_voices": [v.get("filename") for v in p_voices if isinstance(v, dict)],
            "default_voice": (p_voices[0].get("filename") if (p_voices and isinstance(p_voices[0], dict)) else None),
            "whisper_models": [m.get("filename") for m in w_models if isinstance(m, dict)],
        }
    except Exception:
        pass
    _STACK_PROBE_CACHE[key] = (now, siglip, voice_info)
    return siglip, voice_info


def _score_vectors_fast(
    qv: array.array,
    vecs: list[tuple[str, array.array]],
    *,
    min_score: float = 0.08,
) -> list[tuple[float, str]]:
    """Mathematically exact sparse-query dot product (6x-8x faster on short queries)."""
    nz = [(i, w) for i, w in enumerate(qv) if w != 0.0]
    if not nz:
        return []
    scored: list[tuple[float, str]] = []
    # Use sparse indexing when query has < 96 non-zero dims; full C-level mul otherwise
    if len(nz) < 96:
        for item_id, dv in vecs:
            sc = 0.0
            for idx, w in nz:
                sc += dv[idx] * w
            if sc >= min_score:
                scored.append((sc, item_id))
    else:
        for item_id, dv in vecs:
            sc = sum(map(operator.mul, qv, dv))
            if sc >= min_score:
                scored.append((sc, item_id))
    scored.sort(key=lambda x: x[0], reverse=True)
    return scored


def _load_cached_vectors(
    conn: sqlite3.Connection,
    db_path: Path,
    table: str,
    id_col: str,
    model_id: str = VECTOR_MODEL_ID,
    where_clause: str = "",
) -> list[tuple[str, array.array]]:
    try:
        mtime_ns = db_path.stat().st_mtime_ns
    except OSError:
        mtime_ns = 0
    extra = f" AND {where_clause}" if where_clause else ""
    cnt = int(conn.execute(f"SELECT COUNT(*) FROM {table} WHERE model_id = ?{extra}", (model_id,)).fetchone()[0])
    ckey = (str(db_path.resolve()), f"{table}:{model_id}:{where_clause}")
    cached = _VEC_CACHE.get(ckey)
    if cached and cached[0] == mtime_ns and cached[1] == cnt:
        return cached[2]
    rows = conn.execute(
        f"SELECT {id_col}, vector_blob FROM {table} WHERE model_id = ?{extra}",
        (model_id,),
    ).fetchall()
    parsed = [(str(r[0]), unpack_vector(r[1])) for r in rows if r[1]]
    _VEC_CACHE[ckey] = (mtime_ns, cnt, parsed)
    return parsed


def _fts_safe_query(query: str) -> str:
    toks = _tokenize(query)
    if not toks:
        toks = re.findall(r"[A-Za-z0-9]{2,}", (query or "").lower())
    if not toks:
        return ""
    return " OR ".join(f'"{t}"*' for t in toks[:10])


def _ensure_vector_schema(conn: sqlite3.Connection) -> None:
    conn.executescript(IMAGE_INDEX_SCHEMA)
    conn.executescript(VECTOR_SCHEMA)


def _connect_db(db_path: Path) -> sqlite3.Connection:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path), timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    _ensure_vector_schema(conn)
    return conn


def _make_id(prefix: str, key: str) -> str:
    return f"{prefix}:{hashlib.sha1(key.encode('utf-8', 'replace')).hexdigest()[:16]}"


def upsert_image_vector(
    db_path: Path,
    image_id: str,
    *,
    title: str = "",
    caption: str = "",
    tags: str = "",
    book: str = "",
    prompt: str = "",
    path_or_url: str = "",
) -> None:
    """Compute and store the dense vector for a single image record in `vault_images_vec`."""
    blob = pack_vector(
        encode_dense_vector(
            f"{caption} {prompt} {book} {path_or_url}",
            title=title,
            tags=tags,
        )
    )
    with contextlib.closing(_connect_db(db_path)) as conn:
        with conn:
            conn.execute(
                """INSERT INTO vault_images_vec (image_id, model_id, dim, vector_blob)
                   VALUES (?, ?, ?, ?)
                   ON CONFLICT(image_id) DO UPDATE SET
                     model_id=excluded.model_id,
                     dim=excluded.dim,
                     vector_blob=excluded.vector_blob""",
                (image_id, VECTOR_MODEL_ID, VECTOR_DIM, blob),
            )


def _score_vectors_for_table(
    conn: sqlite3.Connection,
    db_path: Path,
    table: str,
    fts_table: str,
    id_col: str,
    q: str,
    qv: array.array,
    *,
    where_clause: str = "",
    min_score: float = 0.08,
    top_k: int = 80,
) -> tuple[list[tuple[float, str]], dict[str, int]]:
    """Fast hybrid candidate scoring supporting 400k+ vectors with zero hard deps.

    Uses:
      1) Optional `numpy` BLAS matrix-vector dot product if installed.
      2) Pure-Python full sparse-query cosine scan when count <= 25,000.
      3) FTS5 candidate pre-filtering (top 4,000) + exact cosine rerank when count > 25,000 and no `numpy`.
    """
    extra = f" AND {where_clause}" if where_clause else ""
    try:
        mtime_ns = db_path.stat().st_mtime_ns
    except OSError:
        mtime_ns = 0
    cnt = int(conn.execute(f"SELECT COUNT(*) FROM {table} WHERE model_id = ?{extra}", (VECTOR_MODEL_ID,)).fetchone()[0])
    if cnt == 0:
        return [], {}

    # Always compute FTS5 lexical ranks first (fast O(log N))
    fts_ranks: dict[str, int] = {}
    fq = _fts_safe_query(q)
    if fq:
        weights = (
            "3.0, 2.0, 2.0, 1.5, 2.0, 0.5"
            if fts_table == "vault_images_fts"
            else "3.0, 2.0, 2.0, 1.2, 0.8"
        )
        fts_lim = max(top_k, 4000) if cnt > _PURE_PYTHON_SCAN_THRESHOLD else max(top_k, 60)
        try:
            frows = conn.execute(
                f"SELECT {id_col} FROM {fts_table} WHERE {fts_table} MATCH ? ORDER BY bm25({fts_table}, {weights}) ASC LIMIT ?",
                (fq, fts_lim),
            ).fetchall()
            for rank, r in enumerate(frows, 1):
                fts_ranks[str(r[0])] = rank
        except sqlite3.OperationalError:
            pass

    np = _try_import_numpy()
    if np is not None:
        ckey = (str(db_path.resolve()), f"{table}:{VECTOR_MODEL_ID}:{where_clause}")
        ncached = _NUMPY_CACHE.get(ckey)
        if ncached and ncached[0] == mtime_ns and ncached[1] == cnt:
            ids, mat = ncached[2], ncached[3]
        else:
            rows = conn.execute(
                f"SELECT {id_col}, vector_blob FROM {table} WHERE model_id = ?{extra}",
                (VECTOR_MODEL_ID,),
            ).fetchall()
            ids = [str(r[0]) for r in rows if r[1]]
            raw_blobs = b"".join(bytes(r[1]) for r in rows if r[1])
            if ids and raw_blobs:
                dim = len(qv)
                mat = np.frombuffer(raw_blobs, dtype=np.float32).reshape(len(ids), dim)
            else:
                mat = None
            _NUMPY_CACHE[ckey] = (mtime_ns, cnt, ids, mat)
        if ids and mat is not None:
            qarr = np.asarray(qv, dtype=np.float32)
            scores = mat @ qarr
            mask = np.flatnonzero(scores >= min_score)
            if mask.size > 0:
                if mask.size > top_k:
                    top_idx = mask[np.argpartition(-scores[mask], top_k)[:top_k]]
                else:
                    top_idx = mask
                scored_np = sorted(((float(scores[i]), ids[int(i)]) for i in top_idx), key=lambda x: x[0], reverse=True)
                return scored_np[:top_k], fts_ranks
            return [], fts_ranks

    # Pure-Python fallback: full scan for <=25k, FTS5 pre-filter + rerank for >25k (keeps queries <100 ms)
    if cnt > _PURE_PYTHON_SCAN_THRESHOLD and fts_ranks:
        cand = list(fts_ranks.keys())[:4000]
        ph = ",".join("?" for _ in cand)
        rows = conn.execute(
            f"SELECT {id_col}, vector_blob FROM {table} WHERE model_id = ? AND {id_col} IN ({ph}){extra}",
            [VECTOR_MODEL_ID, *cand],
        ).fetchall()
        vecs = [(str(r[0]), unpack_vector(r[1])) for r in rows if r[1]]
        return _score_vectors_fast(qv, vecs, min_score=min_score)[:top_k], fts_ranks

    vecs = _load_cached_vectors(conn, db_path, table, id_col, where_clause=where_clause)
    return _score_vectors_fast(qv, vecs, min_score=min_score)[:top_k], fts_ranks


def search_image_vectors(
    query: str,
    db_path: Path,
    *,
    source: str | None = None,
    book: str | None = None,
    limit: int = 12,
    min_score: float = 0.08,
) -> list[dict[str, Any]]:
    """Run hybrid Dense Vector Cosine + FTS5 BM25 image search directly against `vault_images_vec`."""
    if not db_path or not db_path.exists():
        return []
    q = (query or "").strip()
    lim = max(1, min(int(limit), 60))
    if not q:
        return []

    qv = encode_dense_vector(q, title=q)
    with contextlib.closing(_connect_db(db_path)) as conn:
        top_vec, fts_ranks = _score_vectors_for_table(
            conn, db_path, "vault_images_vec", "vault_images_fts", "image_id",
            q, qv, min_score=min_score, top_k=max(lim * 5, 60),
        )
        if not top_vec and not fts_ranks:
            return []
        vec_scores = {iid: sc for sc, iid in top_vec}

        # 3. Hybrid Reciprocal Rank Fusion + cosine score
        cand_ids = list(dict.fromkeys([iid for _, iid in top_vec] + list(fts_ranks.keys())[: max(lim * 4, 48)]))
        if not cand_ids:
            return []

        placeholders = ",".join("?" for _ in cand_ids)
        sql = f"SELECT * FROM vault_images WHERE image_id IN ({placeholders})"
        params: list[Any] = list(cand_ids)
        if source:
            sql += " AND source_kind = ?"
            params.append(source)
        if book:
            sql += " AND book LIKE ?"
            params.append(f"%{book}%")
        meta_by_id = {str(r["image_id"]): dict(r) for r in conn.execute(sql, params).fetchall()}

        # Compute combined score
        vec_rank_map = {iid: idx for idx, (_, iid) in enumerate(top_vec, 1)}
        fused: list[dict[str, Any]] = []
        for iid, rec in meta_by_id.items():
            v_sc = vec_scores.get(iid, 0.0)
            v_rrf = (1.0 / (25.0 + vec_rank_map[iid])) if iid in vec_rank_map else 0.0
            f_rrf = (1.0 / (25.0 + fts_ranks[iid])) if iid in fts_ranks else 0.0
            combined = 0.60 * v_sc + 12.0 * (0.55 * v_rrf + 0.45 * f_rrf)
            mode = "vector+fts" if (iid in vec_scores and iid in fts_ranks) else ("vector" if iid in vec_scores else "fts")
            rec["vector_score"] = round(v_sc, 4)
            rec["score"] = round(combined, 4)
            rec["match_mode"] = mode
            fused.append(rec)

        fused.sort(key=lambda r: (r["score"], r["vector_score"]), reverse=True)
        return fused[:lim]


def search_text_vectors(
    query: str,
    db_path: Path,
    *,
    source_kinds: list[str] | None = None,
    exclude_source_kinds: list[str] | None = None,
    limit: int = 12,
    min_score: float = 0.08,
) -> list[dict[str, Any]]:
    """Run hybrid Dense Vector Cosine + FTS5 BM25 search against `vault_text_vec`."""
    if not db_path or not db_path.exists():
        return []
    q = (query or "").strip()
    lim = max(1, min(int(limit), 60))
    if not q:
        return []

    qv = encode_dense_vector(q, title=q)
    where_clause = ""
    if source_kinds == ["audio"] and not exclude_source_kinds:
        where_clause = "source_kind = 'audio'"
    elif exclude_source_kinds == ["audio"] and not source_kinds:
        where_clause = "source_kind != 'audio'"
    with contextlib.closing(_connect_db(db_path)) as conn:
        top_vec, fts_ranks = _score_vectors_for_table(
            conn, db_path, "vault_text_vec", "vault_text_vec_fts", "doc_id",
            q, qv, where_clause=where_clause, min_score=min_score, top_k=max(lim * 6, 80),
        )
        if not top_vec and not fts_ranks:
            return []
        vec_scores = {did: sc for sc, did in top_vec}

        cand_ids = list(dict.fromkeys([did for _, did in top_vec] + list(fts_ranks.keys())[: max(lim * 5, 60)]))
        if not cand_ids:
            return []

        placeholders = ",".join("?" for _ in cand_ids)
        sql = (
            f"SELECT doc_id, source_kind, collection, title, snippet, rel_path, url, tags, license, size_human, indexed_at "
            f"FROM vault_text_vec WHERE doc_id IN ({placeholders})"
        )
        params: list[Any] = list(cand_ids)
        if source_kinds:
            ph2 = ",".join("?" for _ in source_kinds)
            sql += f" AND source_kind IN ({ph2})"
            params.extend(source_kinds)
        if exclude_source_kinds:
            ph3 = ",".join("?" for _ in exclude_source_kinds)
            sql += f" AND source_kind NOT IN ({ph3})"
            params.extend(exclude_source_kinds)

        meta_by_id = {str(r["doc_id"]): dict(r) for r in conn.execute(sql, params).fetchall()}
        vec_rank_map = {did: idx for idx, (_, did) in enumerate(top_vec, 1)}
        fused: list[dict[str, Any]] = []
        for did, rec in meta_by_id.items():
            v_sc = vec_scores.get(did, 0.0)
            v_rrf = (1.0 / (25.0 + vec_rank_map[did])) if did in vec_rank_map else 0.0
            f_rrf = (1.0 / (25.0 + fts_ranks[did])) if did in fts_ranks else 0.0
            # Give slight preference to full clinical/guide/book/manual content over catalog stubs
            kind_boost = 0.04 if rec.get("source_kind") in ("hesperian", "bulk", "archive_org", "field_manual", "openstax", "who_eml", "local_doc") else 0.0
            combined = 0.60 * v_sc + 12.0 * (0.55 * v_rrf + 0.45 * f_rrf) + kind_boost
            mode = "vector+fts" if (did in vec_scores and did in fts_ranks) else ("vector" if did in vec_scores else "fts")
            rec["vector_score"] = round(v_sc, 4)
            rec["score"] = round(combined, 4)
            rec["match_mode"] = mode
            fused.append(rec)

        fused.sort(key=lambda r: (r["score"], r["vector_score"]), reverse=True)
        return fused[:lim]


def _human_title_from_filename(name: str) -> str:
    stem = Path(name).stem
    # Strip trailing hash suffixes like _a8b36e4e
    stem = re.sub(r"_[0-9a-f]{8}$", "", stem, flags=re.I)
    return re.sub(r"[_\-]+", " ", stem).strip() or name


def _iter_media_state_records(vault_dir: Path, catalog_file: Path | None) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Read `.okv-media-state.json` files for all visual & audio archives without slow disk walks."""
    visual_recs: list[dict[str, Any]] = []
    audio_recs: list[dict[str, Any]] = []
    seen_dirs: set[Path] = set()
    col_meta: list[tuple[str, str, Path]] = []

    if catalog_file and catalog_file.exists():
        try:
            from .media_sync import list_media_collections
            for c in list_media_collections(catalog_file, vault_dir):
                ld = Path(c["local_dir"]) if c.get("local_dir") else None
                if ld and ld.exists():
                    col_meta.append((str(c["id"]), str(c.get("media_kind") or "image"), ld))
                    seen_dirs.add(ld.resolve())
        except Exception:
            pass

    # Also catch any ad-hoc `.okv-media-state.json` directly inside top 2 levels of vault
    for pat in ("*/.okv-media-state.json", "*/*/.okv-media-state.json"):
        for sf in vault_dir.glob(pat):
            d = sf.parent.resolve()
            if d in seen_dirs:
                continue
            seen_dirs.add(d)
            rel_parts = d.relative_to(vault_dir.resolve()).parts
            kind = "audio" if any(k in "/".join(rel_parts).lower() for k in ("audio", "language", "music", "librivox", "birdsong")) else "image"
            col_meta.append((d.name, kind, d))

    for col_id, kind, col_dir in col_meta:
        sf = col_dir / ".okv-media-state.json"
        if not sf.exists():
            continue
        try:
            state = json.loads(sf.read_text(encoding="utf-8"))
        except Exception:
            continue
        if not isinstance(state, dict):
            continue
        for key, rec in state.items():
            if not isinstance(rec, dict):
                continue
            frel = str(rec.get("file") or "").strip()
            if not frel:
                continue
            full_p = col_dir / frel
            try:
                rel_vault = str(full_p.resolve().relative_to(vault_dir.resolve())).replace("\\", "/")
            except Exception:
                rel_vault = str(Path(col_dir.name) / frel).replace("\\", "/")
            title = str(rec.get("title") or rec.get("album") or _human_title_from_filename(frel)).strip()
            desc = str(rec.get("description") or rec.get("caption") or "").strip()
            creator = str(rec.get("creator") or rec.get("artist") or "").strip()
            raw_tags = rec.get("tags") or rec.get("subjects") or rec.get("categories") or ""
            if isinstance(raw_tags, list):
                tags_str = " ".join(str(x) for x in raw_tags)
            else:
                tags_str = str(raw_tags)
            size_b = int(rec.get("size_bytes") or 0)
            lic = str(rec.get("license") or "Open / Public Domain")

            if kind == "image" and Path(frel).suffix.lower() in IMAGE_EXTS:
                visual_recs.append({
                    "source_kind": "visual_archive",
                    "path_or_url": rel_vault,
                    "title": title,
                    "caption": desc or (f"{title} — {creator}" if creator else title),
                    "tags": f"{col_id} {creator} {tags_str}".strip(),
                    "book": col_id,
                    "size_bytes": size_b,
                    "mime_type": _mime_for_path(rel_vault),
                })
            elif kind == "audio":
                audio_recs.append({
                    "doc_id": _make_id("audio", f"{col_id}:{key}"),
                    "source_kind": "audio",
                    "collection": col_id,
                    "title": title,
                    "snippet": (desc or f"{title} ({creator or 'Public Domain'})")[:420],
                    "rel_path": rel_vault,
                    "url": str(rec.get("url") or ""),
                    "tags": f"audio hear listen {col_id} {creator} {tags_str}".strip(),
                    "license": lic,
                    "size_human": human_bytes(size_b) if size_b else "",
                })
    return visual_recs, audio_recs


def _iter_polyhaven_3d_images_and_models(vault_dir: Path) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Extract richly tagged Poly Haven PBR textures/renders + all 3D models from `.okv-3d-state.json`."""
    img_recs: list[dict[str, Any]] = []
    model_recs: list[dict[str, Any]] = []
    for pat in ("*/.okv-3d-state.json", "*/*/.okv-3d-state.json", "*/*/*/.okv-3d-state.json"):
        for sf in vault_dir.glob(pat):
            col_dir = sf.parent
            col_name = col_dir.name
            try:
                state = json.loads(sf.read_text(encoding="utf-8"))
            except Exception:
                continue
            if not isinstance(state, dict):
                continue
            for key, rec in state.items():
                if not isinstance(rec, dict):
                    continue
                name = str(rec.get("name") or rec.get("title") or _human_title_from_filename(str(key))).strip()
                cats = rec.get("categories") or []
                tags = rec.get("tags") or []
                if isinstance(cats, str):
                    cats = [cats]
                if isinstance(tags, str):
                    tags = [tags]
                tag_str = " ".join(str(x) for x in [*cats, *tags, col_name, "3d", "model"])
                main_f = str(rec.get("main_file") or rec.get("file") or "")
                rel_main = ""
                if main_f:
                    try:
                        rel_main = str((col_dir / main_f).resolve().relative_to(vault_dir.resolve())).replace("\\", "/")
                    except Exception:
                        rel_main = main_f
                size_b = int(rec.get("size_bytes") or 0)
                model_recs.append({
                    "doc_id": _make_id("3d", f"{col_name}:{key}"),
                    "source_kind": "model_3d",
                    "collection": col_name,
                    "title": f"{name} (3D Model)",
                    "snippet": f"3D asset from {col_name} — categories: {', '.join(str(c) for c in cats[:6]) or 'general'}".strip(),
                    "rel_path": rel_main,
                    "url": str(rec.get("url") or ""),
                    "tags": tag_str,
                    "license": str(rec.get("license") or "CC0 / Open 3D"),
                    "size_human": human_bytes(size_b) if size_b else "",
                })
                # Index diffuse/preview texture images from Poly Haven / 3D assets with rich human metadata
                files = rec.get("files") or []
                if isinstance(files, list):
                    # Prioritize diffuse/albedo/preview images so we get visually meaningful pictures first
                    img_files = [f for f in files if isinstance(f, str) and Path(f).suffix.lower() in IMAGE_EXTS]
                    preferred = [f for f in img_files if any(k in f.lower() for k in ("diff", "albedo", "color", "preview", "thumb", "render"))]
                    chosen = preferred if preferred else img_files[:2]
                    for img_f in chosen[:4]:
                        fp = col_dir / img_f
                        if not fp.is_file():
                            continue
                        try:
                            rel_img = str(fp.resolve().relative_to(vault_dir.resolve())).replace("\\", "/")
                            sz = fp.stat().st_size
                        except OSError:
                            continue
                        if sz < 512:
                            continue
                        img_recs.append({
                            "source_kind": "model_3d_texture",
                            "path_or_url": rel_img,
                            "title": f"{name} — {Path(img_f).stem.replace('_', ' ')}",
                            "caption": f"{name} ({', '.join(str(c) for c in cats[:5])}) — 3D PBR texture/render from {col_name}",
                            "tags": f"{tag_str} texture pbr",
                            "book": col_name,
                            "size_bytes": sz,
                            "mime_type": _mime_for_path(rel_img),
                        })
    return img_recs, model_recs


def _collect_all_text_records(
    vault_dir: Path,
    catalog_file: Path | None,
    conn: sqlite3.Connection,
    *,
    max_texts: int = 40000,
) -> list[dict[str, Any]]:
    """Gather paired text records from every offline knowledge collection in the vault."""
    docs: list[dict[str, Any]] = []
    seen_ids: set[str] = set()

    def _add(rec: dict[str, Any]) -> None:
        if len(docs) >= max_texts:
            return
        did = rec["doc_id"]
        if did in seen_ids:
            return
        seen_ids.add(did)
        docs.append(rec)

    # 1. Hesperian Health Guides (pull full clinical body excerpts directly from resilience_fts.sqlite!)
    hesp_dir = vault_dir / "medical" / "hesperian-health-guides"
    hesp_fts = hesp_dir / "resilience_fts.sqlite"
    if hesp_fts.is_file():
        try:
            with contextlib.closing(sqlite3.connect(str(hesp_fts))) as hcon:
                for row in hcon.execute("SELECT item_key, book, title, rel_path, substr(body, 1, 480) FROM chapters_fts"):
                    ikey, book, title, rel_p, body = row
                    clean_body = re.sub(r"\s+", " ", str(body or "")).strip()
                    rel_vault = f"medical/hesperian-health-guides/{str(rel_p or '').lstrip('/')}"
                    _add({
                        "doc_id": _make_id("hesp", str(ikey)),
                        "source_kind": "hesperian",
                        "collection": str(book or "Hesperian Health Guides"),
                        "title": str(title or ikey),
                        "snippet": clean_body[:420],
                        "rel_path": rel_vault,
                        "url": "",
                        "tags": f"medical health hesperian clinical {book or ''}".strip(),
                        "license": "CC BY-NC-SA 4.0 (Hesperian)",
                        "size_human": "",
                    })
        except Exception:
            pass
    elif (hesp_dir / ".okv-resilience-state.json").is_file():
        try:
            st = json.loads((hesp_dir / ".okv-resilience-state.json").read_text(encoding="utf-8"))
            for ikey, rec in st.items():
                if not isinstance(rec, dict):
                    continue
                frel = str(rec.get("file") or "")
                _add({
                    "doc_id": _make_id("hesp", str(ikey)),
                    "source_kind": "hesperian",
                    "collection": str(rec.get("book") or "Hesperian"),
                    "title": str(rec.get("title") or ikey),
                    "snippet": f"{rec.get('book') or 'Hesperian Health Guide'}: {rec.get('title') or ikey}",
                    "rel_path": f"medical/hesperian-health-guides/{frel}" if frel else "",
                    "url": str(rec.get("url") or ""),
                    "tags": f"medical health hesperian {rec.get('book') or ''}",
                    "license": "CC BY-NC-SA 4.0 (Hesperian)",
                    "size_human": human_bytes(int(rec.get("size_bytes") or 0)) if rec.get("size_bytes") else "",
                })
        except Exception:
            pass

    # 2. OpenStax Textbooks & WHO Essential Medicines
    openstax_sf = vault_dir / "education" / "openstax" / ".okv-resilience-state.json"
    if openstax_sf.is_file():
        try:
            st = json.loads(openstax_sf.read_text(encoding="utf-8"))
            for slug, rec in st.items():
                if not isinstance(rec, dict):
                    continue
                title = str(rec.get("title") or slug)
                frel = str(rec.get("file") or "")
                _add({
                    "doc_id": _make_id("openstax", str(slug)),
                    "source_kind": "openstax",
                    "collection": "OpenStax CC-BY Textbooks",
                    "title": title,
                    "snippet": f"Peer-reviewed CC-BY university textbook: {title} ({slug.replace('-', ' ')})",
                    "rel_path": f"education/openstax/{frel}" if frel else "",
                    "url": str(rec.get("url") or ""),
                    "tags": f"textbook education openstax {slug.replace('-', ' ')}",
                    "license": str(rec.get("license") or "CC-BY 4.0"),
                    "size_human": human_bytes(int(rec.get("size_bytes") or 0)) if rec.get("size_bytes") else "",
                })
        except Exception:
            pass

    for who_dir in (vault_dir / "medical", vault_dir / "medical" / "who-eml"):
        if who_dir.is_dir():
            for pdf in who_dir.glob("*WHO*EML*.pdf"):
                try:
                    rel_p = str(pdf.resolve().relative_to(vault_dir.resolve())).replace("\\", "/")
                    sz = pdf.stat().st_size
                except OSError:
                    continue
                _add({
                    "doc_id": _make_id("who", rel_p),
                    "source_kind": "who_eml",
                    "collection": "WHO Essential Medicines",
                    "title": _human_title_from_filename(pdf.name),
                    "snippet": "World Health Organization Model List of Essential Medicines (adult & pediatric dosages, formulations, core drugs).",
                    "rel_path": rel_p,
                    "url": "",
                    "tags": "who eml essential medicines medical pharmacy dosage antibiotic pediatric adult",
                    "license": "CC BY-NC-SA 3.0 IGO (WHO)",
                    "size_human": human_bytes(sz),
                })

    # 3. Curated Bulk Collections (Animal Processing/Homestead, Herbs/Mushrooms, BHL Birds/Trees,
    #    Indigenous Ethnobotany, Popular Cars Repair, PMC OA, arXiv, MIT OCW, USGS Topos, DEM, PyPI)
    for pat in ("*/.okv-bulk-state.json", "*/*/.okv-bulk-state.json", "*/*/*/.okv-bulk-state.json"):
        for sf in vault_dir.glob(pat):
            col_dir = sf.parent
            col_name = col_dir.name
            try:
                st = json.loads(sf.read_text(encoding="utf-8"))
            except Exception:
                continue
            if not isinstance(st, dict):
                continue
            for key, rec in st.items():
                if not isinstance(rec, dict):
                    continue
                frel = str(rec.get("file") or "")
                try:
                    rel_p = str((col_dir / frel).resolve().relative_to(vault_dir.resolve())).replace("\\", "/") if frel else ""
                except Exception:
                    rel_p = frel
                title = str(rec.get("title") or _human_title_from_filename(frel or str(key))).strip()
                creator = str(rec.get("creator") or "").strip()
                subjs = rec.get("subjects") or rec.get("tags") or []
                subj_str = " ".join(str(s) for s in subjs) if isinstance(subjs, list) else str(subjs)
                desc = str(rec.get("description") or "").strip()
                snippet = desc[:380] if desc else f"{title}{' by ' + creator if creator else ''}{(' — ' + subj_str[:220]) if subj_str else ''}"
                sz = int(rec.get("size_bytes") or 0)
                _add({
                    "doc_id": _make_id("bulk", f"{col_name}:{key}"),
                    "source_kind": "bulk",
                    "collection": col_name,
                    "title": title,
                    "snippet": snippet[:420],
                    "rel_path": rel_p,
                    "url": str(rec.get("url") or ""),
                    "tags": f"{col_name.replace('-', ' ')} {creator} {subj_str}".strip(),
                    "license": str(rec.get("license") or "Public Domain / Open Access"),
                    "size_human": human_bytes(sz) if sz else "",
                })

    # 4. Internet Archive Package B Collections (.okv-ia-state.json)
    for pat in ("*/.okv-ia-state.json", "*/*/.okv-ia-state.json", "*/*/*/.okv-ia-state.json"):
        for sf in vault_dir.glob(pat):
            col_dir = sf.parent
            col_name = col_dir.name
            try:
                st = json.loads(sf.read_text(encoding="utf-8"))
            except Exception:
                continue
            if not isinstance(st, dict):
                continue
            for key, rec in st.items():
                if not isinstance(rec, dict):
                    continue
                frel = str(rec.get("file") or "")
                try:
                    rel_p = str((col_dir / frel).resolve().relative_to(vault_dir.resolve())).replace("\\", "/") if frel else ""
                except Exception:
                    rel_p = frel
                title = str(rec.get("title") or _human_title_from_filename(frel or str(key))).strip()
                fmt = str(rec.get("format") or "")
                sz = int(rec.get("size_bytes") or 0)
                _add({
                    "doc_id": _make_id("ia", f"{col_name}:{key}"),
                    "source_kind": "archive_org",
                    "collection": col_name,
                    "title": title,
                    "snippet": f"{title} ({col_name.replace('_', ' ')}{', ' + fmt if fmt else ''})",
                    "rel_path": rel_p,
                    "url": str(rec.get("url") or ""),
                    "tags": f"{col_name.replace('_', ' ')} {fmt} book manual pdf",
                    "license": "Public Domain (Internet Archive)",
                    "size_human": human_bytes(sz) if sz else "",
                })

    # 5. Field Manual Vault (6,472 U.S. military publications in unpacked index.csv OR directly inside FieldManualVault_MD*.zip!)
    fm_csv = vault_dir / "survival" / "field-manual-vault" / "index.csv"
    fm_rows_iter = None
    fm_rel_src = "survival/field-manual-vault/index.csv"
    if fm_csv.is_file():
        try:
            fm_rows_iter = list(csv.DictReader(io.StringIO(fm_csv.read_text(encoding="utf-8", errors="replace"), newline="")))
        except Exception:
            fm_rows_iter = None
    else:
        fm_zips = sorted(
            list((vault_dir / "survival").glob("FieldManualVault_MD*.zip"))
            + list((vault_dir / "survival" / "field-manual-vault").glob("FieldManualVault_MD*.zip"))
        )
        if fm_zips:
            zp = fm_zips[-1]
            try:
                with zipfile.ZipFile(zp, "r") as zf:
                    cand = next((n for n in zf.namelist() if n.lower().endswith("index.csv")), None)
                    if cand:
                        raw_csv = zf.read(cand).decode("utf-8", errors="replace")
                        fm_rows_iter = list(csv.DictReader(io.StringIO(raw_csv, newline="")))
                        fm_rel_src = f"{str(zp.relative_to(vault_dir)).replace(chr(92), '/')}!{cand}"
            except Exception:
                fm_rows_iter = None
    if fm_rows_iter:
        for row in fm_rows_iter:
            desig = (row.get("designation") or row.get("id") or "").strip()
            title = (row.get("title") or "").strip()
            branch = (row.get("branch") or "").strip()
            fam = (row.get("family") or "").strip()
            grp = (row.get("group") or "").strip()
            if not (desig or title):
                continue
            _add({
                "doc_id": _make_id("fm", f"{desig}:{title}"),
                "source_kind": "field_manual",
                "collection": f"Field Manual Vault ({branch or 'US'})",
                "title": f"{desig} — {title}" if desig else title,
                "snippet": f"Public-release military field manual ({branch} / {fam} / {grp}): {title}",
                "rel_path": fm_rel_src,
                "url": "",
                "tags": f"field manual survival {desig} {branch} {fam} {grp}",
                "license": "Public Domain (U.S. Gov)",
                "size_human": "",
            })

    # 6. Local Vault Docs already indexed in `vault.db` (`local_documents`, falling back to legacy `local_docs`)
    try:
        doc_conns: list[tuple[sqlite3.Connection, bool]] = []
        vdb_main = vault_dir / DEFAULT_DB_NAME
        if vdb_main.exists():
            try:
                mc = sqlite3.connect(f"file:{vdb_main}?mode=ro", uri=True, timeout=5.0)
                mc.row_factory = sqlite3.Row
                doc_conns.append((mc, True))
            except Exception:
                pass
        doc_conns.append((conn, False))
        loaded_ld = False
        for dc, should_close in doc_conns:
            try:
                tbls = {str(r[0]) for r in dc.execute("SELECT name FROM sqlite_master WHERE type='table'")}
                tname = "local_documents" if "local_documents" in tbls else ("local_docs" if "local_docs" in tbls else "")
                if not tname or loaded_ld:
                    continue
                for r in dc.execute(f"SELECT rel_path, doc_type, size_bytes, excerpt FROM {tname} LIMIT 25000"):
                    rp = str(r["rel_path"] or "")
                    if not rp:
                        continue
                    _add({
                        "doc_id": _make_id("ldoc", rp),
                        "source_kind": "local_doc",
                        "collection": Path(rp).parts[0] if Path(rp).parts else "local",
                        "title": _human_title_from_filename(Path(rp).name),
                        "snippet": re.sub(r"\s+", " ", str(r["excerpt"] or ""))[:420],
                        "rel_path": rp,
                        "url": "",
                        "tags": f"local document {r['doc_type'] or ''} {' '.join(Path(rp).parts[:-1])}",
                        "license": "Local Vault File",
                        "size_human": human_bytes(int(r["size_bytes"] or 0)) if r["size_bytes"] else "",
                    })
                loaded_ld = True
            finally:
                if should_close:
                    dc.close()
    except Exception:
        pass

    # 7. Catalog Entries (`catalog.yaml` — all 426 offline sources)
    cf = catalog_file if (catalog_file and catalog_file.exists()) else (find_root() / "catalog.yaml")
    if cf.exists():
        try:
            for e in load_catalog(cf):
                eid = str(e.get("id") or "")
                if not eid:
                    continue
                tags = e.get("tags") or []
                tag_str = " ".join(str(t) for t in tags) if isinstance(tags, list) else str(tags)
                notes = str(e.get("notes") or "").strip()
                cat = str(e.get("category") or "")
                _add({
                    "doc_id": _make_id("cat", eid),
                    "source_kind": "catalog",
                    "collection": cat,
                    "title": str(e.get("name") or eid),
                    "snippet": notes[:420],
                    "rel_path": str(e.get("folder") or ""),
                    "url": str(e.get("url") or ""),
                    "tags": f"{eid} {cat} {e.get('format') or ''} {tag_str}".strip(),
                    "license": str(e.get("license") or ""),
                    "size_human": f"~{e.get('size_gb')} GB" if e.get("size_gb") else "",
                })
        except Exception:
            pass

    # 8. Drive-Adaptive Top Open Torrents Registry (`status/torrents.json` / `torrents.yaml`)
    try:
        from .torrents import load_top_torrents
        treg = load_top_torrents(cf.parent if cf.exists() else find_root())
        for t in treg.get("torrents") or []:
            tid = str(t.get("id") or "")
            if not tid:
                continue
            tags = t.get("tags") or []
            tag_str = " ".join(str(x) for x in tags) if isinstance(tags, list) else str(tags)
            _add({
                "doc_id": _make_id("tor", tid),
                "source_kind": "torrent",
                "collection": str(t.get("category_title") or t.get("category") or "Top Torrents"),
                "title": str(t.get("name") or tid),
                "snippet": f"[Top Torrent · score {t.get('score', 0)} · {t.get('seeders', 0)} seeders · {t.get('size_human', '')}] {t.get('notes', '')}"[:420],
                "rel_path": "torrents/torrents-manifest.json",
                "url": str(t.get("magnet_uri") or t.get("torrent_url") or t.get("webseed_url") or ""),
                "tags": f"torrent magnet {tid} {t.get('category') or ''} {tag_str}".strip(),
                "license": str(t.get("license") or "Open"),
                "size_human": str(t.get("size_human") or ""),
            })
    except Exception:
        pass

    return docs


def extract_epub_illustrations(
    vault_dir: Path,
    *,
    max_books: int = 200,
    max_images_per_book: int = 6,
    max_total_images: int = 1200,
    min_bytes: int = 12_000,
) -> dict[str, Any]:
    """Zero-dependency extractor pulling real embedded illustrations from synced `.epub` books.

    Writes extracted PNG/JPG/WEBP plates into `<vault>/media/book-illustrations/<collection>/<book>/`
    alongside JSON metadata sidecars carrying parent book title, author & subjects so they are
    automatically indexed and semantically searchable in `vault_images_vec`.
    """
    vp = Path(vault_dir).expanduser().resolve()
    out_root = vp / "media" / "book-illustrations"
    manifest_path = out_root / ".okv-epub-extracted.json"
    done_books: dict[str, int] = {}
    if manifest_path.is_file():
        try:
            loaded = json.loads(manifest_path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                done_books = loaded
        except Exception:
            done_books = {}

    books_processed = 0
    images_extracted = 0
    skip_words = ("icon", "logo", "spacer", "bullet", "divider", "ornament", "barcode", "thumb")

    state_files: list[Path] = []
    for pat in ("*/.okv-bulk-state.json", "*/*/.okv-bulk-state.json", "*/*/.okv-ia-state.json", "*/*/*/.okv-ia-state.json"):
        state_files.extend(sorted(vp.glob(pat)))

    for sf in state_files:
        if books_processed >= max_books or images_extracted >= max_total_images:
            break
        col_dir = sf.parent
        col_name = col_dir.name
        try:
            state = json.loads(sf.read_text(encoding="utf-8"))
        except Exception:
            continue
        if not isinstance(state, dict):
            continue
        for key, rec in state.items():
            if books_processed >= max_books or images_extracted >= max_total_images:
                break
            if not isinstance(rec, dict):
                continue
            frel = str(rec.get("file") or "")
            if not frel.lower().endswith(".epub"):
                continue
            epub_path = col_dir / frel
            if not epub_path.is_file():
                continue
            bkey = f"{col_name}/{frel}"
            if bkey in done_books:
                continue

            book_title = str(rec.get("title") or _human_title_from_filename(epub_path.name)).strip()
            creator = str(rec.get("creator") or "").strip()
            subjs = rec.get("subjects") or []
            subj_str = " ".join(str(s) for s in subjs) if isinstance(subjs, list) else str(subjs)
            book_slug = re.sub(r"[^A-Za-z0-9_\-]+", "_", epub_path.stem)[:48].strip("_") or hashlib.sha1(bkey.encode("utf-8")).hexdigest()[:10]
            dest_dir = out_root / col_name / book_slug

            extracted_here = 0
            try:
                with zipfile.ZipFile(epub_path, "r") as zf:
                    img_infos = [
                        zi for zi in zf.infolist()
                        if not zi.is_dir()
                        and zi.file_size >= min_bytes
                        and Path(zi.filename).suffix.lower() in (".jpg", ".jpeg", ".png", ".webp")
                        and not any(sw in Path(zi.filename).name.lower() for sw in skip_words)
                    ]
                    # Prefer larger, higher-detail plates first (skip tiny decorative vignettes)
                    img_infos.sort(key=lambda zi: zi.file_size, reverse=True)
                    for idx_i, zi in enumerate(img_infos[:max_images_per_book], 1):
                        if images_extracted >= max_total_images:
                            break
                        dest_dir.mkdir(parents=True, exist_ok=True)
                        ext = Path(zi.filename).suffix.lower()
                        out_img = dest_dir / f"plate_{idx_i:02d}{ext}"
                        if not out_img.exists():
                            out_img.write_bytes(zf.read(zi.filename))
                        sc_path = out_img.with_suffix(".json")
                        if not sc_path.exists():
                            sc_path.write_text(
                                json.dumps({
                                    "title": f"{book_title} — Plate {idx_i}",
                                    "caption": f"Illustration from '{book_title}'{' by ' + creator if creator else ''} ({col_name.replace('-', ' ')}): {subj_str[:200]}",
                                    "tags": f"book illustration {col_name.replace('-', ' ')} {creator} {subj_str}".strip(),
                                    "book": book_title,
                                    "source_epub": frel,
                                }, ensure_ascii=False),
                                encoding="utf-8",
                            )
                        extracted_here += 1
                        images_extracted += 1
            except Exception:
                extracted_here = 0
            done_books[bkey] = extracted_here
            books_processed += 1

    if books_processed > 0:
        out_root.mkdir(parents=True, exist_ok=True)
        manifest_path.write_text(json.dumps(done_books, indent=2), encoding="utf-8")
    return {
        "ok": True,
        "books_scanned": books_processed,
        "images_extracted": images_extracted,
        "total_books_tracked": len(done_books),
    }


def index_vault_vectors(
    vault_dir: Path,
    *,
    db_path: Path | None = None,
    catalog_file: Path | None = None,
    kiwix_url: str | None = None,
    seed_zim_topics: list[str] | None = None,
    max_images: int = 50000,
    max_texts: int = 80000,
    extract_epub_images: bool = True,
    incremental: bool = False,
) -> dict[str, Any]:
    """Index ALL vault images AND paired text/audio knowledge into persistent `vault_vectors.sqlite`.

    Zero external Python dependencies; populates:
      - `vault_images` + `vault_images_fts` + `vault_images_vec`
      - `vault_text_vec` + `vault_text_vec_fts`
      - `vault_vector_meta`
    """
    t0 = time.perf_counter()
    vp = Path(vault_dir).expanduser().resolve()
    target_db = default_vector_db_path(vp, db_path)
    assert target_db is not None
    now = dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")

    epub_extract_info = {"books_scanned": 0, "images_extracted": 0}
    if extract_epub_images:
        try:
            epub_extract_info = extract_epub_illustrations(vp)
        except Exception:
            pass

    # 1. Gather images from fast state files first (rich metadata!)
    visual_state_imgs, audio_docs = _iter_media_state_records(vp, catalog_file)
    poly_imgs, model_3d_docs = _iter_polyhaven_3d_images_and_models(vp)

    image_batch: dict[str, dict[str, Any]] = {}
    for rec in (*visual_state_imgs, *poly_imgs):
        if len(image_batch) >= max_images:
            break
        p = str(rec.get("path_or_url") or "")
        if p and p not in image_batch:
            image_batch[p] = rec

    # 2. Fast targeted walk of local vault image directories for any standalone/generated/extracted images
    scan_roots = [
        vp / "ai" / "generated",
        vp / "media",
        vp / "images",
        vp / "visual",
        vp / "reference",
        vp / "survival",
        vp / "books",
        vp / "medical",
        vp / "science",
        vp / "software" / "polyhaven-visuals",
        vp / "software" / "3d-models",
    ]
    skip_dirs = set(SKIP_DIR_NAMES) | _EXTRA_IMAGE_SKIP_DIRS
    for sroot in scan_roots:
        if not sroot.exists() or len(image_batch) >= max_images:
            continue
        for dirpath, dirnames, filenames in os.walk(sroot):
            dirnames[:] = [d for d in dirnames if d not in skip_dirs and not d.startswith(".")]
            if len(image_batch) >= max_images:
                break
            for fn in filenames:
                if len(image_batch) >= max_images:
                    break
                ext = Path(fn).suffix.lower()
                if ext not in IMAGE_EXTS:
                    continue
                fp = Path(dirpath) / fn
                try:
                    rel = str(fp.resolve().relative_to(vp)).replace("\\", "/")
                except Exception:
                    continue
                if rel in image_batch:
                    continue
                try:
                    st = fp.stat()
                except OSError:
                    continue
                if st.st_size < 512:
                    continue
                w, h = _read_image_dimensions(fp)
                sidecar: dict[str, Any] = {}
                sc_path = fp.with_suffix(".json")
                if sc_path.is_file():
                    try:
                        sidecar = json.loads(sc_path.read_text(encoding="utf-8"))
                    except Exception:
                        pass
                src_kind = (
                    "generated" if rel.startswith("ai/generated/")
                    else ("field_manual" if "field-manual" in rel else "local")
                )
                parent_tags = " ".join(Path(rel).parts[:-1]).replace("-", " ").replace("_", " ")
                title = str(sidecar.get("title") or _human_title_from_filename(fn))
                caption = str(sidecar.get("caption") or sidecar.get("prompt") or f"{title} ({parent_tags})")
                image_batch[rel] = {
                    "source_kind": src_kind,
                    "path_or_url": rel,
                    "title": title,
                    "caption": caption,
                    "tags": f"{parent_tags} {sidecar.get('tags', '')}".strip(),
                    "book": str(sidecar.get("book") or (Path(rel).parts[0] if Path(rel).parts else "")),
                    "width": w,
                    "height": h,
                    "size_bytes": st.st_size,
                    "mime_type": _mime_for_path(rel),
                    "model_used": str(sidecar.get("model_id") or sidecar.get("model_used") or ""),
                    "prompt": str(sidecar.get("prompt") or ""),
                }

    # 3. Optional Kiwix ZIM illustration seeding (caches real ZIM illustrations + vectors)
    zim_seeded = 0
    if kiwix_url and seed_zim_topics:
        for topic in seed_zim_topics[:20]:
            if len(image_batch) >= max_images:
                break
            for img in _extract_kiwix_images_for_query(kiwix_url, topic, vault_dir=vp, limit=4, max_articles=2):
                p = str(img.get("path_or_url") or "")
                if p and p not in image_batch:
                    image_batch[p] = img
                    zim_seeded += 1

    # 4. Write all images + vectors in a single fast SQLite transaction
    with contextlib.closing(_connect_db(target_db)) as conn:
        img_rows: list[tuple[Any, ...]] = []
        img_fts_rows: list[tuple[Any, ...]] = []
        img_vec_rows: list[tuple[Any, ...]] = []

        for rel_or_url, rec in image_batch.items():
            iid = rec.get("image_id") or hashlib.sha1(f"{rec.get('source_kind','local')}:{rel_or_url}".encode("utf-8")).hexdigest()[:20]
            title = str(rec.get("title") or "")
            caption = str(rec.get("caption") or "")
            tags = str(rec.get("tags") or "")
            book = str(rec.get("book") or "")
            prompt = str(rec.get("prompt") or "")
            vec_blob = pack_vector(
                encode_dense_vector(f"{caption} {prompt} {book} {rel_or_url}", title=title, tags=tags)
            )
            img_rows.append((
                iid,
                str(rec.get("source_kind") or "local"),
                rel_or_url,
                str(rec.get("article_url") or ""),
                title,
                caption,
                tags,
                book,
                int(rec.get("width") or 0),
                int(rec.get("height") or 0),
                int(rec.get("size_bytes") or 0),
                str(rec.get("mime_type") or _mime_for_path(rel_or_url)),
                str(rec.get("sha256") or ""),
                str(rec.get("model_used") or ""),
                prompt,
                now,
            ))
            img_fts_rows.append((iid, title, caption, tags, book, prompt, rel_or_url))
            img_vec_rows.append((iid, VECTOR_MODEL_ID, VECTOR_DIM, vec_blob))

        with conn:
            if img_rows:
                conn.executemany(
                    """INSERT INTO vault_images (
                           image_id, source_kind, path_or_url, article_url, title, caption, tags, book,
                           width, height, size_bytes, mime_type, sha256, model_used, prompt, indexed_at
                       ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                       ON CONFLICT(image_id) DO UPDATE SET
                           title=excluded.title,
                           caption=excluded.caption,
                           tags=excluded.tags,
                           book=excluded.book,
                           width=COALESCE(NULLIF(excluded.width,0), vault_images.width),
                           height=COALESCE(NULLIF(excluded.height,0), vault_images.height),
                           size_bytes=COALESCE(NULLIF(excluded.size_bytes,0), vault_images.size_bytes),
                           indexed_at=excluded.indexed_at""",
                    img_rows,
                )
                # Refresh FTS rows for touched images
                conn.executemany("DELETE FROM vault_images_fts WHERE image_id = ?", [(r[0],) for r in img_fts_rows])
                conn.executemany(
                    """INSERT INTO vault_images_fts (image_id, title, caption, tags, book, prompt, path_or_url)
                       VALUES (?, ?, ?, ?, ?, ?, ?)""",
                    img_fts_rows,
                )
                conn.executemany(
                    """INSERT INTO vault_images_vec (image_id, model_id, dim, vector_blob)
                       VALUES (?, ?, ?, ?)
                       ON CONFLICT(image_id) DO UPDATE SET
                         model_id=excluded.model_id,
                         dim=excluded.dim,
                         vector_blob=excluded.vector_blob""",
                    img_vec_rows,
                )

            # Backfill vectors for ANY pre-existing `vault_images` rows (e.g., cached Kiwix ZIM hits)
            missing_rows = conn.execute(
                """SELECT v.image_id, v.title, v.caption, v.tags, v.book, v.prompt, v.path_or_url
                   FROM vault_images v
                   LEFT JOIN vault_images_vec vec ON vec.image_id = v.image_id
                   WHERE vec.image_id IS NULL"""
            ).fetchall()
            if missing_rows:
                backfill_vecs = [
                    (
                        str(r["image_id"]),
                        VECTOR_MODEL_ID,
                        VECTOR_DIM,
                        pack_vector(
                            encode_dense_vector(
                                f"{r['caption'] or ''} {r['prompt'] or ''} {r['book'] or ''} {r['path_or_url'] or ''}",
                                title=str(r["title"] or ""),
                                tags=str(r["tags"] or ""),
                            )
                        ),
                    )
                    for r in missing_rows
                ]
                conn.executemany(
                    """INSERT INTO vault_images_vec (image_id, model_id, dim, vector_blob)
                       VALUES (?, ?, ?, ?)
                       ON CONFLICT(image_id) DO UPDATE SET
                         model_id=excluded.model_id,
                         dim=excluded.dim,
                         vector_blob=excluded.vector_blob""",
                    backfill_vecs,
                )

        # 5. Gather & vector-index ALL text, 3D, and audio records
        text_docs = _collect_all_text_records(vp, catalog_file, conn, max_texts=max_texts)
        seen_tids = {d["doc_id"] for d in text_docs}
        for extra in (*audio_docs, *model_3d_docs):
            if len(text_docs) >= max_texts:
                break
            if extra["doc_id"] not in seen_tids:
                seen_tids.add(extra["doc_id"])
                text_docs.append(extra)

        t_rows: list[tuple[Any, ...]] = []
        t_fts_rows: list[tuple[Any, ...]] = []
        for d in text_docs:
            vblob = pack_vector(
                encode_dense_vector(
                    f"{d.get('snippet') or ''} {d.get('collection') or ''} {d.get('rel_path') or ''}",
                    title=str(d.get("title") or ""),
                    tags=str(d.get("tags") or ""),
                )
            )
            t_rows.append((
                d["doc_id"],
                d["source_kind"],
                d.get("collection") or "",
                d["title"],
                d.get("snippet") or "",
                d.get("rel_path") or "",
                d.get("url") or "",
                d.get("tags") or "",
                d.get("license") or "",
                d.get("size_human") or "",
                VECTOR_MODEL_ID,
                VECTOR_DIM,
                vblob,
                now,
            ))
            t_fts_rows.append((
                d["doc_id"],
                d["title"],
                d.get("snippet") or "",
                d.get("tags") or "",
                d.get("collection") or "",
                d.get("rel_path") or "",
            ))

        with conn:
            if not incremental:
                conn.execute("DELETE FROM vault_text_vec")
                conn.execute("DELETE FROM vault_text_vec_fts")
            if t_rows:
                conn.executemany(
                    """INSERT INTO vault_text_vec (
                           doc_id, source_kind, collection, title, snippet, rel_path, url,
                           tags, license, size_human, model_id, dim, vector_blob, indexed_at
                       ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                       ON CONFLICT(doc_id) DO UPDATE SET
                           source_kind=excluded.source_kind,
                           collection=excluded.collection,
                           title=excluded.title,
                           snippet=excluded.snippet,
                           rel_path=excluded.rel_path,
                           url=excluded.url,
                           tags=excluded.tags,
                           license=excluded.license,
                           size_human=excluded.size_human,
                           model_id=excluded.model_id,
                           dim=excluded.dim,
                           vector_blob=excluded.vector_blob,
                           indexed_at=excluded.indexed_at""",
                    t_rows,
                )
                if incremental:
                    conn.executemany("DELETE FROM vault_text_vec_fts WHERE doc_id = ?", [(r[0],) for r in t_fts_rows])
                conn.executemany(
                    """INSERT INTO vault_text_vec_fts (doc_id, title, snippet, tags, collection, rel_path)
                       VALUES (?, ?, ?, ?, ?, ?)""",
                    t_fts_rows,
                )

            total_imgs = int(conn.execute("SELECT COUNT(*) FROM vault_images").fetchone()[0])
            total_img_vecs = int(conn.execute("SELECT COUNT(*) FROM vault_images_vec").fetchone()[0])
            total_text_vecs = int(conn.execute("SELECT COUNT(*) FROM vault_text_vec").fetchone()[0])
            by_img_src = {
                str(r[0]): int(r[1])
                for r in conn.execute("SELECT source_kind, COUNT(*) FROM vault_images GROUP BY source_kind")
            }
            by_text_src = {
                str(r[0]): int(r[1])
                for r in conn.execute("SELECT source_kind, COUNT(*) FROM vault_text_vec GROUP BY source_kind")
            }
            meta_pairs = [
                ("last_indexed_at", now),
                ("vector_engine", VECTOR_MODEL_ID),
                ("vector_dim", str(VECTOR_DIM)),
                ("counts_json", json.dumps({
                    "total_images": total_imgs,
                    "image_vectors": total_img_vecs,
                    "text_vectors": total_text_vecs,
                    "images_by_source": by_img_src,
                    "texts_by_source": by_text_src,
                })),
            ]
            conn.executemany(
                "INSERT INTO vault_vector_meta (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                meta_pairs,
            )

    # Clear vector & probe caches so next search reloads fresh vectors immediately
    _VEC_CACHE.clear()
    _NUMPY_CACHE.clear()
    _STACK_PROBE_CACHE.clear()
    elapsed_ms = int((time.perf_counter() - t0) * 1000)
    return {
        "ok": True,
        "vault_dir": str(vp),
        "db_path": str(target_db),
        "vector_engine": VECTOR_MODEL_ID,
        "vector_dim": VECTOR_DIM,
        "llm_required": False,
        "indexed_images": len(img_rows),
        "indexed_kiwix_images": zim_seeded,
        "epub_illustrations": epub_extract_info,
        "total_images": total_imgs,
        "image_vectors": total_img_vecs,
        "text_vectors": total_text_vecs,
        "images_by_source": by_img_src,
        "texts_by_source": by_text_src,
        "siglip2": detect_siglip2_status(vp),
        "elapsed_ms": elapsed_ms,
        "indexed_at": now,
    }


def maybe_auto_reindex_vectors(
    vault_dir: Path | None,
    *,
    catalog_file: Path | None = None,
    min_interval_sec: float = 30.0,
    on_log: Any = None,
) -> dict[str, Any] | None:
    """Non-fatal incremental post-sync vector refresh (opt out via `OKV_DISABLE_AUTO_REINDEX=1`)."""
    if os.environ.get("OKV_DISABLE_AUTO_REINDEX", "").strip() in ("1", "true", "yes"):
        return None
    if not vault_dir:
        return None
    vp = Path(vault_dir).expanduser().resolve()
    if not vp.exists():
        return None
    now_m = time.monotonic()
    last_m = _AUTO_REINDEX_LAST.get(str(vp), 0.0)
    if min_interval_sec > 0 and last_m and (now_m - last_m) < min_interval_sec:
        return None
    _AUTO_REINDEX_LAST[str(vp)] = now_m
    try:
        res = index_vault_vectors(
            vp,
            catalog_file=catalog_file,
            extract_epub_images=False,
            incremental=True,
        )
        if on_log:
            on_log(
                f"[vectors] auto-refreshed {res.get('total_images', 0):,} images + "
                f"{res.get('text_vectors', 0):,} texts/audio in {Path(res['db_path']).name} ({res.get('elapsed_ms', 0)} ms)"
            )
        return res
    except Exception as ex:
        if on_log:
            on_log(f"[vectors] auto-reindex skipped ({ex})")
        return None


def vector_db_status(vault_dir: Path | None, *, db_path: Path | None = None) -> dict[str, Any]:
    """Report vector database counts, SigLIP2 status, and offline Voice (TTS/STT) readiness."""
    vp = Path(vault_dir).expanduser().resolve() if vault_dir else None
    target_db = default_vector_db_path(vp, db_path)

    counts = {
        "total_images": 0,
        "image_vectors": 0,
        "text_vectors": 0,
        "audio_vectors": 0,
        "images_by_source": {},
        "texts_by_source": {},
    }
    last_indexed_at = ""
    if target_db and target_db.exists():
        try:
            with contextlib.closing(_connect_db(target_db)) as conn:
                counts["total_images"] = int(conn.execute("SELECT COUNT(*) FROM vault_images").fetchone()[0])
                counts["image_vectors"] = int(conn.execute("SELECT COUNT(*) FROM vault_images_vec").fetchone()[0])
                counts["text_vectors"] = int(conn.execute("SELECT COUNT(*) FROM vault_text_vec").fetchone()[0])
                counts["audio_vectors"] = int(
                    conn.execute("SELECT COUNT(*) FROM vault_text_vec WHERE source_kind = 'audio'").fetchone()[0]
                )
                counts["images_by_source"] = {
                    str(r[0]): int(r[1])
                    for r in conn.execute("SELECT source_kind, COUNT(*) FROM vault_images GROUP BY source_kind")
                }
                counts["texts_by_source"] = {
                    str(r[0]): int(r[1])
                    for r in conn.execute("SELECT source_kind, COUNT(*) FROM vault_text_vec GROUP BY source_kind")
                }
                row = conn.execute("SELECT value FROM vault_vector_meta WHERE key = 'last_indexed_at'").fetchone()
                if row:
                    last_indexed_at = str(row[0])
        except Exception:
            pass

    siglip, voice_info = _probe_siglip_and_voice(vp)

    return {
        "ok": True,
        "llm_required": False,
        "standalone_mode": True,
        "vector_engine": "siglip2-onnx+okv-dense-256" if siglip.get("ready") else VECTOR_MODEL_ID,
        "vector_dim": VECTOR_DIM,
        "vault_dir": str(vp) if vp else None,
        "db_path": str(target_db) if target_db else None,
        "last_indexed_at": last_indexed_at,
        "needs_index": counts["image_vectors"] == 0 and counts["text_vectors"] == 0,
        "siglip2": siglip,
        "voice": voice_info,
        **counts,
    }


def _is_http_port_open(url: str, *, timeout: float = 0.15) -> bool:
    """Fast loopback/LAN TCP reachability check so closed Kiwix ports fail in <=150 ms on Windows."""
    try:
        parsed = urllib.parse.urlparse(url)
        host = parsed.hostname or "127.0.0.1"
        port = parsed.port or (443 if parsed.scheme == "https" else 80)
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def _live_kiwix_text_fallback(kiwix_url: str, query: str, *, limit: int = 4, timeout: int = 3) -> list[dict[str, Any]]:
    """Optional lightweight Kiwix ZIM article hit fallback (works with zero LLM)."""
    if not _is_http_port_open(kiwix_url):
        return []
    try:
        url = f"{kiwix_url.rstrip('/')}/search?" + urllib.parse.urlencode({"pattern": query, "pageLength": limit})
        req = urllib.request.Request(url, headers={"User-Agent": "OKV-VectorSearch/2.0"})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            body = r.read(120_000).decode("utf-8", "replace")
    except Exception:
        return []
    hits: list[dict[str, Any]] = []
    seen: set[str] = set()
    for href, raw_title in re.findall(r'<a[^>]+href="(/content/[^"]+)"[^>]*>(.*?)</a>', body, re.I | re.S):
        if href in seen or "search?" in href:
            continue
        seen.add(href)
        title = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", raw_title)).strip()
        parts = [p for p in href.split("/") if p]
        book = parts[1] if len(parts) >= 2 and parts[0] == "content" else "kiwix"
        hits.append({
            "doc_id": _make_id("kiwix", href),
            "source_kind": "kiwix_zim",
            "collection": book,
            "title": title or href,
            "snippet": f"Offline Kiwix ZIM encyclopedia/reference article in `{book}`",
            "rel_path": href,
            "url": urllib.parse.urljoin(kiwix_url.rstrip("/") + "/", href),
            "tags": f"kiwix zim {book}",
            "license": "Open / Kiwix ZIM",
            "size_human": "",
            "vector_score": 0.0,
            "score": 0.45,
            "match_mode": "kiwix_live",
        })
        if len(hits) >= limit:
            break
    return hits


def _build_spoken_summary(query: str, images: list[dict[str, Any]], texts: list[dict[str, Any]], audio: list[dict[str, Any]]) -> str:
    """Create a concise plain-English spoken summary ready for offline Piper TTS."""
    parts = [f"Offline vector search results for {query}."]
    if images:
        top_imgs = ", ".join(str(im.get("title") or "image")[:60] for im in images[:3])
        parts.append(f"Found {len(images)} matching image{'s' if len(images) != 1 else ''}, including {top_imgs}.")
    if texts:
        top_t = texts[0]
        snip = re.sub(r"\s+", " ", str(top_t.get("snippet") or "")).strip()
        t_line = f"Top reference text is {top_t.get('title')}"
        if top_t.get("collection"):
            t_line += f" from {top_t.get('collection')}"
        if snip:
            t_line += f": {snip[:190]}"
        parts.append(t_line.rstrip(".") + ".")
    if audio:
        parts.append(f"Also found {len(audio)} matching offline audio track{'s' if len(audio) != 1 else ''}, starting with {audio[0].get('title')}.")
    if not images and not texts and not audio:
        parts.append("No matching items were found yet. Try indexing the vault vectors or broadening your search terms.")
    return " ".join(parts)


def vector_search_multimodal(
    query: str,
    *,
    vault_dir: Path | None = None,
    db_path: Path | None = None,
    catalog_file: Path | None = None,
    kiwix_url: str | None = None,
    source: str | None = None,
    limit_images: int = 12,
    limit_texts: int = 12,
    limit_audio: int = 6,
    include_audio: bool = True,
    live_kiwix_fallback: bool = True,
    auto_index: bool = False,
) -> dict[str, Any]:
    """Zero-LLM unified multimodal vector search returning Images + Paired Relevant Text + Audio.

    Works on ANY computer — even low-RAM / CPU-only hosts that cannot run llama.cpp or
    any agentic LLM — using pure-Python dense cosine similarity + SQLite FTS5 RRF fusion.
    """
    t0 = time.perf_counter()
    q = (query or "").strip()
    vp = Path(vault_dir).expanduser().resolve() if vault_dir else None
    target_db = default_vector_db_path(vp, db_path)

    st = vector_db_status(vp, db_path=target_db)
    if auto_index and vp and st.get("needs_index"):
        index_vault_vectors(vp, db_path=target_db, catalog_file=catalog_file, max_images=5000, max_texts=10000)
        st = vector_db_status(vp, db_path=target_db)

    images: list[dict[str, Any]] = []
    texts: list[dict[str, Any]] = []
    audio: list[dict[str, Any]] = []

    if q and target_db and target_db.exists():
        # 1. Vector + FTS5 Image Search
        images = search_image_vectors(q, target_db, source=source, limit=limit_images)

        # 2. Vector + FTS5 Relevant Text Search (all non-audio knowledge)
        texts = search_text_vectors(
            q,
            target_db,
            exclude_source_kinds=["audio"],
            limit=limit_texts,
        )

        # 3. Vector + FTS5 Audio ("Hear") Search (higher threshold avoids unrelated language tracks on non-audio queries)
        if include_audio:
            audio = search_text_vectors(
                q,
                target_db,
                source_kinds=["audio"],
                limit=limit_audio,
                min_score=0.18,
            )

    # Supplement with live Hesperian / Resilience FTS5 only when resilience text isn't already vector-indexed
    has_indexed_hesp = bool((st.get("texts_by_source") or {}).get("hesperian"))
    if q and vp and not has_indexed_hesp and len(texts) < limit_texts:
        try:
            from .resilience_sync import search_resilience_guides
            rg = search_resilience_guides(q, vp, limit=4)
            seen_rel = {t.get("rel_path") for t in texts if t.get("rel_path")}
            for item in rg.get("results") or []:
                rp = str(item.get("rel_path") or "")
                if rp and rp in seen_rel:
                    continue
                seen_rel.add(rp)
                texts.append({
                    "doc_id": _make_id("res_live", rp or str(item.get("title") or "")),
                    "source_kind": str(item.get("source") or "hesperian"),
                    "collection": str(item.get("book") or "Resilience Guides"),
                    "title": str(item.get("title") or ""),
                    "snippet": str(item.get("snippet") or "")[:420],
                    "rel_path": rp,
                    "url": "",
                    "tags": "medical health resilience",
                    "license": str(item.get("license") or ""),
                    "size_human": "",
                    "vector_score": 0.0,
                    "score": 0.42,
                    "match_mode": "resilience_fts",
                })
                if len(texts) >= limit_texts:
                    break
        except Exception:
            pass

    # Supplement images with synced visual archives only when not already vector-indexed
    has_indexed_vis = bool((st.get("images_by_source") or {}).get("visual_archive"))
    if q and vp and not has_indexed_vis and len(images) < limit_images and source in (None, "", "local", "visual_archive"):
        try:
            from .media_sync import search_visual_archives
            va = search_visual_archives(q, vp, limit=limit_images)
            seen_p = {im.get("path_or_url") for im in images}
            for item in va.get("results") or []:
                rp = item.get("rel_path") or item.get("path") or ""
                if not rp or rp in seen_p:
                    continue
                seen_p.add(rp)
                images.append({
                    "source_kind": "visual_archive",
                    "path_or_url": rp,
                    "title": item.get("title") or "",
                    "caption": item.get("description") or item.get("creator") or "",
                    "tags": item.get("tags") or "",
                    "book": item.get("collection") or "",
                    "license": item.get("license") or "",
                    "size_human": item.get("size_human") or "",
                    "vector_score": 0.0,
                    "score": 0.40,
                    "match_mode": "visual_archive_fts",
                })
                if len(images) >= limit_images:
                    break
        except Exception:
            pass

    # Optional live Kiwix ZIM fallback for BOTH illustrations AND encyclopedia articles
    kiwix_live_used = False
    if live_kiwix_fallback and kiwix_url and q and _is_http_port_open(kiwix_url):
        if len(images) < limit_images and source in (None, "", "kiwix_zim"):
            live_imgs = _extract_kiwix_images_for_query(
                kiwix_url, q, vault_dir=vp, limit=max(limit_images - len(images), 4), timeout=3,
            )
            if live_imgs:
                kiwix_live_used = True
                seen_p = {im.get("path_or_url") for im in images}
                idx = ImageSearchIndex(target_db) if target_db else None
                for lh in live_imgs:
                    if lh["path_or_url"] in seen_p:
                        continue
                    seen_p.add(lh["path_or_url"])
                    if idx and target_db:
                        iid = idx.upsert_image(lh)
                        lh["image_id"] = iid
                        upsert_image_vector(
                            target_db, iid,
                            title=str(lh.get("title") or ""),
                            caption=str(lh.get("caption") or ""),
                            tags=str(lh.get("tags") or ""),
                            book=str(lh.get("book") or ""),
                            path_or_url=str(lh.get("path_or_url") or ""),
                        )
                    lh["vector_score"] = 0.0
                    lh["score"] = 0.42
                    lh["match_mode"] = "kiwix_live"
                    images.append(lh)
                    if len(images) >= limit_images:
                        break
        if len(texts) < limit_texts:
            k_texts = _live_kiwix_text_fallback(kiwix_url, q, limit=min(4, limit_texts - len(texts)))
            if k_texts:
                kiwix_live_used = True
                texts.extend(k_texts)

    # Supplement audio with media_sync FTS5 only when audio tracks aren't already vector-indexed
    if include_audio and q and vp and not st.get("audio_vectors") and len(audio) < limit_audio:
        try:
            from .media_sync import search_audio_library
            al = search_audio_library(q, vp, limit=limit_audio)
            seen_a = {a.get("rel_path") for a in audio if a.get("rel_path")}
            for item in al.get("results") or []:
                rp = str(item.get("rel_path") or item.get("path") or "")
                if rp and rp in seen_a:
                    continue
                seen_a.add(rp)
                audio.append({
                    "doc_id": _make_id("aud_live", rp or str(item.get("title") or "")),
                    "source_kind": "audio",
                    "collection": str(item.get("collection") or ""),
                    "title": str(item.get("title") or ""),
                    "snippet": str(item.get("description") or item.get("creator") or "")[:320],
                    "rel_path": rp,
                    "url": "",
                    "tags": "audio",
                    "license": str(item.get("license") or ""),
                    "size_human": str(item.get("size_human") or ""),
                    "vector_score": 0.0,
                    "score": 0.40,
                    "match_mode": "audio_fts",
                })
                if len(audio) >= limit_audio:
                    break
        except Exception:
            pass

    # Enrich browser-ready URLs & cross-link Images <-> Relevant Texts via vector cosine!
    text_vecs = [
        (t, encode_dense_vector(f"{t.get('snippet') or ''} {t.get('collection') or ''}", title=str(t.get("title") or ""), tags=str(t.get("tags") or "")))
        for t in texts
    ]
    img_vecs = []
    for im in images:
        p = str(im.get("path_or_url") or "")
        is_http = bool(re.match(r"^https?://", p, re.I))
        im["preview_url"] = p if is_http else f"/api/images/file/{urllib.parse.quote(p, safe='/')}"
        iv = encode_dense_vector(
            f"{im.get('caption') or ''} {im.get('book') or ''}",
            title=str(im.get("title") or ""),
            tags=str(im.get("tags") or ""),
        )
        img_vecs.append((im, iv))
        # Pair top 2 relevant texts directly onto each image card
        if text_vecs:
            paired_t = sorted(
                ((cosine_similarity(iv, tv), t) for t, tv in text_vecs),
                key=lambda x: x[0],
                reverse=True,
            )[:2]
            im["paired_texts"] = [
                {
                    "title": t["title"],
                    "source_kind": t["source_kind"],
                    "collection": t.get("collection") or "",
                    "rel_path": t.get("rel_path") or "",
                    "snippet": (t.get("snippet") or "")[:160],
                    "similarity": round(sc, 3),
                }
                for sc, t in paired_t
            ]
        else:
            im["paired_texts"] = []

    for t, tv in text_vecs:
        if img_vecs:
            paired_i = sorted(
                ((cosine_similarity(tv, iv), im) for im, iv in img_vecs),
                key=lambda x: x[0],
                reverse=True,
            )[:2]
            t["paired_images"] = [
                {
                    "title": im.get("title") or "",
                    "preview_url": im.get("preview_url") or "",
                    "path_or_url": im.get("path_or_url") or "",
                    "similarity": round(sc, 3),
                }
                for sc, im in paired_i
            ]
        else:
            t["paired_images"] = []

    for a in audio:
        rp = str(a.get("rel_path") or "")
        if rp and not re.match(r"^https?://", rp, re.I):
            a["audio_url"] = f"/api/audio/file/{urllib.parse.quote(rp, safe='/')}"
        else:
            a["audio_url"] = a.get("url") or ""

    spoken_summary = _build_spoken_summary(q, images, texts, audio)
    elapsed_ms = int((time.perf_counter() - t0) * 1000)
    return {
        "ok": True,
        "query": q,
        "llm_required": False,
        "standalone_mode": True,
        "elapsed_ms": elapsed_ms,
        "counts": {
            "images": len(images),
            "texts": len(texts),
            "audio": len(audio),
        },
        "images": images,
        "texts": texts,
        "audio": audio,
        "spoken_summary": spoken_summary,
        "kiwix_live_used": kiwix_live_used,
        "capabilities": {
            "llm_required": False,
            "vector_engine": st.get("vector_engine"),
            "vector_dim": VECTOR_DIM,
            "siglip2_weights_present": bool((st.get("siglip2") or {}).get("weights_present")),
            "siglip2_runtime_ready": bool((st.get("siglip2") or {}).get("ready")),
            "voice_tts_ready": bool((st.get("voice") or {}).get("tts_ready")),
            "voice_stt_ready": bool((st.get("voice") or {}).get("stt_ready")),
            "default_tts_voice": (st.get("voice") or {}).get("default_voice"),
            "indexed_images": st.get("total_images", 0),
            "indexed_image_vectors": st.get("image_vectors", 0),
            "indexed_texts": st.get("text_vectors", 0),
            "indexed_audio": st.get("audio_vectors", 0),
            "needs_index": st.get("needs_index", False),
        },
    }
