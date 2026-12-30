"""Return request creation, policy enforcement, and refund approval service."""
from __future__ import annotations

from datetime import datetime, timezone
import secrets

from fastapi import HTTPException, status
from sqlalchemy.orm import Session

from app.config import settings
from app.models import Customer, Order, ReturnRequest
from app.schemas.order import ReturnApproveRequest, ReturnCreateRequest
from app.services.refund_calculator import (
    calculate_return_refund,
    get_prior_returned_quantities,
)


def _generate_rma_number() -> str:
    now = datetime.now(timezone.utc)
    suffix = secrets.token_hex(3).upper()
    return f"RMA-{now.year}-{suffix}"


def _all_items_returned_and_refunded(order: Order) -> bool:
    refunded_qty: dict[int, int] = {}
    for req in order.return_requests:
        if req.status != "refunded":
            continue
        for entry in req.requested_items or []:
            item_id = int(entry["order_item_id"])
            refunded_qty[item_id] = refunded_qty.get(item_id, 0) + int(entry["quantity"])
    return all(refunded_qty.get(item.id, 0) >= item.quantity for item in order.items)


def create_return_request(
    db: Session,
    order: Order,
    payload: ReturnCreateRequest,
) -> ReturnRequest:
    """Validate return eligibility & policy window, compute refund, and open an RMA."""
    if order.status not in {"delivered", "partially_refunded"}:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                "Returns can only be opened for delivered or partially refunded orders "
                f"(current status: '{order.status}')"
            ),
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
                    f"(eligible window is {window_days} days for "
                    f"{customer.tier if customer else 'standard'} tier)."
                ),
            )

    calc = calculate_return_refund(
        order,
        reason_code=payload.reason_code,
        selected_items=payload.items,
    )

    return_req = ReturnRequest(
        order_id=order.id,
        rma_number=_generate_rma_number(),
        status="requested",
        reason_code=payload.reason_code,
        customer_note=payload.customer_note,
        requested_items=calc.requested_items,
        refund_amount_cents=calc.total_refund_cents,
        created_at=now,
        updated_at=now,
    )
    order.status = "return_requested"
    order.updated_at = now
    db.add(return_req)
    db.commit()
    db.refresh(return_req)
    return return_req


def approve_return_request(
    db: Session,
    return_req: ReturnRequest,
    order: Order,
    payload: ReturnApproveRequest | None = None,
) -> ReturnRequest:
    """Approve an active RMA and update payment & order status accurately (partially_refunded vs refunded)."""
    if return_req.status not in {"requested", "approved", "received"}:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Return request in status '{return_req.status}' cannot be refunded",
        )

    now = datetime.now(timezone.utc)
    return_req.status = "refunded"
    return_req.resolution_note = (
        payload.resolution_note
        if (payload and payload.resolution_note)
        else "Return approved and refund issued."
    )
    return_req.updated_at = now

    all_items_refunded = _all_items_returned_and_refunded(order)
    fully_refunded_payment = False

    if order.payment:
        new_refunded = min(
            order.payment.amount_cents,
            order.payment.refunded_cents + return_req.refund_amount_cents,
        )
        order.payment.refunded_cents = new_refunded
        if new_refunded >= order.payment.amount_cents:
            order.payment.status = "refunded"
            fully_refunded_payment = True
        else:
            order.payment.status = "partially_refunded"

    if fully_refunded_payment or all_items_refunded:
        order.status = "refunded"
    else:
        # Remaining items still unreturned -> keep order open for further partial returns
        prior_qty = get_prior_returned_quantities(order)
        has_remaining_items = any(prior_qty.get(item.id, 0) < item.quantity for item in order.items)
        order.status = "partially_refunded" if has_remaining_items else "refunded"

    order.updated_at = now
    db.commit()
    db.refresh(return_req)
    return return_req
