"""Etapa 10 -- permissions by role, customer isolation A/B (reports, indicators, portal) and the
portal documents (voided evidences and dispatch documents excluded, out-of-scope downloads 404)."""

from __future__ import annotations

import uuid
from decimal import Decimal

import pytest

from tests.helpers import assert_error
from tests.inventory_helpers import ok
from tests.reports_helpers import PERIOD
from tests.test_reports_data import ALL_CODES

API = "/api/v1"
INTERNAL_ONLY = {"stock_by_customer", "operational_times"}
SHARED = [c for c in ALL_CODES if c not in INTERNAL_ONLY]
NAME_A, NAME_B = "Distribuidora Andina", "Comercial del Plata"


def get(world, path, headers, **query):
    return world["client"].get(f"{API}{path}", query_string=query, headers=headers)


def endpoints(world):
    return [
        ("/reports", {}),
        ("/reports/receipts", {}),
        ("/reports/receipts/export", {}),
        ("/indicators", {}),
        ("/portal/overview", {"customer_id": world["andina"]}),
        ("/portal/documents", {"customer_id": world["andina"]}),
        (f"/portal/documents/receipt_evidence/{world['receipt_evidence_a']}/download", {}),
    ]


# --------------------------------------------------------------------------- authentication
def test_everything_requires_authentication(rworld):
    for path, query in endpoints(rworld):
        assert_error(rworld["client"].get(f"{API}{path}", query_string=query), 401)


# --------------------------------------------------------------------------- permissions
def test_user_without_report_permissions_gets_403_everywhere(rworld):
    for key in ("h_nothing", "h_operator", "h_carrier"):
        for path, query in endpoints(rworld):
            assert_error(get(rworld, path, rworld[key], **query), 403, "forbidden")


def test_read_without_export_can_read_but_not_export(rworld):
    reader = rworld["h_reader"]
    assert len(ok(get(rworld, "/reports", reader))) == 14
    ok(get(rworld, "/reports/receipts", reader))
    ok(get(rworld, "/indicators", reader))
    ok(get(rworld, "/portal/overview", reader, customer_id=rworld["andina"]))
    for fmt in ("csv", "xlsx"):
        assert_error(get(rworld, "/reports/receipts/export", reader, format=fmt), 403, "forbidden")
    # Nothing is registered by a refused export.
    from tests.reports_helpers import fetch

    assert not [
        r
        for r in fetch(rworld["app"], "SELECT user_id FROM report_exports")
        if str(r["user_id"])
        == str(
            fetch(rworld["app"], "SELECT id FROM users WHERE email = 'lector@trace.local'")[0]["id"]
        )
    ]


def test_export_permission_alone_does_not_open_the_read_endpoints(rworld):
    only = rworld["h_exporter_only"]
    for path in ("/reports", "/reports/receipts", "/indicators"):
        assert_error(get(rworld, path, only), 403, "forbidden")
    assert_error(get(rworld, "/portal/overview", only, customer_id=rworld["andina"]), 403)


def test_carrier_user_is_refused_even_with_report_permissions(rworld):
    carrier = rworld["h_carrier_reports"]
    for path, query in endpoints(rworld):
        assert_error(get(rworld, path, carrier, **query), 403)
    for code in ALL_CODES:
        assert get(rworld, f"/reports/{code}", carrier).status_code == 403
    assert get(rworld, "/reports/receipts/export", carrier, format="xlsx").status_code == 403


def test_auditor_can_read_and_export(rworld):
    auditor = rworld["h_audit"]
    assert len(ok(get(rworld, "/reports", auditor))) == 14
    assert get(rworld, "/reports/receipts/export", auditor).status_code == 200


# --------------------------------------------------------------------------- external users
def test_external_catalog_hides_internal_reports(rworld):
    items = ok(get(rworld, "/reports", rworld["h_andina"]))
    assert {i["code"] for i in items} == set(SHARED)
    assert all(i["audience"] == "both" for i in items)


@pytest.mark.parametrize("code", sorted(INTERNAL_ONLY))
def test_external_user_cannot_run_or_export_internal_reports(rworld, code):
    for suffix in ("", "/export"):
        error = assert_error(
            get(rworld, f"/reports/{code}{suffix}", rworld["h_andina"]),
            403,
            "internal_user_required",
        )
        assert error["message"]
    # The same reports are fine for an internal user.
    ok(get(rworld, f"/reports/{code}", rworld["admin"]))


def test_external_user_cannot_name_another_customer(rworld):
    a, b = rworld["h_andina"], rworld["h_plata"]
    for path in ("/reports/receipts", "/reports/receipts/export", "/indicators"):
        assert_error(
            get(rworld, path, a, customer_id=rworld["plata"]), 403, "customer_scope_violation"
        )
        assert_error(
            get(rworld, path, b, customer_id=rworld["andina"]), 403, "customer_scope_violation"
        )
    for path in ("/portal/overview", "/portal/documents"):
        assert_error(
            get(rworld, path, a, customer_id=rworld["plata"]), 403, "customer_scope_violation"
        )
    # Naming itself is fine.
    assert get(rworld, "/reports/receipts", a, customer_id=rworld["andina"]).status_code == 200


@pytest.mark.parametrize("code", SHARED)
def test_reports_are_isolated_between_customers(rworld, code):
    for headers, own, other_name in (
        (rworld["h_andina"], rworld["andina"], NAME_B),
        (rworld["h_plata"], rworld["plata"], NAME_A),
    ):
        external = ok(get(rworld, f"/reports/{code}", headers, page_size=200))
        reference = ok(
            get(rworld, f"/reports/{code}", rworld["admin"], customer_id=own, page_size=200)
        )
        assert external["total"] == reference["total"]
        assert external["rows"] == reference["rows"]
        assert external["summary"] == reference["summary"]
        assert other_name not in str(external["rows"])
        assert external["filters_applied"] == {"customer_id": own}
        # Exports (CSV and XLSX) carry no row of the other customer either.
        csv_response = get(rworld, f"/reports/{code}/export", headers)
        assert csv_response.status_code == 200 and other_name.encode() not in csv_response.data
    # Together the two customers add up to what the internal user sees for everybody.
    everything = ok(get(rworld, f"/reports/{code}", rworld["admin"]))
    parts = [
        ok(get(rworld, f"/reports/{code}", h, page_size=200))["total"]
        for h in (rworld["h_andina"], rworld["h_plata"])
    ]
    assert sum(parts) == everything["total"]


def test_isolation_holds_with_other_filters_and_pagination(rworld):
    # Hostile filters cannot widen the scope: a foreign product or warehouse only narrows it.
    a = rworld["h_andina"]
    foreign_product = rworld["products"]["B1"]
    assert ok(get(rworld, "/reports/receipts", a, product_id=foreign_product))["total"] == 0
    assert (
        ok(get(rworld, "/reports/stock_by_product", a, product_id=rworld["b_stock_product"]["id"]))[
            "total"
        ]
        == 0
    )
    assert ok(get(rworld, "/reports/deliveries", a, product_id=foreign_product))["total"] == 0
    assert (
        ok(get(rworld, "/reports/receipts", a, page=1, page_size=1))["summary"][
            "received_quantity_total"
        ]
        == "67.000"
    )  # Andina only: 5 x 10 (pipelines) + 11 (scenario) + 6 (pending order stock)


def test_indicators_are_isolated(rworld):
    a = {i["code"]: i for i in ok(get(rworld, "/indicators", rworld["h_andina"], **PERIOD))}
    b = {i["code"]: i for i in ok(get(rworld, "/indicators", rworld["h_plata"], **PERIOD))}
    assert (a["avg_delivery_time"]["value"], a["avg_delivery_time"]["sample_size"]) == (15.0, 2)
    assert (b["avg_delivery_time"]["value"], b["avg_delivery_time"]["sample_size"]) == (6.0, 1)
    assert (
        a["delivery_success_rate"]["value"] == 66.67
        and b["delivery_success_rate"]["value"] == 100.0
    )
    assert a["incidents_by_period"]["breakdown"] == {"Faltantes": 2, "Mercadería dañada": 1}
    assert b["incidents_by_period"]["breakdown"] == {"Demora": 1}
    # A customer without any data in the period sees "no sample", not the other customer's data.
    nothing = ok(
        get(rworld, "/indicators", rworld["h_plata"], date_from="2026-03-10", date_to="2026-03-31")
    )
    assert all(not i["available"] for i in nothing if i["code"] != "inventory_accuracy")


# --------------------------------------------------------------------------- scoped internal user
def test_internal_user_scoped_to_one_customer(rworld):
    scoped = rworld["h_scoped_andina"]
    by_customer = ok(get(rworld, "/reports/stock_by_customer", scoped))
    assert [r["customer"] for r in by_customer["rows"]] == ["Distribuidora Andina S.A."]
    assert ok(get(rworld, "/reports/receipts", scoped))["total"] == 7
    assert_error(
        get(rworld, "/reports/receipts", scoped, customer_id=rworld["plata"]),
        403,
        "customer_scope_violation",
    )
    assert_error(
        get(rworld, "/reports/receipts/export", scoped, customer_id=rworld["plata"]),
        403,
        "customer_scope_violation",
    )
    assert_error(
        get(rworld, "/indicators", scoped, customer_id=rworld["plata"]),
        403,
        "customer_scope_violation",
    )
    # Indicators without a customer only cover the scope (Andina), not everybody.
    items = {i["code"]: i for i in ok(get(rworld, "/indicators", scoped, **PERIOD))}
    assert items["avg_delivery_time"]["value"] == 15.0
    assert items["delivery_success_rate"]["value"] == 66.67
    # Portal: explicit customer, inside the scope only.
    assert get(rworld, "/portal/overview", scoped, customer_id=rworld["andina"]).status_code == 200
    assert_error(
        get(rworld, "/portal/overview", scoped, customer_id=rworld["plata"]),
        403,
        "customer_scope_violation",
    )
    assert_error(
        get(rworld, "/portal/documents", scoped, customer_id=rworld["plata"]),
        403,
        "customer_scope_violation",
    )


# --------------------------------------------------------------------------- portal overview
def test_portal_overview_exact_counters(rworld):
    a = ok(get(rworld, "/portal/overview", rworld["h_andina"]))
    assert a["stock"] == {
        "on_hand": "30.000",
        "available": "8.000",
        "reserved": "6.000",
        "blocked": "3.000",
        "inspection": "13.000",
    }
    assert (a["open_orders"], a["shipments_in_transit"], a["open_incidents"]) == (1, 2, 3)
    deliveries = a["recent_deliveries"]
    assert [d["result"] for d in deliveries] == ["PARTIAL", "DELIVERED", "PARTIAL", "DELIVERED"]
    assert [d["delivered_at"][:13] for d in deliveries] == [
        "2026-03-04T17", "2026-03-04T09", "2026-03-03T14", "2026-03-02T21",
    ]  # fmt: skip
    b = ok(get(rworld, "/portal/overview", rworld["h_plata"]))
    assert b["stock"] == {
        "on_hand": "23.000",
        "available": "21.000",
        "reserved": "2.000",
        "blocked": "0.000",
        "inspection": "0.000",
    }
    assert (b["open_orders"], b["shipments_in_transit"], b["open_incidents"]) == (1, 1, 1)
    assert len(b["recent_deliveries"]) == 1
    assert (
        b["recent_deliveries"][0]["shipment_number"]
        == rworld["pipelines"]["B1"]["shipment"]["number"]
    )
    assert Decimal(a["stock"]["on_hand"]) + Decimal(b["stock"]["on_hand"]) == 53


def test_portal_overview_internal_users_need_an_explicit_customer(rworld):
    assert_error(get(rworld, "/portal/overview", rworld["admin"]), 422)
    assert_error(get(rworld, "/portal/documents", rworld["admin"]), 422)
    ok(get(rworld, "/portal/overview", rworld["admin"], customer_id=rworld["plata"]))
    assert_error(get(rworld, "/portal/overview", rworld["admin"], customer_id="no-uuid"), 422)


# --------------------------------------------------------------------------- portal documents
def listing(world, headers, **query):
    return ok(get(world, "/portal/documents", headers, **query))


def test_portal_documents_exclude_voided_evidence_and_dispatch_documents(rworld):
    result = listing(rworld, rworld["h_andina"], page_size=200)
    assert result["total"] == 7
    by_kind: dict[str, set[str]] = {}
    for item in result["items"]:
        by_kind.setdefault(item["kind"], set()).add(item["id"])
        assert {
            "kind",
            "id",
            "file_name",
            "content_type",
            "size_bytes",
            "created_at",
            "reference",
        } <= set(item)
    assert by_kind == {
        "request_attachment": {rworld["request_attachment_a"]},
        "receipt_evidence": {rworld["receipt_evidence_a"]},
        "incident_evidence": {rworld["incident_evidence"]["kept"]},
        "delivery_evidence": set(rworld["delivery_evidences_a"]),
    }
    assert len(by_kind["delivery_evidence"]) == 4
    everything = {i["id"] for i in result["items"]}
    assert rworld["voided_delivery_evidence"] not in everything
    assert rworld["incident_evidence"]["voided"] not in everything
    assert rworld["dispatch_document"] not in everything
    # Newest first.
    created = [i["created_at"] for i in result["items"]]
    assert created == sorted(created, reverse=True)
    b = listing(rworld, rworld["h_plata"], page_size=200)
    assert b["total"] == 3
    assert {i["id"] for i in b["items"]} == {
        rworld["receipt_evidence_b"],
        rworld["b_incident_evidence"],
        *rworld["delivery_evidences_b"],
    }
    assert everything.isdisjoint(i["id"] for i in b["items"])


def test_portal_documents_filter_and_paginate(rworld):
    only = listing(rworld, rworld["h_andina"], kind="delivery_evidence")
    assert only["total"] == 4 and {i["kind"] for i in only["items"]} == {"delivery_evidence"}
    assert all(i["reference"].startswith("ENV-") for i in only["items"])
    assert listing(rworld, rworld["h_andina"], kind="incident_evidence")["total"] == 1
    seen = []
    for page in (1, 2, 3):
        result = listing(rworld, rworld["h_andina"], page=page, page_size=3)
        assert result["total"] == 7 and result["pages"] == 3 and result["page_size"] == 3
        seen += [i["id"] for i in result["items"]]
    assert len(seen) == len(set(seen)) == 7
    assert listing(rworld, rworld["h_andina"], page=9, page_size=3)["items"] == []
    for bad in ({"kind": "dispatch_document"}, {"kind": "otro"}, {"page": 0}, {"page_size": 201}):
        assert_error(get(rworld, "/portal/documents", rworld["h_andina"], **bad), 422)
    # An internal user lists a customer's documents explicitly.
    assert listing(rworld, rworld["admin"], customer_id=rworld["plata"])["total"] == 3


def download(world, headers, kind, document_id):
    return world["client"].get(
        f"{API}/portal/documents/{kind}/{document_id}/download", headers=headers
    )


def test_portal_download_own_document(rworld):
    response = download(
        rworld, rworld["h_andina"], "receipt_evidence", rworld["receipt_evidence_a"]
    )
    assert response.status_code == 200
    assert response.data.startswith(b"%PDF-")
    assert response.headers["Content-Type"] == "application/pdf"
    assert "attachment" in response.headers["Content-Disposition"]
    assert "remito.pdf" in response.headers["Content-Disposition"]
    assert response.headers["Cache-Control"] == "private, no-store"
    assert response.headers["X-Content-Type-Options"] == "nosniff"
    assert "sandbox" in response.headers["Content-Security-Policy"]
    for kind, document_id in (
        ("request_attachment", rworld["request_attachment_a"]),
        ("incident_evidence", rworld["incident_evidence"]["kept"]),
        ("delivery_evidence", rworld["delivery_evidences_a"][0]),
    ):
        assert download(rworld, rworld["h_andina"], kind, document_id).status_code == 200


def test_portal_download_out_of_scope_is_404(rworld):
    a, b = rworld["h_andina"], rworld["h_plata"]
    foreign = [
        ("receipt_evidence", rworld["receipt_evidence_b"]),
        ("incident_evidence", rworld["b_incident_evidence"]),
        ("delivery_evidence", rworld["delivery_evidences_b"][0]),
    ]
    for kind, document_id in foreign:
        assert_error(download(rworld, a, kind, document_id), 404, "not_found")
    # ... and the other way round.
    for kind, document_id in (
        ("receipt_evidence", rworld["receipt_evidence_a"]),
        ("request_attachment", rworld["request_attachment_a"]),
        ("delivery_evidence", rworld["delivery_evidences_a"][0]),
    ):
        assert_error(download(rworld, b, kind, document_id), 404, "not_found")
    # Same id under the wrong kind, an unknown kind and an unknown id are all 404.
    assert_error(download(rworld, a, "delivery_evidence", rworld["receipt_evidence_a"]), 404)
    assert_error(download(rworld, a, "otro", rworld["receipt_evidence_a"]), 404)
    assert_error(download(rworld, a, "receipt_evidence", uuid.uuid4()), 404)
    # The 404 is identical for "foreign" and "does not exist" (no information leak).
    missing = download(rworld, a, "receipt_evidence", uuid.uuid4()).get_json()
    other = download(rworld, a, "receipt_evidence", rworld["receipt_evidence_b"]).get_json()
    assert missing["error"]["code"] == other["error"]["code"]
    assert missing["error"]["message"] == other["error"]["message"]


def test_portal_download_voided_and_dispatch_documents_are_404(rworld):
    a = rworld["h_andina"]
    assert_error(download(rworld, a, "delivery_evidence", rworld["voided_delivery_evidence"]), 404)
    assert_error(
        download(rworld, a, "incident_evidence", rworld["incident_evidence"]["voided"]), 404
    )
    # Even the internal administrator cannot fetch a voided evidence through the portal.
    assert_error(
        download(
            rworld, rworld["admin"], "incident_evidence", rworld["incident_evidence"]["voided"]
        ),
        404,
    )
    for kind in ("dispatch_document", "dispatch", "document"):
        for headers in (a, rworld["admin"]):
            assert_error(download(rworld, headers, kind, rworld["dispatch_document"]), 404)


def test_portal_download_internal_scope(rworld):
    admin, scoped = rworld["admin"], rworld["h_scoped_andina"]
    assert (
        download(rworld, admin, "receipt_evidence", rworld["receipt_evidence_b"]).status_code == 200
    )
    assert (
        download(rworld, scoped, "receipt_evidence", rworld["receipt_evidence_a"]).status_code
        == 200
    )
    assert_error(
        download(rworld, scoped, "receipt_evidence", rworld["receipt_evidence_b"]), 404, "not_found"
    )
    assert_error(
        download(rworld, rworld["h_nothing"], "receipt_evidence", rworld["receipt_evidence_a"]), 403
    )
    assert_error(
        download(
            rworld, rworld["h_carrier_reports"], "receipt_evidence", rworld["receipt_evidence_a"]
        ),
        403,
    )
