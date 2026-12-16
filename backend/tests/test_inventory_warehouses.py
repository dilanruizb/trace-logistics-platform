"""Etapa 4 — warehouses and locations (master data for internal users only)."""

from __future__ import annotations

import pytest

from tests.helpers import ANDINA_USER, AUDITOR, PLATA_USER, assert_error, mongo_events
from tests.inventory_helpers import (
    API,
    create_location,
    create_product,
    create_warehouse,
    ok,
    setup_warehouse,
    stocked,
)

pytestmark = pytest.mark.usefixtures("demo_data", "inventory_consistent")


# --------------------------------------------------------------------------- warehouses
def test_warehouse_crud(client, admin_headers):
    created = create_warehouse(
        client,
        admin_headers,
        "dep-sur",
        address="Calle 1",
        city="Rosario",
        settings={"notes": "Muelle 2"},
    )
    assert created["code"] == "DEP-SUR"  # upper-cased
    assert created["country_code"] == "AR" and created["is_active"] is True
    assert created["settings"] == {"default_receiving_location_id": None, "notes": "Muelle 2"}
    assert created["locations_count"] == 0
    assert created["created_by"]["full_name"] == "Admin TRACE"
    assert mongo_events("warehouse.created")[0]["payload"]["code"] == "DEP-SUR"

    url = f"{API}/warehouses/{created['id']}"
    assert ok(client.get(url, headers=admin_headers))["name"] == "Depósito dep-sur"
    updated = ok(client.patch(url, json={"name": "Sur", "city": "Funes"}, headers=admin_headers))
    assert updated["name"] == "Sur" and updated["city"] == "Funes"
    # The code never changes (unknown field for the update schema).
    assert_error(client.patch(url, json={"code": "OTRO"}, headers=admin_headers), 422)

    page = ok(client.get(f"{API}/warehouses", query_string={"q": "sur"}, headers=admin_headers))
    assert [w["code"] for w in page["items"]] == ["DEP-SUR"]
    missing = "00000000-0000-0000-0000-000000000001"
    assert_error(client.get(f"{API}/warehouses/{missing}", headers=admin_headers), 404, "not_found")


@pytest.mark.parametrize(
    "body",
    [
        {"code": "A", "name": "x"},  # too short
        {"code": "CON ESPACIO", "name": "x"},
        {"code": "-AB", "name": "x"},
        {"code": "OK1"},  # name required
        {"code": "OK1", "name": "x", "settings": {"allow_negative": True}},
        {"code": "OK1", "name": "x", "country_code": "ARG"},
        {"code": "OK1", "name": "x", "unknown": 1},
    ],
)
def test_warehouse_validation(client, admin_headers, body):
    assert_error(client.post(f"{API}/warehouses", json=body, headers=admin_headers), 422)


def test_warehouse_code_unique_case_insensitive(client, admin_headers):
    create_warehouse(client, admin_headers, "DEP1")
    assert_error(
        client.post(f"{API}/warehouses", json={"code": "dep1", "name": "x"}, headers=admin_headers),
        409,
        "warehouse_code_already_exists",
    )


def test_default_receiving_location_must_be_storable(client, admin_headers):
    wh = setup_warehouse(client, admin_headers)
    url = f"{API}/warehouses/{wh['warehouse']}"
    error = assert_error(
        client.patch(
            url,
            json={"settings": {"default_receiving_location_id": wh["zone"]}},
            headers=admin_headers,
        ),
        422,
        "location_not_storable",
    )
    assert "settings" in error["details"]["errors"]["json"]
    updated = ok(
        client.patch(
            url,
            json={"settings": {"default_receiving_location_id": wh["receiving"]}},
            headers=admin_headers,
        )
    )
    assert updated["settings"]["default_receiving_location_id"] == wh["receiving"]


def test_disable_warehouse_with_stock_conflicts(client, admin_headers, demo_data):
    wh = setup_warehouse(client, admin_headers)
    empty = create_warehouse(client, admin_headers, "VACIO")
    disabled = ok(client.post(f"{API}/warehouses/{empty['id']}/disable", headers=admin_headers))
    assert disabled["is_active"] is False
    assert ok(client.post(f"{API}/warehouses/{empty['id']}/enable", headers=admin_headers))[
        "is_active"
    ]

    product = create_product(client, admin_headers, demo_data["andina"])
    stocked(
        client, admin_headers, demo_data["andina"], wh["warehouse"], wh["P01"], product["id"], 3
    )
    assert_error(
        client.post(f"{API}/warehouses/{wh['warehouse']}/disable", headers=admin_headers),
        409,
        "warehouse_has_stock",
    )


# --------------------------------------------------------------------------- locations
def test_location_hierarchy_and_tree(client, admin_headers):
    wh = setup_warehouse(client, admin_headers)
    position = ok(client.get(f"{API}/locations/{wh['P01']}", headers=admin_headers))
    assert position["full_code"] == "DEP1/A/01/E1/N1/P01"
    assert position["warehouse_code"] == "DEP1"
    assert position["is_storable"] is True and position["children_count"] == 0
    level = ok(client.get(f"{API}/locations/{wh['level']}", headers=admin_headers))
    assert level["is_storable"] is False and level["children_count"] == 3
    special = ok(client.get(f"{API}/locations/{wh['receiving']}", headers=admin_headers))
    assert special["special_purpose"] == "RECEIVING" and special["is_storable"] is True

    tree = ok(
        client.get(f"{API}/warehouses/{wh['warehouse']}/locations/tree", headers=admin_headers)
    )
    assert sorted(node["code"] for node in tree) == ["A", "INSPECCION", "RECEPCION"]
    zone = next(node for node in tree if node["code"] == "A")
    leaf = zone["children"][0]["children"][0]["children"][0]["children"]
    assert [p["code"] for p in leaf] == ["P01", "P02", "P03"]

    storable = ok(
        client.get(
            f"{API}/locations",
            query_string={"warehouse_id": wh["warehouse"], "storable_only": "true"},
            headers=admin_headers,
        )
    )
    assert storable["total"] == 5
    assert (
        ok(client.get(f"{API}/warehouses/{wh['warehouse']}", headers=admin_headers))[
            "locations_count"
        ]
        == 9
    )


@pytest.mark.parametrize(
    ("parent_key", "location_type"),
    [
        ("aisle", "AISLE"),  # same level
        ("aisle", "ZONE"),  # higher level under a lower one
        ("level", "SHELF"),
        ("P01", "POSITION"),  # positions have no children
        ("receiving", "POSITION"),  # specials have no children
        ("aisle", "SPECIAL"),  # SPECIAL hangs from the warehouse or a ZONE
    ],
)
def test_invalid_hierarchy(client, admin_headers, parent_key, location_type):
    wh = setup_warehouse(client, admin_headers)
    body = {
        "warehouse_id": wh["warehouse"],
        "parent_id": wh[parent_key],
        "location_type": location_type,
        "code": "X1",
    }
    if location_type == "SPECIAL":
        body["special_purpose"] = "DAMAGED"
    assert_error(
        client.post(f"{API}/locations", json=body, headers=admin_headers),
        422,
        "invalid_location_hierarchy",
    )


def test_special_under_zone_is_valid_and_rack_under_aisle(client, admin_headers):
    wh = setup_warehouse(client, admin_headers)
    special = create_location(
        client,
        admin_headers,
        wh["warehouse"],
        "DEV",
        "SPECIAL",
        wh["zone"],
        special_purpose="RETURNS",
    )
    assert special["full_code"] == "DEP1/A/DEV"
    rack = create_location(client, admin_headers, wh["warehouse"], "R1", "RACK", wh["aisle"])
    assert rack["full_code"] == "DEP1/A/01/R1"


def test_parent_of_another_warehouse(client, admin_headers):
    one = setup_warehouse(client, admin_headers, "DEP1")
    other = create_warehouse(client, admin_headers, "DEP2")
    body = {
        "warehouse_id": other["id"],
        "parent_id": one["zone"],
        "location_type": "AISLE",
        "code": "01",
    }
    assert_error(
        client.post(f"{API}/locations", json=body, headers=admin_headers),
        422,
        "location_parent_mismatch",
    )


def test_duplicate_sibling_code(client, admin_headers):
    wh = setup_warehouse(client, admin_headers)
    body = {
        "warehouse_id": wh["warehouse"],
        "parent_id": wh["level"],
        "location_type": "POSITION",
        "code": "p01",  # upper-cased -> P01 already exists under N1
    }
    assert_error(
        client.post(f"{API}/locations", json=body, headers=admin_headers),
        409,
        "location_code_already_exists",
    )
    root = {"warehouse_id": wh["warehouse"], "location_type": "ZONE", "code": "A"}
    assert_error(
        client.post(f"{API}/locations", json=root, headers=admin_headers),
        409,
        "location_code_already_exists",
    )
    # The same code under another parent is fine.
    other_level = create_location(
        client, admin_headers, wh["warehouse"], "N2", "LEVEL", wh["shelf"]
    )
    create_location(client, admin_headers, wh["warehouse"], "P01", "POSITION", other_level["id"])


def test_special_purpose_rules(client, admin_headers):
    wh = create_warehouse(client, admin_headers)
    base = {"warehouse_id": wh["id"], "code": "S1"}
    error = assert_error(
        client.post(
            f"{API}/locations", json={**base, "location_type": "SPECIAL"}, headers=admin_headers
        ),
        422,
    )
    assert "special_purpose" in error["details"]["errors"]["json"]
    assert_error(
        client.post(
            f"{API}/locations",
            json={**base, "location_type": "ZONE", "special_purpose": "RECEIVING"},
            headers=admin_headers,
        ),
        422,
    )
    assert_error(
        client.post(
            f"{API}/locations",
            json={**base, "location_type": "SPECIAL", "special_purpose": "PARKING"},
            headers=admin_headers,
        ),
        422,
    )


def test_location_update_and_immutable_structure(client, admin_headers, demo_data):
    wh = setup_warehouse(client, admin_headers)
    url = f"{API}/locations/{wh['P01']}"
    updated = ok(
        client.patch(
            url,
            json={
                "name": "Posición 1",
                "max_units": "50",
                "inbound_blocked": True,
                "customer_id": str(demo_data["andina"]),
            },
            headers=admin_headers,
        )
    )
    assert updated["name"] == "Posición 1" and updated["max_units"] == "50.000"
    assert updated["inbound_blocked"] is True and updated["outbound_blocked"] is False
    assert "is_blocked" not in updated
    assert updated["customer_name"] == "Distribuidora Andina S.A."
    for field, value in (("code", "P09"), ("parent_id", wh["zone"]), ("location_type", "ZONE")):
        assert_error(client.patch(url, json={field: value}, headers=admin_headers), 422)


def test_disable_location_rules(client, admin_headers, demo_data):
    wh = setup_warehouse(client, admin_headers)
    product = create_product(client, admin_headers, demo_data["andina"])
    stocked(
        client, admin_headers, demo_data["andina"], wh["warehouse"], wh["P01"], product["id"], 2
    )

    assert_error(
        client.post(f"{API}/locations/{wh['P01']}/disable", headers=admin_headers),
        409,
        "location_has_stock",
    )
    assert_error(
        client.post(f"{API}/locations/{wh['level']}/disable", headers=admin_headers),
        409,
        "location_has_active_children",
    )
    # Empty leaf: disable; then its parent cannot be disabled while P01 stays active.
    p02 = ok(client.post(f"{API}/locations/{wh['P02']}/disable", headers=admin_headers))
    assert p02["is_active"] is False

    # A child cannot be reactivated under an inactive parent.
    leaf_parent = create_location(
        client, admin_headers, wh["warehouse"], "N9", "LEVEL", wh["shelf"]
    )
    leaf = create_location(
        client, admin_headers, wh["warehouse"], "P1", "POSITION", leaf_parent["id"]
    )
    ok(client.post(f"{API}/locations/{leaf['id']}/disable", headers=admin_headers))
    ok(client.post(f"{API}/locations/{leaf_parent['id']}/disable", headers=admin_headers))
    assert_error(
        client.post(f"{API}/locations/{leaf['id']}/enable", headers=admin_headers),
        409,
        "location_inactive",
    )
    # No children under an inactive parent either.
    body = {
        "warehouse_id": wh["warehouse"],
        "parent_id": leaf_parent["id"],
        "location_type": "POSITION",
        "code": "P2",
    }
    assert_error(
        client.post(f"{API}/locations", json=body, headers=admin_headers), 409, "location_inactive"
    )


# --------------------------------------------------------------------------- access
@pytest.mark.parametrize("email", [ANDINA_USER, PLATA_USER])
def test_customer_users_cannot_see_or_manage_warehouses(client, admin_headers, auth_headers, email):
    wh = setup_warehouse(client, admin_headers)
    headers = auth_headers(email)
    for path in (
        "/warehouses",
        f"/warehouses/{wh['warehouse']}",
        f"/warehouses/{wh['warehouse']}/locations/tree",
        "/locations",
        f"/locations/{wh['P01']}",
    ):
        assert_error(client.get(f"{API}{path}", headers=headers), 403, "forbidden")
    assert_error(
        client.post(f"{API}/warehouses", json={"code": "X1", "name": "X"}, headers=headers),
        403,
        "forbidden",
    )
    assert_error(
        client.post(f"{API}/locations/{wh['P01']}/disable", headers=headers), 403, "forbidden"
    )


def test_customer_user_with_warehouse_permissions_is_still_rejected(
    client, admin_headers, make_user, demo_data
):
    """Even holding warehouses.read/manage (clipped to its customer), a customer user gets 403."""
    wh = setup_warehouse(client, admin_headers)
    _, headers = make_user(
        "deposito.externo@andina.test",
        ["warehouses.read", "warehouses.manage"],
        customer_id=demo_data["andina"],
        role_scope=demo_data["andina"],
    )
    for path in (
        "/warehouses",
        f"/warehouses/{wh['warehouse']}",
        f"/warehouses/{wh['warehouse']}/locations/tree",
        "/locations",
        f"/locations/{wh['P01']}",
    ):
        assert_error(client.get(f"{API}{path}", headers=headers), 403, "internal_user_required")
    for method, path, body in (
        ("post", "/warehouses", {"code": "X1", "name": "X"}),
        ("patch", f"/warehouses/{wh['warehouse']}", {"name": "Otro"}),
        ("post", f"/warehouses/{wh['warehouse']}/disable", None),
        (
            "post",
            "/locations",
            {"warehouse_id": wh["warehouse"], "code": "Z9", "location_type": "ZONE"},
        ),
        ("patch", f"/locations/{wh['P01']}", {"inbound_blocked": True}),
        ("patch", f"/locations/{wh['P01']}", {"outbound_blocked": True}),
        ("post", f"/locations/{wh['P01']}/disable", None),
    ):
        response = getattr(client, method)(f"{API}{path}", json=body, headers=headers)
        assert_error(response, 403, "internal_user_required")
    location = ok(client.get(f"{API}/locations/{wh['P01']}", headers=admin_headers))
    assert location["inbound_blocked"] is False and location["outbound_blocked"] is False
    assert location["is_active"] is True


def test_auditor_reads_but_cannot_manage(client, admin_headers, auth_headers):
    wh = setup_warehouse(client, admin_headers)
    headers = auth_headers(AUDITOR)
    assert ok(client.get(f"{API}/warehouses", headers=headers))["total"] == 1
    assert ok(client.get(f"{API}/locations/{wh['P01']}", headers=headers))["code"] == "P01"
    assert_error(
        client.post(f"{API}/warehouses", json={"code": "X1", "name": "X"}, headers=headers),
        403,
        "forbidden",
    )
    assert_error(
        client.patch(f"{API}/locations/{wh['P01']}", json={"name": "x"}, headers=headers),
        403,
        "forbidden",
    )
