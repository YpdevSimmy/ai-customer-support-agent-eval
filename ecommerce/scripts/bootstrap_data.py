"""Bootstrap the entire database: schema creation/check, DummyJSON catalog, and Faker synthetic data.

Usage:
    python -m scripts.bootstrap_data
    python -m scripts.bootstrap_data --file data/dummyjson_products.json --reset-synthetic
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from app.config import settings
from app.database import Base, SessionLocal, engine
from scripts.import_dummyjson import fetch_dummyjson_payload, import_products_from_payload
from scripts.seed_synthetic import seed_synthetic_data


def main() -> None:
    parser = argparse.ArgumentParser(description="Bootstrap NovaMart PostgreSQL database.")
    parser.add_argument("--file", type=Path, default=None, help="Optional local DummyJSON JSON file")
    parser.add_argument("--save-raw", type=Path, default=None, help="Optional path to cache DummyJSON JSON")
    parser.add_argument("--seed", type=int, default=settings.seed_random_seed, help="Random seed")
    parser.add_argument("--customers", type=int, default=20)
    parser.add_argument("--orders", type=int, default=60)
    parser.add_argument("--reset-synthetic", action="store_true")
    parser.add_argument("--create-tables", action="store_true", help="Create tables via SQLAlchemy metadata")
    args = parser.parse_args()

    if args.create_tables:
        Base.metadata.create_all(bind=engine)

    if args.file:
        payload = json.loads(args.file.read_text(encoding="utf-8"))
    else:
        payload = fetch_dummyjson_payload()
        if args.save_raw:
            args.save_raw.parent.mkdir(parents=True, exist_ok=True)
            args.save_raw.write_text(json.dumps(payload, indent=2), encoding="utf-8")

    with SessionLocal() as db:
        import_stats = import_products_from_payload(db, payload)
        seed_stats = seed_synthetic_data(
            db,
            seed=args.seed,
            total_customers=args.customers,
            total_orders=args.orders,
            reset=args.reset_synthetic,
        )

    print("Bootstrap complete:")
    print(f"  DummyJSON: {import_stats}")
    print(f"  Synthetic: {seed_stats}")


if __name__ == "__main__":
    main()
