"""Runtime settings, read once from the environment."""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PIPELINE_VERSION = "2026.11.0"


@dataclass(frozen=True)
class Settings:
    data_dir: Path = field(default_factory=lambda: Path(os.getenv("CLAIMSENSE_DATA_DIR", ROOT / "data" / "synthetic")))
    db_path: Path = field(default_factory=lambda: Path(os.getenv("CLAIMSENSE_DB_PATH", ROOT / ".local" / "claimsense.db")))
    model: str = field(default_factory=lambda: os.getenv("CLAIMSENSE_MODEL", "gpt-4.1-mini"))
    door_url: str = field(default_factory=lambda: os.getenv("CLAIMSENSE_DOOR_URL", "http://door:8001"))
    # Dev-only HS256 secrets. Production uses Cognito (user tokens) and a KMS key (OBO tokens).
    jwt_secret: str = field(default_factory=lambda: os.getenv("CLAIMSENSE_JWT_SECRET", "dev-only-user-token-secret-change-me"))
    obo_secret: str = field(default_factory=lambda: os.getenv("CLAIMSENSE_OBO_SECRET", "dev-only-obo-token-secret-change-me"))
    model_timeout_s: float = field(default_factory=lambda: float(os.getenv("CLAIMSENSE_MODEL_TIMEOUT_S", "90")))


def get_settings() -> Settings:
    return Settings()
