"""Customer account endpoints."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import Customer
from app.schemas.user import CustomerCreate, CustomerRead

router = APIRouter(prefix="/api/users", tags=["users"])


@router.get("", response_model=list[CustomerRead])
def list_users(
    limit: int = Query(default=50, ge=1, le=200),
    db: Session = Depends(get_db),
) -> list[CustomerRead]:
    stmt = select(Customer).where(Customer.is_active.is_(True)).order_by(Customer.id.asc()).limit(limit)
    customers = db.scalars(stmt).all()
    return [CustomerRead.model_validate(c) for c in customers]


@router.get("/{user_id}", response_model=CustomerRead)
def get_user(user_id: int, db: Session = Depends(get_db)) -> CustomerRead:
    customer = db.get(Customer, user_id)
    if not customer:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Customer not found")
    return CustomerRead.model_validate(customer)


@router.post("", response_model=CustomerRead, status_code=status.HTTP_201_CREATED)
def create_user(payload: CustomerCreate, db: Session = Depends(get_db)) -> CustomerRead:
    normalized_email = payload.email.strip().lower()
    existing = db.scalar(select(Customer).where(Customer.email == normalized_email))
    if existing:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A customer with this email already exists",
        )
    customer = Customer(
        email=normalized_email,
        full_name=payload.full_name.strip(),
        phone=payload.phone,
        tier=payload.tier,
        default_shipping_address=payload.default_shipping_address,
    )
    db.add(customer)
    db.commit()
    db.refresh(customer)
    return CustomerRead.model_validate(customer)
