"""Tests for catalog search, filtering, categories, and product reviews."""
from __future__ import annotations

from fastapi.testclient import TestClient

from app.models import Product


def test_health_and_storefront_html(client: TestClient, seeded_catalog: list[Product]) -> None:
    health = client.get("/api/health")
    assert health.status_code == 200
    body = health.json()
    assert body["status"] == "ok"
    assert body["counts"]["products"] == 3

    page = client.get("/")
    assert page.status_code == 200
    assert "NovaMart" in page.text


def test_product_search_filter_and_sort(client: TestClient, seeded_catalog: list[Product]) -> None:
    res = client.get("/api/products", params={"q": "keyboard"})
    assert res.status_code == 200
    data = res.json()
    assert data["total"] == 1
    assert data["items"][0]["sku"] == "KC-KB-75"
    assert data["items"][0]["price_cents"] == 8999

    cat_res = client.get("/api/products/categories")
    assert cat_res.status_code == 200
    cats = {c["category"]: c["count"] for c in cat_res.json()}
    assert cats == {"electronics": 2, "kitchen-accessories": 1}

    sorted_res = client.get("/api/products", params={"sort": "price_asc"})
    prices = [p["price_cents"] for p in sorted_res.json()["items"]]
    assert prices == sorted(prices)


def test_add_product_review_updates_average_rating(client: TestClient, seeded_catalog: list[Product]) -> None:
    mouse = next(p for p in seeded_catalog if p.sku == "KC-MS-01")
    r1 = client.post(
        f"/api/products/{mouse.id}/reviews",
        json={"reviewer_name": "Alex", "rating": 5, "comment": "Super quiet clicks!"},
    )
    assert r1.status_code == 201

    r2 = client.post(
        f"/api/products/{mouse.id}/reviews",
        json={"reviewer_name": "Jamie", "rating": 3, "comment": "Good but small for large hands."},
    )
    assert r2.status_code == 201

    detail = client.get(f"/api/products/{mouse.id}").json()
    assert detail["review_count"] == 2
    assert detail["average_rating"] == 4.0
    assert len(detail["reviews"]) == 2
