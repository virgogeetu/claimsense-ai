import sys
from pathlib import Path

import httpx
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from claimsense.api.app import create_app  # noqa: E402
from claimsense.config import Settings  # noqa: E402
from claimsense.db import Database  # noqa: E402
from claimsense.door.app import create_door_app  # noqa: E402
from claimsense.security import issue_user_token  # noqa: E402
from claimsense.testing import ScriptedRunner  # noqa: E402


@pytest.fixture
def settings(tmp_path):
    return Settings(db_path=tmp_path / "test.db")


@pytest.fixture
def db(settings):
    return Database(settings.db_path)


@pytest.fixture
def scripted(settings):
    return ScriptedRunner(ROOT / "evals" / "cases.jsonl", settings.data_dir / "clauses.jsonl")


@pytest.fixture
def door_http(settings, db):
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=create_door_app(settings, db)), base_url="http://door")


@pytest.fixture
def make_api(settings, db, door_http):
    def _make(runner):
        app = create_app(settings, db, door_http, runner)
        return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://api", timeout=60)
    return _make


@pytest.fixture
def token(settings):
    def _token(user="adj-001", role="ADJUSTER", **kw):
        return {"Authorization": f"Bearer {issue_user_token(settings.jwt_secret, user, role, **kw)}"}
    return _token
