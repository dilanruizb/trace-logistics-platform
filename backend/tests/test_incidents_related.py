"""Etapa 8 — related operation (one per incident, same customer, inside the caller's scope),
product / lot / serial / quantity coherence, compensation references, list filters by related
operation, and the guarantee that an incident never modifies confirmed operations."""

from __future__ import annotations

import uuid

import pytest
import sqlalchemy as sa

from app.extensions import db
from tests.helpers import assert_error, mongo_events
from tests.incidents_helpers import (
    API,
    advance,
    build_world,
    close,
    create,
    detail,
    new_incident,
    ok,
    resolve,
    timeline,
    transition,
)
from tests.inventory_helpers import balances, check_consistency, movements, table_counts

pytestmark = pytest.mark.usefixtures("demo_data", "inventory_consistent")

RELATED_KEYS = {
    "RECEIPT_ORDER": "receipt_order",
    "RECEIPT": "receipt",
    "RECEIPT_DISCREPANCY": "discrepancy",
    "ORDER": "order",
    "PICKING_ORDER": "picking_order",
    "SHIPMENT": "shipment",
    "DELIVERY_ATTEMPT": "delivery_attempt",
    "DISPATCH": "dispatch",
}


@pytest.fixture
def world(app, client, inc, demo_data):
    return build_world(app, client, inc, demo_data)


def _related(kind: str, world) -> dict:
    return {"type": kind, "id": str(world[RELATED_KEYS[kind]])}


# --------------------------------------------------------------------------- every type
@pytest.mark.parametrize("kind", list(RELATED_KEYS))
def test_related_operation_of_each_type(client, inc, itypes, world, kind):
    admin = inc["admin"]
    related = _related(kind, world)

    created = new_incident(client, admin, itypes["DELAY"]["id"], inc["andina"], related=related)

    assert created["related"]["type"] == kind and created["related"]["id"] == related["id"]
    assert created["related"]["number"] is not None or kind in ("RECEIPT_DISCREPANCY",)
    assert created["customer_id"] == inc["andina"]
    assert created["warehouse_id"] == world["env"]["wid"] or kind in ("RECEIPT_ORDER",)
    assert detail(client, admin, created["id"])["related"] == created["related"]
    # Filter of the listing by that operation.
    listed = ok(
        client.get(
            f"{API}/incidents",
            query_string={"related_type": kind, "related_id": related["id"]},
            headers=admin,
        )
    )
    assert [i["id"] for i in listed["items"]] == [created["id"]]
    by_type_only = ok(
        client.get(f"{API}/incidents", query_string={"related_type": kind}, headers=admin)
    )
    assert [i["id"] for i in by_type_only["items"]] == [created["id"]]
    # The related reference is part of the creation audit event.
    event = list(mongo_events("incident_created"))[-1]
    assert event["payload"]["related"]["type"] == kind


@pytest.mark.parametrize("kind", list(RELATED_KEYS))
def test_related_operation_of_another_customer_is_rejected(client, inc, itypes, world, kind):
    """An Andina operation cannot be attached to a Plata incident (and nothing is written)."""
    r = create(
        client,
        inc["admin"],
        itypes["DELAY"]["id"],
        inc["plata"],
        related=_related(kind, world),
    )

    error = assert_error(r, 422, "invalid_related_reference")
    assert "related" in str(error["details"])
    assert ok(client.get(f"{API}/incidents", headers=inc["admin"]))["items"] == []


@pytest.mark.parametrize("kind", list(RELATED_KEYS))
def test_related_operation_that_does_not_exist(client, inc, itypes, kind):
    r = create(
        client,
        inc["admin"],
        itypes["DELAY"]["id"],
        inc["andina"],
        related={"type": kind, "id": str(uuid.uuid4())},
    )

    assert_error(r, 422, "invalid_related_reference")


@pytest.mark.parametrize(
    "related",
    [
        {"type": "BOGUS", "id": "00000000-0000-4000-8000-000000000001"},
        {"type": "ORDER"},
        {"id": "00000000-0000-4000-8000-000000000001"},
        {"type": "ORDER", "id": "not-a-uuid"},
        {"type": "ORDER", "id": "00000000-0000-4000-8000-000000000001", "extra": 1},
    ],
)
def test_related_payload_validation(client, inc, itypes, related):
    r = create(client, inc["admin"], itypes["DELAY"]["id"], inc["andina"], related=related)

    assert_error(r, 422, "validation_error")


def test_at_most_one_related_operation(app, client, inc, itypes, world):
    """The API takes one ``related``; the individual FK columns are not accepted, and the
    database refuses a row with two of them (CHECK ``ck_incidents_single_related``)."""
    for extra in (
        {"order_id": world["order"]},
        {"shipment_id": world["shipment"]},
        {"related": _related("ORDER", world), "shipment_id": world["shipment"]},
        {"related": [_related("ORDER", world), _related("SHIPMENT", world)]},
    ):
        r = create(client, inc["admin"], itypes["DELAY"]["id"], inc["andina"], **extra)
        assert_error(r, 422, "validation_error")

    with app.app_context():
        with pytest.raises(sa.exc.IntegrityError) as excinfo:
            db.session.execute(
                sa.text(
                    "INSERT INTO incidents (id, type_id, customer_id, title, description, "
                    "priority, status, occurred_at, reporter_id, reopened_count, order_id, "
                    "shipment_id) "
                    "VALUES (gen_random_uuid(), :t, :c, 'x', 'y', 'LOW', 'OPEN', now(), :u, 0, "
                    ":o, :s)"
                ),
                {
                    "t": itypes["DELAY"]["id"],
                    "c": inc["andina"],
                    "u": inc["admin_id"],
                    "o": world["order"],
                    "s": world["shipment"],
                },
            )
        assert excinfo.value.orig.diag.constraint_name == "ck_incidents_single_related"
        db.session.rollback()
        db.session.remove()


def test_related_operation_and_item_are_immutable_in_the_database(app, client, inc, itypes, world):
    created = new_incident(
        client,
        inc["admin"],
        itypes["DELAY"]["id"],
        inc["andina"],
        related=_related("ORDER", world),
        product_id=world["product"],
        quantity="2",
    )
    for sql in (
        "UPDATE incidents SET order_id = NULL WHERE id = :i",
        "UPDATE incidents SET shipment_id = :s WHERE id = :i",
        "UPDATE incidents SET quantity = 9 WHERE id = :i",
        "UPDATE incidents SET product_id = NULL WHERE id = :i",
    ):
        with app.app_context():
            with pytest.raises(sa.exc.IntegrityError) as excinfo:
                db.session.execute(sa.text(sql), {"i": created["id"], "s": world["shipment"]})
            assert excinfo.value.orig.diag.constraint_name == "trg_incidents_identity_immutable"
            db.session.rollback()
            db.session.remove()


def test_dispatch_must_contain_a_shipment_of_the_customer(app, client, inc, itypes, world):
    """Even through SQL: a dispatch without shipments of the incident customer is refused."""
    with app.app_context():
        with pytest.raises(sa.exc.IntegrityError) as excinfo:
            db.session.execute(
                sa.text(
                    "INSERT INTO incidents (id, type_id, customer_id, title, description, "
                    "priority, status, occurred_at, reporter_id, reopened_count, dispatch_id) "
                    "VALUES (gen_random_uuid(), :t, :c, 'x', 'y', 'LOW', 'OPEN', now(), :u, 0, :d)"
                ),
                {
                    "t": itypes["DELAY"]["id"],
                    "c": inc["plata"],
                    "u": inc["admin_id"],
                    "d": world["dispatch"],
                },
            )
        # The composite ownership FK or the dispatch trigger refuses it.
        assert excinfo.value.orig.diag.constraint_name in (
            "trg_incidents_dispatch_customer",
            "fk_incidents_dispatch_owner",
        ), excinfo.value.orig.diag.constraint_name
        db.session.rollback()
        db.session.remove()


# --------------------------------------------------------------------------- scope
def test_customer_user_related_scope(client, inc, itypes, world):
    ca, cp = inc["ca"], inc["cp"]
    # Own operations: allowed for the modules the customer can read.
    for kind in (
        "RECEIPT_ORDER",
        "RECEIPT",
        "RECEIPT_DISCREPANCY",
        "ORDER",
        "SHIPMENT",
        "DELIVERY_ATTEMPT",
    ):
        r = create(client, ca, itypes["DELAY"]["id"], related=_related(kind, world))
        assert r.status_code == 201, (kind, r.get_json())
    # Modules a customer cannot read: picking, dispatches.
    for kind in ("PICKING_ORDER", "DISPATCH"):
        assert_error(
            create(client, ca, itypes["DELAY"]["id"], related=_related(kind, world)),
            422,
            "invalid_related_reference",
        )
    # Another customer's operation (Andina's order seen by Plata).
    for kind in RELATED_KEYS:
        assert_error(
            create(client, cp, itypes["DELAY"]["id"], related=_related(kind, world)),
            422,
            "invalid_related_reference",
        )


def test_internal_user_without_module_permission_cannot_relate_it(
    client, inc, itypes, world, make_user
):
    """A user with incidents.create and the customer scope but no ``orders.read`` /
    ``shipments.read`` cannot point at those modules."""
    _, headers = make_user(
        "solo-incidencias@trace.local",
        permissions=["incidents.read", "incidents.create", "customers.read"],
        role_scope=inc["andina"],
    )

    for kind in ("ORDER", "SHIPMENT", "RECEIPT", "DISPATCH", "DELIVERY_ATTEMPT"):
        assert_error(
            create(
                client, headers, itypes["DELAY"]["id"], inc["andina"], related=_related(kind, world)
            ),
            422,
            "invalid_related_reference",
        )
    assert create(client, headers, itypes["DELAY"]["id"], inc["andina"]).status_code == 201


def test_scoped_dispatcher_reaches_only_its_customer(client, inc, itypes, world):
    disp = inc["disp"]  # DISPATCH_OPERATOR scoped to Andina
    created = new_incident(
        client,
        disp,
        itypes["DISPATCH_ERROR"]["id"],
        inc["andina"],
        related=_related("DISPATCH", world),
    )
    assert created["related"]["type"] == "DISPATCH"
    assert_error(
        create(client, disp, itypes["DELAY"]["id"], inc["plata"], related=_related("ORDER", world)),
        403,
    )


# --------------------------------------------------------------------------- product / lot / serial
def test_product_lot_serial_quantity_coherence(client, inc, itypes, world):
    admin = inc["admin"]
    base = (client, admin, itypes["SHORTAGE"]["id"], inc["andina"])

    full = new_incident(*base, product_id=world["product"], lot_id=world["lot"], quantity="3.5")
    assert full["product_id"] == world["product"] and full["lot_id"] == world["lot"]
    assert full["quantity"] == "3.500"
    assert full["lot_code"] == "INC-L1" and full["product_sku"] == "INC-LOT"

    serial = new_incident(*base, product_id=world["serial_product"], serial_id=world["serial"])
    assert serial["serial_id"] == world["serial"] and serial["serial_number"] == "INC-S1"
    assert serial["quantity"] is None

    only_product = new_incident(*base, product_id=world["plain_product"])
    assert only_product["lot_id"] is None and only_product["quantity"] is None

    invalid = [
        {"lot_id": world["lot"]},  # lot without product
        {"serial_id": world["serial"]},
        {"quantity": "2"},  # quantity without product
        {"product_id": world["product"], "lot_id": world["serial"]},  # not a lot
        {"product_id": world["plain_product"], "lot_id": world["lot"]},  # lot of another product
        {"product_id": world["product"], "serial_id": world["serial"]},  # serial of another product
        {"product_id": world["plata_product"]},  # product of another customer
        {"product_id": str(uuid.uuid4())},
        {"product_id": world["product"], "quantity": "0"},
        {"product_id": world["product"], "quantity": "-1"},
        {"product_id": world["product"], "quantity": "abc"},
    ]
    for extra in invalid:
        response = create(*base[:1], base[1], base[2], base[3], **extra)
        assert response.status_code == 422, (extra, response.get_json())
        assert response.get_json()["error"]["code"] == "validation_error", extra
    # Nothing was created by the rejected requests.
    assert ok(client.get(f"{API}/incidents", headers=admin))["total"] == 3


def test_product_lot_checks_in_the_database(app, client, inc, itypes, world):
    base = {"t": itypes["DELAY"]["id"], "c": inc["andina"], "u": inc["admin_id"]}
    insert = (
        "INSERT INTO incidents (id, type_id, customer_id, title, description, priority, status, "
        "occurred_at, reporter_id, reopened_count, {cols}) VALUES (gen_random_uuid(), :t, :c, "
        "'x', 'y', 'LOW', 'OPEN', now(), :u, 0, {vals})"
    )
    cases = [
        ("lot_id", ":l", {"l": world["lot"]}, "ck_incidents_lot_requires_product"),
        ("serial_id", ":s", {"s": world["serial"]}, "ck_incidents_serial_requires_product"),
        ("quantity", "5", {}, "ck_incidents_quantity_positive_with_product"),
        (
            "product_id, quantity",
            ":p, 0",
            {"p": world["product"]},
            "ck_incidents_quantity_positive_with_product",
        ),
    ]
    for cols, vals, params, constraint in cases:
        with app.app_context():
            with pytest.raises(sa.exc.IntegrityError) as excinfo:
                db.session.execute(sa.text(insert.format(cols=cols, vals=vals)), {**base, **params})
            assert excinfo.value.orig.diag.constraint_name == constraint, cols
            db.session.rollback()
            db.session.remove()


# --------------------------------------------------------------------------- compensation refs
COMPENSATION = {
    "INVENTORY_MOVEMENT": "movement",
    "RECEIPT": "receipt",
    "SHIPMENT": "shipment",
    "DELIVERY_ATTEMPT": "delivery_attempt",
    "ORDER": "order",
}


@pytest.mark.parametrize("kind", list(COMPENSATION))
def test_compensation_reference_valid(client, inc, itypes, world, kind):
    incident = new_incident(client, inc["admin"], itypes["DELAY"]["id"], inc["andina"])
    advance(client, inc["admin"], incident["id"], "IN_RESOLUTION", assignee_id=inc["sup_id"])
    reference = {"type": kind, "id": world[COMPENSATION[kind]]}

    resolved = ok(
        resolve(
            client,
            inc["admin"],
            incident["id"],
            result="COMPENSATED",
            compensation_reference=reference,
        )
    )

    res = resolved["resolutions"][0]
    assert res["compensation_reference_type"] == kind
    assert res["compensation_reference_id"] == reference["id"]
    event = next(
        e for e in timeline(client, inc["admin"], incident["id"]) if e["event_type"] == "RESOLVED"
    )
    assert event["data"]["compensation_reference"] == reference
    assert mongo_events("incident_resolved")[0]["payload"]["compensation_reference"]["type"] == kind


@pytest.mark.parametrize("kind", list(COMPENSATION))
def test_compensation_reference_of_another_customer_or_unknown(client, inc, itypes, world, kind):
    """The reference must exist and belong to the incident customer: a Plata incident cannot
    point at Andina's movement / receipt / shipment / attempt / order, nor at a random id."""
    incident = new_incident(client, inc["admin"], itypes["DELAY"]["id"], inc["plata"])
    advance(client, inc["admin"], incident["id"], "IN_RESOLUTION", assignee_id=inc["sup_id"])

    for ref_id in (world[COMPENSATION[kind]], str(uuid.uuid4())):
        r = resolve(
            client,
            inc["admin"],
            incident["id"],
            result="COMPENSATED",
            compensation_reference={"type": kind, "id": ref_id},
        )
        error = assert_error(r, 422, "invalid_compensation_reference")
        assert "compensation_reference" in str(error["details"])
    after = detail(client, inc["admin"], incident["id"])
    assert after["status"] == "IN_RESOLUTION" and after["resolutions"] == []


def test_compensation_reference_checked_by_the_database(app, client, inc, itypes, world):
    incident = new_incident(client, inc["admin"], itypes["DELAY"]["id"], inc["plata"])
    advance(client, inc["admin"], incident["id"], "IN_RESOLUTION", assignee_id=inc["sup_id"])
    with app.app_context():
        with pytest.raises(sa.exc.IntegrityError) as excinfo:
            db.session.execute(
                sa.text(
                    "INSERT INTO incident_resolutions (id, incident_id, customer_id, cause, "
                    "corrective_action, result, compensation_reference_type, "
                    "compensation_reference_id, resolved_by_id, resolved_at) VALUES "
                    "(gen_random_uuid(), :i, :c, 'c', 'a', 'COMPENSATED', 'ORDER', :o, :u, now())"
                ),
                {
                    "i": incident["id"],
                    "c": inc["plata"],
                    "o": world["order"],
                    "u": inc["admin_id"],
                },
            )
        assert (
            excinfo.value.orig.diag.constraint_name
            == "trg_incident_resolutions_compensation_reference"
        )
        db.session.rollback()
        db.session.remove()


# --------------------------------------------------------------------------- no side effects
def _snapshot(app, client, admin, world) -> dict:
    env = world["env"]
    with app.app_context():
        try:
            states = {
                "orders": db.session.execute(
                    sa.text("SELECT id::text, status FROM orders ORDER BY id")
                ).all(),
                "order_lines": db.session.execute(
                    sa.text(
                        "SELECT id::text, picked_quantity, shipped_quantity, delivered_quantity "
                        "FROM order_lines ORDER BY id"
                    )
                ).all(),
                "shipments": db.session.execute(
                    sa.text("SELECT id::text, status FROM shipments ORDER BY id")
                ).all(),
                "attempts": db.session.execute(
                    sa.text("SELECT id::text, result FROM delivery_attempts ORDER BY id")
                ).all(),
                "receipts": db.session.execute(
                    sa.text("SELECT id::text FROM receipts ORDER BY id")
                ).all(),
                "discrepancies": db.session.execute(
                    sa.text("SELECT id::text, status FROM receipt_discrepancies ORDER BY id")
                ).all(),
            }
        finally:
            db.session.remove()
    return {
        "counts": table_counts(app),
        "balances": sorted(
            (
                b["location_id"],
                b["product_id"],
                b.get("status"),
                str(b.get("quantity")),
            )
            for b in balances(client, admin)
        ),
        "movement_ids": sorted(m["id"] for m in movements(client, admin)),
        "states": states,
        "check": check_consistency(app),
        "wid": env["wid"],
    }


def test_incident_does_not_modify_inventory_deliveries_or_receipts(app, client, inc, itypes, world):
    """Resolving (COMPENSATED, with a compensation reference) and closing an incident that points
    at operations leaves balances, movements, orders, shipments, delivery attempts, receipts and
    discrepancies exactly as they were, and ``flask inventory check`` stays clean."""
    admin = inc["admin"]
    before = _snapshot(app, client, admin, world)
    assert before["check"] == []
    runner_before = app.test_cli_runner().invoke(args=["inventory", "check"])
    assert runner_before.exit_code == 0, runner_before.output

    for kind, code in (
        ("RECEIPT_DISCREPANCY", "DAMAGED_GOODS"),
        ("DELIVERY_ATTEMPT", "FAILED_DELIVERY"),
        ("SHIPMENT", "TRANSPORT_ISSUE"),
        ("ORDER", "SHORTAGE"),
    ):
        incident = new_incident(
            client,
            admin,
            itypes[code]["id"],
            inc["andina"],
            related=_related(kind, world),
            product_id=world["plain_product"],
            quantity="2",
        )
        advance(client, admin, incident["id"], "IN_RESOLUTION", assignee_id=inc["sup_id"])
        ok(
            resolve(
                client,
                inc["sup"],
                incident["id"],
                result="COMPENSATED",
                compensation_reference={"type": "INVENTORY_MOVEMENT", "id": world["movement"]},
            )
        )
        ok(close(client, admin, incident["id"]))

    after = _snapshot(app, client, admin, world)
    assert after == before
    runner_after = app.test_cli_runner().invoke(args=["inventory", "check"])
    assert runner_after.exit_code == 0 and runner_after.output == runner_before.output


# --------------------------------------------------------------------------- traceability
def test_traceability_from_origin_to_resolution(client, inc, itypes, world):
    """One incident from the originating shipment to its compensated resolution: the detail and
    the timeline carry the whole story."""
    admin = inc["admin"]
    incident = new_incident(
        client,
        admin,
        itypes["FAILED_DELIVERY"]["id"],
        inc["andina"],
        related=_related("DELIVERY_ATTEMPT", world),
        title="Entrega fallida del envío",
    )
    iid = incident["id"]
    assert incident["related"]["type"] == "DELIVERY_ATTEMPT"
    assert incident["warehouse_id"] == world["env"]["wid"]  # the warehouse comes from the shipment

    ok(
        client.post(
            f"{API}/incidents/{iid}/comments", json={"body": "Llamé al cliente"}, headers=admin
        ),
        201,
    )
    advance(client, admin, iid, "IN_RESOLUTION", assignee_id=inc["sup_id"])
    ok(
        resolve(
            client,
            inc["sup"],
            iid,
            result="COMPENSATED",
            compensation_reference={"type": "SHIPMENT", "id": world["shipment"]},
        )
    )
    ok(close(client, admin, iid, notes="OK"))

    events = [e["event_type"] for e in timeline(client, admin, iid)]
    assert events == [
        "CREATED",
        "COMMENT_ADDED",
        "ASSIGNED",
        "STATUS_CHANGED",
        "RESOLVED",
        "CLOSED",
    ]
    final = detail(client, admin, iid)
    assert final["status"] == "CLOSED" and final["related"]["type"] == "DELIVERY_ATTEMPT"
    assert final["resolutions"][0]["compensation_reference_id"] == world["shipment"]
    assert final["resolutions"][0]["closure"]["approved_by"]["id"] == inc["admin_id"]
    assert final["comments_count"] == 1
    # Back from the operation: filter by related shipment attempt finds it.
    listed = ok(
        client.get(
            f"{API}/incidents",
            query_string={
                "related_type": "DELIVERY_ATTEMPT",
                "related_id": world["delivery_attempt"],
            },
            headers=admin,
        )
    )
    assert [i["id"] for i in listed["items"]] == [iid]
    assert transition  # imported for completeness of the flow helpers
