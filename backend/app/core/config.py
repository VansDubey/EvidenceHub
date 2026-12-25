from __future__ import annotations

import os
from pathlib import Path

from dotenv import load_dotenv


PROJECT_ROOT = Path(__file__).resolve().parents[3]
load_dotenv(PROJECT_ROOT / ".env")

_LOCAL_FALLBACK_JWT_SECRET = "local-dev-only-jwt-secret-change-in-production-32b"
_DEFAULT_CORS_ORIGINS = (
    "http://localhost:5173",
    "http://127.0.0.1:5173",
    "http://localhost:3000",
)


def get_jwt_secret_key() -> str:
    """Return JWT signing key from environment, with an explicit local/test fallback."""
    configured = os.getenv("JWT_SECRET_KEY") or os.getenv("JWT_SECRET")
    if configured and configured.strip():
        return configured.strip()
    return _LOCAL_FALLBACK_JWT_SECRET


def get_jwt_algorithm() -> str:
    return (os.getenv("JWT_ALGORITHM") or "HS256").strip()


def get_jwt_expire_minutes() -> int:
    raw = os.getenv("JWT_EXPIRE_MINUTES", "60").strip()
    try:
        minutes = int(raw)
    except ValueError:
        return 60
    return minutes if minutes > 0 else 60


def get_cors_origins() -> list[str]:
    raw = os.getenv("CORS_ORIGINS", "").strip()
    if not raw:
        return list(_DEFAULT_CORS_ORIGINS)
    origins = [origin.strip() for origin in raw.split(",") if origin.strip()]
    return origins or list(_DEFAULT_CORS_ORIGINS)
