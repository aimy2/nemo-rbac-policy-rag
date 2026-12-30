import os
import tempfile
from pathlib import Path

_tmp = Path(tempfile.mkdtemp(prefix="pg-tests-"))
os.environ.update(
    {
        "ENV": "dev",
        "DATABASE_URL": f"sqlite:///{_tmp / 'test.db'}",
        "REDIS_URL": "memory://",
        "UPLOAD_DIR": str(_tmp / "uploads"),
        "JWT_SECRET": "unit-test-secret-unit-test-secret-1234",
        "BOOTSTRAP_ADMIN_USERNAME": "admin",
        "BOOTSTRAP_ADMIN_PASSWORD": "admin-password-1",
        "ENABLE_DEV_SEED": "false",
        "NEMO_GUARDRAILS_NO_USAGE_STATS": "1",
        "RATE_LIMIT_LOGIN": "1000/minute",
        "RATE_LIMIT_QUERY": "1000/minute",
        "RATE_LIMIT_UPLOAD": "1000/minute",
    }
)

import pytest  # noqa: E402


@pytest.fixture()
def db_engine():
    from app import models  # noqa: F401
    from app.db import Base, get_engine

    engine = get_engine()
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    return engine


@pytest.fixture()
def client(db_engine):
    from app.main import app
    from fastapi.testclient import TestClient

    with TestClient(app) as c:
        yield c


def login(client, username, password):
    r = client.post("/auth/login", data={"username": username, "password": password})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


@pytest.fixture()
def admin_headers(client):
    return login(client, "admin", "admin-password-1")


@pytest.fixture()
def make_user(client, admin_headers):
    def _make(username, role):
        r = client.post(
            "/users",
            json={"username": username, "password": "password-12345", "role": role},
            headers=admin_headers,
        )
        assert r.status_code == 201, r.text
        return login(client, username, "password-12345")

    return _make
