"""Health check and database connectivity endpoint."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import Customer, Order, Product, StorePolicy

router = APIRouter(prefix="/api", tags=["health"])


@router.get("/health")
def health_check(db: Session = Depends(get_db)) -> dict:
    db.execute(text("SELECT 1"))
    product_count = db.scalar(select(func.count(Product.id))) or 0
    customer_count = db.scalar(select(func.count(Customer.id))) or 0
    order_count = db.scalar(select(func.count(Order.id))) or 0
    policy_count = db.scalar(select(func.count(StorePolicy.id))) or 0
    return {
        "status": "ok",
        "database": "connected",
        "counts": {
            "products": product_count,
            "customers": customer_count,
            "orders": order_count,
            "policies": policy_count,
        },
    }
