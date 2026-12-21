"""Etapa 9: ``/api/v1/audit`` -- listing, filters, pagination, detail, entity history, entity types,
422 validation, permissions by role and customer isolation of scoped internal users.

Read-only over the dataset built once through the API (``world`` fixture).
"""

from __future__ import annotations

import itertools
import math
import uuid

import pytest
import sqlalchemy as sa

from app.extensions import db
from tests.audit_helpers import audit_count, audit_rows, entity_rows, sql
from tests.helpers import assert_error

API = "/api/v1"


def _get(world, path: str, who: str = "auditor", **query):
    headers = world["headers"].get(who, {}) if who else {}
    return world["client"].get(f"{API}{path}", headers=headers, query_string=query or None)


def _ok(world, path: str, who: str = "auditor", **query):
    response = _get(world, path, who, **query)
    assert response.status_code == 200, (path, query, response.get_json())
    return response.get_json()


def _user(world, email: str) -> str:
    return str(sql(world["app"], "SELECT id FROM users WHERE email = :e", e=email))


# ------------------------------------------------------------------------------- listing
def test_listing_shape_order_and_pagination(world):
    total = audit_count(world["app"])
    page = _ok(world, "/audit/events", page_size=25)
    assert set(page) == {"items", "page", "page_size", "total", "pages"}
    assert page["total"] >= total and page["page"] == 1 and page["page_size"] == 25
    assert page["pages"] == math.ceil(page["total"] / 25) and len(page["items"]) == 25
    item = page["items"][0]
    assert set(item) == {
        "audit_id",
        "occurred_at",
        "entity_type",
        "entity_id",
        "operation",
        "event_type",
        "customer_id",
        "customer_name",
        "actor_user_id",
        "actor",
        "actor_type",
        "source",
        "request_id",
        "ip_address",
        "status_from",
        "status_to",
        "redacted_columns",
    }
    assert "changes" not in item and "row_hash" not in item  # only in the detail
    # newest first: occurred_at never increases along the page
    moments = [i["occurred_at"] for i in page["items"]]
    assert moments == sorted(moments, reverse=True)

    second = _ok(world, "/audit/events", page_size=25, page=2)
    first_ids = {i["audit_id"] for i in page["items"]}
    assert first_ids.isdisjoint(i["audit_id"] for i in second["items"])
    last_page = _ok(world, "/audit/events", page_size=25, page=page["pages"])
    assert 1 <= len(last_page["items"]) <= 25
    beyond = _ok(world, "/audit/events", page_size=25, page=page["pages"] + 1)
    assert beyond["items"] == [] and beyond["total"] == page["total"]
    default = _ok(world, "/audit/events")
    assert default["page_size"] == 20 and len(default["items"]) == 20


def test_listing_pagination_is_stable_and_complete(world):
    seen: list[str] = []
    page = 1
    while True:
        data = _ok(world, "/audit/events", page_size=100, page=page, entity_type="orders")
        seen.extend(i["audit_id"] for i in data["items"])
        if page >= data["pages"]:
            break
        page += 1
    assert len(seen) == len(set(seen)) == data["total"]
    assert data["total"] == audit_count(world["app"], "entity_type = 'orders'")


def test_actor_and_customer_names_are_resolved(world):
    admin_id = _user(world, "admin@trace.local")
    data = _ok(world, "/audit/events", entity_type="orders", operation="INSERT")
    row = data["items"][0]
    supervisor_id = _user(world, "supervisor@trace.local")  # the approval converts the request
    assert row["actor"] == {"id": supervisor_id, "full_name": "Sofía Supervisora"}
    assert row["actor_user_id"] == supervisor_id
    assert row["customer_name"] == "Distribuidora Andina S.A."
    system = _ok(world, "/audit/events", actor_id=admin_id, page_size=1)
    assert system["items"][0]["actor"]["full_name"] == "Admin TRACE"
    seeded = _ok(world, "/audit/events", source="UNKNOWN", page_size=1)
    assert seeded["items"][0]["actor"] is None and seeded["items"][0]["actor_type"] == "SYSTEM"


# ------------------------------------------------------------------------------- filters
def test_filters_by_entity_and_type(world):
    shipment = _ok(world, "/audit/events", entity_type="shipments", entity_id=world["shipA"])
    assert shipment["total"] == audit_count(
        world["app"], "entity_id = :i", i=uuid.UUID(world["shipA"])
    )
    assert {i["entity_id"] for i in shipment["items"]} == {world["shipA"]}
    created = _ok(world, "/audit/events", event_type="orders.created")
    assert created["total"] == 1 and created["items"][0]["entity_id"] == world["order"]
    inserts = _ok(world, "/audit/events", entity_type="incidents", operation="INSERT")
    assert {i["entity_id"] for i in inserts["items"]} == {world["inc1"], world["inc2"]}
    updates = _ok(world, "/audit/events", entity_type="shipments", operation="UPDATE")
    assert updates["total"] > 0 and {i["operation"] for i in updates["items"]} == {"UPDATE"}
    assert (
        _ok(world, "/audit/events", entity_type="shipments", entity_id=world["order"])["total"] == 0
    )


def test_filters_by_status_actor_source_and_request(world):
    delivered = _ok(world, "/audit/events", entity_type="shipments", status_to="DELIVERED")
    assert delivered["total"] == 1
    item = delivered["items"][0]
    assert (
        item["entity_id"] == world["shipA"]
        and item["status_from"]
        and item["status_to"] == "DELIVERED"
    )

    admin_id = _user(world, "admin@trace.local")
    by_actor = _ok(world, "/audit/events", actor_id=admin_id, page_size=100)
    assert by_actor["total"] > 100 and {i["actor_user_id"] for i in by_actor["items"]} == {admin_id}
    assert _ok(world, "/audit/events", actor_id=str(uuid.uuid4()))["total"] == 0

    api = _ok(world, "/audit/events", source="API", page_size=100)
    assert {i["source"] for i in api["items"]} == {"API"}
    seed = _ok(world, "/audit/events", source="UNKNOWN", page_size=100)
    assert seed["total"] > 0 and {i["actor_type"] for i in seed["items"]} == {"SYSTEM"}
    assert _ok(world, "/audit/events", source="CLI")["total"] == 0
    assert _ok(world, "/audit/events", source="WEBHOOK")["total"] == 0

    sample = _ok(world, "/audit/events", entity_type="orders", operation="INSERT")["items"][0]
    request = _ok(world, "/audit/events", request_id=sample["request_id"], page_size=100)
    assert request["total"] >= 1
    assert {i["request_id"] for i in request["items"]} == {sample["request_id"]}
    assert sample["audit_id"] in {i["audit_id"] for i in request["items"]}


def test_filters_by_customer(world):
    plata = _ok(world, "/audit/events", customer_id=str(world["plata"]), page_size=100)
    assert plata["total"] > 0
    assert {i["customer_id"] for i in plata["items"]} == {str(world["plata"])}
    assert world["plata_product"] in {i["entity_id"] for i in plata["items"]}
    assert world["p1"] not in {i["entity_id"] for i in plata["items"]}
    assert _ok(world, "/audit/events", customer_id=str(uuid.uuid4()))["total"] == 0


def test_filters_by_date_range_and_text(world):
    today = _ok(world, "/audit/events")["items"][0]["occurred_at"][:10]
    day = _ok(world, "/audit/events", date_from=today, date_to=today, page_size=1)
    assert day["total"] == _ok(world, "/audit/events", page_size=1)["total"]  # whole day inclusive
    assert _ok(world, "/audit/events", date_from="2099-01-01")["total"] == 0
    assert _ok(world, "/audit/events", date_to="2000-01-01")["total"] == 0
    cut = _ok(world, "/audit/events", entity_type="orders", operation="INSERT")["items"][0]
    exact = _ok(
        world,
        "/audit/events",
        date_from=cut["occurred_at"],
        date_to=cut["occurred_at"],
        page_size=100,
    )
    assert cut["audit_id"] in {i["audit_id"] for i in exact["items"]}  # datetime bounds inclusive
    assert _ok(world, "/audit/events", date_from=f"{today}T00:00:00Z", page_size=1)["total"] > 0

    by_event = _ok(world, "/audit/events", q="orders.status", page_size=100)
    assert by_event["total"] > 0 and all("orders" in i["event_type"] for i in by_event["items"])
    by_entity = _ok(world, "/audit/events", q=world["inc1"][:13])
    assert world["inc1"] in {i["entity_id"] for i in by_entity["items"]}
    assert _ok(world, "/audit/events", q="no-existe-esto-xyz")["total"] == 0
    # like wildcards in the text are escaped, not interpreted
    assert _ok(world, "/audit/events", q="%")["total"] == 0
    underscore = sql(
        world["app"],
        "SELECT count(*) FROM audit_log WHERE strpos(event_type, '_') > 0 "
        "OR strpos(entity_type, '_') > 0 OR strpos(coalesce(request_id, ''), '_') > 0 "
        "OR strpos(coalesce(ip_address, ''), '_') > 0 OR strpos(entity_id::text, '_') > 0",
    )
    assert _ok(world, "/audit/events", q="_")["total"] == underscore  # literal, not a wildcard
    assert 0 < underscore < _ok(world, "/audit/events")["total"]

    combo = _ok(
        world,
        "/audit/events",
        entity_type="shipments",
        operation="UPDATE",
        source="API",
        customer_id=str(world["andina"]),
        date_from=today,
        page_size=100,
    )
    assert combo["total"] > 0
    assert {(i["entity_type"], i["operation"], i["source"]) for i in combo["items"]} == {
        ("shipments", "UPDATE", "API")
    }


@pytest.mark.parametrize(
    "query",
    [
        {"page": 0},
        {"page": 1_000_001},
        {"page_size": 0},
        {"page_size": 101},
        {"page": "x"},
        {"operation": "TRUNCATE"},
        {"source": "MAGIA"},
        {"entity_id": "no-es-uuid"},
        {"actor_id": "no-es-uuid"},
        {"customer_id": "1"},
        {"date_from": "ayer"},
        {"date_to": "2026-13-45"},
        {"entity_type": ""},
        {"q": "x" * 101},
        {"foo": "bar"},
    ],
)
def test_invalid_list_queries_are_422(world, query):
    assert_error(_get(world, "/audit/events", **query), 422, "validation_error")


def test_reversed_date_range_is_422(world):
    error = assert_error(
        _get(world, "/audit/events", date_from="2030-01-01", date_to="2020-01-01"),
        422,
        "invalid_date_range",
    )
    assert "date_to" in str(error["details"])


# ------------------------------------------------------------------------------- detail / history
def test_event_detail_has_diff_and_hash_chain(world):
    listed = _ok(world, "/audit/events", entity_type="shipments", entity_id=world["shipA"])
    audit_id = listed["items"][0]["audit_id"]
    detail = _ok(world, f"/audit/events/{audit_id}")
    stored = audit_rows(world["app"], "audit_id = :a", a=uuid.UUID(audit_id))[0]
    assert detail["changes"] == stored["changes"]
    assert detail["row_hash"] == stored["row_hash"] and detail["prev_hash"] == stored["prev_hash"]
    assert len(detail["row_hash"]) == 64
    assert {k: v for k, v in detail.items() if k in listed["items"][0]} == listed["items"][0]
    # an UPDATE shows old/new per column
    update = _ok(world, "/audit/events", entity_type="shipments", operation="UPDATE")["items"][0]
    changes = _ok(world, f"/audit/events/{update['audit_id']}")["changes"]
    assert changes and all(set(v) == {"old", "new"} for v in changes.values())


def test_unknown_event_is_404(world):
    assert_error(_get(world, f"/audit/events/{uuid.uuid4()}"), 404, "not_found")
    assert _get(world, "/audit/events/no-es-un-uuid").status_code == 404


def test_entity_history_is_chronological_and_chained(world):
    history = _ok(world, f"/audit/entities/shipments/{world['shipA']}")
    items = history["items"]
    assert history["total"] == len(items) >= 4
    assert items[0]["event_type"] == "shipments.created" and items[0]["prev_hash"] is None
    for previous, current in itertools.pairwise(items):
        assert current["prev_hash"] == previous["row_hash"]
        assert current["occurred_at"] >= previous["occurred_at"]
    assert all("changes" in i for i in items)
    assert [i["audit_id"] for i in items] == [
        str(r["audit_id"]) for r in entity_rows(world["app"], "shipments", world["shipA"])
    ]
    paged = _ok(world, f"/audit/entities/shipments/{world['shipA']}", page_size=2, page=2)
    assert [i["audit_id"] for i in paged["items"]] == [i["audit_id"] for i in items[2:4]]
    empty = _ok(world, f"/audit/entities/shipments/{uuid.uuid4()}")
    assert empty["items"] == [] and empty["total"] == 0


def test_entity_history_validation(world):
    error = assert_error(
        _get(world, f"/audit/entities/no_existe/{world['shipA']}"), 422, "invalid_entity_type"
    )
    assert "entity_type" in str(error["details"])
    assert _get(world, "/audit/entities/shipments/no-uuid").status_code == 404
    assert_error(
        _get(world, f"/audit/entities/shipments/{world['shipA']}", page_size=101),
        422,
        "validation_error",
    )
    assert_error(
        _get(world, f"/audit/entities/shipments/{world['shipA']}", foo=1), 422, "validation_error"
    )


def test_users_history_never_exposes_the_password_hash(world):
    admin_id = _user(world, "admin@trace.local")
    history = _ok(world, f"/audit/entities/users/{admin_id}")
    assert history["items"]
    text = str(history)
    assert "password_hash" not in {k for i in history["items"] for k in i["changes"]}
    assert "$argon" not in text and "$2b$" not in text and "argon2" not in text
    created = [i for i in history["items"] if i["operation"] == "INSERT"]
    assert created and created[0]["redacted_columns"] == ["password_hash"]


# ------------------------------------------------------------------------------- entity types
def test_entity_types_match_the_installed_triggers(world):
    data = _ok(world, "/audit/entity-types")
    types = {i["entity_type"]: i["label"] for i in data["items"]}
    with app_ctx(world) as session:
        tables = set(
            session.scalars(
                sa.text(
                    "SELECT replace(tgname, 'trg_audit_', '') FROM pg_trigger "
                    "WHERE NOT tgisinternal AND tgname LIKE 'trg\\_audit\\_%' "
                    "AND tgname NOT IN ('trg_audit_log_immutable', 'trg_audit_publication_guard')"
                )
            )
        )
    assert set(types) == tables
    assert len(types) == 53
    assert all(label and label != key for key, label in types.items())
    assert types["orders"] == "Pedidos" and types["shipments"] == "Envíos"
    assert [i["label"].lower() for i in data["items"]] == sorted(
        i["label"].lower() for i in data["items"]
    )
    # every type seen in the log is in the catalogue
    seen = {r["entity_type"] for r in audit_rows(world["app"])}
    assert seen <= set(types)
    # excluded on purpose
    assert not {
        "inventory_balances",
        "order_events",
        "shipment_tracking_events",
        "permissions",
    } & set(types)


class app_ctx:
    def __init__(self, world):
        self.world = world

    def __enter__(self):
        self.context = self.world["app"].app_context()
        self.context.__enter__()
        return db.session

    def __exit__(self, *exc):
        db.session.remove()
        self.context.__exit__(*exc)


# ------------------------------------------------------------------------------- permissions
READ_PATHS = (
    "/audit/events",
    "/audit/entity-types",
    "/audit/integrity",
    "/audit/entities/shipments/{shipA}",
    "/audit/events/{audit_id}",
)


def _paths(world):
    audit_id = _ok(world, "/audit/events", page_size=1)["items"][0]["audit_id"]
    return [p.format(shipA=world["shipA"], audit_id=audit_id) for p in READ_PATHS]


def test_admin_auditor_and_logistics_admin_can_read(world):
    for who in ("admin", "auditor", "logadmin"):
        for path in _paths(world):
            status = _get(world, path, who).status_code
            if who == "logadmin" and path == "/audit/integrity":
                assert status == 403  # audit.verify: SUPER_ADMIN and AUDITOR only
            else:
                assert status == 200, (who, path)


@pytest.mark.parametrize("who", ["supervisor", "operator"])
def test_supervisor_and_operator_are_forbidden(world, who):
    for path in _paths(world):
        error = assert_error(_get(world, path, who), 403, "forbidden")
        assert error["details"]["required_permissions"]


@pytest.mark.parametrize("who", ["andina", "plata"])
def test_customer_users_get_internal_user_required(world, who):
    for path in _paths(world):
        assert_error(_get(world, path, who), 403, "internal_user_required")


def test_carrier_users_are_forbidden(world):
    for path in _paths(world):
        assert _get(world, path, "carrier").status_code == 403


def test_unauthenticated_requests_are_401(world):
    for path in _paths(world):
        assert_error(_get(world, path, None), 401)


def test_auditor_cannot_write_anything(world):
    client, headers = world["client"], world["headers"]["auditor"]
    attempts = [
        ("post", f"{API}/products", {"sku": "NOPE", "name": "x", "unit_of_measure": "UNIT"}),
        ("post", f"{API}/customers", {"business_name": "X", "tax_identifier": "1"}),
        ("patch", f"{API}/customers/{world['andina']}", {"notes": "hack"}),
        (
            "post",
            f"{API}/incidents",
            {"type_id": str(uuid.uuid4()), "title": "x", "description": "y"},
        ),
        (
            "post",
            f"{API}/users",
            {"email": "x@x.test", "password": "Clave-123456!", "first_name": "a", "last_name": "b"},
        ),
        ("post", f"{API}/audit/events", {}),
    ]
    before = audit_count(world["app"])
    for method, path, body in attempts:
        response = getattr(client, method)(path, json=body, headers=headers)
        assert response.status_code in (403, 404, 405, 422), (method, path, response.status_code)
        assert response.status_code != 201
    assert audit_count(world["app"]) == before  # nothing was written (logins aside)


# ------------------------------------------------------------------------------- scoped isolation
def test_scoped_internal_user_only_sees_its_customer(world):
    andina, plata = str(world["andina"]), str(world["plata"])
    mine = _ok(world, "/audit/events", "aud_andina", page_size=100)
    assert mine["total"] > 0
    assert {i["customer_id"] for i in mine["items"]} == {andina}
    # no global rows (warehouses, carriers: customer_id NULL) and nothing from Plata
    everything = []
    page = 1
    while True:
        data = _ok(world, "/audit/events", "aud_andina", page_size=100, page=page)
        everything.extend(data["items"])
        if page >= data["pages"]:
            break
        page += 1
    assert {i["customer_id"] for i in everything} == {andina}
    assert not {i["entity_type"] for i in everything} & {"warehouses", "carriers"}
    assert world["plata_product"] not in {i["entity_id"] for i in everything}
    total_andina = audit_count(world["app"], "customer_id = :c", c=world["andina"])
    assert mine["total"] == total_andina

    # explicit filters cannot widen the scope
    assert _ok(world, "/audit/events", "aud_andina", customer_id=plata)["total"] == 0
    assert _ok(world, "/audit/events", "aud_andina", entity_type="warehouses")["total"] == 0
    assert _ok(world, "/audit/events", "aud_andina", entity_id=world["plata_product"])["total"] == 0

    # the other customer's scoped auditor sees the mirror image
    theirs = _ok(world, "/audit/events", "aud_plata", page_size=100)
    assert {i["customer_id"] for i in theirs["items"]} == {plata}
    assert world["plata_product"] in {i["entity_id"] for i in theirs["items"]}
    assert not {i["audit_id"] for i in theirs["items"]} & {i["audit_id"] for i in everything}


def test_scoped_internal_user_cannot_open_foreign_events_or_histories(world):
    foreign = _ok(world, "/audit/events", customer_id=str(world["plata"]), page_size=1)["items"][0]
    assert_error(
        _get(world, f"/audit/events/{foreign['audit_id']}", "aud_andina"), 404, "not_found"
    )
    assert _get(world, f"/audit/events/{foreign['audit_id']}", "aud_plata").status_code == 200
    history = _ok(world, f"/audit/entities/products/{world['plata_product']}", "aud_andina")
    assert history["items"] == [] and history["total"] == 0
    assert (
        _ok(world, f"/audit/entities/products/{world['plata_product']}", "aud_plata")["total"] >= 1
    )
    # global entities need a global scope
    assert (
        _ok(world, f"/audit/entities/warehouses/{world['wh']['warehouse']}", "aud_andina")["total"]
        == 0
    )
    assert _ok(world, f"/audit/entities/warehouses/{world['wh']['warehouse']}")["total"] >= 1


def test_scoped_integrity_counts_only_its_scope(world):
    scoped = _ok(world, "/audit/integrity", "aud_andina")
    full = _ok(world, "/audit/integrity", "auditor", last=10000)
    assert scoped["ok"] is True and 0 < scoped["checked"] < full["checked"]
    assert scoped["checked"] == audit_count(world["app"], "customer_id = :c", c=world["andina"])
