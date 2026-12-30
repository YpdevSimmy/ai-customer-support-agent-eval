"""Pytest fixtures supporting PostgreSQL (via TEST_DATABASE_URL) or in-memory SQLite."""
from __future__ import annotations

import os
from collections.abc import Generator

from fastapi.testclient import TestClient
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.database import Base, get_db
from app.main import create_app
from app.models import Customer, Product

SAMPLE_DUMMYJSON_PAYLOAD = {
    "total": 3,
    "products": [
        {
            "id": 101,
            "title": "Wireless Mechanical Keyboard",
            "description": "Compact 75% hot-swappable Bluetooth and USB-C mechanical keyboard.",
            "category": "electronics",
            "price": 89.99,
            "discountPercentage": 10.0,
            "rating": 4.6,
            "stock": 15,
            "tags": ["keyboard", "wireless", "bluetooth"],
            "brand": "KeyCraft",
            "sku": "KC-KB-75",
            "weight": 820,
            "warrantyInformation": "1 year manufacturer warranty",
            "shippingInformation": "Ships in 1-2 business days",
            "returnPolicy": "30 days return policy",
            "thumbnail": "https://cdn.dummyjson.com/products/images/sample/thumb1.png",
            "images": ["https://cdn.dummyjson.com/products/images/sample/1.png"],
            "reviews": [
                {
                    "rating": 5,
                    "comment": "Crisp switches and rock-solid Bluetooth connection.",
                    "date": "2026-01-10T10:00:00.000Z",
                    "reviewerName": "Taylor Reed",
                    "reviewerEmail": "taylor@example.com",
                },
                {
                    "rating": 4,
                    "comment": "Great battery life, slightly loud spacebar.",
                    "date": "2026-01-12T12:30:00.000Z",
                    "reviewerName": "Jordan Lee",
                    "reviewerEmail": "jordan@example.com",
                },
            ],
        },
        {
            "id": 102,
            "title": "Ergonomic USB-C Mouse",
            "description": "Silent click wireless mouse with adjustable DPI.",
            "category": "electronics",
            "price": 29.50,
            "discountPercentage": 5.0,
            "rating": 4.3,
            "stock": 25,
            "tags": ["mouse", "ergonomic"],
            "brand": "KeyCraft",
            "sku": "KC-MS-01",
            "thumbnail": "https://cdn.dummyjson.com/products/images/sample/thumb2.png",
            "images": ["https://cdn.dummyjson.com/products/images/sample/2.png"],
            "reviews": [],
        },
        {
            "id": 103,
            "title": "Ceramic Pour-Over Coffee Maker",
            "description": "Hand-glazed dripper and carafe for clean pour-over brewing.",
            "category": "kitchen-accessories",
            "price": 42.00,
            "discountPercentage": 0.0,
            "rating": 4.8,
            "stock": 3,
            "tags": ["coffee", "kitchen"],
            "brand": "BrewHaus",
            "sku": "BH-PO-03",
            "thumbnail": "https://cdn.dummyjson.com/products/images/sample/thumb3.png",
            "images": ["https://cdn.dummyjson.com/products/images/sample/3.png"],
            "reviews": [],
        },
    ],
}


@pytest.fixture()
def db_session() -> Generator[Session, None, None]:
    test_url = os.getenv("TEST_DATABASE_URL", "sqlite+pysqlite:///:memory:")
    if test_url.startswith("sqlite"):
        engine = create_engine(
            test_url,
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )
    else:
        engine = create_engine(test_url, pool_pre_ping=True)

    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)
    TestingSessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)

    session = TestingSessionLocal()
    try:
        yield session
    finally:
        session.close()
        Base.metadata.drop_all(bind=engine)
        engine.dispose()


@pytest.fixture()
def client(db_session: Session) -> Generator[TestClient, None, None]:
    app = create_app()

    def _override_get_db() -> Generator[Session, None, None]:
        yield db_session

    app.dependency_overrides[get_db] = _override_get_db
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()


@pytest.fixture()
def seeded_catalog(db_session: Session) -> list[Product]:
    from scripts.import_dummyjson import import_products_from_payload

    import_products_from_payload(db_session, SAMPLE_DUMMYJSON_PAYLOAD)
    return db_session.query(Product).order_by(Product.id.asc()).all()


@pytest.fixture()
def demo_customer(db_session: Session) -> Customer:
    customer = Customer(
        email="shopper@example.com",
        full_name="Sam Shopper",
        phone="+1-415-555-0111",
        tier="standard",
        default_shipping_address="123 Market St, San Francisco, CA 94105",
    )
    db_session.add(customer)
    db_session.commit()
    db_session.refresh(customer)
    return customer
