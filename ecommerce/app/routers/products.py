"""Product catalog, search, filtering, and review endpoints."""
from __future__ import annotations

import math

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session, selectinload

from app.database import get_db
from app.models import Product, ProductReview
from app.schemas.product import (
    CategoryCount,
    ProductDetail,
    ProductListResponse,
    ProductReviewCreate,
    ProductReviewRead,
    ProductSummary,
)

router = APIRouter(prefix="/api/products", tags=["products"])


@router.get("/categories", response_model=list[CategoryCount])
def list_categories(db: Session = Depends(get_db)) -> list[CategoryCount]:
    stmt = (
        select(Product.category, func.count(Product.id).label("count"))
        .where(Product.is_active.is_(True))
        .group_by(Product.category)
        .order_by(func.count(Product.id).desc(), Product.category.asc())
    )
    rows = db.execute(stmt).all()
    return [CategoryCount(category=row.category, count=row.count) for row in rows]


@router.get("", response_model=ProductListResponse)
def list_products(
    q: str | None = Query(default=None, description="Search title, description, brand, category, or SKU"),
    category: str | None = Query(default=None),
    brand: str | None = Query(default=None),
    min_price_cents: int | None = Query(default=None, ge=0),
    max_price_cents: int | None = Query(default=None, ge=0),
    in_stock_only: bool = Query(default=False),
    sort: str = Query(
        default="featured",
        pattern="^(featured|price_asc|price_desc|rating_desc|newest)$",
    ),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=24, ge=1, le=100),
    db: Session = Depends(get_db),
) -> ProductListResponse:
    filters = [Product.is_active.is_(True)]

    if q and q.strip():
        pattern = f"%{q.strip()}%"
        filters.append(
            or_(
                Product.title.ilike(pattern),
                Product.description.ilike(pattern),
                Product.brand.ilike(pattern),
                Product.category.ilike(pattern),
                Product.sku.ilike(pattern),
            )
        )
    if category and category.strip():
        filters.append(func.lower(Product.category) == category.strip().lower())
    if brand and brand.strip():
        filters.append(func.lower(Product.brand) == brand.strip().lower())
    if min_price_cents is not None:
        filters.append(Product.price_cents >= min_price_cents)
    if max_price_cents is not None:
        filters.append(Product.price_cents <= max_price_cents)
    if in_stock_only:
        filters.append(Product.stock > 0)

    count_stmt = select(func.count(Product.id)).where(*filters)
    total = db.scalar(count_stmt) or 0

    stmt = select(Product).where(*filters)
    if sort == "price_asc":
        stmt = stmt.order_by(Product.price_cents.asc(), Product.id.asc())
    elif sort == "price_desc":
        stmt = stmt.order_by(Product.price_cents.desc(), Product.id.asc())
    elif sort == "rating_desc":
        stmt = stmt.order_by(Product.average_rating.desc(), Product.review_count.desc(), Product.id.asc())
    elif sort == "newest":
        stmt = stmt.order_by(Product.created_at.desc(), Product.id.desc())
    else:
        stmt = stmt.order_by(Product.average_rating.desc(), Product.id.asc())

    offset = (page - 1) * page_size
    products = db.scalars(stmt.offset(offset).limit(page_size)).all()
    total_pages = max(1, math.ceil(total / page_size)) if total > 0 else 1

    return ProductListResponse(
        items=[ProductSummary.model_validate(p) for p in products],
        total=total,
        page=page,
        page_size=page_size,
        total_pages=total_pages,
    )


@router.get("/{product_id}", response_model=ProductDetail)
def get_product(product_id: int, db: Session = Depends(get_db)) -> ProductDetail:
    stmt = (
        select(Product)
        .options(selectinload(Product.reviews))
        .where(Product.id == product_id, Product.is_active.is_(True))
        .execution_options(populate_existing=True)
    )
    product = db.scalar(stmt)
    if not product:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Product not found")
    return ProductDetail.model_validate(product)


@router.post("/{product_id}/reviews", response_model=ProductReviewRead, status_code=status.HTTP_201_CREATED)
def add_product_review(
    product_id: int,
    payload: ProductReviewCreate,
    db: Session = Depends(get_db),
) -> ProductReviewRead:
    product = db.get(Product, product_id)
    if not product or not product.is_active:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Product not found")

    review = ProductReview(
        product_id=product.id,
        reviewer_name=payload.reviewer_name.strip(),
        reviewer_email=payload.reviewer_email,
        rating=payload.rating,
        title=payload.title,
        comment=payload.comment.strip(),
        verified_purchase=payload.verified_purchase,
    )
    db.add(review)
    db.flush()

    avg_rating, review_count = db.execute(
        select(func.avg(ProductReview.rating), func.count(ProductReview.id)).where(
            ProductReview.product_id == product.id
        )
    ).one()
    product.average_rating = round(float(avg_rating or 0.0), 2)
    product.review_count = int(review_count or 0)

    db.commit()
    db.refresh(review)
    return ProductReviewRead.model_validate(review)
