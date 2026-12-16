"""Etapa 3 — customers: new fields, contacts, audit and isolation."""

from __future__ import annotations

import pytest

from tests.catalog_helpers import API, ok
from tests.helpers import ANDINA_USER, PLATA_USER, SUPERVISOR, assert_error, mongo_events

pytestmark = pytest.mark.usefixtures("demo_data")


def _new_customer(client, headers, **extra):
    body = {
        "business_name": "Logística Sur S.A.",
        "trade_name": "LogiSur",
        "tax_identifier": "30-71999999-5",
        "email": "contacto@logisur.test",
        "phone": "+54 11 5555-0000",
        "address": "Av. Siempreviva 742",
        "city": "Rosario",
        "province": "Santa Fe",
        "country_code": "ar",
        "notes": "Cliente nuevo",
        **extra,
    }
    return client.post(f"{API}/customers", json=body, headers=headers)


def test_create_customer_with_all_fields_and_audit(client, admin_headers):
    customer = ok(_new_customer(client, admin_headers), 201)
    assert customer["trade_name"] == "LogiSur"
    assert customer["city"] == "Rosario" and customer["province"] == "Santa Fe"
    assert customer["country_code"] == "AR"  # normalized
    assert customer["notes"] == "Cliente nuevo"
    assert customer["created_by"]["full_name"] == "Admin TRACE"
    assert customer["updated_by"] == customer["created_by"]

    found = ok(client.get(f"{API}/customers?q=logisur", headers=admin_headers))
    assert [c["id"] for c in found["items"]] == [customer["id"]]


def test_customer_validation_and_duplicates(client, admin_headers):
    ok(_new_customer(client, admin_headers), 201)
    assert_error(_new_customer(client, admin_headers), 409, "tax_identifier_already_exists")
    error = assert_error(
        _new_customer(client, admin_headers, tax_identifier="30-1", country_code="ARG"),
        422,
        "validation_error",
    )
    assert "country_code" in error["details"]["errors"]["json"]


def test_update_customer_sets_updated_by(client, admin_headers, auth_headers, demo_data):
    supervisor = auth_headers(SUPERVISOR)
    # SUPERVISOR has no customers.update -> 403
    assert_error(
        client.patch(
            f"{API}/customers/{demo_data['andina']}", json={"city": "X"}, headers=supervisor
        ),
        403,
    )
    updated = ok(
        client.patch(
            f"{API}/customers/{demo_data['andina']}",
            json={"city": "Mendoza", "trade_name": "  ", "country_code": "cl"},
            headers=admin_headers,
        )
    )
    assert updated["city"] == "Mendoza" and updated["trade_name"] is None
    assert updated["country_code"] == "CL"
    assert updated["updated_by"]["full_name"] == "Admin TRACE"
    # tax_identifier is not editable
    assert_error(
        client.patch(
            f"{API}/customers/{demo_data['andina']}",
            json={"tax_identifier": "1"},
            headers=admin_headers,
        ),
        422,
    )


def test_customers_are_never_physically_deleted(client, admin_headers, demo_data):
    response = client.delete(f"{API}/customers/{demo_data['andina']}", headers=admin_headers)
    assert_error(response, 405)


def test_contacts_crud_and_single_primary(client, admin_headers, demo_data):
    url = f"{API}/customers/{demo_data['andina']}/contacts"
    first = ok(
        client.post(
            url,
            json={
                "full_name": "Laura Gómez",
                "is_primary": True,
                "email": "laura@andina.test",
                "position": "Compras",
            },
            headers=admin_headers,
        ),
        201,
    )
    second = ok(
        client.post(
            url, json={"full_name": "Juan Pérez", "is_primary": True}, headers=admin_headers
        ),
        201,
    )
    contacts = ok(client.get(url, headers=admin_headers))
    primaries = [c["id"] for c in contacts if c["is_primary"]]
    assert primaries == [second["id"]]
    assert first["created_by"]["full_name"] == "Admin TRACE"

    # Deactivating the primary contact clears the flag.
    patched = ok(
        client.patch(f"{url}/{second['id']}", json={"is_active": False}, headers=admin_headers)
    )
    assert patched["is_active"] is False and patched["is_primary"] is False
    assert_error(
        client.patch(f"{url}/{second['id']}", json={"is_primary": True}, headers=admin_headers),
        409,
        "inactive_primary_contact",
    )
    active = ok(client.get(f"{url}?is_active=true", headers=admin_headers))
    assert [c["id"] for c in active] == [first["id"]]
    assert_error(client.post(url, json={"full_name": " "}, headers=admin_headers), 422)
    assert_error(
        client.post(url, json={"full_name": "A", "email": "nope"}, headers=admin_headers), 422
    )
    assert mongo_events("customer_contact.created")


def test_contacts_isolation(client, admin_headers, auth_headers, demo_data):
    url = f"{API}/customers/{demo_data['andina']}/contacts"
    contact = ok(client.post(url, json={"full_name": "Laura"}, headers=admin_headers), 201)
    andina, plata = auth_headers(ANDINA_USER), auth_headers(PLATA_USER)
    assert len(ok(client.get(url, headers=andina))) == 1
    assert_error(client.get(url, headers=plata), 404)
    # Customer users can read but not edit contacts.
    assert_error(client.post(url, json={"full_name": "X"}, headers=andina), 403)
    assert_error(client.patch(f"{url}/{contact['id']}", json={"notes": "x"}, headers=plata), 403)
    # A contact id under another customer is not found.
    other = f"{API}/customers/{demo_data['plata']}/contacts/{contact['id']}"
    assert_error(client.patch(other, json={"notes": "x"}, headers=admin_headers), 404)
