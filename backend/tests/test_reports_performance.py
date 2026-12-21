"""Etapa 10 -- behaviour with a moderate volume (~2000 incidents and ~2000 stocked products,
seeded with SQL): correct totals, paging, exports and indicators, with a deliberately LOOSE time
bound (the measured times are printed with ``-s``; the bound only catches a pathological regression
such as an accidental N+1 or a Cartesian join)."""

from __future__ import annotations

import time

import pytest
import sqlalchemy as sa

from app.extensions import db
from tests.helpers import ANDINA_USER, assert_error
from tests.inventory_helpers import ok, setup_warehouse
from tests.reports_helpers import PERIOD
from tests.test_reports_export import parse_csv, sheet_rows

API = "/api/v1"
ROWS = 2000
HALF = ROWS // 2
LOOSE_SECONDS = 30.0  # each call; real timings are ~0.1-1 s

pytestmark = pytest.mark.usefixtures("demo_data")


@pytest.fixture
def volume(app, client, admin_headers, demo_data):
    wh = setup_warehouse(client, admin_headers)
    with app.app_context():
        db.session.execute(sa.text("SET LOCAL session_replication_role = replica"))
        admin_id = db.session.scalar(
            sa.text("SELECT id FROM users WHERE email = 'admin@trace.local'")
        )
        type_ids = db.session.scalars(
            sa.text(
                "SELECT id FROM incident_types WHERE code IN ('SHORTAGE', 'DELAY') ORDER BY code"
            )
        ).all()
        for customer, label in ((demo_data["andina"], "A"), (demo_data["plata"], "B")):
            db.session.execute(
                sa.text(
                    "INSERT INTO incidents (id, number, type_id, customer_id, title, description, "
                    "priority, status, occurred_at, reporter_id, reopened_count, created_at) "
                    "SELECT gen_random_uuid(), :label || '-INC-' || lpad(g::text, 6, '0'), "
                    "(ARRAY[CAST(:t0 AS uuid), CAST(:t1 AS uuid)])[1 + g % 2], :c, "
                    "'Incidencia ' || g, 'Volumen', 'NORMAL', 'OPEN', now(), :u, 0, "
                    "timestamptz '2026-03-01 00:00+00' + (g % 20) * interval '1 day' "
                    "FROM generate_series(1, :n) AS g"
                ),
                {
                    "label": label,
                    "t0": str(type_ids[0]),
                    "t1": str(type_ids[1]),
                    "c": str(customer),
                    "u": str(admin_id),
                    "n": HALF,
                },
            )
            db.session.execute(
                sa.text(
                    "INSERT INTO products (id, customer_id, sku, name, unit_of_measure) "
                    "SELECT gen_random_uuid(), :c, :label || '-SKU-' || lpad(g::text, 5, '0'), "
                    "'Producto ' || g, 'UNIT' FROM generate_series(1, :n) AS g"
                ),
                {"label": label, "c": str(customer), "n": HALF},
            )
            db.session.execute(
                sa.text(
                    "INSERT INTO inventory_balances (id, customer_id, product_id, warehouse_id, "
                    "location_id, stock_status, quantity, reserved_quantity) "
                    "SELECT gen_random_uuid(), :c, p.id, :w, :l, "
                    "CASE WHEN row_number() OVER (ORDER BY p.sku) % 10 = 0 THEN 'BLOCKED' "
                    "ELSE 'AVAILABLE' END, 10, 0 FROM products p WHERE p.customer_id = :c"
                ),
                {"c": str(customer), "w": wh["warehouse"], "l": wh["P01"]},
            )
        db.session.commit()
        db.session.remove()
    return wh


def timed(client, path, headers, **query):
    start = time.perf_counter()
    response = client.get(f"{API}{path}", query_string=query, headers=headers)
    elapsed = time.perf_counter() - start
    print(f"PERF {path} {query or ''}: {elapsed:.3f}s")
    assert elapsed < LOOSE_SECONDS, (path, elapsed)
    return response


def test_paged_reports_and_summaries_at_volume(client, admin_headers, volume, demo_data):
    result = ok(timed(client, "/reports/incidents", admin_headers, page_size=200, page=3))
    assert result["total"] == ROWS and len(result["rows"]) == 200 and result["page"] == 3
    assert result["summary"]["by_status"] == {"OPEN": ROWS}
    last = ok(timed(client, "/reports/incidents", admin_headers, page_size=200, page=10))
    assert len(last["rows"]) == 200
    assert (
        ok(timed(client, "/reports/incidents", admin_headers, page_size=200, page=11))["rows"] == []
    )
    stock = ok(timed(client, "/reports/stock_by_product", admin_headers, page_size=200))
    assert stock["total"] == ROWS
    # 10 units each: 1 in 10 balances is BLOCKED.
    assert stock["summary"]["physical_quantity_total"] == "20000.000"
    assert stock["summary"]["blocked_quantity_total"] == "2000.000"
    assert stock["summary"]["available_quantity_total"] == "18000.000"
    by_customer = ok(timed(client, "/reports/stock_by_customer", admin_headers))
    assert [r["products"] for r in by_customer["rows"]] == [HALF, HALF]
    assert ok(timed(client, "/reports/blocked_stock", admin_headers, page_size=200))["total"] == 200
    # Dates narrow it: incidents are spread over 20 days (g % 20) -> 100 per day and customer.
    one_day = ok(
        timed(
            client,
            "/reports/incidents",
            admin_headers,
            date_from="2026-03-05",
            date_to="2026-03-05",
            page_size=200,
        )
    )
    assert one_day["total"] == 2 * (HALF // 20)


def test_customer_isolation_at_volume(client, auth_headers, volume):
    headers = auth_headers(ANDINA_USER)
    result = ok(timed(client, "/reports/incidents", headers, page_size=200))
    assert result["total"] == HALF
    assert all(r["number"].startswith("A-") for r in result["rows"])
    stock = ok(timed(client, "/reports/stock_by_product", headers, page_size=200))
    assert stock["total"] == HALF and stock["summary"]["physical_quantity_total"] == "10000.000"
    assert all(r["sku"].startswith("A-") for r in stock["rows"])


def test_indicators_at_volume(client, admin_headers, volume):
    items = {i["code"]: i for i in ok(timed(client, "/indicators", admin_headers, **PERIOD))}
    incidents = items["incidents_by_period"]
    assert incidents["value"] == ROWS and sum(incidents["breakdown"].values()) == ROWS
    assert incidents["breakdown"] == {"Demora": HALF, "Faltantes": HALF}
    assert not items["avg_picking_time"]["available"]


def test_exports_at_volume(client, admin_headers, volume, app):
    response = timed(client, "/reports/incidents/export", admin_headers, format="csv")
    assert response.status_code == 200
    rows = parse_csv(response)
    assert len(rows) == ROWS + 1 and len({r[0] for r in rows[1:]}) == ROWS
    xlsx = timed(client, "/reports/stock_by_product/export", admin_headers, format="xlsx")
    assert xlsx.status_code == 200
    sheet = sheet_rows(xlsx.data)
    assert len(sheet) == ROWS + 1
    assert sum(float(r[4][1]) for r in sheet[1:]) == 20000.0  # physical quantity, as numbers
    # The limit counts rows before building the file.
    app.config["EXPORT_MAX_ROWS"] = ROWS - 1
    try:
        assert_error(
            timed(client, "/reports/incidents/export", admin_headers), 422, "export_too_large"
        )
    finally:
        app.config["EXPORT_MAX_ROWS"] = 50000
