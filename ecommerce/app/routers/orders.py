"""Orders, checkout, cancellation, and return/refund REST endpoints."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.database import get_db
from app.models import Order, ReturnRequest
from app.schemas.order import (
    CheckoutRequest,
    OrderCancelRequest,
    OrderRead,
    ReturnApproveRequest,
    ReturnCreateRequest,
    ReturnRequestRead,
)
from app.services import (
    approve_return_request as approve_return_service,
    cancel_order as cancel_order_service,
    create_return_request as create_return_service,
    execute_checkout,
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
    order = execute_checkout(db, payload)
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

    cancel_order_service(db, order, payload)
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

    return_req = create_return_service(db, order, payload)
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

    order = db.scalar(_order_query().where(Order.id == return_req.order_id))
    assert order is not None
    updated_return = approve_return_service(db, return_req, order, payload)
    return ReturnRequestRead.model_validate(updated_return)
