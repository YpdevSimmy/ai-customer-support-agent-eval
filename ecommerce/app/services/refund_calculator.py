"""Unified return selection validation and refund calculation service."""
from __future__ import annotations

from dataclasses import dataclass

from fastapi import HTTPException, status

from app.models import Order, OrderItem
from app.schemas.order import ReturnItemSelection

SHIPPING_REFUNDABLE_REASONS = frozenset({"damaged_item", "wrong_item", "defective"})


@dataclass(frozen=True)
class RefundCalculation:
    requested_items: list[dict]
    items_subtotal_cents: int
    discount_deducted_cents: int
    items_refund_cents: int
    shipping_refund_cents: int
    total_refund_cents: int
    returns_all_remaining_items: bool


def get_prior_returned_quantities(order: Order) -> dict[int, int]:
    """Return cumulative already-requested/refunded item quantities across non-rejected returns."""
    returned: dict[int, int] = {}
    for req in order.return_requests:
        if req.status == "rejected":
            continue
        for entry in req.requested_items or []:
            item_id = int(entry["order_item_id"])
            qty = int(entry["quantity"])
            returned[item_id] = returned.get(item_id, 0) + qty
    return returned


def get_prior_refunded_total_cents(order: Order) -> int:
    """Return cumulative refund amount committed across non-rejected return requests."""
    return sum(req.refund_amount_cents for req in order.return_requests if req.status != "rejected")


def calculate_return_refund(
    order: Order,
    *,
    reason_code: str,
    selected_items: list[ReturnItemSelection] | None = None,
) -> RefundCalculation:
    """Normalize explicit or full-order return selections and compute exact refund cents.

    Both implicit full-order returns (selected_items=None) and explicit selections
    (selected_items=[...]) flow through the exact same normalization and calculation
    pipeline so discount proration and shipping refunds are guaranteed consistent.
    """
    order_items_by_id: dict[int, OrderItem] = {item.id: item for item in order.items}
    prior_qty_by_item = get_prior_returned_quantities(order)
    remaining_qty_by_item: dict[int, int] = {
        item.id: max(0, item.quantity - prior_qty_by_item.get(item.id, 0))
        for item in order.items
    }

    normalized_pairs: list[tuple[OrderItem, int]] = []
    if selected_items is not None:
        if len(selected_items) == 0:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="At least one item must be specified when providing an items list",
            )
        seen_item_ids: set[int] = set()
        for sel in selected_items:
            if sel.order_item_id in seen_item_ids:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=f"Duplicate order_item_id {sel.order_item_id} in return request",
                )
            seen_item_ids.add(sel.order_item_id)

            item = order_items_by_id.get(sel.order_item_id)
            if item is None:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=f"Order item {sel.order_item_id} does not belong to order {order.order_number}",
                )
            remaining = remaining_qty_by_item.get(item.id, 0)
            if remaining <= 0:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=f"Order item '{item.product_title}' has already been fully returned",
                )
            if sel.quantity > remaining:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=(
                        f"Requested return quantity ({sel.quantity}) exceeds remaining returnable "
                        f"quantity ({remaining}) for '{item.product_title}'"
                    ),
                )
            normalized_pairs.append((item, sel.quantity))
    else:
        for item in order.items:
            remaining = remaining_qty_by_item.get(item.id, 0)
            if remaining > 0:
                normalized_pairs.append((item, remaining))
        if not normalized_pairs:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="All items in this order have already been returned",
            )

    selected_qty_map = {item.id: qty for item, qty in normalized_pairs}
    returns_all_remaining_items = all(
        selected_qty_map.get(item.id, 0) == remaining_qty_by_item.get(item.id, 0)
        for item in order.items
    )

    items_subtotal_cents = sum(item.unit_price_cents * qty for item, qty in normalized_pairs)
    net_order_items_cents = max(0, order.subtotal_cents - order.discount_cents)
    prior_refunded_total = get_prior_refunded_total_cents(order)

    if order.subtotal_cents > 0 and order.discount_cents > 0:
        if returns_all_remaining_items:
            # Close out remaining net item total cleanly to avoid 1-cent rounding drift across partial returns
            prior_items_refund = min(net_order_items_cents, prior_refunded_total)
            items_refund_cents = max(0, net_order_items_cents - prior_items_refund)
            discount_deducted_cents = max(0, items_subtotal_cents - items_refund_cents)
        else:
            discount_deducted_cents = int(
                round(order.discount_cents * (items_subtotal_cents / order.subtotal_cents))
            )
            items_refund_cents = max(0, items_subtotal_cents - discount_deducted_cents)
    else:
        discount_deducted_cents = 0
        items_refund_cents = items_subtotal_cents

    # Unified shipping refund rule: refundable when reason qualifies and all items of the order are returned
    shipping_refund_cents = 0
    if reason_code in SHIPPING_REFUNDABLE_REASONS and returns_all_remaining_items and order.shipping_cents > 0:
        max_remaining_refundable = max(0, order.total_cents - prior_refunded_total)
        shipping_refund_cents = min(order.shipping_cents, max(0, max_remaining_refundable - items_refund_cents))

    max_refundable = max(0, order.total_cents - prior_refunded_total)
    total_refund_cents = min(max_refundable, items_refund_cents + shipping_refund_cents)

    requested_items = [
        {
            "order_item_id": item.id,
            "product_id": item.product_id,
            "product_title": item.product_title,
            "quantity": qty,
            "unit_price_cents": item.unit_price_cents,
        }
        for item, qty in normalized_pairs
    ]

    return RefundCalculation(
        requested_items=requested_items,
        items_subtotal_cents=items_subtotal_cents,
        discount_deducted_cents=discount_deducted_cents,
        items_refund_cents=items_refund_cents,
        shipping_refund_cents=shipping_refund_cents,
        total_refund_cents=total_refund_cents,
        returns_all_remaining_items=returns_all_remaining_items,
    )
