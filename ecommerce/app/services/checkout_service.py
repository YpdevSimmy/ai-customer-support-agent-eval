"""Transactional checkout business service."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
import secrets

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.config import settings
from app.models import (
    Cart,
    CartItem,
    Customer,
    Order,
    OrderItem,
    Payment,
    Product,
    Shipment,
)
from app.schemas.order import CheckoutRequest


def _generate_order_number() -> str:
    now = datetime.now(timezone.utc)
    suffix = secrets.token_hex(3).upper()
    return f"ORD-{now.year}-{suffix}"


def apply_coupon(
    coupon_code: str | None,
    subtotal_cents: int,
    customer_tier: str,
) -> tuple[str | None, int, int]:
    """Validate coupon and return (normalized_code, discount_cents, shipping_cents)."""
    free_shipping = (
        subtotal_cents >= settings.free_shipping_threshold_cents
        or customer_tier in {"plus", "vip"}
    )
    discount_cents = 0
    normalized: str | None = None

    if coupon_code and coupon_code.strip():
        normalized = coupon_code.strip().upper()
        if normalized == "SAVE10":
            discount_cents = int(round(subtotal_cents * 0.10))
        elif normalized == "WELCOME15":
            if subtotal_cents < 7500:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="Coupon WELCOME15 requires a minimum subtotal of $75.00",
                )
            discount_cents = int(round(subtotal_cents * 0.15))
        elif normalized == "FREESHIP":
            free_shipping = True
        else:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Unknown coupon code '{normalized}'. Valid codes: SAVE10, WELCOME15, FREESHIP",
            )

    if subtotal_cents - discount_cents >= settings.free_shipping_threshold_cents:
        free_shipping = True

    shipping_cents = 0 if free_shipping else settings.standard_shipping_cents
    return normalized, discount_cents, shipping_cents


def execute_checkout(db: Session, payload: CheckoutRequest) -> Order:
    """Validate cart & inventory, create order/payment/shipment atomically, and clear cart."""
    customer = db.get(Customer, payload.customer_id)
    if not customer:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Customer not found")

    cart = db.scalar(
        select(Cart)
        .options(selectinload(Cart.items).selectinload(CartItem.product))
        .where(Cart.customer_id == customer.id)
        .execution_options(populate_existing=True)
    )
    if not cart or not cart.items:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Cart is empty")

    product_ids = [item.product_id for item in cart.items]
    product_stmt = select(Product).where(Product.id.in_(product_ids))
    if db.bind is not None and db.bind.dialect.name != "sqlite":
        product_stmt = product_stmt.with_for_update()
    locked_products = {p.id: p for p in db.scalars(product_stmt).all()}

    subtotal_cents = 0
    order_items_data: list[tuple[Product, int, int]] = []
    for cart_item in cart.items:
        product = locked_products.get(cart_item.product_id)
        if not product or not product.is_active:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Product ID {cart_item.product_id} is no longer available",
            )
        if cart_item.quantity > product.stock:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=(
                    f"Insufficient stock for '{product.title}': "
                    f"requested {cart_item.quantity}, available {product.stock}"
                ),
            )
        line_total = product.price_cents * cart_item.quantity
        subtotal_cents += line_total
        order_items_data.append((product, cart_item.quantity, line_total))

    normalized_coupon, discount_cents, shipping_cents = apply_coupon(
        payload.coupon_code, subtotal_cents, customer.tier
    )
    total_cents = subtotal_cents - discount_cents + shipping_cents
    now = datetime.now(timezone.utc)

    order = Order(
        order_number=_generate_order_number(),
        customer_id=customer.id,
        status="cancelled" if payload.simulate_payment_failure else "pending",
        coupon_code=normalized_coupon,
        subtotal_cents=subtotal_cents,
        discount_cents=discount_cents,
        shipping_cents=shipping_cents,
        total_cents=total_cents,
        currency="USD",
        shipping_address=payload.shipping_address.strip(),
        notes=payload.notes,
        created_at=now,
        updated_at=now,
    )
    db.add(order)
    db.flush()

    for product, qty, line_total in order_items_data:
        db.add(
            OrderItem(
                order_id=order.id,
                product_id=product.id,
                product_title=product.title,
                product_sku=product.sku,
                unit_price_cents=product.price_cents,
                quantity=qty,
                line_total_cents=line_total,
            )
        )
        if not payload.simulate_payment_failure:
            product.stock -= qty

    tx_ref = f"TXN-{secrets.token_hex(6).upper()}"
    if payload.simulate_payment_failure:
        db.add(
            Payment(
                order_id=order.id,
                method=payload.payment_method,
                status="failed",
                amount_cents=total_cents,
                refunded_cents=0,
                transaction_ref=tx_ref,
                failure_reason="Card declined by issuer (simulated)",
                created_at=now,
            )
        )
    else:
        db.add(
            Payment(
                order_id=order.id,
                method=payload.payment_method,
                status="captured",
                amount_cents=total_cents,
                refunded_cents=0,
                transaction_ref=tx_ref,
                created_at=now,
            )
        )
        db.add(
            Shipment(
                order_id=order.id,
                carrier="UPS",
                tracking_number=f"1Z999AA{secrets.token_hex(5).upper()}",
                status="label_created",
                estimated_delivery_at=now + timedelta(days=4),
                last_location="San Francisco Fulfillment Center, CA",
                updated_at=now,
            )
        )
        for item in list(cart.items):
            db.delete(item)
        cart.updated_at = now

    db.commit()
    return order
