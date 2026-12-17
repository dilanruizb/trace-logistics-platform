"""Etapa 8 — comments (internal / public) and evidences (types, signatures, size, download,
voiding, closed incidents) of an incident, plus the append-only guarantees of the database."""

from __future__ import annotations

import hashlib
from pathlib import Path

import pytest
import sqlalchemy as sa

from app.extensions import db
from tests.helpers import assert_error, mongo_events
from tests.incidents_helpers import (
    API,
    JPEG,
    PDF,
    PNG,
    WEBP,
    add_comment,
    advance,
    close,
    comments,
    detail,
    download,
    make_png,
    new_incident,
    ok,
    reopen,
    resolve,
    timeline,
    upload,
    void_evidence,
)

pytestmark = pytest.mark.usefixtures("demo_data")


@pytest.fixture
def incident(client, inc, itypes):
    return new_incident(client, inc["admin"], itypes["DAMAGED_GOODS"]["id"], inc["andina"])


# --------------------------------------------------------------------------- comments
def test_internal_and_public_comments(client, inc, incident):
    admin, ca, iid = inc["admin"], inc["ca"], incident["id"]
    internal = ok(add_comment(client, admin, iid, "Solo para el equipo", is_internal=True), 201)
    public = ok(add_comment(client, admin, iid, "Para todos"), 201)
    from_customer = ok(add_comment(client, ca, iid, "Soy el cliente", is_internal=True), 201)

    assert internal["is_internal"] is True and public["is_internal"] is False
    assert from_customer["is_internal"] is False  # forced public
    assert from_customer["author_is_customer"] is True and internal["author_is_customer"] is False
    assert internal["author"]["id"] == inc["admin_id"] and internal["created_at"]
    staff = [c["body"] for c in comments(client, admin, iid)]
    assert staff == ["Solo para el equipo", "Para todos", "Soy el cliente"]  # chronological
    assert [c["body"] for c in comments(client, ca, iid)] == ["Para todos", "Soy el cliente"]
    assert detail(client, admin, iid)["comments_count"] == 3
    assert detail(client, ca, iid)["comments_count"] == 2
    # Each comment leaves an event; internal ones are internal events.
    events = [e for e in timeline(client, admin, iid) if e["event_type"] == "COMMENT_ADDED"]
    assert [e["is_internal"] for e in events] == [True, False, False]
    assert len(mongo_events("incident_comment_added")) == 3
    customer_event = [
        e for e in mongo_events("incident_comment_added") if e["payload"]["by_customer"]
    ]
    assert len(customer_event) == 1


@pytest.mark.parametrize(
    "body",
    [
        {},
        {"body": ""},
        {"body": "   "},
        {"body": "x" * 4001},
        {"body": "ok", "foo": 1},
        {"body": "ok", "is_internal": "tal vez"},
    ],
)
def test_comment_validation(client, inc, incident, body):
    r = client.post(f"{API}/incidents/{incident['id']}/comments", json=body, headers=inc["admin"])

    assert_error(r, 422, "validation_error")
    assert comments(client, inc["admin"], incident["id"]) == []


def test_comment_limits_and_closed_incident(client, inc, itypes):
    created = new_incident(client, inc["admin"], itypes["DELAY"]["id"], inc["andina"])
    iid = created["id"]
    ok(add_comment(client, inc["admin"], iid, "x" * 4000), 201)
    advance(client, inc["admin"], iid, "CLOSED", assignee_id=inc["sup_id"])

    # Comments stay allowed after the closure (decision: follow-up / claims).
    assert add_comment(client, inc["admin"], iid, "Post cierre").status_code == 201
    assert add_comment(client, inc["ca"], iid, "El cliente aclara").status_code == 201


def test_comment_endpoint_has_no_edit_or_delete(client, inc, incident):
    comment = ok(add_comment(client, inc["admin"], incident["id"]), 201)
    url = f"{API}/incidents/{incident['id']}/comments/{comment['id']}"

    for method in ("put", "patch", "delete"):
        assert getattr(client, method)(
            url, json={"body": "x"}, headers=inc["admin"]
        ).status_code in (
            404,
            405,
        )
    assert comments(client, inc["admin"], incident["id"])[0]["body"] == "Un comentario"


# --------------------------------------------------------------------------- evidences: upload
@pytest.mark.parametrize(
    ("content", "name", "mime", "kind"),
    [
        (PNG, "foto.png", "image/png", "PHOTO"),
        (JPEG, "foto.jpg", "image/jpeg", "PHOTO"),
        (JPEG, "foto.jpeg", "image/jpeg", "PHOTO"),
        (WEBP, "foto.webp", "image/webp", "PHOTO"),
        (PDF, "doc.pdf", "application/pdf", "DOCUMENT"),
        (PNG, "captura.png", "image/png", "DOCUMENT"),
    ],
)
def test_upload_valid_evidence(client, inc, incident, app, content, name, mime, kind):
    r = upload(
        client,
        inc["admin"],
        incident["id"],
        content=content,
        name=name,
        mime=mime,
        evidence_type=kind,
        description="Descripción",
    )

    evidence = ok(r, 201)
    assert evidence["evidence_type"] == kind and evidence["content_type"] == mime
    assert evidence["size_bytes"] == len(content)
    assert evidence["sha256"] == hashlib.sha256(content).hexdigest()
    assert evidence["description"] == "Descripción" and evidence["voided"] is False
    assert evidence["uploaded_by"]["id"] == inc["admin_id"] and evidence["file_name"].endswith(
        name[-4:]
    )
    assert "stored_name" not in evidence  # never exposed
    stored = list((Path(app.config["UPLOAD_DIR"]) / "incidents").iterdir())
    assert len(stored) == 1 and stored[0].read_bytes() == content
    assert [e["event_type"] for e in timeline(client, inc["admin"], incident["id"])][-1] == (
        "EVIDENCE_ADDED"
    )
    assert mongo_events("incident_evidence_added")[0]["payload"]["sha256"] == evidence["sha256"]
    assert detail(client, inc["admin"], incident["id"])["evidences"][0]["id"] == evidence["id"]


@pytest.mark.parametrize(
    ("content", "name", "mime", "kind", "status"),
    [
        (PDF, "doc.pdf", "application/pdf", "PHOTO", 415),  # a PDF is not a photo
        (b"esto no es una imagen", "falsa.png", "image/png", "PHOTO", 415),  # magic bytes
        (PNG, "foto.png", "image/jpeg", "PHOTO", 415),  # declared type != extension
        (PNG, "foto.jpg", "image/png", "PHOTO", 415),
        (JPEG, "foto.png", "image/png", "PHOTO", 415),  # JPEG bytes in a .png
        (b"%PDF-no", "doc.png", "image/png", "DOCUMENT", 415),
        (b"MZ\x90\x00", "virus.exe", "application/octet-stream", "DOCUMENT", 415),
        (b"<svg/>", "dibujo.svg", "image/svg+xml", "PHOTO", 415),
        (b"<html></html>", "pagina.html", "text/html", "DOCUMENT", 415),
        (PNG, "sin_extension", "image/png", "PHOTO", 415),
        (b"", "vacia.png", "image/png", "PHOTO", 422),
    ],
)
def test_upload_rejected(client, inc, incident, app, content, name, mime, kind, status):
    r = upload(
        client,
        inc["admin"],
        incident["id"],
        content=content,
        name=name,
        mime=mime,
        evidence_type=kind,
    )

    error = assert_error(r, status)
    assert error["code"] in ("unsupported_file_type", "validation_error")
    assert detail(client, inc["admin"], incident["id"])["evidences"] == []
    uploads = Path(app.config["UPLOAD_DIR"]) / "incidents"
    assert not uploads.exists() or list(uploads.iterdir()) == []


def test_upload_size_limit(client, inc, incident):
    just_fits = make_png(10 * 1024 * 1024 - len(PNG))
    too_big = make_png(10 * 1024 * 1024 - len(PNG) + 1)

    assert upload(client, inc["admin"], incident["id"], content=just_fits).status_code == 201
    assert_error(
        upload(client, inc["admin"], incident["id"], content=too_big), 413, "file_too_large"
    )
    assert len(detail(client, inc["admin"], incident["id"])["evidences"]) == 1


def test_upload_form_validation(client, inc, incident):
    iid = incident["id"]
    url = f"{API}/incidents/{iid}/evidences"
    import io

    for form in (
        {"evidence_type": "PHOTO"},  # no file
        {"file": (io.BytesIO(PNG), "a.png", "image/png")},  # no type
        {"evidence_type": "VIDEO", "file": (io.BytesIO(PNG), "a.png", "image/png")},
        {
            "evidence_type": "PHOTO",
            "file": (io.BytesIO(PNG), "a.png", "image/png"),
            "description": "d" * 501,
        },
        {"evidence_type": "PHOTO", "file": (io.BytesIO(PNG), "a.png", "image/png"), "foo": "x"},
    ):
        r = client.post(url, data=form, headers=inc["admin"], content_type="multipart/form-data")
        assert_error(r, 422, "validation_error")
    assert detail(client, inc["admin"], iid)["evidences"] == []


def test_upload_sanitizes_file_name(client, inc, incident):
    evidence = ok(upload(client, inc["admin"], incident["id"], name="../../etc/pass wd.png"), 201)

    assert "/" not in evidence["file_name"] and ".." not in evidence["file_name"]
    assert evidence["file_name"].endswith(".png")


# --------------------------------------------------------------------------- evidences: download
def test_download_headers_and_content(client, inc, incident):
    evidence = ok(upload(client, inc["admin"], incident["id"], name="foto.png"), 201)

    for key in ("admin", "audit", "sup", "disp"):
        r = download(client, inc[key], incident["id"], evidence["id"])
        assert r.status_code == 200 and r.data == PNG, key
    r = download(client, inc["ca"], incident["id"], evidence["id"])  # the customer's own incident
    assert r.status_code == 200
    assert r.headers["Content-Type"] == "image/png"
    assert (
        "attachment" in r.headers["Content-Disposition"]
        and "foto.png" in r.headers["Content-Disposition"]
    )
    assert r.headers["X-Content-Type-Options"] == "nosniff"
    assert r.headers["Cache-Control"] == "private, no-store"
    assert "sandbox" in r.headers["Content-Security-Policy"]
    pdf = ok(
        upload(
            client,
            inc["admin"],
            incident["id"],
            content=PDF,
            name="a.pdf",
            mime="application/pdf",
            evidence_type="DOCUMENT",
        ),
        201,
    )
    r = download(client, inc["admin"], incident["id"], pdf["id"])
    assert r.headers["Content-Type"] == "application/pdf" and r.data == PDF


def test_download_wrong_incident_or_unknown_or_denied(client, inc, itypes, incident):
    other = new_incident(client, inc["admin"], itypes["DELAY"]["id"], inc["andina"])
    evidence = ok(upload(client, inc["admin"], incident["id"]), 201)

    assert_error(download(client, inc["admin"], other["id"], evidence["id"]), 404)
    assert_error(
        download(client, inc["admin"], incident["id"], "00000000-0000-4000-8000-000000000001"), 404
    )
    assert_error(download(client, inc["cp"], incident["id"], evidence["id"]), 404)
    assert_error(download(client, inc["carrier"], incident["id"], evidence["id"]), 403)
    assert_error(download(client, inc["oper"], incident["id"], evidence["id"]), 403)


# --------------------------------------------------------------------------- evidences: void
def test_void_evidence(client, inc, incident):
    admin, ca, iid = inc["admin"], inc["ca"], incident["id"]
    evidence = ok(upload(client, ca, iid), 201)  # the customer attaches it
    eid = evidence["id"]

    for body in ({}, {"reason": ""}, {"reason": "  "}, {"reason": "x" * 501}):
        assert_error(
            client.post(f"{API}/incidents/{iid}/evidences/{eid}/void", json=body, headers=admin),
            422,
            "validation_error",
        )
    assert void_evidence(client, ca, iid, eid).status_code == 403
    assert void_evidence(client, inc["audit"], iid, eid).status_code == 403
    voided = ok(void_evidence(client, admin, iid, eid, "Foto equivocada"))
    assert voided["voided"] is True and voided["void_reason"] == "Foto equivocada"
    assert voided["voided_at"]
    assert_error(void_evidence(client, admin, iid, eid), 409, "evidence_already_voided")
    assert_error(void_evidence(client, admin, iid, "00000000-0000-4000-8000-000000000001"), 404)

    # The file and its hash stay; the staff (manage) can still download it, the customer cannot.
    assert download(client, admin, iid, eid).status_code == 200
    assert_error(download(client, ca, iid, eid), 404)
    seen = detail(client, ca, iid)["evidences"][0]
    assert seen["voided"] is True and seen["void_reason"] is None
    assert detail(client, admin, iid)["evidences"][0]["void_reason"] == "Foto equivocada"
    assert detail(client, inc["audit"], iid)["evidences"][0]["void_reason"] == "Foto equivocada"
    kinds_customer = [e["event_type"] for e in timeline(client, ca, iid)]
    assert "EVIDENCE_VOIDED" not in kinds_customer and "EVIDENCE_ADDED" in kinds_customer
    staff_voided = [e for e in timeline(client, admin, iid) if e["event_type"] == "EVIDENCE_VOIDED"]
    assert (
        staff_voided[0]["is_internal"] is True
        and staff_voided[0]["data"]["reason"] == "Foto equivocada"
    )
    assert mongo_events("incident_evidence_voided")[0]["payload"]["reason"] == "Foto equivocada"
    # A voided evidence is no longer in "available" but remains listed (voided = true).
    assert len(detail(client, admin, iid)["evidences"]) == 1


def test_void_of_an_evidence_of_another_incident_is_404(client, inc, itypes, incident):
    other = new_incident(client, inc["admin"], itypes["DELAY"]["id"], inc["andina"])
    evidence = ok(upload(client, inc["admin"], incident["id"]), 201)

    assert_error(void_evidence(client, inc["admin"], other["id"], evidence["id"]), 404)
    assert detail(client, inc["admin"], incident["id"])["evidences"][0]["voided"] is False


# --------------------------------------------------------------------------- evidences vs. state
def test_evidences_by_state(client, inc, itypes):
    created = new_incident(client, inc["admin"], itypes["DELAY"]["id"], inc["andina"])
    iid = created["id"]

    assert upload(client, inc["admin"], iid).status_code == 201  # OPEN
    advance(client, inc["admin"], iid, "RESOLVED", assignee_id=inc["sup_id"])
    assert upload(client, inc["admin"], iid).status_code == 201  # RESOLVED: allowed
    ok(close(client, inc["admin"], iid))
    # CLOSED: neither staff nor customer can attach more.
    assert_error(upload(client, inc["admin"], iid), 409, "incident_not_editable")
    assert_error(upload(client, inc["ca"], iid), 409, "incident_not_editable")
    assert len(detail(client, inc["admin"], iid)["evidences"]) == 2
    # An evidence of a closed incident can still be voided (audit trail); reopening allows uploads.
    first = detail(client, inc["admin"], iid)["evidences"][0]
    assert void_evidence(client, inc["admin"], iid, first["id"]).status_code == 200
    ok(reopen(client, inc["admin"], iid))
    assert upload(client, inc["admin"], iid).status_code == 201
    assert len(detail(client, inc["admin"], iid)["evidences"]) == 3
    assert resolve  # helper imported for symmetry with the other modules


# --------------------------------------------------------------------------- DB guarantees
def _db_error(app, sql: str, **params) -> str | None:
    with app.app_context():
        try:
            db.session.execute(sa.text(sql), params)
            return None
        except sa.exc.DBAPIError as error:
            return getattr(error.orig.diag, "constraint_name", None) or str(error.orig)
        finally:
            db.session.rollback()
            db.session.remove()


def test_events_and_comments_are_append_only(app, client, inc, incident):
    ok(add_comment(client, inc["admin"], incident["id"], "inmutable"), 201)

    assert (
        _db_error(app, "UPDATE incident_events SET data = '{}'::jsonb")
        == "trg_incident_events_immutable"
    )
    assert _db_error(app, "UPDATE incident_events SET event_type = 'CLOSED'") == (
        "trg_incident_events_immutable"
    )
    assert _db_error(app, "UPDATE incident_events SET is_internal = false") == (
        "trg_incident_events_immutable"
    )
    assert _db_error(app, "DELETE FROM incident_events") == "trg_incident_events_immutable"
    assert _db_error(app, "UPDATE incident_comments SET body = 'editado'") == (
        "trg_incident_comments_immutable"
    )
    assert _db_error(app, "UPDATE incident_comments SET is_internal = true") == (
        "trg_incident_comments_immutable"
    )
    assert _db_error(app, "DELETE FROM incident_comments") == "trg_incident_comments_immutable"
    assert comments(client, inc["admin"], incident["id"])[0]["body"] == "inmutable"
    assert len(timeline(client, inc["admin"], incident["id"])) == 2


def test_event_and_comment_checks_in_the_database(app, client, inc, incident):
    base = {"i": incident["id"], "c": inc["andina"], "u": inc["admin_id"]}

    event = (
        "INSERT INTO incident_events (id, incident_id, customer_id, event_type, actor_id, "
        "is_internal, data{extra}) VALUES (gen_random_uuid(), :i, :c, {etype}, :u, false, "
        "{data}{vals})"
    )
    assert _db_error(
        app, event.format(extra="", etype="'BOGUS'", data="'{}'::jsonb", vals=""), **base
    ) == ("ck_incident_events_event_type_valid")
    assert _db_error(
        app, event.format(extra="", etype="'CREATED'", data="'[]'::jsonb", vals=""), **base
    ) == ("ck_incident_events_data_is_object")
    assert (
        _db_error(
            app,
            event.format(
                extra=", to_status", etype="'CREATED'", data="'{}'::jsonb", vals=", 'BOGUS'"
            ),
            **base,
        )
        == "ck_incident_events_to_status_valid"
    )
    # Ownership: the incident belongs to Andina; an event for Plata is refused (composite FK).
    assert (
        _db_error(
            app,
            event.format(extra="", etype="'CREATED'", data="'{}'::jsonb", vals=""),
            i=incident["id"],
            c=inc["plata"],
            u=inc["admin_id"],
        )
        == "fk_incident_events_incident_owner"
    )
    assert (
        _db_error(
            app,
            "INSERT INTO incident_comments (id, incident_id, customer_id, author_id, body, "
            "is_internal) "
            "VALUES (gen_random_uuid(), :i, :c, :u, '  ', false)",
            **base,
        )
        == "ck_incident_comments_body_not_blank"
    )
    assert (
        _db_error(
            app,
            "INSERT INTO incident_comments (id, incident_id, customer_id, author_id, body, "
            "is_internal) "
            "VALUES (gen_random_uuid(), :i, :c, :u, 'x', false)",
            i=incident["id"],
            c=inc["plata"],
            u=inc["admin_id"],
        )
        == "fk_incident_comments_incident_owner"
    )


def test_evidence_rows_are_protected_in_the_database(app, client, inc, incident):
    evidence = ok(upload(client, inc["admin"], incident["id"]), 201)
    eid = evidence["id"]

    assert _db_error(app, "DELETE FROM incident_evidences") == "trg_incident_evidences_no_delete"
    for column, value in (
        ("file_name", "'otro.png'"),
        ("sha256", "repeat('a', 64)"),
        ("size_bytes", "5"),
        ("description", "'x'"),
        ("evidence_type", "'DOCUMENT'"),
    ):
        assert _db_error(app, f"UPDATE incident_evidences SET {column} = {value}") == (  # noqa: S608
            "trg_incident_evidences_immutable"
        ), column
    # Voiding: coherent trio, once.
    assert _db_error(app, "UPDATE incident_evidences SET voided_at = now()") == (
        "ck_incident_evidences_void_coherent"
    )
    ok(void_evidence(client, inc["admin"], incident["id"], eid))
    assert _db_error(app, "UPDATE incident_evidences SET void_reason = 'otra razón'") == (
        "trg_incident_evidences_already_voided"
    )
    assert (
        _db_error(
            app,
            "UPDATE incident_evidences SET voided_at = NULL, voided_by_id = NULL, "
            "void_reason = NULL",
        )
        == "trg_incident_evidences_already_voided"
    )


def test_evidence_checks_in_the_database(app, client, inc, incident, itypes):
    insert = (
        "INSERT INTO incident_evidences (id, incident_id, customer_id, evidence_type, file_name, "
        "stored_name, content_type, size_bytes, sha256, uploaded_by_id{extra}) VALUES "
        "(gen_random_uuid(), :i, :c, :t, 'f.png', gen_random_uuid()::text, :m, :s, :h, :u{vals})"
    )
    good = {
        "i": incident["id"],
        "c": inc["andina"],
        "t": "PHOTO",
        "m": "image/png",
        "s": 10,
        "h": "a" * 64,
        "u": inc["admin_id"],
    }
    fmt = {"extra": "", "vals": ""}

    assert (
        _db_error(app, insert.format(**fmt), **{**good, "s": 0})
        == "ck_incident_evidences_size_valid"
    )
    assert _db_error(app, insert.format(**fmt), **{**good, "s": 10 * 1024 * 1024 + 1}) == (
        "ck_incident_evidences_size_valid"
    )
    assert _db_error(app, insert.format(**fmt), **{**good, "h": "xyz"}) == (
        "ck_incident_evidences_sha256_format"
    )
    assert _db_error(app, insert.format(**fmt), **{**good, "m": "application/pdf"}) == (
        "ck_incident_evidences_content_type_valid"  # a PDF is only valid as DOCUMENT
    )
    assert _db_error(app, insert.format(**fmt), **{**good, "t": "VIDEO"}) == (
        "ck_incident_evidences_evidence_type_valid"
    )
    assert _db_error(app, insert.format(**fmt), **{**good, "c": inc["plata"]}) == (
        "fk_incident_evidences_incident_owner"
    )
    assert (
        _db_error(
            app,
            insert.format(extra=", voided_at, voided_by_id, void_reason", vals=", now(), :u, 'r'"),
            **good,
        )
        == "trg_incident_evidences_void_on_insert"
    )
    # No evidence on a CLOSED incident, not even through SQL.
    closed = new_incident(client, inc["admin"], itypes["DELAY"]["id"], inc["andina"])
    advance(client, inc["admin"], closed["id"], "CLOSED", assignee_id=inc["sup_id"])
    assert _db_error(app, insert.format(**fmt), **{**good, "i": closed["id"]}) == (
        "trg_incident_evidences_incident_closed"
    )
