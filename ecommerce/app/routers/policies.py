"""Store policy endpoints (used by storefront UI and AI support agent)."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import StorePolicy
from app.schemas.policy import StorePolicyRead

router = APIRouter(prefix="/api/policies", tags=["policies"])


@router.get("", response_model=list[StorePolicyRead])
def list_policies(
    category: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> list[StorePolicyRead]:
    stmt = select(StorePolicy).order_by(StorePolicy.id.asc())
    if category and category.strip():
        stmt = stmt.where(StorePolicy.category == category.strip().lower())
    policies = db.scalars(stmt).all()
    return [StorePolicyRead.model_validate(p) for p in policies]


@router.get("/{slug}", response_model=StorePolicyRead)
def get_policy(slug: str, db: Session = Depends(get_db)) -> StorePolicyRead:
    policy = db.scalar(select(StorePolicy).where(StorePolicy.slug == slug.strip().lower()))
    if not policy:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Policy not found")
    return StorePolicyRead.model_validate(policy)
