"""Shopping cart Pydantic schemas."""
from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


class CartItemAdd(BaseModel):
    product_id: int = Field(..., ge=1)
    quantity: int = Field(default=1, ge=1, le=99)


class CartItemUpdate(BaseModel):
    quantity: int = Field(..., ge=0, le=99)


class CartItemRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    product_id: int
    product_title: str
    product_sku: str
    thumbnail_url: str | None
    unit_price_cents: int
    available_stock: int
    quantity: int
    line_total_cents: int


class CartRead(BaseModel):
    id: int
    customer_id: int
    items: list[CartItemRead]
    item_count: int
    subtotal_cents: int
    estimated_shipping_cents: int
    free_shipping_threshold_cents: int
    updated_at: datetime
