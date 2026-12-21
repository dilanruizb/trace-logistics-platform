"""Global guard against NUL (``\\x00``) in text input: 422 ``validation_error`` instead of a
PostgreSQL 500, for query string, path params, form fields and JSON bodies (keys and values), and
before authentication. Normal input is not affected."""

from __future__ import annotations

import json
import uuid

import pytest

from tests.helpers import ADMIN, AUDITOR, assert_error

API = "/api/v1"
NUL_MESSAGE = "No puede contener caracteres nulos."


def _assert_nul_error(response, location: str) -> None:
    error = assert_error(response, 422, "validation_error")
    assert error["details"] == {"errors": {location: {"_schema": [NUL_MESSAGE]}}}


# ------------------------------------------------------------------------------- query string
@pytest.mark.parametrize(
    ("path", "param"),
    [
        ("/audit/events", "q"),
        ("/audit/events", "event_type"),
        ("/traceability/search", "q"),
        ("/products", "q"),
        ("/users", "q"),
        ("/customers", "q"),
        ("/orders", "q"),
        ("/incidents", "q"),
    ],
)
@pytest.mark.parametrize("value", ["ab\x00x", "\x00", "tail\x00"])
def test_nul_in_query_is_422_with_the_unified_error(
    demo_data, client, auth_headers, path, param, value
):
    response = client.get(f"{API}{path}", headers=auth_headers(ADMIN), query_string={param: value})
    _assert_nul_error(response, "query")


def test_nul_in_query_encoded_by_hand_and_in_unknown_params(demo_data, client, auth_headers):
    headers = auth_headers(ADMIN)
    _assert_nul_error(client.get(f"{API}/products?q=a%00b", headers=headers), "query")
    _assert_nul_error(client.get(f"{API}/products?q=ok&q=b%00", headers=headers), "query")
    _assert_nul_error(client.get(f"{API}/products?otro=%00", headers=headers), "query")


def test_nul_is_rejected_before_authentication(demo_data, client):
    _assert_nul_error(client.get(f"{API}/products?q=a%00b"), "query")
    _assert_nul_error(client.get(f"{API}/audit/events?q=%00"), "query")
    # without NUL the same request is a plain 401
    assert_error(client.get(f"{API}/products?q=ab"), 401)


# ------------------------------------------------------------------------------- path
def test_nul_in_a_path_parameter_is_422(demo_data, client, auth_headers):
    response = client.get(
        f"{API}/audit/entities/shipments%00/{uuid.uuid4()}", headers=auth_headers(AUDITOR)
    )
    _assert_nul_error(response, "path")


# ------------------------------------------------------------------------------- form
def test_nul_in_a_form_field_is_422(demo_data, client):
    response = client.post(
        f"{API}/auth/login", data={"email": "a\x00@trace.local", "password": "x"}
    )
    _assert_nul_error(response, "form")


def test_nul_in_a_multipart_file_content_is_not_a_text_field(demo_data, client):
    """Binary uploads legitimately contain NUL bytes: only text fields are inspected."""
    import io

    response = client.post(
        f"{API}/auth/login",
        data={"file": (io.BytesIO(b"MZ\x90\x00\x00binary"), "x.bin")},
        content_type="multipart/form-data",
    )
    error = assert_error(response, 422, "validation_error")
    assert NUL_MESSAGE not in json.dumps(error["details"])


# ------------------------------------------------------------------------------- json
@pytest.mark.parametrize(
    "body",
    [
        {"email": "a\x00@trace.local", "password": "x"},
        {"email": "a@trace.local", "password": "x\x00"},
        {"email": "a@trace.local", "password": "x", "extra": ["ok", {"deep": "n\x00"}]},
        {"em\x00ail": "a@trace.local", "password": "x"},
    ],
)
def test_nul_in_json_values_keys_and_nested_data_is_422(demo_data, client, body):
    _assert_nul_error(client.post(f"{API}/auth/login", json=body), "json")


def test_nul_escaped_in_raw_json_is_422(demo_data, client):
    response = client.post(
        f"{API}/auth/login",
        data='{"email": "a\\u0000b@trace.local", "password": "x"}',
        content_type="application/json",
    )
    _assert_nul_error(response, "json")


def test_nul_in_an_authenticated_json_write_is_422_and_writes_nothing(
    demo_data, app, client, admin_headers
):
    from tests.audit_helpers import audit_count

    before = audit_count(app)
    response = client.post(
        f"{API}/products",
        json={"sku": "NUL-1", "name": "Mal\x00nombre", "customer_id": str(demo_data["andina"])},
        headers=admin_headers,
    )
    _assert_nul_error(response, "json")
    assert audit_count(app) == before


# ------------------------------------------------------------------------------- no regressions
def test_ordinary_input_still_works(demo_data, client, auth_headers):
    headers = auth_headers(ADMIN)
    for text in ("camión", "ñandú 日本", "a\tb\nc", "emoji \U0001f69a", "%00", "\\x00", "\\u0000"):
        for path, param in (("/products", "q"), ("/audit/events", "q"), ("/users", "q")):
            response = client.get(f"{API}{path}", headers=headers, query_string={param: text})
            assert response.status_code == 200, (path, text, response.get_json())
    assert client.get(f"{API}/products", headers=headers).status_code == 200


def test_malformed_and_non_object_json_do_not_crash_the_guard(demo_data, client):
    for raw in ("{no es json", "[1, 2, 3]", '"solo texto"', "null", ""):
        response = client.post(f"{API}/auth/login", data=raw, content_type="application/json")
        assert response.status_code in (400, 415, 422), (raw, response.status_code)
        assert response.get_json()["error"]["code"] != "internal_server_error"


def test_nul_error_never_echoes_the_input(demo_data, client):
    response = client.post(f"{API}/auth/login", json={"email": "secreto\x00", "password": "x"})
    assert "secreto" not in response.get_data(as_text=True)
