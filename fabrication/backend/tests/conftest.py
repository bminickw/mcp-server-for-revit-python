import os
import tempfile

import pytest

# Isolated database per test session, demo seed off (tests build their own data).
_tmp = tempfile.mkdtemp()
os.environ["FAB_DATABASE_URL"] = f"sqlite:///{_tmp}/test.db"
os.environ["FAB_SEED_DEMO"] = "false"
os.environ["FAB_INGEST_API_KEY"] = "test-key"
os.environ["FAB_SECRET_KEY"] = "test-secret-key-that-is-long-enough-for-hs256"

from fastapi.testclient import TestClient  # noqa: E402

from app.main import app  # noqa: E402


@pytest.fixture(scope="session")
def client():
    with TestClient(app) as c:
        yield c


def _token(client, email, password):
    r = client.post("/api/v1/auth/login/json", json={"email": email, "password": password})
    assert r.status_code == 200, r.text
    return r.json()["access_token"]


@pytest.fixture(scope="session")
def admin(client):
    return {"Authorization": f"Bearer {_token(client, 'admin@spatialbim.com', 'admin')}"}


@pytest.fixture(scope="session")
def users(client, admin):
    out = {"admin": admin}
    for role in ("office", "shop", "qc", "field", "viewer"):
        r = client.post("/api/v1/users", headers=admin, json={
            "email": f"{role}@test.local", "full_name": role.title(), "password": "pw", "role": role})
        assert r.status_code == 201, r.text
        out[role] = {"Authorization": f"Bearer {_token(client, f'{role}@test.local', 'pw')}"}
    return out


def make_payload(job="T100", pkg="L-01_DW-S-01-B-01", spool="L-01_DCW-S-01-B-01-001", n_items=4,
                 material="Copper Type L", spec="Copper Press", service="DCW"):
    items = []
    for i in range(1, n_items + 1):
        if i % 2 == 0:
            items.append({"revit_unique_id": f"{spool}-{i}", "item_number": str(i), "description": "90 Elbow",
                          "size": '2"', "material": material, "specification": spec, "joint_count": 2})
        else:
            items.append({"revit_unique_id": f"{spool}-{i}", "item_number": str(i), "description": "Pipe",
                          "size": '2"', "length_in": 48.0 + i, "material": material, "specification": spec})
    return {
        "source": {"file_name": f"{job}-model.rvt", "pushed_by": "pytest"},
        "project": {"job_code": job, "name": f"Job {job}"},
        "packages": [{"name": pkg, "sheet_name": "LEVEL 01 DW", "level": "Level 1", "system": "DW",
                      "spools": [{"name": spool, "service": service, "items": items}]}],
    }
