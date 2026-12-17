"""Etapa 7 — permissions and isolation of the deliveries: customers read only (masked fields),
carrier users only their carrier's shipments, voided evidences hidden, customer A / B isolation
(404 / 403, cross downloads), scoped internal users, unauthenticated access and the carrier webhook
that still refuses DELIVERED."""

from __future__ import annotations

import pytest

from tests.deliveries_helpers import (
    API,
    attempt,
    attempt_data,
    delivery,
    download,
    out_for_delivery,
    post_evidence,
    reschedule,
    void,
)
from tests.helpers import (
    ANDINA_USER,
    AUDITOR,
    PLATA_USER,
    SUPERVISOR,
    TEST_PASSWORD,
    assert_error,
    assign_role,
    create_user,
    role_ids,
)
from tests.shipments_helpers import (
    WEBHOOK_SECRET,
    carrier_user,
    create_product,
    make_carrier,
    ok,
    picked_order,
    post_webhook,
    ship_env,
)

pytestmark = pytest.mark.usefixtures("demo_data", "inventory_consistent")

GHOST = "00000000-0000-4000-8000-000000000000"


@pytest.fixture
def env(client, admin_headers, auth_headers, demo_data):
    env = ship_env(client, admin_headers, auth_headers(SUPERVISOR), demo_data, quantity=30)
    env["admin"] = admin_headers
    env["wid"] = env["wh"]["warehouse"]
    env["plata"] = demo_data["plata"]
    return env


@pytest.fixture
def world(client, env, auth_headers):
    """Andina: a DELIVERED shipment (attempt with notes and signature) and an OUT_FOR_DELIVERY
    one; Plata: an OUT_FOR_DELIVERY shipment of the same carrier (with its own delivered one)."""
    admin = env["admin"]
    delivered = out_for_delivery(client, env, 10)
    done = ok(
        attempt(client, admin, delivered["id"], attempt_data("DELIVERED", notes="Nota interna")),
        201,
    )
    open_shipment = out_for_delivery(client, env, 5)

    plata_env = {"wh": env["wh"], "andina": env["plata"]}
    product = create_product(client, admin, env["plata"], sku="SH-PLATA")
    order = picked_order(client, admin, auth_headers(SUPERVISOR), plata_env, product["id"], 8)
    plata_shipment = out_for_delivery(client, {**env, "current_order": order}, 8)
    plata_done = ok(attempt(client, admin, plata_shipment["id"], attempt_data("DELIVERED")), 201)
    return {
        "delivered": delivered["id"],
        "attempt": done,
        "open": open_shipment["id"],
        "plata": plata_shipment["id"],
        "plata_attempt": plata_done,
    }


# --------------------------------------------------------------------------- customers
def test_customer_reads_masked_and_cannot_write(client, env, world, auth_headers):
    admin, andina = env["admin"], auth_headers(ANDINA_USER)
    a = world["attempt"]
    view = delivery(client, andina, world["delivered"])
    assert view["can_record"] is False and view["can_reschedule"] is False
    shown = ok(client.get(f"{API}/delivery-attempts/{a['id']}", headers=andina))
    assert shown["receiver_name"] == "Juan Pérez" and shown["result"] == "DELIVERED"
    assert shown["notes"] is None and shown["recorded_by"] is None
    assert shown["evidences"][0]["uploaded_by"] is None
    assert (
        ok(client.get(f"{API}/delivery-attempts/{a['id']}", headers=admin))["notes"]
        == "Nota interna"
    )
    assert ok(client.get(f"{API}/delivery-attempts/{a['id']}", headers=admin))["recorded_by"]["id"]
    listing = ok(
        client.get(f"{API}/shipments/{world['delivered']}/delivery-attempts", headers=andina)
    )
    assert listing["items"][0]["notes"] is None and listing["items"][0]["recorded_by"] is None
    assert download(client, andina, a["id"], a["evidences"][0]["id"]).status_code == 200
    # Writes: 403 internal_user_required (also on a shipment of its own).
    for response in (
        attempt(client, andina, world["open"], attempt_data("DELIVERED")),
        reschedule(client, andina, world["open"]),
        post_evidence(client, andina, a["id"]),
        void(client, andina, a["id"], a["evidences"][0]["id"]),
    ):
        assert_error(response, 403, "internal_user_required")


def test_user_without_deliveries_permissions_is_forbidden(client, env, world, make_user):
    a = world["attempt"]
    _, only_shipments = make_user("solo.envios@trace.local", permissions=["shipments.read"])
    for response in (
        client.get(f"{API}/shipments/{world['delivered']}/delivery", headers=only_shipments),
        client.get(
            f"{API}/shipments/{world['delivered']}/delivery-attempts", headers=only_shipments
        ),
        client.get(f"{API}/delivery-attempts/{a['id']}", headers=only_shipments),
        download(client, only_shipments, a["id"], a["evidences"][0]["id"]),
        attempt(client, only_shipments, world["open"], attempt_data("DELIVERED")),
        reschedule(client, only_shipments, world["open"]),
        void(client, only_shipments, a["id"], a["evidences"][0]["id"]),
    ):
        assert response.status_code == 403, response.get_json()
        assert response.get_json()["error"]["code"] in ("forbidden", "permission_denied")


def test_auditor_reads_but_does_not_write(client, env, world, auth_headers):
    auditor = auth_headers(AUDITOR)
    a = world["attempt"]
    assert delivery(client, auditor, world["delivered"])["can_record"] is False
    assert download(client, auditor, a["id"], a["evidences"][0]["id"]).status_code == 200
    assert attempt(client, auditor, world["open"], attempt_data("DELIVERED")).status_code == 403
    assert reschedule(client, auditor, world["open"]).status_code == 403
    assert void(client, auditor, a["id"], a["evidences"][0]["id"]).status_code == 403
    assert post_evidence(client, auditor, a["id"]).status_code == 403


def test_voided_evidences_are_hidden_from_customers_and_carriers(client, env, world, auth_headers):
    admin = env["admin"]
    carrier_headers = carrier_user(client, admin, auth_headers, env["carrier"]["id"])[1]
    a = world["attempt"]
    first = a["evidences"][0]
    ok(post_evidence(client, admin, a["id"]), 201)
    ok(void(client, admin, a["id"], first["id"], "Firma ilegible"))
    for headers in (auth_headers(ANDINA_USER), carrier_headers):
        assert_error(download(client, headers, a["id"], first["id"]), 404)
    assert download(client, admin, a["id"], first["id"]).status_code == 200
    seen = ok(client.get(f"{API}/delivery-attempts/{a['id']}", headers=auth_headers(ANDINA_USER)))
    voided = next(e for e in seen["evidences"] if e["id"] == first["id"])
    assert voided["voided"] is True and voided["void_reason"] is None


# --------------------------------------------------------------------------- carriers
def test_carrier_user_only_works_on_its_own_shipments(client, env, world, auth_headers):
    admin = env["admin"]
    mine = carrier_user(client, admin, auth_headers, env["carrier"]["id"])[1]
    other = make_carrier(client, admin, "OTRO")
    theirs = carrier_user(client, admin, auth_headers, other["id"], "otro.chofer@trace.local")[1]
    a = world["attempt"]

    # Own carrier: reads and records (recorded_by_carrier_user, tracking source CARRIER_USER).
    assert delivery(client, mine, world["open"])["can_record"] is True
    recorded = ok(attempt(client, mine, world["open"], attempt_data("DELIVERED")), 201)
    assert recorded["recorded_by_carrier_user"] is True
    from tests.shipments_helpers import tracking

    assert tracking(client, admin, world["open"])[-1]["source"] == "CARRIER_USER"
    assert download(client, mine, a["id"], a["evidences"][0]["id"]).status_code == 200
    # Another carrier: nothing is visible (404, never 403).
    for response in (
        client.get(f"{API}/shipments/{world['delivered']}/delivery", headers=theirs),
        client.get(f"{API}/shipments/{world['delivered']}/delivery-attempts", headers=theirs),
        client.get(f"{API}/delivery-attempts/{a['id']}", headers=theirs),
        download(client, theirs, a["id"], a["evidences"][0]["id"]),
        attempt(client, theirs, world["plata"], attempt_data("DELIVERED")),
        reschedule(client, theirs, world["plata"]),
        post_evidence(client, theirs, a["id"]),
    ):
        assert response.status_code == 404, response.get_json()
    # The driver cannot void evidences (internal only).
    assert_error(
        void(client, mine, a["id"], a["evidences"][0]["id"]), 403, "internal_user_required"
    )
    # And a carrier user of the same carrier sees shipments of every customer of the carrier.
    assert delivery(client, mine, world["plata"])["shipment"]["id"] == world["plata"]


def test_carrier_does_not_see_undispatched_shipments(client, env, auth_headers):
    from tests.shipments_helpers import ready_shipment

    admin = env["admin"]
    mine = carrier_user(client, admin, auth_headers, env["carrier"]["id"])[1]
    ready = ready_shipment(client, admin, env["order"], env["carrier"], 3)
    assert_error(client.get(f"{API}/shipments/{ready['id']}/delivery", headers=mine), 404)
    assert_error(attempt(client, mine, ready["id"], attempt_data("DELIVERED")), 404)


# --------------------------------------------------------------------------- A / B isolation
def test_customer_isolation_between_a_and_b(client, env, world, auth_headers):
    andina, plata = auth_headers(ANDINA_USER), auth_headers(PLATA_USER)
    a, b = world["attempt"], world["plata_attempt"]
    # Plata cannot see Andina's data...
    for response in (
        client.get(f"{API}/shipments/{world['delivered']}/delivery", headers=plata),
        client.get(f"{API}/shipments/{world['delivered']}/delivery-attempts", headers=plata),
        client.get(f"{API}/delivery-attempts/{a['id']}", headers=plata),
        download(client, plata, a["id"], a["evidences"][0]["id"]),
        # ...nor download Andina's evidence under its own attempt id.
        download(client, plata, b["id"], a["evidences"][0]["id"]),
    ):
        assert response.status_code == 404, response.get_json()
    # ...and vice versa; also the evidence of another attempt under an own attempt id: 404.
    for response in (
        client.get(f"{API}/shipments/{world['plata']}/delivery", headers=andina),
        client.get(f"{API}/delivery-attempts/{b['id']}", headers=andina),
        download(client, andina, b["id"], b["evidences"][0]["id"]),
        download(client, andina, a["id"], b["evidences"][0]["id"]),
    ):
        assert response.status_code == 404, response.get_json()
    # Writes on another customer's shipment never get further than the kind-of-user check / 404.
    assert attempt(client, plata, world["open"], attempt_data("DELIVERED")).status_code == 403
    assert reschedule(client, plata, world["open"]).status_code == 403
    assert void(client, plata, a["id"], a["evidences"][0]["id"]).status_code == 403
    # The shipment lists only contain the own ones.
    ids = {
        s["id"]
        for s in ok(client.get(f"{API}/shipments", headers=plata, query_string={"page_size": 100}))[
            "items"
        ]
    }
    assert ids == {world["plata"]}


def test_scoped_internal_user_only_works_on_its_customer(client, env, world, auth_headers):
    admin = env["admin"]
    user_id = create_user(client, admin, "despacho.plata@trace.local")
    assign_role(client, admin, user_id, role_ids(client, admin)["DISPATCH_OPERATOR"], env["plata"])
    scoped = auth_headers("despacho.plata@trace.local", TEST_PASSWORD)
    a = world["attempt"]
    for response in (
        client.get(f"{API}/shipments/{world['delivered']}/delivery", headers=scoped),
        client.get(f"{API}/delivery-attempts/{a['id']}", headers=scoped),
        download(client, scoped, a["id"], a["evidences"][0]["id"]),
        attempt(client, scoped, world["open"], attempt_data("DELIVERED")),
        reschedule(client, scoped, world["open"]),
        post_evidence(client, scoped, a["id"]),
        void(client, scoped, a["id"], a["evidences"][0]["id"]),
    ):
        assert response.status_code == 404, response.get_json()
    # Its own customer works.
    assert delivery(client, scoped, world["plata"])["can_record"] is False  # already delivered
    assert_error(client.get(f"{API}/shipments/{GHOST}/delivery", headers=scoped), 404)


def test_unauthenticated_requests_are_rejected(client, world):
    a = world["attempt"]
    sid = world["open"]
    for method, url in (
        ("get", f"/shipments/{sid}/delivery"),
        ("get", f"/shipments/{sid}/delivery-attempts"),
        ("post", f"/shipments/{sid}/delivery-attempts"),
        ("post", f"/shipments/{sid}/reschedule"),
        ("get", f"/delivery-attempts/{a['id']}"),
        ("post", f"/delivery-attempts/{a['id']}/evidences"),
        ("get", f"/delivery-attempts/{a['id']}/evidences/{a['evidences'][0]['id']}/download"),
        ("post", f"/delivery-attempts/{a['id']}/evidences/{a['evidences'][0]['id']}/void"),
    ):
        response = getattr(client, method)(f"{API}{url}")
        assert response.status_code == 401, (method, url, response.status_code)


# --------------------------------------------------------------------------- webhook
def test_carrier_webhook_still_rejects_delivered_and_failed_delivery(app, client, env):
    """A delivery is only confirmed with receiver and evidence registered in TRACE."""
    from datetime import UTC, datetime, timedelta

    app.config["CARRIER_WEBHOOK_SECRETS"] = {"APICO": WEBHOOK_SECRET}
    admin = env["admin"]
    api_carrier = make_carrier(client, admin, "APICO", integration_type="API")
    shipment = out_for_delivery(client, {**env, "carrier": api_carrier}, 5)
    moment = (datetime.now(UTC) - timedelta(seconds=1)).isoformat().replace("+00:00", "Z")
    events = [
        {
            "event_id": f"E-{status}",
            "tracking_code": shipment["tracking_code"],
            "status": status,
            "occurred_at": moment,
        }
        for status in ("DELIVERED", "FAILED_DELIVERY")
    ]
    response = post_webhook(client, "APICO", {"events": events})
    assert response.status_code == 200, response.get_json()
    body = response.get_json()
    assert body["accepted"] == []
    assert {r["code"] for r in body["rejected"]} == {"transition_not_supported"}
    assert len(body["rejected"]) == 2
    assert delivery(client, admin, shipment["id"])["shipment"]["status"] == "OUT_FOR_DELIVERY"
