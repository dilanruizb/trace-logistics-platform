"""Etapa 7 — guarantees held by PostgreSQL itself (direct SQL, bypassing the application): attempts,
attempt items, reschedules and evidences are immutable, evidences are never deleted and a voiding
happens once and never leaves a delivered attempt without valid proof, quantities only grow and
never exceed what was shipped, a shipment is DELIVERED only when everything is accounted for and
the location is always DECLARED."""

from __future__ import annotations

import pytest
import sqlalchemy as sa

from app.extensions import db
from tests.deliveries_helpers import (
    attempt,
    attempt_data,
    items_of,
    out_for_delivery,
    post_evidence,
    reschedule,
)
from tests.helpers import SUPERVISOR
from tests.orders_helpers import scalar
from tests.shipments_helpers import ok, ready_shipment, ship_env

pytestmark = pytest.mark.usefixtures("demo_data", "inventory_consistent")


@pytest.fixture
def env(client, admin_headers, auth_headers, demo_data):
    env = ship_env(client, admin_headers, auth_headers(SUPERVISOR), demo_data, quantity=40)
    env["admin"] = admin_headers
    env["wid"] = env["wh"]["warehouse"]
    return env


@pytest.fixture
def world(client, env):
    """``delivered``: DELIVERED with a signature; ``partial``: 5 of 10 delivered, rescheduled
    (OUT_FOR_DELIVERY with a reschedule row); ``open``: OUT_FOR_DELIVERY untouched."""
    admin = env["admin"]
    delivered = out_for_delivery(client, env, 10)
    d_attempt = ok(attempt(client, admin, delivered["id"], attempt_data("DELIVERED")), 201)
    partial = out_for_delivery(client, env, 10, packages=2)
    [first, second] = items_of(client, admin, partial["id"])
    p_attempt = ok(
        attempt(
            client,
            admin,
            partial["id"],
            attempt_data(
                "PARTIAL", items=[{"shipment_item_id": first["id"], "delivered_quantity": "5"}]
            ),
        ),
        201,
    )
    ok(reschedule(client, admin, partial["id"]))
    open_shipment = out_for_delivery(client, env, 10)
    return {
        "delivered": delivered["id"],
        "d_attempt": d_attempt,
        "partial": partial["id"],
        "p_attempt": p_attempt,
        "open": open_shipment["id"],
        "first_item": first["id"],
        "second_item": second["id"],
    }


def _constraint_many(app, statements: list[tuple[str, dict]]) -> str:
    """Run the statements in one transaction expecting the database to refuse one of them;
    returns the violated constraint (or the error text)."""
    with app.app_context():
        try:
            with pytest.raises(sa.exc.DBAPIError) as exc:
                for sql, params in statements:
                    db.session.execute(sa.text(sql), params)
                db.session.commit()
            return getattr(exc.value.orig.diag, "constraint_name", None) or str(exc.value.orig)
        finally:
            db.session.rollback()
            db.session.remove()


def _constraint(app, sql: str, **params) -> str:
    """Run ``sql`` expecting the database to refuse it; returns the violated constraint."""
    return _constraint_many(app, [(sql, params)])


def _run(app, sql: str, **params) -> None:
    with app.app_context():
        try:
            db.session.execute(sa.text(sql), params)
            db.session.commit()
        finally:
            db.session.remove()


# --------------------------------------------------------------------------- immutability
@pytest.mark.parametrize(
    ("sql", "constraint"),
    [
        ("UPDATE delivery_attempts SET notes = 'adulterado'", "trg_delivery_attempts_immutable"),
        ("DELETE FROM delivery_attempts", "trg_delivery_attempts_immutable"),
        (
            "UPDATE delivery_attempt_items SET delivered_quantity = 1",
            "trg_delivery_attempt_items_immutable",
        ),
        ("DELETE FROM delivery_attempt_items", "trg_delivery_attempt_items_immutable"),
        ("UPDATE delivery_reschedules SET reason = 'x'", "trg_delivery_reschedules_immutable"),
        ("DELETE FROM delivery_reschedules", "trg_delivery_reschedules_immutable"),
        ("DELETE FROM delivery_evidences", "trg_delivery_evidences_no_delete"),
        (
            "UPDATE delivery_evidences SET file_name = 'otra.png'",
            "trg_delivery_evidences_immutable",
        ),
        (
            "UPDATE delivery_evidences SET sha256 = repeat('a', 64)",
            "trg_delivery_evidences_immutable",
        ),
        ("UPDATE delivery_evidences SET stored_name = 'otro'", "trg_delivery_evidences_immutable"),
        (
            "UPDATE delivery_evidences SET declared_latitude = 1, declared_longitude = 1",
            "trg_delivery_evidences_immutable",
        ),
    ],
)
def test_delivery_records_are_immutable(app, world, sql, constraint):
    assert _constraint(app, sql) == constraint
    assert scalar(app, "SELECT count(*) FROM delivery_attempts") == 2
    assert scalar(app, "SELECT count(*) FROM delivery_evidences") == 2


def test_voiding_happens_once_and_keeps_a_valid_proof(client, env, app, world):
    admin = env["admin"]
    d = world["d_attempt"]
    photo = ok(post_evidence(client, admin, d["id"]), 201)
    signature = d["evidences"][0]["id"]
    user = scalar(app, "SELECT id::text FROM users WHERE email = 'admin@trace.local'")
    void_sql = (
        "UPDATE delivery_evidences SET voided_at = now(), voided_by_id = :u, void_reason = 'x' "
        "WHERE id = :e"
    )
    # Incoherent void trio.
    assert "void_coherent" in _constraint(
        app, "UPDATE delivery_evidences SET voided_at = now() WHERE id = :e", e=signature
    )
    _run(app, void_sql, u=user, e=signature)
    # Already voided: nothing changes any more (not even the reason).
    assert _constraint(
        app, "UPDATE delivery_evidences SET void_reason = 'otra' WHERE id = :e", e=signature
    ) == ("trg_delivery_evidences_already_voided")
    # The last valid signature / photo of a DELIVERED attempt stays.
    assert _constraint(app, void_sql, u=user, e=photo["id"]) == "trg_delivery_evidences_last_valid"
    assert scalar(
        app, "SELECT voided_at IS NULL FROM delivery_evidences WHERE id = :e", e=photo["id"]
    )


def test_cannot_void_the_only_signature_of_a_partial_attempt(app, world):
    p = world["p_attempt"]
    sql = (
        "UPDATE delivery_evidences SET voided_at = now(), voided_by_id = "
        "(SELECT id FROM users LIMIT 1), void_reason = 'x' WHERE id = :e"
    )
    assert _constraint(app, sql, e=p["evidences"][0]["id"]) == "trg_delivery_evidences_last_valid"


# --------------------------------------------------------------------------- inserts
INSERT_ATTEMPT = """
INSERT INTO delivery_attempts (id, shipment_id, customer_id, carrier_id, attempt_number,
    attempted_at, result, failure_reason, delivery_address, recorded_by_id, idempotency_key,
    location_source)
SELECT gen_random_uuid(), COALESCE(CAST(:shipment AS uuid), shipment_id), customer_id, carrier_id,
    :n, {at}, 'FAILED', 'ABSENT', delivery_address, recorded_by_id, :key, :source
FROM delivery_attempts WHERE id = :base
"""


def _insert_attempt(
    app, world, *, n, at="now()", source="DECLARED", key="qa-direct-key-1", shipment=None
):
    return _constraint(
        app,
        INSERT_ATTEMPT.format(at=at),
        base=world["p_attempt"]["id"],
        n=n,
        source=source,
        key=key,
        shipment=shipment,
    )


def test_attempt_insert_rules(app, client, env, world):
    # The next attempt of ``partial`` is number 2: skipping numbers is refused.
    assert _insert_attempt(app, world, n=5) == "trg_delivery_attempts_sequence"
    assert _insert_attempt(app, world, n=2, at="now() + interval '1 hour'") == (
        "trg_delivery_attempts_future"
    )
    assert _insert_attempt(app, world, n=2, at="now() - interval '5 years'") == (
        "trg_delivery_attempts_before_dispatch"
    )
    # The location is never "verified": the only source is DECLARED.
    assert "location_source_declared" in _insert_attempt(app, world, n=2, source="GPS")
    assert _insert_attempt(app, world, n=2, key="corta") != ""
    # A shipment that has not been dispatched takes no attempts.
    ready = ready_shipment(client, env["admin"], env["order"], env["carrier"], 3)
    assert (
        _insert_attempt(app, world, n=1, shipment=ready["id"])
        == "trg_delivery_attempts_shipment_state"
    )
    assert scalar(app, "SELECT count(*) FROM delivery_attempts") == 2


def test_evidence_location_source_and_content_checks(app, world):
    base = (
        "INSERT INTO delivery_evidences (id, attempt_id, shipment_id, customer_id, evidence_type, "
        "file_name, stored_name, content_type, size_bytes, sha256, captured_at, location_source, "
        "uploaded_by_id) SELECT gen_random_uuid(), id, shipment_id, customer_id, :type, 'f', "
        "gen_random_uuid()::text, :ctype, :size, repeat('a', 64), now(), :src, recorded_by_id "
        "FROM delivery_attempts WHERE id = :a"
    )
    args = {
        "a": world["p_attempt"]["id"],
        "type": "PHOTO",
        "ctype": "image/png",
        "size": 10,
        "src": "DECLARED",
    }
    assert "location_source_declared" in _constraint(app, base, **{**args, "src": "GPS"})
    assert "content_type_valid" in _constraint(app, base, **{**args, "ctype": "application/pdf"})
    assert "size_valid" in _constraint(app, base, **{**args, "size": 10 * 1024 * 1024 + 1})
    assert "size_valid" in _constraint(app, base, **{**args, "size": 0})
    assert "evidence_type_valid" in _constraint(app, base, **{**args, "type": "VIDEO"})


def test_attempt_item_cannot_exceed_the_shipped_quantity_nor_repeat(app, world):
    sql = (
        "INSERT INTO delivery_attempt_items (id, attempt_id, shipment_item_id, customer_id, "
        "delivered_quantity) SELECT gen_random_uuid(), :a, id, customer_id, :q "
        "FROM shipment_items WHERE id = :i"
    )
    args = {"a": world["p_attempt"]["id"], "i": world["first_item"]}
    # The first item is fully delivered by the attempt: one more unit exceeds what was shipped.
    assert _constraint(app, sql, q=1, **args) == "trg_delivery_attempt_items_within_quantity"
    assert "delivered_quantity_positive" in _constraint(app, sql, q=0, **args)
    # The same item twice in one attempt (the second item still has room: 1 + 1 <= 5).
    twice = {"a": world["p_attempt"]["id"], "i": world["second_item"], "q": 1}
    assert _constraint_many(app, [(sql, twice), (sql, twice)]) == (
        "uq_delivery_attempt_items_attempt_item"
    )
    # A new attempt cannot add up beyond the item (5 delivered already + 1 > 5).
    other = (
        "INSERT INTO delivery_attempts (id, shipment_id, customer_id, carrier_id, attempt_number, "
        "attempted_at, result, failure_reason, delivery_address, recorded_by_id, idempotency_key) "
        "SELECT '00000000-0000-4000-8000-0000000000aa', shipment_id, customer_id, carrier_id, 2, "
        "now(), 'FAILED', 'ABSENT', delivery_address, recorded_by_id, 'qa-direct-key-2' "
        "FROM delivery_attempts WHERE id = :a"
    )
    constraint = _constraint_many(
        app,
        [
            (other, {"a": args["a"]}),
            (sql, {"a": "00000000-0000-4000-8000-0000000000aa", "i": args["i"], "q": 1}),
        ],
    )
    assert constraint == "trg_delivery_attempt_items_within_quantity"


# --------------------------------------------------------------------------- quantities
def test_quantities_only_grow_and_never_exceed(app, world):
    item = world["first_item"]
    for value in (4, -1):  # never decreases (the trigger runs before the CHECK)
        sql = "UPDATE shipment_items SET delivered_quantity = :v WHERE id = :i"
        assert _constraint(app, sql, v=value, i=item) == "trg_shipment_items_delivery_monotonic"
    assert "delivery_within_quantity" in _constraint(
        app, "UPDATE shipment_items SET returned_quantity = 1 WHERE id = :i", i=item
    )
    assert "within_quantity" in _constraint(
        app, "UPDATE shipment_items SET delivered_quantity = 6 WHERE id = :i", i=item
    )
    assert (
        _constraint(
            app,
            "UPDATE order_lines SET delivered_quantity = 1 "
            "WHERE id = (SELECT order_line_id FROM shipment_items WHERE id = :i)",
            i=item,
        )
        == "trg_order_lines_delivered_monotonic"
    )
    assert "delivered_within_shipped" in _constraint(
        app,
        "UPDATE order_lines SET delivered_quantity = shipped_quantity + 1 "
        "WHERE id = (SELECT order_line_id FROM shipment_items WHERE id = :i)",
        i=item,
    )


def test_delivered_shipment_needs_everything_accounted_for(app, world):
    # ``open`` has 10 pending: it cannot be marked DELIVERED directly.
    assert (
        _constraint(app, "UPDATE shipments SET status = 'DELIVERED' WHERE id = :s", s=world["open"])
        == "trg_shipments_delivered_coherent"
    )
    # ``partial`` is rescheduled with 5 pending: same.
    assert (
        _constraint(
            app, "UPDATE shipments SET status = 'DELIVERED' WHERE id = :s", s=world["partial"]
        )
        == "trg_shipments_delivered_coherent"
    )
    # Even all returned and nothing delivered is not a delivery.
    _run(
        app,
        "UPDATE shipment_items SET returned_quantity = quantity WHERE shipment_id = :s",
        s=world["open"],
    )
    assert (
        _constraint(app, "UPDATE shipments SET status = 'DELIVERED' WHERE id = :s", s=world["open"])
        == "trg_shipments_delivered_coherent"
    )
    assert (
        scalar(app, "SELECT status FROM shipments WHERE id = :s", s=world["open"])
        == "OUT_FOR_DELIVERY"
    )


def test_items_of_a_delivered_shipment_are_locked(app, world):
    assert (
        _constraint(
            app,
            "UPDATE shipment_items SET returned_quantity = 1 WHERE shipment_id = :s",
            s=world["delivered"],
        )
        == "trg_shipment_items_delivered_locked"
    )
    assert (
        scalar(
            app,
            "SELECT sum(delivered_quantity) FROM shipment_items WHERE shipment_id = :s",
            s=world["delivered"],
        )
        == 10
    )
