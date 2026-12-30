"""Tests for persistent cart mutations, coupons, stock locking, and checkout."""
from __future__ import annotations

from fastapi.testclient import TestClient

from app.models import Customer, Product


def test_cart_lifecycle_and_checkout_with_coupon(
    client: TestClient,
    seeded_catalog: list[Product],
    demo_customer: Customer,
) -> None:
    keyboard = next(p for p in seeded_catalog if p.sku == "KC-KB-75")
    initial_stock = keyboard.stock

    add_res = client.post(
        f"/api/carts/{demo_customer.id}/items",
        json={"product_id": keyboard.id, "quantity": 2},
    )
    assert add_res.status_code == 200
    cart = add_res.json()
    assert cart["item_count"] == 2
    assert cart["subtotal_cents"] == 8999 * 2

    checkout_res = client.post(
        "/api/orders/checkout",
        json={
            "customer_id": demo_customer.id,
            "shipping_address": "123 Market St, San Francisco, CA 94105",
            "payment_method": "card",
            "coupon_code": "SAVE10",
        },
    )
    assert checkout_res.status_code == 201
    order = checkout_res.json()
    assert order["status"] == "pending"
    assert order["coupon_code"] == "SAVE10"
    assert order["subtotal_cents"] == 17998
    assert order["discount_cents"] == 1800
    assert order["shipping_cents"] == 0
    assert order["total_cents"] == order["subtotal_cents"] - order["discount_cents"] + order["shipping_cents"]
    assert order["payment"]["status"] == "captured"
    assert order["shipment"]["status"] == "label_created"

    # Verify inventory decremented and cart emptied
    product_after = client.get(f"/api/products/{keyboard.id}").json()
    assert product_after["stock"] == initial_stock - 2

    cart_after = client.get(f"/api/carts/{demo_customer.id}").json()
    assert cart_after["item_count"] == 0


def test_simulated_payment_failure_preserves_cart_and_stock(
    client: TestClient,
    seeded_catalog: list[Product],
    demo_customer: Customer,
) -> None:
    coffee = next(p for p in seeded_catalog if p.sku == "BH-PO-03")
    initial_stock = coffee.stock

    client.post(
        f"/api/carts/{demo_customer.id}/items",
        json={"product_id": coffee.id, "quantity": 1},
    )
    res = client.post(
        "/api/orders/checkout",
        json={
            "customer_id": demo_customer.id,
            "shipping_address": "123 Market St, San Francisco, CA 94105",
            "payment_method": "card",
            "simulate_payment_failure": True,
        },
    )
    assert res.status_code == 201
    order = res.json()
    assert order["status"] == "cancelled"
    assert order["payment"]["status"] == "failed"
    assert order["shipment"] is None

    assert client.get(f"/api/products/{coffee.id}").json()["stock"] == initial_stock
    assert client.get(f"/api/carts/{demo_customer.id}").json()["item_count"] == 1


def test_cannot_add_more_than_available_stock(
    client: TestClient,
    seeded_catalog: list[Product],
    demo_customer: Customer,
) -> None:
    coffee = next(p for p in seeded_catalog if p.sku == "BH-PO-03")
    res = client.post(
        f"/api/carts/{demo_customer.id}/items",
        json={"product_id": coffee.id, "quantity": coffee.stock + 1},
    )
    assert res.status_code == 409
