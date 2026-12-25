"""Zero-dependency offline LAN Authentication, RBAC, Users, Groups, Profiles,
Devices, QR Pairing Invites, AI Concurrency Queue, Audit Log & Encrypted Backup.

Database is stored separately from rebuildable `vault.db` at:
    <vault>/lan/okv-access.sqlite
so rebuilding the knowledge catalog never wipes accounts, devices, or audit history.

All crypto uses Python stdlib only: `hashlib.scrypt` (with PBKDF2-SHA256 fallback),
SHA-256 hashed Bearer/session tokens, `hmac.compare_digest`, and authenticated
encrypted JSON backup envelopes.
"""
from __future__ import annotations

import base64
import datetime as dt
import hashlib
import hmac
import ipaddress
import json
import os
import secrets
import sqlite3
import threading
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator

ACCESS_DB_REL = Path("lan") / "okv-access.sqlite"
SESSION_COOKIE_NAME = "okv_session"
CSRF_HEADER_NAME = "X-OKV-CSRF"

_KIDS_BLOCKED_CATEGORIES = frozenset({"survival", "medical", "security"})
_KIDS_BLOCKED_TERMS = (
    "uncensored", "abliterated", "heretic", "war surgery", "combat casualty",
    "ammunition", "explosive", "booby trap", "sniper", "forensic", "autopsy",
    "tactical combat", "field surgery", "ballistics", "lockpick",
)

# Built-in reusable access profiles
BUILTIN_PROFILES: dict[str, dict[str, Any]] = {
    "admin_full": {
        "id": "admin_full",
        "name": "Administrator (Full Vault)",
        "description": "Full access to search, Kiwix, vector DB, readonly SQL, all AI models/agents/skills, exports, MCP, and user/device management.",
        "allowed_categories": ["*"],
        "content_rating": "all",
        "db_access": "readonly_sql",
        "allowed_agents": ["*"],
        "allowed_skills": ["*"],
        "model_track": "stock_and_uncensored",
        "allow_kiwix": True,
        "allow_image_gen": True,
        "allow_voice": True,
        "allow_exports": True,
        "mcp_scope": "agent_tools",
        "allow_admin": True,
        "allow_destructive": True,
        "ai_daily_quota": 500,
        "ai_max_tokens": 2048,
        "max_concurrent_ai": 2,
        "is_builtin": True,
    },
    "member_standard": {
        "id": "member_standard",
        "name": "Household Member (Standard)",
        "description": "Full knowledge search, Kiwix, vector DB, audio/images, exports, voice, and standard stock/curated AI agents (no admin or drive wipe).",
        "allowed_categories": ["*"],
        "content_rating": "family",
        "db_access": "vector_search",
        "allowed_agents": ["coordinator", "visual-analyst", "farmer-mentor", "energy-advisor", "media-curator", "science-researcher", "creative-media", "trades-workshop-master", "village-health-worker"],
        "allowed_skills": ["*"],
        "model_track": "stock_only",
        "allow_kiwix": True,
        "allow_image_gen": True,
        "allow_voice": True,
        "allow_exports": True,
        "mcp_scope": "read_tools",
        "allow_admin": False,
        "allow_destructive": False,
        "ai_daily_quota": 120,
        "ai_max_tokens": 1024,
        "max_concurrent_ai": 1,
        "is_builtin": True,
    },
    "kids_safe": {
        "id": "kids_safe",
        "name": "Kids & K-12 Safe",
        "description": "Safe-filtered encyclopedias, K-12 education, science, languages, nature illustrations, and LibriVox. Blocks uncensored models, raw SQL, weapons/surgery, and admin.",
        "allowed_categories": ["reference", "education", "books", "science", "language", "maps", "media", "general"],
        "content_rating": "kids",
        "db_access": "fts_search",
        "allowed_agents": ["science-researcher", "media-curator", "creative-media"],
        "allowed_skills": ["okv-encyclopedia", "okv-education", "okv-audio-library", "okv-visual-archives"],
        "model_track": "stock_only",
        "allow_kiwix": True,
        "allow_image_gen": False,
        "allow_voice": True,
        "allow_exports": False,
        "mcp_scope": "none",
        "allow_admin": False,
        "allow_destructive": False,
        "ai_daily_quota": 40,
        "ai_max_tokens": 512,
        "max_concurrent_ai": 1,
        "is_builtin": True,
    },
    "field_medic_ops": {
        "id": "field_medic_ops",
        "name": "Field Medic & Emergency Ops",
        "description": "Prioritizes medical, Hesperian, WHO, Field Manuals, topo maps, vector search, voice STT/TTS, and field/medical agents.",
        "allowed_categories": ["medical", "survival", "maps", "reference", "science", "radio", "general"],
        "content_rating": "all",
        "db_access": "vector_search",
        "allowed_agents": ["coordinator", "village-health-worker", "field-ops", "energy-advisor"],
        "allowed_skills": ["*"],
        "model_track": "stock_only",
        "allow_kiwix": True,
        "allow_image_gen": False,
        "allow_voice": True,
        "allow_exports": True,
        "mcp_scope": "read_tools",
        "allow_admin": False,
        "allow_destructive": False,
        "ai_daily_quota": 200,
        "ai_max_tokens": 1536,
        "max_concurrent_ai": 1,
        "is_builtin": True,
    },
    "workshop_trades": {
        "id": "workshop_trades",
        "name": "Workshop, Trades & Repair",
        "description": "Trades, automotive/small engines, blacksmithing, electronics, 3D STLs/CAD, repair manuals, and workshop/energy agents.",
        "allowed_categories": ["survival", "tech", "software", "science", "maps", "reference", "3d", "general"],
        "content_rating": "all",
        "db_access": "vector_search",
        "allowed_agents": ["coordinator", "trades-workshop-master", "energy-advisor", "creative-media", "sysadmin-linux"],
        "allowed_skills": ["*"],
        "model_track": "stock_only",
        "allow_kiwix": True,
        "allow_image_gen": True,
        "allow_voice": True,
        "allow_exports": True,
        "mcp_scope": "read_tools",
        "allow_admin": False,
        "allow_destructive": False,
        "ai_daily_quota": 150,
        "ai_max_tokens": 1024,
        "max_concurrent_ai": 1,
        "is_builtin": True,
    },
    "guest_readonly": {
        "id": "guest_readonly",
        "name": "Guest (Read-Only Reference)",
        "description": "Read-only search, Kiwix ZIM browsing, and approved reference packs. Blocks AI compute, voice, raw SQL, exports, MCP, and admin.",
        "allowed_categories": ["reference", "maps", "education", "general"],
        "content_rating": "family",
        "db_access": "fts_search",
        "allowed_agents": [],
        "allowed_skills": [],
        "model_track": "none",
        "allow_kiwix": True,
        "allow_image_gen": False,
        "allow_voice": False,
        "allow_exports": False,
        "mcp_scope": "none",
        "allow_admin": False,
        "allow_destructive": False,
        "ai_daily_quota": 0,
        "ai_max_tokens": 0,
        "max_concurrent_ai": 0,
        "is_builtin": True,
    },
}

BUILTIN_GROUPS: dict[str, dict[str, Any]] = {
    "admins": {
        "id": "admins",
        "name": "Administrators",
        "description": "Vault owners managing users, devices, network sharing, backups, and host operations.",
        "profile_id": "admin_full",
        "is_builtin": True,
    },
    "adults": {
        "id": "adults",
        "name": "Adults & Household",
        "description": "Standard household members with full library search, media, and stock AI agents.",
        "profile_id": "member_standard",
        "is_builtin": True,
    },
    "kids": {
        "id": "kids",
        "name": "Kids & Students",
        "description": "Safe-filtered K-12 learning, encyclopedias, illustrations, and audiobooks.",
        "profile_id": "kids_safe",
        "is_builtin": True,
    },
    "field_medic": {
        "id": "field_medic",
        "name": "Field Medics & Ops",
        "description": "Emergency healthcare, austere manuals, topo maps, and voice-enabled field agents.",
        "profile_id": "field_medic_ops",
        "is_builtin": True,
    },
    "workshop_ops": {
        "id": "workshop_ops",
        "name": "Workshop & Trades",
        "description": "Repair manuals, small engines, electronics, solar energy, and 3D CAD libraries.",
        "profile_id": "workshop_trades",
        "is_builtin": True,
    },
    "guests": {
        "id": "guests",
        "name": "Guests",
        "description": "Temporary read-only visitors restricted to search and Kiwix reference packs.",
        "profile_id": "guest_readonly",
        "is_builtin": True,
    },
}

# Destructive host routes locked to localhost (127.0.0.1) unless remote admin toggle is explicitly enabled
DESTRUCTIVE_HOST_PATHS: frozenset[str] = frozenset({
    "/api/drives/clean",
    "/api/db/remove",
    "/api/collections/delete",
    "/api/onboarding/install",
    "/api/config",
    "/api/drives/autostart/install",
    "/api/lan/settings",
    "/api/lan/setup/apply",
    "/api/lan/lockdown",
    "/api/lan/backup/import",
    "/api/android/adb-install",
})

_PUBLIC_EXACT_GET: frozenset[str] = frozenset({
    "/api/health",
    "/api/lan/info",
    "/api/lan/root-ca",
    "/api/auth/me",
    "/login",
})
_PUBLIC_EXACT_POST: frozenset[str] = frozenset({
    "/api/auth/login",
    "/api/auth/logout",
    "/api/lan/pair",
})
_STATIC_SHELL_PATHS: frozenset[str] = frozenset({
    "/app.js",
    "/styles.css",
    "/favicon.svg",
    "/favicon.ico",
    "/manifest.json",
})

_DB_RANK = {"none": 0, "fts_search": 1, "vector_search": 2, "readonly_sql": 3}
_MCP_RANK = {"none": 0, "read_tools": 1, "agent_tools": 2}
_MODEL_RANK = {"none": 0, "stock_only": 1, "stock_and_uncensored": 2}
_RATING_STRICTNESS = {"kids": 0, "family": 1, "all": 2}


def _utcnow() -> dt.datetime:
    return dt.datetime.now(dt.timezone.utc)


def _now_iso() -> str:
    return _utcnow().isoformat(timespec="seconds")


def _today_iso() -> str:
    return _utcnow().strftime("%Y-%m-%d")


def sha256_token(raw: str) -> str:
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def hash_password(password: str) -> str:
    """Hash a password or PIN using stdlib `scrypt` (PBKDF2 fallback)."""
    salt = secrets.token_bytes(16)
    pw_b = password.encode("utf-8")
    if hasattr(hashlib, "scrypt"):
        dk = hashlib.scrypt(pw_b, salt=salt, n=16384, r=8, p=1, dklen=32)
        return "scrypt$16384$8$1$" + base64.b64encode(salt).decode("ascii") + "$" + base64.b64encode(dk).decode("ascii")
    dk = hashlib.pbkdf2_hmac("sha256", pw_b, salt, 200_000, dklen=32)
    return "pbkdf2$200000$" + base64.b64encode(salt).decode("ascii") + "$" + base64.b64encode(dk).decode("ascii")


def verify_password(password: str, stored: str) -> bool:
    """Constant-time verification against a stored `hash_password()` digest."""
    try:
        parts = str(stored or "").split("$")
        pw_b = password.encode("utf-8")
        if parts[0] == "scrypt" and len(parts) == 6 and hasattr(hashlib, "scrypt"):
            n, r, p = int(parts[1]), int(parts[2]), int(parts[3])
            salt = base64.b64decode(parts[4])
            expected = base64.b64decode(parts[5])
            got = hashlib.scrypt(pw_b, salt=salt, n=n, r=r, p=p, dklen=len(expected))
            return hmac.compare_digest(got, expected)
        if parts[0] == "pbkdf2" and len(parts) == 4:
            iters = int(parts[1])
            salt = base64.b64decode(parts[2])
            expected = base64.b64decode(parts[3])
            got = hashlib.pbkdf2_hmac("sha256", pw_b, salt, iters, dklen=len(expected))
            return hmac.compare_digest(got, expected)
    except Exception:
        return False
    return False


def is_loopback_ip(ip_str: str | None) -> bool:
    if not ip_str:
        return False
    s = str(ip_str).strip()
    if s.startswith("::ffff:"):
        s = s[7:]
    if s in ("127.0.0.1", "::1", "localhost"):
        return True
    try:
        return ipaddress.ip_address(s).is_loopback
    except ValueError:
        return False


def _ip_in_cidrs(ip_str: str, cidrs: list[str] | None) -> bool:
    if not cidrs:
        return True
    s = str(ip_str or "").strip()
    if s.startswith("::ffff:"):
        s = s[7:]
    try:
        addr = ipaddress.ip_address(s)
    except ValueError:
        return False
    for raw in cidrs:
        try:
            if addr in ipaddress.ip_network(str(raw).strip(), strict=False):
                return True
        except ValueError:
            continue
    return False


class AIConcurrencyLimiter:
    """Thread-safe concurrency semaphore + live queue telemetry protecting host RAM/CPU."""

    def __init__(self, max_concurrent: int = 1, max_queue: int = 6):
        self._lock = threading.Lock()
        self._max_concurrent = max(0, int(max_concurrent))
        self._max_queue = max(0, int(max_queue))
        self._active = 0
        self._queued = 0
        self._cond = threading.Condition(self._lock)

    def configure(self, max_concurrent: int, max_queue: int = 6) -> None:
        with self._cond:
            self._max_concurrent = max(0, int(max_concurrent))
            self._max_queue = max(0, int(max_queue))
            self._cond.notify_all()

    def status(self) -> dict[str, Any]:
        with self._lock:
            return {
                "max_concurrent": self._max_concurrent,
                "max_queue": self._max_queue,
                "active": self._active,
                "queued": self._queued,
            }

    @contextmanager
    def slot(self, timeout: float = 45.0) -> Iterator[bool]:
        """Acquire an AI execution slot; yields True if acquired, False if disabled or full/timed out."""
        deadline = time.monotonic() + max(0.1, float(timeout))
        acquired = False
        with self._cond:
            if self._max_concurrent <= 0:
                yield False
                return
            if self._active >= self._max_concurrent and self._queued >= self._max_queue:
                yield False
                return
            self._queued += 1
            try:
                while self._active >= self._max_concurrent:
                    rem = deadline - time.monotonic()
                    if rem <= 0:
                        break
                    self._cond.wait(timeout=rem)
                if self._active < self._max_concurrent:
                    self._active += 1
                    acquired = True
            finally:
                self._queued -= 1
        try:
            yield acquired
        finally:
            if acquired:
                with self._cond:
                    self._active = max(0, self._active - 1)
                    self._cond.notify()


def _access_db_path(vault_dir: Path) -> Path:
    return Path(vault_dir) / ACCESS_DB_REL


def _connect(vault_dir: Path) -> sqlite3.Connection:
    p = _access_db_path(vault_dir)
    p.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(p), timeout=15.0, isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


_DB_INIT_LOCK = threading.Lock()


def init_access_db(vault_dir: Path) -> Path:
    """Create schema and seed built-in Profiles & Groups idempotently."""
    with _DB_INIT_LOCK:
        return _init_access_db_unlocked(vault_dir)


def _init_access_db_unlocked(vault_dir: Path) -> Path:
    conn = _connect(vault_dir)
    try:
        conn.executescript("""
            CREATE TABLE IF NOT EXISTS profiles (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                description TEXT DEFAULT '',
                config_json TEXT NOT NULL,
                is_builtin INTEGER DEFAULT 0,
                updated_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS groups (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                description TEXT DEFAULT '',
                profile_id TEXT NOT NULL,
                is_builtin INTEGER DEFAULT 0,
                updated_at TEXT NOT NULL,
                FOREIGN KEY (profile_id) REFERENCES profiles(id)
            );
            CREATE TABLE IF NOT EXISTS users (
                id TEXT PRIMARY KEY,
                username TEXT UNIQUE NOT NULL,
                display_name TEXT NOT NULL,
                password_hash TEXT NOT NULL,
                recovery_hash TEXT,
                status TEXT NOT NULL DEFAULT 'active',
                profile_override TEXT,
                ai_requests_today INTEGER DEFAULT 0,
                ai_quota_date TEXT,
                created_at TEXT NOT NULL,
                last_login TEXT
            );
            CREATE TABLE IF NOT EXISTS user_groups (
                user_id TEXT NOT NULL,
                group_id TEXT NOT NULL,
                PRIMARY KEY (user_id, group_id),
                FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE,
                FOREIGN KEY (group_id) REFERENCES groups(id) ON DELETE CASCADE
            );
            CREATE TABLE IF NOT EXISTS devices (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                device_type TEXT DEFAULT 'browser',
                os_name TEXT DEFAULT '',
                user_id TEXT,
                group_id TEXT NOT NULL DEFAULT 'guests',
                profile_override TEXT,
                token_hash TEXT,
                token_prefix TEXT DEFAULT '',
                status TEXT NOT NULL DEFAULT 'pending_approval',
                last_ip TEXT DEFAULT '',
                user_agent TEXT DEFAULT '',
                request_count INTEGER DEFAULT 0,
                ai_requests_today INTEGER DEFAULT 0,
                ai_quota_date TEXT,
                expires_at TEXT,
                created_at TEXT NOT NULL,
                last_seen TEXT
            );
            CREATE TABLE IF NOT EXISTS invites (
                id TEXT PRIMARY KEY,
                code_hash TEXT UNIQUE NOT NULL,
                pin_hash TEXT NOT NULL,
                label TEXT DEFAULT '',
                group_id TEXT NOT NULL DEFAULT 'adults',
                profile_override TEXT,
                auto_approve INTEGER DEFAULT 0,
                max_uses INTEGER DEFAULT 1,
                uses_count INTEGER DEFAULT 0,
                created_by TEXT DEFAULT 'admin',
                expires_at TEXT NOT NULL,
                created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS sessions (
                id TEXT PRIMARY KEY,
                token_hash TEXT UNIQUE NOT NULL,
                csrf_token TEXT NOT NULL,
                user_id TEXT,
                device_id TEXT,
                client_ip TEXT DEFAULT '',
                user_agent TEXT DEFAULT '',
                expires_at TEXT NOT NULL,
                created_at TEXT NOT NULL,
                last_seen TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS audit_log (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                ts TEXT NOT NULL,
                event TEXT NOT NULL,
                actor_user TEXT DEFAULT '',
                actor_device TEXT DEFAULT '',
                client_ip TEXT DEFAULT '',
                method TEXT DEFAULT '',
                path TEXT DEFAULT '',
                outcome TEXT DEFAULT 'ok',
                detail TEXT DEFAULT ''
            );
            CREATE TABLE IF NOT EXISTS login_attempts (
                bucket_key TEXT PRIMARY KEY,
                fail_count INTEGER NOT NULL DEFAULT 0,
                locked_until REAL NOT NULL DEFAULT 0
            );
        """)
        now = _now_iso()
        for pid, prof in BUILTIN_PROFILES.items():
            conn.execute(
                "INSERT OR IGNORE INTO profiles (id, name, description, config_json, is_builtin, updated_at) VALUES (?, ?, ?, ?, 1, ?)",
                (pid, prof["name"], prof["description"], json.dumps(prof, ensure_ascii=False), now),
            )
        for gid, grp in BUILTIN_GROUPS.items():
            conn.execute(
                "INSERT OR IGNORE INTO groups (id, name, description, profile_id, is_builtin, updated_at) VALUES (?, ?, ?, ?, 1, ?)",
                (gid, grp["name"], grp["description"], grp["profile_id"], now),
            )
    finally:
        conn.close()
    return _access_db_path(vault_dir)


def _merge_profiles(profiles: list[dict[str, Any]]) -> dict[str, Any]:
    if not profiles:
        return dict(BUILTIN_PROFILES["guest_readonly"])
    if len(profiles) == 1:
        return dict(profiles[0])

    def merge_list(key: str) -> list[str]:
        out: list[str] = []
        for p in profiles:
            vals = p.get(key) or []
            if "*" in vals:
                return ["*"]
            for v in vals:
                if v not in out:
                    out.append(str(v))
        return out

    return {
        "id": "+".join(sorted({str(p.get("id") or "custom") for p in profiles})),
        "name": " / ".join(str(p.get("name") or "") for p in profiles),
        "allowed_categories": merge_list("allowed_categories"),
        "content_rating": max((str(p.get("content_rating") or "family") for p in profiles), key=lambda r: _RATING_STRICTNESS.get(r, 1)),
        "db_access": max((str(p.get("db_access") or "none") for p in profiles), key=lambda r: _DB_RANK.get(r, 0)),
        "allowed_agents": merge_list("allowed_agents"),
        "allowed_skills": merge_list("allowed_skills"),
        "model_track": max((str(p.get("model_track") or "none") for p in profiles), key=lambda r: _MODEL_RANK.get(r, 0)),
        "allow_kiwix": any(bool(p.get("allow_kiwix")) for p in profiles),
        "allow_image_gen": any(bool(p.get("allow_image_gen")) for p in profiles),
        "allow_voice": any(bool(p.get("allow_voice")) for p in profiles),
        "allow_exports": any(bool(p.get("allow_exports")) for p in profiles),
        "mcp_scope": max((str(p.get("mcp_scope") or "none") for p in profiles), key=lambda r: _MCP_RANK.get(r, 0)),
        "allow_admin": any(bool(p.get("allow_admin")) for p in profiles),
        "allow_destructive": any(bool(p.get("allow_destructive")) for p in profiles),
        "ai_daily_quota": max(int(p.get("ai_daily_quota") or 0) for p in profiles),
        "ai_max_tokens": max(int(p.get("ai_max_tokens") or 0) for p in profiles),
        "max_concurrent_ai": max(int(p.get("max_concurrent_ai") or 0) for p in profiles),
        "allowed_cidrs": [c for p in profiles for c in (p.get("allowed_cidrs") or [])] or [],
    }


def _profile_row_to_dict(row: sqlite3.Row) -> dict[str, Any]:
    cfg = json.loads(row["config_json"])
    cfg["id"] = row["id"]
    cfg["name"] = row["name"]
    cfg["description"] = row["description"]
    cfg["is_builtin"] = bool(row["is_builtin"])
    cfg["updated_at"] = row["updated_at"]
    return cfg


class LANAccessStore:
    """Thread-safe controller for offline LAN identities, sessions, pairing & RBAC."""

    def __init__(self, vault_dir: Path):
        self.vault_dir = Path(vault_dir)
        self._lock = threading.RLock()
        init_access_db(self.vault_dir)

    def _conn(self) -> sqlite3.Connection:
        return _connect(self.vault_dir)

    def _log_audit(
        self,
        conn: sqlite3.Connection,
        event: str,
        *,
        actor_user: str = "",
        actor_device: str = "",
        client_ip: str = "",
        method: str = "",
        path: str = "",
        outcome: str = "ok",
        detail: str = "",
    ) -> None:
        conn.execute(
            "INSERT INTO audit_log (ts, event, actor_user, actor_device, client_ip, method, path, outcome, detail) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (_now_iso(), event, actor_user, actor_device, client_ip, method, path, outcome, str(detail)[:400]),
        )

    def record_audit(self, event: str, **kwargs: Any) -> None:
        with self._lock:
            conn = self._conn()
            try:
                self._log_audit(conn, event, **kwargs)
            finally:
                conn.close()

    def list_audit(self, *, limit: int = 100, event_filter: str = "") -> list[dict[str, Any]]:
        with self._lock:
            conn = self._conn()
            try:
                if event_filter:
                    rows = conn.execute(
                        "SELECT * FROM audit_log WHERE event LIKE ? OR detail LIKE ? ORDER BY id DESC LIMIT ?",
                        (f"%{event_filter}%", f"%{event_filter}%", max(1, min(500, int(limit)))),
                    ).fetchall()
                else:
                    rows = conn.execute(
                        "SELECT * FROM audit_log ORDER BY id DESC LIMIT ?",
                        (max(1, min(500, int(limit))),),
                    ).fetchall()
                return [dict(r) for r in rows]
            finally:
                conn.close()

    def has_admin(self) -> bool:
        with self._lock:
            conn = self._conn()
            try:
                row = conn.execute(
                    "SELECT COUNT(*) AS n FROM users u "
                    "JOIN user_groups ug ON ug.user_id = u.id "
                    "WHERE ug.group_id = 'admins' AND u.status = 'active'"
                ).fetchone()
                return bool(row and int(row["n"]) > 0)
            finally:
                conn.close()

    # ── Profiles & Groups ─────────────────────────────────────────────────────

    def list_profiles(self) -> list[dict[str, Any]]:
        with self._lock:
            conn = self._conn()
            try:
                rows = conn.execute("SELECT * FROM profiles ORDER BY is_builtin DESC, id").fetchall()
                return [_profile_row_to_dict(r) for r in rows]
            finally:
                conn.close()

    def upsert_profile(self, prof: dict[str, Any], *, actor: str = "admin", client_ip: str = "") -> dict[str, Any]:
        pid = str(prof.get("id") or "").strip().lower().replace(" ", "_")
        if not pid or not all(c.isalnum() or c in "_-" for c in pid):
            raise ValueError("Profile id must be alphanumeric with '_' or '-'")
        name = str(prof.get("name") or pid).strip()
        desc = str(prof.get("description") or "").strip()
        base = dict(BUILTIN_PROFILES.get(pid) or BUILTIN_PROFILES["guest_readonly"])
        for k in (
            "allowed_categories", "content_rating", "db_access", "allowed_agents", "allowed_skills",
            "model_track", "allow_kiwix", "allow_image_gen", "allow_voice", "allow_exports",
            "mcp_scope", "allow_admin", "allow_destructive", "ai_daily_quota", "ai_max_tokens",
            "max_concurrent_ai", "allowed_cidrs", "quiet_hours",
        ):
            if k in prof and prof[k] is not None:
                base[k] = prof[k]
        base["id"] = pid
        base["name"] = name
        base["description"] = desc
        now = _now_iso()
        with self._lock:
            conn = self._conn()
            try:
                cur = conn.execute("SELECT is_builtin FROM profiles WHERE id = ?", (pid,)).fetchone()
                is_bi = int(cur["is_builtin"]) if cur else 0
                base["is_builtin"] = bool(is_bi)
                conn.execute(
                    "INSERT INTO profiles (id, name, description, config_json, is_builtin, updated_at) "
                    "VALUES (?, ?, ?, ?, ?, ?) "
                    "ON CONFLICT(id) DO UPDATE SET name=excluded.name, description=excluded.description, "
                    "config_json=excluded.config_json, updated_at=excluded.updated_at",
                    (pid, name, desc, json.dumps(base, ensure_ascii=False), is_bi, now),
                )
                self._log_audit(conn, "profile_saved", actor_user=actor, client_ip=client_ip, detail=pid)
                return {**base, "updated_at": now}
            finally:
                conn.close()

    def list_groups(self) -> list[dict[str, Any]]:
        with self._lock:
            conn = self._conn()
            try:
                rows = conn.execute(
                    "SELECT g.*, p.name AS profile_name, "
                    "(SELECT COUNT(*) FROM user_groups ug WHERE ug.group_id = g.id) AS user_count, "
                    "(SELECT COUNT(*) FROM devices d WHERE d.group_id = g.id AND d.status = 'active') AS device_count "
                    "FROM groups g LEFT JOIN profiles p ON p.id = g.profile_id ORDER BY g.is_builtin DESC, g.id"
                ).fetchall()
                return [{**dict(r), "is_builtin": bool(r["is_builtin"])} for r in rows]
            finally:
                conn.close()

    def upsert_group(self, grp: dict[str, Any], *, actor: str = "admin", client_ip: str = "") -> dict[str, Any]:
        gid = str(grp.get("id") or "").strip().lower().replace(" ", "_")
        if not gid or not all(c.isalnum() or c in "_-" for c in gid):
            raise ValueError("Group id must be alphanumeric with '_' or '-'")
        name = str(grp.get("name") or gid).strip()
        desc = str(grp.get("description") or "").strip()
        pid = str(grp.get("profile_id") or "guest_readonly").strip()
        now = _now_iso()
        with self._lock:
            conn = self._conn()
            try:
                if not conn.execute("SELECT 1 FROM profiles WHERE id = ?", (pid,)).fetchone():
                    raise ValueError(f"Unknown profile_id: {pid}")
                cur = conn.execute("SELECT is_builtin FROM groups WHERE id = ?", (gid,)).fetchone()
                is_bi = int(cur["is_builtin"]) if cur else 0
                conn.execute(
                    "INSERT INTO groups (id, name, description, profile_id, is_builtin, updated_at) "
                    "VALUES (?, ?, ?, ?, ?, ?) "
                    "ON CONFLICT(id) DO UPDATE SET name=excluded.name, description=excluded.description, "
                    "profile_id=excluded.profile_id, updated_at=excluded.updated_at",
                    (gid, name, desc, pid, is_bi, now),
                )
                self._log_audit(conn, "group_saved", actor_user=actor, client_ip=client_ip, detail=f"{gid}->{pid}")
                return {"id": gid, "name": name, "description": desc, "profile_id": pid, "is_builtin": bool(is_bi), "updated_at": now}
            finally:
                conn.close()

    def _effective_profile_conn(
        self,
        conn: sqlite3.Connection,
        *,
        group_ids: list[str],
        profile_override: str | None = None,
    ) -> dict[str, Any]:
        if profile_override:
            row = conn.execute("SELECT * FROM profiles WHERE id = ?", (profile_override,)).fetchone()
            if row:
                return _profile_row_to_dict(row)
        profs: list[dict[str, Any]] = []
        for gid in group_ids:
            row = conn.execute(
                "SELECT p.* FROM groups g JOIN profiles p ON p.id = g.profile_id WHERE g.id = ?",
                (gid,),
            ).fetchone()
            if row:
                profs.append(_profile_row_to_dict(row))
        return _merge_profiles(profs)

    # ── Users ─────────────────────────────────────────────────────────────────

    def create_user(
        self,
        username: str,
        password: str,
        *,
        display_name: str | None = None,
        groups: list[str] | None = None,
        profile_override: str | None = None,
        actor: str = "admin",
        client_ip: str = "",
    ) -> dict[str, Any]:
        uname = str(username or "").strip().lower()
        if not uname or len(uname) < 2 or not all(c.isalnum() or c in "._-" for c in uname):
            raise ValueError("Username must be at least 2 characters (alphanumeric, ., _, -)")
        if not password or len(password) < 4:
            raise ValueError("Password or PIN must be at least 4 characters")
        gids = [str(g).strip() for g in (groups or ["adults"]) if str(g).strip()]
        uid = "u_" + secrets.token_hex(6)
        recovery_code = f"OKV-{secrets.token_hex(2).upper()}-{secrets.token_hex(2).upper()}-{secrets.token_hex(2).upper()}"
        now = _now_iso()
        with self._lock:
            conn = self._conn()
            try:
                if profile_override and not conn.execute("SELECT 1 FROM profiles WHERE id = ?", (profile_override,)).fetchone():
                    raise ValueError(f"Unknown profile_override: {profile_override}")
                for gid in gids:
                    if not conn.execute("SELECT 1 FROM groups WHERE id = ?", (gid,)).fetchone():
                        raise ValueError(f"Unknown group: {gid}")
                conn.execute(
                    "INSERT INTO users (id, username, display_name, password_hash, recovery_hash, status, profile_override, created_at) "
                    "VALUES (?, ?, ?, ?, ?, 'active', ?, ?)",
                    (uid, uname, str(display_name or uname).strip(), hash_password(password), hash_password(recovery_code), profile_override or None, now),
                )
                for gid in gids:
                    conn.execute("INSERT OR IGNORE INTO user_groups (user_id, group_id) VALUES (?, ?)", (uid, gid))
                self._log_audit(conn, "user_created", actor_user=actor, client_ip=client_ip, detail=f"{uname} groups={gids}")
                return {
                    "id": uid,
                    "username": uname,
                    "display_name": str(display_name or uname).strip(),
                    "status": "active",
                    "groups": gids,
                    "profile_override": profile_override or None,
                    "recovery_code": recovery_code,  # shown once at creation time
                    "created_at": now,
                }
            finally:
                conn.close()

    def update_user(
        self,
        user_id: str,
        *,
        display_name: str | None = None,
        status: str | None = None,
        password: str | None = None,
        groups: list[str] | None = None,
        profile_override: str | None = "__KEEP__",
        actor: str = "admin",
        client_ip: str = "",
    ) -> dict[str, Any]:
        with self._lock:
            conn = self._conn()
            try:
                row = conn.execute("SELECT * FROM users WHERE id = ? OR username = ?", (user_id, user_id.lower())).fetchone()
                if not row:
                    raise ValueError(f"Unknown user: {user_id}")
                uid = row["id"]
                if status is not None:
                    if status not in ("active", "suspended"):
                        raise ValueError("Status must be 'active' or 'suspended'")
                    conn.execute("UPDATE users SET status = ? WHERE id = ?", (status, uid))
                    if status == "suspended":
                        conn.execute("DELETE FROM sessions WHERE user_id = ?", (uid,))
                if display_name is not None:
                    conn.execute("UPDATE users SET display_name = ? WHERE id = ?", (str(display_name).strip(), uid))
                if password:
                    if len(password) < 4:
                        raise ValueError("Password or PIN must be at least 4 characters")
                    conn.execute("UPDATE users SET password_hash = ? WHERE id = ?", (hash_password(password), uid))
                    conn.execute("DELETE FROM sessions WHERE user_id = ?", (uid,))
                if profile_override != "__KEEP__":
                    if profile_override and not conn.execute("SELECT 1 FROM profiles WHERE id = ?", (profile_override,)).fetchone():
                        raise ValueError(f"Unknown profile_override: {profile_override}")
                    conn.execute("UPDATE users SET profile_override = ? WHERE id = ?", (profile_override or None, uid))
                if groups is not None:
                    gids = [str(g).strip() for g in groups if str(g).strip()]
                    for gid in gids:
                        if not conn.execute("SELECT 1 FROM groups WHERE id = ?", (gid,)).fetchone():
                            raise ValueError(f"Unknown group: {gid}")
                    conn.execute("DELETE FROM user_groups WHERE user_id = ?", (uid,))
                    for gid in gids:
                        conn.execute("INSERT OR IGNORE INTO user_groups (user_id, group_id) VALUES (?, ?)", (uid, gid))
                self._log_audit(conn, "user_updated", actor_user=actor, client_ip=client_ip, detail=row["username"])
                return self._user_summary_conn(conn, uid)
            finally:
                conn.close()

    def _user_summary_conn(self, conn: sqlite3.Connection, uid: str) -> dict[str, Any]:
        row = conn.execute("SELECT id, username, display_name, status, profile_override, ai_requests_today, ai_quota_date, created_at, last_login FROM users WHERE id = ?", (uid,)).fetchone()
        if not row:
            raise ValueError(f"Unknown user id: {uid}")
        gids = [r["group_id"] for r in conn.execute("SELECT group_id FROM user_groups WHERE user_id = ? ORDER BY group_id", (uid,)).fetchall()]
        eff = self._effective_profile_conn(conn, group_ids=gids, profile_override=row["profile_override"])
        return {
            **dict(row),
            "groups": gids,
            "effective_profile_id": eff["id"],
            "effective_profile_name": eff["name"],
        }

    def list_users(self) -> list[dict[str, Any]]:
        with self._lock:
            conn = self._conn()
            try:
                rows = conn.execute("SELECT id FROM users ORDER BY username").fetchall()
                return [self._user_summary_conn(conn, r["id"]) for r in rows]
            finally:
                conn.close()

    # ── Authentication & Sessions ─────────────────────────────────────────────

    def _check_backoff(self, conn: sqlite3.Connection, bucket: str) -> float:
        row = conn.execute("SELECT locked_until FROM login_attempts WHERE bucket_key = ?", (bucket,)).fetchone()
        if not row:
            return 0.0
        rem = float(row["locked_until"]) - time.time()
        return rem if rem > 0 else 0.0

    def _note_fail(self, conn: sqlite3.Connection, bucket: str) -> None:
        row = conn.execute("SELECT fail_count FROM login_attempts WHERE bucket_key = ?", (bucket,)).fetchone()
        fails = (int(row["fail_count"]) if row else 0) + 1
        lock_for = 0.0
        if fails >= 5:
            lock_for = min(300.0, 5.0 * (2 ** min(fails - 5, 6)))
        conn.execute(
            "INSERT INTO login_attempts (bucket_key, fail_count, locked_until) VALUES (?, ?, ?) "
            "ON CONFLICT(bucket_key) DO UPDATE SET fail_count=excluded.fail_count, locked_until=excluded.locked_until",
            (bucket, fails, time.time() + lock_for),
        )

    def _clear_fail(self, conn: sqlite3.Connection, bucket: str) -> None:
        conn.execute("DELETE FROM login_attempts WHERE bucket_key = ?", (bucket,))

    def authenticate_user(
        self,
        username: str,
        password: str,
        *,
        client_ip: str = "",
        user_agent: str = "",
        ttl_hours: int = 24,
    ) -> dict[str, Any]:
        uname = str(username or "").strip().lower()
        bucket = f"{client_ip}:{uname}"
        with self._lock:
            conn = self._conn()
            try:
                wait_s = self._check_backoff(conn, bucket)
                if wait_s > 0:
                    self._log_audit(conn, "login_blocked", actor_user=uname, client_ip=client_ip, outcome="locked", detail=f"retry_in={int(wait_s)}s")
                    return {"ok": False, "error": f"Too many failed attempts. Try again in {int(wait_s) + 1}s.", "retry_after": int(wait_s) + 1}
                row = conn.execute("SELECT * FROM users WHERE username = ?", (uname,)).fetchone()
                if not row or row["status"] != "active" or not verify_password(password, row["password_hash"]):
                    self._note_fail(conn, bucket)
                    self._log_audit(conn, "login_failed", actor_user=uname, client_ip=client_ip, outcome="denied")
                    return {"ok": False, "error": "Invalid username or password"}
                self._clear_fail(conn, bucket)
                raw_tok = "okv_sess_" + secrets.token_urlsafe(32)
                csrf_tok = secrets.token_urlsafe(18)
                sid = "s_" + secrets.token_hex(6)
                now = _now_iso()
                exp = (_utcnow() + dt.timedelta(hours=max(1, int(ttl_hours)))).isoformat(timespec="seconds")
                conn.execute(
                    "INSERT INTO sessions (id, token_hash, csrf_token, user_id, client_ip, user_agent, expires_at, created_at, last_seen) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (sid, sha256_token(raw_tok), csrf_tok, row["id"], client_ip, user_agent[:200], exp, now, now),
                )
                conn.execute("UPDATE users SET last_login = ? WHERE id = ?", (now, row["id"]))
                self._log_audit(conn, "login_ok", actor_user=uname, client_ip=client_ip, detail=f"session={sid}")
                gids = [r["group_id"] for r in conn.execute("SELECT group_id FROM user_groups WHERE user_id = ?", (row["id"],)).fetchall()]
                eff = self._effective_profile_conn(conn, group_ids=gids, profile_override=row["profile_override"])
                return {
                    "ok": True,
                    "session_token": raw_tok,
                    "csrf_token": csrf_tok,
                    "expires_at": exp,
                    "principal": {
                        "kind": "user",
                        "user_id": row["id"],
                        "username": row["username"],
                        "display_name": row["display_name"],
                        "groups": gids,
                        "profile": eff,
                    },
                }
            finally:
                conn.close()

    def resolve_session(self, raw_session_token: str) -> dict[str, Any] | None:
        if not raw_session_token:
            return None
        th = sha256_token(raw_session_token)
        with self._lock:
            conn = self._conn()
            try:
                srow = conn.execute("SELECT * FROM sessions WHERE token_hash = ?", (th,)).fetchone()
                if not srow:
                    return None
                if str(srow["expires_at"]) < _now_iso():
                    conn.execute("DELETE FROM sessions WHERE id = ?", (srow["id"],))
                    return None
                if srow["user_id"]:
                    urow = conn.execute("SELECT * FROM users WHERE id = ?", (srow["user_id"],)).fetchone()
                    if not urow or urow["status"] != "active":
                        conn.execute("DELETE FROM sessions WHERE id = ?", (srow["id"],))
                        return None
                    conn.execute("UPDATE sessions SET last_seen = ? WHERE id = ?", (_now_iso(), srow["id"]))
                    gids = [r["group_id"] for r in conn.execute("SELECT group_id FROM user_groups WHERE user_id = ?", (urow["id"],)).fetchall()]
                    eff = self._effective_profile_conn(conn, group_ids=gids, profile_override=urow["profile_override"])
                    return {
                        "kind": "user",
                        "auth_via": "cookie",
                        "session_id": srow["id"],
                        "csrf_token": srow["csrf_token"],
                        "user_id": urow["id"],
                        "username": urow["username"],
                        "display_name": urow["display_name"],
                        "groups": gids,
                        "profile": eff,
                    }
                if srow["device_id"]:
                    drow = conn.execute("SELECT * FROM devices WHERE id = ?", (srow["device_id"],)).fetchone()
                    if not drow or drow["status"] != "active":
                        conn.execute("DELETE FROM sessions WHERE id = ?", (srow["id"],))
                        return None
                    if drow["expires_at"] and str(drow["expires_at"]) < _now_iso():
                        return None
                    conn.execute("UPDATE sessions SET last_seen = ? WHERE id = ?", (_now_iso(), srow["id"]))
                    conn.execute("UPDATE devices SET last_seen = ?, request_count = request_count + 1 WHERE id = ?", (_now_iso(), drow["id"]))
                    eff = self._effective_profile_conn(conn, group_ids=[drow["group_id"]], profile_override=drow["profile_override"])
                    return {
                        "kind": "device",
                        "auth_via": "cookie",
                        "session_id": srow["id"],
                        "csrf_token": srow["csrf_token"],
                        "device_id": drow["id"],
                        "device_name": drow["name"],
                        "username": drow["name"],
                        "groups": [drow["group_id"]],
                        "profile": eff,
                    }
                return None
            finally:
                conn.close()

    def resolve_bearer(self, raw_token: str, *, client_ip: str = "") -> dict[str, Any] | None:
        if not raw_token or not raw_token.startswith("okv_dev_"):
            return None
        th = sha256_token(raw_token)
        with self._lock:
            conn = self._conn()
            try:
                drow = conn.execute("SELECT * FROM devices WHERE token_hash = ?", (th,)).fetchone()
                if not drow or drow["status"] != "active":
                    return None
                if drow["expires_at"] and str(drow["expires_at"]) < _now_iso():
                    return None
                eff = self._effective_profile_conn(conn, group_ids=[drow["group_id"]], profile_override=drow["profile_override"])
                if not _ip_in_cidrs(client_ip, eff.get("allowed_cidrs")):
                    return None
                conn.execute(
                    "UPDATE devices SET last_seen = ?, last_ip = ?, request_count = request_count + 1 WHERE id = ?",
                    (_now_iso(), client_ip, drow["id"]),
                )
                return {
                    "kind": "device",
                    "auth_via": "bearer",
                    "device_id": drow["id"],
                    "device_name": drow["name"],
                    "username": drow["name"],
                    "user_id": drow["user_id"],
                    "groups": [drow["group_id"]],
                    "profile": eff,
                }
            finally:
                conn.close()

    def revoke_session(self, raw_session_token: str) -> None:
        if not raw_session_token:
            return
        with self._lock:
            conn = self._conn()
            try:
                conn.execute("DELETE FROM sessions WHERE token_hash = ?", (sha256_token(raw_session_token),))
            finally:
                conn.close()

    def revoke_all_sessions(self, *, actor: str = "admin", client_ip: str = "") -> int:
        with self._lock:
            conn = self._conn()
            try:
                cur = conn.execute("DELETE FROM sessions")
                n = int(cur.rowcount or 0)
                self._log_audit(conn, "sessions_revoked_all", actor_user=actor, client_ip=client_ip, detail=f"count={n}")
                return n
            finally:
                conn.close()

    # ── Invites / QR Pairing & Device Management ──────────────────────────────

    def create_invite(
        self,
        *,
        label: str = "Household Device",
        group_id: str = "adults",
        profile_override: str | None = None,
        auto_approve: bool = False,
        ttl_minutes: int = 60,
        max_uses: int = 1,
        actor: str = "admin",
        client_ip: str = "",
    ) -> dict[str, Any]:
        iid = "inv_" + secrets.token_hex(5)
        code = secrets.token_urlsafe(12)
        pin = f"{secrets.randbelow(900000) + 100000}"
        now = _now_iso()
        exp = (_utcnow() + dt.timedelta(minutes=max(5, int(ttl_minutes)))).isoformat(timespec="seconds")
        with self._lock:
            conn = self._conn()
            try:
                if not conn.execute("SELECT 1 FROM groups WHERE id = ?", (group_id,)).fetchone():
                    raise ValueError(f"Unknown group_id: {group_id}")
                if profile_override and not conn.execute("SELECT 1 FROM profiles WHERE id = ?", (profile_override,)).fetchone():
                    raise ValueError(f"Unknown profile_override: {profile_override}")
                conn.execute(
                    "INSERT INTO invites (id, code_hash, pin_hash, label, group_id, profile_override, auto_approve, max_uses, created_by, expires_at, created_at) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (iid, sha256_token(code), sha256_token(pin), str(label).strip(), group_id, profile_override or None, 1 if auto_approve else 0, max(1, int(max_uses)), actor, exp, now),
                )
                self._log_audit(conn, "invite_created", actor_user=actor, client_ip=client_ip, detail=f"{iid} group={group_id} auto={auto_approve}")
                return {
                    "id": iid,
                    "code": code,
                    "pin": pin,
                    "label": str(label).strip(),
                    "group_id": group_id,
                    "profile_override": profile_override or None,
                    "auto_approve": bool(auto_approve),
                    "max_uses": max(1, int(max_uses)),
                    "expires_at": exp,
                    "created_at": now,
                }
            finally:
                conn.close()

    def pair_device(
        self,
        *,
        code_or_pin: str,
        device_name: str,
        device_type: str = "phone",
        os_name: str = "",
        client_ip: str = "",
        user_agent: str = "",
    ) -> dict[str, Any]:
        raw = str(code_or_pin or "").strip()
        if not raw:
            return {"ok": False, "error": "Invite code or 6-digit PIN is required"}
        ch = sha256_token(raw)
        now = _now_iso()
        with self._lock:
            conn = self._conn()
            try:
                inv = conn.execute(
                    "SELECT * FROM invites WHERE code_hash = ? OR pin_hash = ? ORDER BY created_at DESC LIMIT 1",
                    (ch, ch),
                ).fetchone()
                if not inv:
                    self._log_audit(conn, "pair_failed", client_ip=client_ip, outcome="denied", detail="unknown_code")
                    return {"ok": False, "error": "Invalid invite code or PIN"}
                if str(inv["expires_at"]) < now:
                    return {"ok": False, "error": "Invite code has expired"}
                if int(inv["uses_count"]) >= int(inv["max_uses"]):
                    return {"ok": False, "error": "Invite code has already been used"}
                conn.execute("UPDATE invites SET uses_count = uses_count + 1 WHERE id = ?", (inv["id"],))
                did = "dev_" + secrets.token_hex(6)
                dev_tok = "okv_dev_" + secrets.token_urlsafe(32)
                status = "active" if int(inv["auto_approve"]) == 1 else "pending_approval"
                dname = str(device_name or f"{device_type}-{did[-4:]}").strip()[:64]
                conn.execute(
                    "INSERT INTO devices (id, name, device_type, os_name, group_id, profile_override, token_hash, token_prefix, status, last_ip, user_agent, created_at, last_seen) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (did, dname, device_type[:24], os_name[:40], inv["group_id"], inv["profile_override"], sha256_token(dev_tok), dev_tok[:14], status, client_ip, user_agent[:200], now, now),
                )
                sess_tok = None
                csrf_tok = None
                if status == "active":
                    sess_tok = "okv_sess_" + secrets.token_urlsafe(32)
                    csrf_tok = secrets.token_urlsafe(18)
                    exp = (_utcnow() + dt.timedelta(days=30)).isoformat(timespec="seconds")
                    conn.execute(
                        "INSERT INTO sessions (id, token_hash, csrf_token, device_id, client_ip, user_agent, expires_at, created_at, last_seen) "
                        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                        ("s_" + secrets.token_hex(6), sha256_token(sess_tok), csrf_tok, did, client_ip, user_agent[:200], exp, now, now),
                    )
                self._log_audit(conn, "device_paired", actor_device=dname, client_ip=client_ip, detail=f"{did} status={status} group={inv['group_id']}")
                return {
                    "ok": True,
                    "device_id": did,
                    "name": dname,
                    "status": status,
                    "group_id": inv["group_id"],
                    "device_token": dev_tok if status == "active" else None,
                    "pending_device_token": dev_tok if status == "pending_approval" else None,
                    "session_token": sess_tok,
                    "csrf_token": csrf_tok,
                    "message": "Device approved and ready!" if status == "active" else "Device registered — waiting for Admin approval in Network & Access -> Devices.",
                }
            finally:
                conn.close()

    def list_devices(self) -> list[dict[str, Any]]:
        with self._lock:
            conn = self._conn()
            try:
                rows = conn.execute(
                    "SELECT id, name, device_type, os_name, user_id, group_id, profile_override, token_prefix, status, last_ip, request_count, ai_requests_today, ai_quota_date, expires_at, created_at, last_seen "
                    "FROM devices ORDER BY CASE status WHEN 'pending_approval' THEN 0 WHEN 'active' THEN 1 WHEN 'paused' THEN 2 ELSE 3 END, last_seen DESC"
                ).fetchall()
                return [dict(r) for r in rows]
            finally:
                conn.close()

    def set_device_status(
        self,
        device_id: str,
        status: str,
        *,
        group_id: str | None = None,
        rotate_token: bool = False,
        actor: str = "admin",
        client_ip: str = "",
    ) -> dict[str, Any]:
        if status not in ("pending_approval", "active", "paused", "revoked"):
            raise ValueError("Invalid device status")
        with self._lock:
            conn = self._conn()
            try:
                drow = conn.execute("SELECT * FROM devices WHERE id = ?", (device_id,)).fetchone()
                if not drow:
                    raise ValueError(f"Unknown device: {device_id}")
                new_tok = None
                if group_id:
                    if not conn.execute("SELECT 1 FROM groups WHERE id = ?", (group_id,)).fetchone():
                        raise ValueError(f"Unknown group_id: {group_id}")
                    conn.execute("UPDATE devices SET group_id = ? WHERE id = ?", (group_id, device_id))
                conn.execute("UPDATE devices SET status = ? WHERE id = ?", (status, device_id))
                if status in ("paused", "revoked"):
                    conn.execute("DELETE FROM sessions WHERE device_id = ?", (device_id,))
                if rotate_token:
                    new_tok = "okv_dev_" + secrets.token_urlsafe(32)
                    conn.execute("UPDATE devices SET token_hash = ?, token_prefix = ? WHERE id = ?", (sha256_token(new_tok), new_tok[:14], device_id))
                    conn.execute("DELETE FROM sessions WHERE device_id = ?", (device_id,))
                self._log_audit(conn, f"device_{status}", actor_user=actor, actor_device=drow["name"], client_ip=client_ip, detail=f"{device_id} rotate={rotate_token}")
                out = dict(conn.execute("SELECT id, name, device_type, os_name, group_id, token_prefix, status, last_ip, request_count, last_seen FROM devices WHERE id = ?", (device_id,)).fetchone())
                if new_tok:
                    out["new_device_token"] = new_tok
                return out
            finally:
                conn.close()

    def list_invites(self) -> list[dict[str, Any]]:
        with self._lock:
            conn = self._conn()
            try:
                rows = conn.execute(
                    "SELECT id, label, group_id, profile_override, auto_approve, max_uses, uses_count, created_by, expires_at, created_at "
                    "FROM invites ORDER BY created_at DESC LIMIT 50"
                ).fetchall()
                return [{**dict(r), "auto_approve": bool(r["auto_approve"])} for r in rows]
            finally:
                conn.close()

    def check_and_consume_ai_quota(self, principal: dict[str, Any]) -> tuple[bool, str]:
        if principal.get("kind") == "host_console":
            return True, ""
        prof = principal.get("profile") or {}
        limit = int(prof.get("ai_daily_quota") or 0)
        if limit <= 0 or str(prof.get("model_track") or "none") == "none":
            return False, "AI chat is disabled for your access profile."
        today = _today_iso()
        with self._lock:
            conn = self._conn()
            try:
                if principal.get("user_id"):
                    row = conn.execute("SELECT ai_requests_today, ai_quota_date FROM users WHERE id = ?", (principal["user_id"],)).fetchone()
                    used = int(row["ai_requests_today"] or 0) if (row and row["ai_quota_date"] == today) else 0
                    if used >= limit:
                        return False, f"Daily AI quota reached ({used}/{limit})."
                    conn.execute("UPDATE users SET ai_requests_today = ?, ai_quota_date = ? WHERE id = ?", (used + 1, today, principal["user_id"]))
                    return True, ""
                if principal.get("device_id"):
                    row = conn.execute("SELECT ai_requests_today, ai_quota_date FROM devices WHERE id = ?", (principal["device_id"],)).fetchone()
                    used = int(row["ai_requests_today"] or 0) if (row and row["ai_quota_date"] == today) else 0
                    if used >= limit:
                        return False, f"Daily AI quota reached ({used}/{limit})."
                    conn.execute("UPDATE devices SET ai_requests_today = ?, ai_quota_date = ? WHERE id = ?", (used + 1, today, principal["device_id"]))
                    return True, ""
                return False, "AI access requires an authenticated user or device."
            finally:
                conn.close()

    # ── Authenticated Encrypted Portable Config Backup ────────────────────────

    def export_encrypted_backup(self, passphrase: str) -> dict[str, Any]:
        if not passphrase or len(passphrase) < 6:
            raise ValueError("Backup passphrase must be at least 6 characters")
        with self._lock:
            conn = self._conn()
            try:
                payload = {
                    "schema_version": 1,
                    "exported_at": _now_iso(),
                    "profiles": [dict(r) for r in conn.execute("SELECT * FROM profiles").fetchall()],
                    "groups": [dict(r) for r in conn.execute("SELECT * FROM groups").fetchall()],
                    "users": [dict(r) for r in conn.execute("SELECT * FROM users").fetchall()],
                    "user_groups": [dict(r) for r in conn.execute("SELECT * FROM user_groups").fetchall()],
                    "devices": [dict(r) for r in conn.execute("SELECT * FROM devices").fetchall()],
                }
            finally:
                conn.close()
        raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        salt = secrets.token_bytes(16)
        nonce = secrets.token_bytes(16)
        key = _derive_backup_key(passphrase, salt)
        ct = _stream_xor(raw, key, nonce)
        mac = hmac.new(key[32:], salt + nonce + ct, hashlib.sha256).hexdigest()
        return {
            "okv_backup": "v1",
            "salt": base64.b64encode(salt).decode("ascii"),
            "nonce": base64.b64encode(nonce).decode("ascii"),
            "ciphertext": base64.b64encode(ct).decode("ascii"),
            "hmac_sha256": mac,
        }

    def import_encrypted_backup(self, envelope: dict[str, Any], passphrase: str, *, actor: str = "admin", client_ip: str = "") -> dict[str, Any]:
        if envelope.get("okv_backup") != "v1":
            raise ValueError("Unsupported backup format")
        salt = base64.b64decode(envelope["salt"])
        nonce = base64.b64decode(envelope["nonce"])
        ct = base64.b64decode(envelope["ciphertext"])
        key = _derive_backup_key(passphrase, salt)
        expected_mac = hmac.new(key[32:], salt + nonce + ct, hashlib.sha256).hexdigest()
        if not hmac.compare_digest(expected_mac, str(envelope.get("hmac_sha256") or "")):
            raise ValueError("Wrong passphrase or corrupted backup file")
        data = json.loads(_stream_xor(ct, key, nonce).decode("utf-8"))
        with self._lock:
            conn = self._conn()
            try:
                for tbl, cols in (
                    ("profiles", ("id", "name", "description", "config_json", "is_builtin", "updated_at")),
                    ("groups", ("id", "name", "description", "profile_id", "is_builtin", "updated_at")),
                    ("users", ("id", "username", "display_name", "password_hash", "recovery_hash", "status", "profile_override", "ai_requests_today", "ai_quota_date", "created_at", "last_login")),
                    ("user_groups", ("user_id", "group_id")),
                    ("devices", ("id", "name", "device_type", "os_name", "user_id", "group_id", "profile_override", "token_hash", "token_prefix", "status", "last_ip", "user_agent", "request_count", "ai_requests_today", "ai_quota_date", "expires_at", "created_at", "last_seen")),
                ):
                    placeholders = ",".join("?" for _ in cols)
                    col_list = ",".join(cols)
                    for row in data.get(tbl) or []:
                        conn.execute(
                            f"INSERT OR REPLACE INTO {tbl} ({col_list}) VALUES ({placeholders})",
                            tuple(row.get(c) for c in cols),
                        )
                self._log_audit(conn, "backup_imported", actor_user=actor, client_ip=client_ip, detail=f"users={len(data.get('users') or [])} devices={len(data.get('devices') or [])}")
            finally:
                conn.close()
        return {
            "ok": True,
            "users": len(data.get("users") or []),
            "groups": len(data.get("groups") or []),
            "profiles": len(data.get("profiles") or []),
            "devices": len(data.get("devices") or []),
        }


def _derive_backup_key(passphrase: str, salt: bytes) -> bytes:
    pw = passphrase.encode("utf-8")
    if hasattr(hashlib, "scrypt"):
        return hashlib.scrypt(pw, salt=salt, n=16384, r=8, p=1, dklen=64)
    return hashlib.pbkdf2_hmac("sha256", pw, salt, 200_000, dklen=64)


def _stream_xor(data: bytes, key: bytes, nonce: bytes) -> bytes:
    """Pure-stdlib counter-mode SHA-256 stream cipher paired with Encrypt-then-MAC."""
    enc_key = key[:32]
    out = bytearray(len(data))
    counter = 0
    pos = 0
    while pos < len(data):
        block = hashlib.sha256(enc_key + nonce + counter.to_bytes(8, "big")).digest()
        chunk = data[pos : pos + 32]
        for i, b in enumerate(chunk):
            out[pos + i] = b ^ block[i]
        pos += len(chunk)
        counter += 1
    return bytes(out)


# ── Single Authoritative RBAC Request Policy Evaluator ───────────────────────

def host_console_principal() -> dict[str, Any]:
    return {
        "kind": "host_console",
        "auth_via": "loopback",
        "username": "host-console",
        "display_name": "Host Console (localhost)",
        "groups": ["admins"],
        "profile": dict(BUILTIN_PROFILES["admin_full"]),
    }


def kiosk_guest_principal() -> dict[str, Any]:
    return {
        "kind": "kiosk",
        "auth_via": "kiosk",
        "username": "kiosk-guest",
        "display_name": "Read-Only Kiosk Guest",
        "groups": ["guests"],
        "profile": {
            **BUILTIN_PROFILES["guest_readonly"],
            "allow_exports": False,
            "allow_voice": False,
            "allow_image_gen": False,
            "mcp_scope": "none",
            "model_track": "none",
            "db_access": "fts_search",
        },
    }


def evaluate_request_policy(
    method: str,
    path: str,
    *,
    principal: dict[str, Any] | None,
    is_loopback: bool,
    lan_mode: bool,
    lan_config: dict[str, Any],
) -> tuple[bool, int, str]:
    """Return `(allowed, http_status, reason)`.

    Default localhost behavior (`not lan_mode` and `not require_auth_localhost`) stays 100% open.
    In LAN mode (`--lan`), every non-public route is deny-by-default.
    """
    m = method.upper()
    # Physical host console (`is_loopback=True`, not forwarded by Caddy) stays open unless
    # `require_auth_localhost` is explicitly enabled, so owners can always finish setup or lock down.
    if is_loopback and not bool(lan_config.get("require_auth_localhost", False)):
        return True, 200, "host_console"

    if m == "GET" and path in _PUBLIC_EXACT_GET:
        return True, 200, "public"
    if m == "POST" and path in _PUBLIC_EXACT_POST:
        return True, 200, "public"
    if m == "GET" and path in _STATIC_SHELL_PATHS:
        return True, 200, "static_shell"

    kiosk_enabled = bool(lan_config.get("kiosk_mode", False))
    allow_remote_destructive = bool(lan_config.get("allow_remote_admin_destructive", False))

    eff_p = principal
    if eff_p is None and kiosk_enabled:
        eff_p = kiosk_guest_principal()

    if eff_p is None:
        return False, 401, "Authentication required for LAN access"

    prof = eff_p.get("profile") or {}
    is_kiosk = eff_p.get("kind") == "kiosk"
    is_admin = bool(prof.get("allow_admin"))

    # Host-console lock for destructive endpoints (even for Admins over LAN!)
    if path in DESTRUCTIVE_HOST_PATHS and not is_loopback and not (is_admin and allow_remote_destructive):
        return False, 403, "Host-console only: run from 127.0.0.1 or enable remote Admin destructive actions."

    # Admin-only LAN & management routes
    admin_prefixes = (
        "/api/lan/users", "/api/lan/groups", "/api/lan/profiles", "/api/lan/devices",
        "/api/lan/invites", "/api/lan/audit", "/api/lan/sessions", "/api/lan/firewall",
        "/api/lan/caddyfile", "/api/lan/join-card", "/api/lan/backup", "/api/lan/setup",
        "/api/drives", "/api/transfers", "/api/db/build", "/api/db/remove",
        "/api/collections", "/api/sync-catalog", "/api/site/build", "/api/open-browser",
        "/api/onboarding", "/api/android/adb-install", "/api/archive/sync", "/api/3d/sync",
        "/api/resilience/sync", "/api/media/sync", "/api/bulk/sync", "/api/vectors/index",
        "/api/images/index", "/api/pirateface/refresh", "/api/kiwix/start", "/api/kiwix/stop",
        "/api/ai/start", "/api/ai/stop", "/api/agents/provision", "/api/agents/skills/toggle",
        "/api/agents/spawn", "/api/agents/stop", "/api/hermes/setup", "/api/gaps/update",
        "/api/torrents/refresh", "/api/torrents/pin", "/api/torrents/sync",
    )
    if any(path == px or path.startswith(px + "/") for px in admin_prefixes):
        if is_kiosk or not is_admin:
            return False, 403, "Admin role required"
        return True, 200, "admin"

    # Kiosk guest strict boundary: Search + Kiwix + approved reference packs only
    if is_kiosk:
        kiosk_ok = (
            path in ("/", "/index.html", "/api/bootstrap", "/api/search", "/api/links", "/api/metrics", "/api/gaps", "/api/torrents", "/api/torrents/plan", "/api/kiwix/status", "/api/events")
            or path.startswith("/api/entry/")
            or (path.startswith("/kiwix/") and bool(lan_config.get("share_kiwix", True)))
        )
        if m == "GET" and kiosk_ok:
            return True, 200, "kiosk_readonly"
        return False, 403, "Read-only kiosk allows search, Kiwix, and approved reference packs only."

    # Kiwix proxy
    if path == "/kiwix" or path.startswith("/kiwix/"):
        if not prof.get("allow_kiwix"):
            return False, 403, "Kiwix library access is disabled for your profile"
        return True, 200, "kiwix"

    # Exports
    if path == "/api/export" or path.startswith("/api/ai/exports/"):
        if not prof.get("allow_exports"):
            return False, 403, "Exports are disabled for your profile"
        return True, 200, "export"

    # Voice STT/TTS
    if path.startswith("/api/voice/"):
        if not prof.get("allow_voice"):
            return False, 403, "Voice STT/TTS is disabled for your profile"
        return True, 200, "voice"

    # Image generation
    if path == "/api/images/generate":
        if not prof.get("allow_image_gen"):
            return False, 403, "Image generation is disabled for your profile"
        return True, 200, "image_gen"

    # MCP-over-HTTP bridge
    if path == "/api/mcp":
        if _MCP_RANK.get(str(prof.get("mcp_scope") or "none"), 0) < 1:
            return False, 403, "MCP HTTP access is disabled for your profile"
        return True, 200, "mcp"

    # AI chat / OpenAI proxy / agents / hermes
    if path in ("/api/ai/chat", "/api/agents/run", "/api/hermes/run", "/v1/chat/completions", "/v1/models"):
        if _MODEL_RANK.get(str(prof.get("model_track") or "none"), 0) < 1:
            return False, 403, "Local AI access is disabled for your profile"
        return True, 200, "ai"

    # Direct AI tool execution (blocks raw SQL unless readonly_sql!)
    if path == "/api/ai/tool":
        if _MODEL_RANK.get(str(prof.get("model_track") or "none"), 0) < 1 and _DB_RANK.get(str(prof.get("db_access") or "none"), 0) < 2:
            return False, 403, "Tool execution is disabled for your profile"
        return True, 200, "ai_tool"

    # Vector DB & images search
    if path.startswith("/api/vectors/") or path.startswith("/api/images/") or path.startswith("/api/audio/"):
        if _DB_RANK.get(str(prof.get("db_access") or "none"), 0) < 1:
            return False, 403, "Search access is disabled for your profile"
        return True, 200, "media_search"

    # Standard authenticated read routes
    if m == "GET":
        return True, 200, "authenticated_read"

    return False, 403, "Forbidden for your profile"


# ── Content / Agent / Model Filtering Helpers ────────────────────────────────

def is_entry_allowed_for_principal(entry: dict[str, Any], principal: dict[str, Any] | None) -> bool:
    if not principal or principal.get("kind") == "host_console":
        return True
    prof = principal.get("profile") or {}
    allowed_cats = prof.get("allowed_categories") or ["*"]
    cat = str(entry.get("category") or "").lower()
    if "*" not in allowed_cats and cat and cat not in [str(c).lower() for c in allowed_cats]:
        return False
    if str(prof.get("content_rating") or "all") == "kids":
        if cat in _KIDS_BLOCKED_CATEGORIES:
            return False
        blob = f"{entry.get('id', '')} {entry.get('name', '')} {entry.get('notes', '')} {entry.get('title', '')}".lower()
        if any(term in blob for term in _KIDS_BLOCKED_TERMS):
            return False
    return True


def is_agent_allowed_for_principal(agent_id: str, principal: dict[str, Any] | None) -> bool:
    if not principal or principal.get("kind") == "host_console":
        return True
    allowed = (principal.get("profile") or {}).get("allowed_agents") or []
    return "*" in allowed or agent_id in allowed


def is_model_allowed_for_principal(model_name: str, principal: dict[str, Any] | None) -> bool:
    if not principal or principal.get("kind") == "host_console":
        return True
    track = str((principal.get("profile") or {}).get("model_track") or "none")
    if track == "none":
        return False
    if track == "stock_and_uncensored":
        return True
    low = str(model_name or "").lower()
    return not any(tok in low for tok in ("uncensored", "abliterated", "heretic", "unfiltered"))
