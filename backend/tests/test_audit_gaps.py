"""Etapa 9: additional audit scenarios (idempotent replays, carrier users, hostile input) and the
formerly known gaps (NUL bytes, DELETE of permissions), now regular tests.
"""

from __future__ import annotations

import uuid

import pytest

from tests.audit_helpers import audit_count, audit_rows, entity_rows, reset_audit
from tests.helpers import AUDITOR, SUPERVISOR, assign_role, create_role, role_ids
from tests.inventory_helpers import create_order, create_product, idempotency_key, receive
from tests.orders_helpers import order_env
from tests.shipments_helpers import carrier_user, ship_env

API = "/api/v1"


@pytest.fixture
def clean_audit(app, demo_data):
    reset_audit(app)
    return demo_data


def test_idempotent_receipt_replay_does_not_duplicate_audit_rows(
    clean_audit, app, client, admin_headers
):
    env = order_env(client, admin_headers, clean_audit)
    wh = env["wh"]
    product = create_product(client, admin_headers, env["andina"], sku="IDEMP-1")
    order = create_order(
        client, admin_headers, env["andina"], wh["warehouse"], [(product["id"], 5)]
    )
    key = idempotency_key()
    line = {"order_line_id": order["lines"][0]["id"], "quantity": "5"}
    first = receive(client, admin_headers, order["id"], wh["P01"], [line], key=key)
    assert first.status_code == 201
    count = audit_count(app)
    assert count > 0
    replay = receive(client, admin_headers, order["id"], wh["P01"], [line], key=key)
    assert replay.status_code in (200, 201) and replay.get_json()["id"] == first.get_json()["id"]
    assert audit_count(app) == count  # the replay wrote nothing
    movements = audit_rows(app, "entity_type = 'inventory_movements'")
    assert len(movements) == 1 and movements[0]["event_type"] == "inventory_movements.created"
    receipts = entity_rows(app, "receipts", first.get_json()["id"])
    assert len(receipts) == 1


def test_carrier_user_changes_are_attributed_to_that_user(
    clean_audit, app, client, admin_headers, auth_headers
):
    env = ship_env(client, admin_headers, auth_headers(SUPERVISOR), clean_audit)
    from tests.deliveries_helpers import dispatched_shipment

    env.update(admin=admin_headers, wid=env["wh"]["warehouse"])
    shipment = dispatched_shipment(client, env, 10)
    carrier_id, carrier_headers = carrier_user(
        client, admin_headers, auth_headers, env["carrier"]["id"]
    )
    marker = audit_rows(app)[-1]["id"]
    response = client.post(
        f"{API}/shipments/{shipment['id']}/tracking-events",
        json={"status": "IN_TRANSIT"},
        headers=carrier_headers,
    )
    assert response.status_code == 201, response.get_json()
    rows = audit_rows(app, "id > :m AND entity_type = 'shipments'", m=marker)
    assert rows and {r["actor_user_id"] for r in rows} == {uuid.UUID(carrier_id)}
    assert {(r["actor_type"], r["source"]) for r in rows} == {("USER", "API")}
    assert rows[-1]["status_from"] == "DISPATCHED" and rows[-1]["status_to"] == "IN_TRANSIT"


def test_hostile_text_in_filters_is_inert(clean_audit, client, auth_headers):
    headers = auth_headers(AUDITOR)
    for text in ("'; DROP TABLE audit_log; --", "\\", "%_%", "' OR '1'='1"):
        response = client.get(f"{API}/audit/events", headers=headers, query_string={"q": text})
        assert response.status_code in (200, 422), (text, response.status_code)
        response = client.get(
            f"{API}/audit/events", headers=headers, query_string={"event_type": text}
        )
        assert response.status_code in (200, 422), (text, response.status_code)
        response = client.get(
            f"{API}/traceability/search", headers=headers, query_string={"q": f"ab{text}"}
        )
        assert response.status_code in (200, 422), (text, response.status_code)
    assert client.get(f"{API}/audit/events", headers=headers).get_json()["total"] > 0


@pytest.mark.parametrize(
    ("path", "param"),
    [("/audit/events", "q"), ("/audit/events", "event_type"), ("/traceability/search", "q")],
)
def test_nul_byte_in_text_filters_is_a_validation_error(
    clean_audit, client, auth_headers, path, param
):
    response = client.get(
        f"{API}{path}", headers=auth_headers(AUDITOR), query_string={param: "ab\x00x"}
    )
    assert response.status_code == 422


# ------------------------------------------------------------------------------- revocations
def test_revoking_a_role_is_audited(clean_audit, app, client, admin_headers):
    user_id = clean_audit["users"][SUPERVISOR]
    assignment = assign_role(
        client, admin_headers, user_id, role_ids(client, admin_headers)["AUDITOR"]
    )
    before = audit_count(app)
    response = client.delete(
        f"{API}/users/{user_id}/roles/{assignment['assignment_id']}", headers=admin_headers
    )
    assert response.status_code == 204
    assert audit_count(app) > before


def test_removing_permissions_from_a_role_is_audited(clean_audit, app, client, admin_headers):
    role_id = create_role(client, admin_headers, "QA_REVOKE", ["users.read", "products.read"])
    before = audit_count(app, "entity_type = 'role_permissions'")
    response = client.put(
        f"{API}/roles/{role_id}/permissions",
        json={"permission_codes": ["users.read"]},
        headers=admin_headers,
    )
    assert response.status_code == 200
    assert audit_count(app, "entity_type = 'role_permissions'") > before
