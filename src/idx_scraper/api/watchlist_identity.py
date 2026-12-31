"""Resolve a Watchlist owner from a verified Cloudflare Access session."""

import re
from dataclasses import dataclass
from functools import lru_cache

from fastapi import HTTPException, Request, Response
from jwt import PyJWKClient, decode
from jwt.exceptions import InvalidTokenError, PyJWKClientConnectionError, PyJWKClientError

from .config import get_settings


@lru_cache(maxsize=4)
def _key_client(issuer: str) -> PyJWKClient:
    return PyJWKClient(f"{issuer}/cdn-cgi/access/certs", timeout=5)


@dataclass(frozen=True)
class AccessIdentity:
    owner: str
    email: str


def access_identity(request: Request, response: Response) -> AccessIdentity | None:
    response.headers["Cache-Control"] = "private, no-store"
    settings = get_settings()
    issuer = settings.access_issuer
    audience = settings.access_audience
    if not (settings.access_required or issuer or audience):
        return None

    if not audience or not re.fullmatch(r"https://[a-z0-9-]+\.cloudflareaccess\.com", issuer):
        raise HTTPException(503, "Watchlist authentication is not configured")

    token = request.headers.get("Cf-Access-Jwt-Assertion")
    if not token:
        raise HTTPException(401, "Cloudflare Access session required")

    try:
        key = _key_client(issuer).get_signing_key_from_jwt(token)
        claims = decode(
            token,
            key.key,
            algorithms=["RS256"],
            audience=audience,
            issuer=issuer,
            options={"require": ["exp", "iat", "sub"]},
        )
    except PyJWKClientConnectionError as exc:
        raise HTTPException(503, "Watchlist authentication temporarily unavailable") from exc
    except (InvalidTokenError, PyJWKClientError) as exc:
        raise HTTPException(401, "Invalid Cloudflare Access session") from exc

    subject = claims["sub"]
    email = claims.get("email")
    if (
        claims.get("type") != "app"
        or not isinstance(subject, str)
        or not subject
        or not isinstance(email, str)
        or not email
    ):
        raise HTTPException(401, "A user session is required")
    return AccessIdentity(owner=f"{issuer}|{subject}", email=email)


def watchlist_owner(request: Request, response: Response) -> str | None:
    identity = access_identity(request, response)
    return identity.owner if identity else None
