# Heinrich Fashion backend

## Run locally

Create and activate a Python 3.12+ virtual environment, then install the project:

```powershell
python -m pip install -e ".[dev]"
Copy-Item .env.example .env
uvicorn app.main:app --reload
```

Configure `DATABASE_URL` in `.env` for a local PostgreSQL database before using readiness or running migrations. The SQLAlchemy pool is bounded by `DB_POOL_SIZE` and `DB_MAX_OVERFLOW` and checks connections before use.

After migrations, populate the local PostgreSQL database with repeatable sample catalogue, stock, published reviews, banners, and WhatsApp settings:

```powershell
python -m app.dev_seed
```

This command refuses non-development environments, non-local hosts, non-PostgreSQL URLs, and databases other than `heinrich_fashion`. It only adds missing sample rows; it does not delete or overwrite data. Restart FastAPI (or wait for normal reload) and refresh the storefront to see seeded public data. Sample products use the `local-demo-` slug prefix.

The React admin is available locally at `/admin/login` when running Vite in development mode. Run `python -m app.dev_seed --staff` to add local Owner and Manager accounts. The command prompts for passwords and never replaces existing staff records. Owner must enroll an authenticator app at first sign-in. Staff sessions use a separate opaque HttpOnly cookie, CSRF token, and configured same-origin proxy; local HTTP cookie exceptions are restricted to loopback development. Manager grants are limited to catalogue and inventory reads, stock adjustment, and orders read. The admin page labels routes without implemented workflows as unavailable; it does not silently substitute demo data for failed API calls.

## Migrations and checks

```powershell
alembic upgrade head
alembic check
pytest
```

The initial migration is an empty baseline. Revision `20261219_0002` adds the provisional catalogue and SKU stock schema; `20261219_0003` adds carts/checkout; `20261219_0004` adds community/marketing; `20261219_0005` adds finance registers, audit, content/settings, backup status, and export jobs; and `20261220_0007` adds staff accounts and opaque sessions. See `docs/backend/admin-local-verification.md` for the locally exercised flows and remaining admin gaps. Validate generated OpenAPI with the pinned `openapi-spec-validator` development dependency through the test suite.

## Current acceptance scope

The confirmed acceptance plan is not present. Local tests cover catalogue/stock, checkout, community/marketing and operations/finance themes. They are not formal HF-C01–HF-C07, HF-A06, HF-S01–HF-S05, HF-B01, or HF-E03 sign-offs until the plan is supplied. Run bounded report jobs with `.venv\Scripts\python.exe -m app.operations.worker --limit 5` after configuring private export storage.

The SQLite test suite is isolated. To measure same-SKU row-lock contention against a dedicated PostgreSQL test database, set `HF_TEST_POSTGRES_URL` and run `pytest -s -m postgres tests/test_postgres_reservation_contention.py`. PostgreSQL migration and contention results must be reported separately from SQLite checks.
