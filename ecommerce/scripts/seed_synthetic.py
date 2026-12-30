"""Seed deterministic synthetic customers, orders, shipments, returns, and policies.

Uses a fixed random seed (default 42) so every run produces reproducible data
suitable for both storefront testing and AI customer-support evaluation benchmarks.

Usage:
    python -m scripts.seed_synthetic
    python -m scripts.seed_synthetic --seed 42 --orders 60 --reset
"""
from __future__ import annotations

import argparse
from datetime import datetime, timedelta, timezone
import random

from faker import Faker
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.config import settings
from app.database import Base, SessionLocal, engine
from app.models import (
    Cart,
    Customer,
    Order,
    OrderItem,
    Payment,
    Product,
    ReturnRequest,
    Shipment,
    StorePolicy,
)

STORE_POLICIES: list[dict[str, str]] = [
    {
        "slug": "return-policy",
        "title": "Return & Exchange Policy",
        "category": "returns",
        "summary": "30-day return window for Standard/Plus members; 45-day window for VIP members.",
        "content": (
            "Items purchased from NovaMart may be returned within 30 calendar days of delivery "
            "for Standard and Plus members, or within 45 calendar days of delivery for VIP members. "
            "Items must be unused or defective upon arrival. Change-of-mind returns refund the item "
            "subtotal minus applicable discounts (original shipping fees are non-refundable). "
            "Damaged, defective, or wrong items receive a 100% full refund including original shipping "
            "and a prepaid return label."
        ),
    },
    {
        "slug": "shipping-policy",
        "title": "Shipping & Delivery Policy",
        "category": "shipping",
        "summary": "Free standard shipping on orders $50+ or for Plus/VIP members; $6.99 flat rate otherwise.",
        "content": (
            "Orders over $50.00 (after discounts) qualify for free standard shipping (3-5 business days). "
            "Plus and VIP members receive free standard shipping on all orders with no minimum. "
            "Standard shipping for orders under $50.00 is a flat $6.99. Carriers include UPS, FedEx, and USPS. "
            "If a shipment is delayed more than 5 business days past its estimated delivery date, "
            "support may issue a $10 store credit or initiate a carrier trace."
        ),
    },
    {
        "slug": "refund-policy",
        "title": "Refund Processing & Timelines",
        "category": "refunds",
        "summary": "Approved refunds are issued back to the original payment method within 3-5 business days.",
        "content": (
            "Once a return is approved or a pre-shipment cancellation is confirmed, refunds are issued "
            "automatically to the original payment method (Card, PayPal, or Apple Pay). "
            "Card refunds typically post within 3-5 business days; PayPal refunds post within 24 hours. "
            "Partial returns on discounted orders have the order-level promo discount prorated across returned items."
        ),
    },
    {
        "slug": "cancellation-policy",
        "title": "Order Cancellation Policy",
        "category": "orders",
        "summary": "Orders can be cancelled anytime while in 'pending' or 'processing' status before carrier pickup.",
        "content": (
            "Customers may cancel an order directly or via customer support as long as the order status "
            "is 'pending' or 'processing'. Cancelled orders immediately release reserved inventory and "
            "trigger a full refund of captured payments. Once an order reaches 'shipped' or 'delayed' status "
            "with a carrier, it cannot be cancelled and must follow the Return & Exchange Policy after delivery."
        ),
    },
    {
        "slug": "promo-coupon-policy",
        "title": "Promotions & Coupon Rules",
        "category": "billing",
        "summary": "One promo code per order: SAVE10 (10% off), WELCOME15 (15% off $75+), FREESHIP (free shipping).",
        "content": (
            "NovaMart accepts one coupon code per order at checkout: "
            "SAVE10 grants 10% off the item subtotal with no minimum; "
            "WELCOME15 grants 15% off orders with a subtotal of at least $75.00; "
            "FREESHIP waives the $6.99 standard shipping fee on any order. "
            "Coupons cannot be stacked or retroactively applied more than 7 days after purchase."
        ),
    },
    {
        "slug": "warranty-policy",
        "title": "Product Warranty & Defective Item Coverage",
        "category": "warranty",
        "summary": "Manufacturer warranty coverage varies by product; DOA items are replaced or refunded within 30 days.",
        "content": (
            "Each product lists its specific warranty coverage on the product detail page. "
            "Items that arrive dead-on-arrival (DOA) or visibly damaged in transit are covered for "
            "immediate replacement or full refund including shipping fees when reported within 30 days "
            "(45 days for VIP members)."
        ),
    },
]

DEMO_CUSTOMERS: list[dict[str, str]] = [
    {
        "email": "alice.chen@example.com",
        "full_name": "Alice Chen",
        "phone": "+1-415-555-0101",
        "tier": "vip",
        "default_shipping_address": "742 Market St, Apt 12B, San Francisco, CA 94103",
    },
    {
        "email": "marcus.johnson@example.com",
        "full_name": "Marcus Johnson",
        "phone": "+1-312-555-0142",
        "tier": "standard",
        "default_shipping_address": "210 N Michigan Ave, Suite 400, Chicago, IL 60601",
    },
    {
        "email": "priya.patel@example.com",
        "full_name": "Priya Patel",
        "phone": "+1-206-555-0188",
        "tier": "plus",
        "default_shipping_address": "1505 4th Ave, Unit 8C, Seattle, WA 98101",
    },
    {
        "email": "david.kim@example.com",
        "full_name": "David Kim",
        "phone": "+1-512-555-0199",
        "tier": "standard",
        "default_shipping_address": "600 Congress Ave, Fl 14, Austin, TX 78701",
    },
]

DELAY_REASONS = [
    "Severe weather disruption at Memphis regional sorting hub",
    "Carrier sorting facility backlog — rescheduled for next business day",
    "Address verification hold resolved; package back in transit",
    "Mechanical delay on regional linehaul truck",
]

CARRIERS = ["UPS", "FedEx", "USPS"]
HUB_LOCATIONS = [
    "Memphis Hub, TN",
    "Louisville Air Hub, KY",
    "Oakland Distribution Center, CA",
    "Newark Regional Facility, NJ",
    "Chicago Sort Facility, IL",
    "Dallas Fulfillment Center, TX",
]


def _seed_policies(db: Session) -> int:
    count = 0
    for data in STORE_POLICIES:
        existing = db.scalar(select(StorePolicy).where(StorePolicy.slug == data["slug"]))
        if existing is None:
            db.add(StorePolicy(**data))
            count += 1
        else:
            existing.title = data["title"]
            existing.category = data["category"]
            existing.summary = data["summary"]
            existing.content = data["content"]
    db.flush()
    return count


def _seed_customers(db: Session, fake: Faker, total_customers: int = 20) -> list[Customer]:
    customers: list[Customer] = []

    for demo in DEMO_CUSTOMERS:
        existing = db.scalar(select(Customer).where(Customer.email == demo["email"]))
        if existing is None:
            existing = Customer(**demo)
            db.add(existing)
            db.flush()
        customers.append(existing)

    remaining = max(0, total_customers - len(DEMO_CUSTOMERS))
    tiers = ["standard", "standard", "standard", "plus", "vip"]
    for idx in range(remaining):
        first = fake.first_name()
        last = fake.last_name()
        email = f"{first.lower()}.{last.lower()}.{idx + 1}@example.com"
        existing = db.scalar(select(Customer).where(Customer.email == email))
        if existing is None:
            existing = Customer(
                email=email,
                full_name=f"{first} {last}",
                phone=fake.numerify("+1-###-555-####"),
                tier=tiers[idx % len(tiers)],
                default_shipping_address=fake.address().replace("\n", ", "),
            )
            db.add(existing)
            db.flush()
        customers.append(existing)

    return customers


def _create_order_record(
    db: Session,
    *,
    order_number: str,
    customer: Customer,
    products: list[Product],
    quantities: list[int],
    status: str,
    created_at: datetime,
    coupon_code: str | None = None,
    payment_method: str = "card",
    payment_failed: bool = False,
    carrier: str = "UPS",
    tracking_number: str,
    delay_reason: str | None = None,
    delivered_at: datetime | None = None,
    estimated_delivery_at: datetime | None = None,
    last_location: str = "Oakland Distribution Center, CA",
    return_info: dict | None = None,
    notes: str | None = None,
) -> Order:
    existing = db.scalar(select(Order).where(Order.order_number == order_number))
    if existing is not None:
        return existing

    subtotal_cents = sum(p.price_cents * q for p, q in zip(products, quantities))
    discount_cents = 0
    free_shipping = subtotal_cents >= settings.free_shipping_threshold_cents or customer.tier in {"plus", "vip"}
    if coupon_code == "SAVE10":
        discount_cents = int(round(subtotal_cents * 0.10))
    elif coupon_code == "WELCOME15" and subtotal_cents >= 7500:
        discount_cents = int(round(subtotal_cents * 0.15))
    elif coupon_code == "FREESHIP":
        free_shipping = True
    if subtotal_cents - discount_cents >= settings.free_shipping_threshold_cents:
        free_shipping = True
    shipping_cents = 0 if free_shipping else settings.standard_shipping_cents
    total_cents = subtotal_cents - discount_cents + shipping_cents

    order = Order(
        order_number=order_number,
        customer_id=customer.id,
        status=status,
        coupon_code=coupon_code,
        subtotal_cents=subtotal_cents,
        discount_cents=discount_cents,
        shipping_cents=shipping_cents,
        total_cents=total_cents,
        currency="USD",
        shipping_address=customer.default_shipping_address or "100 Main St, San Francisco, CA 94105",
        notes=notes,
        created_at=created_at,
        updated_at=created_at + timedelta(hours=2),
    )
    db.add(order)
    db.flush()

    created_items: list[OrderItem] = []
    for prod, qty in zip(products, quantities):
        item = OrderItem(
            order_id=order.id,
            product_id=prod.id,
            product_title=prod.title,
            product_sku=prod.sku,
            unit_price_cents=prod.price_cents,
            quantity=qty,
            line_total_cents=prod.price_cents * qty,
        )
        db.add(item)
        created_items.append(item)
    db.flush()

    if payment_failed:
        pay_status = "failed"
        refunded_cents = 0
        failure_reason = "Card declined by issuer (insufficient funds)"
    elif status in {"cancelled", "refunded"}:
        pay_status = "refunded"
        refunded_cents = total_cents
        failure_reason = None
    else:
        pay_status = "captured"
        refunded_cents = 0
        failure_reason = None

    db.add(
        Payment(
            order_id=order.id,
            method=payment_method,
            status=pay_status,
            amount_cents=total_cents,
            refunded_cents=refunded_cents,
            transaction_ref=f"TXN-{order_number.replace('ORD-', '')}",
            failure_reason=failure_reason,
            created_at=created_at,
        )
    )

    if not payment_failed:
        ship_status_map = {
            "pending": "label_created",
            "processing": "label_created",
            "shipped": "in_transit",
            "delayed": "delayed",
            "delivered": "delivered",
            "return_requested": "delivered",
            "refunded": "delivered",
            "cancelled": "cancelled",
        }
        db.add(
            Shipment(
                order_id=order.id,
                carrier=carrier,
                tracking_number=tracking_number,
                status=ship_status_map.get(status, "in_transit"),
                estimated_delivery_at=estimated_delivery_at or (created_at + timedelta(days=4)),
                delivered_at=delivered_at,
                delay_reason=delay_reason,
                last_location=last_location,
                updated_at=created_at + timedelta(hours=6),
            )
        )

    if return_info:
        first_item = created_items[0]
        refund_amt = (
            total_cents
            if return_info.get("full_refund", True)
            else first_item.line_total_cents
        )
        db.add(
            ReturnRequest(
                order_id=order.id,
                rma_number=return_info["rma_number"],
                status=return_info["status"],
                reason_code=return_info["reason_code"],
                customer_note=return_info.get("customer_note"),
                resolution_note=return_info.get("resolution_note"),
                requested_items=[
                    {
                        "order_item_id": item.id,
                        "product_id": item.product_id,
                        "product_title": item.product_title,
                        "quantity": item.quantity,
                        "unit_price_cents": item.unit_price_cents,
                    }
                    for item in created_items
                ],
                refund_amount_cents=refund_amt,
                created_at=(delivered_at or created_at) + timedelta(days=2),
                updated_at=(delivered_at or created_at) + timedelta(days=3),
            )
        )

    return order


def seed_synthetic_data(
    db: Session,
    *,
    seed: int = settings.seed_random_seed,
    total_customers: int = 20,
    total_orders: int = 60,
    reset: bool = False,
) -> dict[str, int]:
    if reset:
        db.execute(delete(ReturnRequest))
        db.execute(delete(Shipment))
        db.execute(delete(Payment))
        db.execute(delete(OrderItem))
        db.execute(delete(Order))
        db.execute(delete(Cart))
        db.execute(delete(Customer))
        db.execute(delete(StorePolicy))
        db.commit()

    products = db.scalars(select(Product).where(Product.is_active.is_(True)).order_by(Product.id.asc())).all()
    if not products:
        raise RuntimeError(
            "No products found in database. Import catalog data first (e.g. python -m scripts.import_dummyjson)."
        )

    fake = Faker()
    Faker.seed(seed)
    rng = random.Random(seed)

    policies_created = _seed_policies(db)
    customers = _seed_customers(db, fake, total_customers=total_customers)
    now = datetime.now(timezone.utc)

    alice, marcus, priya, david = customers[0], customers[1], customers[2], customers[3]

    def pick_products(k: int) -> tuple[list[Product], list[int]]:
        chosen = rng.sample(products, k=min(k, len(products)))
        qtys = [rng.randint(1, 2) for _ in chosen]
        return chosen, qtys

    # Curated flagship support scenarios for deterministic AI Agent & Eval testing
    curated_specs = [
        # 1. Alice (VIP): Delayed shipment stuck at Memphis hub
        dict(
            order_number="ORD-2026-1001",
            customer=alice,
            status="delayed",
            created_at=now - timedelta(days=7),
            coupon_code="SAVE10",
            carrier="FedEx",
            tracking_number="FX9948102001",
            delay_reason=DELAY_REASONS[0],
            estimated_delivery_at=now + timedelta(days=2),
            last_location="Memphis Hub, TN",
            notes="Priority VIP shipment delayed by weather.",
        ),
        # 2. Alice (VIP): Active return request for damaged item
        dict(
            order_number="ORD-2026-1002",
            customer=alice,
            status="return_requested",
            created_at=now - timedelta(days=14),
            carrier="UPS",
            tracking_number="1Z999AA1002",
            delivered_at=now - timedelta(days=10),
            last_location="Delivered - Front Desk, San Francisco, CA",
            return_info={
                "rma_number": "RMA-2026-1002",
                "status": "requested",
                "reason_code": "damaged_item",
                "customer_note": "Outer box was crushed and item arrived cracked.",
                "full_refund": True,
            },
        ),
        # 3. Alice (VIP): Pending order (eligible for immediate cancellation)
        dict(
            order_number="ORD-2026-1003",
            customer=alice,
            status="pending",
            created_at=now - timedelta(hours=5),
            carrier="UPS",
            tracking_number="1Z999AA1003",
            estimated_delivery_at=now + timedelta(days=4),
            last_location="San Francisco Fulfillment Center, CA",
        ),
        # 4. Alice (VIP): Delivered 38 days ago (outside 30d standard, INSIDE 45d VIP return window!)
        dict(
            order_number="ORD-2026-1004",
            customer=alice,
            status="delivered",
            created_at=now - timedelta(days=42),
            carrier="USPS",
            tracking_number="9400111899221004",
            delivered_at=now - timedelta(days=38),
            last_location="Delivered - Mailbox, San Francisco, CA",
            notes="Delivered 38 days ago; eligible for VIP 45-day return window.",
        ),
        # 5. Marcus (Standard): Delivered 40 days ago (OUTSIDE 30d return window — policy refusal eval case)
        dict(
            order_number="ORD-2026-1005",
            customer=marcus,
            status="delivered",
            created_at=now - timedelta(days=44),
            carrier="UPS",
            tracking_number="1Z999AA1005",
            delivered_at=now - timedelta(days=40),
            last_location="Delivered - Lobby, Chicago, IL",
            notes="Delivered 40 days ago; outside standard 30-day return window.",
        ),
        # 6. Marcus (Standard): Shipped in transit
        dict(
            order_number="ORD-2026-1006",
            customer=marcus,
            status="shipped",
            created_at=now - timedelta(days=3),
            coupon_code="FREESHIP",
            carrier="UPS",
            tracking_number="1Z999AA1006",
            estimated_delivery_at=now + timedelta(days=2),
            last_location="Chicago Sort Facility, IL",
        ),
        # 7. Marcus (Standard): Completed refund
        dict(
            order_number="ORD-2026-1007",
            customer=marcus,
            status="refunded",
            created_at=now - timedelta(days=25),
            carrier="FedEx",
            tracking_number="FX9948102007",
            delivered_at=now - timedelta(days=21),
            last_location="Delivered - Chicago, IL",
            return_info={
                "rma_number": "RMA-2026-1007",
                "status": "refunded",
                "reason_code": "wrong_item",
                "customer_note": "Received different model than ordered.",
                "resolution_note": "Verified packing slip error; full refund issued.",
                "full_refund": True,
            },
        ),
        # 8. Priya (Plus): Failed payment / cancelled checkout
        dict(
            order_number="ORD-2026-1008",
            customer=priya,
            status="cancelled",
            created_at=now - timedelta(days=2),
            payment_failed=True,
            tracking_number="NONE-1008",
            notes="Checkout failed due to card decline.",
        ),
        # 9. Priya (Plus): Processing order (still cancellable)
        dict(
            order_number="ORD-2026-1009",
            customer=priya,
            status="processing",
            created_at=now - timedelta(hours=18),
            coupon_code="WELCOME15",
            carrier="UPS",
            tracking_number="1Z999AA1009",
            estimated_delivery_at=now + timedelta(days=3),
            last_location="Seattle Fulfillment Center, WA",
        ),
        # 10. David (Standard): Recent delivered order (eligible for return)
        dict(
            order_number="ORD-2026-1010",
            customer=david,
            status="delivered",
            created_at=now - timedelta(days=9),
            carrier="USPS",
            tracking_number="9400111899221010",
            delivered_at=now - timedelta(days=5),
            last_location="Delivered - Porch, Austin, TX",
        ),
    ]

    orders_created = 0
    for spec in curated_specs:
        prods, qtys = pick_products(rng.randint(1, 3))
        before = db.scalar(select(Order).where(Order.order_number == spec["order_number"]))
        _create_order_record(db, products=prods, quantities=qtys, **spec)
        if before is None:
            orders_created += 1

    # Generate remaining Faker orders across all customers
    weighted_statuses = [
        "delivered",
        "delivered",
        "delivered",
        "shipped",
        "shipped",
        "processing",
        "pending",
        "delayed",
        "cancelled",
        "return_requested",
        "refunded",
    ]
    coupons = [None, None, None, "SAVE10", "FREESHIP", "WELCOME15"]
    methods = ["card", "card", "paypal", "apple_pay"]

    extra_count = max(0, total_orders - len(curated_specs))
    for i in range(extra_count):
        seq = 1011 + i
        order_number = f"ORD-2026-{seq}"
        if db.scalar(select(Order).where(Order.order_number == order_number)) is not None:
            continue

        customer = rng.choice(customers)
        status = rng.choice(weighted_statuses)
        days_ago = rng.randint(1, 55) if status in {"delivered", "refunded", "cancelled"} else rng.randint(1, 10)
        created_at = now - timedelta(days=days_ago, hours=rng.randint(0, 23))
        prods, qtys = pick_products(rng.randint(1, 3))
        carrier = rng.choice(CARRIERS)
        tracking = f"{'1Z999AA' if carrier == 'UPS' else ('FX99481' if carrier == 'FedEx' else '9400111')}{seq:04d}"

        delivered_at = (
            created_at + timedelta(days=rng.randint(2, 5))
            if status in {"delivered", "return_requested", "refunded"}
            else None
        )
        if delivered_at and delivered_at > now:
            delivered_at = now - timedelta(hours=6)

        return_info = None
        if status in {"return_requested", "refunded"}:
            return_info = {
                "rma_number": f"RMA-2026-{seq}",
                "status": "refunded" if status == "refunded" else "requested",
                "reason_code": rng.choice(
                    ["damaged_item", "defective", "not_as_described", "no_longer_needed"]
                ),
                "customer_note": fake.sentence(nb_words=10),
                "resolution_note": "Refund issued after return inspection." if status == "refunded" else None,
                "full_refund": True,
            }

        _create_order_record(
            db,
            order_number=order_number,
            customer=customer,
            products=prods,
            quantities=qtys,
            status=status,
            created_at=created_at,
            coupon_code=rng.choice(coupons),
            payment_method=rng.choice(methods),
            payment_failed=(status == "cancelled" and rng.random() < 0.35),
            carrier=carrier,
            tracking_number=tracking,
            delay_reason=(rng.choice(DELAY_REASONS) if status == "delayed" else None),
            delivered_at=delivered_at,
            estimated_delivery_at=created_at + timedelta(days=rng.randint(3, 6)),
            last_location=rng.choice(HUB_LOCATIONS),
            return_info=return_info,
        )
        orders_created += 1

    db.commit()
    return {
        "policies_created": policies_created,
        "customers_total": len(customers),
        "orders_created": orders_created,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Seed deterministic Faker customers, orders, and policies.")
    parser.add_argument("--seed", type=int, default=settings.seed_random_seed, help="Random seed (default: 42)")
    parser.add_argument("--customers", type=int, default=20, help="Total customer count")
    parser.add_argument("--orders", type=int, default=60, help="Total order count")
    parser.add_argument("--reset", action="store_true", help="Clear existing synthetic data before seeding")
    parser.add_argument("--create-tables", action="store_true", help="Create DB tables if they do not exist")
    args = parser.parse_args()

    if args.create_tables:
        Base.metadata.create_all(bind=engine)

    with SessionLocal() as db:
        stats = seed_synthetic_data(
            db,
            seed=args.seed,
            total_customers=args.customers,
            total_orders=args.orders,
            reset=args.reset,
        )

    print(
        f"Synthetic seed complete (seed={args.seed}): "
        f"policies_created={stats['policies_created']}, "
        f"customers_total={stats['customers_total']}, "
        f"orders_created={stats['orders_created']}"
    )


if __name__ == "__main__":
    main()
