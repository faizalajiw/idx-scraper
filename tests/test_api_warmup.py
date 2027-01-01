from idx_scraper.api.app import app


def test_market_labs_registers_only_active_endpoints():
    assert {route.path for route in app.routes if route.path.startswith("/api/")} == {
        "/api/account",
        "/api/paper/positions",
        "/api/paper/positions/{position_id}/close",
        "/api/cache/clear",
        "/api/chart-tools/{code}",
        "/api/foreign-flow",
        "/api/freshness",
        "/api/market/leaders",
        "/api/market/overview",
        "/api/screener/value",
        "/api/screener/top-picks-trial",
        "/api/screener/top-picks-journal",
        "/api/search",
        "/api/smart-money/patterns",
        "/api/stocks/{code}/technical",
        "/api/stocks/{code}/fundamentals",
        "/api/watchlist",
        "/api/watchlist/alerts",
        "/api/watchlist/alerts/{code}",
        "/api/watchlist/{code}",
    }
