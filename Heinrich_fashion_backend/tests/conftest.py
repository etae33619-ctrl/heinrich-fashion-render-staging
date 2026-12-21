import os

os.environ["DATABASE_URL"] = "sqlite+pysqlite:///./.test.db"
os.environ["APP_ENV"] = "test"
os.environ.setdefault("STAFF_PUBLIC_APP_ORIGIN", "http://127.0.0.1:5175")
os.environ.setdefault("STAFF_TOTP_ENCRYPTION_KEY", "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA=")

import pytest
from fastapi.testclient import TestClient

from app.db.base import Base
from app.db.session import engine
import app.catalog.models  # noqa: F401
import app.checkout.models  # noqa: F401
import app.community.models  # noqa: F401
import app.operations.models  # noqa: F401
import app.staff.models  # noqa: F401
from app.main import app


@pytest.fixture(autouse=True)
def isolated_schema():
    Base.metadata.create_all(engine)
    yield
    Base.metadata.drop_all(engine)


@pytest.fixture()
def client():
    with TestClient(app, client=("127.0.0.1", 50000)) as test_client:
        yield test_client

