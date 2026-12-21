"""Helpers of the Etapa 10 tests (reports, indicators, portal): a real end-to-end dataset built
through the API with TIMESTAMPS FIXED afterwards, so every indicator has an exactly known value.

``build_reports_world`` returns a dict (see the keys at the end). Timeline (UTC, 2026):

Customer A (Andina), five shipments of 10 units, two carriers, one warehouse DEP1:

=====  ===========  ================  ============  =========  ===========================
ship   prepared      dispatched (+h)  delivered     picking h  receipt h (created->received)
=====  ===========  ================  ============  =========  ===========================
A1     03-02 08:00   +3h              +10h (1 att)  1          2
A2     03-03 08:00   +5h              +20h (2 att)  2          4
A3     03-04 08:00   +7h              RETURNED 03-06 10:00  3  6
A4     03-05 08:00   +9h              FAILED_DELIVERY       4  8
A5     03-06 08:00   +11h             OUT_FOR_DELIVERY      5  10
=====  ===========  ================  ============  =========  ===========================

Customer B (Plata): B1 prepared 03-02 09:00, dispatched +4h, delivered +6h, picking 8h, receipt 12h;
B2 prepared 03-03 09:00, dispatched +8h (in transit), picking 12h, receipt 16h.

Expected indicators over the whole data (period 2026-03-01..2026-03-31):
  receipt   A 6h (n=5)  B 14h (n=2)  all 58/7
  picking   A 3h (n=5)  B 10h (n=2)  all 5h
  dispatch  A 7h (n=5)  B 6h (n=2)   all 47/7
  delivery  A 15h (n=2) B 6h (n=1)   all 12h (n=3)
  success   A 2/3       B 1/1
  partial   A 2/4 (A2 and A3 have a PARTIAL attempt; A1, A4 do not)   B 0/1
"""

from __future__ import annotations

import io
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import sqlalchemy as sa

from app.extensions import db
from tests.audit_helpers import login_headers
from tests.deliveries_helpers import (
    API,
    attempt,
    attempt_data,
    items_of,
    out_for_delivery,
    post_evidence,
    reschedule,
    return_shipment,
    returns_location,
    void,
)
from tests.helpers import ADMIN, SUPERVISOR, TEST_PASSWORD, assign_role, create_role, create_user
from tests.helpers import role_ids as _role_ids
from tests.incidents_helpers import PNG as INCIDENT_PNG
from tests.incidents_helpers import new_incident, types_by_code, upload, void_evidence
from tests.inventory_helpers import create_order, create_product, ok, receive
from tests.orders_helpers import (
    allocate,
    approved_order,
    create_request,
    get_order,
    order_env,
    picked_order,
    stocked,
)
from tests.shipments_helpers import carrier_user, get_shipment, make_carrier

PDF = b"%PDF-1.4\n1 0 obj << >> endobj\ntrailer << >>\n%%EOF\n"
YEAR = 2026
PERIOD = {"date_from": "2026-03-01", "date_to": "2026-03-31"}


def ts(day: int, hour: int = 0, minute: int = 0, month: int = 3) -> datetime:
    return datetime(YEAR, month, day, hour, minute, tzinfo=UTC)


# --------------------------------------------------------------------------- direct SQL
def run_sql(app, statement: str, **params: Any) -> Any:
    """Execute ``statement`` with triggers disabled for the session (append-only histories and
    audit triggers do not fire); only to FIX TIMESTAMPS of rows that the API created."""
    with app.app_context():
        try:
            db.session.execute(sa.text("SET LOCAL session_replication_role = replica"))
            result = db.session.execute(sa.text(statement), params)
            db.session.commit()
            return result
        finally:
            db.session.remove()


def fetch(app, statement: str, **params: Any) -> list[dict[str, Any]]:
    with app.app_context():
        try:
            return [dict(r._mapping) for r in db.session.execute(sa.text(statement), params)]
        finally:
            db.session.remove()


def fix_times(
    app,
    *,
    order_id: str,
    shipment_id: str,
    receipt_created: datetime,
    receipt_done: datetime,
    picking_created: datetime,
    prepared: datetime,
    dispatched: datetime,
    delivered: datetime | None = None,
    returned: datetime | None = None,
    attempts: list[datetime] | None = None,
) -> None:
    """Move every milestone of one pipeline (receipt -> picking -> dispatch -> delivery)."""
    with app.app_context():
        try:
            db.session.execute(sa.text("SET LOCAL session_replication_role = replica"))
            p = {
                "order_id": order_id,
                "sid": shipment_id,
                "rc": receipt_created,
                "rd": receipt_done,
                "pc": picking_created,
                "pr": prepared,
                "di": dispatched,
            }
            # The receipt order(s) that stocked the picked product of this order.
            db.session.execute(
                sa.text(
                    "UPDATE receipt_orders SET created_at = :rc WHERE id IN ("
                    "SELECT r.receipt_order_id FROM receipts r JOIN receipt_lines l "
                    "ON l.receipt_id = r.id WHERE l.product_id IN ("
                    "SELECT product_id FROM order_lines WHERE order_id = :order_id))"
                ),
                p,
            )
            db.session.execute(
                sa.text(
                    "UPDATE receipts SET received_at = :rd WHERE id IN ("
                    "SELECT l.receipt_id FROM receipt_lines l WHERE l.product_id IN ("
                    "SELECT product_id FROM order_lines WHERE order_id = :order_id))"
                ),
                p,
            )
            db.session.execute(
                sa.text(
                    "UPDATE picking_orders SET created_at = :pc, started_at = :pc, "
                    "completed_at = :pr WHERE order_id = :order_id"
                ),
                p,
            )
            db.session.execute(
                sa.text(
                    "UPDATE order_events SET created_at = :pr WHERE order_id = :order_id "
                    "AND event_type = 'picking_completed' AND to_status = 'PICKED'"
                ),
                p,
            )
            db.session.execute(
                sa.text("UPDATE shipments SET dispatched_at = :di WHERE id = :sid"), p
            )
            if delivered is not None:
                db.session.execute(
                    sa.text(
                        "UPDATE shipment_tracking_events SET occurred_at = :dl "
                        "WHERE shipment_id = :sid AND status = 'DELIVERED'"
                    ),
                    {**p, "dl": delivered},
                )
            if returned is not None:
                db.session.execute(
                    sa.text("UPDATE shipments SET returned_at = :rt WHERE id = :sid"),
                    {**p, "rt": returned},
                )
            for number, moment in enumerate(attempts or [], start=1):
                db.session.execute(
                    sa.text(
                        "UPDATE delivery_attempts SET attempted_at = :at "
                        "WHERE shipment_id = :sid AND attempt_number = :n"
                    ),
                    {**p, "at": moment, "n": number},
                )
            db.session.commit()
        finally:
            db.session.remove()


# --------------------------------------------------------------------------- users
def make_login(client, admin, email: str, permissions=None, *, role=None, customer_id=None):
    """User with a custom role (``permissions``) or an existing one; returns Bearer headers."""
    user_id = create_user(client, admin, email, customer_id=customer_id)
    if permissions is not None:
        role_id = create_role(client, admin, f"RPT_{uuid.uuid4().hex[:8].upper()}", permissions)
    else:
        role_id = _role_ids(client, admin)[role]
    assign_role(client, admin, user_id, role_id)
    return login_headers(client, email, TEST_PASSWORD)


# --------------------------------------------------------------------------- the world
def _pipeline(client, env, base, customer_key, sku, *, quantity=10, packages=1):
    """Stock + order + picking + shipment OUT_FOR_DELIVERY (or only DISPATCHED)."""
    admin, sup = env["admin"], env["sup"]
    pick_env = {**base, "andina": env[customer_key]}
    product = create_product(client, admin, env[customer_key], sku=sku)
    order = picked_order(client, admin, sup, pick_env, product["id"], quantity)
    shipment_env = {**pick_env, "order": order, "carrier": env["carrier"], "admin": admin}
    shipment = out_for_delivery(client, shipment_env, quantity, packages=packages)
    return {"product": product, "order": order, "shipment": shipment, "env": shipment_env}


def build_reports_world(app, client, demo: dict[str, Any]) -> dict[str, Any]:
    admin = login_headers(client, ADMIN)
    sup = login_headers(client, SUPERVISOR)
    andina, plata = str(demo["andina"]), str(demo["plata"])
    base = order_env(client, admin, demo, "DEP1")
    base["wid"] = base["wh"]["warehouse"]
    carrier1 = make_carrier(client, admin, "TRANS1")
    carrier2 = make_carrier(client, admin, "TRANS2")
    env = {
        "admin": admin,
        "sup": sup,
        "andina": andina,
        "plata": plata,
        "carrier": carrier1,
    }
    base["admin"] = admin
    world: dict[str, Any] = {
        "app": app,
        "client": client,
        "admin": admin,
        "sup": sup,
        "andina": andina,
        "plata": plata,
        "wid": base["wid"],
        "carriers": {"TRANS1": carrier1, "TRANS2": carrier2},
        "wh": base["wh"],
    }

    # ---- A: five pipelines ----------------------------------------------------------------
    a1 = _pipeline(client, env, base, "andina", "RA-1")
    a2 = _pipeline(client, env, base, "andina", "RA-2", packages=2)
    env["carrier"] = carrier2
    a3 = _pipeline(client, env, base, "andina", "RA-3", packages=2)
    a4 = _pipeline(client, env, base, "andina", "RA-4")
    env["carrier"] = carrier1
    a5 = _pipeline(client, env, base, "andina", "RA-5")
    env["carrier"] = carrier2
    b1 = _pipeline(client, env, base, "plata", "RB-1")
    b2 = _pipeline(client, env, base, "plata", "RB-2")

    # A1: one full delivery with a signature, plus a PHOTO that is voided afterwards.
    s1 = a1["shipment"]["id"]
    first = ok(attempt(client, admin, s1, attempt_data("DELIVERED")), 201)
    photo = ok(post_evidence(client, admin, first["id"]), 201)
    ok(void(client, admin, first["id"], photo["id"]))
    world["voided_delivery_evidence"] = photo["id"]
    # A2: PARTIAL (first package) -> reschedule -> DELIVERED.
    s2 = a2["shipment"]["id"]
    item = items_of(client, admin, s2)[0]
    ok(
        attempt(
            client,
            admin,
            s2,
            attempt_data(
                "PARTIAL", items=[{"shipment_item_id": item["id"], "delivered_quantity": "5"}]
            ),
        ),
        201,
    )
    ok(reschedule(client, admin, s2))
    ok(attempt(client, admin, s2, attempt_data("DELIVERED")), 201)
    # A3: PARTIAL then returned.
    s3 = a3["shipment"]["id"]
    item = items_of(client, admin, s3)[0]
    ok(
        attempt(
            client,
            admin,
            s3,
            attempt_data(
                "PARTIAL",
                failure_reason="REFUSED",
                items=[{"shipment_item_id": item["id"], "delivered_quantity": "3"}],
            ),
        ),
        201,
    )
    location = returns_location(client, {**base, "admin": admin})
    ok(return_shipment(client, sup, s3, location, "Rechazado"))
    # A4: one FAILED attempt (the shipment stays FAILED_DELIVERY). A5: no attempt at all.
    s4 = a4["shipment"]["id"]
    ok(attempt(client, admin, s4, attempt_data("FAILED", failure_reason="ABSENT")), 201)
    s5 = a5["shipment"]["id"]
    # B1 delivered, B2 out for delivery.
    sb1 = b1["shipment"]["id"]
    ok(attempt(client, admin, sb1, attempt_data("DELIVERED")), 201)

    # ---- fixed timeline ------------------------------------------------------------------
    def timeline(a, n, *, rc_h, pick_h, prepared, disp_h, deliv_h=None, returned=None, atts=None):
        prep = prepared
        dispatched = prep + timedelta(hours=disp_h)
        fix_times(
            app,
            order_id=a["order"]["id"],
            shipment_id=a["shipment"]["id"],
            receipt_created=ts(1, 0) + timedelta(hours=n),
            receipt_done=ts(1, 0) + timedelta(hours=n + rc_h),
            picking_created=prep - timedelta(hours=pick_h),
            prepared=prep,
            dispatched=dispatched,
            delivered=None if deliv_h is None else dispatched + timedelta(hours=deliv_h),
            returned=returned,
            attempts=atts,
        )

    timeline(
        a1,
        0,
        rc_h=2,
        pick_h=1,
        prepared=ts(2, 8),
        disp_h=3,
        deliv_h=10,
        atts=[ts(2, 8) + timedelta(hours=13)],
    )
    timeline(
        a2,
        1,
        rc_h=4,
        pick_h=2,
        prepared=ts(3, 8),
        disp_h=5,
        deliv_h=20,
        atts=[ts(3, 8) + timedelta(hours=6), ts(3, 8) + timedelta(hours=25)],
    )
    timeline(
        a3,
        2,
        rc_h=6,
        pick_h=3,
        prepared=ts(4, 8),
        disp_h=7,
        returned=ts(6, 10),
        atts=[ts(4, 8) + timedelta(hours=9)],
    )
    timeline(
        a4, 3, rc_h=8, pick_h=4, prepared=ts(5, 8), disp_h=9, atts=[ts(5, 8) + timedelta(hours=11)]
    )
    timeline(a5, 4, rc_h=10, pick_h=5, prepared=ts(6, 8), disp_h=11)
    timeline(
        b1,
        5,
        rc_h=12,
        pick_h=8,
        prepared=ts(2, 9),
        disp_h=4,
        deliv_h=6,
        atts=[ts(2, 9) + timedelta(hours=9)],
    )
    timeline(b2, 6, rc_h=16, pick_h=12, prepared=ts(3, 9), disp_h=8)

    world["pipelines"] = {
        "A1": a1,
        "A2": a2,
        "A3": a3,
        "A4": a4,
        "A5": a5,
        "B1": b1,
        "B2": b2,
    }
    world["shipments"] = {k: v["shipment"]["id"] for k, v in world["pipelines"].items()}
    world["orders"] = {k: v["order"]["id"] for k, v in world["pipelines"].items()}
    world["products"] = {k: v["product"]["id"] for k, v in world["pipelines"].items()}
    assert get_shipment(client, admin, s5)["status"] == "OUT_FOR_DELIVERY"

    # ---- stock scenario of A (receipt with overage, damaged, unexpected and shortage) -------
    main = create_product(client, admin, andina, sku="MAIN")
    damaged = create_product(client, admin, andina, sku="DAMAGED")
    missing = create_product(client, admin, andina, sku="MISSING")
    extra = create_product(client, admin, andina, sku="EXTRA")
    order = create_order(
        client,
        admin,
        andina,
        base["wid"],
        [(main["id"], 5), (damaged["id"], 3), (missing["id"], 6)],
    )
    receipt = ok(
        receive(
            client,
            admin,
            order["id"],
            base["wh"]["P02"],
            [
                {"product_id": main["id"], "quantity": "7"},
                {"product_id": damaged["id"], "quantity": "0", "damaged_quantity": "3"},
                {"product_id": extra["id"], "quantity": "4"},
            ],
        ),
        201,
    )
    ok(
        client.post(
            f"{API}/receipt-orders/{order['id']}/close",
            json={"reason": "Faltante del proveedor"},
            headers=admin,
        )
    )
    # A reservation of 2 on MAIN (5 available -> 3 available, 2 reserved).
    ok(
        client.post(
            f"{API}/inventory/reservations",
            json={
                "product_id": main["id"],
                "warehouse_id": base["wid"],
                "quantity": "2",
                "reference_type": "order",
                "reference_id": "PED-QA-1",
            },
            headers=admin,
        ),
        201,
    )
    # An ADJUSTMENT of +3 on MAIN (AVAILABLE 5 -> 8): known adjusted units.
    ok(
        client.post(
            f"{API}/inventory/adjustments",
            json={
                "product_id": main["id"],
                "location_id": base["wh"]["P02"],
                "reason": "Conteo cíclico",
                "quantity_delta": "3",
            },
            headers=admin,
        ),
        201,
    )
    world["scenario"] = {
        "main": main,
        "damaged": damaged,
        "missing": missing,
        "extra": extra,
        "order": order,
        "receipt": receipt,
    }
    # A stocked product of B (the rest of its stock must never reach A).
    bprod = create_product(client, admin, plata, sku="RB-STOCK")
    stocked(client, admin, plata, base["wid"], base["wh"]["P03"], bprod["id"], 20)
    world["b_stock_product"] = bprod

    # Pending order of A (reserved with stock) for ``pending_orders``.
    pend = create_product(client, admin, andina, sku="RA-PEND")
    stocked(client, admin, andina, base["wid"], base["wh"]["P03"], pend["id"], 6)
    _, pending = approved_order(
        client, admin, sup, base["wid"], [(pend["id"], 4)], customer_id=andina
    )
    ok(allocate(client, admin, pending["id"]))
    world["pending_order"] = get_order(client, admin, pending["id"])
    world["pending_product"] = pend
    # Pending order of B.
    bpend = create_product(client, admin, plata, sku="RB-PEND")
    stocked(client, admin, plata, base["wid"], base["wh"]["P03"], bpend["id"], 3)
    _, bpending = approved_order(
        client, admin, sup, base["wid"], [(bpend["id"], 2)], customer_id=plata
    )
    world["b_pending_order"] = get_order(client, admin, bpending["id"])

    # ---- incidents ------------------------------------------------------------------------
    types = types_by_code(client, admin)
    inc_a1 = new_incident(client, admin, types["SHORTAGE"]["id"], andina, title="=HYPERLINK(x)")
    inc_a2 = new_incident(client, admin, types["SHORTAGE"]["id"], andina, title="+SUMA(1;2)")
    inc_a3 = new_incident(client, admin, types["DAMAGED_GOODS"]["id"], andina, title="-2+3")
    inc_b = new_incident(client, admin, types["DELAY"]["id"], plata, title="@SUM(A1:A2)")
    run_sql(
        app, "UPDATE incidents SET created_at = :t WHERE id = :id", t=ts(3, 10), id=inc_a1["id"]
    )
    run_sql(
        app, "UPDATE incidents SET created_at = :t WHERE id = :id", t=ts(4, 10), id=inc_a2["id"]
    )
    run_sql(
        app, "UPDATE incidents SET created_at = :t WHERE id = :id", t=ts(10, 10), id=inc_a3["id"]
    )
    run_sql(app, "UPDATE incidents SET created_at = :t WHERE id = :id", t=ts(5, 10), id=inc_b["id"])
    # Incident evidences of A: two uploaded, one voided -> one listed.
    keep = ok(upload(client, admin, inc_a1["id"]), 201)
    drop = ok(upload(client, admin, inc_a1["id"], content=INCIDENT_PNG + b"x", name="b.png"), 201)
    ok(void_evidence(client, admin, inc_a1["id"], drop["id"]))
    world["incidents"] = {"A1": inc_a1, "A2": inc_a2, "A3": inc_a3, "B": inc_b}
    world["incident_evidence"] = {"kept": keep["id"], "voided": drop["id"]}
    binc = ok(upload(client, admin, inc_b["id"]), 201)
    world["b_incident_evidence"] = binc["id"]

    # ---- documents: receipt evidence and request attachment of A and B --------------------
    def receipt_evidence(receipt_id):
        response = client.post(
            f"{API}/receipts/{receipt_id}/evidences",
            data={"file": (io.BytesIO(PDF), "remito.pdf", "application/pdf")},
            headers=admin,
            content_type="multipart/form-data",
        )
        return ok(response, 201)

    world["receipt_evidence_a"] = receipt_evidence(receipt["id"])["id"]
    b_receipt_id = fetch(app, "SELECT id FROM receipts WHERE customer_id = :c LIMIT 1", c=plata)[0][
        "id"
    ]
    world["receipt_evidence_b"] = receipt_evidence(str(b_receipt_id))["id"]
    draft = create_request(client, admin, base["wid"], [(main["id"], 1)], customer_id=andina)
    attachment = client.post(
        f"{API}/requests/{draft['id']}/attachments",
        data={"file": (io.BytesIO(PDF), "oc.pdf", "application/pdf")},
        headers=admin,
        content_type="multipart/form-data",
    )
    world["request_attachment_a"] = ok(attachment, 201)["id"]
    # Evidence ids of the deliveries of A (non voided) for the listing assertions.
    world["delivery_evidences_a"] = [
        str(r["id"])
        for r in fetch(
            app,
            "SELECT id FROM delivery_evidences WHERE customer_id = :c AND voided_at IS NULL",
            c=andina,
        )
    ]
    world["delivery_evidences_b"] = [
        str(r["id"])
        for r in fetch(
            app,
            "SELECT id FROM delivery_evidences WHERE customer_id = :c AND voided_at IS NULL",
            c=plata,
        )
    ]

    # ---- users ----------------------------------------------------------------------------
    world["h_andina"] = login_headers(client, "cliente.andina@trace.local")
    world["h_plata"] = login_headers(client, "cliente.plata@trace.local")
    world["h_audit"] = login_headers(client, "auditor@trace.local")
    world["h_operator"] = login_headers(client, "operador@trace.local")
    world["h_reader"] = make_login(client, admin, "lector@trace.local", ["reports.read"])
    world["h_exporter_only"] = make_login(
        client, admin, "solo-exporta@trace.local", ["reports.export"]
    )
    world["h_nothing"] = make_login(client, admin, "nada@trace.local", ["customers.read"])
    # Internal user scoped to Andina only (role scope).
    scoped_id = create_user(client, admin, "alcance@trace.local")
    assign_role(client, admin, scoped_id, _role_ids(client, admin)["SUPERVISOR"], andina)
    world["h_scoped_andina"] = login_headers(client, "alcance@trace.local", TEST_PASSWORD)
    carrier_row = make_carrier(client, admin, "TRANSX")
    carrier_login = lambda email, password: login_headers(client, email, password)  # noqa: E731
    _, world["h_carrier"] = carrier_user(
        client, admin, carrier_login, carrier_row["id"], "chofer-rep@trace.local"
    )
    # A carrier user whose role (wrongly) holds reports permissions: the service still refuses it
    # (the API does not let a carrier user hold any other role, so the grant is written directly;
    # the reference snapshot restores role_permissions when the module ends).
    run_sql(
        app,
        "INSERT INTO role_permissions (role_id, permission_id) "
        "SELECT r.id, p.id FROM roles r, permissions p "
        "WHERE r.name = 'CARRIER' AND p.code IN ('reports.read', 'reports.export')",
    )
    world["h_carrier_reports"] = login_headers(client, "chofer-rep@trace.local", TEST_PASSWORD)

    # A dispatch document (a dispatch may mix customers): it must never reach the portal.
    dispatch_id = fetch(app, "SELECT id FROM dispatches ORDER BY created_at LIMIT 1")[0]["id"]
    document = client.post(
        f"{API}/dispatches/{dispatch_id}/documents",
        data={
            "file": (io.BytesIO(PDF), "remito-despacho.pdf", "application/pdf"),
            "document_type": "REMITO",
        },
        headers=admin,
        content_type="multipart/form-data",
    )
    world["dispatch_document"] = ok(document, 201)["id"]
    return world
