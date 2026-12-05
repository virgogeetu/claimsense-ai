"""Runtime settings, read once from the environment."""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import quote

ROOT = Path(__file__).resolve().parents[2]
PIPELINE_VERSION = "2026.11.0"


def _database_url() -> str | None:
    """CLAIMSENSE_DATABASE_URL, or one built from the RDS secret's fields that ECS injects (DB_HOST, ...)."""
    if url := os.getenv("CLAIMSENSE_DATABASE_URL"):
        return url
    if host := os.getenv("DB_HOST"):
        user, password = quote(os.getenv("DB_USERNAME", "claimsense")), quote(os.getenv("DB_PASSWORD", ""), safe="")
        return (f"postgresql://{user}:{password}@{host}:{os.getenv('DB_PORT', '5432')}/"
                f"{os.getenv('DB_NAME', 'claimsense')}?sslmode={os.getenv('DB_SSLMODE', 'require')}")
    return None


@dataclass(frozen=True)
class Settings:
    data_dir: Path = field(default_factory=lambda: Path(os.getenv("CLAIMSENSE_DATA_DIR", ROOT / "data" / "synthetic")))
    db_path: Path = field(default_factory=lambda: Path(os.getenv("CLAIMSENSE_DB_PATH", ROOT / ".local" / "claimsense.db")))
    database_url: str | None = field(default_factory=_database_url)  # set in AWS -> PostgreSQL, else SQLite
    model: str = field(default_factory=lambda: os.getenv("CLAIMSENSE_MODEL", "gpt-5"))
    door_url: str = field(default_factory=lambda: os.getenv("CLAIMSENSE_DOOR_URL", "http://door:8001"))
    # User tokens: "dev" = HS256 dev tokens (scripts/dev_token.py); "cognito" = Cognito access tokens (RS256, JWKS).
    auth_mode: str = field(default_factory=lambda: os.getenv("CLAIMSENSE_AUTH_MODE", "dev"))
    cognito_issuer: str = field(default_factory=lambda: os.getenv("COGNITO_ISSUER", ""))
    cognito_client_id: str = field(default_factory=lambda: os.getenv("COGNITO_CLIENT_ID", ""))
    # HS256 secrets. Locally these are dev defaults; in AWS both come from Secrets Manager.
    jwt_secret: str = field(default_factory=lambda: os.getenv("CLAIMSENSE_JWT_SECRET", "dev-only-user-token-secret-change-me"))
    obo_secret: str = field(default_factory=lambda: os.getenv("CLAIMSENSE_OBO_SECRET", "dev-only-obo-token-secret-change-me"))
    model_timeout_s: float = field(default_factory=lambda: float(os.getenv("CLAIMSENSE_MODEL_TIMEOUT_S", "90")))


def get_settings() -> Settings:
    return Settings()
