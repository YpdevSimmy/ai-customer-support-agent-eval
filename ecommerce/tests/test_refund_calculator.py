"""Tests for unified refund calculation, partial refund status, and test-DB safety guards."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from fastapi.testclient import TestClient
import pytest
from sqlalchemy.orm import Session

from app.models import Customer, Order, OrderItem, Payment, Product, Shipment
from app.schemas.order import ReturnItemSelection
from app.services.refund_calculator import calculate_return_refund
from tests.conftest import validate_test_database_url


def _create_delivered_order_with_shipping_and_discount(
    db: Session,
    customer: Customer,
    products: list[Product],
    *,
    order_number: str,
) -> Order:
    """Create a 2-item delivered order under $50 with SAVE10 coupon + $6.99 shipping."""
    # Item 1: $29.50 (2950 cents), Item 2: $15.00 (custom unit price 1500 cents) -> subtotal = 4450
    # SAVE10 discount = 445 cents -> net items = 4005 cents (< $50 -> shipping = 699 cents) -> total = 4704
    now = datetime.now(timezone.utc)
    order = Order(
        order_number=order_number,
        customer_id=customer.id,
        status="delivered",
        coupon_code="SAVE10",
        subtotal_cents=4450,
        discount_cents=445,
        shipping_cents=699,
        total_cents=4704,
        currency="USD",
        shipping_address=customer.default_shipping_address or "123 Market St",
        created_at=now - timedelta(days=8),
        updated_at=now - timedelta(days=4),
    )
    db.add(order)
    db.flush()

    db.add_all(
        [
            OrderItem(
                order_id=order.id,
                product_id=products[0].id,
                product_title=products[0].title,
                product_sku=products[0].sku,
                unit_price_cents=2950,
                quantity=1,
                line_total_cents=2950,
            ),
            OrderItem(
                order_id=order.id,
                product_id=products[1].id,
                product_title=products[1].title,
                product_sku=products[1].sku,
                unit_price_cents=1500,
                quantity=1,
                line_total_cents=1500,
            ),
        ]
    )
    db.add(
        Payment(
            order_id=order.id,
            method="card",
            status="captured",
            amount_cents=4704,
            refunded_cents=0,
            transaction_ref=f"TXN-{order_number}",
            created_at=now - timedelta(days=8),
        )
    )
    db.add(
        Shipment(
            order_id=order.id,
            carrier="UPS",
            tracking_number=f"1ZTEST{order_number[-4:]}",
            status="delivered",
            delivered_at=now - timedelta(days=4),
            estimated_delivery_at=now - timedelta(days=4),
            last_location="Delivered",
            updated_at=now - timedelta(days=4),
        )
    )
    db.commit()
    db.refresh(order)
    return order


def test_validate_test_database_url_guards_non_test_databases() -> None:
    # Safe test URLs pass
    validate_test_database_url("sqlite+pysqlite:///:memory:")
    validate_test_database_url("postgresql+psycopg://postgres:postgres@localhost:5432/ecommerce_test")
    validate_test_database_url("postgresql+psycopg://postgres:postgres@postgres:5432/test_ecommerce")

    # Unsafe dev/prod URLs are blocked
    with pytest.raises(RuntimeError, match="dedicated test database"):
        validate_test_database_url("postgresql+psycopg://pinger@localhost:5432/ecommerce")

    with pytest.raises(RuntimeError, match="remote host"):
        validate_test_database_url("postgresql+psycopg://user:pw@prod-db.example.com:5432/ecommerce_test")


def test_explicit_and_implicit_full_order_refunds_are_identical(
    db_session: Session,
    seeded_catalog: list[Product],
    demo_customer: Customer,
) -> None:
    order = _create_delivered_order_with_shipping_and_discount(
        db_session, demo_customer, seeded_catalog, order_number="ORD-2026-9001"
    )
    explicit_all = [ReturnItemSelection(order_item_id=item.id, quantity=item.quantity) for item in order.items]

    # Damaged full return: both implicit and explicit include shipping ($6.99) -> full total 4704
    implicit_damaged = calculate_return_refund(order, reason_code="damaged_item", selected_items=None)
    explicit_damaged = calculate_return_refund(order, reason_code="damaged_item", selected_items=explicit_all)
    assert implicit_damaged.total_refund_cents == order.total_cents == 4704
    assert explicit_damaged.total_refund_cents == implicit_damaged.total_refund_cents
    assert explicit_damaged.shipping_refund_cents == implicit_damaged.shipping_refund_cents == 699

    # Change-of-mind full return: neither includes shipping -> net items 4005
    implicit_com = calculate_return_refund(order, reason_code="no_longer_needed", selected_items=None)
    explicit_com = calculate_return_refund(order, reason_code="no_longer_needed", selected_items=explicit_all)
    assert implicit_com.total_refund_cents == 4005
    assert explicit_com.total_refund_cents == implicit_com.total_refund_cents
    assert explicit_com.shipping_refund_cents == 0


def test_duplicate_order_item_selection_is_rejected(
    client: TestClient,
    db_session: Session,
    seeded_catalog: list[Product],
    demo_customer: Customer,
) -> None:
    order = _create_delivered_order_with_shipping_and_discount(
        db_session, demo_customer, seeded_catalog, order_number="ORD-2026-9002"
    )
    item = order.items[0]
    res = client.post(
        f"/api/orders/{order.id}/returns",
        json={
            "reason_code": "damaged_item",
            "items": [
                {"order_item_id": item.id, "quantity": 1},
                {"order_item_id": item.id, "quantity": 1},
            ],
        },
    )
    assert res.status_code == 400
    assert "Duplicate order_item_id" in res.json()["detail"]


def test_partial_refund_status_and_followup_return_for_remaining_item(
    client: TestClient,
    db_session: Session,
    seeded_catalog: list[Product],
    demo_customer: Customer,
) -> None:
    order = _create_delivered_order_with_shipping_and_discount(
        db_session, demo_customer, seeded_catalog, order_number="ORD-2026-9003"
    )
    item1, item2 = order.items[0], order.items[1]

    # Step 1: Return only item1 -> discount prorated (round(445 * 2950 / 4450) = 295), refund = 2655
    r1_res = client.post(
        f"/api/orders/{order.id}/returns",
        json={
            "reason_code": "damaged_item",
            "customer_note": "Item 1 arrived cracked",
            "items": [{"order_item_id": item1.id, "quantity": 1}],
        },
    )
    assert r1_res.status_code == 201
    r1 = r1_res.json()
    assert r1["refund_amount_cents"] == 2655

    # Approve first partial return -> order must be partially_refunded (NOT refunded)
    approve1 = client.post(f"/api/orders/returns/{r1['id']}/approve")
    assert approve1.status_code == 200
    order_mid = client.get(f"/api/orders/{order.id}").json()
    assert order_mid["status"] == "partially_refunded"
    assert order_mid["payment"]["status"] == "partially_refunded"
    assert order_mid["payment"]["refunded_cents"] == 2655

    # Attempting to return already-returned item1 again must be rejected
    dup_item1 = client.post(
        f"/api/orders/{order.id}/returns",
        json={
            "reason_code": "damaged_item",
            "items": [{"order_item_id": item1.id, "quantity": 1}],
        },
    )
    assert dup_item1.status_code == 400
    assert "already been fully returned" in dup_item1.json()["detail"]

    # Step 2: Return remaining item2 as damaged -> closes out remaining net item amount + shipping
    r2_res = client.post(
        f"/api/orders/{order.id}/returns",
        json={
            "reason_code": "damaged_item",
            "customer_note": "Item 2 also defective",
            "items": [{"order_item_id": item2.id, "quantity": 1}],
        },
    )
    assert r2_res.status_code == 201
    r2 = r2_res.json()
    # Remaining net item (4005 - 2655 = 1350) + shipping (699) = 2049; total refunded == 4704 exactly
    assert r2["refund_amount_cents"] == 2049
    assert r1["refund_amount_cents"] + r2["refund_amount_cents"] == order.total_cents

    approve2 = client.post(f"/api/orders/returns/{r2['id']}/approve")
    assert approve2.status_code == 200
    order_final = client.get(f"/api/orders/{order.id}").json()
    assert order_final["status"] == "refunded"
    assert order_final["payment"]["status"] == "refunded"
    assert order_final["payment"]["refunded_cents"] == order.total_cents
