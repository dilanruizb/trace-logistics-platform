"""Helpers for the audit / traceability tests (Etapa 9).

``audit_log`` is filled by PostgreSQL triggers; these helpers read it with plain SQL (never through
the API under test) and build a complete end-to-end "world" (receipts, order, shipments, deliveries,
incidents) through the real API.
"""

from __future__ import annotations

import uuid
from typing import Any

import sqlalchemy as sa

from app.extensions import db
from tests.helpers import API, DEMO_PASSWORD

AUDIT_COLUMNS = (
    "id, audit_id, occurred_at, entity_type, entity_id, operation, event_type, customer_id, "
    "actor_user_id, actor_type, source, request_id, ip_address, status_from, status_to, changes, "
    "redacted_columns, prev_hash, row_hash"
)


def audit_rows(app, where: str = "true", **params: Any) -> list[dict[str, Any]]:
    """Rows of ``audit_log`` (oldest first) matching a SQL ``where`` with bound params."""
    with app.app_context():
        result = db.session.execute(
            sa.text(f"SELECT {AUDIT_COLUMNS} FROM audit_log WHERE {where} ORDER BY id"),  # noqa: S608
            params,
        )
        rows = [dict(row._mapping) for row in result]
        db.session.remove()
    return rows


def entity_rows(app, entity_type: str, entity_id) -> list[dict[str, Any]]:
    return audit_rows(
        app,
        "entity_type = :t AND entity_id = :i",
        t=entity_type,
        i=uuid.UUID(str(entity_id)),
    )


def audit_count(app, where: str = "true", **params: Any) -> int:
    with app.app_context():
        statement = sa.text(f"SELECT count(*) FROM audit_log WHERE {where}")  # noqa: S608
        value = db.session.scalar(statement, params)
        db.session.remove()
    return int(value)


def sql(app, statement: str, **params: Any) -> Any:
    """Run one statement in its own transaction (committed); returns the scalar, if any."""
    with app.app_context():
        result = db.session.execute(sa.text(statement), params)
        value = result.scalar() if result.returns_rows else None
        db.session.commit()
        db.session.remove()
    return value


def reset_audit(app) -> None:
    """Empty ``audit_log`` (identity restarted) and the publication watermark."""
    with app.app_context():
        db.session.execute(sa.text("TRUNCATE audit_log RESTART IDENTITY"))
        db.session.execute(sa.text("TRUNCATE audit_publication"))
        db.session.execute(
            sa.text("INSERT INTO audit_publication (id, last_audit_id) VALUES (1, 0)")
        )
        db.session.commit()
        db.session.remove()


def tamper(app, statement: str, **params: Any) -> None:
    """Run ``statement`` with triggers disabled (``session_replication_role = replica``, needs a
    superuser). The only way to alter ``audit_log`` on purpose: the append-only trigger would
    refuse it otherwise. The role is restored to ``origin`` before the connection returns."""
    with app.app_context(), db.engine.connect() as connection:
        connection.execute(sa.text("SET session_replication_role = replica"))
        try:
            connection.execute(sa.text(statement), params)
            connection.commit()
        finally:
            connection.rollback()
            connection.execute(sa.text("SET session_replication_role = origin"))
            connection.commit()


def age_audit_rows(app, seconds: int = 120) -> None:
    """Make every ``audit_log`` row look ``seconds`` older (publication only takes rows > 30 s
    old). Changes ``occurred_at`` -- part of the hash -- so the chain is rehashed afterwards."""
    tamper(
        app,
        "UPDATE audit_log SET occurred_at = occurred_at - make_interval(secs => :s)",
        s=seconds,
    )
    rehash_audit_log(app)


def rehash_audit_log(app) -> None:
    """Recompute ``row_hash`` / ``prev_hash`` of every row, in id order, per entity. Used after
    the tests deliberately shift ``occurred_at`` so the chain stays valid."""
    with app.app_context(), db.engine.connect() as connection:
        connection.execute(sa.text("SET session_replication_role = replica"))
        try:
            ids = (
                connection.execute(sa.text("SELECT id FROM audit_log ORDER BY id")).scalars().all()
            )
            for row_id in ids:
                connection.execute(
                    sa.text(
                        "UPDATE audit_log a SET prev_hash = ("
                        "SELECT b.row_hash FROM audit_log b WHERE b.entity_type = a.entity_type "
                        "AND b.entity_id = a.entity_id AND b.id < a.id ORDER BY b.id DESC "
                        "LIMIT 1) WHERE a.id = :i"
                    ),
                    {"i": row_id},
                )
                connection.execute(
                    sa.text(
                        "UPDATE audit_log a SET row_hash = trace_audit_row_hash(a) WHERE a.id = :i"
                    ),
                    {"i": row_id},
                )
            connection.commit()
        finally:
            connection.rollback()
            connection.execute(sa.text("SET session_replication_role = origin"))
            connection.commit()


def login_headers(client, email: str, password: str = DEMO_PASSWORD) -> dict[str, str]:
    response = client.post(f"{API}/auth/login", json={"email": email, "password": password})
    assert response.status_code == 200, response.get_json()
    return {"Authorization": f"Bearer {response.get_json()['access_token']}"}


def get(client, path: str, headers: dict[str, str], status: int = 200, **query: Any) -> Any:
    response = client.get(f"{API}{path}", headers=headers, query_string=query or None)
    assert response.status_code == status, (path, response.status_code, response.get_json())
    return response.get_json()


# --------------------------------------------------------------------------- end-to-end world
def build_world(client, demo_data: dict[str, Any]) -> dict[str, Any]:
    """Receipts (partial with damage / lot / serials), a picked order split into two shipments
    (A: failed attempt -> reschedule -> delivered; B: failed -> returned), two incidents, plus a
    product / receipt of the other customer. Everything through the API, as the demo admin."""
    from tests.catalog_helpers import create_product
    from tests.deliveries_helpers import (
        attempt,
        fail_attempt,
        reschedule,
        return_shipment,
        returns_location,
    )
    from tests.incidents_helpers import new_incident, types_by_code
    from tests.inventory_helpers import create_order, receive
    from tests.shipments_helpers import (
        confirm_dispatch,
        create_dispatch,
        make_carrier,
        ok,
        order_env,
        picked_order,
    )

    admin = login_headers(client, "admin@trace.local")
    sup = login_headers(client, "supervisor@trace.local")
    andina, plata = demo_data["andina"], demo_data["plata"]
    tag = uuid.uuid4().hex[:5].upper()
    world: dict[str, Any] = {"tag": tag, "andina": andina, "plata": plata, "admin": admin}
    world["headers"] = {
        "admin": admin,
        "supervisor": sup,
        "auditor": login_headers(client, "auditor@trace.local"),
        "operator": login_headers(client, "operador@trace.local"),
        "andina": login_headers(client, "cliente.andina@trace.local"),
        "plata": login_headers(client, "cliente.plata@trace.local"),
    }
    env = order_env(client, admin, {"andina": andina, "plata": plata}, "E9" + tag[:3])
    wh = env["wh"]
    world["wh"] = wh
    world["warehouse_code"] = wh["code"]

    p1 = create_product(client, admin, andina, sku=f"E9-{tag}-P1", name="Producto E9 plano")
    p2 = create_product(
        client, admin, andina, sku=f"E9-{tag}-LOT", name="Producto E9 lote", tracking_type="LOT"
    )
    p3 = create_product(
        client, admin, andina, sku=f"E9-{tag}-SER", name="Producto E9 serie", tracking_type="SERIAL"
    )
    pp = create_product(client, admin, plata, sku=f"E9-{tag}-PLATA", name="Producto E9 Plata")
    world.update(p1=p1["id"], p2=p2["id"], p3=p3["id"], plata_product=pp["id"], sku=p1["sku"])

    ro1 = create_order(client, admin, andina, wh["warehouse"], [(p1["id"], 20)])
    r1 = ok(
        receive(
            client,
            admin,
            ro1["id"],
            wh["P01"],
            [{"order_line_id": ro1["lines"][0]["id"], "quantity": "15", "damaged_quantity": "2"}],
        ),
        201,
    )
    ro2 = create_order(client, admin, andina, wh["warehouse"], [(p2["id"], 10)])
    r2 = ok(
        receive(
            client,
            admin,
            ro2["id"],
            wh["P02"],
            [
                {
                    "order_line_id": ro2["lines"][0]["id"],
                    "quantity": "10",
                    "lot_code": f"LOT-{tag}",
                }
            ],
        ),
        201,
    )
    ro3 = create_order(client, admin, andina, wh["warehouse"], [(p3["id"], 3)])
    serials = [f"SN-{tag}-{i}" for i in (1, 2, 3)]
    r3 = ok(
        receive(
            client,
            admin,
            ro3["id"],
            wh["P03"],
            [
                {
                    "order_line_id": ro3["lines"][0]["id"],
                    "quantity": "3",
                    "serial_numbers": serials,
                }
            ],
        ),
        201,
    )
    roP = create_order(client, admin, plata, wh["warehouse"], [(pp["id"], 5)])
    rP = ok(
        receive(
            client,
            admin,
            roP["id"],
            wh["P03"],
            [{"order_line_id": roP["lines"][0]["id"], "quantity": "5"}],
        ),
        201,
    )
    world.update(ro1=ro1["id"], r1=r1["id"], r2=r2["id"], r3=r3["id"], rP=rP["id"], roP=roP["id"])
    world["lot"] = get(client, "/lots", admin, product_id=p2["id"])["items"][0]["id"]
    world["serial"] = get(client, "/serials", admin, product_id=p3["id"])["items"][0]["id"]
    world["serial_numbers"] = serials
    world["lot_code"] = f"LOT-{tag}"

    order = picked_order(client, admin, sup, env, p1["id"], 10)
    world.update(order=order["id"], order_number=order["number"])
    carrier = make_carrier(client, admin, code="E9" + tag)
    world["carrier"] = carrier["id"]
    line = order["lines"][0]

    def ship(quantity: int):
        shipment = ok(
            client.post(
                f"{API}/orders/{order['id']}/shipments",
                json={"carrier_id": carrier["id"], "carrier_service_id": carrier["service"]["id"]},
                headers=admin,
            ),
            201,
        )
        ok(
            client.post(
                f"{API}/shipments/{shipment['id']}/packages",
                json={
                    "package_type": "BOX",
                    "weight_kg": "2.5",
                    "items": [{"order_line_id": line["id"], "quantity": str(quantity)}],
                },
                headers=admin,
            ),
            201,
        )
        ok(client.post(f"{API}/shipments/{shipment['id']}/mark-ready", headers=admin))
        dispatch = ok(
            create_dispatch(client, admin, wh["warehouse"], carrier["id"], [shipment["id"]]), 201
        )
        ok(confirm_dispatch(client, admin, dispatch["id"]))
        for status in ("IN_TRANSIT", "OUT_FOR_DELIVERY"):
            response = client.post(
                f"{API}/shipments/{shipment['id']}/tracking-events",
                json={"status": status},
                headers=admin,
            )
            assert response.status_code == 201, response.get_json()
        return shipment, dispatch

    ship_a, dispatch_a = ship(6)
    assert fail_attempt(client, admin, ship_a["id"]).status_code in (200, 201)
    ok(reschedule(client, admin, ship_a["id"], "2099-01-01"))
    delivered = attempt(client, admin, ship_a["id"])
    assert delivered.status_code in (200, 201), delivered.get_json()
    ship_b, _ = ship(4)
    returns = returns_location(client, {"admin": admin, "wid": wh["warehouse"]})
    assert fail_attempt(client, admin, ship_b["id"]).status_code in (200, 201)
    returned = return_shipment(client, admin, ship_b["id"], returns)
    assert returned.status_code in (200, 201), returned.get_json()
    world.update(
        shipA=ship_a["id"],
        shipB=ship_b["id"],
        dispA=dispatch_a["id"],
        shipA_number=ship_a.get("number"),
        shipB_number=ship_b.get("number"),
    )

    types = types_by_code(client, admin)
    inc1 = new_incident(
        client,
        admin,
        types["FAILED_DELIVERY"]["id"],
        andina,
        related={"type": "SHIPMENT", "id": ship_b["id"]},
        title="Entrega fallida E9",
    )
    discrepancies = get(client, "/discrepancies", admin, customer_id=str(andina))["items"]
    disc = next(d for d in discrepancies if d.get("receipt_order_id") == ro1["id"])
    inc2 = new_incident(
        client,
        admin,
        types["DAMAGED_GOODS"]["id"],
        andina,
        related={"type": "RECEIPT_DISCREPANCY", "id": disc["id"]},
        title="Daño en recepción E9",
    )
    world.update(inc1=inc1["id"], inc2=inc2["id"], disc=disc["id"], inc1_number=inc1.get("number"))

    # One internal and one public comment on the first incident (internal events must stay
    # hidden from customers).
    from tests.incidents_helpers import add_comment

    ok(add_comment(client, admin, inc1["id"], "Nota interna E9 SECRETA", is_internal=True), 201)
    ok(add_comment(client, admin, inc1["id"], "Comentario público E9", is_internal=False), 201)

    # Extra actors: AUDITORs scoped to one customer each, a LOGISTICS_ADMIN and a carrier user.
    from tests.helpers import TEST_PASSWORD, assign_role, create_user, role_ids
    from tests.shipments_helpers import carrier_user

    roles = role_ids(client, admin)
    for key, customer in (("aud_andina", andina), ("aud_plata", plata)):
        user_id = create_user(client, admin, f"{key}@trace.local")
        assign_role(client, admin, user_id, roles["AUDITOR"], customer)
        world["headers"][key] = login_headers(client, f"{key}@trace.local", TEST_PASSWORD)
    user_id = create_user(client, admin, "logadmin@trace.local")
    assign_role(client, admin, user_id, roles["LOGISTICS_ADMIN"])
    world["headers"]["logadmin"] = login_headers(client, "logadmin@trace.local", TEST_PASSWORD)
    _, world["headers"]["carrier"] = carrier_user(
        client,
        admin,
        lambda email, password: login_headers(client, email, password),
        carrier["id"],
        "chofer-e9@trace.local",
    )
    return world
