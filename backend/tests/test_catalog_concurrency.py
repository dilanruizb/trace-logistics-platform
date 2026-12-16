"""Etapa 3 — duplicates under concurrency end in one success and clean 409s (never a 500)."""

from __future__ import annotations

import threading
from concurrent.futures import ThreadPoolExecutor

import pytest
import sqlalchemy as sa

from app.extensions import db
from tests.catalog_helpers import API, EAN_13, create_product
from tests.helpers import ADMIN, DEMO_PASSWORD

pytestmark = pytest.mark.usefixtures("demo_data")

WORKERS = 6


def _run_concurrently(fn, n: int = WORKERS) -> list:
    barrier = threading.Barrier(n)

    def _task(i):
        barrier.wait()
        return fn(i)

    with ThreadPoolExecutor(max_workers=n) as pool:
        return list(pool.map(_task, range(n)))


def _token(app) -> dict[str, str]:
    response = app.test_client().post(
        f"{API}/auth/login", json={"email": ADMIN, "password": DEMO_PASSWORD}
    )
    return {"Authorization": f"Bearer {response.get_json()['access_token']}"}


def test_concurrent_duplicate_sku(app, demo_data):
    headers = _token(app)
    body = {
        "customer_id": str(demo_data["andina"]),
        "sku": "RACE-1",
        "name": "Carrera",
        "unit_of_measure": "UNIT",
    }

    def _create(i):
        response = app.test_client().post(
            f"{API}/products",
            json={**body, "sku": "race-1" if i % 2 else "RACE-1"},
            headers=headers,
        )
        return response.status_code, (response.get_json().get("error") or {}).get("code")

    results = _run_concurrently(_create)
    assert sorted(s for s, _ in results).count(201) == 1, results
    assert {code for s, code in results if s != 201} == {"sku_already_exists"}, results
    with app.app_context():
        count = db.session.scalar(sa.text("SELECT count(*) FROM products"))
        db.session.remove()
    assert count == 1


def test_concurrent_duplicate_identifier(app, client, admin_headers, demo_data):
    headers = _token(app)
    products = [
        create_product(client, admin_headers, demo_data["andina"], sku=f"P-{i}")
        for i in range(WORKERS)
    ]

    def _add(i):
        response = app.test_client().post(
            f"{API}/products/{products[i]['id']}/identifiers",
            json={"identifier_type": "BARCODE", "barcode_format": "EAN_13", "value": EAN_13},
            headers=headers,
        )
        return response.status_code, (response.get_json().get("error") or {}).get("code")

    results = _run_concurrently(_add)
    assert sorted(s for s, _ in results).count(201) == 1, results
    assert {code for s, code in results if s != 201} == {"identifier_already_exists"}, results


def test_concurrent_category_moves_cannot_build_a_cycle(app, client, admin_headers):
    """A under B and B under A at the same time: the advisory lock + trigger keep the tree valid."""
    a = client.post(f"{API}/categories", json={"name": "A"}, headers=admin_headers).get_json()
    b = client.post(f"{API}/categories", json={"name": "B"}, headers=admin_headers).get_json()
    headers = _token(app)
    moves = [(a["id"], b["id"]), (b["id"], a["id"])]

    def _move(i):
        child, parent = moves[i]
        response = app.test_client().patch(
            f"{API}/categories/{child}", json={"parent_id": parent}, headers=headers
        )
        return response.status_code

    results = _run_concurrently(_move, n=2)
    assert sorted(results) == [200, 409], results
