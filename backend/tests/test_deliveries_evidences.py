"""Etapa 7 — delivery evidences: mandatory proof for DELIVERED / PARTIAL, file validation (MIME,
extension, magic bytes, size), download headers, voiding (auditable, never the last valid proof),
no overwriting and who may add evidences."""

from __future__ import annotations

import hashlib
import os

import pytest
import sqlalchemy as sa

from app.extensions import db
from tests.deliveries_helpers import (
    API,
    PDF,
    PNG,
    SIG,
    attempt,
    attempt_data,
    download,
    fail_attempt,
    out_for_delivery,
    post_evidence,
    void,
)
from tests.helpers import ANDINA_USER, SUPERVISOR, assert_error
from tests.orders_helpers import scalar
from tests.shipments_helpers import carrier_user, ok, ship_env

pytestmark = pytest.mark.usefixtures("demo_data", "inventory_consistent")

JPEG = b"\xff\xd8\xff\xe0\x00\x10JFIF\x00" + b"0" * 32 + b"\xff\xd9"
WEBP = b"RIFF\x24\x00\x00\x00WEBPVP8 " + b"0" * 32
MB10 = 10 * 1024 * 1024


@pytest.fixture
def env(client, admin_headers, auth_headers, demo_data):
    env = ship_env(client, admin_headers, auth_headers(SUPERVISOR), demo_data, quantity=30)
    env["admin"] = admin_headers
    env["wid"] = env["wh"]["warehouse"]
    return env


@pytest.fixture
def delivered(client, env):
    """A DELIVERED shipment with one signature; returns ``(shipment_id, attempt)``."""
    sid = out_for_delivery(client, env, 10)["id"]
    return sid, ok(attempt(client, env["admin"], sid, attempt_data("DELIVERED")), 201)


# --------------------------------------------------------------------------- mandatory proof
@pytest.mark.parametrize("result", ["DELIVERED", "PARTIAL"])
def test_evidence_is_mandatory_for_delivered_and_partial(client, env, result):
    admin = env["admin"]
    sid = out_for_delivery(client, env, 10, packages=2)["id"]
    data = attempt_data(result, evidences=[])
    if result == "PARTIAL":
        [first, _] = ok(client.get(f"{API}/shipments/{sid}/delivery", headers=admin))["items"]
        data["items"] = [{"shipment_item_id": first["id"], "delivered_quantity": "1"}]
    assert_error(attempt(client, admin, sid, data, files={}), 422, "evidence_required")
    # A DOCUMENT alone is not proof either.
    document = {**data, "evidences": [{"field": "file0", "evidence_type": "DOCUMENT"}]}
    response = attempt(
        client, admin, sid, document, files={"file0": (PDF, "acta.pdf", "application/pdf")}
    )
    assert_error(response, 422, "evidence_required")
    photo = {**data, "evidences": [{"field": "file0", "evidence_type": "PHOTO"}]}
    response = attempt(client, admin, sid, photo, files={"file0": (JPEG, "foto.jpg", "image/jpeg")})
    assert ok(response, 201)["evidences"][0]["content_type"] == "image/jpeg"


def test_several_evidences_in_one_attempt(client, env):
    admin = env["admin"]
    sid = out_for_delivery(client, env, 10)["id"]
    data = attempt_data(
        "DELIVERED",
        evidences=[
            SIG,
            {"field": "file1", "evidence_type": "PHOTO", "description": "Fachada"},
            {"field": "file2", "evidence_type": "DOCUMENT"},
        ],
    )
    files = {
        "file0": (PNG, "firma.png", "image/png"),
        "file1": (WEBP, "foto.webp", "image/webp"),
        "file2": (PDF, "acta.pdf", "application/pdf"),
    }
    body = ok(attempt(client, admin, sid, data, files=files), 201)
    # Same transaction, same ``uploaded_at``: the order inside one attempt is not significant.
    assert sorted(e["evidence_type"] for e in body["evidences"]) == [
        "DOCUMENT",
        "PHOTO",
        "SIGNATURE",
    ]
    photo = next(e for e in body["evidences"] if e["evidence_type"] == "PHOTO")
    assert photo["description"] == "Fachada" and photo["content_type"] == "image/webp"


def test_file_without_evidence_entry_and_missing_file_are_rejected(client, env):
    admin = env["admin"]
    sid = out_for_delivery(client, env, 10)["id"]
    extra = {"file0": (PNG, "a.png", "image/png"), "file1": (PNG, "b.png", "image/png")}
    assert_error(attempt(client, admin, sid, attempt_data("DELIVERED"), files=extra), 422)
    missing = attempt_data(
        "DELIVERED", evidences=[SIG, {"field": "file1", "evidence_type": "PHOTO"}]
    )
    assert_error(
        attempt(client, admin, sid, missing, files={"file0": (PNG, "a.png", "image/png")}), 422
    )
    assert ok(client.get(f"{API}/shipments/{sid}/delivery-attempts", headers=admin))["items"] == []


# --------------------------------------------------------------------------- file validation
@pytest.mark.parametrize(
    ("evidence_type", "content", "name", "mime"),
    [
        ("SIGNATURE", PDF, "firma.pdf", "application/pdf"),  # PDF only as DOCUMENT
        ("PHOTO", PDF, "foto.pdf", "application/pdf"),
        ("SIGNATURE", PNG, "firma.png", "image/jpeg"),  # MIME does not match the content
        ("SIGNATURE", JPEG, "firma.png", "image/png"),  # extension vs content
        ("SIGNATURE", b"not an image at all", "firma.png", "image/png"),  # fake magic bytes
        ("SIGNATURE", b"<svg xmlns='http://www.w3.org/2000/svg'/>", "f.svg", "image/svg+xml"),
        ("SIGNATURE", b"MZ\x90\x00" + b"0" * 40, "virus.exe", "application/octet-stream"),
        ("DOCUMENT", b"<html></html>", "acta.html", "text/html"),
    ],
    ids=[
        "pdf-as-signature",
        "pdf-as-photo",
        "mime-mismatch",
        "extension-mismatch",
        "fake-magic-bytes",
        "svg",
        "executable",
        "html-document",
    ],
)
def test_unsupported_files_are_rejected_with_415(client, env, evidence_type, content, name, mime):
    admin = env["admin"]
    sid = out_for_delivery(client, env, 10)["id"]
    data = attempt_data("DELIVERED", evidences=[{"field": "file0", "evidence_type": evidence_type}])
    response = attempt(client, admin, sid, data, files={"file0": (content, name, mime)})
    assert_error(response, 415, "unsupported_file_type")
    assert ok(client.get(f"{API}/shipments/{sid}/delivery-attempts", headers=admin))["items"] == []


def test_oversized_file_is_rejected_with_413_and_nothing_is_stored(app, client, env):
    admin = env["admin"]
    sid = out_for_delivery(client, env, 10)["id"]
    big = PNG[:8] + b"0" * (MB10 + 10)
    response = attempt(
        client, admin, sid, attempt_data("DELIVERED"), files={"file0": (big, "f.png", "image/png")}
    )
    assert_error(response, 413, "file_too_large")
    assert scalar(app, "SELECT count(*) FROM delivery_attempts") == 0
    assert scalar(app, "SELECT count(*) FROM delivery_evidences") == 0
    assert_error(
        attempt(
            client,
            admin,
            sid,
            attempt_data("DELIVERED"),
            files={"file0": (PNG, "f.png", "image/png")},
            key="short",
        ),
        422,
        "invalid_idempotency_key",
    )


def test_a_failed_attempt_leaves_no_files_on_disk(app, client, env):
    admin = env["admin"]
    sid = out_for_delivery(client, env, 10)["id"]
    # The file is valid but the attempt fails afterwards (quantity over the pending).
    [item] = ok(client.get(f"{API}/shipments/{sid}/delivery", headers=admin))["items"]
    data = attempt_data(
        "PARTIAL", items=[{"shipment_item_id": item["id"], "delivered_quantity": "11"}]
    )
    assert_error(attempt(client, admin, sid, data), 409, "delivery_exceeds_pending")
    uploads = app.config["UPLOAD_DIR"]
    files = [f for _, _, names in os.walk(uploads) for f in names] if os.path.isdir(uploads) else []
    assert files == []


def test_add_evidence_validation(client, env, delivered):
    _, a = delivered
    admin = env["admin"]
    assert_error(
        post_evidence(client, admin, a["id"], content=PDF, name="foto.pdf", mime="application/pdf"),
        415,
        "unsupported_file_type",
    )
    assert_error(post_evidence(client, admin, a["id"], evidence_type="VIDEO"), 422)
    assert_error(
        post_evidence(client, admin, a["id"], declared_latitude="95", declared_longitude="1"), 422
    )
    big = PNG[:8] + b"0" * (MB10 + 10)
    response = post_evidence(client, admin, a["id"], content=big)
    assert response.status_code == 413, response.get_json()
    document = ok(
        post_evidence(
            client,
            admin,
            a["id"],
            evidence_type="DOCUMENT",
            content=PDF,
            name="acta.pdf",
            mime="application/pdf",
            description="Acta firmada",
        ),
        201,
    )
    assert document["description"] == "Acta firmada"
    located = ok(
        post_evidence(
            client, admin, a["id"], declared_latitude="-34.6", declared_longitude="-58.4"
        ),
        201,
    )
    assert located["declared_location"]["source"] == "DECLARED"
    assert_error(post_evidence(client, admin, "00000000-0000-4000-8000-000000000000"), 404)


# --------------------------------------------------------------------------- download
def test_download_headers_and_content(client, env, delivered, auth_headers):
    _, a = delivered
    [evidence] = a["evidences"]
    response = download(client, env["admin"], a["id"], evidence["id"])
    assert response.status_code == 200 and response.data == PNG
    assert response.headers["Cache-Control"] == "private, no-store"
    assert response.headers["X-Content-Type-Options"] == "nosniff"
    assert response.headers["Content-Disposition"].startswith("attachment")
    assert "firma.png" in response.headers["Content-Disposition"]
    assert response.headers["Content-Type"].startswith("image/png")
    assert evidence["sha256"] == hashlib.sha256(PNG).hexdigest()
    # The owner customer downloads it too (read only).
    own = download(client, auth_headers(ANDINA_USER), a["id"], evidence["id"])
    assert own.status_code == 200 and own.data == PNG
    assert_error(
        download(client, env["admin"], a["id"], "00000000-0000-4000-8000-000000000000"), 404
    )


# --------------------------------------------------------------------------- voiding
def test_void_is_auditable_keeps_the_file_and_not_the_last_proof(app, client, env, delivered):
    _, a = delivered
    admin = env["admin"]
    [signature] = a["evidences"]
    photo = ok(post_evidence(client, admin, a["id"], description="Foto"), 201)
    assert photo["voided"] is False

    # Voiding the signature leaves the photo as valid proof.
    voided = ok(void(client, admin, a["id"], signature["id"], "Firma ilegible"))
    assert voided["voided"] is True and voided["void_reason"] == "Firma ilegible"
    assert voided["voided_at"]
    assert_error(
        void(client, admin, a["id"], signature["id"], "Otra vez"), 409, "evidence_already_voided"
    )
    # The last valid signature / photo of a DELIVERED attempt cannot be voided.
    assert_error(void(client, admin, a["id"], photo["id"], "Última"), 409, "evidence_required")
    assert_error(void(client, admin, a["id"], photo["id"], ""), 422)
    # A document can always be voided.
    document = ok(
        post_evidence(
            client,
            admin,
            a["id"],
            evidence_type="DOCUMENT",
            content=PDF,
            name="a.pdf",
            mime="application/pdf",
        ),
        201,
    )
    assert ok(void(client, admin, a["id"], document["id"], "Duplicado"))["voided"] is True
    # The row keeps who / when / why; the file and its hash stay.
    row = scalar(
        app,
        "SELECT voided_by_id IS NOT NULL AND voided_at IS NOT NULL "
        "AND void_reason = 'Firma ilegible' "
        "FROM delivery_evidences WHERE id = :id",
        id=signature["id"],
    )
    assert row is True
    assert download(client, admin, a["id"], signature["id"]).data == PNG
    assert_error(void(client, admin, a["id"], "00000000-0000-4000-8000-000000000000", "x"), 404)
    shown = ok(client.get(f"{API}/delivery-attempts/{a['id']}", headers=admin))
    assert [e["voided"] for e in shown["evidences"]] == [True, False, True]


def test_voiding_a_failed_attempt_evidence_is_allowed_even_if_last(client, env):
    admin = env["admin"]
    sid = out_for_delivery(client, env, 4)["id"]
    data = attempt_data("FAILED", evidences=[{"field": "file0", "evidence_type": "PHOTO"}])
    failed = ok(attempt(client, admin, sid, data), 201)
    [evidence] = failed["evidences"]
    assert (
        ok(void(client, admin, failed["id"], evidence["id"], "Foto equivocada"))["voided"] is True
    )


def test_evidences_are_never_overwritten(app, client, env, delivered):
    _, a = delivered
    admin = env["admin"]
    [first] = a["evidences"]
    second = ok(post_evidence(client, admin, a["id"], name="firma.png"), 201)
    third = ok(post_evidence(client, admin, a["id"], name="firma.png"), 201)
    assert len({first["id"], second["id"], third["id"]}) == 3
    stored = sa.text("SELECT stored_name FROM delivery_evidences WHERE attempt_id = :a")
    with app.app_context():
        names = list(db.session.scalars(stored, {"a": a["id"]}))
        db.session.remove()
    assert len(set(names)) == 3  # same file name, three different stored files
    shown = ok(client.get(f"{API}/delivery-attempts/{a['id']}", headers=admin))
    assert [e["id"] for e in shown["evidences"]] == [first["id"], second["id"], third["id"]]
    assert all(download(client, admin, a["id"], e["id"]).data == PNG for e in shown["evidences"])


# --------------------------------------------------------------------------- who may add
def test_only_the_author_or_manage_adds_evidences(client, env, auth_headers, make_user):
    admin = env["admin"]
    carrier = env["carrier"]
    _, driver_a = carrier_user(client, admin, auth_headers, carrier["id"], "chofer.a@trace.local")
    _, driver_b = carrier_user(client, admin, auth_headers, carrier["id"], "chofer.b@trace.local")
    _, recorder = make_user(
        "registrador@trace.local",
        permissions=["shipments.read", "deliveries.read", "deliveries.record"],
    )
    sid = out_for_delivery(client, env, 10)["id"]
    own = ok(attempt(client, driver_a, sid, attempt_data("DELIVERED")), 201)
    assert own["recorded_by_carrier_user"] is True
    # The author adds; another driver of the carrier and an internal user without manage do not.
    ok(post_evidence(client, driver_a, own["id"]), 201)
    assert_error(post_evidence(client, driver_b, own["id"]), 403, "forbidden")
    assert_error(post_evidence(client, recorder, own["id"]), 403, "forbidden")
    # An internal user with deliveries.manage may.
    ok(post_evidence(client, admin, own["id"]), 201)
    # The driver also sees (and downloads) the evidences of the attempts of his carrier's shipment.
    [first, *_] = ok(client.get(f"{API}/delivery-attempts/{own['id']}", headers=driver_a))[
        "evidences"
    ]
    assert download(client, driver_a, own["id"], first["id"]).status_code == 200


def test_failed_attempt_can_receive_late_evidence(client, env):
    admin = env["admin"]
    sid = out_for_delivery(client, env, 6)["id"]
    failed = ok(fail_attempt(client, admin, sid), 201)
    assert failed["evidences"] == []
    ok(post_evidence(client, admin, failed["id"]), 201)
