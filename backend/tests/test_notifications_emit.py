"""Outbox emission (Etapa 11): every business hook inserts its event in the same transaction as the
fact, with exact, minimal payloads and idempotent dedupe keys.

Read-only over the module-scoped ``world`` dataset (receipts with a discrepancy, picked order, two
shipments, deliveries and incidents of Andina plus one receipt of Plata)."""

from __future__ import annotations

import json

import pytest

from app.modules.notifications.models import EVENT_TYPES
from tests.notifications_helpers import db_rows, outbox


def _by_entity(app, event_type: str) -> dict[str, dict]:
    return {str(row["entity_id"]): row for row in outbox(app, event_type)}


def test_receipt_confirmed_for_every_receipt_with_exact_payload(world):
    rows = _by_entity(world["app"], "receipt.confirmed")
    # r1..r3 and rP plus the stocking receipt of the picked order.
    assert {world["r1"], world["r2"], world["r3"], world["rP"]} < set(rows)
    assert len(rows) == 5
    first = rows[world["r1"]]
    assert first["customer_id"] == world["andina"] and first["entity_type"] == "receipt"
    assert first["processed_at"] is None
    assert first["payload"] == {
        "receipt_id": world["r1"],
        "number": "RCP-000001",
        "receipt_order_number": "REC-000001",
        "order_status": "PARTIALLY_RECEIVED",
        "discrepancies": 1,
    }
    assert first["dedupe_key"] == f"receipt.confirmed:receipt:{world['r1']}"
    assert rows[world["r2"]]["payload"]["order_status"] == "RECEIVED"
    assert rows[world["r2"]]["payload"]["discrepancies"] == 0
    assert rows[world["rP"]]["customer_id"] == world["plata"]


def test_receipt_discrepancy_only_for_the_receipt_that_has_them(world):
    rows = _by_entity(world["app"], "receipt.discrepancy")
    assert set(rows) == {world["r1"]}
    assert rows[world["r1"]]["customer_id"] == world["andina"]
    assert rows[world["r1"]]["payload"]["discrepancies"] == 1
    # The count of the payload is the real number of discrepancy rows of that receipt.
    real = db_rows(
        world["app"],
        "SELECT count(*) AS n FROM receipt_discrepancies WHERE receipt_id = :r",
        r=world["r1"],
    )[0]["n"]
    assert real == rows[world["r1"]]["payload"]["discrepancies"]


def test_order_approved_and_picked_payloads(world):
    approved = outbox(world["app"], "order.approved")
    assert len(approved) == 1
    request_id = approved[0]["payload"]["request_id"]
    assert approved[0]["entity_type"] == "operation_request"
    assert str(approved[0]["entity_id"]) == request_id
    assert approved[0]["payload"] == {
        "request_id": request_id,
        "number": "SOL-000001",
        "version": 1,
    }
    assert approved[0]["dedupe_key"] == f"order.approved:operation_request:{request_id}:1"

    picked = outbox(world["app"], "order.picked")
    assert len(picked) == 1
    assert picked[0]["entity_type"] == "picking_order"
    assert picked[0]["customer_id"] == world["andina"]
    assert picked[0]["payload"]["order_id"] == world["order"]
    assert picked[0]["payload"]["order_status"] == "PICKED"
    assert picked[0]["payload"]["number"] == "PICK-000001"


def test_shipment_dispatched_one_event_per_shipment(world):
    rows = _by_entity(world["app"], "shipment.dispatched")
    assert set(rows) == {world["shipA"], world["shipB"]}
    a = rows[world["shipA"]]
    assert a["entity_type"] == "shipment" and a["customer_id"] == world["andina"]
    assert (
        a["payload"]["status"] == "DISPATCHED" and a["payload"]["dispatch_number"] == "DSP-000001"
    )
    assert a["payload"]["number"] == "ENV-000001"
    assert a["payload"]["tracking_code"].startswith("TRC")
    assert rows[world["shipB"]]["payload"]["dispatch_number"] == "DSP-000002"


def test_shipment_status_changes_are_one_event_per_change_with_previous_status(world):
    changes = outbox(world["app"], "shipment.status_changed")
    seen = [
        (str(r["entity_id"]), r["payload"]["previous_status"], r["payload"]["status"])
        for r in changes
    ]
    assert seen == [
        (world["shipA"], "DISPATCHED", "IN_TRANSIT"),
        (world["shipA"], "IN_TRANSIT", "OUT_FOR_DELIVERY"),
        (world["shipB"], "DISPATCHED", "IN_TRANSIT"),
        (world["shipB"], "IN_TRANSIT", "OUT_FOR_DELIVERY"),
        (world["shipB"], "FAILED_DELIVERY", "RETURNED"),
    ]
    # Each change has its own dedupe key (the tracking event id), so none collapses another.
    assert len({r["dedupe_key"] for r in changes}) == len(changes)
    assert all(r["customer_id"] == world["andina"] for r in changes)


def test_delivery_recorded_one_event_per_attempt_with_result(world):
    rows = outbox(world["app"], "delivery.recorded")
    results = [(r["payload"]["shipment_number"], r["payload"]["result"]) for r in rows]
    assert results == [
        ("ENV-000001", "FAILED"),
        ("ENV-000001", "DELIVERED"),
        ("ENV-000002", "FAILED"),
    ]
    delivered = rows[1]
    assert delivered["entity_type"] == "delivery_attempt"
    assert delivered["payload"]["status"] == "DELIVERED"
    assert delivered["payload"]["shipment_id"] == world["shipA"]


def test_incident_opened_for_each_incident(world):
    rows = _by_entity(world["app"], "incident.opened")
    assert set(rows) == {world["inc1"], world["inc2"]}
    assert rows[world["inc1"]]["payload"] == {
        "incident_id": world["inc1"],
        "number": "INC-000001",
        "priority": "NORMAL",
        "status": "OPEN",
    }
    assert rows[world["inc2"]]["payload"]["priority"] == "HIGH"
    assert all(r["customer_id"] == world["andina"] for r in rows.values())


def test_no_event_type_outside_the_catalog_and_unprocessed_until_dispatched(world):
    rows = outbox(world["app"])
    assert {r["event_type"] for r in rows} <= set(EVENT_TYPES)
    assert all(r["processed_at"] is None for r in rows)
    keys = [r["dedupe_key"] for r in rows]
    assert len(keys) == len(set(keys))


def test_payloads_never_carry_data_of_the_other_customer(world):
    """Andina events only mention Andina ids/numbers and vice-versa; no free text, no emails."""
    plata_ids = {world["plata"], world["rP"], world["roP"]}
    for row in outbox(world["app"], customer_id=world["andina"]):
        blob = json.dumps(row["payload"])
        assert not any(str(pid) in blob for pid in plata_ids), row
        assert "@" not in blob
    plata_rows = outbox(world["app"], customer_id=world["plata"])
    assert [r["event_type"] for r in plata_rows] == ["receipt.confirmed"]
    assert str(plata_rows[0]["entity_id"]) == world["rP"]
    blob = json.dumps(plata_rows[0]["payload"])
    assert str(world["andina"]) not in blob and world["r1"] not in blob


@pytest.mark.parametrize(
    "column",
    ["event_type", "entity_type", "dedupe_key"],
)
def test_outbox_rows_are_complete(world, column):
    assert all(row[column] for row in outbox(world["app"]))
