import os
import tempfile

_dbfile = os.path.join(tempfile.mkdtemp(), "test_labguide.db")
os.environ["DATABASE_URL"] = f"sqlite:///{_dbfile}"
os.environ["JWT_SECRET"] = "test-secret"
# Hermetic tests: a developer's local backend/.env must never enable real LLM
# calls during pytest (dotenv loads with override=False, so pre-set wins).
os.environ["LLM_ENABLED"] = "0"
os.environ["LLM_VERIFIED"] = "0"
os.environ.pop("LLM_API_KEY", None)

import pytest
from fastapi.testclient import TestClient

from app.db import Base, engine, SessionLocal
from app.main import app
from app.seed import seed
from app.services import index_all_published


@pytest.fixture(scope="session")
def client():
    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)
    db = SessionLocal()
    seed(db)
    index_all_published(db)
    db.close()
    return TestClient(app)


@pytest.fixture(scope="session")
def token(client):
    r = client.post("/api/auth/login", json={"email": "student@labguide.local", "password": "student1234"})
    assert r.status_code == 200, r.text
    return r.json()["access_token"]


@pytest.fixture(scope="session")
def admin_token(client):
    r = client.post("/api/auth/login", json={"email": "admin@labguide.local", "password": "student1234"})
    assert r.status_code == 200, r.text
    return r.json()["access_token"]


def auth(token):
    return {"Authorization": f"Bearer {token}"}
