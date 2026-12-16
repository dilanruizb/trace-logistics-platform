"""Etapa 4 — receipt evidences: type / MIME / signature / size validation, download, access."""

from __future__ import annotations

import hashlib
import io
import os
from pathlib import Path

import pytest

from tests.helpers import ANDINA_USER, AUDITOR, PLATA_USER, assert_error, mongo_events
from tests.inventory_helpers import API, create_order, create_product, ok, receive, setup_warehouse

pytestmark = pytest.mark.usefixtures("demo_data", "inventory_consistent")

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00\x00\x00\rIHDR" + bytes(range(64))
PDF = b"%PDF-1.4\n1 0 obj << >> endobj\ntrailer << >>\n%%EOF\n"
JPEG = b"\xff\xd8\xff\xe0" + b"\x00" * 32
WEBP = b"RIFF\x24\x00\x00\x00WEBPVP8 " + b"\x00" * 24


@pytest.fixture
def receipt(client, admin_headers, demo_data):
    wh = setup_warehouse(client, admin_headers)
    product = create_product(client, admin_headers, demo_data["andina"])
    order = create_order(
        client, admin_headers, demo_data["andina"], wh["warehouse"], [(product["id"], 2)]
    )
    return ok(
        receive(
            client,
            admin_headers,
            order["id"],
            wh["P01"],
            [{"product_id": product["id"], "quantity": "2"}],
        ),
        201,
    )


def _upload(client, headers, receipt_id, content: bytes, name: str, mimetype: str, **form):
    data = {"file": (io.BytesIO(content), name, mimetype), **form}
    return client.post(
        f"{API}/receipts/{receipt_id}/evidences",
        data=data,
        headers=headers,
        content_type="multipart/form-data",
    )


def _stored_files(app) -> list[Path]:
    root = Path(app.config["UPLOAD_DIR"]) / "receipts"
    return sorted(p for p in root.iterdir() if p.is_file()) if root.exists() else []


@pytest.mark.parametrize(
    ("content", "name", "mimetype"),
    [
        (PNG, "foto remito.png", "image/png"),
        (PDF, "remito.PDF", "application/pdf"),
        (JPEG, "camion.jpeg", "image/jpeg"),
        (WEBP, "pallet.webp", "image/webp"),
    ],
)
def test_upload_and_download_roundtrip(
    app, client, admin_headers, receipt, content, name, mimetype
):
    response = _upload(
        client, admin_headers, receipt["id"], content, name, mimetype, description="Remito"
    )
    evidence = ok(response, 201)
    assert evidence["file_name"] == name and evidence["content_type"] == mimetype
    assert evidence["size_bytes"] == len(content)
    assert evidence["sha256"] == hashlib.sha256(content).hexdigest()
    assert evidence["description"] == "Remito"
    assert evidence["uploaded_by"]["full_name"] == "Admin TRACE"
    [stored] = _stored_files(app)
    assert stored.name != name and stored.read_bytes() == content  # server-side name

    detail = ok(client.get(f"{API}/receipts/{receipt['id']}", headers=admin_headers))
    assert [e["id"] for e in detail["evidences"]] == [evidence["id"]]

    download = client.get(
        f"{API}/receipts/{receipt['id']}/evidences/{evidence['id']}/download", headers=admin_headers
    )
    assert download.status_code == 200
    assert hashlib.sha256(download.data).hexdigest() == evidence["sha256"]
    assert download.headers["Content-Type"].startswith(mimetype)
    assert download.headers["Content-Disposition"].startswith("attachment")
    assert "no-store" in download.headers["Cache-Control"]
    assert mongo_events("receipt.evidence_uploaded")[0]["payload"]["sha256"] == evidence["sha256"]


def test_file_name_is_sanitized(client, admin_headers, receipt):
    evidence = ok(
        _upload(client, admin_headers, receipt["id"], PNG, "../../etc/pass:wd.png", "image/png"),
        201,
    )
    assert evidence["file_name"] == "pass_wd.png"  # base name only, no path characters


@pytest.mark.parametrize(
    ("content", "name", "mimetype"),
    [
        (b"MZ\x90\x00binario", "virus.exe", "application/octet-stream"),  # extension
        (b"<svg></svg>", "imagen.svg", "image/svg+xml"),  # extension
        (b"texto", "nota.txt", "text/plain"),
        (PNG, "foto.png", "application/pdf"),  # declared MIME does not match the extension
        (PNG, "foto.png", "image/jpeg"),
        (PDF, "foto.png", "image/png"),  # signature does not match
        (b"<html>%PDF</html>", "remito.pdf", "application/pdf"),
        (PNG, "foto", "image/png"),  # no extension
    ],
)
def test_unsupported_types_are_rejected(
    app, client, admin_headers, receipt, content, name, mimetype
):
    error = assert_error(
        _upload(client, admin_headers, receipt["id"], content, name, mimetype),
        415,
        "unsupported_file_type",
    )
    assert "image/png" in error["details"]["allowed"]
    assert _stored_files(app) == []


def test_empty_and_missing_file(client, admin_headers, receipt):
    assert_error(_upload(client, admin_headers, receipt["id"], b"", "vacio.png", "image/png"), 422)
    response = client.post(
        f"{API}/receipts/{receipt['id']}/evidences",
        data={"description": "sin archivo"},
        headers=admin_headers,
        content_type="multipart/form-data",
    )
    assert_error(response, 422)


def test_file_larger_than_10_mb(app, client, admin_headers, receipt):
    big = PNG + b"\x00" * (10 * 1024 * 1024)  # 10 MB + header
    error = assert_error(
        _upload(client, admin_headers, receipt["id"], big, "grande.png", "image/png"),
        413,
        "file_too_large",
    )
    assert error["details"]["max_bytes"] == 10 * 1024 * 1024
    assert _stored_files(app) == []
    # Exactly 10 MB is accepted.
    exact = PNG + b"\x00" * (10 * 1024 * 1024 - len(PNG))
    ok(_upload(client, admin_headers, receipt["id"], exact, "justo.png", "image/png"), 201)


def test_request_above_max_content_length(client, admin_headers, receipt):
    huge = PNG + b"\x00" * (12 * 1024 * 1024)
    assert_error(
        _upload(client, admin_headers, receipt["id"], huge, "enorme.png", "image/png"),
        413,
        "file_too_large",
    )


def test_evidence_access_control(client, admin_headers, auth_headers, receipt):
    evidence = ok(
        _upload(client, admin_headers, receipt["id"], PDF, "r.pdf", "application/pdf"), 201
    )
    url = f"{API}/receipts/{receipt['id']}/evidences/{evidence['id']}/download"

    # Owner customer user reads it; the other customer gets 404 (receipt and file hidden).
    own = client.get(url, headers=auth_headers(ANDINA_USER))
    assert own.status_code == 200 and own.data == PDF
    assert_error(client.get(url, headers=auth_headers(PLATA_USER)), 404, "not_found")
    assert_error(
        client.get(f"{API}/receipts/{receipt['id']}", headers=auth_headers(PLATA_USER)), 404
    )
    # Auditor (receipts.read, global) reads; customer users cannot upload.
    assert client.get(url, headers=auth_headers(AUDITOR)).status_code == 200
    assert_error(
        _upload(client, auth_headers(ANDINA_USER), receipt["id"], PNG, "a.png", "image/png"), 403
    )
    assert_error(
        _upload(client, auth_headers(AUDITOR), receipt["id"], PNG, "a.png", "image/png"), 403
    )


def test_evidence_of_another_receipt_is_not_found(client, admin_headers, receipt, demo_data):
    evidence = ok(_upload(client, admin_headers, receipt["id"], PNG, "a.png", "image/png"), 201)
    wh2 = setup_warehouse(client, admin_headers, "DEP2")
    product = create_product(client, admin_headers, demo_data["andina"], sku="OTRO")
    order = create_order(
        client, admin_headers, demo_data["andina"], wh2["warehouse"], [(product["id"], 1)]
    )
    other = ok(
        receive(
            client,
            admin_headers,
            order["id"],
            wh2["P01"],
            [{"product_id": product["id"], "quantity": "1"}],
        ),
        201,
    )
    url = f"{API}/receipts/{other['id']}/evidences/{evidence['id']}/download"
    assert_error(client.get(url, headers=admin_headers), 404, "not_found")


def test_testing_config_upload_dir_is_temporary():
    """Without an explicit UPLOAD_DIR the testing config never writes into backend/uploads."""
    import tempfile

    from app.core.config import TestingConfig

    config = TestingConfig()
    if "UPLOAD_DIR" not in os.environ:
        assert config.UPLOAD_DIR.startswith(tempfile.gettempdir())
    assert config.EVIDENCE_MAX_BYTES == 10 * 1024 * 1024
