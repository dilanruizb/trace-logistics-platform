"""Etapa 10 -- indicators: exact values over a dataset with FIXED timestamps
(``tests.reports_helpers`` documents the timeline), the rate formulas, ``available: false`` when
there is no sample (never 0), period boundaries (inclusive UTC days) and the date-range rules."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from tests.helpers import assert_error
from tests.inventory_helpers import ok
from tests.reports_helpers import PERIOD, fetch

API = "/api/v1"
CODES = [
    "avg_receipt_time",
    "avg_picking_time",
    "avg_dispatch_time",
    "avg_delivery_time",
    "delivery_success_rate",
    "partial_delivery_rate",
    "incidents_by_period",
    "inventory_accuracy",
]


def indicators(world, headers=None, **query):
    response = world["client"].get(
        f"{API}/indicators", query_string=query, headers=headers or world["admin"]
    )
    items = ok(response)
    assert [i["code"] for i in items] == CODES
    return {i["code"]: i for i in items}


def test_contract_fields_and_period_echo(rworld):
    result = indicators(rworld, **PERIOD)
    for item in result.values():
        assert {
            "code", "name", "value", "unit", "formula", "numerator", "denominator",
            "sample_size", "period", "available", "basis", "note",
        } <= set(item)  # fmt: skip
        assert item["period"] == {"date_from": "2026-03-01", "date_to": "2026-03-31"}
        assert item["formula"] and item["basis"]
    assert {c: result[c]["unit"] for c in CODES} == {
        "avg_receipt_time": "horas",
        "avg_picking_time": "horas",
        "avg_dispatch_time": "horas",
        "avg_delivery_time": "horas",
        "delivery_success_rate": "%",
        "partial_delivery_rate": "%",
        "incidents_by_period": "cantidad",
        "inventory_accuracy": "%",
    }


def test_exact_values_for_all_customers(rworld):
    r = indicators(rworld, **PERIOD)
    # Averages: value = numerator (total hours) / denominator (sample).
    expected = {
        "avg_receipt_time": (8.29, 58.0, 7),  # 58 h / 7 receipt orders
        "avg_picking_time": (5.0, 35.0, 7),  # 35 h / 7 picking orders
        "avg_dispatch_time": (6.71, 47.0, 7),  # 47 h / 7 shipments
        "avg_delivery_time": (12.0, 36.0, 3),  # (10 + 20 + 6) h / 3 delivered shipments
    }
    for code, (value, numerator, sample) in expected.items():
        item = r[code]
        assert item["available"] is True, code
        assert (item["value"], item["numerator"], item["denominator"], item["sample_size"]) == (
            value,
            numerator,
            float(sample),
            sample,
        ), code
    # Rates: DELIVERED / (DELIVERED + RETURNED) = 3 / 4; shipments with a PARTIAL attempt = 2 / 5.
    success = r["delivery_success_rate"]
    assert (success["value"], success["numerator"], success["denominator"]) == (75.0, 3.0, 4.0)
    assert success["sample_size"] == 4
    partial = r["partial_delivery_rate"]
    assert (partial["value"], partial["numerator"], partial["denominator"]) == (40.0, 2.0, 5.0)
    assert partial["sample_size"] == 5
    # Incidents of the period, broken down by type.
    incidents = r["incidents_by_period"]
    assert incidents["value"] == 4.0 and incidents["sample_size"] == 4
    assert incidents["breakdown"] == {"Demora": 1, "Faltantes": 2, "Mercadería dañada": 1}


def test_exact_values_per_customer(rworld):
    a = indicators(rworld, customer_id=rworld["andina"], **PERIOD)
    assert (a["avg_receipt_time"]["value"], a["avg_receipt_time"]["sample_size"]) == (6.0, 5)
    assert (a["avg_picking_time"]["value"], a["avg_picking_time"]["numerator"]) == (3.0, 15.0)
    assert (a["avg_dispatch_time"]["value"], a["avg_dispatch_time"]["numerator"]) == (7.0, 35.0)
    assert (a["avg_delivery_time"]["value"], a["avg_delivery_time"]["sample_size"]) == (15.0, 2)
    assert a["delivery_success_rate"]["value"] == 66.67  # 2 delivered / (2 + 1 returned)
    assert a["partial_delivery_rate"]["value"] == 50.0  # A2 and A3 of A1..A4
    assert a["incidents_by_period"]["breakdown"] == {"Faltantes": 2, "Mercadería dañada": 1}

    b = indicators(rworld, customer_id=rworld["plata"], **PERIOD)
    assert (b["avg_receipt_time"]["value"], b["avg_receipt_time"]["sample_size"]) == (14.0, 2)
    assert b["avg_picking_time"]["value"] == 10.0
    assert b["avg_dispatch_time"]["value"] == 6.0
    assert (b["avg_delivery_time"]["value"], b["avg_delivery_time"]["sample_size"]) == (6.0, 1)
    assert b["delivery_success_rate"]["value"] == 100.0
    # A real 0 % (one attempted shipment, none partial) is available, unlike "no sample".
    assert b["partial_delivery_rate"]["value"] == 0.0
    assert b["partial_delivery_rate"]["available"] is True
    assert b["incidents_by_period"]["breakdown"] == {"Demora": 1}


def test_no_sample_is_unavailable_never_zero(rworld):
    empty = indicators(rworld, date_from="2026-04-01", date_to="2026-04-30")
    for code, item in empty.items():
        assert item["available"] is False, code
        assert item["value"] is None and item["numerator"] is None, code
        assert item["denominator"] is None and item["sample_size"] == 0, code
        assert "Sin " in item["note"], code
    assert empty["incidents_by_period"]["breakdown"] == {}
    # Inventory accuracy (a proxy over inventory_movements) has no sample in March either:
    # every movement of the dataset is from "today".
    march = indicators(rworld, **PERIOD)
    assert march["inventory_accuracy"]["available"] is False
    assert march["inventory_accuracy"]["value"] is None


def test_period_boundaries_are_inclusive_utc_days(rworld):
    # Picking completions: A1 03-02 08:00, B1 03-02 09:00, A2/B2 03-03, A3 03-04, A4 03-05,
    # A5 03-06.
    first_day = indicators(rworld, date_from="2026-03-02", date_to="2026-03-02")["avg_picking_time"]
    assert (first_day["value"], first_day["sample_size"]) == (4.5, 2)  # A1 1 h and B1 8 h
    from_fourth = indicators(rworld, date_from="2026-03-04", date_to="2026-03-31")
    picking = from_fourth["avg_picking_time"]
    assert (picking["value"], picking["sample_size"]) == (4.0, 3)  # A3 3 h, A4 4 h, A5 5 h
    # Delivered after 03-04 00:00: only A2 (03-04 09:00, 20 h); returned: A3 (03-06).
    assert from_fourth["avg_delivery_time"]["value"] == 20.0
    assert from_fourth["avg_delivery_time"]["sample_size"] == 1
    assert from_fourth["delivery_success_rate"]["value"] == 50.0  # 1 delivered / (1 + 1 returned)
    # A day before everything and a day after: nothing leaks in.
    before = indicators(rworld, date_from="2026-02-01", date_to="2026-02-28")
    assert not any(i["available"] for i in before.values())


def test_inventory_accuracy_is_a_proxy_over_adjustments(rworld):
    today = datetime.now(UTC).date()
    period = {
        "date_from": (today - timedelta(days=1)).isoformat(),
        "date_to": (today + timedelta(days=1)).isoformat(),
    }
    item = indicators(rworld, **period)["inventory_accuracy"]
    rows = fetch(
        rworld["app"],
        "SELECT coalesce(sum(quantity) FILTER (WHERE movement_type <> 'REVERSAL'), 0) AS moved, "
        "coalesce(sum(quantity) FILTER (WHERE movement_type = 'ADJUSTMENT'), 0) AS adjusted, "
        "count(*) FILTER (WHERE movement_type <> 'REVERSAL') AS n FROM inventory_movements",
    )
    moved, adjusted = float(rows[0]["moved"]), float(rows[0]["adjusted"])
    assert adjusted == 3.0  # the single +3 adjustment of the dataset
    assert item["available"] is True
    assert item["numerator"] == adjusted and item["denominator"] == moved
    assert item["value"] == round((1 - adjusted / moved) * 100, 2)
    assert item["sample_size"] == rows[0]["n"]
    # The note makes clear that it is NOT a physical count.
    assert "proxy" in item["note"].lower() and "conteos" in item["note"].lower()


@pytest.mark.parametrize(
    ("query", "code"),
    [
        ({"date_from": "2026-03-31", "date_to": "2026-03-01"}, "invalid_date_range"),
        ({"date_from": "2025-01-01", "date_to": "2026-01-02"}, "invalid_date_range"),  # 367 days
        ({"date_from": "2020-01-01", "date_to": "2026-01-01"}, "invalid_date_range"),
    ],
)
def test_invalid_date_range(rworld, query, code):
    response = rworld["client"].get(
        f"{API}/indicators", query_string=query, headers=rworld["admin"]
    )
    assert_error(response, 422, code)


def test_range_of_366_days_is_the_maximum_allowed(rworld):
    ok(
        rworld["client"].get(
            f"{API}/indicators",
            query_string={"date_from": "2025-01-01", "date_to": "2026-01-01"},  # 366 days inclusive
            headers=rworld["admin"],
        )
    )


def test_bad_inputs_are_rejected(rworld):
    client, admin = rworld["client"], rworld["admin"]
    for query in (
        {"date_from": "no-es-fecha"},
        {"customer_id": "no-es-uuid"},
        {"unknown": "1"},
    ):
        assert_error(client.get(f"{API}/indicators", query_string=query, headers=admin), 422)
