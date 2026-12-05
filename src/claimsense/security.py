"""Identity and entitlement, in code (ADR-007).

User tokens: HS256 here for local dev; Cognito-issued JWTs in AWS (Week 4).
OBO tokens: minted by the API after the user is authenticated, scoped to one claim,
5-minute lifetime, verified by the door on every call.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

import jwt

USER_AUDIENCE = "claimsense-api"
DOOR_AUDIENCE = "claimsense-door"
OBO_TTL = timedelta(minutes=5)


class AuthError(Exception):
    def __init__(self, code: str, reason: str):
        super().__init__(reason)
        self.code, self.reason = code, reason


@dataclass(frozen=True)
class Principal:
    user_id: str
    role: str


@dataclass(frozen=True)
class OboPrincipal:
    user_id: str
    role: str
    claim_number: str


def issue_user_token(secret: str, user_id: str, role: str, ttl: timedelta = timedelta(hours=8),
                     now: datetime | None = None) -> str:
    now = now or datetime.now(timezone.utc)
    return jwt.encode({"sub": user_id, "role": role, "aud": USER_AUDIENCE, "iat": now, "exp": now + ttl}, secret, "HS256")


def verify_user_token(secret: str, token: str | None) -> Principal:
    if not token:
        raise AuthError("TOKEN_INVALID", "TOKEN_MISSING")
    try:
        claims = jwt.decode(token, secret, algorithms=["HS256"], audience=USER_AUDIENCE, options={"require": ["exp", "sub"]})
    except jwt.ExpiredSignatureError:
        raise AuthError("TOKEN_INVALID", "TOKEN_EXPIRED") from None
    except jwt.PyJWTError:
        raise AuthError("TOKEN_INVALID", "TOKEN_BAD_SIGNATURE_OR_CLAIMS") from None
    return Principal(user_id=claims["sub"], role=claims.get("role", "ADJUSTER"))


ROLE_GROUPS = ("SUPERVISOR", "ADJUSTER")  # Cognito group names, highest privilege first


class UserTokenVerifier:
    """Verifies user tokens for the API's route guard.

    dev:     HS256 tokens from scripts/dev_token.py (local only).
    cognito: Cognito *access* tokens: RS256 signature against the user pool's JWKS, issuer, expiry,
             token_use=access, client_id = our app client. user_id = Cognito username; role = Cognito group.
    """

    def __init__(self, settings, jwks_client=None):
        self.settings = settings
        self.mode = settings.auth_mode
        if self.mode not in ("dev", "cognito"):
            raise ValueError(f"CLAIMSENSE_AUTH_MODE must be dev or cognito, not {self.mode!r}")
        if self.mode == "cognito":
            if not (settings.cognito_issuer and settings.cognito_client_id):
                raise ValueError("cognito auth needs COGNITO_ISSUER and COGNITO_CLIENT_ID")
            self.jwks = jwks_client or jwt.PyJWKClient(f"{settings.cognito_issuer}/.well-known/jwks.json",
                                                       cache_keys=True, lifespan=3600)

    def verify(self, token: str | None) -> Principal:
        if self.mode == "dev":
            return verify_user_token(self.settings.jwt_secret, token)
        if not token:
            raise AuthError("TOKEN_INVALID", "TOKEN_MISSING")
        try:
            key = self.jwks.get_signing_key_from_jwt(token).key
            claims = jwt.decode(token, key, algorithms=["RS256"], issuer=self.settings.cognito_issuer,
                                options={"require": ["exp", "iss", "sub"], "verify_aud": False})
        except jwt.ExpiredSignatureError:
            raise AuthError("TOKEN_INVALID", "TOKEN_EXPIRED") from None
        except (jwt.PyJWTError, jwt.PyJWKClientError):
            raise AuthError("TOKEN_INVALID", "TOKEN_BAD_SIGNATURE_OR_CLAIMS") from None
        # Access tokens carry client_id instead of aud; ID tokens are refused.
        if claims.get("token_use") != "access" or claims.get("client_id") != self.settings.cognito_client_id:
            raise AuthError("TOKEN_INVALID", "TOKEN_WRONG_CLIENT_OR_USE")
        groups = claims.get("cognito:groups", [])
        role = next((g for g in ROLE_GROUPS if g in groups), None)
        if role is None:
            raise AuthError("TOKEN_INVALID", "NO_ROLE_GROUP")
        return Principal(user_id=claims.get("username") or claims["sub"], role=role)


def issue_obo_token(secret: str, principal: Principal, claim_number: str) -> str:
    now = datetime.now(timezone.utc)
    return jwt.encode({"sub": principal.user_id, "role": principal.role, "claim": claim_number,
                       "act": "claimsense-orchestrator", "aud": DOOR_AUDIENCE, "iat": now, "exp": now + OBO_TTL},
                      secret, "HS256")


def verify_obo_token(secret: str, token: str | None) -> OboPrincipal:
    if not token:
        raise AuthError("TOKEN_INVALID", "TOKEN_MISSING")
    try:
        claims = jwt.decode(token, secret, algorithms=["HS256"], audience=DOOR_AUDIENCE,
                            options={"require": ["exp", "sub", "claim", "act"]})
    except jwt.ExpiredSignatureError:
        raise AuthError("TOKEN_INVALID", "TOKEN_EXPIRED") from None
    except jwt.PyJWTError:
        raise AuthError("TOKEN_INVALID", "TOKEN_BAD_SIGNATURE_OR_CLAIMS") from None
    return OboPrincipal(user_id=claims["sub"], role=claims["role"], claim_number=claims["claim"])


def is_entitled(user_id: str, role: str, assigned_adjuster: str, supervisors_of_assignee: set[str]) -> bool:
    """Adjuster: claims assigned to them. Supervisor: claims assigned to their team."""
    if user_id == assigned_adjuster:
        return True
    return role == "SUPERVISOR" and user_id in supervisors_of_assignee
