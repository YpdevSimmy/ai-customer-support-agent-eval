"""Pre-shipment order cancellation business service."""
from __future__ import annotations

from datetime import datetime, timezone

from fastapi import HTTPException, status
from sqlalchemy.orm import Session

from app.models import Order, Product
from app.schemas.order import OrderCancelRequest


def cancel_order(
    db: Session,
    order: Order,
    payload: OrderCancelRequest | None = None,
) -> Order:
    """Cancel a pending/processing order, restore stock, and refund captured payment."""
    if order.status not in {"pending", "processing"}:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                f"Order in status '{order.status}' cannot be cancelled. "
                "Only pending or processing orders can be cancelled before shipment."
            ),
        )

    for item in order.items:
        product = db.get(Product, item.product_id)
        if product:
            product.stock += item.quantity

    now = datetime.now(timezone.utc)
    order.status = "cancelled"
    order.updated_at = now
    if payload and payload.reason:
        order.notes = f"{order.notes + ' | ' if order.notes else ''}Cancelled: {payload.reason}"

    if order.payment and order.payment.status == "captured":
        order.payment.status = "refunded"
        order.payment.refunded_cents = order.payment.amount_cents

    if order.shipment:
        order.shipment.status = "cancelled"
        order.shipment.updated_at = now

    db.commit()
    return order
