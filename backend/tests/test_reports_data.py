"""Etapa 10 -- report contents over the fixed dataset (``tests.reports_helpers``): exact rows and
totals of the 14 reports, filters (dates, customer, warehouse, product, status, carrier, operation
type), ignored filters, pagination and the catalog."""

from __future__ import annotations

from decimal import Decimal

import pytest

from tests.helpers import assert_error
from tests.inventory_helpers import ok

API = "/api/v1"
ALL_CODES = [
    "stock_by_customer",
    "stock_by_warehouse",
    "stock_by_product",
    "blocked_stock",
    "inspection_stock",
    "receipts",
    "discrepancies",
    "pending_orders",
    "prepared_orders",
    "shipments_in_transit",
    "deliveries",
    "failed_deliveries",
    "incidents",
    "operational_times",
]


def run(world, code, headers=None, expect=200, **query):
    response = world["client"].get(
        f"{API}/reports/{code}", query_string=query, headers=headers or world["admin"]
    )
    return ok(response, expect)


def col(result, key):
    return [row[key] for row in result["rows"]]


def by(result, key):
    return {row[key]: row for row in result["rows"]}


# --------------------------------------------------------------------------- catalog
def test_catalog_lists_the_14_reports_with_columns_and_filters(rworld):
    items = ok(rworld["client"].get(f"{API}/reports", headers=rworld["admin"]))
    assert [i["code"] for i in items] == ALL_CODES
    internal = {i["code"] for i in items if i["audience"] == "internal"}
    assert internal == {"stock_by_customer", "operational_times"}
    for item in items:
        assert item["name"] and item["description"] and item["columns"]
        assert {c["type"] for c in item["columns"]} <= {
            "string", "integer", "decimal", "date", "datetime",
        }  # fmt: skip
        assert set(item["filters"]) <= {
            "date_from", "date_to", "customer_id", "warehouse_id", "product_id",
            "status", "carrier_id", "operation_type",
        }  # fmt: skip
    receipts = next(i for i in items if i["code"] == "receipts")
    assert "carrier_id" not in receipts["filters"] and "date_from" in receipts["filters"]


def test_result_envelope(rworld):
    result = run(rworld, "incidents")
    assert {
        "code", "name", "columns", "rows", "total", "page", "page_size", "summary",
        "filters_applied", "filters_ignored", "generated_at",
    } <= set(result)  # fmt: skip
    assert result["code"] == "incidents" and result["page"] == 1 and result["page_size"] == 50
    assert {c["key"] for c in result["columns"]} == set(result["rows"][0])


def test_unknown_report_is_404(rworld):
    assert_error(
        rworld["client"].get(f"{API}/reports/no_existe", headers=rworld["admin"]), 404, "not_found"
    )


# --------------------------------------------------------------------------- stock
def test_stock_by_product_distinguishes_physical_available_reserved_held(rworld):
    rows = by(run(rworld, "stock_by_product"), "sku")

    # MAIN: 7 received against 5 expected (2 overage in inspection), +3 adjustment, 2 reserved.
    main = rows["MAIN"]
    assert (
        Decimal(main["physical_quantity"]),
        Decimal(main["available_quantity"]),
        Decimal(main["reserved_quantity"]),
    ) == (10, 6, 2)
    assert Decimal(main["blocked_quantity"]) == 0 and Decimal(main["inspection_quantity"]) == 2
    damaged = rows["DAMAGED"]
    assert Decimal(damaged["physical_quantity"]) == 3 and Decimal(damaged["blocked_quantity"]) == 3
    assert Decimal(damaged["available_quantity"]) == 0  # damaged goods are never available
    extra = rows["EXTRA"]
    assert Decimal(extra["inspection_quantity"]) == 4 and Decimal(extra["available_quantity"]) == 0
    # Returned goods (A3: 7 of 10 come back) wait in inspection, not available.
    ra3 = rows["RA-3"]
    assert Decimal(ra3["inspection_quantity"]) == 7 and Decimal(ra3["available_quantity"]) == 0
    pend = rows["RA-PEND"]  # 6 in stock, 4 reserved by the pending order
    assert (
        Decimal(pend["physical_quantity"]),
        Decimal(pend["available_quantity"]),
        Decimal(pend["reserved_quantity"]),
    ) == (6, 2, 4)
    # Shipped products have no stock left and are not listed.
    assert "RA-1" not in rows and "RB-1" not in rows


def test_stock_summary_totals_per_customer(rworld):
    a = run(rworld, "stock_by_product", customer_id=rworld["andina"])
    assert a["summary"] == {
        "total_rows": 5,
        "physical_quantity_total": "30.000",
        "available_quantity_total": "8.000",
        "reserved_quantity_total": "6.000",
        "blocked_quantity_total": "3.000",
        "inspection_quantity_total": "13.000",
        "in_transit_quantity_total": "0.000",
    }
    assert len(set(col(a, "customer"))) == 1
    b = run(rworld, "stock_by_product", customer_id=rworld["plata"])
    assert b["summary"]["physical_quantity_total"] == "23.000"  # 20 + 3
    assert b["summary"]["available_quantity_total"] == "21.000"  # 20 + (3 - 2 reserved)
    assert b["summary"]["reserved_quantity_total"] == "2.000"
    assert sorted(col(b, "sku")) == ["RB-PEND", "RB-STOCK"]


def test_stock_by_customer_and_by_warehouse(rworld):
    result = run(rworld, "stock_by_customer")
    assert result["total"] == 2
    rows = list(result["rows"])
    assert sorted(r["physical_quantity"] for r in rows) == ["23.000", "30.000"]
    assert sorted(r["products"] for r in rows) == [2, 5]
    by_wh = run(rworld, "stock_by_warehouse")
    assert by_wh["total"] == 2  # one warehouse, two customers
    assert {r["warehouse_code"] for r in by_wh["rows"]} == {"DEP1"}
    only_a = run(rworld, "stock_by_warehouse", customer_id=rworld["andina"])
    assert [r["physical_quantity"] for r in only_a["rows"]] == ["30.000"]


def test_blocked_and_inspection_stock(rworld):
    blocked = run(rworld, "blocked_stock")
    assert blocked["total"] == 1
    assert blocked["rows"][0]["sku"] == "DAMAGED" and blocked["rows"][0]["quantity"] == "3.000"
    assert blocked["summary"]["quantity_total"] == "3.000"
    inspection = run(rworld, "inspection_stock")
    assert {r["sku"]: r["quantity"] for r in inspection["rows"]} == {
        "MAIN": "2.000",
        "EXTRA": "4.000",
        "RA-3": "7.000",
    }
    assert inspection["summary"]["quantity_total"] == "13.000"
    assert run(rworld, "blocked_stock", customer_id=rworld["plata"])["total"] == 0


def test_stock_filters_warehouse_and_product(rworld):
    wid = rworld["wid"]
    assert run(rworld, "stock_by_product", warehouse_id=wid)["total"] == 7
    other = "00000000-0000-4000-8000-000000000001"
    assert run(rworld, "stock_by_product", warehouse_id=other)["total"] == 0
    one = run(rworld, "stock_by_product", product_id=rworld["scenario"]["main"]["id"])
    assert col(one, "sku") == ["MAIN"]


# --------------------------------------------------------------------------- receipts
def test_receipts_totals_and_filters(rworld):
    allr = run(rworld, "receipts")
    assert allr["total"] == 11
    assert allr["summary"]["received_quantity_total"] == "110.000"
    assert allr["summary"]["damaged_quantity_total"] == "3.000"
    assert allr["summary"]["by_status"] == {"CLOSED": 1, "RECEIVED": 10}
    march = run(rworld, "receipts", date_from="2026-03-01", date_to="2026-03-31")
    assert march["total"] == 7 and march["summary"]["received_quantity_total"] == "70.000"
    a_march = run(
        rworld,
        "receipts",
        date_from="2026-03-01",
        date_to="2026-03-31",
        customer_id=rworld["andina"],
    )
    assert a_march["total"] == 5
    closed = run(rworld, "receipts", status="closed")  # case-insensitive
    assert closed["total"] == 1 and closed["rows"][0]["damaged_quantity"] == "3.000"
    product = run(rworld, "receipts", product_id=rworld["products"]["A1"])
    assert product["total"] == 1 and product["rows"][0]["received_quantity"] == "10.000"
    assert run(rworld, "receipts", warehouse_id=rworld["wid"])["total"] == 11
    assert run(rworld, "receipts", status="CANCELLED")["total"] == 0


def test_receipts_date_boundaries(rworld):
    # Receipts of the dataset are received on 03-01 (00:00 + n + hours).
    assert run(rworld, "receipts", date_from="2026-03-01", date_to="2026-03-01")["total"] == 7
    assert run(rworld, "receipts", date_from="2026-03-02", date_to="2026-03-31")["total"] == 0
    assert run(rworld, "receipts", date_from="2026-02-01", date_to="2026-02-28")["total"] == 0


def test_discrepancies(rworld):
    result = run(rworld, "discrepancies")
    assert result["total"] == 4
    types = {r["discrepancy_type"]: r for r in result["rows"]}
    assert set(types) == {"OVERAGE", "DAMAGED", "UNEXPECTED_PRODUCT", "SHORTAGE"}
    assert {k: Decimal(v["quantity"]) for k, v in types.items()} == {
        "OVERAGE": 2,
        "DAMAGED": 3,
        "UNEXPECTED_PRODUCT": 4,
        "SHORTAGE": 6,
    }
    assert types["DAMAGED"]["held_status"] == "BLOCKED"
    assert types["OVERAGE"]["held_status"] == "INSPECTION"
    assert result["summary"]["quantity_total"] == "15.000"
    assert result["summary"]["by_status"] == {"OPEN": 4}
    assert run(rworld, "discrepancies", status="resolved")["total"] == 0
    assert run(rworld, "discrepancies", status="open")["total"] == 4
    assert run(rworld, "discrepancies", customer_id=rworld["plata"])["total"] == 0
    only_damaged = run(rworld, "discrepancies", product_id=rworld["scenario"]["damaged"]["id"])
    assert col(only_damaged, "discrepancy_type") == ["DAMAGED"]


# --------------------------------------------------------------------------- orders
def test_pending_orders(rworld):
    result = run(rworld, "pending_orders")
    assert result["total"] == 2
    assert result["summary"]["by_status"] == {"RESERVED": 2}
    assert result["summary"]["requested_quantity_total"] == "6.000"
    assert result["summary"]["picked_quantity_total"] == "0.000"
    a = run(rworld, "pending_orders", customer_id=rworld["andina"])
    assert [r["number"] for r in a["rows"]] == [rworld["pending_order"]["number"]]
    assert a["rows"][0]["requested_quantity"] == "4.000"
    assert run(rworld, "pending_orders", operation_type="dispatch")["total"] == 2
    assert run(rworld, "pending_orders", operation_type="PICKUP")["total"] == 0
    assert run(rworld, "pending_orders", status="BACKORDERED")["total"] == 0
    by_product = run(rworld, "pending_orders", product_id=rworld["pending_product"]["id"])
    assert by_product["total"] == 1


def test_prepared_orders_use_the_picking_completed_milestone(rworld):
    result = run(rworld, "prepared_orders")
    assert result["total"] == 7 and result["summary"]["by_status"] == {"SHIPPED": 7}
    assert result["summary"]["picked_quantity_total"] == "70.000"
    # Prepared on 03-02 08:00 / 09:00 (A1, B1): the inclusive upper day.
    assert run(rworld, "prepared_orders", date_to="2026-03-02")["total"] == 2
    assert run(rworld, "prepared_orders", date_from="2026-03-04")["total"] == 3  # A3, A4, A5
    first = next(
        r for r in result["rows"] if r["number"] == rworld["pipelines"]["A1"]["order"]["number"]
    )
    assert first["prepared_at"].startswith("2026-03-02T08:00:00")
    assert run(rworld, "prepared_orders", customer_id=rworld["plata"])["total"] == 2


# --------------------------------------------------------------------------- shipments
def test_shipments_in_transit(rworld):
    result = run(rworld, "shipments_in_transit")
    assert result["total"] == 3
    assert result["summary"]["by_status"] == {"FAILED_DELIVERY": 1, "OUT_FOR_DELIVERY": 2}
    carriers = {r["number"]: r["carrier"] for r in result["rows"]}
    a5 = rworld["pipelines"]["A5"]["shipment"]["number"]
    assert carriers[a5] == "Transportista TRANS1"
    assert (
        run(rworld, "shipments_in_transit", carrier_id=rworld["carriers"]["TRANS1"]["id"])["total"]
        == 1
    )
    assert run(rworld, "shipments_in_transit", status="failed_delivery")["total"] == 1
    assert run(rworld, "shipments_in_transit", customer_id=rworld["plata"])["total"] == 1
    assert run(rworld, "shipments_in_transit", product_id=rworld["products"]["A5"])["total"] == 1
    # Delivered / returned shipments are not "in transit", even if the status filter asks for them.
    assert run(rworld, "shipments_in_transit", status="DELIVERED")["total"] == 0
    assert run(rworld, "shipments_in_transit", status="RETURNED")["total"] == 0
    assert run(rworld, "shipments_in_transit", operation_type="PICKUP")["total"] == 0


def test_deliveries_and_failed_deliveries(rworld):
    deliveries = run(rworld, "deliveries")
    assert deliveries["total"] == 5
    assert deliveries["summary"]["by_result"] == {"DELIVERED": 3, "PARTIAL": 2}
    assert run(rworld, "deliveries", status="partial")["total"] == 2
    assert run(rworld, "deliveries", carrier_id=rworld["carriers"]["TRANS1"]["id"])["total"] == 3
    assert run(rworld, "deliveries", product_id=rworld["products"]["A3"])["total"] == 1
    assert run(rworld, "deliveries", customer_id=rworld["plata"])["total"] == 1
    # Attempts on 03-04: A2 second attempt (09:00) and A3 partial (17:00).
    day = run(rworld, "deliveries", date_from="2026-03-04", date_to="2026-03-04")
    assert sorted(col(day, "result")) == ["DELIVERED", "PARTIAL"]
    failed = run(rworld, "failed_deliveries")
    assert failed["total"] == 1 and failed["rows"][0]["failure_reason"] == "ABSENT"
    assert failed["summary"]["by_failure_reason"] == {"ABSENT": 1}
    assert run(rworld, "failed_deliveries", status="REFUSED")["total"] == 0
    assert run(rworld, "failed_deliveries", customer_id=rworld["plata"])["total"] == 0


def test_incidents_report(rworld):
    result = run(rworld, "incidents")
    assert result["total"] == 4 and result["summary"]["by_status"] == {"OPEN": 4}
    assert {r["type"] for r in result["rows"]} == {"Faltantes", "Mercadería dañada", "Demora"}
    # Created 03-03, 03-04, 03-05 (B) and 03-10.
    window = run(rworld, "incidents", date_from="2026-03-04", date_to="2026-03-05")
    assert window["total"] == 2
    assert run(rworld, "incidents", customer_id=rworld["plata"])["total"] == 1
    assert run(rworld, "incidents", status="closed")["total"] == 0
    assert run(rworld, "incidents", status="open", customer_id=rworld["andina"])["total"] == 3


def test_operational_times_hours_between_milestones(rworld):
    result = run(rworld, "operational_times")
    assert result["total"] == 7
    rows = {r["number"]: r for r in result["rows"]}
    expected = {
        "A1": ("3.00", "10.00"),
        "A2": ("5.00", "20.00"),
        "A3": ("7.00", None),  # returned: no delivery time
        "A4": ("9.00", None),
        "A5": ("11.00", None),
        "B1": ("4.00", "6.00"),
        "B2": ("8.00", None),
    }
    for key, (prep, deliv) in expected.items():
        row = rows[rworld["pipelines"][key]["shipment"]["number"]]
        assert row["prepared_to_dispatch_hours"] == prep, key
        assert row["dispatch_to_delivery_hours"] == deliv, key
    assert result["summary"]["prepared_to_dispatch_hours_avg"] == "6.71"
    assert result["summary"]["dispatch_to_delivery_hours_avg"] == "12.00"
    assert run(rworld, "operational_times", status="returned")["total"] == 1
    assert (
        run(rworld, "operational_times", carrier_id=rworld["carriers"]["TRANS1"]["id"])["total"]
        == 3
    )


# --------------------------------------------------------------------------- filters
def test_filters_not_applicable_are_ignored_and_reported(rworld):
    result = run(
        rworld,
        "stock_by_product",
        date_from="2026-03-01",
        carrier_id=rworld["carriers"]["TRANS1"]["id"],
        operation_type="DISPATCH",
        status="OPEN",
        customer_id=rworld["andina"],
    )
    assert result["filters_ignored"] == ["carrier_id", "date_from", "operation_type", "status"]
    assert result["filters_applied"] == {"customer_id": rworld["andina"]}
    assert result["total"] == 5  # the ignored filters did not reduce the rows
    unfiltered = run(rworld, "receipts", carrier_id=rworld["carriers"]["TRANS1"]["id"])
    assert unfiltered["total"] == 11 and unfiltered["filters_ignored"] == ["carrier_id"]


def test_filters_applied_are_echoed(rworld):
    result = run(
        rworld,
        "deliveries",
        date_from="2026-03-01",
        date_to="2026-03-31",
        status="partial",
        carrier_id=rworld["carriers"]["TRANS1"]["id"],
    )
    assert result["filters_applied"] == {
        "date_from": "2026-03-01",
        "date_to": "2026-03-31",
        "status": "partial",
        "carrier_id": rworld["carriers"]["TRANS1"]["id"],
    }
    assert result["filters_ignored"] == []
    assert result["total"] == 1  # A2's partial attempt (A3's one is on TRANS2)


@pytest.mark.parametrize(
    ("query", "code"),
    [
        ({"date_from": "2026-03-31", "date_to": "2026-03-01"}, "invalid_date_range"),
        ({"date_from": "2025-01-01", "date_to": "2026-01-02"}, "invalid_date_range"),
    ],
)
def test_invalid_date_range_on_reports(rworld, query, code):
    response = rworld["client"].get(
        f"{API}/reports/receipts", query_string=query, headers=rworld["admin"]
    )
    error = assert_error(response, 422, code)
    assert error["details"]
    # The export applies the same rule.
    export = rworld["client"].get(
        f"{API}/reports/receipts/export", query_string=query, headers=rworld["admin"]
    )
    assert_error(export, 422, code)


def test_range_of_366_days_is_accepted_and_367_is_not(rworld):
    run(rworld, "receipts", date_from="2025-01-01", date_to="2026-01-01")
    response = rworld["client"].get(
        f"{API}/reports/receipts",
        query_string={"date_from": "2025-01-01", "date_to": "2026-01-02"},
        headers=rworld["admin"],
    )
    error = assert_error(response, 422, "invalid_date_range")
    assert error["details"]["max_days"] == 366


def test_malformed_query_is_rejected(rworld):
    client, admin = rworld["client"], rworld["admin"]
    for query in (
        {"customer_id": "no-es-uuid"},
        {"warehouse_id": "123"},
        {"date_from": "13/03/2026"},
        {"page": "0"},
        {"page_size": "201"},
        {"page_size": "0"},
        {"unknown": "x"},
        {"status": ""},
    ):
        assert_error(client.get(f"{API}/reports/receipts", query_string=query, headers=admin), 422)


# --------------------------------------------------------------------------- pagination
def test_pagination_is_stable_and_complete(rworld):
    seen: list[str] = []
    for page, size in ((1, 5), (2, 5), (3, 5)):
        result = run(rworld, "receipts", page=page, page_size=5)
        assert result["total"] == 11 and result["page"] == page and result["page_size"] == 5
        assert len(result["rows"]) == size if page < 3 else len(result["rows"]) == 1
        seen += col(result, "number")
    assert len(seen) == len(set(seen)) == 11  # no row repeated or lost
    full = run(rworld, "receipts", page_size=200)
    assert col(full, "number") == seen  # same deterministic order
    assert run(rworld, "receipts", page=4, page_size=5)["rows"] == []
    # The summary always covers the whole result set, not only the page.
    page_one = run(rworld, "receipts", page=1, page_size=2)
    assert page_one["summary"]["received_quantity_total"] == "110.000"
    assert page_one["summary"]["total_rows"] == 11
