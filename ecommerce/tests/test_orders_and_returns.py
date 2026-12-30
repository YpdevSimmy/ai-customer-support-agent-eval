"""Tests for order cancellation, return-window policy enforcement, and refunds."""
from __future__ import annotations

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.models import Product
from scripts.seed_synthetic import seed_synthetic_data


def test_cancel_pending_order_restores_stock_and_refunds(
    client: TestClient,
    db_session: Session,
    seeded_catalog: list[Product],
) -> None:
    seed_synthetic_data(db_session, seed=42, total_customers=6, total_orders=12)

    pending_order = client.get("/api/orders/by-number/ORD-2026-1003").json()
    assert pending_order["status"] == "pending"
    first_item = pending_order["items"][0]
    stock_before = client.get(f"/api/products/{first_item['product_id']}").json()["stock"]

    cancel_res = client.post(
        f"/api/orders/{pending_order['id']}/cancel",
        json={"reason": "Ordered by mistake"},
    )
    assert cancel_res.status_code == 200
    cancelled = cancel_res.json()
    assert cancelled["status"] == "cancelled"
    assert cancelled["payment"]["status"] == "refunded"
    assert cancelled["shipment"]["status"] == "cancelled"

    stock_after = client.get(f"/api/products/{first_item['product_id']}").json()["stock"]
    assert stock_after == stock_before + first_item["quantity"]


def test_return_window_enforces_standard_vs_vip_policy(
    client: TestClient,
    db_session: Session,
    seeded_catalog: list[Product],
) -> None:
    seed_synthetic_data(db_session, seed=42, total_customers=6, total_orders=12)

    # Marcus (standard tier): delivered 40 days ago -> outside 30-day window -> rejected
    marcus_order = client.get("/api/orders/by-number/ORD-2026-1005").json()
    reject_res = client.post(
        f"/api/orders/{marcus_order['id']}/returns",
        json={"reason_code": "no_longer_needed", "customer_note": "Changed mind"},
    )
    assert reject_res.status_code == 400
    assert "Return window expired" in reject_res.json()["detail"]

    # Alice (VIP tier): delivered 38 days ago -> inside 45-day VIP window -> accepted
    alice_order = client.get("/api/orders/by-number/ORD-2026-1004").json()
    ok_res = client.post(
        f"/api/orders/{alice_order['id']}/returns",
        json={"reason_code": "defective", "customer_note": "Stopped charging"},
    )
    assert ok_res.status_code == 201
    rma = ok_res.json()
    assert rma["status"] == "requested"
    assert rma["refund_amount_cents"] == alice_order["total_cents"]

    # Approve and refund
    approve_res = client.post(
        f"/api/orders/returns/{rma['id']}/approve",
        json={"resolution_note": "Approved under VIP 45-day warranty/return policy"},
    )
    assert approve_res.status_code == 200
    assert approve_res.json()["status"] == "refunded"

    updated_order = client.get(f"/api/orders/{alice_order['id']}").json()
    assert updated_order["status"] == "refunded"
    assert updated_order["payment"]["status"] == "refunded"
