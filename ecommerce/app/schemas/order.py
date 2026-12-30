"""Order, payment, shipment, and return request Pydantic schemas."""
from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


class CheckoutRequest(BaseModel):
    customer_id: int = Field(..., ge=1)
    shipping_address: str = Field(..., min_length=5, max_length=500)
    payment_method: str = Field(default="card", pattern="^(card|paypal|apple_pay)$")
    coupon_code: str | None = Field(default=None, max_length=40)
    notes: str | None = Field(default=None, max_length=1000)
    simulate_payment_failure: bool = False


class OrderCancelRequest(BaseModel):
    reason: str | None = Field(default=None, max_length=500)


class ReturnItemSelection(BaseModel):
    order_item_id: int = Field(..., ge=1)
    quantity: int = Field(..., ge=1, le=99)


class ReturnCreateRequest(BaseModel):
    reason_code: str = Field(
        ...,
        pattern="^(damaged_item|wrong_item|not_as_described|no_longer_needed|defective|late_delivery)$",
    )
    customer_note: str | None = Field(default=None, max_length=2000)
    items: list[ReturnItemSelection] | None = None


class ReturnApproveRequest(BaseModel):
    resolution_note: str | None = Field(default=None, max_length=1000)


class OrderItemRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    product_id: int
    product_title: str
    product_sku: str
    unit_price_cents: int
    quantity: int
    line_total_cents: int


class PaymentRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    method: str
    status: str
    amount_cents: int
    refunded_cents: int
    transaction_ref: str
    failure_reason: str | None
    created_at: datetime


class ShipmentRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    carrier: str
    tracking_number: str
    status: str
    estimated_delivery_at: datetime | None
    delivered_at: datetime | None
    delay_reason: str | None
    last_location: str | None
    updated_at: datetime


class ReturnRequestRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    order_id: int
    rma_number: str
    status: str
    reason_code: str
    customer_note: str | None
    resolution_note: str | None
    requested_items: list[dict]
    refund_amount_cents: int
    created_at: datetime
    updated_at: datetime


class OrderRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    order_number: str
    customer_id: int
    status: str
    coupon_code: str | None
    subtotal_cents: int
    discount_cents: int
    shipping_cents: int
    total_cents: int
    currency: str
    shipping_address: str
    notes: str | None
    created_at: datetime
    updated_at: datetime
    items: list[OrderItemRead] = []
    payment: PaymentRead | None = None
    shipment: ShipmentRead | None = None
    return_requests: list[ReturnRequestRead] = []
