"""SQLite persistence for users, sessions, analyses, and audit events."""
from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

from backend.security import hash_password


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id TEXT PRIMARY KEY,
    username TEXT NOT NULL UNIQUE,
    display_name TEXT NOT NULL,
    role TEXT NOT NULL DEFAULT 'clinician',
    password_hash TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS sessions (
    token_hash TEXT PRIMARY KEY,
    user_id TEXT NOT NULL,
    csrf_token TEXT NOT NULL,
    created_at TEXT NOT NULL,
    expires_at TEXT NOT NULL,
    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS analyses (
    id TEXT PRIMARY KEY,
    accession TEXT NOT NULL UNIQUE,
    patient_ref TEXT NOT NULL,
    age INTEGER NOT NULL,
    sex TEXT NOT NULL,
    referring_clinician TEXT,
    clinical_indication TEXT,
    image_filename TEXT NOT NULL,
    image_sha256 TEXT NOT NULL,
    image_width INTEGER NOT NULL,
    image_height INTEGER NOT NULL,
    image_bytes INTEGER NOT NULL,
    stored_image TEXT NOT NULL,
    stored_heatmap TEXT NOT NULL,
    model_key TEXT NOT NULL,
    model_filename TEXT NOT NULL,
    label TEXT NOT NULL,
    confidence REAL NOT NULL,
    low_confidence INTEGER NOT NULL,
    probabilities TEXT NOT NULL,
    threshold REAL NOT NULL,
    processing_ms INTEGER NOT NULL,
    created_by TEXT NOT NULL,
    created_at TEXT NOT NULL,
    FOREIGN KEY (created_by) REFERENCES users(id)
);

CREATE INDEX IF NOT EXISTS idx_analyses_created_at ON analyses(created_at DESC);
CREATE INDEX IF NOT EXISTS idx_analyses_patient_ref ON analyses(patient_ref);
CREATE INDEX IF NOT EXISTS idx_analyses_label ON analyses(label);

CREATE TABLE IF NOT EXISTS audit_logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id TEXT,
    username TEXT NOT NULL,
    action TEXT NOT NULL,
    outcome TEXT NOT NULL DEFAULT 'success',
    entity_type TEXT,
    entity_id TEXT,
    detail TEXT,
    ip_address TEXT,
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_audit_created_at ON audit_logs(created_at DESC);
"""

ANALYSIS_COLUMNS = (
    "id", "accession", "patient_ref", "age", "sex", "referring_clinician",
    "clinical_indication", "image_filename", "image_sha256", "image_width",
    "image_height", "image_bytes", "stored_image", "stored_heatmap", "model_key",
    "model_filename", "label", "confidence", "low_confidence", "probabilities",
    "threshold", "processing_ms", "created_by", "created_at",
)


class Database:
    def __init__(self, path: Path):
        self.path = Path(path)

    @contextmanager
    def connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(self.path, timeout=15)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def initialize(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as conn:
            conn.execute("PRAGMA journal_mode = WAL")
            conn.executescript(SCHEMA)

    # ------------------------------------------------------------------ users
    def count_users(self) -> int:
        with self.connect() as conn:
            return int(conn.execute("SELECT COUNT(*) FROM users").fetchone()[0])

    def seed_user(self, username: str, password: str, display_name: str, role: str = "clinician") -> bool:
        """Create the first local account. Does nothing when a user already exists."""
        if self.count_users() > 0:
            return False
        import uuid

        with self.connect() as conn:
            conn.execute(
                "INSERT INTO users (id, username, display_name, role, password_hash, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (
                    uuid.uuid4().hex,
                    username.strip().lower(),
                    display_name.strip() or username.strip(),
                    role if role in {"clinician", "admin"} else "clinician",
                    hash_password(password),
                    utc_now_iso(),
                ),
            )
        return True

    def create_user(self, username: str, password_hash: str, display_name: str, role: str = "clinician") -> str | None:
        """Create a new account. Returns the new user id, or None if the username exists."""
        import uuid

        user_id = uuid.uuid4().hex
        try:
            with self.connect() as conn:
                conn.execute(
                    "INSERT INTO users (id, username, display_name, role, password_hash, created_at) "
                    "VALUES (?, ?, ?, ?, ?, ?)",
                    (
                        user_id,
                        username.strip().lower(),
                        display_name.strip() or username.strip(),
                        role if role in {"clinician", "admin"} else "clinician",
                        password_hash,
                        utc_now_iso(),
                    ),
                )
        except sqlite3.IntegrityError:
            return None
        return user_id

    def get_user_by_username(self, username: str) -> dict[str, Any] | None:
        with self.connect() as conn:
            row = conn.execute("SELECT * FROM users WHERE username = ?", (username.lower(),)).fetchone()
        return dict(row) if row else None

    # --------------------------------------------------------------- sessions
    def create_session(self, token_hash: str, user_id: str, csrf_token: str, created_at: str, expires_at: str) -> None:
        with self.connect() as conn:
            conn.execute(
                "INSERT INTO sessions (token_hash, user_id, csrf_token, created_at, expires_at) "
                "VALUES (?, ?, ?, ?, ?)",
                (token_hash, user_id, csrf_token, created_at, expires_at),
            )

    def get_session(self, token_hash: str, now_iso: str) -> dict[str, Any] | None:
        with self.connect() as conn:
            row = conn.execute(
                "SELECT s.token_hash, s.user_id, s.csrf_token, s.created_at, s.expires_at, "
                "u.username, u.display_name, u.role "
                "FROM sessions s JOIN users u ON u.id = s.user_id WHERE s.token_hash = ?",
                (token_hash,),
            ).fetchone()
            if not row:
                return None
            if row["expires_at"] <= now_iso:
                conn.execute("DELETE FROM sessions WHERE token_hash = ?", (token_hash,))
                return None
            return dict(row)

    def delete_session(self, token_hash: str) -> None:
        with self.connect() as conn:
            conn.execute("DELETE FROM sessions WHERE token_hash = ?", (token_hash,))

    def delete_expired_sessions(self, now_iso: str) -> int:
        with self.connect() as conn:
            cur = conn.execute("DELETE FROM sessions WHERE expires_at <= ?", (now_iso,))
            return int(cur.rowcount or 0)

    # --------------------------------------------------------------- analyses
    def create_analysis(self, record: dict[str, Any]) -> None:
        placeholders = ", ".join("?" for _ in ANALYSIS_COLUMNS)
        columns = ", ".join(ANALYSIS_COLUMNS)
        values = tuple(record[column] for column in ANALYSIS_COLUMNS)
        with self.connect() as conn:
            conn.execute(f"INSERT INTO analyses ({columns}) VALUES ({placeholders})", values)

    def accession_exists(self, accession: str) -> bool:
        with self.connect() as conn:
            row = conn.execute("SELECT 1 FROM analyses WHERE accession = ?", (accession,)).fetchone()
        return row is not None

    def get_analysis(self, analysis_id: str) -> dict[str, Any] | None:
        with self.connect() as conn:
            row = conn.execute(
                "SELECT a.*, u.display_name AS created_by_name, u.username AS created_by_username "
                "FROM analyses a LEFT JOIN users u ON u.id = a.created_by WHERE a.id = ?",
                (analysis_id,),
            ).fetchone()
        return dict(row) if row else None

    def list_analyses(
        self,
        limit: int = 50,
        offset: int = 0,
        query: str = "",
        label: str | None = None,
    ) -> tuple[list[dict[str, Any]], int]:
        where: list[str] = []
        params: list[Any] = []
        if label:
            where.append("a.label = ?")
            params.append(label)
        if query:
            escaped = query.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
            like = f"%{escaped}%"
            where.append(
                "(a.accession LIKE ? ESCAPE '\\' OR a.patient_ref LIKE ? ESCAPE '\\' "
                "OR a.model_filename LIKE ? ESCAPE '\\')"
            )
            params.extend([like, like, like])
        clause = f"WHERE {' AND '.join(where)}" if where else ""
        with self.connect() as conn:
            total = int(conn.execute(f"SELECT COUNT(*) FROM analyses a {clause}", params).fetchone()[0])
            rows = conn.execute(
                "SELECT a.*, u.display_name AS created_by_name, u.username AS created_by_username "
                f"FROM analyses a LEFT JOIN users u ON u.id = a.created_by {clause} "
                "ORDER BY a.created_at DESC, a.id DESC LIMIT ? OFFSET ?",
                [*params, limit, offset],
            ).fetchall()
        return [dict(row) for row in rows], total

    def analysis_stats(self, since_iso: str) -> dict[str, int]:
        with self.connect() as conn:
            row = conn.execute(
                "SELECT COUNT(*) AS total, "
                "COALESCE(SUM(low_confidence), 0) AS low_confidence, "
                "COALESCE(SUM(CASE WHEN label = 'malignant' THEN 1 ELSE 0 END), 0) AS malignant, "
                "COALESCE(SUM(CASE WHEN label = 'benign' THEN 1 ELSE 0 END), 0) AS benign, "
                "COALESCE(SUM(CASE WHEN label = 'normal' THEN 1 ELSE 0 END), 0) AS normal, "
                "COALESCE(SUM(CASE WHEN created_at >= ? THEN 1 ELSE 0 END), 0) AS last_7_days "
                "FROM analyses",
                (since_iso,),
            ).fetchone()
        return {key: int(row[key]) for key in row.keys()}

    def delete_analysis(self, analysis_id: str) -> dict[str, Any] | None:
        with self.connect() as conn:
            row = conn.execute("SELECT * FROM analyses WHERE id = ?", (analysis_id,)).fetchone()
            if not row:
                return None
            conn.execute("DELETE FROM analyses WHERE id = ?", (analysis_id,))
        return dict(row)

    def purge_older_than(self, cutoff_iso: str) -> list[dict[str, Any]]:
        with self.connect() as conn:
            rows = conn.execute(
                "SELECT id, accession, stored_image, stored_heatmap FROM analyses WHERE created_at < ?",
                (cutoff_iso,),
            ).fetchall()
            if rows:
                conn.executemany("DELETE FROM analyses WHERE id = ?", [(row["id"],) for row in rows])
        return [dict(row) for row in rows]

    # ------------------------------------------------------------------ audit
    def add_audit(
        self,
        user_id: str | None,
        username: str,
        action: str,
        outcome: str = "success",
        entity_type: str | None = None,
        entity_id: str | None = None,
        detail: str | None = None,
        ip_address: str | None = None,
    ) -> None:
        with self.connect() as conn:
            conn.execute(
                "INSERT INTO audit_logs "
                "(user_id, username, action, outcome, entity_type, entity_id, detail, ip_address, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (user_id, username, action, outcome, entity_type, entity_id, detail, ip_address, utc_now_iso()),
            )

    def list_audit(
        self,
        limit: int = 50,
        user_id: str | None = None,
        username: str | None = None,
    ) -> list[dict[str, Any]]:
        where = ""
        params: list[Any] = []
        if user_id is not None and username is not None:
            where = "WHERE (user_id = ? OR (user_id IS NULL AND username = ?))"
            params.extend([user_id, username])
        with self.connect() as conn:
            rows = conn.execute(
                "SELECT id, created_at, username, action, outcome, entity_type, entity_id, detail, ip_address "
                f"FROM audit_logs {where} ORDER BY id DESC LIMIT ?",
                [*params, limit],
            ).fetchall()
        return [dict(row) for row in rows]
