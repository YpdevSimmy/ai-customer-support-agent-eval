"""Tests for idempotent DummyJSON import and deterministic Faker seeding."""
from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Order, Product, StorePolicy
from scripts.import_dummyjson import import_products_from_payload
from scripts.seed_synthetic import seed_synthetic_data
from tests.conftest import SAMPLE_DUMMYJSON_PAYLOAD


def test_dummyjson_import_is_idempotent(db_session: Session) -> None:
    first = import_products_from_payload(db_session, SAMPLE_DUMMYJSON_PAYLOAD)
    assert first["created"] == 3
    assert first["updated"] == 0
    assert first["reviews_imported"] == 2

    second = import_products_from_payload(db_session, SAMPLE_DUMMYJSON_PAYLOAD)
    assert second["created"] == 0
    assert second["updated"] == 3
    assert db_session.query(Product).count() == 3


def test_synthetic_seed_financial_integrity_and_policies(db_session: Session) -> None:
    import_products_from_payload(db_session, SAMPLE_DUMMYJSON_PAYLOAD)
    stats = seed_synthetic_data(db_session, seed=42, total_customers=10, total_orders=25)
    assert stats["customers_total"] == 10
    assert stats["orders_created"] == 25
    assert db_session.query(StorePolicy).count() == 6

    orders = db_session.scalars(select(Order)).all()
    assert len(orders) == 25
    leaked_markers = ("eligible", "return window", "45-day", "30-day", "outside standard", "card decline")
    for order in orders:
        assert order.total_cents == order.subtotal_cents - order.discount_cents + order.shipping_cents
        assert order.subtotal_cents == sum(item.line_total_cents for item in order.items)
        assert order.payment is not None
        assert order.payment.amount_cents == order.total_cents
        note_lower = (order.notes or "").lower()
        for marker in leaked_markers:
            assert marker not in note_lower, (
                f"Order {order.order_number} notes leaked evaluation ground truth ('{marker}'): {order.notes}"
            )
