"""Customer Pydantic schemas."""
from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


class CustomerCreate(BaseModel):
    email: str = Field(..., min_length=5, max_length=255)
    full_name: str = Field(..., min_length=1, max_length=160)
    phone: str | None = Field(default=None, max_length=40)
    tier: str = Field(default="standard", pattern="^(standard|plus|vip)$")
    default_shipping_address: str | None = Field(default=None, max_length=500)


class CustomerRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    email: str
    full_name: str
    phone: str | None
    tier: str
    default_shipping_address: str | None
    is_active: bool
    created_at: datetime
