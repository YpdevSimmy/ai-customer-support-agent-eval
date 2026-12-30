"""Persistent shopping cart endpoints."""
from __future__ import annotations

from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.config import settings
from app.database import get_db
from app.models import Cart, CartItem, Customer, Product
from app.schemas.cart import CartItemAdd, CartItemRead, CartItemUpdate, CartRead

router = APIRouter(prefix="/api/carts", tags=["carts"])


def _get_or_create_cart(db: Session, customer_id: int) -> Cart:
    customer = db.get(Customer, customer_id)
    if not customer:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Customer not found")

    cart = db.scalar(
        select(Cart)
        .options(selectinload(Cart.items).selectinload(CartItem.product))
        .where(Cart.customer_id == customer_id)
        .execution_options(populate_existing=True)
    )
    if cart is None:
        cart = Cart(customer_id=customer_id)
        db.add(cart)
        db.commit()
        db.refresh(cart)
        cart = db.scalar(
            select(Cart)
            .options(selectinload(Cart.items).selectinload(CartItem.product))
            .where(Cart.id == cart.id)
            .execution_options(populate_existing=True)
        )
    assert cart is not None
    return cart


def _serialize_cart(cart: Cart, customer: Customer) -> CartRead:
    items_out: list[CartItemRead] = []
    subtotal_cents = 0
    item_count = 0

    for item in cart.items:
        product = item.product
        line_total = product.price_cents * item.quantity
        subtotal_cents += line_total
        item_count += item.quantity
        items_out.append(
            CartItemRead(
                id=item.id,
                product_id=product.id,
                product_title=product.title,
                product_sku=product.sku,
                thumbnail_url=product.thumbnail_url,
                unit_price_cents=product.price_cents,
                available_stock=product.stock,
                quantity=item.quantity,
                line_total_cents=line_total,
            )
        )

    if subtotal_cents == 0 or subtotal_cents >= settings.free_shipping_threshold_cents or customer.tier in {"plus", "vip"}:
        estimated_shipping_cents = 0
    else:
        estimated_shipping_cents = settings.standard_shipping_cents

    return CartRead(
        id=cart.id,
        customer_id=cart.customer_id,
        items=items_out,
        item_count=item_count,
        subtotal_cents=subtotal_cents,
        estimated_shipping_cents=estimated_shipping_cents,
        free_shipping_threshold_cents=settings.free_shipping_threshold_cents,
        updated_at=cart.updated_at,
    )


@router.get("/{customer_id}", response_model=CartRead)
def get_cart(customer_id: int, db: Session = Depends(get_db)) -> CartRead:
    cart = _get_or_create_cart(db, customer_id)
    customer = db.get(Customer, customer_id)
    assert customer is not None
    return _serialize_cart(cart, customer)


@router.post("/{customer_id}/items", response_model=CartRead)
def add_cart_item(
    customer_id: int,
    payload: CartItemAdd,
    db: Session = Depends(get_db),
) -> CartRead:
    cart = _get_or_create_cart(db, customer_id)
    product = db.get(Product, payload.product_id)
    if not product or not product.is_active:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Product not found")
    if product.stock <= 0:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Product is out of stock")

    existing = next((item for item in cart.items if item.product_id == product.id), None)
    desired_qty = payload.quantity + (existing.quantity if existing else 0)
    if desired_qty > product.stock:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Only {product.stock} units available for '{product.title}'",
        )

    if existing:
        existing.quantity = desired_qty
    else:
        db.add(CartItem(cart_id=cart.id, product_id=product.id, quantity=payload.quantity))

    cart.updated_at = datetime.now(timezone.utc)
    db.commit()

    refreshed = _get_or_create_cart(db, customer_id)
    customer = db.get(Customer, customer_id)
    assert customer is not None
    return _serialize_cart(refreshed, customer)


@router.patch("/{customer_id}/items/{item_id}", response_model=CartRead)
def update_cart_item(
    customer_id: int,
    item_id: int,
    payload: CartItemUpdate,
    db: Session = Depends(get_db),
) -> CartRead:
    cart = _get_or_create_cart(db, customer_id)
    item = next((ci for ci in cart.items if ci.id == item_id), None)
    if not item:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Cart item not found")

    if payload.quantity == 0:
        db.delete(item)
    else:
        if payload.quantity > item.product.stock:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Only {item.product.stock} units available for '{item.product.title}'",
            )
        item.quantity = payload.quantity

    cart.updated_at = datetime.now(timezone.utc)
    db.commit()

    refreshed = _get_or_create_cart(db, customer_id)
    customer = db.get(Customer, customer_id)
    assert customer is not None
    return _serialize_cart(refreshed, customer)


@router.delete("/{customer_id}/items/{item_id}", response_model=CartRead)
def delete_cart_item(
    customer_id: int,
    item_id: int,
    db: Session = Depends(get_db),
) -> CartRead:
    cart = _get_or_create_cart(db, customer_id)
    item = next((ci for ci in cart.items if ci.id == item_id), None)
    if not item:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Cart item not found")

    db.delete(item)
    cart.updated_at = datetime.now(timezone.utc)
    db.commit()

    refreshed = _get_or_create_cart(db, customer_id)
    customer = db.get(Customer, customer_id)
    assert customer is not None
    return _serialize_cart(refreshed, customer)


@router.delete("/{customer_id}", response_model=CartRead)
def clear_cart(customer_id: int, db: Session = Depends(get_db)) -> CartRead:
    cart = _get_or_create_cart(db, customer_id)
    for item in list(cart.items):
        db.delete(item)
    cart.updated_at = datetime.now(timezone.utc)
    db.commit()

    refreshed = _get_or_create_cart(db, customer_id)
    customer = db.get(Customer, customer_id)
    assert customer is not None
    return _serialize_cart(refreshed, customer)
