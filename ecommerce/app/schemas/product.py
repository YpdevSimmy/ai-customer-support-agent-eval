"""Product and review Pydantic schemas."""
from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


class ProductReviewCreate(BaseModel):
    reviewer_name: str = Field(..., min_length=1, max_length=160)
    reviewer_email: str | None = Field(default=None, max_length=255)
    rating: int = Field(..., ge=1, le=5)
    title: str | None = Field(default=None, max_length=255)
    comment: str = Field(..., min_length=2, max_length=4000)
    verified_purchase: bool = True


class ProductReviewRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    product_id: int
    reviewer_name: str
    rating: int
    title: str | None
    comment: str
    verified_purchase: bool
    helpful_votes: int
    created_at: datetime


class ProductSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    source: str
    source_product_id: str | None
    sku: str
    title: str
    description: str
    category: str
    brand: str | None
    price_cents: int
    discount_percentage: float
    stock: int
    average_rating: float
    review_count: int
    thumbnail_url: str | None
    tags: list[str]


class ProductDetail(ProductSummary):
    images: list[str]
    specs: dict
    warranty_information: str | None
    shipping_information: str | None
    return_policy: str | None
    reviews: list[ProductReviewRead] = []


class ProductListResponse(BaseModel):
    items: list[ProductSummary]
    total: int
    page: int
    page_size: int
    total_pages: int


class CategoryCount(BaseModel):
    category: str
    count: int
