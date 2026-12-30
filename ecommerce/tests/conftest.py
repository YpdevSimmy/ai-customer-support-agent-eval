"""Pytest fixtures with strict test-DB safety checks and per-test transaction rollback isolation."""
from __future__ import annotations

from collections.abc import Generator
import os

from fastapi.testclient import TestClient
import pytest
from sqlalchemy import create_engine, event
from sqlalchemy.engine import Engine
from sqlalchemy.engine.url import make_url
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.database import Base, get_db
from app.main import create_app
from app.models import Customer, Product

ALLOWED_TEST_HOSTS = frozenset({None, "", "localhost", "127.0.0.1", "::1", "postgres"})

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


def validate_test_database_url(database_url: str) -> None:
    """Refuse to run destructive test setup unless URL clearly points to a dedicated test DB."""
    url = make_url(database_url)
    backend = url.get_backend_name()

    if backend == "sqlite":
        db_path = url.database or ""
        if db_path in {"", ":memory:"} or "test" in db_path.lower():
            return
        raise RuntimeError(
            f"Refusing to run tests against non-test SQLite database '{db_path}'. "
            "Use ':memory:' or a path containing 'test'."
        )

    db_name = (url.database or "").strip()
    db_name_lower = db_name.lower()
    is_dedicated_test_name = (
        db_name_lower == "test"
        or db_name_lower.startswith("test_")
        or db_name_lower.endswith("_test")
        or db_name_lower.endswith("-test")
    )
    if not is_dedicated_test_name:
        raise RuntimeError(
            f"Refusing to run tests against database '{db_name}'. "
            "TEST_DATABASE_URL must target a dedicated test database whose name starts with 'test_' "
            "or ends with '_test' (for example, 'ecommerce_test')."
        )

    allow_remote = os.getenv("ALLOW_REMOTE_TEST_DB", "").lower() in {"1", "true", "yes"}
    if not allow_remote and url.host not in ALLOWED_TEST_HOSTS:
        raise RuntimeError(
            f"Refusing to run tests against remote host '{url.host}'. "
            "Use a local/CI test database or set ALLOW_REMOTE_TEST_DB=1 explicitly."
        )


def _enable_sqlite_savepoints(engine: Engine) -> None:
    """Enable proper SAVEPOINT behavior on pysqlite so outer transaction rollback isolates tests."""

    @event.listens_for(engine, "connect")
    def _do_connect(dbapi_connection, _connection_record) -> None:
        dbapi_connection.isolation_level = None

    @event.listens_for(engine, "begin")
    def _do_begin(conn) -> None:
        conn.exec_driver_sql("BEGIN")


@pytest.fixture(scope="session")
def test_engine() -> Generator[Engine, None, None]:
    test_url = os.getenv("TEST_DATABASE_URL", "sqlite+pysqlite:///:memory:")
    validate_test_database_url(test_url)

    if test_url.startswith("sqlite"):
        engine = create_engine(
            test_url,
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )
        _enable_sqlite_savepoints(engine)
    else:
        engine = create_engine(test_url, pool_pre_ping=True)

    # Safe: validate_test_database_url guarantees this is a dedicated test DB
    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)
    try:
        yield engine
    finally:
        Base.metadata.drop_all(bind=engine)
        engine.dispose()


@pytest.fixture()
def db_session(test_engine: Engine) -> Generator[Session, None, None]:
    """Run every test inside an outer transaction using SAVEPOINTs and roll back on teardown."""
    connection = test_engine.connect()
    outer_tx = connection.begin()
    session = Session(
        bind=connection,
        autoflush=False,
        autocommit=False,
        expire_on_commit=False,
        join_transaction_mode="create_savepoint",
    )
    try:
        yield session
    finally:
        session.close()
        outer_tx.rollback()
        connection.close()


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
