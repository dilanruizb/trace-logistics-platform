"""Etapa 6 — dispatches: create / add / remove / confirm / cancel, incompatible mixes (warehouse,
carrier, status, other dispatch), mixed customers, documents (MIME / extension / signature / size),
manifest, lists and permissions."""

from __future__ import annotations

import io
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path

import pytest

from tests.helpers import ANDINA_USER, AUDITOR, OPERATOR, SUPERVISOR, assert_error
from tests.inventory_helpers import movements, summary_row
from tests.shipments_helpers import (
    API,
    PDF,
    confirm_dispatch,
    create_dispatch,
    create_product,
    get_shipment,
    make_carrier,
    ok,
    order_env,
    picked_order,
    ready_shipment,
    ship_env,
    tracking,
)

pytestmark = pytest.mark.usefixtures("demo_data", "inventory_consistent")

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32
JPEG = b"\xff\xd8\xff\xe0" + b"\x00" * 32
WEBP = b"RIFF\x00\x00\x00\x00WEBP" + b"\x00" * 32


@pytest.fixture
def env(client, admin_headers, auth_headers, demo_data):
    env = ship_env(client, admin_headers, auth_headers(SUPERVISOR), demo_data)
    env["admin"] = admin_headers
    env["wid"] = env["wh"]["warehouse"]
    env["cid"] = env["carrier"]["id"]
    return env


def _post(client, headers, path, body=None):
    return client.post(f"{API}{path}", json=body or {}, headers=headers)


def _upload(client, headers, dispatch_id, content, name, mimetype, document_type="REMITO", **form):
    return client.post(
        f"{API}/dispatches/{dispatch_id}/documents",
        data={
            "file": (io.BytesIO(content), name, mimetype),
            "document_type": document_type,
            **form,
        },
        headers=headers,
        content_type="multipart/form-data",
    )


def _stored(app) -> list[Path]:
    root = Path(app.config["UPLOAD_DIR"]) / "dispatches"
    return sorted(p for p in root.rglob("*") if p.is_file()) if root.exists() else []


# ----------------------------------------------------------------------------- create
def test_create_empty_and_with_shipments(client, env):
    admin = env["admin"]
    empty = ok(
        create_dispatch(
            client,
            admin,
            env["wid"],
            env["cid"],
            scheduled_at="2030-01-01T10:00:00-03:00",
            vehicle_plate="AB123CD",
            driver_name="Juan Chofer",
            notes="Retira por la tarde",
        ),
        201,
    )
    assert empty["number"] == "DSP-000001" and empty["status"] == "OPEN"
    assert empty["warehouse_code"] == "DEP1" and empty["carrier_name"] == env["carrier"]["name"]
    assert empty["shipments"] == [] and empty["total_packages"] == 0
    assert empty["total_weight_kg"] == "0.000"
    assert empty["vehicle_plate"] == "AB123CD" and empty["driver_name"] == "Juan Chofer"
    assert empty["responsible"] is None and empty["dispatched_at"] is None
    assert empty["documents"] == []

    shipment = ready_shipment(client, admin, env["order"], env["carrier"], 4, weight="3.5")
    full = ok(create_dispatch(client, admin, env["wid"], env["cid"], [shipment["id"]]), 201)
    assert full["number"] == "DSP-000002"
    [row] = full["shipments"]
    assert row["number"] == shipment["number"] and row["status"] == "READY"
    assert row["tracking_code"] == shipment["tracking_code"]
    assert row["order_number"] == env["order"]["number"]
    assert row["customer_name"] == "Distribuidora Andina S.A."
    assert full["total_packages"] == 1 and full["total_weight_kg"] == "3.500"
    assert get_shipment(client, admin, shipment["id"])["dispatch_id"] == full["id"]
    assert get_shipment(client, admin, shipment["id"])["dispatch_number"] == "DSP-000002"


@pytest.mark.parametrize(
    "overrides",
    [
        {"warehouse_id": None},
        {"carrier_id": None},
        {"warehouse_id": "no-uuid"},
        {"vehicle_plate": "x" * 21},
        {"driver_name": "x" * 121},
        {"scheduled_at": "mañana"},
        {"shipment_ids": ["no-uuid"]},
        {"campo_desconocido": 1},
    ],
)
def test_create_dispatch_validation(client, env, overrides):
    body = {"warehouse_id": env["wid"], "carrier_id": env["cid"], **overrides}
    body = {k: v for k, v in body.items() if v is not None}
    assert_error(
        client.post(f"{API}/dispatches", json=body, headers=env["admin"]), 422, "validation_error"
    )


def test_create_dispatch_with_unknown_warehouse_or_inactive_carrier(client, env):
    admin = env["admin"]
    ghost = "00000000-0000-4000-8000-000000000000"
    assert create_dispatch(client, admin, ghost, env["cid"]).status_code in (404, 422)
    ok(client.post(f"{API}/carriers/{env['cid']}/disable", headers=admin))
    assert_error(create_dispatch(client, admin, env["wid"], env["cid"]), 409, "carrier_inactive")


# ----------------------------------------------------------------------------- incompatible mixes
def test_shipment_must_be_ready(client, env):
    admin = env["admin"]
    from tests.shipments_helpers import add_package, create_shipment

    pending = ok(create_shipment(client, admin, env["order"]["id"], env["carrier"]), 201)
    ok(add_package(client, admin, pending["id"], [(env["line_id"], 1)]), 201)
    error = assert_error(
        create_dispatch(client, admin, env["wid"], env["cid"], [pending["id"]]),
        409,
        "shipment_not_dispatchable",
    )
    assert error["details"]["reason"] == "not_ready"
    # Nothing was created.
    assert ok(client.get(f"{API}/dispatches", headers=admin))["total"] == 0


def test_shipment_of_another_carrier(client, env):
    admin = env["admin"]
    other = make_carrier(client, admin, "OTRO")
    shipment = ready_shipment(client, admin, env["order"], other, 4)
    error = assert_error(
        create_dispatch(client, admin, env["wid"], env["cid"], [shipment["id"]]),
        409,
        "shipment_not_dispatchable",
    )
    assert error["details"]["reason"] == "other_carrier"
    assert ok(client.get(f"{API}/dispatches", headers=admin))["total"] == 0


def test_shipment_of_another_warehouse(client, env, auth_headers, demo_data):
    admin = env["admin"]
    env2 = order_env(client, admin, demo_data, code="DEP2")
    env2["product"] = create_product(client, admin, env2["andina"], sku="SH-W2")
    order2 = picked_order(client, admin, auth_headers(SUPERVISOR), env2, env2["product"]["id"], 5)
    shipment = ready_shipment(client, admin, order2, env["carrier"])
    error = assert_error(
        create_dispatch(client, admin, env["wid"], env["cid"], [shipment["id"]]),
        409,
        "shipment_not_dispatchable",
    )
    assert error["details"]["reason"] == "other_warehouse"
    ok(create_dispatch(client, admin, env2["wh"]["warehouse"], env["cid"], [shipment["id"]]), 201)


def test_shipment_already_in_another_open_dispatch(client, env):
    admin = env["admin"]
    shipment = ready_shipment(client, admin, env["order"], env["carrier"], 4)
    first = ok(create_dispatch(client, admin, env["wid"], env["cid"], [shipment["id"]]), 201)
    error = assert_error(
        create_dispatch(client, admin, env["wid"], env["cid"], [shipment["id"]]),
        409,
        "shipment_not_dispatchable",
    )
    assert error["details"]["reason"] == "already_in_dispatch"
    second = ok(create_dispatch(client, admin, env["wid"], env["cid"]), 201)
    assert_error(
        _post(
            client,
            admin,
            f"/dispatches/{second['id']}/shipments",
            {"shipment_ids": [shipment["id"]]},
        ),
        409,
        "shipment_not_dispatchable",
    )
    assert len(ok(client.get(f"{API}/dispatches/{first['id']}", headers=admin))["shipments"]) == 1


def test_unknown_or_cancelled_shipments_cannot_be_added(client, env):
    admin = env["admin"]
    dispatch = ok(create_dispatch(client, admin, env["wid"], env["cid"]), 201)
    ghost = "00000000-0000-4000-8000-000000000000"
    assert_error(
        _post(client, admin, f"/dispatches/{dispatch['id']}/shipments", {"shipment_ids": [ghost]}),
        422,
    )
    shipment = ready_shipment(client, admin, env["order"], env["carrier"], 4)
    ok(client.post(f"{API}/shipments/{shipment['id']}/cancel", json={"reason": "x"}, headers=admin))
    assert_error(
        _post(
            client,
            admin,
            f"/dispatches/{dispatch['id']}/shipments",
            {"shipment_ids": [shipment["id"]]},
        ),
        409,
        "shipment_not_dispatchable",
    )
    for body in ({}, {"shipment_ids": []}, {"shipment_ids": ["no-uuid"]}):
        assert_error(
            _post(client, admin, f"/dispatches/{dispatch['id']}/shipments", body),
            422,
            "validation_error",
        )


def test_one_dispatch_may_mix_customers(client, env, auth_headers):
    admin = env["admin"]
    plata_env = {"wh": env["wh"], "andina": env["plata"]}
    pid = create_product(client, admin, env["plata"], sku="SH-PLATA")["id"]
    order_plata = picked_order(client, admin, auth_headers(SUPERVISOR), plata_env, pid, 6)
    a = ready_shipment(client, admin, env["order"], env["carrier"], 4)
    b = ready_shipment(client, admin, order_plata, env["carrier"])
    dispatch = ok(create_dispatch(client, admin, env["wid"], env["cid"], [a["id"], b["id"]]), 201)
    assert {s["customer_name"] for s in dispatch["shipments"]} == {
        "Distribuidora Andina S.A.",
        "Comercial del Plata S.R.L.",
    }
    confirmed = ok(confirm_dispatch(client, admin, dispatch["id"]))
    assert [s["status"] for s in confirmed["shipments"]] == ["DISPATCHED", "DISPATCHED"]
    # Each movement belongs to its own customer.
    moves = movements(client, admin, movement_type="SHIPMENT_OUT")
    assert {(m["customer_name"], m["quantity"]) for m in moves} == {
        ("Distribuidora Andina S.A.", "4.000"),
        ("Comercial del Plata S.R.L.", "6.000"),
    }


# ----------------------------------------------------------------------------- add / remove
def test_add_and_remove_shipments(client, env):
    admin = env["admin"]
    a = ready_shipment(client, admin, env["order"], env["carrier"], 4)
    b = ready_shipment(client, admin, env["order"], env["carrier"], 6)
    dispatch = ok(create_dispatch(client, admin, env["wid"], env["cid"]), 201)
    did = dispatch["id"]
    added = ok(
        _post(
            client,
            admin,
            f"/dispatches/{did}/shipments",
            {"shipment_ids": [a["id"], b["id"], a["id"]]},
        )
    )
    assert [s["number"] for s in added["shipments"]] == [a["number"], b["number"]]
    assert added["total_packages"] == 2

    removed = ok(_post(client, admin, f"/dispatches/{did}/shipments/{a['id']}/remove"))
    assert [s["number"] for s in removed["shipments"]] == [b["number"]]
    current = get_shipment(client, admin, a["id"])
    assert current["status"] == "READY" and current["dispatch_id"] is None  # stays READY
    assert_error(_post(client, admin, f"/dispatches/{did}/shipments/{a['id']}/remove"), 404)
    # It can go in another dispatch.
    other = ok(create_dispatch(client, admin, env["wid"], env["cid"], [a["id"]]), 201)
    assert other["shipments"][0]["id"] == a["id"]


def test_closed_dispatches_do_not_accept_changes(client, env):
    admin = env["admin"]
    a = ready_shipment(client, admin, env["order"], env["carrier"], 4)
    b = ready_shipment(client, admin, env["order"], env["carrier"], 6)
    confirmed = ok(create_dispatch(client, admin, env["wid"], env["cid"], [a["id"]]), 201)
    ok(confirm_dispatch(client, admin, confirmed["id"]))
    cancelled = ok(create_dispatch(client, admin, env["wid"], env["cid"]), 201)
    ok(_post(client, admin, f"/dispatches/{cancelled['id']}/cancel", {"reason": "Cambio de plan"}))
    for dispatch_id in (confirmed["id"], cancelled["id"]):
        assert_error(
            _post(
                client, admin, f"/dispatches/{dispatch_id}/shipments", {"shipment_ids": [b["id"]]}
            ),
            409,
            "dispatch_not_open",
        )
        assert_error(
            _post(client, admin, f"/dispatches/{dispatch_id}/shipments/{a['id']}/remove"),
            409,
            "dispatch_not_open",
        )
        assert_error(
            _post(client, admin, f"/dispatches/{dispatch_id}/confirm"), 409, "dispatch_not_open"
        )
        assert_error(
            _post(client, admin, f"/dispatches/{dispatch_id}/cancel", {"reason": "x"}),
            409,
            "dispatch_not_open",
        )


# ----------------------------------------------------------------------------- confirm
def test_confirm_dispatch_end_to_end(client, env, demo_data):
    admin = env["admin"]
    shipment = ready_shipment(client, admin, env["order"], env["carrier"], 4)
    dispatch = ok(create_dispatch(client, admin, env["wid"], env["cid"], [shipment["id"]]), 201)
    moment = (datetime.now(UTC) - timedelta(seconds=5)).astimezone(timezone(timedelta(hours=-3)))
    confirmed = ok(
        confirm_dispatch(
            client, admin, dispatch["id"], dispatched_at=moment.isoformat(), notes="Salió OK"
        )
    )
    assert confirmed["status"] == "CONFIRMED"
    assert datetime.fromisoformat(confirmed["dispatched_at"]) == moment
    assert confirmed["responsible"]["id"] == str(demo_data["users"]["admin@trace.local"])
    assert confirmed["notes"] == "Salió OK"
    assert confirmed["shipments"][0]["status"] == "DISPATCHED"
    current = get_shipment(client, admin, shipment["id"])
    assert current["status"] == "DISPATCHED"
    assert current["dispatched_at"] == confirmed["dispatched_at"]
    assert "DISPATCHED" in [event["status"] for event in tracking(client, admin, shipment["id"])]
    # Confirming again is a conflict (not a second egress).
    assert_error(confirm_dispatch(client, admin, dispatch["id"]), 409, "dispatch_not_open")
    assert len(movements(client, admin, movement_type="SHIPMENT_OUT")) == 1


def test_confirm_requires_shipments(client, env):
    admin = env["admin"]
    dispatch = ok(create_dispatch(client, admin, env["wid"], env["cid"]), 201)
    assert_error(confirm_dispatch(client, admin, dispatch["id"]), 409, "dispatch_empty")
    assert ok(client.get(f"{API}/dispatches/{dispatch['id']}", headers=admin))["status"] == "OPEN"


def test_confirm_rejects_future_date_and_bad_body(client, env):
    admin = env["admin"]
    shipment = ready_shipment(client, admin, env["order"], env["carrier"], 4)
    dispatch = ok(create_dispatch(client, admin, env["wid"], env["cid"], [shipment["id"]]), 201)
    assert_error(
        confirm_dispatch(client, admin, dispatch["id"], dispatched_at="2999-01-01T00:00:00Z"),
        422,
        "future_date_not_allowed",
    )
    assert_error(confirm_dispatch(client, admin, dispatch["id"], dispatched_at="ayer"), 422)
    assert_error(confirm_dispatch(client, admin, dispatch["id"], campo=1), 422)
    assert ok(client.get(f"{API}/dispatches/{dispatch['id']}", headers=admin))["status"] == "OPEN"
    assert get_shipment(client, admin, shipment["id"])["status"] == "READY"
    assert movements(client, admin, movement_type="SHIPMENT_OUT") == []


def test_confirm_blocked_when_dispatch_location_blocks_outbound(client, env):
    admin = env["admin"]
    shipment = ready_shipment(client, admin, env["order"], env["carrier"], 4)
    dispatch = ok(create_dispatch(client, admin, env["wid"], env["cid"], [shipment["id"]]), 201)
    ok(
        client.patch(
            f"{API}/locations/{env['wh']['dispatch']}",
            json={"outbound_blocked": True},
            headers=admin,
        )
    )
    assert_error(confirm_dispatch(client, admin, dispatch["id"]), 409, "location_outbound_blocked")
    assert get_shipment(client, admin, shipment["id"])["status"] == "READY"
    assert movements(client, admin, movement_type="SHIPMENT_OUT") == []


def test_confirm_blocked_when_carrier_was_deactivated(client, env):
    admin = env["admin"]
    shipment = ready_shipment(client, admin, env["order"], env["carrier"], 4)
    dispatch = ok(create_dispatch(client, admin, env["wid"], env["cid"], [shipment["id"]]), 201)
    ok(client.post(f"{API}/carriers/{env['cid']}/disable", headers=admin))
    assert_error(confirm_dispatch(client, admin, dispatch["id"]), 409, "carrier_inactive")
    assert get_shipment(client, admin, shipment["id"])["status"] == "READY"


# ----------------------------------------------------------------------------- cancel
def test_cancel_open_dispatch_leaves_shipments_ready(client, env):
    admin = env["admin"]
    shipment = ready_shipment(client, admin, env["order"], env["carrier"], 4)
    dispatch = ok(create_dispatch(client, admin, env["wid"], env["cid"], [shipment["id"]]), 201)
    for body in ({}, {"reason": ""}, {"reason": "x" * 501}):
        assert_error(
            _post(client, admin, f"/dispatches/{dispatch['id']}/cancel", body),
            422,
            "validation_error",
        )
    cancelled = ok(
        _post(
            client, admin, f"/dispatches/{dispatch['id']}/cancel", {"reason": "Se cayó el camión"}
        )
    )
    assert cancelled["status"] == "CANCELLED" and cancelled["shipments"] == []
    assert cancelled["cancelled_reason"] == "Se cayó el camión"
    current = get_shipment(client, admin, shipment["id"])
    assert current["status"] == "READY" and current["dispatch_id"] is None
    # The shipment can be dispatched in a new dispatch.
    again = ok(create_dispatch(client, admin, env["wid"], env["cid"], [shipment["id"]]), 201)
    ok(confirm_dispatch(client, admin, again["id"]))
    assert (
        movements(client, admin, movement_type="SHIPMENT_OUT")[0]["reference_number"]
        == shipment["number"]
    )


# ----------------------------------------------------------------------------- documents
def test_documents_upload_download_and_listing(app, client, env):
    admin = env["admin"]
    dispatch = ok(create_dispatch(client, admin, env["wid"], env["cid"]), 201)
    did = dispatch["id"]
    for content, name, mimetype in (
        (PDF, "remito.pdf", "application/pdf"),
        (PNG, "foto.png", "image/png"),
        (JPEG, "guia.jpg", "image/jpeg"),
        (WEBP, "sello.webp", "image/webp"),
    ):
        document = ok(_upload(client, admin, did, content, name, mimetype, description="Doc"), 201)
        assert set(document) == {
            "id",
            "document_type",
            "file_name",
            "content_type",
            "size_bytes",
            "description",
            "uploaded_by",
            "uploaded_at",
        }
        assert document["content_type"] == mimetype and document["size_bytes"] == len(content)
        assert document["description"] == "Doc" and document["document_type"] == "REMITO"
    documents = ok(client.get(f"{API}/dispatches/{did}", headers=admin))["documents"]
    assert len(documents) == 4 and len(_stored(app)) == 4
    pdf = next(d for d in documents if d["file_name"] == "remito.pdf")
    download = client.get(f"{API}/dispatches/{did}/documents/{pdf['id']}/download", headers=admin)
    assert download.status_code == 200 and download.data == PDF
    assert download.headers["Content-Type"].startswith("application/pdf")
    assert "attachment" in download.headers["Content-Disposition"]
    assert download.headers["Cache-Control"] == "private, no-store"
    assert "sandbox" in download.headers["Content-Security-Policy"]
    ghost = "00000000-0000-4000-8000-000000000000"
    assert_error(
        client.get(f"{API}/dispatches/{did}/documents/{ghost}/download", headers=admin), 404
    )
    other = ok(create_dispatch(client, admin, env["wid"], env["cid"]), 201)
    assert_error(
        client.get(f"{API}/dispatches/{other['id']}/documents/{pdf['id']}/download", headers=admin),
        404,
    )


@pytest.mark.parametrize("document_type", ["REMITO", "GUIA", "MANIFIESTO", "OTRO"])
def test_document_types(client, env, document_type):
    dispatch = ok(create_dispatch(client, env["admin"], env["wid"], env["cid"]), 201)
    document = ok(
        _upload(
            client, env["admin"], dispatch["id"], PDF, "a.pdf", "application/pdf", document_type
        ),
        201,
    )
    assert document["document_type"] == document_type


def test_document_allowed_after_confirmation_but_not_after_cancellation(client, env):
    admin = env["admin"]
    shipment = ready_shipment(client, admin, env["order"], env["carrier"], 4)
    dispatch = ok(create_dispatch(client, admin, env["wid"], env["cid"], [shipment["id"]]), 201)
    ok(confirm_dispatch(client, admin, dispatch["id"]))
    ok(_upload(client, admin, dispatch["id"], PDF, "firmado.pdf", "application/pdf"), 201)
    cancelled = ok(create_dispatch(client, admin, env["wid"], env["cid"]), 201)
    ok(_post(client, admin, f"/dispatches/{cancelled['id']}/cancel", {"reason": "x"}))
    assert_error(
        _upload(client, admin, cancelled["id"], PDF, "a.pdf", "application/pdf"),
        409,
        "dispatch_not_open",
    )


@pytest.mark.parametrize(
    ("content", "name", "mimetype"),
    [
        (b"MZ\x90\x00binario", "virus.exe", "application/octet-stream"),
        (b"<svg></svg>", "imagen.svg", "image/svg+xml"),
        (b"<script>alert(1)</script>", "x.html", "text/html"),
        (PNG, "foto.png", "application/pdf"),  # declared type does not match the extension
        (PDF, "foto.png", "image/png"),  # signature does not match
        (b"<html>%PDF</html>", "oc.pdf", "application/pdf"),
        (PDF, "sinextension", "application/pdf"),
        (PDF, "doble.pdf.exe", "application/pdf"),
    ],
)
def test_document_unsupported_types(app, client, env, content, name, mimetype):
    admin = env["admin"]
    dispatch = ok(create_dispatch(client, admin, env["wid"], env["cid"]), 201)
    assert_error(
        _upload(client, admin, dispatch["id"], content, name, mimetype),
        415,
        "unsupported_file_type",
    )
    assert _stored(app) == []
    assert ok(client.get(f"{API}/dispatches/{dispatch['id']}", headers=admin))["documents"] == []


def test_document_too_large_empty_and_invalid_form(app, client, env):
    admin = env["admin"]
    did = ok(create_dispatch(client, admin, env["wid"], env["cid"]), 201)["id"]
    big = PNG + b"\x00" * (10 * 1024 * 1024)
    error = assert_error(
        _upload(client, admin, did, big, "grande.png", "image/png"), 413, "file_too_large"
    )
    assert error["details"]["max_bytes"] == 10 * 1024 * 1024
    assert_error(_upload(client, admin, did, b"", "vacio.pdf", "application/pdf"), 422)
    assert_error(
        _upload(client, admin, did, PDF, "a.pdf", "application/pdf", "FACTURA"),
        422,
        "validation_error",
    )
    assert_error(
        client.post(
            f"{API}/dispatches/{did}/documents",
            data={"document_type": "REMITO"},
            headers=admin,
            content_type="multipart/form-data",
        ),
        422,
    )
    assert _stored(app) == []


def test_document_file_name_is_sanitized(app, client, env):
    admin = env["admin"]
    did = ok(create_dispatch(client, admin, env["wid"], env["cid"]), 201)["id"]
    document = ok(_upload(client, admin, did, PDF, "../../etc/pa sswd.pdf", "application/pdf"), 201)
    assert "/" not in document["file_name"] and ".." not in document["file_name"]
    [stored] = _stored(app)
    assert Path(app.config["UPLOAD_DIR"]).resolve() in stored.resolve().parents


# ----------------------------------------------------------------------------- manifest / reads
def test_manifest(client, env):
    admin = env["admin"]
    a = ready_shipment(client, admin, env["order"], env["carrier"], 4, weight="2.5")
    b = ready_shipment(client, admin, env["order"], env["carrier"], 6, weight="4")
    dispatch = ok(
        create_dispatch(
            client,
            admin,
            env["wid"],
            env["cid"],
            [a["id"], b["id"]],
            vehicle_plate="AA111BB",
            driver_name="Pedro",
        ),
        201,
    )
    manifest = ok(client.get(f"{API}/dispatches/{dispatch['id']}/manifest", headers=admin))
    assert set(manifest) == {
        "dispatch",
        "carrier",
        "shipments",
        "total_packages",
        "total_weight_kg",
    }
    assert manifest["dispatch"]["number"] == "DSP-000001"
    assert (
        manifest["dispatch"]["vehicle_plate"] == "AA111BB"
        and manifest["dispatch"]["driver_name"] == "Pedro"
    )
    assert manifest["dispatch"]["warehouse_code"] == "DEP1"
    assert manifest["carrier"] == {"code": "TRANS1", "name": env["carrier"]["name"]}
    assert manifest["total_packages"] == 2 and manifest["total_weight_kg"] == "6.500"
    first = manifest["shipments"][0]
    assert set(first) == {
        "number",
        "tracking_code",
        "order_number",
        "customer_name",
        "destination",
        "packages",
        "total_weight_kg",
    }
    assert first["destination"]["recipient_name"] == "Juan Pérez"
    [package] = first["packages"]
    assert set(package) == {"number", "package_type", "weight_kg", "items"}
    assert set(package["items"][0]) == {
        "product_sku",
        "product_name",
        "lot_code",
        "serial_number",
        "quantity",
    }
    # No internal location data in the printable manifest.
    assert "DESPACHO" not in str(manifest) and "location" not in str(manifest).lower()
    assert_error(
        client.get(
            f"{API}/dispatches/00000000-0000-4000-8000-000000000000/manifest", headers=admin
        ),
        404,
    )


def test_list_dispatches_filters(client, env):
    admin = env["admin"]
    other = make_carrier(client, admin, "OTRO")
    a = ok(
        create_dispatch(
            client, admin, env["wid"], env["cid"], vehicle_plate="ZZ999YY", driver_name="Marta"
        ),
        201,
    )
    b = ok(create_dispatch(client, admin, env["wid"], other["id"]), 201)
    ok(_post(client, admin, f"/dispatches/{b['id']}/cancel", {"reason": "x"}))

    def ids(**params):
        page = ok(client.get(f"{API}/dispatches", query_string=params, headers=admin))
        assert set(page) == {"items", "page", "page_size", "total", "pages"}
        return [d["id"] for d in page["items"]]

    assert ids() == [b["id"], a["id"]]  # newest first
    assert ids(status="OPEN") == [a["id"]]
    assert ids(status="CANCELLED") == [b["id"]]
    assert ids(carrier_id=other["id"]) == [b["id"]]
    assert ids(warehouse_id=env["wid"]) == [b["id"], a["id"]]
    assert ids(q="zz999") == [a["id"]]
    assert ids(q="marta") == [a["id"]]
    assert ids(q="DSP-000002") == [b["id"]]
    assert ids(q="nada") == []
    for bad in ({"status": "CERRADO"}, {"page": 0}, {"foo": 1}):
        assert_error(client.get(f"{API}/dispatches", query_string=bad, headers=admin), 422)
    assert_error(client.get(f"{API}/dispatches/no-uuid", headers=admin), 404)
    assert_error(
        client.get(f"{API}/dispatches/00000000-0000-4000-8000-000000000000", headers=admin), 404
    )


# ----------------------------------------------------------------------------- permissions
def test_dispatch_permissions(client, env, auth_headers, make_user):
    admin = env["admin"]
    dispatch = ok(create_dispatch(client, admin, env["wid"], env["cid"]), 201)
    did = dispatch["id"]
    _, dispatcher = make_user("despacho@trace.local", role="DISPATCH_OPERATOR")
    assert client.get(f"{API}/dispatches", headers=dispatcher).status_code == 200
    assert create_dispatch(client, dispatcher, env["wid"], env["cid"]).status_code == 201

    # Read-only roles: read but not write.
    auditor = auth_headers(AUDITOR)
    for path in ("/dispatches", f"/dispatches/{did}", f"/dispatches/{did}/manifest"):
        assert client.get(f"{API}{path}", headers=auditor).status_code == 200, path
    error = assert_error(create_dispatch(client, auditor, env["wid"], env["cid"]), 403, "forbidden")
    assert error["details"].get("required_permissions") == ["shipments.manage"]
    for method, path, body in (
        ("post", f"/dispatches/{did}/confirm", {}),
        ("post", f"/dispatches/{did}/cancel", {"reason": "x"}),
        (
            "post",
            f"/dispatches/{did}/shipments",
            {"shipment_ids": ["00000000-0000-4000-8000-000000000000"]},
        ),
    ):
        assert_error(
            getattr(client, method)(f"{API}{path}", json=body, headers=auditor), 403, "forbidden"
        )
    assert_error(_upload(client, auditor, did, PDF, "a.pdf", "application/pdf"), 403, "forbidden")
    # WAREHOUSE_OPERATOR has no shipments permission at all.
    assert_error(client.get(f"{API}/dispatches", headers=auth_headers(OPERATOR)), 403)


def test_customer_users_do_not_see_dispatches(client, env, auth_headers):
    admin = env["admin"]
    dispatch = ok(create_dispatch(client, admin, env["wid"], env["cid"]), 201)
    customer = auth_headers(ANDINA_USER)
    for path in (
        "/dispatches",
        f"/dispatches/{dispatch['id']}",
        f"/dispatches/{dispatch['id']}/manifest",
    ):
        assert_error(client.get(f"{API}{path}", headers=customer), 403, "internal_user_required")
    assert_error(
        create_dispatch(client, customer, env["wid"], env["cid"]), 403, "internal_user_required"
    )
    assert_error(client.get(f"{API}/dispatches"), 401)


def test_dispatch_summary_unit_after_confirm(client, env):
    """The warehouse totals keep working with an in-flight dispatch (physical excludes it)."""
    admin = env["admin"]
    shipment = ready_shipment(client, admin, env["order"], env["carrier"], 4)
    dispatch = ok(create_dispatch(client, admin, env["wid"], env["cid"], [shipment["id"]]), 201)
    before = summary_row(client, admin, env["product"]["id"], env["wid"])
    assert (
        before["physical_quantity"] == "10.000"
        and before["outbound_in_transit_quantity"] == "0.000"
    )
    ok(confirm_dispatch(client, admin, dispatch["id"]))
    after = summary_row(client, admin, env["product"]["id"], env["wid"])
    assert (
        after["physical_quantity"] == "6.000" and after["outbound_in_transit_quantity"] == "4.000"
    )
