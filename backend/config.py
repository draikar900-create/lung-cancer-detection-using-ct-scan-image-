"""Configuration loaded from environment variables (and an optional local .env file)."""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _load_dotenv(path: Path) -> None:
    """Load simple KEY=VALUE lines without overriding real environment variables."""
    if not path.is_file():
        return
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return
    for raw in lines:
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = value


_load_dotenv(ROOT / ".env")


def _env_bool(name: str, default: bool) -> bool:
    raw = os.environ.get(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def _env_int(name: str, default: int, minimum: int = 0) -> int:
    raw = os.environ.get(name)
    try:
        return max(minimum, int(raw)) if raw is not None else default
    except ValueError:
        return default


def _resolve(root: Path, raw: str) -> Path:
    path = Path(raw)
    return path if path.is_absolute() else (root / path)


@dataclass
class Settings:
    env: str
    host: str
    port: int
    db_path: Path
    private_dir: Path
    models_dir: Path
    results_dir: Path
    frontend_dir: Path
    max_upload_bytes: int
    session_hours: int
    low_confidence: float
    secure_cookies: bool
    seed_username: str
    seed_password: str
    seed_display_name: str
    seed_role: str
    retention_days: int
    login_max_attempts: int = 5
    login_window_seconds: int = 300
    signup_max_attempts: int = 10
    signup_window_seconds: int = 900

    @property
    def is_production(self) -> bool:
        return self.env == "production"

    @property
    def max_upload_mb(self) -> int:
        return max(1, self.max_upload_bytes // (1024 * 1024))


def load_settings(root: Path | None = None) -> Settings:
    root = root or ROOT
    env = os.environ.get("PULMOAI_ENV", "development").strip().lower() or "development"
    default_password = "ChangeMe-Local-Only-2026!" if env != "production" else ""
    max_mb = _env_int("PULMOAI_MAX_UPLOAD_MB", 10, minimum=1)

    from config import LOW_CONFIDENCE

    return Settings(
        env=env,
        host=os.environ.get("PULMOAI_HOST", "127.0.0.1"),
        port=_env_int("PULMOAI_PORT", 8000, minimum=1),
        db_path=_resolve(root, os.environ.get("PULMOAI_DB_PATH", "var/pulmoai.db")),
        private_dir=_resolve(root, os.environ.get("PULMOAI_PRIVATE_DIR", "var/private")),
        models_dir=root / "models",
        results_dir=root / "results",
        frontend_dir=root / "frontend",
        max_upload_bytes=max_mb * 1024 * 1024,
        session_hours=_env_int("PULMOAI_SESSION_HOURS", 8, minimum=1),
        low_confidence=float(LOW_CONFIDENCE),
        secure_cookies=_env_bool("PULMOAI_SECURE_COOKIES", env == "production"),
        seed_username=os.environ.get("PULMOAI_CLINICIAN_USER", "clinician").strip().lower(),
        seed_password=os.environ.get("PULMOAI_CLINICIAN_PASSWORD", default_password),
        seed_display_name=os.environ.get("PULMOAI_CLINICIAN_NAME", "Dr. Alex Morgan").strip(),
        seed_role=os.environ.get("PULMOAI_SEED_ROLE", "clinician").strip().lower(),
        retention_days=_env_int("PULMOAI_RETENTION_DAYS", 30, minimum=0),
        login_max_attempts=_env_int("PULMOAI_LOGIN_MAX_ATTEMPTS", 5, minimum=1),
        login_window_seconds=_env_int("PULMOAI_LOGIN_WINDOW_SECONDS", 300, minimum=10),
        signup_max_attempts=_env_int("PULMOAI_SIGNUP_MAX_ATTEMPTS", 10, minimum=1),
        signup_window_seconds=_env_int("PULMOAI_SIGNUP_WINDOW_SECONDS", 900, minimum=10),
    )
