import json
import re
from io import BytesIO

import pytest
from fastapi import FastAPI, HTTPException, Request
from fastapi.testclient import TestClient

from idx_scraper.api import turnstile


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setenv("IDX_TURNSTILE_SITE_KEY", "public-test-key")
    monkeypatch.setenv("IDX_TURNSTILE_SECRET", "private-test-key")
    app = FastAPI()
    turnstile.register_gate(app)

    def identity(request: Request):
        if not request.headers.get("Cf-Access-Jwt-Assertion"):
            raise HTTPException(401)
        return "test-user"

    app.dependency_overrides[turnstile.watchlist_owner] = identity
    return TestClient(
        app,
        base_url="https://auth.marketlabs.web.id",
        headers={
            "origin": "https://auth.marketlabs.web.id",
            "Cf-Access-Jwt-Assertion": "first-session",
        },
    )


def test_login_scripts_require_fresh_nonce(client):
    nonces = set()
    for _ in range(2):
        page = client.get("/_gate/page")
        policy = page.headers["content-security-policy"]
        nonce = re.search(r"script-src 'nonce-([\w-]+)';", policy)[1]
        nonces.add(nonce)
        assert page.text.count("<script") == page.text.count(f'<script nonce="{nonce}"') == 3
        assert "frame-src https://challenges.cloudflare.com;" in policy
        assert "form-action 'none'" in policy
        assert "no-store" in page.headers["cache-control"]
    assert len(nonces) == 2


def test_proof_is_limited_to_verified_session(client, monkeypatch):
    def siteverify(url, data, timeout):
        assert url == turnstile.VERIFY and b"response=valid" in data
        return BytesIO(
            json.dumps(
                {"success": True, "hostname": "auth.marketlabs.web.id", "action": turnstile.ACTION}
            ).encode()
        )

    monkeypatch.setattr(turnstile, "urlopen", siteverify)
    page = client.get("/_gate/page")
    assert "public-test-key" in page.text and "private-test-key" not in page.text
    assert client.get("/_gate/check").status_code == 403
    result = client.post("/_gate/verify", json={"token": "valid"})
    assert result.status_code == 204
    assert "HttpOnly" in result.headers["set-cookie"] and "Secure" in result.headers["set-cookie"]
    client.base_url = "https://marketlabs.web.id"
    assert client.get("/_gate/check").status_code == 204
    assert client.get("/_gate/check").status_code == 204
    client.headers["Cf-Access-Jwt-Assertion"] = "second-session"
    assert client.get("/_gate/check").status_code == 403
    del client.headers["Cf-Access-Jwt-Assertion"]
    assert client.get("/_gate/check").status_code == 401
    assert client.get("/_gate/page").status_code == 200


@pytest.mark.parametrize(
    "change", [{"success": False}, {"hostname": "other.org"}, {"action": "signup"}]
)
def test_reject_bad_proof(client, monkeypatch, change):
    result = {
        "success": True,
        "hostname": "auth.marketlabs.web.id",
        "action": turnstile.ACTION,
        **change,
    }
    monkeypatch.setattr(turnstile, "urlopen", lambda *a, **kw: BytesIO(json.dumps(result).encode()))
    assert client.post("/_gate/verify", json={"token": "bad"}).status_code == 403
    assert not client.cookies
