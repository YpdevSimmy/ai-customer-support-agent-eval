"""Orders, checkout, cancellation, and return/refund endpoints."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
import secrets

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.config import settings
from app.database import get_db
from app.models import (
    Cart,
    CartItem,
    Customer,
    Order,
    OrderItem,
    Payment,
    Product,
    ReturnRequest,
    Shipment,
)
from app.schemas.order import (
    CheckoutRequest,
    OrderCancelRequest,
    OrderRead,
    ReturnApproveRequest,
    ReturnCreateRequest,
    ReturnRequestRead,
)

router = APIRouter(prefix="/api/orders", tags=["orders"])


def _order_query():
    return (
        select(Order)
        .options(
            selectinload(Order.items),
            selectinload(Order.payment),
            selectinload(Order.shipment),
            selectinload(Order.return_requests),
        )
        .execution_options(populate_existing=True)
    )


def _generate_order_number() -> str:
    now = datetime.now(timezone.utc)
    suffix = secrets.token_hex(3).upper()
    return f"ORD-{now.year}-{suffix}"


def _generate_rma_number() -> str:
    now = datetime.now(timezone.utc)
    suffix = secrets.token_hex(3).upper()
    return f"RMA-{now.year}-{suffix}"


def _apply_coupon(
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


@router.get("", response_model=list[OrderRead])
def list_orders(
    customer_id: int | None = Query(default=None),
    order_number: str | None = Query(default=None),
    order_status: str | None = Query(default=None, alias="status"),
    limit: int = Query(default=50, ge=1, le=200),
    db: Session = Depends(get_db),
) -> list[OrderRead]:
    stmt = _order_query()
    if customer_id is not None:
        stmt = stmt.where(Order.customer_id == customer_id)
    if order_number and order_number.strip():
        stmt = stmt.where(Order.order_number == order_number.strip().upper())
    if order_status and order_status.strip():
        stmt = stmt.where(Order.status == order_status.strip().lower())

    orders = db.scalars(stmt.order_by(Order.created_at.desc()).limit(limit)).all()
    return [OrderRead.model_validate(o) for o in orders]


@router.get("/by-number/{order_number}", response_model=OrderRead)
def get_order_by_number(order_number: str, db: Session = Depends(get_db)) -> OrderRead:
    order = db.scalar(_order_query().where(Order.order_number == order_number.strip().upper()))
    if not order:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Order not found")
    return OrderRead.model_validate(order)


@router.get("/{order_id}", response_model=OrderRead)
def get_order(order_id: int, db: Session = Depends(get_db)) -> OrderRead:
    order = db.scalar(_order_query().where(Order.id == order_id))
    if not order:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Order not found")
    return OrderRead.model_validate(order)


@router.post("/checkout", response_model=OrderRead, status_code=status.HTTP_201_CREATED)
def checkout(payload: CheckoutRequest, db: Session = Depends(get_db)) -> OrderRead:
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
                detail=f"Insufficient stock for '{product.title}': requested {cart_item.quantity}, available {product.stock}",
            )
        line_total = product.price_cents * cart_item.quantity
        subtotal_cents += line_total
        order_items_data.append((product, cart_item.quantity, line_total))

    normalized_coupon, discount_cents, shipping_cents = _apply_coupon(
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
    created = db.scalar(_order_query().where(Order.id == order.id))
    assert created is not None
    return OrderRead.model_validate(created)


@router.post("/{order_id}/cancel", response_model=OrderRead)
def cancel_order(
    order_id: int,
    payload: OrderCancelRequest | None = None,
    db: Session = Depends(get_db),
) -> OrderRead:
    order = db.scalar(_order_query().where(Order.id == order_id))
    if not order:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Order not found")

    if order.status not in {"pending", "processing"}:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Order in status '{order.status}' cannot be cancelled. Only pending or processing orders can be cancelled before shipment.",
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
    updated = db.scalar(_order_query().where(Order.id == order.id))
    assert updated is not None
    return OrderRead.model_validate(updated)


@router.post("/{order_id}/returns", response_model=ReturnRequestRead, status_code=status.HTTP_201_CREATED)
def create_return_request(
    order_id: int,
    payload: ReturnCreateRequest,
    db: Session = Depends(get_db),
) -> ReturnRequestRead:
    order = db.scalar(_order_query().where(Order.id == order_id))
    if not order:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Order not found")

    if order.status != "delivered":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Returns can only be opened for delivered orders (current status: '{order.status}')",
        )

    if any(r.status in {"requested", "approved", "received"} for r in order.return_requests):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="An active return request already exists for this order",
        )

    customer = db.get(Customer, order.customer_id)
    window_days = 45 if (customer and customer.tier == "vip") else settings.default_return_window_days
    now = datetime.now(timezone.utc)

    if order.shipment and order.shipment.delivered_at:
        delivered_at = order.shipment.delivered_at
        if delivered_at.tzinfo is None:
            delivered_at = delivered_at.replace(tzinfo=timezone.utc)
        days_since_delivery = (now - delivered_at).days
        if days_since_delivery > window_days:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=(
                    f"Return window expired: order was delivered {days_since_delivery} days ago "
                    f"(eligible window is {window_days} days for {customer.tier if customer else 'standard'} tier)."
                ),
            )

    order_items_by_id = {item.id: item for item in order.items}
    requested_items_serialized: list[dict] = []

    if payload.items:
        refund_subtotal = 0
        for sel in payload.items:
            item = order_items_by_id.get(sel.order_item_id)
            if not item:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=f"Order item {sel.order_item_id} does not belong to order {order.order_number}",
                )
            if sel.quantity > item.quantity:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=f"Requested return quantity ({sel.quantity}) exceeds ordered quantity ({item.quantity}) for '{item.product_title}'",
                )
            line_refund = item.unit_price_cents * sel.quantity
            refund_subtotal += line_refund
            requested_items_serialized.append(
                {
                    "order_item_id": item.id,
                    "product_id": item.product_id,
                    "product_title": item.product_title,
                    "quantity": sel.quantity,
                    "unit_price_cents": item.unit_price_cents,
                }
            )
        # Apply proportional order-level discount if applicable
        if order.subtotal_cents > 0 and order.discount_cents > 0:
            proportional_discount = int(round(order.discount_cents * (refund_subtotal / order.subtotal_cents)))
            refund_amount_cents = max(0, refund_subtotal - proportional_discount)
        else:
            refund_amount_cents = refund_subtotal
    else:
        for item in order.items:
            requested_items_serialized.append(
                {
                    "order_item_id": item.id,
                    "product_id": item.product_id,
                    "product_title": item.product_title,
                    "quantity": item.quantity,
                    "unit_price_cents": item.unit_price_cents,
                }
            )
        # Full item refund; include shipping only for damaged/wrong/defective items
        if payload.reason_code in {"damaged_item", "wrong_item", "defective"}:
            refund_amount_cents = order.total_cents
        else:
            refund_amount_cents = max(0, order.subtotal_cents - order.discount_cents)

    return_req = ReturnRequest(
        order_id=order.id,
        rma_number=_generate_rma_number(),
        status="requested",
        reason_code=payload.reason_code,
        customer_note=payload.customer_note,
        requested_items=requested_items_serialized,
        refund_amount_cents=refund_amount_cents,
        created_at=now,
        updated_at=now,
    )
    order.status = "return_requested"
    order.updated_at = now
    db.add(return_req)
    db.commit()
    db.refresh(return_req)
    return ReturnRequestRead.model_validate(return_req)


@router.post("/returns/{return_id}/approve", response_model=ReturnRequestRead)
def approve_return_request(
    return_id: int,
    payload: ReturnApproveRequest | None = None,
    db: Session = Depends(get_db),
) -> ReturnRequestRead:
    return_req = db.get(ReturnRequest, return_id)
    if not return_req:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Return request not found")

    if return_req.status not in {"requested", "approved", "received"}:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Return request in status '{return_req.status}' cannot be refunded",
        )

    order = db.scalar(_order_query().where(Order.id == return_req.order_id))
    assert order is not None
    now = datetime.now(timezone.utc)

    return_req.status = "refunded"
    return_req.resolution_note = (
        payload.resolution_note if (payload and payload.resolution_note) else "Return approved and refund issued."
    )
    return_req.updated_at = now

    if order.payment:
        new_refunded = min(order.payment.amount_cents, order.payment.refunded_cents + return_req.refund_amount_cents)
        order.payment.refunded_cents = new_refunded
        if new_refunded >= order.payment.amount_cents:
            order.payment.status = "refunded"
            order.status = "refunded"
        else:
            order.payment.status = "partially_refunded"
            order.status = "refunded"

    order.updated_at = now
    db.commit()
    db.refresh(return_req)
    return ReturnRequestRead.model_validate(return_req)
