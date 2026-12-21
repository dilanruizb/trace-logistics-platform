"""Etapa 9: ``/api/v1/traceability`` -- timelines (order / receipt / shipment), trajectories
(product / lot / serial), search, customer view (no actors, locations or internal notes) and
isolation between customers.

Read-only over the dataset built once through the API (``world`` fixture).
"""

from __future__ import annotations

import re
import urllib.parse
import uuid

import pytest

from tests.helpers import assert_error

API = "/api/v1"
LOCATION_PATTERN = re.compile(r"/(?:A|DESPACHO|DEVOL|RECEPCION|INSPECCION)\b|P0[123]\b")
INTERNAL_DATA_KEYS = {
    "from_location",
    "to_location",
    "location",
    "location_id",
    "notes",
    "driver",
    "vehicle",
    "actor",
    "actor_id",
    "user_id",
    "created_by",
}


def _get(world, path: str, who: str = "admin", **query):
    headers = world["headers"].get(who, {}) if who else {}
    return world["client"].get(f"{API}{path}", headers=headers, query_string=query or None)


def _ok(world, path: str, who: str = "admin", **query):
    response = _get(world, path, who, **query)
    assert response.status_code == 200, (path, query, response.get_json())
    return response.get_json()


def _timeline(world, kind: str, key: str, who: str = "admin", **query):
    return _ok(world, f"/traceability/timeline/{kind}/{world[key]}", who, **query)


def _titles(page):
    return [e["title"] for e in page["items"]]


def _index(page, text: str, start: int = 0) -> int:
    """Position of the first event at or after ``start`` whose title contains ``text``."""
    for position, title in enumerate(_titles(page)):
        if position >= start and text in title:
            return position
    raise AssertionError(f"{text!r} not found after {start} in {_titles(page)}")


def _assert_sorted(page):
    moments = [e["occurred_at"] for e in page["items"]]
    assert moments == sorted(moments), "la línea de tiempo no está en orden cronológico"
    ids = [e["id"] for e in page["items"]]
    assert len(ids) == len(set(ids)), "eventos duplicados"


# ------------------------------------------------------------------------------- timelines
def test_order_timeline_is_complete_and_ordered(world):
    page = _timeline(world, "order", "order")
    assert set(page) == {"items", "page", "page_size", "total", "pages"}
    assert page["total"] == len(page["items"]) >= 25
    _assert_sorted(page)
    assert {e["kind"] for e in page["items"]} >= {
        "REQUEST",
        "APPROVAL",
        "RESERVATION",
        "ORDER",
        "PICKING",
        "MOVEMENT",
        "SHIPMENT",
        "DISPATCH",
        "DELIVERY",
        "INCIDENT",
    }
    # origin to end, in business order
    request = _index(page, "creada")
    submitted = _index(page, "enviada a aprobación")
    approved = _index(page, "aprobada")
    order_created = _index(page, "Pedido creado")
    picking_done = _index(page, "Preparación completada")
    shipment_one = _index(page, f"Envío creado ({world['shipA_number']})")
    failed = _index(page, "Intento de entrega fallido", shipment_one)
    rescheduled = _index(page, "Entrega reprogramada", failed)
    delivered = _index(page, "Entrega realizada", rescheduled)
    returned = _index(page, f"Envío devuelto ({world['shipB_number']})")
    incident = _index(page, "Incidencia INC-000001 registrada")
    assert (
        request
        < submitted
        < approved
        <= order_created
        < picking_done
        < shipment_one
        < failed
        < rescheduled
        < delivered
        < returned
        < incident
    )
    first, last = page["items"][0], page["items"][-1]
    assert first["kind"] == "REQUEST" and last["kind"] == "INCIDENT"
    assert world["order_number"] in " ".join(_titles(page)) or any(
        e["ref"] and e["ref"]["number"] == world["order_number"] for e in page["items"]
    )


def test_timeline_event_shape(world):
    page = _timeline(world, "order", "order")
    for event in page["items"]:
        assert set(event) == {
            "id",
            "occurred_at",
            "kind",
            "title",
            "description",
            "ref",
            "quantity",
            "warehouse_code",
            "actor",
            "data",
        }
        assert event["title"] and isinstance(event["data"], dict)
        assert event["ref"] is None or set(event["ref"]) == {"type", "id", "number"}
        assert event["actor"] is None or set(event["actor"]) == {"id", "full_name"}
    movements = [e for e in page["items"] if e["kind"] == "MOVEMENT"]
    assert movements and all(
        e["quantity"] and e["warehouse_code"] == world["warehouse_code"] for e in movements
    )
    assert {e["quantity"] for e in movements} >= {"6.000", "4.000"}
    assert {e["ref"]["number"] for e in movements if e["ref"]} >= {"MOV-000010", "MOV-000011"}
    deliveries = [e for e in page["items"] if e["title"] == "Entrega realizada"]
    assert deliveries and deliveries[0]["quantity"] == "6.000"
    internal = [e for e in page["items"] if e["actor"]]
    assert internal and {e["actor"]["full_name"] for e in internal} >= {
        "Admin TRACE",
        "Sofía Supervisora",
    }


def test_receipt_timeline_by_receipt_and_by_receipt_order(world):
    by_receipt = _timeline(world, "receipt", "r1")
    by_order = _timeline(world, "receipt", "ro1")
    assert [e["id"] for e in by_receipt["items"]] == [e["id"] for e in by_order["items"]]
    _assert_sorted(by_receipt)
    kinds = [e["kind"] for e in by_receipt["items"]]
    assert set(kinds) == {"RECEIPT", "DISCREPANCY", "MOVEMENT", "INCIDENT"}
    assert kinds[0] == "RECEIPT" and "creada" in by_receipt["items"][0]["title"]
    assert kinds.count("MOVEMENT") == 2  # 15 accepted + 2 blocked (damaged)
    titles = " ".join(_titles(by_receipt))
    assert "Discrepancia" in titles and "Recepción RCP-000001 registrada" in titles
    assert "Incidencia INC-000002 registrada" in titles
    quantities = {e["quantity"] for e in by_receipt["items"] if e["kind"] == "MOVEMENT"}
    assert quantities == {"15.000", "2.000"}
    # the other receipts of the dataset have their own, shorter, history
    lot_receipt = _timeline(world, "receipt", "r2")
    assert lot_receipt["total"] >= 2 and "Incidencia" not in " ".join(_titles(lot_receipt))
    assert world["r1"] not in {e["ref"]["id"] for e in lot_receipt["items"] if e["ref"]}


def test_shipment_timeline_and_returned_shipment(world):
    page = _timeline(world, "shipment", "shipA")
    _assert_sorted(page)
    assert {e["kind"] for e in page["items"]} >= {
        "SHIPMENT",
        "PACKAGE",
        "DISPATCH",
        "TRACKING",
        "DELIVERY",
        "MOVEMENT",
    }
    tracking = [e["title"] for e in page["items"] if e["kind"] == "TRACKING"]
    assert tracking == [
        "Seguimiento: Pendiente",
        "Seguimiento: Listo",
        "Seguimiento: Despachado",
        "Seguimiento: En tránsito",
        "Seguimiento: En reparto",
        "Seguimiento: Entrega fallida",
        "Seguimiento: En reparto",
        "Seguimiento: Entregado",
    ]
    delivery = [e["title"] for e in page["items"] if e["kind"] == "DELIVERY"]
    assert delivery == [
        "Intento de entrega fallido",
        "Entrega reprogramada",
        "Evidencia de entrega registrada",
        "Entrega realizada",
    ]
    assert "Incidencia" not in " ".join(_titles(page))  # the incident belongs to shipment B

    returned = _timeline(world, "shipment", "shipB")
    _assert_sorted(returned)
    kinds = {e["kind"] for e in returned["items"]}
    assert {"RETURN", "INCIDENT", "DELIVERY"} <= kinds
    order = [e["kind"] for e in returned["items"]]
    assert order.index("RETURN") < len(order) - 1 - order[::-1].index("INCIDENT")
    return_event = next(e for e in returned["items"] if e["kind"] == "RETURN")
    assert return_event["description"] == "Sin entregar"


@pytest.mark.parametrize(
    ("alias", "kind", "key"),
    [
        ("pedido", "order", "order"),
        ("recepcion", "receipt", "r1"),
        ("recepción", "receipt", "r1"),
        ("envio", "shipment", "shipA"),
        ("envío", "shipment", "shipA"),
        ("ORDER", "order", "order"),
    ],
)
def test_spanish_aliases_are_equivalent(world, alias, kind, key):
    quoted = urllib.parse.quote(alias)
    aliased = _ok(world, f"/traceability/timeline/{quoted}/{world[key]}")
    canonical = _timeline(world, kind, key)
    assert [e["id"] for e in aliased["items"]] == [e["id"] for e in canonical["items"]]


def test_timeline_errors(world):
    error = assert_error(
        _get(world, f"/traceability/timeline/factura/{world['order']}"),
        422,
        "invalid_timeline_kind",
    )
    assert "kind" in str(error["details"])
    assert_error(_get(world, f"/traceability/timeline/order/{uuid.uuid4()}"), 404, "not_found")
    assert_error(_get(world, f"/traceability/timeline/shipment/{world['order']}"), 404, "not_found")
    assert_error(_get(world, f"/traceability/timeline/order/{world['shipA']}"), 404, "not_found")
    assert _get(world, "/traceability/timeline/order/no-es-uuid").status_code == 404
    for query in ({"page": 0}, {"page_size": 0}, {"page_size": 501}, {"foo": 1}, {"page": "x"}):
        assert_error(
            _get(world, f"/traceability/timeline/order/{world['order']}", **query),
            422,
            "validation_error",
        )


def test_timeline_pagination_covers_every_event_once(world):
    full = _timeline(world, "order", "order")
    seen: list[str] = []
    page = 1
    while True:
        data = _timeline(world, "order", "order", page=page, page_size=7)
        assert data["total"] == full["total"] and data["page_size"] == 7
        seen.extend(e["id"] for e in data["items"])
        if page >= data["pages"]:
            break
        page += 1
    assert seen == [e["id"] for e in full["items"]]
    assert _timeline(world, "order", "order", page=data["pages"] + 1, page_size=7)["items"] == []


def test_reservation_created_event_shows_the_original_reserved_quantity(world):
    page = _timeline(world, "order", "order")
    created = next(
        e for e in page["items"] if e["title"].endswith("creada") and e["kind"] == "RESERVATION"
    )
    assert created["quantity"] == "10.000"


# ------------------------------------------------------------------------------- permissions
@pytest.mark.parametrize(
    "who", ["admin", "supervisor", "auditor", "logadmin", "operator", "aud_andina"]
)
def test_internal_roles_can_read_timelines(world, who):
    for kind, key in (("order", "order"), ("receipt", "r1"), ("shipment", "shipA")):
        assert _get(world, f"/traceability/timeline/{kind}/{world[key]}", who).status_code == 200


def test_carrier_users_have_no_traceability_access(world):
    for path in (
        f"/traceability/timeline/shipment/{world['shipA']}",
        f"/traceability/products/{world['p1']}",
        "/traceability/search?q=ENV",
    ):
        error = assert_error(_get(world, path, "carrier"), 403, "forbidden")
        assert error["details"]["required_permissions"] == ["traceability.read"]
    assert_error(_get(world, f"/traceability/timeline/order/{world['order']}", None), 401)


def test_scoped_internal_users_only_reach_their_customer(world):
    # operador@ is a WAREHOUSE_OPERATOR scoped to Andina; aud_plata is an AUDITOR scoped to Plata
    assert _get(world, f"/traceability/products/{world['p1']}", "operator").status_code == 200
    assert_error(
        _get(world, f"/traceability/products/{world['plata_product']}", "operator"),
        404,
        "not_found",
    )
    assert_error(
        _get(world, f"/traceability/timeline/order/{world['order']}", "aud_plata"), 404, "not_found"
    )
    assert (
        _get(world, f"/traceability/timeline/receipt/{world['rP']}", "aud_plata").status_code == 200
    )
    assert_error(
        _get(world, f"/traceability/timeline/receipt/{world['rP']}", "aud_andina"), 404, "not_found"
    )


@pytest.mark.parametrize(
    ("kind", "key"),
    [
        ("order", "order"),
        ("receipt", "r1"),
        ("receipt", "ro1"),
        ("shipment", "shipA"),
        ("shipment", "shipB"),
    ],
)
def test_customers_cannot_see_the_other_customers_timelines(world, kind, key):
    """A/B isolation: Andina's own records are 200 for Andina and 404 for Plata."""
    path = f"/traceability/timeline/{kind}/{world[key]}"
    assert _get(world, path, "andina").status_code == 200
    assert_error(_get(world, path, "plata"), 404, "not_found")
    # ... and the mirror: Plata's receipt
    plata_path = f"/traceability/timeline/receipt/{world['rP']}"
    assert _get(world, plata_path, "plata").status_code == 200
    assert_error(_get(world, plata_path, "andina"), 404, "not_found")


@pytest.mark.parametrize(
    ("sub", "key"), [("products", "p1"), ("lots", "lot"), ("serials", "serial")]
)
def test_customers_cannot_see_the_other_customers_trajectories(world, sub, key):
    path = f"/traceability/{sub}/{world[key]}"
    assert _get(world, path, "andina").status_code == 200
    assert_error(_get(world, path, "plata"), 404, "not_found")
    assert_error(
        _get(world, f"/traceability/products/{world['plata_product']}", "andina"), 404, "not_found"
    )
    assert (
        _get(world, f"/traceability/products/{world['plata_product']}", "plata").status_code == 200
    )


# ------------------------------------------------------------------------------- customer view
@pytest.mark.parametrize(
    ("kind", "key"),
    [("order", "order"), ("receipt", "r1"), ("shipment", "shipA"), ("shipment", "shipB")],
)
def test_customer_view_has_no_actors_locations_or_internal_data(world, kind, key):
    page = _timeline(world, kind, key, "andina")
    assert page["total"] > 3
    text = str(page)
    assert all(e["actor"] is None for e in page["items"])
    assert not LOCATION_PATTERN.search(text), LOCATION_PATTERN.search(text)
    for event in page["items"]:
        assert not INTERNAL_DATA_KEYS & set(event["data"]), event["data"]
        assert event["warehouse_code"] in (None, world["warehouse_code"])  # only the warehouse code
    for forbidden in ("Admin TRACE", "Sofía", "admin@", "SECRETA", "DISPATCH_OPERATOR"):
        assert forbidden not in text
    # internal-only branches (dispatch documents) are not part of the customer's view
    assert "DISPATCH" not in {e["kind"] for e in page["items"]} or kind != "order"
    admin_page = _timeline(world, kind, key, "admin")
    assert admin_page["total"] >= page["total"]
    assert any(e["actor"] for e in admin_page["items"])


def test_customer_view_hides_internal_incident_events(world):
    admin_events = [
        e for e in _timeline(world, "shipment", "shipB")["items"] if e["kind"] == "INCIDENT"
    ]
    client_events = [
        e
        for e in _timeline(world, "shipment", "shipB", "andina")["items"]
        if e["kind"] == "INCIDENT"
    ]
    assert len(admin_events) == 3 and len(client_events) == 2  # the internal comment is hidden
    assert {e["id"] for e in client_events} < {e["id"] for e in admin_events}
    assert all(
        e["actor"] is None
        and e["data"].keys() <= {"number", "title", "priority", "from_status", "to_status", "code"}
        for e in client_events
    )


def test_customer_view_hides_stock_locations_in_trajectories(world):
    internal = _ok(world, f"/traceability/products/{world['p1']}")
    customer = _ok(world, f"/traceability/products/{world['p1']}", "andina")
    assert internal["summary"]["stock_by_location"]
    assert {r["location_code"] for r in internal["summary"]["stock_by_location"]} >= {
        f"{world['warehouse_code']}/DEVOL"
    }
    assert "stock_by_location" not in customer["summary"]
    assert customer["summary"]["owner"]["name"] == "Distribuidora Andina S.A."
    assert not LOCATION_PATTERN.search(str(customer))
    assert all(e["actor"] is None for e in customer["items"])
    assert any(e["actor"] for e in internal["items"])
    assert customer["total"] == internal["total"]


def test_customer_search_never_leaks_internal_text(world):
    assert _ok(world, "/traceability/search", "andina", q="SECRETA")["items"] == []


# ------------------------------------------------------------------------------- trajectories
def test_product_trajectory_content_and_summary(world):
    page = _ok(world, f"/traceability/products/{world['p1']}")
    assert set(page) == {"items", "page", "page_size", "total", "pages", "summary"}
    _assert_sorted(page)
    kinds = {e["kind"] for e in page["items"]}
    assert kinds >= {
        "RECEIPT",
        "MOVEMENT",
        "ORDER",
        "RESERVATION",
        "PICKING",
        "DISPATCH",
        "DELIVERY",
    }
    summary = page["summary"]
    assert summary["subject"] == "product" and summary["sku"] == world["sku"]
    assert summary["label"] == "Producto E9 plano" and summary["status"] == "ACTIVE"
    assert summary["owner"]["name"] == "Distribuidora Andina S.A."
    by_status = {
        (r["location_code"].split("/")[-1], r["stock_status"]): r["quantity"]
        for r in summary["stock_by_location"]
    }
    assert by_status == {
        ("P01", "AVAILABLE"): "15.000",
        ("P01", "BLOCKED"): "2.000",
        ("DEVOL", "INSPECTION"): "4.000",
    }
    assert all(r["warehouse_code"] == world["warehouse_code"] for r in summary["stock_by_location"])
    assert page["items"][0]["kind"] in ("RECEIPT", "MOVEMENT")  # oldest first by default


def test_lot_and_serial_trajectories(world):
    lot = _ok(world, f"/traceability/lots/{world['lot']}")
    assert lot["summary"]["subject"] == "lot" and lot["summary"]["label"] == world["lot_code"]
    assert lot["summary"]["lot_id"] == world["lot"] and lot["summary"]["serial_id"] is None
    assert {e["kind"] for e in lot["items"]} == {"RECEIPT", "MOVEMENT"}
    assert all(e["data"].get("lot_id") in (None, world["lot"]) for e in lot["items"])
    serial = _ok(world, f"/traceability/serials/{world['serial']}")
    assert (
        serial["summary"]["subject"] == "serial"
        and serial["summary"]["label"] in world["serial_numbers"]
    )
    assert serial["summary"]["serial_id"] == world["serial"]
    assert {e["kind"] for e in serial["items"]} == {"RECEIPT", "MOVEMENT"}
    # the product-level trajectory of the serial product includes every unit
    product = _ok(world, f"/traceability/products/{world['p3']}")
    assert product["total"] >= serial["total"]
    # narrowing a product by lot / serial
    narrowed = _ok(world, f"/traceability/products/{world['p2']}", lot_id=world["lot"])
    assert narrowed["total"] == lot["total"]
    narrowed = _ok(world, f"/traceability/products/{world['p3']}", serial_id=world["serial"])
    assert 0 < narrowed["total"] <= product["total"]


def test_trajectory_filters(world):
    path = f"/traceability/products/{world['p1']}"
    full = _ok(world, path)
    movements = _ok(world, path, kind="MOVEMENT")
    assert movements["total"] > 0 and {e["kind"] for e in movements["items"]} == {"MOVEMENT"}
    assert _ok(world, path, kind="movement")["total"] == movements["total"]  # case-insensitive
    only_receipts = _ok(world, path, kind="RECEIPT")
    assert {e["kind"] for e in only_receipts["items"]} == {"RECEIPT"}
    assert movements["total"] + only_receipts["total"] < full["total"]
    assert _ok(world, f"/traceability/serials/{world['serial']}", kind="ORDER")["items"] == []

    assert _ok(world, path, date_from="2099-01-01")["total"] == 0
    assert _ok(world, path, date_to="2000-01-01")["total"] == 0
    today = full["items"][0]["occurred_at"][:10]
    assert _ok(world, path, date_from=today, date_to=today)["total"] == full["total"]
    first = full["items"][0]["occurred_at"]
    after_first = _ok(world, path, date_from=first)
    assert after_first["total"] == full["total"]  # inclusive lower bound
    assert _ok(world, path, date_to=first)["total"] >= 1  # inclusive upper bound (datetime)

    assert_error(_get(world, path, kind="XX"), 422, "validation_error")
    assert_error(
        _get(world, path, date_from="2030-01-01", date_to="2020-01-01"), 422, "invalid_date_range"
    )
    assert_error(_get(world, path, date_from="mañana"), 422, "validation_error")
    assert_error(_get(world, path, foo="bar"), 422, "validation_error")
    assert_error(_get(world, path, order="sideways"), 422, "validation_error")


def test_trajectory_invalid_filters_are_422_invalid_filter(world):
    # lot of another product / lot filter on a serial / serial of another product
    other_lot = _get(world, f"/traceability/products/{world['p1']}", lot_id=world["lot"])
    assert_error(other_lot, 422, "invalid_filter")
    assert_error(
        _get(world, f"/traceability/lots/{world['lot']}", lot_id=str(uuid.uuid4())),
        422,
        "invalid_filter",
    )
    assert_error(
        _get(world, f"/traceability/serials/{world['serial']}", lot_id=world["lot"]),
        422,
        "invalid_filter",
    )
    assert_error(
        _get(world, f"/traceability/serials/{world['serial']}", serial_id=str(uuid.uuid4())),
        422,
        "invalid_filter",
    )
    assert_error(
        _get(world, f"/traceability/products/{world['p1']}", serial_id=world["serial"]),
        422,
        "invalid_filter",
    )
    assert_error(_get(world, f"/traceability/products/{uuid.uuid4()}"), 404, "not_found")
    assert_error(_get(world, f"/traceability/lots/{uuid.uuid4()}"), 404, "not_found")
    assert_error(_get(world, f"/traceability/serials/{uuid.uuid4()}"), 404, "not_found")


def test_trajectory_order_and_stable_pagination(world):
    path = f"/traceability/products/{world['p1']}"
    ascending = _ok(world, path)
    descending = _ok(world, path, order="desc")
    assert [e["id"] for e in descending["items"]] == [e["id"] for e in reversed(ascending["items"])]
    for order in ("asc", "desc"):
        seen: list[str] = []
        page = 1
        while True:
            data = _ok(world, path, order=order, page=page, page_size=4)
            seen.extend(e["id"] for e in data["items"])
            if page >= data["pages"]:
                break
            page += 1
        expected = [e["id"] for e in (ascending if order == "asc" else descending)["items"]]
        assert seen == expected, order
        again = _ok(world, path, order=order, page=2, page_size=4)
        assert [e["id"] for e in again["items"]] == expected[4:8]  # repeatable
    assert _ok(world, path, page=999, page_size=4)["items"] == []
    for query in ({"page_size": 201}, {"page_size": 0}, {"page": 0}):
        assert_error(_get(world, path, **query), 422, "validation_error")


# ------------------------------------------------------------------------------- search
def test_search_requires_two_characters(world):
    assert_error(_get(world, "/traceability/search", q="a"), 422, "validation_error")
    assert_error(_get(world, "/traceability/search"), 422, "validation_error")
    assert_error(_get(world, "/traceability/search", q="x" * 101), 422, "validation_error")
    assert_error(_get(world, "/traceability/search", q="PE", foo=1), 422, "validation_error")
    assert _ok(world, "/traceability/search", q="PE")["items"] is not None
    assert _ok(world, "/traceability/search", q="no-existe-xyz")["items"] == []


def test_search_finds_products_lots_serials_and_documents(world):
    def found(q: str, who: str = "admin"):
        return {
            (i["type"], i["number"]): i
            for i in _ok(world, "/traceability/search", who, q=q)["items"]
        }

    by_sku = found(world["sku"])
    assert ("PRODUCT", world["sku"]) in by_sku
    assert by_sku[("PRODUCT", world["sku"])]["id"] == world["p1"]
    assert ("LOT", world["lot_code"]) in found(world["lot_code"])
    assert found(world["lot_code"].lower())  # case-insensitive
    serial = found(world["serial_numbers"][1])
    assert list(serial) == [("SERIAL", world["serial_numbers"][1])]
    assert world["order_number"] in {n for (_, n) in found(world["order_number"])}
    assert found("PED-")[("ORDER", world["order_number"])]["id"] == world["order"]
    assert {("SHIPMENT", world["shipA_number"]), ("SHIPMENT", world["shipB_number"])} <= set(
        found("ENV-")
    )
    assert {t for (t, _) in found("INC-")} == {"INCIDENT"} and len(found("INC-")) == 2
    assert {t for (t, _) in found("RCP-")} == {"RECEIPT"}
    assert {t for (t, _) in found("REC-")} == {"RECEIPT_ORDER"}
    # by tracking code of a shipment
    tracking = _ok(world, f"/traceability/timeline/shipment/{world['shipA']}")["items"][0][
        "description"
    ]
    code = re.search(r"TRC\w+", tracking).group(0)
    assert ("SHIPMENT", world["shipA_number"]) in found(code)
    # the whole tag finds products, lot and serials of the dataset
    assert {t for (t, _) in found(world["tag"])} == {"PRODUCT", "LOT", "SERIAL"}
    # wildcard characters are literal
    assert _ok(world, "/traceability/search", q="%%")["items"] == []
    assert _ok(world, "/traceability/search", q="__")["items"] == []


def test_search_results_are_capped_per_type(world):
    for index in range(10):
        response = world["client"].post(
            f"{API}/products",
            json={
                "sku": f"CAPQ-QA-{index:02d}",
                "name": f"Tope {index}",
                "unit_of_measure": "UNIT",
                "customer_id": str(world["andina"]),
            },
            headers=world["headers"]["admin"],
        )
        assert response.status_code == 201, response.get_json()
    items = _ok(world, "/traceability/search", q="CAPQ-QA")["items"]
    assert len(items) == 8 and {i["type"] for i in items} == {"PRODUCT"}  # 10 match, 8 returned
    assert [i["number"] for i in items] == sorted(i["number"] for i in items)


def test_search_is_scoped_to_the_callers_customer(world):
    for q in (
        world["tag"],
        "PED-",
        "ENV-",
        "INC-",
        "REC-",
        "RCP-",
        world["lot_code"],
        world["serial_numbers"][0],
    ):
        andina = {i["id"] for i in _ok(world, "/traceability/search", "andina", q=q)["items"]}
        plata = {i["id"] for i in _ok(world, "/traceability/search", "plata", q=q)["items"]}
        assert not andina & plata, q
    plata_items = _ok(world, "/traceability/search", "plata", q=world["tag"])["items"]
    assert [(i["type"], i["id"]) for i in plata_items] == [("PRODUCT", world["plata_product"])]
    assert _ok(world, "/traceability/search", "plata", q="PED-")["items"] == []
    assert _ok(world, "/traceability/search", "plata", q="ENV-")["items"] == []
    assert _ok(world, "/traceability/search", "plata", q=world["sku"])["items"] == []
    # a scoped internal user is clipped the same way
    scoped = _ok(world, "/traceability/search", "aud_plata", q=world["tag"])["items"]
    assert [i["id"] for i in scoped] == [world["plata_product"]]
    full = _ok(world, "/traceability/search", "admin", q=world["tag"])["items"]
    assert world["plata_product"] in {i["id"] for i in full} and len(full) > 4
