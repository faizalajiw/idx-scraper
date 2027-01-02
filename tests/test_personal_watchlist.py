from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from uuid import uuid4

import jwt
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi import FastAPI
from fastapi.testclient import TestClient

from idx_scraper.api import watchlist_identity
from idx_scraper.api.routes import emiten, paper


def test_cloudflare_watchlists_are_isolated(monkeypatch, tmp_path):
    issuer = "https://test-team.cloudflareaccess.com"
    audience = "market-labs-test"
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    monkeypatch.setenv("IDX_ENV_FILE", str(tmp_path / "watchlist.env"))
    (tmp_path / "watchlist.env").write_text("IDX_WATCHLIST=BBRI\n", encoding="utf-8")
    monkeypatch.setattr(
        watchlist_identity,
        "get_settings",
        lambda: SimpleNamespace(
            access_issuer=issuer, access_audience=audience, access_required=True
        ),
    )
    monkeypatch.setattr(
        watchlist_identity,
        "_key_client",
        lambda _: SimpleNamespace(
            get_signing_key_from_jwt=lambda _: SimpleNamespace(key=key.public_key())
        ),
    )
    monkeypatch.setattr(
        emiten.services, "get_watchlist", lambda codes: [{"code": code} for code in codes]
    )

    def headers(subject, aud=audience):
        now = datetime.now(UTC)
        token = jwt.encode(
            {
                "sub": subject,
                "email": f"{subject}@example.com",
                "type": "app",
                "iss": issuer,
                "aud": [aud],
                "iat": now,
                "exp": now + timedelta(minutes=1),
            },
            key,
            algorithm="RS256",
        )
        return {"Cf-Access-Jwt-Assertion": token}

    app = FastAPI()
    path = "/api/watchlist"
    alerts = path + "/alerts"
    account = "/api/account"
    history = path + "/pattern-history/{code}"
    emiten.route.register(
        app, paths={account, path, path + "/{code}", alerts, alerts + "/{code}", history}
    )
    monkeypatch.setattr(
        emiten, "get_value_screen", lambda: SimpleNamespace(price_date="2026-12-30")
    )
    monkeypatch.setattr(
        emiten, "pattern_alert_history", lambda code, day: dict(code=code, date=day, rows=[])
    )
    journal = "/api/paper/positions"
    paper.route.register(app, paths={journal, journal + "/{position_id}/close"})
    with TestClient(app) as client:
        a, b = headers("account-a"), headers("account-b")
        assert client.get(journal).status_code == 401
        order = dict(id=str(uuid4()), code="BBCA", lots=1, entry_price=1000, stop=950, target=1100)
        assert client.post(journal, headers=a, json={**order, "stop": 1000}).status_code == 422
        opened = client.post(journal, headers=a, json=order)
        assert opened.status_code == 201
        assert opened.headers["Cache-Control"] == "private, no-store"
        assert client.post(journal, headers=a, json=order).json() == opened.json()
        assert len(client.get(journal, headers=a).json()) == 1
        assert client.get(journal, headers=b).json() == []
        close_path = f"{journal}/{order['id']}/close"
        close = dict(exit_price=1100, exit_note="Target")
        assert client.put(close_path, headers=b, json=close).status_code == 404
        settled = client.put(close_path, headers=a, json=close)
        assert settled.status_code == 200
        assert settled.json()["net_pnl_cents"] == 947000
        assert client.put(close_path, headers=a, json=close).json() == settled.json()
        assert (
            client.put(close_path, headers=a, json={**close, "exit_price": 1101}).status_code == 409
        )
        assert (
            client.get(
                account, headers={"Cf-Access-Authenticated-User-Email": "fake@example.com"}
            ).status_code
            == 401
        )
        assert client.get(account, headers=headers("account-a", "another-app")).status_code == 401
        profile_a = client.get(account, headers=a)
        assert profile_a.headers["Cache-Control"] == "private, no-store"
        assert profile_a.json() == {"email": "account-a@example.com"}
        assert client.get(account, headers=b).json() == {"email": "account-b@example.com"}
        assert client.get(path).status_code == 401
        assert client.get(path, headers=headers("account-a", "another-app")).status_code == 401
        assert client.get(path, headers=a).json() == []
        assert client.get(path, headers=b).json() == []
        assert client.post(path, headers=a, json={"codes": ["BBCA"]}).status_code == 200
        path_history = history.format(code="BBCA")
        assert client.get(path_history).status_code == 401
        assert client.get(path_history, headers=b).status_code == 404
        stored_history = client.get(path_history, headers=a)
        assert stored_history.status_code == 200
        assert stored_history.headers["cache-control"] == "private, no-store"
        assert stored_history.json()["code"] == "BBCA"
        assert client.get(path_history, headers=b).status_code == 404
        assert client.put(path, headers=b, json={"codes": ["TLKM"]}).status_code == 200
        stored_a = client.get(path, headers=a)
        assert stored_a.headers["Cache-Control"] == "private, no-store"
        assert [row["code"] for row in stored_a.json()] == ["BBCA"]
        assert client.delete(path + "/BBCA", headers=b).status_code == 404
        assert client.delete(path + "/BBCA", headers=a).json() == []
        assert [row["code"] for row in client.get(path, headers=b).json()] == ["TLKM"]
        assert client.get(path + "?codes=", headers=b).json() == []
        assert [row["code"] for row in client.get(path, headers=b).json()] == ["TLKM"]
        assert client.get(alerts).status_code == 401
        assert client.get(alerts, headers=a).json() == {}
        assert client.get(alerts, headers=b).json() == {}

        target = alerts + "/TLKM"
        rule_a = {"level": 2500, "direction": "above"}
        rule_b = {"level": 2000, "direction": "below"}
        assert client.put(target, headers=a, json=rule_a).status_code == 404
        assert client.post(path, headers=a, json={"codes": ["TLKM"]}).status_code == 200
        assert client.put(target, headers=a, json=rule_a).status_code == 204
        assert client.get(alerts, headers=b).json() == {}
        assert client.put(target, headers=b, json=rule_b).status_code == 204
        assert client.get(alerts, headers=b).json() == {"TLKM": rule_b}
        result = client.get(alerts, headers=a)
        assert result.headers["Cache-Control"] == "private, no-store"
        assert result.json() == {"TLKM": rule_a}
        assert (
            client.put(target, headers=a, json={"level": 0, "direction": "above"}).status_code
            == 422
        )
        assert client.delete(target, headers=a).status_code == 204
        assert client.get(alerts, headers=a).json() == {}
        assert client.get(alerts, headers=b).json() == {"TLKM": rule_b}
    assert (tmp_path / "watchlist.env").read_text(encoding="utf-8") == "IDX_WATCHLIST=BBRI\n"


def test_required_watchlist_identity_fails_closed_without_audience(monkeypatch):
    monkeypatch.setattr(
        watchlist_identity,
        "get_settings",
        lambda: SimpleNamespace(access_issuer="", access_audience="", access_required=True),
    )
    app = FastAPI()
    emiten.route.register(app, paths={"/api/watchlist"})
    with TestClient(app) as client:
        assert client.get("/api/watchlist").status_code == 503
