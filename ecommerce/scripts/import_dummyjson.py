"""Import products and sample reviews from DummyJSON into PostgreSQL.

Usage:
    python -m scripts.import_dummyjson
    python -m scripts.import_dummyjson --save-raw data/dummyjson_products.json
    python -m scripts.import_dummyjson --file data/dummyjson_products.json
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
from typing import Any

import httpx
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.config import settings
from app.database import Base, SessionLocal, engine
from app.models import Product, ProductReview


def _parse_iso_datetime(value: str | None) -> datetime:
    if not value:
        return datetime.now(timezone.utc)
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except ValueError:
        return datetime.now(timezone.utc)


def fetch_dummyjson_payload(url: str = settings.dummyjson_url, timeout: float = 30.0) -> dict[str, Any]:
    with httpx.Client(timeout=timeout, follow_redirects=True) as client:
        response = client.get(url)
        response.raise_for_status()
        payload = response.json()
    if "products" not in payload or not isinstance(payload["products"], list):
        raise ValueError("Unexpected DummyJSON response format: missing 'products' list")
    return payload


def import_products_from_payload(db: Session, payload: dict[str, Any]) -> dict[str, int]:
    """Upsert DummyJSON products and their reviews into the database."""
    raw_products: list[dict[str, Any]] = payload.get("products", [])
    reported_total = int(payload.get("total", len(raw_products)))

    created = 0
    updated = 0
    reviews_imported = 0

    for raw in raw_products:
        ext_id = str(raw["id"])
        sku = (raw.get("sku") or f"DJ-{int(raw['id']):04d}").strip()
        price_cents = int(round(float(raw.get("price", 0.0)) * 100))
        discount_pct = float(raw.get("discountPercentage", 0.0) or 0.0)
        stock = max(0, int(raw.get("stock", 0) or 0))
        rating = round(float(raw.get("rating", 0.0) or 0.0), 2)
        raw_reviews: list[dict[str, Any]] = raw.get("reviews") or []

        specs = {
            "weight": raw.get("weight"),
            "dimensions": raw.get("dimensions"),
            "minimum_order_quantity": raw.get("minimumOrderQuantity"),
            "availability_status": raw.get("availabilityStatus"),
            "barcode": (raw.get("meta") or {}).get("barcode"),
        }
        specs = {k: v for k, v in specs.items() if v is not None}

        existing = db.scalar(
            select(Product).where(
                Product.source == "dummyjson",
                Product.source_product_id == ext_id,
            )
        )

        # Ensure SKU uniqueness if another product already owns this SKU
        sku_owner = db.scalar(select(Product).where(Product.sku == sku))
        if sku_owner is not None and (existing is None or sku_owner.id != existing.id):
            sku = f"{sku}-{ext_id}"

        images = [str(u) for u in (raw.get("images") or []) if u]
        thumbnail = raw.get("thumbnail") or (images[0] if images else None)
        tags = [str(t) for t in (raw.get("tags") or []) if t]

        if existing is None:
            product = Product(
                source="dummyjson",
                source_product_id=ext_id,
                sku=sku,
                title=str(raw.get("title", f"Product {ext_id}")).strip(),
                description=str(raw.get("description", "")).strip(),
                category=str(raw.get("category", "uncategorized")).strip().lower(),
                brand=(str(raw["brand"]).strip() if raw.get("brand") else None),
                price_cents=price_cents,
                discount_percentage=discount_pct,
                stock=stock,
                average_rating=rating,
                review_count=len(raw_reviews),
                thumbnail_url=thumbnail,
                images=images,
                tags=tags,
                specs=specs,
                warranty_information=raw.get("warrantyInformation"),
                shipping_information=raw.get("shippingInformation"),
                return_policy=raw.get("returnPolicy"),
                is_active=True,
            )
            db.add(product)
            db.flush()
            created += 1
        else:
            product = existing
            product.sku = sku
            product.title = str(raw.get("title", product.title)).strip()
            product.description = str(raw.get("description", "")).strip()
            product.category = str(raw.get("category", product.category)).strip().lower()
            product.brand = str(raw["brand"]).strip() if raw.get("brand") else None
            product.price_cents = price_cents
            product.discount_percentage = discount_pct
            product.stock = stock
            product.average_rating = rating
            product.review_count = len(raw_reviews)
            product.thumbnail_url = thumbnail
            product.images = images
            product.tags = tags
            product.specs = specs
            product.warranty_information = raw.get("warrantyInformation")
            product.shipping_information = raw.get("shippingInformation")
            product.return_policy = raw.get("returnPolicy")
            product.updated_at = datetime.now(timezone.utc)
            updated += 1

        # Refresh imported reviews idempotently for this product
        if raw_reviews:
            db.execute(delete(ProductReview).where(ProductReview.product_id == product.id))
            for rev in raw_reviews:
                db.add(
                    ProductReview(
                        product_id=product.id,
                        reviewer_name=str(rev.get("reviewerName", "Verified Shopper")),
                        reviewer_email=rev.get("reviewerEmail"),
                        rating=max(1, min(5, int(rev.get("rating", 5)))),
                        title=None,
                        comment=str(rev.get("comment", "")).strip() or "No comment provided.",
                        verified_purchase=True,
                        helpful_votes=0,
                        created_at=_parse_iso_datetime(rev.get("date")),
                    )
                )
                reviews_imported += 1

    db.commit()
    return {
        "reported_total": reported_total,
        "processed": len(raw_products),
        "created": created,
        "updated": updated,
        "reviews_imported": reviews_imported,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Import products from DummyJSON into the database.")
    parser.add_argument("--url", default=settings.dummyjson_url, help="DummyJSON products endpoint URL")
    parser.add_argument("--file", type=Path, default=None, help="Optional local JSON file instead of HTTP fetch")
    parser.add_argument("--save-raw", type=Path, default=None, help="Optional path to save fetched JSON snapshot")
    parser.add_argument("--create-tables", action="store_true", help="Create DB tables if they do not exist")
    args = parser.parse_args()

    if args.create_tables:
        Base.metadata.create_all(bind=engine)

    if args.file:
        payload = json.loads(args.file.read_text(encoding="utf-8"))
    else:
        payload = fetch_dummyjson_payload(url=args.url)
        if args.save_raw:
            args.save_raw.parent.mkdir(parents=True, exist_ok=True)
            args.save_raw.write_text(json.dumps(payload, indent=2), encoding="utf-8")

    with SessionLocal() as db:
        stats = import_products_from_payload(db, payload)

    print(
        f"DummyJSON import complete: reported_total={stats['reported_total']}, "
        f"processed={stats['processed']}, created={stats['created']}, "
        f"updated={stats['updated']}, reviews={stats['reviews_imported']}"
    )


if __name__ == "__main__":
    main()
