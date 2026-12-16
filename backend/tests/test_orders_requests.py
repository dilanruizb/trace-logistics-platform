"""Etapa 5 — operation requests: CRUD in DRAFT, validation by type and lines, submit / withdraw /
cancel, immutability after approval, versioning, attachments and warehouse options."""

from __future__ import annotations

import hashlib
import io
from pathlib import Path

import pytest

from tests.catalog_helpers import create_lot
from tests.helpers import (
    ANDINA_USER,
    AUDITOR,
    OPERATOR,
    PLATA_USER,
    SUPERVISOR,
    assert_error,
)
from tests.orders_helpers import (
    API,
    DESTINATION,
    approve,
    create_product,
    create_request,
    get_request,
    has_field_error,
    line_body,
    ok,
    order_env,
    request_body,
    submit,
)

pytestmark = pytest.mark.usefixtures("demo_data", "inventory_consistent")

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00\x00\x00\rIHDR" + bytes(range(64))
PDF = b"%PDF-1.4\n1 0 obj << >> endobj\ntrailer << >>\n%%EOF\n"
JPEG = b"\xff\xd8\xff\xe0" + b"\x00" * 32
WEBP = b"RIFF\x24\x00\x00\x00WEBPVP8 " + b"\x00" * 24


@pytest.fixture
def env(client, admin_headers, demo_data):
    env = order_env(client, admin_headers, demo_data)
    env["pid"] = create_product(client, admin_headers, env["andina"], sku="REQ-1")["id"]
    env["pid2"] = create_product(client, admin_headers, env["andina"], sku="REQ-2")["id"]
    env["lot_pid"] = create_product(
        client, admin_headers, env["andina"], sku="REQ-LOT", tracking_type="LOT"
    )["id"]
    env["plata_pid"] = create_product(client, admin_headers, env["plata"], sku="PLATA-1")["id"]
    return env


def _post(client, headers, body):
    return client.post(f"{API}/requests", json=body, headers=headers)


def _patch(client, headers, request_id, body):
    return client.patch(f"{API}/requests/{request_id}", json=body, headers=headers)


def _draft(client, headers, env, lines=None, **kwargs):
    kwargs.setdefault("customer_id", env["andina"])
    return create_request(
        client, headers, env["wh"]["warehouse"], lines or [(env["pid"], 3)], **kwargs
    )


# =========================================================================== create
def test_create_draft_returns_full_contract(client, admin_headers, env):
    request = _draft(
        client,
        admin_headers,
        env,
        [(env["pid"], 3), line_body(env["pid2"], "2", notes="Frágil")],
        priority="HIGH",
        required_date="2027-01-15",
        notes="Entregar por la mañana",
    )
    assert request["number"] == "SOL-000001"
    assert request["status"] == "DRAFT" and request["version"] == 1
    assert request["customer_id"] == str(env["andina"])
    assert request["customer_name"] == "Distribuidora Andina S.A."
    assert request["warehouse_code"] == "DEP1" and request["request_type"] == "DISPATCH"
    assert request["priority"] == "HIGH" and request["required_date"] == "2027-01-15"
    assert request["requested_by"]["full_name"] == "Admin TRACE"
    assert request["submitted_at"] is None
    assert request["destination"] == {
        **DESTINATION,
        "country_code": "AR",  # default
        "phone": None,
        "email": None,
    }
    assert request["supplier_name"] is None
    assert [
        (line["product_sku"], line["quantity"], line["notes"]) for line in request["lines"]
    ] == [
        ("REQ-1", "3.000", None),
        ("REQ-2", "2.000", "Frágil"),
    ]
    assert request["lines"][0]["unit_of_measure"] == "UNIT"
    assert request["lines"][0]["tracking_type"] == "NONE"
    assert request["attachments"] == [] and request["approvals"] == []
    # Policy preview while DRAFT (default global policy: 1 approval, no self-approval).
    assert request["required_approvals"] == 1 and request["self_approval_allowed"] is False
    assert request["order_id"] is None and request["receipt_order_id"] is None
    for key in ("created_at", "updated_at", "created_by", "updated_by"):
        assert key in request
    assert get_request(client, admin_headers, request["id"]) == request


def test_customer_user_creates_for_own_customer_only(client, auth_headers, env):
    headers = auth_headers(ANDINA_USER)
    body = request_body(env["wh"]["warehouse"], [(env["pid"], 1)])
    request = ok(_post(client, headers, body), 201)
    assert request["customer_id"] == str(env["andina"])  # forced
    assert request["requested_by"]["full_name"]

    other = request_body(env["wh"]["warehouse"], [(env["pid"], 1)], customer_id=env["plata"])
    assert_error(_post(client, headers, other), 403, "customer_scope_violation")
    # Products of another customer are not visible to the customer user.
    foreign = request_body(env["wh"]["warehouse"], [(env["plata_pid"], 1)])
    assert_error(_post(client, headers, foreign), 422, "validation_error")


def test_internal_user_must_name_the_customer(client, admin_headers, env):
    body = request_body(env["wh"]["warehouse"], [(env["pid"], 1)])
    error = assert_error(_post(client, admin_headers, body), 422, "validation_error")
    assert has_field_error(error, "customer_id")


def test_users_without_orders_create_cannot_create(client, auth_headers, env):
    body = request_body(env["wh"]["warehouse"], [(env["pid"], 1)], customer_id=env["andina"])
    for email in (AUDITOR, OPERATOR):
        assert_error(_post(client, auth_headers(email), body), 403, "forbidden")


@pytest.mark.parametrize(
    ("request_type", "changes", "field"),
    [
        ("DISPATCH", {"destination": None}, "destination"),
        ("DISPATCH", {"destination": {"recipient_name": "Sin dirección"}}, "destination.address"),
        ("DISPATCH", {"supplier_name": "Proveedor"}, "supplier_name"),
        ("INBOUND", {"destination": DESTINATION}, "destination"),
        ("INBOUND", {"supplier_name": None}, "supplier_name"),
        ("PICKUP", {"supplier_name": "Proveedor"}, "supplier_name"),
    ],
)
def test_validation_by_type(client, admin_headers, env, request_type, changes, field):
    body = request_body(
        env["wh"]["warehouse"],
        [(env["pid"], 1)],
        customer_id=env["andina"],
        request_type=request_type,
    )
    body.update(changes)
    body = {k: v for k, v in body.items() if v is not None}
    error = assert_error(_post(client, admin_headers, body), 422, "validation_error")
    assert has_field_error(error, field), error


def test_pickup_destination_is_optional(client, admin_headers, env):
    plain = _draft(client, admin_headers, env, request_type="PICKUP")
    assert plain["destination"] is None
    with_person = _draft(
        client,
        admin_headers,
        env,
        [(env["pid2"], 1)],
        request_type="PICKUP",
        destination={"recipient_name": "Retira: Ana Gómez", "phone": "341-555-0000"},
    )
    assert with_person["destination"]["recipient_name"] == "Retira: Ana Gómez"
    assert with_person["destination"]["address"] is None


def test_inbound_request_has_supplier(client, admin_headers, env):
    request = _draft(client, admin_headers, env, request_type="INBOUND")
    assert request["supplier_name"] == "Proveedor SA" and request["destination"] is None


@pytest.mark.parametrize(
    ("lines_key", "status", "code"),
    [
        ("plata_product", 422, "validation_error"),
        ("unknown_product", 422, "validation_error"),
        ("duplicate", 422, "duplicate_product"),
        ("fraction_unit", 422, "validation_error"),
        ("zero", 422, "validation_error"),
        ("negative", 422, "validation_error"),
        ("empty", 422, "validation_error"),
        ("lot_on_untracked", 422, "validation_error"),
    ],
)
def test_line_validation(client, admin_headers, env, lines_key, status, code):
    lines = {
        "plata_product": [line_body(env["plata_pid"], 1)],
        "unknown_product": [line_body("00000000-0000-4000-8000-000000000000", 1)],
        "duplicate": [line_body(env["pid"], 1), line_body(env["pid"], 2)],
        "fraction_unit": [line_body(env["pid"], "1.5")],
        "zero": [line_body(env["pid"], 0)],
        "negative": [line_body(env["pid"], -1)],
        "empty": [],
        "lot_on_untracked": [
            line_body(env["pid"], 1, lot_id="00000000-0000-4000-8000-000000000000")
        ],
    }[lines_key]
    body = request_body(env["wh"]["warehouse"], lines, customer_id=env["andina"])
    assert_error(_post(client, admin_headers, body), status, code)


def test_inactive_product_is_rejected(client, admin_headers, env):
    ok(client.post(f"{API}/products/{env['pid2']}/disable", headers=admin_headers))
    body = request_body(env["wh"]["warehouse"], [(env["pid2"], 1)], customer_id=env["andina"])
    assert_error(_post(client, admin_headers, body), 409, "product_inactive")


def test_lot_must_belong_to_the_product(client, admin_headers, env):
    lot = create_lot(client, admin_headers, env["lot_pid"], "L-OK")
    other_product = create_product(
        client, admin_headers, env["andina"], sku="REQ-LOT-2", tracking_type="LOT"
    )
    foreign_lot = create_lot(client, admin_headers, other_product["id"], "L-OTRO")

    bad = request_body(
        env["wh"]["warehouse"],
        [line_body(env["lot_pid"], 1, lot_id=foreign_lot["id"])],
        customer_id=env["andina"],
    )
    assert_error(_post(client, admin_headers, bad), 422, "lot_mismatch")
    # Same product twice is fine with different lots (or lot + any lot).
    request = _draft(
        client,
        admin_headers,
        env,
        [line_body(env["lot_pid"], 1, lot_id=lot["id"]), line_body(env["lot_pid"], 2)],
    )
    assert [(line["lot_code"], line["quantity"]) for line in request["lines"]] == [
        ("L-OK", "1.000"),
        (None, "2.000"),
    ]


def test_fractional_quantities_for_weight_units(client, admin_headers, env):
    kg = create_product(client, admin_headers, env["andina"], sku="REQ-KG", unit_of_measure="KG")
    request = _draft(client, admin_headers, env, [(kg["id"], "2.125")])
    assert request["lines"][0]["quantity"] == "2.125"


def test_unknown_fields_and_invalid_enums(client, admin_headers, env):
    base = request_body(env["wh"]["warehouse"], [(env["pid"], 1)], customer_id=env["andina"])
    for extra in ({"status": "APPROVED"}, {"priority": "ALTA"}, {"request_type": "RETURN"}):
        assert_error(_post(client, admin_headers, {**base, **extra}), 422, "validation_error")
    lines = [{**line_body(env["pid"], 1), "unit_price": "10"}]
    assert_error(_post(client, admin_headers, {**base, "lines": lines}), 422, "validation_error")


# =========================================================================== edit / version
def test_patch_draft_increments_version(client, admin_headers, env):
    request = _draft(client, admin_headers, env)
    url_id = request["id"]

    updated = ok(_patch(client, admin_headers, url_id, {"priority": "URGENT", "notes": "Ya"}))
    assert updated["version"] == 2 and updated["priority"] == "URGENT"
    # Same values: nothing changes (no new version).
    same = ok(_patch(client, admin_headers, url_id, {"priority": "URGENT"}))
    assert same["version"] == 2
    # Full replacement of the lines.
    replaced = ok(
        _patch(
            client,
            admin_headers,
            url_id,
            {"lines": [line_body(env["pid2"], 4), line_body(env["pid"], 1)]},
        )
    )
    assert replaced["version"] == 3
    assert [(line["product_sku"], line["quantity"]) for line in replaced["lines"]] == [
        ("REQ-2", "4.000"),
        ("REQ-1", "1.000"),
    ]
    # Validation on the final result: removing the destination of a DISPATCH fails.
    assert_error(_patch(client, admin_headers, url_id, {"destination": None}), 422)
    assert get_request(client, admin_headers, url_id)["version"] == 3


def test_patch_can_switch_type_with_nulls(client, admin_headers, env):
    request = _draft(client, admin_headers, env)
    inbound = ok(
        _patch(
            client,
            admin_headers,
            request["id"],
            {"request_type": "INBOUND", "destination": None, "supplier_name": "Proveedor Nuevo"},
        )
    )
    assert inbound["request_type"] == "INBOUND" and inbound["destination"] is None
    assert inbound["supplier_name"] == "Proveedor Nuevo" and inbound["version"] == 2
    # And back, with a destination and without supplier.
    back = ok(
        _patch(
            client,
            admin_headers,
            request["id"],
            {"request_type": "DISPATCH", "destination": DESTINATION, "supplier_name": None},
        )
    )
    assert back["request_type"] == "DISPATCH" and back["supplier_name"] is None


def test_patch_rejects_customer_change_and_invalid_lines(client, admin_headers, env):
    request = _draft(client, admin_headers, env)
    assert_error(
        _patch(client, admin_headers, request["id"], {"customer_id": str(env["plata"])}),
        422,
        "validation_error",
    )
    assert_error(
        _patch(client, admin_headers, request["id"], {"lines": [line_body(env["plata_pid"], 1)]}),
        422,
    )
    assert_error(_patch(client, admin_headers, request["id"], {"lines": []}), 422)


# =========================================================================== lifecycle
def test_submit_freezes_policy_and_blocks_edits(client, admin_headers, env):
    request = _draft(client, admin_headers, env)
    submitted = ok(submit(client, admin_headers, request["id"]))
    assert submitted["status"] == "SUBMITTED" and submitted["submitted_at"]
    assert submitted["required_approvals"] == 1 and submitted["self_approval_allowed"] is False
    assert submitted["version"] == 1

    assert_error(submit(client, admin_headers, request["id"]), 409, "request_not_draft")
    error = assert_error(
        _patch(client, admin_headers, request["id"], {"notes": "cambio"}),
        409,
        "request_not_editable",
    )
    assert error["details"]["status"] == "SUBMITTED"


def test_submit_revalidates_the_content(client, admin_headers, env):
    request = _draft(client, admin_headers, env)
    ok(client.post(f"{API}/products/{env['pid']}/disable", headers=admin_headers))
    assert_error(submit(client, admin_headers, request["id"]), 409, "product_inactive")
    assert get_request(client, admin_headers, request["id"])["status"] == "DRAFT"


def test_withdraw_returns_to_draft_with_new_version(client, admin_headers, env):
    request = _draft(client, admin_headers, env)
    url = f"{API}/requests/{request['id']}/withdraw"
    assert_error(
        client.post(url, json={"reason": "x"}, headers=admin_headers), 409, "request_not_pending"
    )
    ok(submit(client, admin_headers, request["id"]))
    assert_error(client.post(url, json={}, headers=admin_headers), 422, "validation_error")
    assert_error(client.post(url, json={"reason": "  "}, headers=admin_headers), 422)

    withdrawn = ok(client.post(url, json={"reason": "Corregir cantidades"}, headers=admin_headers))
    assert withdrawn["status"] == "DRAFT" and withdrawn["version"] == 2
    assert withdrawn["submitted_at"] is None
    edited = ok(_patch(client, admin_headers, request["id"], {"lines": [line_body(env["pid"], 9)]}))
    assert edited["version"] == 3 and edited["lines"][0]["quantity"] == "9.000"
    assert ok(submit(client, admin_headers, request["id"]))["status"] == "SUBMITTED"


@pytest.mark.parametrize("submitted", [False, True])
def test_cancel_from_draft_or_submitted(client, admin_headers, env, submitted):
    request = _draft(client, admin_headers, env)
    if submitted:
        ok(submit(client, admin_headers, request["id"]))
    url = f"{API}/requests/{request['id']}/cancel"
    assert_error(client.post(url, json={}, headers=admin_headers), 422)
    cancelled = ok(client.post(url, json={"reason": "Ya no se necesita"}, headers=admin_headers))
    assert cancelled["status"] == "CANCELLED"
    assert cancelled["cancelled_reason"] == "Ya no se necesita"
    assert_error(
        client.post(url, json={"reason": "otra vez"}, headers=admin_headers),
        409,
        "request_not_cancellable",
    )
    assert_error(submit(client, admin_headers, request["id"]), 409, "request_not_draft")
    assert_error(
        _patch(client, admin_headers, request["id"], {"notes": "x"}), 409, "request_not_editable"
    )


def test_approved_request_is_immutable(client, admin_headers, auth_headers, env):
    request = _draft(client, admin_headers, env)
    ok(submit(client, admin_headers, request["id"]))
    converted = ok(approve(client, auth_headers(SUPERVISOR), request["id"]))
    assert converted["status"] == "CONVERTED" and converted["order_number"] == "PED-000001"

    for body in ({"notes": "x"}, {"lines": [line_body(env["pid"], 1)]}, {"priority": "LOW"}):
        error = assert_error(
            _patch(client, admin_headers, request["id"], body), 409, "request_not_editable"
        )
        assert error["details"]["status"] == "CONVERTED"
    assert_error(
        client.post(
            f"{API}/requests/{request['id']}/cancel", json={"reason": "x"}, headers=admin_headers
        ),
        409,
        "request_not_cancellable",
    )
    assert_error(
        client.post(
            f"{API}/requests/{request['id']}/withdraw", json={"reason": "x"}, headers=admin_headers
        ),
        409,
        "request_not_pending",
    )
    assert_error(submit(client, admin_headers, request["id"]), 409, "request_not_draft")


def test_request_not_found_and_invalid_id(client, admin_headers, env):
    assert_error(
        client.get(f"{API}/requests/00000000-0000-4000-8000-000000000000", headers=admin_headers),
        404,
        "not_found",
    )
    assert client.get(f"{API}/requests/no-es-uuid", headers=admin_headers).status_code == 404


# =========================================================================== list
def test_list_filters_and_order(client, admin_headers, auth_headers, env):
    first = _draft(client, admin_headers, env, notes="Pedido ACME")
    second = _draft(client, admin_headers, env, request_type="INBOUND")
    own = ok(
        _post(
            client,
            auth_headers(ANDINA_USER),
            request_body(env["wh"]["warehouse"], [(env["pid"], 1)]),
        ),
        201,
    )
    ok(submit(client, admin_headers, first["id"]))

    def numbers(headers, **params):
        query = {k: str(v).lower() if isinstance(v, bool) else str(v) for k, v in params.items()}
        page = ok(client.get(f"{API}/requests", query_string=query, headers=headers))
        return [item["number"] for item in page["items"]]

    assert numbers(admin_headers) == [own["number"], second["number"], first["number"]]
    assert numbers(admin_headers, status="SUBMITTED") == [first["number"]]
    assert numbers(admin_headers, request_type="INBOUND") == [second["number"]]
    assert numbers(admin_headers, q="acme") == [first["number"]]
    assert numbers(admin_headers, requested_by_me=True) == [second["number"], first["number"]]
    assert numbers(admin_headers, requested_by_me=False) == [own["number"]]
    assert numbers(auth_headers(ANDINA_USER)) == [own["number"], second["number"], first["number"]]
    assert numbers(auth_headers(PLATA_USER)) == []
    assert_error(
        client.get(
            f"{API}/requests",
            query_string={"customer_id": str(env["andina"])},
            headers=auth_headers(PLATA_USER),
        ),
        403,
        "customer_scope_violation",
    )
    assert_error(
        client.get(f"{API}/requests", query_string={"foo": "1"}, headers=admin_headers), 422
    )


# =========================================================================== attachments
def _upload(client, headers, request_id, content: bytes, name: str, mimetype: str, **form):
    data = {"file": (io.BytesIO(content), name, mimetype), **form}
    return client.post(
        f"{API}/requests/{request_id}/attachments",
        data=data,
        headers=headers,
        content_type="multipart/form-data",
    )


def _stored(app) -> list[Path]:
    root = Path(app.config["UPLOAD_DIR"]) / "requests"
    return sorted(p for p in root.iterdir() if p.is_file()) if root.exists() else []


@pytest.mark.parametrize(
    ("content", "name", "mimetype"),
    [
        (PNG, "remito.png", "image/png"),
        (PDF, "orden de compra.pdf", "application/pdf"),
        (JPEG, "foto.jpg", "image/jpeg"),
        (WEBP, "foto.webp", "image/webp"),
    ],
)
def test_attachment_roundtrip(app, client, admin_headers, env, content, name, mimetype):
    request = _draft(client, admin_headers, env)
    attachment = ok(
        _upload(
            client, admin_headers, request["id"], content, name, mimetype, description="OC firmada"
        ),
        201,
    )
    assert attachment["file_name"] == name and attachment["content_type"] == mimetype
    assert attachment["size_bytes"] == len(content)
    assert attachment["sha256"] == hashlib.sha256(content).hexdigest()
    assert attachment["description"] == "OC firmada"
    assert attachment["uploaded_by"]["full_name"] == "Admin TRACE"
    [stored] = _stored(app)
    assert stored.name != name and stored.read_bytes() == content
    detail = get_request(client, admin_headers, request["id"])
    assert [a["id"] for a in detail["attachments"]] == [attachment["id"]]
    assert detail["version"] == 1  # attachments do not create versions

    download = client.get(
        f"{API}/requests/{request['id']}/attachments/{attachment['id']}/download",
        headers=admin_headers,
    )
    assert download.status_code == 200 and download.data == content
    assert download.headers["Content-Type"].startswith(mimetype)
    assert download.headers["Content-Disposition"].startswith("attachment")
    assert "no-store" in download.headers["Cache-Control"]


@pytest.mark.parametrize(
    ("content", "name", "mimetype"),
    [
        (b"MZ\x90\x00binario", "virus.exe", "application/octet-stream"),
        (b"<svg></svg>", "imagen.svg", "image/svg+xml"),
        (PNG, "foto.png", "application/pdf"),
        (PDF, "foto.png", "image/png"),
        (b"<html>%PDF</html>", "oc.pdf", "application/pdf"),
        (PNG, "foto", "image/png"),
    ],
)
def test_attachment_unsupported_types(app, client, admin_headers, env, content, name, mimetype):
    request = _draft(client, admin_headers, env)
    assert_error(
        _upload(client, admin_headers, request["id"], content, name, mimetype),
        415,
        "unsupported_file_type",
    )
    assert _stored(app) == []
    assert get_request(client, admin_headers, request["id"])["attachments"] == []


def test_attachment_too_large_and_empty(app, client, admin_headers, env):
    request = _draft(client, admin_headers, env)
    big = PNG + b"\x00" * (10 * 1024 * 1024)
    error = assert_error(
        _upload(client, admin_headers, request["id"], big, "grande.png", "image/png"),
        413,
        "file_too_large",
    )
    assert error["details"]["max_bytes"] == 10 * 1024 * 1024
    assert_error(_upload(client, admin_headers, request["id"], b"", "vacio.png", "image/png"), 422)
    assert _stored(app) == []


def test_attachments_only_while_draft_or_submitted(client, admin_headers, auth_headers, env):
    request = _draft(client, admin_headers, env)
    ok(_upload(client, admin_headers, request["id"], PDF, "a.pdf", "application/pdf"), 201)
    ok(submit(client, admin_headers, request["id"]))
    ok(_upload(client, admin_headers, request["id"], PDF, "b.pdf", "application/pdf"), 201)
    ok(approve(client, auth_headers(SUPERVISOR), request["id"]))
    assert_error(
        _upload(client, admin_headers, request["id"], PDF, "c.pdf", "application/pdf"),
        409,
        "request_not_editable",
    )
    assert len(get_request(client, admin_headers, request["id"])["attachments"]) == 2


def test_attachment_access_and_isolation(client, admin_headers, auth_headers, env):
    request = ok(
        _post(
            client,
            auth_headers(ANDINA_USER),
            request_body(env["wh"]["warehouse"], [(env["pid"], 1)]),
        ),
        201,
    )
    # The customer user uploads to its own request (orders.create).
    attachment = ok(
        _upload(client, auth_headers(ANDINA_USER), request["id"], PDF, "oc.pdf", "application/pdf"),
        201,
    )
    url = f"{API}/requests/{request['id']}/attachments/{attachment['id']}/download"
    for email in (ANDINA_USER, AUDITOR, SUPERVISOR):
        assert client.get(url, headers=auth_headers(email)).status_code == 200, email
    assert_error(client.get(url, headers=auth_headers(PLATA_USER)), 404, "not_found")
    assert_error(
        client.get(f"{API}/requests/{request['id']}", headers=auth_headers(PLATA_USER)), 404
    )
    assert_error(
        _upload(client, auth_headers(PLATA_USER), request["id"], PDF, "x.pdf", "application/pdf"),
        404,
    )
    # Auditor reads but cannot upload; PICKER-like users without requests.read get 403.
    assert_error(
        _upload(client, auth_headers(AUDITOR), request["id"], PDF, "x.pdf", "application/pdf"),
        403,
        "forbidden",
    )
    assert_error(client.get(url, headers=auth_headers(OPERATOR)), 403, "forbidden")
    # Attachment of another request -> 404.
    other = _draft(client, admin_headers, env, [(env["pid2"], 1)])
    assert_error(
        client.get(
            f"{API}/requests/{other['id']}/attachments/{attachment['id']}/download",
            headers=admin_headers,
        ),
        404,
        "not_found",
    )


# =========================================================================== warehouse options
def test_warehouse_options(client, admin_headers, auth_headers, make_user, env):
    other = order_env(client, admin_headers, {"andina": env["andina"], "plata": env["plata"]}, "B2")
    ok(client.post(f"{API}/warehouses/{other['wh']['warehouse']}/disable", headers=admin_headers))

    for email in (ANDINA_USER, PLATA_USER, AUDITOR, SUPERVISOR):
        options = ok(client.get(f"{API}/requests/warehouse-options", headers=auth_headers(email)))
        assert options == [
            {"id": env["wh"]["warehouse"], "code": "DEP1", "name": "Depósito DEP1", "city": None}
        ], email
    _, picker = make_user("picker.opts@trace.local", role="PICKER")
    assert_error(client.get(f"{API}/requests/warehouse-options", headers=picker), 403, "forbidden")
    assert client.get(f"{API}/requests/warehouse-options").status_code == 401


def test_at_most_200_lines(client, admin_headers, env):
    lines = [line_body(env["pid"], 1, notes=str(i)) for i in range(201)]
    body = request_body(env["wh"]["warehouse"], lines, customer_id=env["andina"])
    error = assert_error(_post(client, admin_headers, body), 422, "validation_error")
    assert has_field_error(error, "lines")
