"""Etapa 3 — categories: general vs per-customer scope, hierarchy, cycles, duplicates."""

from __future__ import annotations

import pytest
import sqlalchemy as sa
from sqlalchemy.exc import IntegrityError

from app.extensions import db
from tests.catalog_helpers import API, create_category, ok
from tests.helpers import ANDINA_USER, SUPERVISOR, assert_error, mongo_events

pytestmark = pytest.mark.usefixtures("demo_data")


def _patch(client, headers, category_id, **body):
    body = {k: (str(v) if v is not None else None) for k, v in body.items()}
    return client.patch(f"{API}/categories/{category_id}", json=body, headers=headers)


def test_general_and_customer_categories_visibility(client, admin_headers, auth_headers, demo_data):
    general = create_category(client, admin_headers, "Electrónica")
    andina_cat = create_category(
        client,
        admin_headers,
        "Línea Andina",
        customer_id=demo_data["andina"],
        parent_id=general["id"],
    )
    plata_cat = create_category(
        client, admin_headers, "Línea Plata", customer_id=demo_data["plata"]
    )
    assert general["customer_id"] is None and general["depth"] == 0
    assert andina_cat["path"] == "Electrónica / Línea Andina" and andina_cat["depth"] == 1
    assert andina_cat["customer_name"] == "Distribuidora Andina S.A."
    assert andina_cat["parent_name"] == "Electrónica"

    andina = auth_headers(ANDINA_USER)
    seen = {c["id"] for c in ok(client.get(f"{API}/categories", headers=andina))["items"]}
    assert seen == {general["id"], andina_cat["id"]}
    assert_error(client.get(f"{API}/categories/{plata_cat['id']}", headers=andina), 404)
    assert (
        ok(client.get(f"{API}/categories/{general['id']}", headers=andina))["children_count"] == 1
    )
    assert_error(
        client.get(f"{API}/categories?customer_id={demo_data['plata']}", headers=andina),
        403,
        "customer_scope_violation",
    )
    tree = ok(client.get(f"{API}/categories/tree", headers=andina))
    assert [n["name"] for n in tree] == ["Electrónica"]
    assert [n["name"] for n in tree[0]["children"]] == ["Línea Andina"]

    admin_list = ok(
        client.get(
            f"{API}/categories?customer_id={demo_data['plata']}&scope=customer",
            headers=admin_headers,
        )
    )
    assert [c["id"] for c in admin_list["items"]] == [plata_cat["id"]]
    generals = ok(client.get(f"{API}/categories?scope=general", headers=admin_headers))
    assert [c["id"] for c in generals["items"]] == [general["id"]]
    assert ok(client.get(f"{API}/categories?q=plata", headers=admin_headers))["total"] == 1


def test_category_permissions(client, admin_headers, auth_headers, make_user, demo_data):
    # Customer users are read-only.
    assert_error(
        client.post(f"{API}/categories", json={"name": "X"}, headers=auth_headers(ANDINA_USER)),
        403,
    )
    # A user with categories.manage scoped to Andina manages Andina categories only.
    _, scoped = make_user(
        "cat.andina@trace.local",
        ["products.read", "categories.manage"],
        role_scope=demo_data["andina"],
    )
    own = create_category(client, scoped, "Propia", customer_id=demo_data["andina"])
    assert own["customer_id"] == str(demo_data["andina"])
    assert_error(
        client.post(f"{API}/categories", json={"name": "General"}, headers=scoped),
        403,
        "general_category_requires_global_scope",
    )
    assert_error(
        client.post(
            f"{API}/categories",
            json={"name": "X", "customer_id": str(demo_data["plata"])},
            headers=scoped,
        ),
        403,
        "customer_scope_violation",
    )
    general = create_category(client, admin_headers, "General")
    assert_error(
        _patch(client, scoped, general["id"], name="Otro"),
        403,
        "general_category_requires_global_scope",
    )
    # The SUPERVISOR (global categories.manage) can manage general categories.
    ok(_patch(client, auth_headers(SUPERVISOR), general["id"], name="General 2"))


def test_duplicate_names_and_cycles(client, admin_headers, demo_data):
    root = create_category(client, admin_headers, "Hogar")
    child = create_category(client, admin_headers, "Cocina", parent_id=root["id"])
    grandchild = create_category(client, admin_headers, "Vajilla", parent_id=child["id"])

    # Same name among siblings (case-insensitive) -> 409; elsewhere is fine.
    assert_error(
        client.post(
            f"{API}/categories",
            json={"name": "cocina", "parent_id": root["id"]},
            headers=admin_headers,
        ),
        409,
        "category_name_already_exists",
    )
    assert_error(
        client.post(f"{API}/categories", json={"name": "HOGAR"}, headers=admin_headers),
        409,
        "category_name_already_exists",
    )
    create_category(client, admin_headers, "Cocina")  # root level: different parent
    create_category(client, admin_headers, "Hogar", customer_id=demo_data["andina"])  # other scope
    assert_error(_patch(client, admin_headers, grandchild["id"], name="  "), 422)

    # Cycles: itself, a descendant.
    assert_error(
        _patch(client, admin_headers, root["id"], parent_id=root["id"]), 409, "category_cycle"
    )
    assert_error(
        _patch(client, admin_headers, root["id"], parent_id=grandchild["id"]), 409, "category_cycle"
    )
    # Moving a subtree keeps paths consistent.
    other = create_category(client, admin_headers, "Bazar")
    moved = ok(_patch(client, admin_headers, child["id"], parent_id=other["id"]))
    assert moved["path"] == "Bazar / Cocina"
    assert (
        ok(client.get(f"{API}/categories/{grandchild['id']}", headers=admin_headers))["path"]
        == "Bazar / Cocina / Vajilla"
    )
    assert mongo_events("category.updated")


def test_scope_mismatch_and_depth(client, admin_headers, demo_data):
    andina_root = create_category(client, admin_headers, "Andina", customer_id=demo_data["andina"])
    assert_error(
        client.post(
            f"{API}/categories",
            json={
                "name": "X",
                "customer_id": str(demo_data["plata"]),
                "parent_id": andina_root["id"],
            },
            headers=admin_headers,
        ),
        422,
        "category_scope_mismatch",
    )
    assert_error(
        client.post(
            f"{API}/categories",
            json={"name": "General", "parent_id": andina_root["id"]},
            headers=admin_headers,
        ),
        422,
        "category_scope_mismatch",
    )
    parent = None
    for level in range(6):
        parent = create_category(
            client, admin_headers, f"N{level}", parent_id=parent["id"] if parent else None
        )
    assert parent["depth"] == 5
    assert_error(
        client.post(
            f"{API}/categories",
            json={"name": "N6", "parent_id": parent["id"]},
            headers=admin_headers,
        ),
        422,
        "category_too_deep",
    )
    # Moving a 2-level subtree under level 5 would exceed the limit too.
    top = create_category(client, admin_headers, "Top")
    create_category(client, admin_headers, "Sub", parent_id=top["id"])
    assert_error(
        _patch(client, admin_headers, top["id"], parent_id=parent["id"]), 422, "category_too_deep"
    )


def test_disable_enable_rules(client, admin_headers):
    root = create_category(client, admin_headers, "Raíz")
    child = create_category(client, admin_headers, "Hija", parent_id=root["id"])
    assert_error(
        client.post(f"{API}/categories/{root['id']}/disable", headers=admin_headers),
        409,
        "category_has_active_children",
    )
    ok(client.post(f"{API}/categories/{child['id']}/disable", headers=admin_headers))
    disabled = ok(client.post(f"{API}/categories/{root['id']}/disable", headers=admin_headers))
    assert disabled["is_active"] is False
    assert_error(
        client.post(f"{API}/categories/{child['id']}/enable", headers=admin_headers),
        409,
        "parent_category_inactive",
    )
    assert_error(
        client.post(
            f"{API}/categories",
            json={"name": "Nueva", "parent_id": root["id"]},
            headers=admin_headers,
        ),
        409,
        "parent_category_inactive",
    )
    inactive = ok(client.get(f"{API}/categories?is_active=false", headers=admin_headers))
    assert inactive["total"] == 2
    assert client.delete(f"{API}/categories/{root['id']}", headers=admin_headers).status_code == 405


def test_database_trigger_rejects_cycles_and_scope(app, client, admin_headers, demo_data):
    """The rules hold even if the service is bypassed."""
    a = create_category(client, admin_headers, "A")
    b = create_category(client, admin_headers, "B", parent_id=a["id"])
    andina = create_category(client, admin_headers, "Andina", customer_id=demo_data["andina"])
    with app.app_context():
        for sql, params, constraint in (
            (
                "UPDATE product_categories SET parent_id = :p WHERE id = :id",
                {"p": b["id"], "id": a["id"]},
                "trg_product_categories_cycle",
            ),
            (
                "UPDATE product_categories SET customer_id = :c WHERE id = :id",
                {"c": str(demo_data["plata"]), "id": andina["id"]},
                "trg_product_categories_scope_immutable",
            ),
            (
                "INSERT INTO product_categories (id, name, parent_id) "
                "VALUES (gen_random_uuid(), 'G', :p)",
                {"p": andina["id"]},
                "trg_product_categories_scope",
            ),
        ):
            with pytest.raises(IntegrityError) as info:
                db.session.execute(sa.text(sql), params)
            assert info.value.orig.diag.constraint_name == constraint
            db.session.rollback()
        db.session.remove()
