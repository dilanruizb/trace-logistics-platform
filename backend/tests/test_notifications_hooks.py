"""Outbox hooks that need their own data: rejection, resolution, dedupe and transactional
integrity (a failing hook must not leave a half-done business operation)."""

from __future__ import annotations

import uuid

import pytest

from app.extensions import db
from app.modules.notifications.emit import emit
from tests.incidents_helpers import new_incident, resolve, types_by_code
from tests.inventory_helpers import create_order, receive, setup_warehouse
from tests.notifications_helpers import API, db_rows, db_scalar, outbox
from tests.orders_helpers import create_request, order_env, reject, submit
from tests.shipments_helpers import create_product, ok

pytestmark = pytest.mark.usefixtures("demo_data")


@pytest.fixture
def actors(auth_headers):
    return {
        "admin": auth_headers("admin@trace.local"),
        "sup": auth_headers("supervisor@trace.local"),
    }


def test_order_rejected_event_has_exact_payload_and_approval_dedupe(client, actors, demo_data, app):
    env = order_env(client, actors["admin"], demo_data, "REJ1")
    product = create_product(client, actors["admin"], env["andina"], sku="REJ-1")
    request = create_request(
        client,
        actors["admin"],
        env["wh"]["warehouse"],
        [(product["id"], 3)],
        customer_id=env["andina"],
    )
    ok(submit(client, actors["admin"], request["id"]))
    rejected = ok(reject(client, actors["sup"], request["id"], "No corresponde"))
    assert rejected["status"] == "REJECTED"

    rows = outbox(app, "order.rejected")
    assert len(rows) == 1
    row = rows[0]
    assert row["customer_id"] == env["andina"] and row["entity_type"] == "operation_request"
    assert str(row["entity_id"]) == request["id"]
    assert row["payload"]["number"] == request["number"]
    assert row["payload"]["request_id"] == request["id"]
    assert row["dedupe_key"].startswith(f"order.rejected:operation_request:{request['id']}:")
    assert outbox(app, "order.approved") == []


def test_incident_resolved_event_and_reopen_resolve_cycle_emits_again(
    client, actors, demo_data, app
):
    types = types_by_code(client, actors["admin"])
    incident = new_incident(client, actors["admin"], types["DELAY"]["id"], demo_data["andina"])
    admin_id = db_scalar(app, "SELECT id::text FROM users WHERE email = 'admin@trace.local'")
    from tests.incidents_helpers import assign, transition

    ok(assign(client, actors["admin"], incident["id"], admin_id))
    ok(transition(client, actors["admin"], incident["id"], "IN_RESOLUTION"))
    ok(resolve(client, actors["admin"], incident["id"]))

    opened = outbox(app, "incident.opened")
    resolved = outbox(app, "incident.resolved")
    assert len(opened) == 1 and len(resolved) == 1
    assert resolved[0]["customer_id"] == demo_data["andina"]
    assert resolved[0]["payload"] == {
        "incident_id": incident["id"],
        "number": incident["number"],
        "result": "CORRECTED",
    }
    assert str(resolved[0]["entity_id"]) == incident["id"]
    assert resolved[0]["dedupe_key"].startswith(f"incident.resolved:incident:{incident['id']}:")


def test_emit_is_idempotent_and_token_distinguishes_legitimate_repeats(app, demo_data):
    entity = uuid.uuid4()
    with app.app_context():
        first = emit("incident.opened", demo_data["andina"], "incident", entity, {"number": "X"})
        again = emit("incident.opened", demo_data["andina"], "incident", entity, {"number": "Y"})
        other = emit(
            "incident.opened",
            demo_data["andina"],
            "incident",
            entity,
            {"number": "Z"},
            dedupe_token="t2",
        )
        db.session.commit()
        db.session.remove()
    assert (first, again, other) == (True, False, True)
    rows = outbox(app, "incident.opened", entity_id=entity)
    assert len(rows) == 2
    assert {r["payload"]["number"] for r in rows} == {"X", "Z"}  # the duplicate did not overwrite


def test_emit_rejects_unknown_event_types_and_a_duplicate_does_not_abort_the_transaction(
    app, demo_data
):
    with app.app_context():
        with pytest.raises(ValueError, match="desconocido"):
            emit("nope.nope", None, "x", uuid.uuid4())
        entity = uuid.uuid4()
        assert emit("incident.opened", demo_data["andina"], "incident", entity) is True
        assert emit("incident.opened", demo_data["andina"], "incident", entity) is False
        # The surrounding transaction is still usable and commits the first row.
        assert emit("incident.resolved", demo_data["andina"], "incident", entity) is True
        db.session.commit()
        db.session.remove()
    assert len(outbox(app, entity_id=entity)) == 2


def test_failing_hook_rolls_back_the_incident(client, actors, demo_data, app, monkeypatch):
    """If emit() raises, the incident created in the same transaction does not exist."""
    types = types_by_code(client, actors["admin"])

    def boom(*args, **kwargs):
        raise RuntimeError("outbox down")

    monkeypatch.setattr("app.modules.incidents.services.emit", boom)
    response = client.post(
        f"{API}/incidents",
        json={
            "type_id": types["DELAY"]["id"],
            "title": "No debe quedar",
            "description": "La emisión falla",
            "customer_id": str(demo_data["andina"]),
        },
        headers=actors["admin"],
    )
    assert response.status_code == 500, response.get_json()
    assert response.get_json()["error"]["code"]
    assert db_scalar(app, "SELECT count(*) FROM incidents") == 0
    assert outbox(app) == []


def test_failing_hook_rolls_back_the_receipt_and_leaves_stock_untouched(
    client, actors, demo_data, app, monkeypatch
):
    wh = setup_warehouse(client, actors["admin"], "ATOM1")
    product = create_product(client, actors["admin"], demo_data["andina"], sku="ATOM-1")
    order = create_order(
        client, actors["admin"], demo_data["andina"], wh["warehouse"], [(product["id"], 10)]
    )

    def boom(*args, **kwargs):
        raise RuntimeError("outbox down")

    monkeypatch.setattr("app.modules.receipts.services.emit", boom)
    line = {"order_line_id": order["lines"][0]["id"], "quantity": "10"}
    response = receive(client, actors["admin"], order["id"], wh["P01"], [line])
    assert response.status_code == 500, response.get_json()
    for table in ("receipts", "inventory_movements", "inventory_balances", "notification_outbox"):
        assert db_scalar(app, f"SELECT count(*) FROM {table}") == 0, table  # noqa: S608
    assert db_scalar(app, "SELECT status FROM receipt_orders") != "RECEIVED"

    # Once the outbox works again the same operation succeeds and emits exactly once.
    monkeypatch.undo()
    created = ok(receive(client, actors["admin"], order["id"], wh["P01"], [line]), 201)
    rows = outbox(app, "receipt.confirmed")
    assert len(rows) == 1 and str(rows[0]["entity_id"]) == created["id"]
    balance = db_rows(app, "SELECT sum(quantity) AS q FROM inventory_balances")[0]["q"]
    assert int(balance) == 10


def test_idempotent_receipt_replay_does_not_duplicate_the_event(client, actors, demo_data, app):
    wh = setup_warehouse(client, actors["admin"], "IDEM1")
    product = create_product(client, actors["admin"], demo_data["andina"], sku="IDEM-1")
    order = create_order(
        client, actors["admin"], demo_data["andina"], wh["warehouse"], [(product["id"], 4)]
    )
    line = {"order_line_id": order["lines"][0]["id"], "quantity": "4"}
    key = "qa-replay-0001-abcdef"
    first = receive(client, actors["admin"], order["id"], wh["P01"], [line], key=key)
    second = receive(client, actors["admin"], order["id"], wh["P01"], [line], key=key)
    assert first.status_code == 201 and second.status_code in (200, 201), second.get_json()
    assert len(outbox(app, "receipt.confirmed")) == 1


def test_concurrent_emits_of_the_same_event_insert_a_single_outbox_row(app, demo_data):
    import threading

    entity = uuid.uuid4()
    results: list[bool] = []
    errors: list[BaseException] = []
    barrier = threading.Barrier(4)

    def worker():
        try:
            barrier.wait(10)
            with app.app_context():
                results.append(
                    emit(
                        "incident.opened", demo_data["andina"], "incident", entity, {"number": "C"}
                    )
                )
                db.session.commit()
                db.session.remove()
        except BaseException as exc:
            errors.append(exc)

    threads = [threading.Thread(target=worker) for _ in range(4)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(30)
    assert not errors, errors
    assert sorted(results) == [False, False, False, True]
    assert len(outbox(app, entity_id=entity)) == 1
