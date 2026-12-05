"""AWS pieces: Cognito access-token verification, and the PostgreSQL backend.

The Postgres tests run when CLAIMSENSE_TEST_DATABASE_URL points at a disposable database (CI starts one);
otherwise they are skipped.
"""
import os
import time
from dataclasses import replace

import httpx
import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa

from claimsense.security import AuthError, UserTokenVerifier

ISSUER = "https://cognito-idp.eu-west-2.amazonaws.com/eu-west-2_TESTPOOL"
CLIENT = "test-app-client"


class FakeJwks:
    def __init__(self, public_key):
        self.public_key = public_key

    def get_signing_key_from_jwt(self, token):
        return type("K", (), {"key": self.public_key})()


@pytest.fixture(scope="module")
def keypair():
    return rsa.generate_private_key(public_exponent=65537, key_size=2048)


@pytest.fixture
def verifier(settings, keypair):
    s = replace(settings, auth_mode="cognito", cognito_issuer=ISSUER, cognito_client_id=CLIENT)
    return UserTokenVerifier(s, jwks_client=FakeJwks(keypair.public_key()))


def cognito_token(key, **over):
    now = int(time.time())
    claims = {"sub": "uuid-1", "iss": ISSUER, "client_id": CLIENT, "token_use": "access", "username": "adj-001",
              "cognito:groups": ["ADJUSTER"], "iat": now, "exp": now + 3600, **over}
    return jwt.encode({k: v for k, v in claims.items() if v is not None}, key, algorithm="RS256", headers={"kid": "k1"})


def test_cognito_access_token_maps_username_and_group(verifier, keypair):
    p = verifier.verify(cognito_token(keypair))
    assert (p.user_id, p.role) == ("adj-001", "ADJUSTER")
    p = verifier.verify(cognito_token(keypair, username="sup-001", **{"cognito:groups": ["ADJUSTER", "SUPERVISOR"]}))
    assert (p.user_id, p.role) == ("sup-001", "SUPERVISOR")


@pytest.mark.parametrize("over,reason", [
    ({"client_id": "someone-elses-client"}, "TOKEN_WRONG_CLIENT_OR_USE"),
    ({"token_use": "id"}, "TOKEN_WRONG_CLIENT_OR_USE"),
    ({"cognito:groups": ["READONLY"]}, "NO_ROLE_GROUP"),
    ({"iss": "https://evil.example.com"}, "TOKEN_BAD_SIGNATURE_OR_CLAIMS"),
    ({"exp": int(time.time()) - 60}, "TOKEN_EXPIRED"),
])
def test_cognito_token_refusals(verifier, keypair, over, reason):
    with pytest.raises(AuthError) as e:
        verifier.verify(cognito_token(keypair, **over))
    assert e.value.reason == reason


def test_cognito_refuses_a_token_signed_by_another_key(verifier):
    other = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    with pytest.raises(AuthError) as e:
        verifier.verify(cognito_token(other))
    assert e.value.reason == "TOKEN_BAD_SIGNATURE_OR_CLAIMS"


def test_cognito_refuses_dev_hs256_tokens(verifier, settings):
    from claimsense.security import issue_user_token
    with pytest.raises(AuthError):
        verifier.verify(issue_user_token(settings.jwt_secret, "adj-001", "ADJUSTER"))


def test_cognito_mode_needs_issuer_and_client(settings):
    with pytest.raises(ValueError):
        UserTokenVerifier(replace(settings, auth_mode="cognito"))


# ---- PostgreSQL backend --------------------------------------------------------------------------------------

PG_URL = os.getenv("CLAIMSENSE_TEST_DATABASE_URL")
needs_pg = pytest.mark.skipif(not PG_URL, reason="set CLAIMSENSE_TEST_DATABASE_URL to run the PostgreSQL tests")


@pytest.fixture
def pg():
    import psycopg
    from claimsense.db import PostgresDatabase
    with psycopg.connect(PG_URL, autocommit=True) as c:  # fresh tables per test
        for t in ("audit", "recommendations", "actions", "retrievals"):
            c.execute(f"DROP TABLE IF EXISTS {t} CASCADE")
    return PostgresDatabase(PG_URL)


@needs_pg
def test_postgres_audit_is_append_only_and_chained(pg):
    import psycopg
    from claimsense.db import verify_audit_chain
    for i in range(5):
        pg.audit(service="api", request_id=f"r{i}", user_id="adj-001", action="x", resource="claim:y", decision="ALLOW")
    pg.audit(service="api", request_id="r0", user_id="adj-001", action="x", resource="claim:y", decision="ALLOW")  # dedup
    rows = pg.audit_rows()
    assert len(rows) == 5 and verify_audit_chain(rows)
    for sql in ("DELETE FROM audit", "UPDATE audit SET decision = 'DENY'"):
        with pytest.raises(psycopg.Error):
            pg._conn.execute(sql)


@needs_pg
@pytest.mark.anyio
async def test_postgres_full_flow_two_users(pg, settings, scripted, token):
    from claimsense.api.app import create_app
    from claimsense.db import verify_audit_chain
    from claimsense.door.app import create_door_app
    door = httpx.AsyncClient(transport=httpx.ASGITransport(app=create_door_app(settings, pg)), base_url="http://door")
    api = httpx.AsyncClient(transport=httpx.ASGITransport(app=create_app(settings, pg, door, scripted)), base_url="http://api")
    ok = await api.post("/decisions", json={"claim_number": "CLM-2026-0001"}, headers=token("adj-001"))
    refused = await api.post("/decisions", json={"claim_number": "CLM-2026-0001"}, headers=token("adj-002"))
    assert (ok.status_code, ok.json()["outcome"], refused.status_code) == (200, "APPROVE", 403)
    rows = pg.audit_rows()
    assert verify_audit_chain(rows)
    assert {(r["service"], r["decision"]) for r in rows} >= {("api", "ALLOW"), ("api", "DENY"), ("door", "DENY")}
    again = await api.post("/decisions", json={"claim_number": "CLM-2026-0001"}, headers=token("adj-001"))
    assert again.json()["recommendation_id"] == ok.json()["recommendation_id"]  # idempotent replay from Postgres


@pytest.fixture
def anyio_backend():
    return "asyncio"
