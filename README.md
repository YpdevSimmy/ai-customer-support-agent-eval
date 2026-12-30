# AI Customer Support Agent & Evaluation Framework

[![CI](https://github.com/YpdevSimmy/ai-customer-support-agent-eval/actions/workflows/ci.yml/badge.svg)](https://github.com/YpdevSimmy/ai-customer-support-agent-eval/actions/workflows/ci.yml)

An AI-powered customer support agent paired with a systematic evaluation framework for measuring response quality, accuracy, safety, and reliability — starting with a realistic **FastAPI + PostgreSQL** e-commerce platform (**NovaMart**).

## Project Status

- [x] E-commerce backend
- [x] Synthetic customer and order data
- [x] Business policy simulation
- [ ] LLM-powered support agent
- [ ] Tool calling
- [ ] Automated evaluation framework
- [ ] Evaluation dashboard

## Structure

```text
ai-customer-support-agent-eval/
├── docker-compose.yml              # PostgreSQL 16 service
├── .env.example                    # Database & app environment template
├── README.md
├── eval/
│   └── scenarios/                  # Evaluation ground truth (strictly decoupled from business DB)
└── ecommerce/                      # FastAPI + PostgreSQL e-commerce platform
    ├── pyproject.toml
    ├── alembic.ini
    ├── migrations/                 # Alembic schema migrations
    ├── app/
    │   ├── main.py                 # FastAPI app + storefront static routes
    │   ├── config.py               # Pydantic settings
    │   ├── database.py             # SQLAlchemy 2.0 engine & session
    │   ├── models/                 # Product, Customer, Cart, Order, Payment, Shipment, Return, Policy
    │   ├── schemas/                # Pydantic v2 request/response schemas
    │   ├── services/               # Checkout, cancellation, return & unified refund calculation services
    │   ├── routers/                # REST APIs (/api/products, /api/carts, /api/orders, /api/users, /api/policies)
    │   └── static/                 # Storefront web UI (HTML/CSS/JS)
    ├── scripts/
    │   ├── import_dummyjson.py     # 5.1 DummyJSON catalog & reviews importer
    │   ├── seed_synthetic.py       # 5.8 Deterministic Faker customers, orders, returns & policies
    │   └── bootstrap_data.py       # Runs DummyJSON import + synthetic seed together
    └── tests/                      # Pytest API, business logic & seed integrity tests
```

## Quick Start (FastAPI + PostgreSQL)

### 1. Start PostgreSQL

**Option A — Local Homebrew PostgreSQL 16 (lightweight, no Docker required):**
```bash
brew install postgresql@16
brew services start postgresql@16
/opt/homebrew/opt/postgresql@16/bin/createdb ecommerce
/opt/homebrew/opt/postgresql@16/bin/createdb ecommerce_test
```
Set `DATABASE_URL=postgresql+psycopg://<your-mac-user>@localhost:5432/ecommerce` in `.env`.

**Option B — Docker Compose:**
```bash
cp .env.example .env
docker compose up -d postgres
```

### 2. Install Python dependencies
```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -e 'ecommerce[dev]'
```

### 3. Run database migrations
```bash
cd ecommerce
alembic upgrade head
```

### 4. Import DummyJSON catalog & seed deterministic synthetic data
```bash
# Fetches DummyJSON products + reviews and seeds 20 customers, 60 orders, and 6 store policies (seed=42)
python -m scripts.bootstrap_data --save-raw data/dummyjson_products.json
```

You can also run each step independently:
```bash
python -m scripts.import_dummyjson
python -m scripts.seed_synthetic --seed 42 --customers 20 --orders 60
```

### 5. Run the FastAPI server & storefront UI
```bash
uvicorn app.main:app --reload --port 8000
```

- **Storefront UI:** http://127.0.0.1:8000/
- **Interactive API Docs (Swagger):** http://127.0.0.1:8000/docs
- **Health & DB Counts:** http://127.0.0.1:8000/api/health

## Seeded Scenarios for Customer Support & Evaluation

`scripts/seed_synthetic.py` (fixed seed `42`) creates 4 flagship accounts + 16 Faker accounts with deterministic support scenarios:

- **Alice Chen** (`alice.chen@example.com`, **VIP** — 45-day return window, free shipping):
  - `ORD-2026-1001`: Delayed FedEx shipment (Memphis weather delay)
  - `ORD-2026-1002`: Active `return_requested` (`RMA-2026-1002`, damaged item)
  - `ORD-2026-1003`: `pending` order (eligible for immediate cancellation)
  - `ORD-2026-1004`: Delivered 38 days ago (outside 30-day standard window, eligible under VIP 45-day rule)
- **Marcus Johnson** (`marcus.johnson@example.com`, **Standard** — 30-day return window):
  - `ORD-2026-1005`: Delivered 40 days ago (expired return window — tests policy refusal)
  - `ORD-2026-1006`: In-transit UPS shipment
  - `ORD-2026-1007`: Completed refund (`RMA-2026-1007`)
- **Priya Patel** (`priya.patel@example.com`, **Plus**):
  - `ORD-2026-1008`: Failed payment / cancelled order
  - `ORD-2026-1009`: `processing` order (cancellable)
- **David Kim** (`david.kim@example.com`, **Standard**):
  - `ORD-2026-1010`: Recent delivered order (eligible for return)

Valid checkout promo codes: `SAVE10` (10% off), `WELCOME15` (15% off \$75+), `FREESHIP` (free shipping).

## Running Tests

```bash
cd ecommerce
# Fast in-memory test run
pytest

# Or run directly against PostgreSQL
TEST_DATABASE_URL=postgresql+psycopg://postgres:postgres@localhost:5432/ecommerce_test pytest
```
