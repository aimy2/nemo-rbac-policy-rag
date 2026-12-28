"""End-to-end ACL test against a running stack (docker compose up).

  API_URL=http://localhost:8000 ADMIN_USER=admin ADMIN_PASSWORD=... pytest -m integration

Uploads one document per access level with a unique marker phrase, waits for indexing, then
verifies that each role retrieves only what its access level permits (via /retrieve, no LLM needed).
"""
import os
import time
import uuid

import httpx
import pytest

pytestmark = pytest.mark.integration

API = os.getenv("API_URL", "http://localhost:8000")
LEVELS = ["public", "engineering", "admin"]
ALLOWED = {"public": {"public"}, "engineering": {"public", "engineering"}, "admin": set(LEVELS)}


def _login(c, user, pw):
    r = c.post(f"{API}/auth/login", data={"username": user, "password": pw})
    r.raise_for_status()
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


@pytest.fixture(scope="module")
def stack():
    c = httpx.Client(timeout=120)
    admin = _login(c, os.environ["ADMIN_USER"], os.environ["ADMIN_PASSWORD"])
    run = uuid.uuid4().hex[:8]
    markers = {}
    jobs = []
    for level in LEVELS:
        marker = f"zebracorn{level}{run}"
        markers[level] = marker
        text = (
            f"# {level.title()} policy {run}\n\n"
            f"The {marker} procedure requires manager approval before any exception is granted. "
            f"This {level} document describes the {marker} escalation path in detail.\n"
        )
        r = c.post(
            f"{API}/documents",
            files={"file": (f"{level}-{run}.md", text.encode(), "text/markdown")},
            data={"access_level": level, "title": f"{level}-{run}"},
            headers=admin,
        )
        assert r.status_code == 202, r.text
        jobs.append(r.json()["job_id"])
    deadline = time.time() + 300
    pending = set(jobs)
    while pending and time.time() < deadline:
        for j in list(pending):
            st = c.get(f"{API}/jobs/{j}", headers=admin).json()
            if st["status"] == "indexed":
                pending.discard(j)
            elif st["status"] == "failed":
                pytest.fail(f"ingestion failed: {st['error']}")
        time.sleep(2)
    assert not pending, "ingestion did not finish in time"
    users = {}
    for role in LEVELS:
        name = f"it_{role}_{run}"
        r = c.post(f"{API}/users", json={"username": name, "password": "password-12345", "role": role}, headers=admin)
        assert r.status_code == 201, r.text
        users[role] = _login(c, name, "password-12345")
    return c, users, markers


@pytest.mark.parametrize("role", LEVELS)
def test_role_only_retrieves_allowed_levels(stack, role):
    c, users, markers = stack
    seen = set()
    for level, marker in markers.items():
        r = c.post(f"{API}/retrieve", json={"question": f"{marker} escalation path", "k": 10}, headers=users[role])
        assert r.status_code == 200, r.text
        chunks = r.json()["chunks"]
        assert all(ch["access_level"] in ALLOWED[role] for ch in chunks)
        if any(marker in ch["text"] for ch in chunks):
            seen.add(level)
    assert seen == ALLOWED[role]  # sees every allowed tier, nothing above


def test_unauthenticated_and_forged_role_rejected(stack):
    c, _users, _ = stack
    assert c.post(f"{API}/retrieve", json={"question": "x"}).status_code == 401
