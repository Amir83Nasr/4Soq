"""Settings + config — threshold CRUD, DATABASE_URL trim."""

from fastapi.testclient import TestClient

from tests.helpers import login

DEFAULT_PRODUCT_TABLE_COLUMNS = [
    "row",
    "name",
    "sku",
    "category",
    "brand",
    "price",
    "price_diff",
    "competitor_price",
    "suggested_price_change",
    "suggested_price",
    "stock",
    "unit",
]


def test_settings_require_auth(client: TestClient) -> None:
    assert client.get("/api/v1/settings").status_code == 401
    assert client.put("/api/v1/settings", json={"low_stock_threshold": 3}).status_code == 401


def test_settings_default_update_and_partial_keep(client: TestClient) -> None:
    login(client)
    assert client.get("/api/v1/settings").json() == {
        "low_stock_threshold": 5,
        "default_page_size": 100,
        "sync_interval_minutes": 1440,
        "competitor_sync_interval_minutes": 1440,
        "competitor_price_alert_percent": 10,
        "suggested_price_formulas": [],
        "product_table_columns": DEFAULT_PRODUCT_TABLE_COLUMNS,
    }
    r = client.put(
        "/api/v1/settings",
        json={"low_stock_threshold": 3, "default_page_size": 100},
    )
    assert r.status_code == 200, r.text
    # Partial update keeps the other field.
    partial = client.put("/api/v1/settings", json={"default_page_size": 500})
    assert partial.status_code == 200, partial.text
    assert partial.json() == {
        "low_stock_threshold": 3,
        "default_page_size": 500,
        "sync_interval_minutes": 1440,
        "competitor_sync_interval_minutes": 1440,
        "competitor_price_alert_percent": 10,
        "suggested_price_formulas": [],
        "product_table_columns": DEFAULT_PRODUCT_TABLE_COLUMNS,
    }


def test_settings_product_table_columns_update_and_reject(client: TestClient) -> None:
    login(client)
    r = client.put(
        "/api/v1/settings",
        json={"product_table_columns": ["stock", "name", "unit"]},
    )
    assert r.status_code == 200, r.text
    # Stored in canonical table order, independent of the request order.
    assert r.json()["product_table_columns"] == ["name", "stock", "unit"]

    # A partial update keeps the stored selection.
    kept = client.put("/api/v1/settings", json={"low_stock_threshold": 2})
    assert kept.status_code == 200, kept.text
    assert kept.json()["product_table_columns"] == ["name", "stock", "unit"]

    assert client.put("/api/v1/settings", json={"product_table_columns": []}).status_code == 422
    assert (
        client.put(
            "/api/v1/settings",
            json={"product_table_columns": ["name", "name"]},
        ).status_code
        == 422
    )
    assert (
        client.put(
            "/api/v1/settings",
            json={"product_table_columns": ["unknown"]},
        ).status_code
        == 422
    )


def test_settings_reject_invalid_values(client: TestClient) -> None:
    login(client)
    assert client.put("/api/v1/settings", json={"low_stock_threshold": -1}).status_code == 422
    assert client.put("/api/v1/settings", json={"low_stock_threshold": "زیاد"}).status_code == 422
    assert client.put("/api/v1/settings", json={"default_page_size": 15}).status_code == 422
    assert client.put("/api/v1/settings", json={"default_page_size": 20}).status_code == 422
    assert client.put("/api/v1/settings", json={"default_page_size": 50}).status_code == 422
    assert client.put("/api/v1/settings", json={"default_page_size": 7}).status_code == 422


def test_settings_competitor_sync_interval_update_and_reject(client: TestClient) -> None:
    login(client)
    r = client.put("/api/v1/settings", json={"competitor_sync_interval_minutes": 120})
    assert r.status_code == 200, r.text
    assert r.json()["competitor_sync_interval_minutes"] == 120
    assert (
        client.put("/api/v1/settings", json={"competitor_sync_interval_minutes": 5}).status_code
        == 422
    )
    assert (
        client.put("/api/v1/settings", json={"competitor_sync_interval_minutes": 20000}).status_code
        == 422
    )


def test_settings_competitor_price_alert_percent_update_and_reject(client: TestClient) -> None:
    login(client)
    r = client.put(
        "/api/v1/settings",
        json={"competitor_price_alert_percent": 15},
    )
    assert r.status_code == 200, r.text
    assert r.json()["competitor_price_alert_percent"] == 15
    # A later partial update keeps it.
    kept = client.put("/api/v1/settings", json={"low_stock_threshold": 2})
    assert kept.json()["competitor_price_alert_percent"] == 15
    assert (
        client.put(
            "/api/v1/settings",
            json={"competitor_price_alert_percent": -1},
        ).status_code
        == 422
    )
    assert (
        client.put(
            "/api/v1/settings",
            json={"competitor_price_alert_percent": 1001},
        ).status_code
        == 422
    )


def test_settings_suggested_price_weight_update_and_reject(client: TestClient) -> None:
    login(client)
    r = client.put(
        "/api/v1/settings",
        json={
            "suggested_price_formulas": [
                {"top_group": "لوازم خانگی", "weight": 0.6},
                {"top_group": "کالای دیجیتال", "weight": 0.5},
                {"top_group": "مبلمان", "weight": 0.2},
            ]
        },
    )
    assert r.status_code == 200, r.text
    assert {
        (item["top_group"], item["weight"]) for item in r.json()["suggested_price_formulas"]
    } == {
        ("لوازم خانگی", 0.6),
        ("کالای دیجیتال", 0.5),
        ("مبلمان", 0.2),
    }
    assert (
        client.put(
            "/api/v1/settings",
            json={"suggested_price_formulas": [{"top_group": "فرش", "weight": 1.5}]},
        ).status_code
        == 422
    )
    assert (
        client.put(
            "/api/v1/settings",
            json={"suggested_price_formulas": [{"top_group": "فرش", "weight": -0.1}]},
        ).status_code
        == 422
    )
    assert (
        client.put(
            "/api/v1/settings",
            json={
                "suggested_price_formulas": [
                    {"top_group": "فرش", "weight": 0.1},
                    {"top_group": "فرش", "weight": 0.3},
                ]
            },
        ).status_code
        == 422
    )


def test_settings_removed_competitor_store_is_ignored(client: TestClient) -> None:
    """The competitor market is no longer a setting; old clients must not break."""
    login(client)
    r = client.put("/api/v1/settings", json={"default_competitor_store": "technolife"})
    assert r.status_code == 200, r.text
    assert "default_competitor_store" not in r.json()
    assert client.get("/api/v1/settings").json().get("default_competitor_store") is None


def test_database_url_trailing_whitespace_stripped() -> None:
    from app.core.config import Settings

    s = Settings(database_url="postgresql+psycopg://u:p@host/db?sslmode=require ")
    assert s.database_url == "postgresql+psycopg://u:p@host/db?sslmode=require"
