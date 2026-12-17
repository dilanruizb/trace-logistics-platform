"""Etapa 6 — carriers: CRUD, services, contacts, coverage (PUT replaces), ``covers``, enable /
disable (not with active shipments), validations, permissions and audit fields."""

from __future__ import annotations

import pytest

from tests.helpers import ADMIN, ANDINA_USER, AUDITOR, OPERATOR, SUPERVISOR, assert_error
from tests.shipments_helpers import (
    API,
    confirm_dispatch,
    create_dispatch,
    make_carrier,
    ok,
    ready_shipment,
    ship_env,
)

pytestmark = pytest.mark.usefixtures("demo_data")

CARRIER_KEYS = {
    "id",
    "code",
    "name",
    "trade_name",
    "tax_id",
    "email",
    "phone",
    "address",
    "city",
    "province",
    "country_code",
    "website",
    "notes",
    "integration_type",
    "tracking_url_template",
    "is_active",
    "services",
    "contacts",
    "coverage",
    "users_count",
    "created_at",
    "updated_at",
    "created_by",
    "updated_by",
}


def _post(client, headers, body, path="/carriers"):
    return client.post(f"{API}{path}", json=body, headers=headers)


# ----------------------------------------------------------------------------- CRUD
def test_create_carrier_defaults_and_shape(client, admin_headers, demo_data):
    carrier = ok(_post(client, admin_headers, {"code": "OCA", "name": "OCA S.A."}), 201)

    assert set(carrier) == CARRIER_KEYS
    assert carrier["code"] == "OCA" and carrier["name"] == "OCA S.A."
    assert carrier["country_code"] == "AR"
    assert carrier["integration_type"] == "MANUAL"
    assert carrier["is_active"] is True
    assert carrier["services"] == [] and carrier["contacts"] == [] and carrier["coverage"] == []
    assert carrier["users_count"] == 0
    assert carrier["created_by"]["id"] == str(demo_data["users"][ADMIN])
    assert carrier["created_at"] and carrier["updated_at"]


def test_create_carrier_full_fields(client, admin_headers):
    carrier = ok(
        _post(
            client,
            admin_headers,
            {
                "code": "AND-1",
                "name": "Andreani Logística S.A.",
                "trade_name": "Andreani",
                "tax_id": "30-12345678-9",
                "email": "ops@andreani.test",
                "phone": "+54 11 5555-0000",
                "address": "Av. Corrientes 1000",
                "city": "CABA",
                "province": "Buenos Aires",
                "website": "https://andreani.test",
                "notes": "Nacional",
                "integration_type": "API",
                "tracking_url_template": "https://andreani.test/track/{tracking}",
            },
        ),
        201,
    )
    assert carrier["integration_type"] == "API"
    assert carrier["tracking_url_template"] == "https://andreani.test/track/{tracking}"
    assert carrier["trade_name"] == "Andreani"


@pytest.mark.parametrize(
    "body",
    [
        {"name": "Sin código"},
        {"code": "OCA"},
        {"code": "a", "name": "X"},
        {"code": "oca", "name": "X"},
        {"code": "OCA CORREO", "name": "X"},
        {"code": "-OCA", "name": "X"},
        {"code": "A" * 21, "name": "X"},
        {"code": "OCA", "name": "  "},
        {"code": "OCA", "name": "X", "integration_type": "SOAP"},
        {"code": "OCA", "name": "X", "email": "no-es-email"},
        {"code": "OCA", "name": "X", "country_code": "ARG"},
        {"code": "OCA", "name": "X", "tracking_url_template": "https://x.test/sin-marcador"},
        {"code": "OCA", "name": "X", "tracking_url_template": "ftp://x.test/{tracking}"},
        {"code": "OCA", "name": "X", "website": "javascript:alert(1)"},
        {"code": "OCA", "name": "X", "campo_desconocido": 1},
    ],
)
def test_create_carrier_validation(client, admin_headers, body):
    assert_error(_post(client, admin_headers, body), 422, "validation_error")


def test_carrier_code_is_unique_case_insensitively_and_immutable(client, admin_headers):
    carrier = make_carrier(client, admin_headers, "OCA")

    assert_error(
        _post(client, admin_headers, {"code": "OCA", "name": "Otra"}),
        409,
        "carrier_code_already_exists",
    )
    # The code cannot be changed (unknown field in the PATCH schema).
    assert_error(
        client.patch(
            f"{API}/carriers/{carrier['id']}", json={"code": "NUEVO"}, headers=admin_headers
        ),
        422,
        "validation_error",
    )
    assert ok(client.get(f"{API}/carriers/{carrier['id']}", headers=admin_headers))["code"] == "OCA"


def test_update_carrier(client, admin_headers, demo_data):
    carrier = make_carrier(client, admin_headers, "OCA")
    updated = ok(
        client.patch(
            f"{API}/carriers/{carrier['id']}",
            json={"name": "OCA Nueva", "integration_type": "API", "phone": "123"},
            headers=admin_headers,
        )
    )
    assert updated["name"] == "OCA Nueva" and updated["integration_type"] == "API"
    assert updated["phone"] == "123"
    assert updated["services"] and updated["coverage"]
    assert updated["updated_by"]["id"] == str(demo_data["users"][ADMIN])
    assert_error(
        client.patch(f"{API}/carriers/{carrier['id']}", json={"name": ""}, headers=admin_headers),
        422,
        "validation_error",
    )


def test_get_unknown_carrier_is_404(client, admin_headers):
    assert_error(
        client.get(f"{API}/carriers/00000000-0000-4000-8000-000000000000", headers=admin_headers),
        404,
    )
    assert_error(client.get(f"{API}/carriers/no-uuid", headers=admin_headers), 404)


def test_list_carriers_filters_and_pagination(client, admin_headers):
    a = make_carrier(client, admin_headers, "ALFA", name="Alfa Cargas", province="Córdoba")
    b = make_carrier(client, admin_headers, "BETA", name="Beta Express", province="Mendoza")
    ok(client.post(f"{API}/carriers/{b['id']}/disable", headers=admin_headers))

    page = ok(client.get(f"{API}/carriers", headers=admin_headers))
    assert set(page) == {"items", "page", "page_size", "total", "pages"}
    assert page["total"] == 2
    assert [c["code"] for c in page["items"]] == ["ALFA", "BETA"]  # ordered by name

    def codes(**params):
        return [
            c["code"]
            for c in ok(client.get(f"{API}/carriers", query_string=params, headers=admin_headers))[
                "items"
            ]
        ]

    assert codes(q="express") == ["BETA"]
    assert codes(q="ALF") == ["ALFA"]
    assert codes(is_active="true") == ["ALFA"]
    assert codes(is_active="false") == ["BETA"]
    assert codes(province="mendoza") == ["BETA"]
    assert codes(province="Córdoba") == ["ALFA"]
    assert codes(q="no-existe") == []
    assert (
        ok(
            client.get(
                f"{API}/carriers", query_string={"page_size": 1, "page": 2}, headers=admin_headers
            )
        )["items"][0]["id"]
        == b["id"]
    )
    assert a["id"] != b["id"]
    for bad in ({"page": 0}, {"page_size": 101}, {"is_active": "quizas"}, {"foo": 1}):
        assert_error(client.get(f"{API}/carriers", query_string=bad, headers=admin_headers), 422)


def test_list_carriers_province_matches_coverage(client, admin_headers):
    carrier = make_carrier(client, admin_headers, "COBERT", coverage=False)
    ok(
        client.put(
            f"{API}/carriers/{carrier['id']}/coverage",
            json={"coverage": [{"country_code": "AR", "province": "Salta"}]},
            headers=admin_headers,
        )
    )
    items = ok(
        client.get(f"{API}/carriers", query_string={"province": "salta"}, headers=admin_headers)
    )["items"]
    assert [c["code"] for c in items] == ["COBERT"]


# ----------------------------------------------------------------------------- services
def test_services_create_update_and_uniqueness(client, admin_headers):
    carrier = make_carrier(client, admin_headers, "OCA")
    cid = carrier["id"]
    express = ok(
        _post(
            client,
            admin_headers,
            {
                "code": "EXP",
                "name": "Express",
                "service_type": "EXPRESS",
                "max_weight_kg": "25.5",
                "max_packages": 3,
            },
            f"/carriers/{cid}/services",
        ),
        201,
    )
    assert set(express) == {
        "id",
        "code",
        "name",
        "service_type",
        "max_weight_kg",
        "max_packages",
        "is_active",
    }
    assert express["max_weight_kg"] == "25.500" and express["max_packages"] == 3
    assert express["is_active"] is True

    assert_error(
        _post(client, admin_headers, {"code": "EXP", "name": "Otra"}, f"/carriers/{cid}/services"),
        409,
        "carrier_service_code_already_exists",
    )
    # The same code is valid in another carrier.
    other = make_carrier(client, admin_headers, "OTRO")
    assert other["service"]["code"] == "STD" and carrier["service"]["code"] == "STD"

    updated = ok(
        client.patch(
            f"{API}/carriers/{cid}/services/{express['id']}",
            json={"name": "Express 24h", "is_active": False, "max_packages": None},
            headers=admin_headers,
        )
    )
    assert updated["name"] == "Express 24h" and updated["is_active"] is False
    assert updated["max_packages"] is None
    detail = ok(client.get(f"{API}/carriers/{cid}", headers=admin_headers))
    assert {s["code"] for s in detail["services"]} == {"STD", "EXP"}  # never deleted

    assert_error(
        client.patch(
            f"{API}/carriers/{cid}/services/{express['id']}",
            json={"code": "STD"},
            headers=admin_headers,
        ),
        409,
        "carrier_service_code_already_exists",
    )


@pytest.mark.parametrize(
    "body",
    [
        {"code": "X"},
        {"name": "Sin código"},
        {"code": "X", "name": "Y", "service_type": "TELEPORT"},
        {"code": "X", "name": "Y", "max_weight_kg": "0"},
        {"code": "X", "name": "Y", "max_weight_kg": "-1"},
        {"code": "X", "name": "Y", "max_packages": 0},
        {"code": "X", "name": "Y", "max_packages": "tres"},
    ],
)
def test_service_validation(client, admin_headers, body):
    carrier = make_carrier(client, admin_headers, "OCA")
    assert_error(
        _post(client, admin_headers, body, f"/carriers/{carrier['id']}/services"),
        422,
        "validation_error",
    )


def test_service_of_other_carrier_is_404(client, admin_headers):
    a = make_carrier(client, admin_headers, "AAA")
    b = make_carrier(client, admin_headers, "BBB")
    assert_error(
        client.patch(
            f"{API}/carriers/{a['id']}/services/{b['service']['id']}",
            json={"name": "X"},
            headers=admin_headers,
        ),
        404,
    )


# ----------------------------------------------------------------------------- contacts
def test_contacts_single_primary_and_remove(client, admin_headers):
    carrier = make_carrier(client, admin_headers, "OCA")
    cid = carrier["id"]
    first = ok(
        _post(
            client,
            admin_headers,
            {"name": "Ana", "role": "Comercial", "email": "ana@oca.test", "is_primary": True},
            f"/carriers/{cid}/contacts",
        ),
        201,
    )
    assert set(first) == {"id", "name", "role", "email", "phone", "is_primary"}
    assert first["is_primary"] is True
    second = ok(
        _post(
            client, admin_headers, {"name": "Beto", "is_primary": True}, f"/carriers/{cid}/contacts"
        ),
        201,
    )
    contacts = {
        c["name"]: c
        for c in ok(client.get(f"{API}/carriers/{cid}", headers=admin_headers))["contacts"]
    }
    assert contacts["Beto"]["is_primary"] is True
    assert contacts["Ana"]["is_primary"] is False  # only one primary contact
    assert sum(c["is_primary"] for c in contacts.values()) == 1

    updated = ok(
        client.patch(
            f"{API}/carriers/{cid}/contacts/{first['id']}",
            json={"is_primary": True, "phone": "555"},
            headers=admin_headers,
        )
    )
    assert updated["is_primary"] is True and updated["phone"] == "555"

    removed = ok(
        client.post(f"{API}/carriers/{cid}/contacts/{second['id']}/remove", headers=admin_headers)
    )
    assert [c["name"] for c in removed["contacts"]] == ["Ana"]
    assert_error(
        _post(client, admin_headers, {"name": ""}, f"/carriers/{cid}/contacts"),
        422,
        "validation_error",
    )
    assert_error(
        _post(client, admin_headers, {"name": "X", "email": "mal"}, f"/carriers/{cid}/contacts"),
        422,
        "validation_error",
    )


def test_contact_of_other_carrier_is_404(client, admin_headers):
    a = make_carrier(client, admin_headers, "AAA")
    b = make_carrier(client, admin_headers, "BBB")
    contact = ok(
        _post(client, admin_headers, {"name": "Ana"}, f"/carriers/{a['id']}/contacts"), 201
    )
    assert_error(
        client.patch(
            f"{API}/carriers/{b['id']}/contacts/{contact['id']}",
            json={"name": "X"},
            headers=admin_headers,
        ),
        404,
    )


# ----------------------------------------------------------------------------- coverage
def test_put_coverage_replaces_the_whole_list(client, admin_headers):
    carrier = make_carrier(client, admin_headers, "OCA", coverage=False)
    cid, service_id = carrier["id"], carrier["service"]["id"]
    first = ok(
        client.put(
            f"{API}/carriers/{cid}/coverage",
            json={
                "coverage": [
                    {"country_code": "AR", "province": "Santa Fe"},
                    {
                        "country_code": "AR",
                        "province": "Córdoba",
                        "postal_code_from": "5000",
                        "postal_code_to": "5200",
                        "service_id": service_id,
                    },
                ]
            },
            headers=admin_headers,
        )
    )
    assert set(first) == CARRIER_KEYS  # returns the full carrier
    assert len(first["coverage"]) == 2
    row = next(c for c in first["coverage"] if c["province"] == "Córdoba")
    assert set(row) == {
        "id",
        "country_code",
        "province",
        "postal_code_from",
        "postal_code_to",
        "service_id",
    }
    assert row["postal_code_from"] == "5000" and row["service_id"] == service_id

    second = ok(
        client.put(
            f"{API}/carriers/{cid}/coverage",
            json={"coverage": [{"province": "Mendoza"}]},
            headers=admin_headers,
        )
    )
    assert [(c["country_code"], c["province"]) for c in second["coverage"]] == [("AR", "Mendoza")]

    cleared = ok(
        client.put(f"{API}/carriers/{cid}/coverage", json={"coverage": []}, headers=admin_headers)
    )
    assert cleared["coverage"] == []


@pytest.mark.parametrize(
    "row",
    [
        {"postal_code_from": "1000"},  # incomplete range
        {"postal_code_to": "1000"},
        {"postal_code_from": "2000", "postal_code_to": "1000"},  # inverted
        {"country_code": "ARG"},
        {"service_id": "no-uuid"},
        {"campo": 1},
    ],
)
def test_put_coverage_validation(client, admin_headers, row):
    carrier = make_carrier(client, admin_headers, "OCA")
    assert_error(
        client.put(
            f"{API}/carriers/{carrier['id']}/coverage",
            json={"coverage": [row]},
            headers=admin_headers,
        ),
        422,
        "validation_error",
    )
    # Nothing was replaced.
    assert (
        len(ok(client.get(f"{API}/carriers/{carrier['id']}", headers=admin_headers))["coverage"])
        == 1
    )


def test_put_coverage_requires_the_list_and_own_service(client, admin_headers):
    a = make_carrier(client, admin_headers, "AAA")
    b = make_carrier(client, admin_headers, "BBB")
    assert_error(
        client.put(f"{API}/carriers/{a['id']}/coverage", json={}, headers=admin_headers), 422
    )
    other_service = b["service"]["id"]
    response = client.put(
        f"{API}/carriers/{a['id']}/coverage",
        json={"coverage": [{"service_id": other_service}]},
        headers=admin_headers,
    )
    assert response.status_code in (404, 422), response.get_json()
    assert len(ok(client.get(f"{API}/carriers/{a['id']}", headers=admin_headers))["coverage"]) == 1


def test_covers_endpoint(client, admin_headers):
    carrier = make_carrier(client, admin_headers, "OCA", coverage=False)
    cid, std = carrier["id"], carrier["service"]["id"]
    express = ok(
        _post(
            client,
            admin_headers,
            {"code": "EXP", "name": "Express", "service_type": "EXPRESS"},
            f"/carriers/{cid}/services",
        ),
        201,
    )
    ok(
        client.put(
            f"{API}/carriers/{cid}/coverage",
            json={
                "coverage": [
                    {"province": "Santa Fe"},
                    {
                        "province": "Córdoba",
                        "postal_code_from": "5000",
                        "postal_code_to": "5200",
                        "service_id": std,
                    },
                    {"country_code": "UY"},
                ]
            },
            headers=admin_headers,
        )
    )

    def covers(**params):
        return ok(
            client.get(f"{API}/carriers/{cid}/covers", query_string=params, headers=admin_headers)
        )

    santa_fe = covers(province="santa fe")  # case-insensitive
    assert santa_fe["covered"] is True and len(santa_fe["matches"]) == 1
    assert covers(country_code="AR", province="Santa Fe", postal_code="2000")["covered"] is True
    assert covers(province="Córdoba", postal_code="5100", service_id=std)["covered"] is True
    assert (
        covers(province="Córdoba", postal_code="5100", service_id=express["id"])["covered"] is False
    )
    assert covers(province="Córdoba", postal_code="6000", service_id=std)["covered"] is False
    assert (
        covers(province="Córdoba", service_id=std)["covered"] is False
    )  # range needs a postal code
    assert covers(province="Mendoza")["covered"] is False
    assert covers(province="Mendoza")["matches"] == []
    assert covers(country_code="UY")["covered"] is True
    assert covers(country_code="CL")["covered"] is False
    assert_error(
        client.get(
            f"{API}/carriers/{cid}/covers",
            query_string={"country_code": "ARG"},
            headers=admin_headers,
        ),
        422,
    )
    assert_error(
        client.get(
            f"{API}/carriers/{cid}/covers", query_string={"foo": "1"}, headers=admin_headers
        ),
        422,
    )


def test_postal_ranges_compare_numerically(client, admin_headers):
    carrier = make_carrier(client, admin_headers, "OCA", coverage=False)
    cid = carrier["id"]
    ok(
        client.put(
            f"{API}/carriers/{cid}/coverage",
            json={"coverage": [{"postal_code_from": "900", "postal_code_to": "1100"}]},
            headers=admin_headers,
        )
    )
    for postal, expected in (("1000", True), ("950", True), ("1200", False), ("800", False)):
        response = ok(
            client.get(
                f"{API}/carriers/{cid}/covers",
                query_string={"postal_code": postal},
                headers=admin_headers,
            )
        )
        assert response["covered"] is expected, postal


# ----------------------------------------------------------------------------- enable / disable
def test_disable_and_enable_carrier(client, admin_headers):
    carrier = make_carrier(client, admin_headers, "OCA")
    disabled = ok(client.post(f"{API}/carriers/{carrier['id']}/disable", headers=admin_headers))
    assert disabled["is_active"] is False
    # Master data is never deleted: still readable.
    assert (
        ok(client.get(f"{API}/carriers/{carrier['id']}", headers=admin_headers))["is_active"]
        is False
    )
    enabled = ok(client.post(f"{API}/carriers/{carrier['id']}/enable", headers=admin_headers))
    assert enabled["is_active"] is True


@pytest.mark.parametrize("final_status", ["DISPATCHED", "IN_TRANSIT", "OUT_FOR_DELIVERY"])
def test_cannot_disable_carrier_with_active_shipments(
    client, admin_headers, auth_headers, demo_data, final_status
):
    env = ship_env(client, admin_headers, auth_headers(SUPERVISOR), demo_data)
    carrier = env["carrier"]
    shipment = ready_shipment(client, admin_headers, env["order"], carrier)
    dispatch = ok(
        create_dispatch(
            client, admin_headers, env["wh"]["warehouse"], carrier["id"], [shipment["id"]]
        ),
        201,
    )
    # READY shipments (still in an open dispatch) do not block the deactivation.
    ok(confirm_dispatch(client, admin_headers, dispatch["id"]))
    if final_status != "DISPATCHED":
        ok(
            client.post(
                f"{API}/shipments/{shipment['id']}/tracking-events",
                json={"status": "IN_TRANSIT"},
                headers=admin_headers,
            ),
            201,
        )
    if final_status == "OUT_FOR_DELIVERY":
        ok(
            client.post(
                f"{API}/shipments/{shipment['id']}/tracking-events",
                json={"status": "OUT_FOR_DELIVERY"},
                headers=admin_headers,
            ),
            201,
        )
    error = assert_error(
        client.post(f"{API}/carriers/{carrier['id']}/disable", headers=admin_headers),
        409,
        "carrier_has_active_shipments",
    )
    assert error["details"]
    assert (
        ok(client.get(f"{API}/carriers/{carrier['id']}", headers=admin_headers))["is_active"]
        is True
    )


def test_can_disable_carrier_after_its_shipments_are_returned_or_open(
    client, admin_headers, auth_headers, demo_data
):
    env = ship_env(client, admin_headers, auth_headers(SUPERVISOR), demo_data)
    carrier = env["carrier"]
    ready_shipment(client, admin_headers, env["order"], carrier)  # READY only
    assert (
        ok(client.post(f"{API}/carriers/{carrier['id']}/disable", headers=admin_headers))[
            "is_active"
        ]
        is False
    )


def test_inactive_carrier_cannot_be_used_for_new_shipments(
    client, admin_headers, auth_headers, demo_data
):
    env = ship_env(client, admin_headers, auth_headers(SUPERVISOR), demo_data)
    carrier = env["carrier"]
    ok(client.post(f"{API}/carriers/{carrier['id']}/disable", headers=admin_headers))
    from tests.shipments_helpers import create_shipment

    assert_error(
        create_shipment(client, admin_headers, env["order"]["id"], carrier), 409, "carrier_inactive"
    )


# ----------------------------------------------------------------------------- permissions
def test_carriers_read_roles_cannot_manage(client, auth_headers, make_user):
    _, dispatcher = make_user("despachante@trace.local", role="DISPATCH_OPERATOR")
    _, logistics = make_user("logistica@trace.local", role="LOGISTICS_ADMIN")
    assert (
        _post(client, logistics, {"code": "LOGI", "name": "Creado por LOGISTICS_ADMIN"}).status_code
        == 201
    )
    # WAREHOUSE_OPERATOR has no carriers permission at all.
    assert_error(client.get(f"{API}/carriers", headers=auth_headers(OPERATOR)), 403)
    for headers in (auth_headers(SUPERVISOR), dispatcher, auth_headers(AUDITOR)):
        assert client.get(f"{API}/carriers", headers=headers).status_code == 200
        error = assert_error(
            _post(client, headers, {"code": "NUEVO", "name": "X"}), 403, "forbidden"
        )
        assert error["details"].get("required_permissions") == ["carriers.manage"]


def test_customer_user_cannot_use_carriers(client, admin_headers, auth_headers):
    carrier = make_carrier(client, admin_headers, "OCA")
    headers = auth_headers(ANDINA_USER)
    assert_error(client.get(f"{API}/carriers", headers=headers), 403)
    assert_error(client.get(f"{API}/carriers/{carrier['id']}", headers=headers), 403)
    assert_error(client.get(f"{API}/carriers/{carrier['id']}/covers", headers=headers), 403)
    assert_error(_post(client, headers, {"code": "NUEVO", "name": "X"}), 403)


def test_carriers_require_authentication(client):
    assert_error(client.get(f"{API}/carriers"), 401)
    assert_error(client.post(f"{API}/carriers", json={"code": "OCA", "name": "X"}), 401)


def test_manage_actions_are_forbidden_to_read_only_roles(client, admin_headers, auth_headers):
    carrier = make_carrier(client, admin_headers, "OCA")
    cid = carrier["id"]
    headers = auth_headers(SUPERVISOR)
    attempts = [
        client.patch(f"{API}/carriers/{cid}", json={"name": "X"}, headers=headers),
        client.post(f"{API}/carriers/{cid}/disable", headers=headers),
        client.post(f"{API}/carriers/{cid}/enable", headers=headers),
        _post(client, headers, {"code": "S2", "name": "S"}, f"/carriers/{cid}/services"),
        _post(client, headers, {"name": "C"}, f"/carriers/{cid}/contacts"),
        client.put(f"{API}/carriers/{cid}/coverage", json={"coverage": []}, headers=headers),
    ]
    for response in attempts:
        assert_error(response, 403, "forbidden")
    assert ok(client.get(f"{API}/carriers/{cid}", headers=admin_headers))["name"] == carrier["name"]
