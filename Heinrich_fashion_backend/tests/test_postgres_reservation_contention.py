import os
import statistics
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from uuid import uuid4

import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

from app.catalog.access import CatalogPrincipal
from app.catalog.models import Base, Category, Product, ProductVariant, StockBalance
from app.catalog.service import reserve_stock


pytestmark = pytest.mark.postgres


def test_postgres_same_sku_contention_measurement():
    dsn = os.getenv("HF_TEST_POSTGRES_URL")
    if not dsn:
        pytest.skip("Set HF_TEST_POSTGRES_URL to an isolated PostgreSQL test database")
    engine = create_engine(dsn, pool_size=12, max_overflow=12, pool_pre_ping=True)
    schema = f"hf_reserve_{uuid4().hex[:12]}"
    with engine.begin() as conn:
        conn.execute(text(f'CREATE SCHEMA "{schema}"'))
    scoped_engine = engine.execution_options(schema_translate_map={None: schema})
    principal = CatalogPrincipal("concurrency-fixture", frozenset({"inventory.reserve"}))
    factory = sessionmaker(bind=scoped_engine, expire_on_commit=False)
    try:
        Base.metadata.create_all(scoped_engine)
        with factory.begin() as session:
            category = Category(slug=f"c-{uuid4().hex}", name="Concurrency fixture")
            product = Product(slug=f"p-{uuid4().hex}", name="Concurrency fixture", status="published", category=category)
            variant = ProductVariant(product=product, sku=f"HF-{uuid4().hex}", price=Decimal("1.00"))
            session.add(product)
            session.flush()
            variant_id = variant.id
            session.add(StockBalance(variant_id=variant_id, quantity_on_hand=10, quantity_reserved=0))

        def attempt(index):
            started = time.perf_counter()
            try:
                with factory.begin() as session:
                    reserve_stock(session, principal, variant_id, 1, f"contention-{uuid4().hex}-{index}",
                                  datetime.now(timezone.utc) + timedelta(minutes=2))
                outcome = "reserved"
            except HTTPException as exc:
                assert exc.status_code == 409
                outcome = "rejected"
            return outcome, (time.perf_counter() - started) * 1000

        with ThreadPoolExecutor(max_workers=24) as workers:
            results = list(workers.map(attempt, range(24)))
        outcomes = [item[0] for item in results]
        latencies = sorted(item[1] for item in results)
        assert outcomes.count("reserved") == 10
        assert outcomes.count("rejected") == 14
        p95 = latencies[min(len(latencies) - 1, int(len(latencies) * 0.95))]
        print(f"same-SKU 24-attempt contention: successes=10 rejected=14 p50_ms={statistics.median(latencies):.2f} p95_ms={p95:.2f} max_ms={max(latencies):.2f}")
    finally:
        with engine.begin() as conn:
            conn.execute(text(f'DROP SCHEMA IF EXISTS "{schema}" CASCADE'))
        engine.dispose()
