from __future__ import annotations

import os
import struct
import uuid
import zlib

import pytest
from fastapi.testclient import TestClient

PASSWORD = "Demo@1234"


@pytest.fixture(scope="module")
def client(tmp_path_factory):
    d = tmp_path_factory.mktemp("mc")
    os.environ.update(
        DATABASE_URL=f"sqlite:///{d / 'test.db'}",
        UPLOAD_DIR=str(d / "uploads"),
        SEED_DEMO_DATA="true",
        ENVIRONMENT="test",
        LOGIN_RATE_LIMIT_PER_MINUTE="1000",
    )
    from app.config import get_settings
    from app.db import init_engine

    get_settings.cache_clear()
    init_engine()
    from app.main import create_app

    with TestClient(create_app()) as c:
        yield c


@pytest.fixture
def login(client):
    cache: dict[str, dict] = {}

    def _login(email: str) -> dict:
        if email not in cache:
            r = client.post("/api/v1/auth/login", json={"email": email, "password": PASSWORD})
            assert r.status_code == 200, r.text
            cache[email] = {"Authorization": f"Bearer {r.json()['access_token']}"}
        return cache[email]

    return _login


def png() -> bytes:
    """A structurally valid 1x1 PNG, unique per call (a random tEXt chunk keeps each SHA-256 different)."""

    def chunk(kind: bytes, data: bytes) -> bytes:
        body = kind + data
        return struct.pack(">I", len(data)) + body + struct.pack(">I", zlib.crc32(body) & 0xFFFFFFFF)

    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0))
            + chunk(b"tEXt", b"Comment\x00" + uuid.uuid4().hex.encode()) + chunk(b"IDAT", zlib.compress(b"\x00\x10\x20\x30"))
            + chunk(b"IEND", b""))


def upload(client, headers, claim_id, doc_type, name, data):
    return client.post(
        f"/api/v1/claims/{claim_id}/documents", headers=headers,
        data={"doc_type": doc_type}, files={"file": (name, data)},
    )


def upload_full_set(client, headers, claim, *, skip=(), fir=False, lic_expiry="2031-03-31", reg=None):
    reg = reg or claim["vehicle_reg"]
    sets = {
        "rc": ("rc.txt", f"Registration Number: {reg}\nOwner: Test\n".encode()),
        "driving_licence": ("dl.txt", f"Licence Number: KA0120200012345\nValid Until: {lic_expiry}\n".encode()),
        "damage_photo": ("damage.png", png()),
    }
    if fir:
        sets["fir"] = ("fir.txt", b"FIR Number: FIR-42\n")
    for t, (n, d) in sets.items():
        if t in skip:
            continue
        r = upload(client, headers, claim["id"], t, n, d)
        assert r.status_code == 201, r.text


def policy_id(client, headers, reg):
    ps = client.get("/api/v1/reference/policies", headers=headers).json()
    return next(p["id"] for p in ps if p["vehicle_reg"] == reg)


def new_claim(client, headers, reg, comps, **kw):
    body = {
        "policy_id": policy_id(client, headers, reg),
        "loss_type": kw.pop("loss_type", "collision"),
        "incident_at": kw.pop("incident_at", "2026-11-27T10:30:00Z"),
        "location": "MG Road, Bengaluru",
        "description": kw.pop("description", "Collision at a junction."),
        "damaged_components": [{"component": c, "severity": s} for c, s in comps],
        **kw,
    }
    r = client.post("/api/v1/claims", headers=headers, json=body)
    assert r.status_code == 201, r.text
    return r.json()
