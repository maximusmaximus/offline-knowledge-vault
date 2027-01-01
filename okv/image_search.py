"""Offline Image Search (FTS5 + Kiwix ZIM visual retrieval + SigLIP2 ONNX) & Local Image Gen (`stable-diffusion.cpp`).

Provides:
  1. Zero-dependency SQLite FTS5 + pure-Python image dimension/metadata indexing across local
     vault media, generated images, Field Manual figures, and mounted Kiwix ZIM illustrations.
  2. Optional SigLIP2 ONNX vision/text semantic vector search when onnxruntime + numpy + PIL
     are present alongside the bundled `siglip2-base-patch16-224` ONNX files.
  3. Hardware-aware smart image-generation model selector (`select_best_image_model`) that
     evaluates installed `stable-diffusion.cpp` GGUF recipes (FLUX.3 Image Klein, FLUX.2 Klein 4B,
     Z-Image-Turbo, Qwen-Image-2.1-Turbo) for prompt intent (typography/diagrams, photorealism,
     image editing, or ultra-fast low-RAM synthesis) and invokes `sd-cli` completely offline.
"""
from __future__ import annotations

import contextlib
import datetime as dt
import hashlib
import html as html_lib
import json
import math
import os
import platform
import re
import shutil
import sqlite3
import struct
import subprocess
import sys
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

from . import DEFAULT_DB_NAME, DEFAULT_VECTOR_DB_NAME, human_bytes

IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp", ".svg"}
SKIP_DIR_NAMES = {".git", "__pycache__", "node_modules", "runtime", "app", ".venv", "venv", ".pad"}

IMAGE_INDEX_SCHEMA = """
CREATE TABLE IF NOT EXISTS vault_images (
    image_id TEXT PRIMARY KEY,
    source_kind TEXT NOT NULL,
    path_or_url TEXT NOT NULL,
    article_url TEXT,
    title TEXT NOT NULL,
    caption TEXT,
    tags TEXT,
    book TEXT,
    width INTEGER DEFAULT 0,
    height INTEGER DEFAULT 0,
    size_bytes INTEGER DEFAULT 0,
    mime_type TEXT,
    sha256 TEXT,
    model_used TEXT,
    prompt TEXT,
    indexed_at TEXT NOT NULL
);

CREATE VIRTUAL TABLE IF NOT EXISTS vault_images_fts USING fts5(
    image_id UNINDEXED,
    title,
    caption,
    tags,
    book,
    prompt,
    path_or_url,
    tokenize='porter unicode61'
);

CREATE TABLE IF NOT EXISTS vault_images_vec (
    image_id TEXT PRIMARY KEY,
    model_id TEXT NOT NULL,
    dim INTEGER NOT NULL,
    vector_blob BLOB NOT NULL
);
"""


# ----------------------------------------------------------------- Pure-Python image dimensions

def _read_image_dimensions(path: Path) -> tuple[int, int]:
    """Read (width, height) from PNG, GIF, BMP, JPEG, or WEBP headers without Pillow."""
    try:
        with open(path, "rb") as f:
            head = f.read(64)
            if len(head) < 12:
                return 0, 0
            # PNG
            if head[:8] == b"\x89PNG\r\n\x1a\n" and len(head) >= 24:
                w, h = struct.unpack(">II", head[16:24])
                return int(w), int(h)
            # GIF
            if head[:6] in (b"GIF87a", b"GIF89a") and len(head) >= 10:
                w, h = struct.unpack("<HH", head[6:10])
                return int(w), int(h)
            # BMP
            if head[:2] == b"BM" and len(head) >= 26:
                w, h = struct.unpack("<ii", head[18:26])
                return abs(int(w)), abs(int(h))
            # WEBP
            if head[:4] == b"RIFF" and head[8:12] == b"WEBP":
                chunk = head[12:16]
                if chunk == b"VP8X" and len(head) >= 30:
                    w = 1 + int.from_bytes(head[24:27], "little")
                    h = 1 + int.from_bytes(head[27:30], "little")
                    return w, h
                if chunk == b"VP8 " and len(head) >= 30:
                    w = struct.unpack("<H", head[26:28])[0] & 0x3FFF
                    h = struct.unpack("<H", head[28:30])[0] & 0x3FFF
                    return int(w), int(h)
                if chunk == b"VP8L" and len(head) >= 25:
                    bits = struct.unpack("<I", head[21:25])[0]
                    w = (bits & 0x3FFF) + 1
                    h = ((bits >> 14) & 0x3FFF) + 1
                    return int(w), int(h)
            # JPEG SOF marker scan
            if head[:2] == b"\xff\xd8":
                f.seek(2)
                while True:
                    b = f.read(1)
                    if not b:
                        break
                    if b != b"\xff":
                        continue
                    while b == b"\xff":
                        b = f.read(1)
                    if not b:
                        break
                    marker = b[0]
                    if marker in (0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF):
                        seg = f.read(7)
                        if len(seg) >= 7:
                            h, w = struct.unpack(">HH", seg[3:7])
                            return int(w), int(h)
                        break
                    if marker in (0xD8, 0xD9, 0x01) or 0xD0 <= marker <= 0xD7:
                        continue
                    sz_b = f.read(2)
                    if len(sz_b) < 2:
                        break
                    seg_len = struct.unpack(">H", sz_b)[0]
                    if seg_len < 2:
                        break
                    f.seek(seg_len - 2, 1)
    except Exception:
        pass
    return 0, 0


def _mime_for_path(p: str) -> str:
    ext = Path(p.split("?")[0]).suffix.lower()
    return {
        ".png": "image/png",
        ".jpg": "image/jpeg",
        ".jpeg": "image/jpeg",
        ".webp": "image/webp",
        ".gif": "image/gif",
        ".bmp": "image/bmp",
        ".svg": "image/svg+xml",
    }.get(ext, "image/png")


def _fts_query(raw: str) -> str:
    tokens = re.findall(r"[A-Za-z0-9_.\-]+", raw or "")
    if not tokens:
        return ""
    return " ".join(f'"{t}"*' for t in tokens[:12])


# ----------------------------------------------------------------- Image Search Index

class ImageSearchIndex:
    """SQLite FTS5 + optional SigLIP2 vector index for offline image search."""

    def __init__(self, db_path: Path):
        self.db_path = Path(db_path)

    def _connect(self) -> sqlite3.Connection:
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(str(self.db_path))
        conn.row_factory = sqlite3.Row
        conn.executescript(IMAGE_INDEX_SCHEMA)
        return conn

    def upsert_image(self, rec: dict[str, Any]) -> str:
        """Insert or update an image record in `vault_images` and `vault_images_fts`."""
        iid = rec.get("image_id") or hashlib.sha1(
            f"{rec.get('source_kind', 'local')}:{rec.get('path_or_url', '')}".encode("utf-8")
        ).hexdigest()[:20]
        now = dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")
        with contextlib.closing(self._connect()) as conn, conn:
            conn.execute(
                """INSERT INTO vault_images (
                    image_id, source_kind, path_or_url, article_url, title, caption, tags, book,
                    width, height, size_bytes, mime_type, sha256, model_used, prompt, indexed_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(image_id) DO UPDATE SET
                    title=excluded.title, caption=excluded.caption, tags=excluded.tags,
                    book=excluded.book, width=excluded.width, height=excluded.height,
                    size_bytes=excluded.size_bytes, model_used=excluded.model_used,
                    prompt=excluded.prompt, indexed_at=excluded.indexed_at""",
                (
                    iid,
                    str(rec.get("source_kind") or "local"),
                    str(rec.get("path_or_url") or ""),
                    str(rec.get("article_url") or ""),
                    str(rec.get("title") or Path(str(rec.get("path_or_url") or "")).stem or "Untitled image"),
                    str(rec.get("caption") or ""),
                    str(rec.get("tags") or ""),
                    str(rec.get("book") or ""),
                    int(rec.get("width") or 0),
                    int(rec.get("height") or 0),
                    int(rec.get("size_bytes") or 0),
                    str(rec.get("mime_type") or _mime_for_path(str(rec.get("path_or_url") or ""))),
                    str(rec.get("sha256") or ""),
                    str(rec.get("model_used") or ""),
                    str(rec.get("prompt") or ""),
                    now,
                ),
            )
            conn.execute("DELETE FROM vault_images_fts WHERE image_id = ?", (iid,))
            conn.execute(
                """INSERT INTO vault_images_fts (image_id, title, caption, tags, book, prompt, path_or_url)
                   VALUES (?, ?, ?, ?, ?, ?, ?)""",
                (
                    iid,
                    str(rec.get("title") or ""),
                    str(rec.get("caption") or ""),
                    str(rec.get("tags") or ""),
                    str(rec.get("book") or ""),
                    str(rec.get("prompt") or ""),
                    str(rec.get("path_or_url") or ""),
                ),
            )
            try:
                from .vector_db import VECTOR_DIM, VECTOR_MODEL_ID, encode_dense_vector, pack_vector
                vblob = pack_vector(
                    encode_dense_vector(
                        f"{rec.get('caption') or ''} {rec.get('prompt') or ''} {rec.get('book') or ''} {rec.get('path_or_url') or ''}",
                        title=str(rec.get("title") or ""),
                        tags=str(rec.get("tags") or ""),
                    )
                )
                conn.execute(
                    """INSERT INTO vault_images_vec (image_id, model_id, dim, vector_blob)
                       VALUES (?, ?, ?, ?)
                       ON CONFLICT(image_id) DO UPDATE SET
                         model_id=excluded.model_id,
                         dim=excluded.dim,
                         vector_blob=excluded.vector_blob""",
                    (iid, VECTOR_MODEL_ID, VECTOR_DIM, vblob),
                )
            except Exception:
                pass
        return iid

    def stats(self) -> dict[str, Any]:
        if not self.db_path.exists():
            return {"total_images": 0, "by_source": {}, "vector_count": 0}
        with contextlib.closing(self._connect()) as conn:
            total = conn.execute("SELECT COUNT(*) FROM vault_images").fetchone()[0]
            by_src = {
                r["source_kind"]: r["c"]
                for r in conn.execute("SELECT source_kind, COUNT(*) AS c FROM vault_images GROUP BY source_kind")
            }
            vecs = conn.execute("SELECT COUNT(*) FROM vault_images_vec").fetchone()[0]
        return {"total_images": int(total), "by_source": by_src, "vector_count": int(vecs)}

    def search(
        self,
        query: str,
        *,
        source: str | None = None,
        book: str | None = None,
        limit: int = 12,
    ) -> list[dict[str, Any]]:
        if not self.db_path.exists():
            return []
        q = (query or "").strip()
        lim = max(1, min(int(limit), 50))
        with contextlib.closing(self._connect()) as conn:
            if not q:
                sql = "SELECT * FROM vault_images WHERE 1=1"
                params: list[Any] = []
                if source:
                    sql += " AND source_kind = ?"
                    params.append(source)
                if book:
                    sql += " AND book LIKE ?"
                    params.append(f"%{book}%")
                sql += " ORDER BY indexed_at DESC LIMIT ?"
                params.append(lim)
                return [dict(r) for r in conn.execute(sql, params).fetchall()]

            fq = _fts_query(q)
            if not fq:
                return []
            sql = """
                SELECT v.*, bm25(vault_images_fts, 3.0, 2.0, 2.0, 1.5, 2.0, 0.5) AS score
                FROM vault_images_fts f
                JOIN vault_images v ON v.image_id = f.image_id
                WHERE vault_images_fts MATCH ?
            """
            params = [fq]
            if source:
                sql += " AND v.source_kind = ?"
                params.append(source)
            if book:
                sql += " AND v.book LIKE ?"
                params.append(f"%{book}%")
            sql += " ORDER BY score ASC LIMIT ?"
            params.append(lim)
            try:
                rows = [dict(r) for r in conn.execute(sql, params).fetchall()]
            except sqlite3.OperationalError:
                like = f"%{q}%"
                rows = [
                    dict(r)
                    for r in conn.execute(
                        "SELECT * FROM vault_images WHERE title LIKE ? OR caption LIKE ? OR tags LIKE ? OR prompt LIKE ? LIMIT ?",
                        (like, like, like, like, lim),
                    ).fetchall()
                ]
            return rows


VISUAL_ZIM_PRIORITY = (
    "wikipedia_en_all_maxi",
    "wikispecies_en_all_maxi",
    "ifixit_en_all",
    "apod.nasa.gov_en_all",
    "wikipedia_en_medicine_maxi",
    "mdwiki_en_all_maxi",
    "field-manual-vault_eng",
    "wikibooks_en_all_maxi",
    "skin-of-color-society_en_all",
    "medcoe.army.mil_en_borden",
)


def _resolve_visual_zim_stems(vault_dir: Path | None, book: str | None = None) -> list[str]:
    """Return exact Kiwix 3.8+ `content=<stem>` names to query on a vault directory."""
    if not vault_dir or not Path(vault_dir).exists():
        return [book] if book else []
    zims = sorted(Path(vault_dir).rglob("*.zim"), reverse=True)
    if not zims:
        return [book] if book else []
    if book:
        bl = book.lower()
        exact = [z.stem for z in zims if z.stem.lower() == bl or z.stem.lower().startswith(bl)]
        return exact[:2] if exact else [book]
    chosen: list[str] = []
    for pref in VISUAL_ZIM_PRIORITY:
        hit = next((z.stem for z in zims if z.stem.lower().startswith(pref)), None)
        if hit and hit not in chosen:
            chosen.append(hit)
        if len(chosen) >= 4:
            break
    if not chosen:
        chosen = [z.stem for z in zims[:3]]
    return chosen


def _extract_kiwix_images_for_query(
    kiwix_url: str,
    query: str,
    *,
    vault_dir: Path | None = None,
    book: str | None = None,
    limit: int = 8,
    max_articles: int = 4,
    timeout: int = 6,
) -> list[dict[str, Any]]:
    """Query local `kiwix-serve` for articles matching `query` and extract real offline <img> illustrations."""
    import socket
    base = kiwix_url.rstrip("/")
    try:
        parsed_u = urllib.parse.urlparse(base)
        with socket.create_connection((parsed_u.hostname or "127.0.0.1", parsed_u.port or 80), timeout=0.2):
            pass
    except OSError:
        return []
    stems = _resolve_visual_zim_stems(vault_dir, book=book)
    # Try explicit Kiwix 3.8+ `content=<stem>` targets first, then unscoped fallback (for older kiwix/mocks)
    targets: list[str | None] = list(stems) if stems else [book]
    if None not in targets and not book:
        targets.append(None)

    article_links: list[tuple[str, str]] = []
    seen_arts: set[str] = set()
    for content_stem in targets:
        if len(article_links) >= max_articles:
            break
        params: dict[str, Any] = {"pattern": query, "pageLength": max_articles}
        if content_stem:
            params["content"] = content_stem
        search_url = f"{base}/search?" + urllib.parse.urlencode(params)
        try:
            req = urllib.request.Request(search_url, headers={"User-Agent": "OKV-ImageSearch/2.0"})
            with urllib.request.urlopen(req, timeout=timeout) as r:
                body = r.read(160_000).decode("utf-8", errors="replace")
        except Exception:
            continue
        for href, raw_title in re.findall(r'<a[^>]+href="(/content/[^"]+)"[^>]*>(.*?)</a>', body, re.I | re.S):
            if href not in seen_arts and "search?" not in href:
                seen_arts.add(href)
                article_links.append((href, raw_title))
                if len(article_links) >= max_articles:
                    break
        if article_links and content_stem is None:
            break

    results: list[dict[str, Any]] = []
    seen_imgs: set[str] = set()

    for href, raw_title in article_links[:max_articles]:
        art_title = re.sub(r"\s+", " ", html_lib.unescape(re.sub(r"<[^>]+>", " ", raw_title))).strip()
        art_url = urllib.parse.urljoin(base + "/", href)
        parts = [p for p in href.split("/") if p]
        art_book = parts[1] if len(parts) >= 2 and parts[0] == "content" else (book or "")
        try:
            areq = urllib.request.Request(art_url, headers={"User-Agent": "OKV-ImageSearch/2.0"})
            with urllib.request.urlopen(areq, timeout=timeout) as ar:
                if "html" not in (ar.headers.get("Content-Type") or "").lower():
                    continue
                ah = ar.read(220_000).decode("utf-8", errors="replace")
        except Exception:
            continue

        for m in re.finditer(r"<img\b([^>]+)>", ah, re.I):
            attrs = m.group(1)
            src_m = re.search(r'src=["\']([^"\']+)["\']', attrs, re.I)
            if not src_m:
                continue
            src = html_lib.unescape(src_m.group(1)).strip()
            if not src or src.startswith("data:"):
                continue
            low_src = src.lower()
            # Filter out tiny UI chrome, icons, Math/SVG spinners, and wiki banners
            if any(skip in low_src for skip in ("icon", "logo", "favicon", "ambox", "padlock", "wikimedia-button", "poweredby", "oojs", "spinner", "flag_of_", "commons-logo")):
                continue
            path_part = low_src.split("?")[0]
            # Kiwix Wikipedia maxi stores WebP/JPG/PNG under /_assets/ or /I/ sometimes with .webp/.jpg/.png
            if not any(path_part.endswith(ext) for ext in (".jpg", ".jpeg", ".png", ".webp", ".gif", ".svg")) and "/i/" not in path_part:
                continue
            w_m = re.search(r'width=["\']?(\d+)', attrs, re.I)
            h_m = re.search(r'height=["\']?(\d+)', attrs, re.I)
            w = int(w_m.group(1)) if w_m else 0
            h = int(h_m.group(1)) if h_m else 0
            if (w and w < 64) or (h and h < 64):
                continue
            full_img_url = urllib.parse.urljoin(art_url, src)
            if full_img_url in seen_imgs:
                continue
            seen_imgs.add(full_img_url)
            alt_m = re.search(r'alt=["\']([^"\']*)["\']', attrs, re.I)
            alt = html_lib.unescape(alt_m.group(1)).strip() if alt_m else ""
            fname = urllib.parse.unquote(Path(urllib.parse.urlparse(full_img_url).path).name)
            caption = alt or fname.replace("_", " ").rsplit(".", 1)[0]
            results.append({
                "source_kind": "kiwix_zim",
                "path_or_url": full_img_url,
                "article_url": art_url,
                "title": art_title or caption,
                "caption": caption,
                "tags": f"{query} {art_book} {fname}",
                "book": art_book,
                "width": w,
                "height": h,
                "mime_type": _mime_for_path(full_img_url),
            })
            if len(results) >= limit:
                return results
    return results


def index_vault_images(
    vault_dir: Path,
    *,
    db_path: Path | None = None,
    kiwix_url: str | None = None,
    max_local: int = 5000,
    seed_zim_topics: list[str] | None = None,
) -> dict[str, Any]:
    """Scan local vault directories & optional running Kiwix ZIMs to populate `vault_images`."""
    vp = Path(vault_dir).expanduser().resolve()
    idx = ImageSearchIndex(db_path or (vp / DEFAULT_VECTOR_DB_NAME))
    local_count = 0
    zim_count = 0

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
    extra_skip = SKIP_DIR_NAMES | {"pypi-github-dev-vault", "objaverse", "smithsonian-3d", "os", "maps", "zim", "audio", "fsi-audio"}
    seen_files: set[Path] = set()
    for sroot in scan_roots:
        if not sroot.exists():
            continue
        for dirpath, dirnames, filenames in os.walk(sroot):
            dirnames[:] = [d for d in dirnames if d not in extra_skip and not d.startswith(".")]
            for fn in filenames:
                if local_count >= max_local:
                    break
                ext = Path(fn).suffix.lower()
                if ext not in IMAGE_EXTS:
                    continue
                fp = Path(dirpath) / fn
                if fp in seen_files:
                    continue
                seen_files.add(fp)
                try:
                    st = fp.stat()
                except OSError:
                    continue
                if st.st_size < 512:
                    continue
                rel = str(fp.relative_to(vp)).replace("\\", "/")
                w, h = _read_image_dimensions(fp)
                sidecar: dict[str, Any] = {}
                sc_path = fp.with_suffix(".json")
                if sc_path.exists():
                    try:
                        sidecar = json.loads(sc_path.read_text(encoding="utf-8"))
                    except Exception:
                        pass
                src_kind = "generated" if rel.startswith("ai/generated/") else ("field_manual" if "field-manual" in rel else "local")
                parent_tags = " ".join(Path(rel).parts[:-1])
                title = sidecar.get("title") or fp.stem.replace("_", " ").replace("-", " ")
                caption = sidecar.get("caption") or sidecar.get("prompt") or f"{title} ({parent_tags})"
                idx.upsert_image({
                    "source_kind": src_kind,
                    "path_or_url": rel,
                    "title": title,
                    "caption": caption,
                    "tags": f"{parent_tags} {sidecar.get('tags', '')}".strip(),
                    "book": sidecar.get("book") or (Path(rel).parts[0] if Path(rel).parts else ""),
                    "width": w,
                    "height": h,
                    "size_bytes": st.st_size,
                    "mime_type": _mime_for_path(rel),
                    "model_used": sidecar.get("model_id") or sidecar.get("model_used") or "",
                    "prompt": sidecar.get("prompt") or "",
                })
                local_count += 1

    if kiwix_url and seed_zim_topics:
        for topic in seed_zim_topics[:12]:
            for img in _extract_kiwix_images_for_query(kiwix_url, topic, vault_dir=vp, limit=5, max_articles=2):
                idx.upsert_image(img)
                zim_count += 1

    st_out = idx.stats()
    return {
        "ok": True,
        "indexed_local": local_count,
        "indexed_kiwix": zim_count,
        **st_out,
    }


def search_offline_images(
    query: str,
    *,
    vault_dir: Path | None = None,
    db_path: Path | None = None,
    kiwix_url: str | None = None,
    source: str | None = None,
    book: str | None = None,
    limit: int = 12,
    live_kiwix_fallback: bool = True,
) -> dict[str, Any]:
    """Search offline images via hybrid Dense Vector DB + SQLite FTS5 + visual archives + live Kiwix ZIMs."""
    target_db = db_path or ((Path(vault_dir) / DEFAULT_VECTOR_DB_NAME) if vault_dir else None)
    idx = ImageSearchIndex(target_db) if target_db else None
    hits: list[dict[str, Any]] = []
    vector_used = False

    # 1. Primary hybrid Dense Vector Cosine + FTS5 BM25 search against `vault_images_vec`
    if target_db and target_db.exists() and (query or "").strip():
        try:
            from .vector_db import search_image_vectors
            vhits = search_image_vectors(query, target_db, source=source, book=book, limit=limit)
            if vhits:
                hits.extend(vhits)
                vector_used = True
        except Exception:
            pass

    # 2. Fall back / top-up with pure FTS5 index (also handles empty browse queries)
    if idx and len(hits) < limit:
        seen_p = {h.get("path_or_url") for h in hits}
        for fh in idx.search(query, source=source, book=book, limit=limit):
            if fh.get("path_or_url") in seen_p:
                continue
            seen_p.add(fh.get("path_or_url"))
            hits.append(fh)
            if len(hits) >= limit:
                break

    # 3. Merge <15 ms FTS5 results from synced offline visual archives (Wikimedia Commons, Art Museums CC0, NASA, Smithsonian 2D, Poly Haven)
    if vault_dir and query.strip() and len(hits) < limit and source in (None, "", "local", "visual_archive"):
        try:
            from .media_sync import search_visual_archives
            va = search_visual_archives(query, Path(vault_dir), limit=limit)
            seen_p = {h.get("path_or_url") for h in hits}
            for item in va.get("results") or []:
                rp = item.get("rel_path") or item.get("path") or ""
                if not rp or rp in seen_p:
                    continue
                seen_p.add(rp)
                hits.append({
                    "source_kind": "visual_archive",
                    "path_or_url": rp,
                    "title": item.get("title") or "",
                    "caption": item.get("description") or item.get("creator") or "",
                    "tags": item.get("tags") or "",
                    "book": item.get("collection") or "",
                    "license": item.get("license") or "",
                    "size_human": item.get("size_human") or "",
                })
                if len(hits) >= limit:
                    break
        except Exception:
            pass

    live_hits: list[dict[str, Any]] = []
    if live_kiwix_fallback and kiwix_url and query.strip() and len(hits) < limit and source in (None, "", "kiwix_zim"):
        need = limit - len(hits)
        live_hits = _extract_kiwix_images_for_query(kiwix_url, query, vault_dir=vault_dir, book=book, limit=max(need, 6))
        seen = {h.get("path_or_url") for h in hits}
        for lh in live_hits:
            if lh["path_or_url"] in seen:
                continue
            seen.add(lh["path_or_url"])
            if idx:
                lh["image_id"] = idx.upsert_image(lh)
            hits.append(lh)
            if len(hits) >= limit:
                break

    # Attach SigLIP2 + built-in vector DB readiness info
    siglip = detect_siglip2_status(vault_dir)
    return {
        "query": query,
        "count": len(hits),
        "images": hits[:limit],
        "indexed_stats": idx.stats() if idx else {"total_images": 0, "by_source": {}, "vector_count": 0},
        "vector_search_used": vector_used,
        "kiwix_live_used": bool(live_hits),
        "siglip2": siglip,
    }


def detect_siglip2_status(vault_dir: Path | None) -> dict[str, Any]:
    """Report whether SigLIP2 ONNX vision/text weights and/or built-in dense vector search are ready."""
    has_ort = False
    has_np = False
    has_pil = False
    try:
        import onnxruntime  # noqa: F401
        has_ort = True
    except ImportError:
        pass
    try:
        import numpy  # noqa: F401
        has_np = True
    except ImportError:
        pass
    try:
        import PIL  # noqa: F401
        has_pil = True
    except ImportError:
        pass

    vision_path = None
    text_path = None
    tok_path = None
    if vault_dir and Path(vault_dir).exists():
        vp = Path(vault_dir)
        search_dirs = [
            vp / "ai" / "image-search" / "siglip2-base-patch16-224",
            vp / "ai" / "image-search",
            vp / "ai",
        ]
        for base in search_dirs:
            if not base.is_dir():
                continue
            if not vision_path and (base / "vision_model_int8.onnx").exists():
                vision_path = str(base / "vision_model_int8.onnx")
            if not text_path and (base / "text_model_int8.onnx").exists():
                text_path = str(base / "text_model_int8.onnx")
            if not tok_path and (base / "tokenizer.json").exists():
                tok_path = str(base / "tokenizer.json")
    onnx_weights_present = bool(vision_path and text_path)
    weights_present = bool(vision_path and text_path)
    siglip_runtime_ready = bool(onnx_weights_present and tok_path and has_ort and has_np and has_pil)
    return {
        "weights_present": weights_present,
        "onnx_weights_present": onnx_weights_present,
        "tokenizer_present": bool(tok_path),
        "vision_onnx": vision_path,
        "text_onnx": text_path,
        "tokenizer_json": tok_path,
        "onnxruntime_installed": has_ort,
        "numpy_installed": has_np,
        "pillow_installed": has_pil,
        "ready": siglip_runtime_ready,
        "semantic_ready": True,  # Built-in pure-Python okv-dense-256 vector engine is always ready
        "builtin_vector_engine": "okv-dense-256",
        "active_mode": "hybrid_siglip2_dense_fts5" if siglip_runtime_ready else "hybrid_dense_vector_fts5",
    }


# ----------------------------------------------------------------- Hardware & Local Image Gen Stack

IMAGE_GEN_RECIPES: list[dict[str, Any]] = [
    {
        "id": "img-flux3-klein",
        "name": "FLUX.3 Image Klein (Q4_0)",
        "architecture": "flux3-klein",
        "license": "Black Forest Labs / Klein",
        "strengths": ["photorealism", "image_editing", "reference_image", "lighting", "general"],
        "min_ram_gb": 8.0,
        "recommended_vram_gb": 6.0,
        "default_steps": 4,
        "default_cfg": 1.0,
        "default_width": 512,
        "default_height": 512,
        "diffusion_hints": ["flux3-image-klein", "flux-3-image-klein"],
        "vae_hints": ["flux2-vae", "diffusion_pytorch_model"],
        "llm_hints": ["qwen3vl-4b", "qwen3-vl-4b"],
    },
    {
        "id": "img-flux2-klein-4b",
        "name": "FLUX.2 Klein 4B (Q4_K_M · Apache-2.0)",
        "architecture": "flux2-klein",
        "license": "Apache-2.0",
        "strengths": ["photorealism", "fast", "low_ram", "apache2", "general"],
        "min_ram_gb": 6.0,
        "recommended_vram_gb": 5.0,
        "default_steps": 4,
        "default_cfg": 1.0,
        "default_width": 512,
        "default_height": 512,
        "diffusion_hints": ["flux-2-klein-4b", "flux2-klein-4b"],
        "vae_hints": ["flux2-vae", "diffusion_pytorch_model"],
        "llm_hints": ["qwen3-4b-instruct", "qwen3-4b"],
    },
    {
        "id": "img-z-image-turbo",
        "name": "Z-Image-Turbo 6B (Q4_K_M · Apache-2.0)",
        "architecture": "z-image-turbo",
        "license": "Apache-2.0",
        "strengths": ["fast", "structural", "diagrams", "landmarks", "low_vram", "apache2", "general"],
        "min_ram_gb": 7.0,
        "recommended_vram_gb": 4.0,
        "default_steps": 8,
        "default_cfg": 1.0,
        "default_width": 512,
        "default_height": 512,
        "diffusion_hints": ["z-image-turbo", "z_image_turbo"],
        "vae_hints": ["z-image-ae", "ae.safetensors"],
        "llm_hints": ["qwen3-4b-instruct", "qwen3-4b"],
    },
    {
        "id": "img-qwen-image-21-turbo",
        "name": "Qwen-Image-2.1-Turbo (Q4_K_M)",
        "architecture": "qwen-image",
        "license": "Qwen-Image",
        "strengths": ["typography", "text", "posters", "diagrams", "schematics", "ui_mockup"],
        "min_ram_gb": 8.0,
        "recommended_vram_gb": 8.0,
        "default_steps": 8,
        "default_cfg": 1.0,
        "default_width": 512,
        "default_height": 512,
        "diffusion_hints": ["qwen-image-2.1-turbo", "qwen-image"],
        "vae_hints": ["qwen_image_vae", "qwen-image-vae"],
        "llm_hints": ["qwen3vl-4b", "qwen2.5-vl", "qwen3-4b"],
    },
]


def detect_image_hardware() -> dict[str, Any]:
    """Detect host CPU threads, system RAM, and GPU acceleration backend (CUDA / Vulkan / Metal / CPU)."""
    ram_gb = 8.0
    gpu_name = "CPU-only"
    backend = "cpu"
    vram_gb = 0.0
    try:
        if sys.platform == "win32":
            import ctypes

            class MEMORYSTATUSEX(ctypes.Structure):
                _fields_ = [
                    ("dwLength", ctypes.c_ulong),
                    ("dwMemoryLoad", ctypes.c_ulong),
                    ("ullTotalPhys", ctypes.c_ulonglong),
                    ("ullAvailPhys", ctypes.c_ulonglong),
                    ("ullTotalPageFile", ctypes.c_ulonglong),
                    ("ullAvailPageFile", ctypes.c_ulonglong),
                    ("ullTotalVirtual", ctypes.c_ulonglong),
                    ("ullAvailVirtual", ctypes.c_ulonglong),
                    ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
                ]

            ms = MEMORYSTATUSEX()
            ms.dwLength = ctypes.sizeof(MEMORYSTATUSEX)
            if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(ms)):
                ram_gb = round(ms.ullTotalPhys / (1024 ** 3), 1)
        elif sys.platform == "darwin":
            out = subprocess.check_output(["sysctl", "-n", "hw.memsize"], text=True, timeout=3).strip()
            ram_gb = round(int(out) / (1024 ** 3), 1)
            if platform.machine().lower() in ("arm64", "aarch64"):
                backend = "metal"
                gpu_name = "Apple Silicon Metal (Unified Memory)"
                vram_gb = round(ram_gb * 0.7, 1)
        elif Path("/proc/meminfo").exists():
            for line in Path("/proc/meminfo").read_text(encoding="utf-8", errors="ignore").splitlines():
                if line.startswith("MemTotal:"):
                    kb = int(line.split()[1])
                    ram_gb = round(kb / (1024 ** 2), 1)
                    break
    except Exception:
        pass

    if shutil.which("nvidia-smi"):
        try:
            nv = subprocess.check_output(
                ["nvidia-smi", "--query-gpu=name,memory.total", "--format=csv,noheader,nounits"],
                text=True,
                timeout=3,
            ).strip().splitlines()
            if nv:
                parts = [p.strip() for p in nv[0].split(",")]
                gpu_name = parts[0]
                vram_gb = round(float(parts[1]) / 1024.0, 1) if len(parts) > 1 else 8.0
                backend = "cuda"
        except Exception:
            pass
    elif sys.platform == "win32" and backend == "cpu":
        # Windows Intel/AMD GPUs support Vulkan via stable-diffusion.cpp Vulkan builds
        backend = "vulkan_or_cpu"

    return {
        "platform": sys.platform,
        "arch": platform.machine(),
        "cpu_threads": os.cpu_count() or 4,
        "ram_gb": ram_gb,
        "gpu_name": gpu_name,
        "vram_gb": vram_gb,
        "recommended_backend": backend,
    }


def find_sd_cli(vault_dir: Path | None, *, prefer_backend: str = "auto") -> dict[str, Any]:
    """Locate bundled `stable-diffusion.cpp` (`sd-cli` / `sd`) binary across vault runtime dirs & PATH."""
    exe_names = ("sd-cli.exe", "sd.exe") if sys.platform == "win32" else ("sd-cli", "sd")
    plat = "windows" if sys.platform == "win32" else ("macos" if sys.platform == "darwin" else "linux")
    candidates: list[tuple[str, Path]] = []

    if vault_dir and Path(vault_dir).exists():
        plat_rt = Path(vault_dir) / "runtime" / plat
        sd_roots: list[tuple[str, Path]] = []
        if prefer_backend == "cpu":
            sd_roots.extend([
                ("cpu", plat_rt / "sd.cpp-cpu"),
                ("cpu", plat_rt / "stable-diffusion.cpp" / "cpu"),
                ("vulkan", plat_rt / "sd.cpp"),
                ("vulkan", plat_rt / "stable-diffusion.cpp" / "vulkan"),
                ("metal", plat_rt / "sd.cpp-arm64"),
                ("metal", plat_rt / "stable-diffusion.cpp" / "metal"),
                ("cuda", plat_rt / "sd.cpp-cuda12"),
                ("cuda", plat_rt / "stable-diffusion.cpp" / "cuda"),
                ("default", plat_rt / "stable-diffusion.cpp"),
            ])
        else:
            sd_roots.extend([
                ("cuda", plat_rt / "sd.cpp-cuda12"),
                ("cuda", plat_rt / "stable-diffusion.cpp" / "cuda"),
                ("vulkan", plat_rt / "sd.cpp"),
                ("vulkan", plat_rt / "stable-diffusion.cpp" / "vulkan"),
                ("metal", plat_rt / "sd.cpp-arm64"),
                ("metal", plat_rt / "stable-diffusion.cpp" / "metal"),
                ("cpu", plat_rt / "sd.cpp-cpu"),
                ("cpu", plat_rt / "stable-diffusion.cpp" / "cpu"),
                ("default", plat_rt / "stable-diffusion.cpp"),
            ])
        for bk, base in sd_roots:
            if not base.exists():
                continue
            for nm in exe_names:
                direct = base / nm
                if direct.is_file():
                    candidates.append((bk, direct))
                for found in base.rglob(nm):
                    if found.is_file() and found != direct:
                        candidates.append((bk, found))

    for nm in exe_names:
        w = shutil.which(nm)
        if w:
            candidates.append(("system", Path(w)))

    seen: set[str] = set()
    available: list[dict[str, str]] = []
    for bk, p in candidates:
        sp = str(p.resolve())
        if sp not in seen:
            seen.add(sp)
            available.append({"backend": bk, "path": sp})
    return {
        "installed": bool(available),
        "primary": available[0] if available else None,
        "available": available,
    }


def discover_image_gen_stack(vault_dir: Path | None) -> dict[str, Any]:
    """Discover installed `stable-diffusion.cpp` binaries, image-gen GGUFs, VAEs, encoders, and SigLIP2."""
    hw = detect_image_hardware()
    sd_bin = find_sd_cli(vault_dir)
    siglip = detect_siglip2_status(vault_dir)

    all_files: list[Path] = []
    if vault_dir and Path(vault_dir).exists():
        for sub in ("ai/image-gen", "ai", "models"):
            d = Path(vault_dir) / sub
            if d.exists():
                for p in d.rglob("*"):
                    if p.is_file() and p.suffix.lower() in (".gguf", ".safetensors", ".ckpt"):
                        all_files.append(p)

    def _match_hint(hints: list[str], *, exts: tuple[str, ...], exclude_mmproj: bool = False) -> Path | None:
        for h in hints:
            hl = h.lower()
            for p in all_files:
                if exclude_mmproj and "mmproj" in p.name.lower():
                    continue
                if p.suffix.lower() in exts and hl in p.name.lower():
                    return p
        return None

    models: list[dict[str, Any]] = []
    for rec in IMAGE_GEN_RECIPES:
        diff = _match_hint(rec["diffusion_hints"], exts=(".gguf", ".safetensors"), exclude_mmproj=True)
        vae = _match_hint(rec["vae_hints"], exts=(".safetensors", ".gguf"))
        llm = _match_hint(rec["llm_hints"], exts=(".gguf", ".safetensors"), exclude_mmproj=True)
        ready = bool(diff and vae and llm and sd_bin["installed"])
        models.append({
            **rec,
            "diffusion_path": str(diff) if diff else None,
            "diffusion_size_human": human_bytes(diff.stat().st_size) if diff else None,
            "vae_path": str(vae) if vae else None,
            "llm_path": str(llm) if llm else None,
            "weights_installed": bool(diff),
            "components_complete": bool(diff and vae and llm),
            "ready": ready,
            "missing_components": [
                k for k, v in (("diffusion_model", diff), ("vae", vae), ("text_encoder_llm", llm), ("sd_cli", sd_bin["installed"])) if not v
            ],
        })

    return {
        "hardware": hw,
        "sd_cli": sd_bin,
        "siglip2": siglip,
        "models": models,
        "ready_count": sum(1 for m in models if m["ready"]),
    }


def select_best_image_model(
    prompt: str,
    *,
    vault_dir: Path | None = None,
    style: str | None = None,
    reference_image: str | None = None,
    prefer_speed: bool = False,
    stack: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Intelligently pick the best image-generation model in our local stack for a prompt & host hardware."""
    st = stack or discover_image_gen_stack(vault_dir)
    hw = st["hardware"]
    ram_gb = float(hw.get("ram_gb") or 16.0)
    vram_gb = float(hw.get("vram_gb") or 0.0)
    p_low = f"{prompt or ''} {style or ''}".lower()

    wants_text = bool(re.search(r"\b(text|sign|poster|logo|typography|label|diagram|schematic|chart|infographic|blueprint|quote|title|banner|written|says)\b", p_low))
    wants_photo = bool(re.search(r"\b(photo|photorealistic|portrait|cinematic|realistic|camera|dslr|lighting|nature|wildlife|landscape)\b", p_low))
    wants_edit = bool(reference_image) or bool(re.search(r"\b(edit|modify|inpaint|transform|replace background|based on reference)\b", p_low))
    wants_fast = prefer_speed or (vram_gb < 4.0 and ram_gb <= 16.0)

    scored: list[tuple[float, dict[str, Any], list[str]]] = []
    for m in st["models"]:
        score = 0.0
        reasons: list[str] = []
        if m["ready"]:
            score += 100.0
            reasons.append("fully installed & runnable offline")
        elif m["components_complete"]:
            score += 60.0
            reasons.append("all weights installed (needs sd-cli)")
        elif m["weights_installed"]:
            score += 30.0
            reasons.append("diffusion weights installed")

        if m["min_ram_gb"] <= ram_gb:
            score += 15.0
        else:
            score -= 25.0
            reasons.append(f"exceeds host RAM ({ram_gb:.0f} GB < {m['min_ram_gb']} GB)")

        strengths = set(m["strengths"])
        if wants_edit and "image_editing" in strengths:
            score += 38.0
            reasons.append("native reference-image editing support")
        if wants_text and ("typography" in strengths or "diagrams" in strengths):
            score += 48.0 if "typography" in strengths else 14.0
            reasons.append("optimized for readable text & diagrams")
        if wants_photo and "photorealism" in strengths:
            score += 24.0
            reasons.append("top photorealism & lighting fidelity")
        if wants_fast and ("fast" in strengths or "low_vram" in strengths or "low_ram" in strengths):
            score += 14.0 if not wants_text else 4.0
            reasons.append("fast distilled steps for low-VRAM/CPU hardware")
        if m["id"] == "img-flux3-klein" and not wants_text:
            score += 8.0
            reasons.append("latest FLUX.3 architecture")
        elif m["id"] == "img-flux2-klein-4b" and wants_fast and not wants_text:
            score += 10.0
            reasons.append("compact 4B Apache-2.0 footprint")
        elif m["id"] == "img-z-image-turbo" and not wants_photo and not wants_edit and not wants_text:
            score += 12.0
            reasons.append("high speed-to-quality Apache-2.0 turbo")

        scored.append((round(score, 1), m, reasons))

    scored.sort(key=lambda x: -x[0])
    best_score, best, best_reasons = scored[0]

    # Build exact sd-cli invocation command preview
    sd_primary = (st["sd_cli"].get("primary") or {}).get("path") or "sd-cli"
    cmd_preview = [sd_primary]
    if best.get("diffusion_path"):
        cmd_preview += ["--diffusion-model", best["diffusion_path"]]
    if best.get("vae_path"):
        cmd_preview += ["--vae", best["vae_path"]]
    if best.get("llm_path"):
        cmd_preview += ["--llm", best["llm_path"]]
    if reference_image:
        cmd_preview += ["-r", str(reference_image)]
    cmd_preview += [
        "-p", prompt or "detailed technical illustration",
        "-W", str(best["default_width"]),
        "-H", str(best["default_height"]),
        "--steps", str(best["default_steps"]),
        "--cfg-scale", str(best["default_cfg"]),
        "--offload-to-cpu",
        "--diffusion-fa",
    ]

    return {
        "selected": {
            "id": best["id"],
            "name": best["name"],
            "architecture": best["architecture"],
            "ready": best["ready"],
            "score": best_score,
            "reasons": best_reasons,
            "missing_components": best["missing_components"],
            "diffusion_path": best["diffusion_path"],
            "vae_path": best["vae_path"],
            "llm_path": best["llm_path"],
            "default_steps": best["default_steps"],
            "default_cfg": best["default_cfg"],
        },
        "intent": {
            "wants_text_or_diagrams": wants_text,
            "wants_photorealism": wants_photo,
            "wants_image_edit": wants_edit,
            "wants_fast_low_ram": wants_fast,
        },
        "hardware": hw,
        "command_preview": cmd_preview,
        "alternatives": [
            {"id": m["id"], "name": m["name"], "score": sc, "ready": m["ready"], "reasons": rs}
            for sc, m, rs in scored[1:]
        ],
    }


def generate_offline_image(
    prompt: str,
    *,
    vault_dir: Path,
    model_id: str | None = None,
    style: str | None = None,
    width: int = 512,
    height: int = 512,
    steps: int | None = None,
    cfg_scale: float | None = None,
    seed: int = -1,
    reference_image: str | None = None,
    prefer_speed: bool = False,
    timeout: int = 600,
) -> dict[str, Any]:
    """Select the best installed model (or explicit `model_id`), run `sd-cli` offline, and index the PNG."""
    vp = Path(vault_dir).expanduser().resolve()
    stack = discover_image_gen_stack(vp)
    if not stack["sd_cli"]["installed"]:
        return {
            "ok": False,
            "error": "stable-diffusion.cpp binary (sd-cli) is not installed in the vault runtime yet.",
            "selection": select_best_image_model(prompt, vault_dir=vp, style=style, reference_image=reference_image, prefer_speed=prefer_speed, stack=stack),
        }

    if model_id:
        chosen = next((m for m in stack["models"] if m["id"] == model_id), None)
        if not chosen:
            return {"ok": False, "error": f"Unknown image generation model '{model_id}'"}
        sel_meta = {"selected": chosen, "reasons": ["explicitly requested"]}
    else:
        sel_meta = select_best_image_model(
            prompt, vault_dir=vp, style=style, reference_image=reference_image, prefer_speed=prefer_speed, stack=stack
        )
        chosen = next(m for m in stack["models"] if m["id"] == sel_meta["selected"]["id"])

    if not chosen["ready"]:
        return {
            "ok": False,
            "error": f"Model '{chosen['name']}' is missing components: {', '.join(chosen['missing_components'])}",
            "selection": sel_meta,
        }

    out_dir = vp / "ai" / "generated"
    out_dir.mkdir(parents=True, exist_ok=True)
    ts = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%d_%H%M%S")
    slug = re.sub(r"[^a-zA-Z0-9]+", "_", (prompt or "image").lower()).strip("_")[:36] or "image"
    out_png = out_dir / f"{ts}_{chosen['architecture']}_{slug}.png"

    sd_bin = stack["sd_cli"]["primary"]["path"]
    cmd = [
        sd_bin,
        "--diffusion-model", chosen["diffusion_path"],
        "--vae", chosen["vae_path"],
        "--llm", chosen["llm_path"],
        "-p", prompt,
        "-W", str(max(256, min(int(width), 1536))),
        "-H", str(max(256, min(int(height), 1536))),
        "--steps", str(int(steps or chosen["default_steps"])),
        "--cfg-scale", str(float(cfg_scale if cfg_scale is not None else chosen["default_cfg"])),
        "-o", str(out_png),
        "--offload-to-cpu",
        "--diffusion-fa",
    ]
    if seed >= 0:
        cmd += ["-s", str(int(seed))]
    if reference_image and Path(reference_image).exists():
        cmd += ["-r", str(reference_image)]

    kwargs: dict[str, Any] = {"capture_output": True, "text": True, "timeout": timeout}
    if sys.platform == "win32":
        kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    try:
        proc = subprocess.run(cmd, **kwargs)
    except subprocess.TimeoutExpired:
        return {"ok": False, "error": f"Image generation timed out after {timeout}s", "command": cmd}
    except Exception as ex:
        return {"ok": False, "error": str(ex), "command": cmd}

    if proc.returncode != 0 or not out_png.exists():
        return {
            "ok": False,
            "error": (proc.stderr or proc.stdout or f"sd-cli exited with code {proc.returncode}")[-600:],
            "command": cmd,
            "selection": sel_meta,
        }

    rel = str(out_png.relative_to(vp)).replace("\\", "/")
    w, h = _read_image_dimensions(out_png)
    sidecar = {
        "prompt": prompt,
        "style": style or "",
        "model_id": chosen["id"],
        "model_name": chosen["name"],
        "architecture": chosen["architecture"],
        "width": w or width,
        "height": h or height,
        "steps": int(steps or chosen["default_steps"]),
        "created_at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
    }
    out_png.with_suffix(".json").write_text(json.dumps(sidecar, indent=2), encoding="utf-8")

    idx = ImageSearchIndex(vp / DEFAULT_VECTOR_DB_NAME)
    image_id = idx.upsert_image({
        "source_kind": "generated",
        "path_or_url": rel,
        "title": prompt[:80],
        "caption": f"Generated offline with {chosen['name']}: {prompt}",
        "tags": f"generated {chosen['architecture']} {style or ''}".strip(),
        "book": "ai/generated",
        "width": w or width,
        "height": h or height,
        "size_bytes": out_png.stat().st_size,
        "mime_type": "image/png",
        "model_used": chosen["id"],
        "prompt": prompt,
    })
    return {
        "ok": True,
        "image_id": image_id,
        "path": str(out_png),
        "rel_path": rel,
        "url": f"/api/images/file/{urllib.parse.quote(rel)}",
        "width": w or width,
        "height": h or height,
        "size_bytes": out_png.stat().st_size,
        "size_human": human_bytes(out_png.stat().st_size),
        "model": chosen["id"],
        "model_name": chosen["name"],
        "selection": sel_meta,
    }
