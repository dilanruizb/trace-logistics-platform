"""Etapa 10 -- CSV / XLSX exports: headers, BOM, content, formula-injection neutralisation, the
``EXPORT_MAX_ROWS`` limit, the append-only ``report_exports`` register (+ audit and Mongo event)."""

from __future__ import annotations

import csv
import io
import zipfile
from datetime import date
from decimal import Decimal
from types import SimpleNamespace
from xml.etree import ElementTree as ET

import pytest
import sqlalchemy as sa
from sqlalchemy.exc import DBAPIError

from app.extensions import db
from app.modules.reports import exporters
from tests.helpers import assert_error, mongo_events
from tests.reports_helpers import fetch

API = "/api/v1"
NS = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
XLSX_TYPE = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def export(world, code, headers=None, **query):
    return world["client"].get(
        f"{API}/reports/{code}/export", query_string=query, headers=headers or world["admin"]
    )


def parse_csv(response) -> list[list[str]]:
    assert response.data.startswith(b"\xef\xbb\xbf")
    return list(csv.reader(io.StringIO(response.data.decode("utf-8-sig"))))


def sheet_rows(data: bytes) -> list[list[tuple[str | None, str]]]:
    """Rows of ``xl/worksheets/sheet1.xml`` as ``[(cell type, text), ...]``."""
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        root = ET.fromstring(archive.read("xl/worksheets/sheet1.xml"))  # noqa: S314
    rows = []
    for row in root.iterfind(".//m:sheetData/m:row", NS):
        cells: dict[int, tuple[str | None, str]] = {}
        for cell in row.iterfind("m:c", NS):
            letters = "".join(ch for ch in cell.get("r") if ch.isalpha())
            index = 0
            for ch in letters:
                index = index * 26 + ord(ch) - 64
            if cell.get("t") == "inlineStr":
                cells[index - 1] = ("inlineStr", "".join(cell.find("m:is", NS).itertext()))
            else:
                cells[index - 1] = (cell.get("t"), cell.find("m:v", NS).text)
        # Empty cells are omitted by the writer (the ``r`` reference keeps the position).
        rows.append([cells.get(i, (None, "")) for i in range(max(cells, default=-1) + 1)])
    return rows


def register_rows(world):
    return fetch(world["app"], "SELECT * FROM report_exports ORDER BY created_at, id")


# --------------------------------------------------------------------------- CSV
def test_csv_headers_bom_and_content(rworld):
    response = export(rworld, "receipts", customer_id=rworld["plata"])
    assert response.status_code == 200
    assert response.headers["Content-Type"].startswith("text/csv")
    assert "utf-8" in response.headers["Content-Type"].lower()
    assert (
        response.headers["Content-Disposition"]
        == f'attachment; filename="receipts_{date.today().isoformat()}.csv"'
    )
    assert response.headers["Cache-Control"] == "no-store"
    assert response.headers["X-Content-Type-Options"] == "nosniff"
    rows = parse_csv(response)
    header, body = rows[0], rows[1:]
    assert header == [
        "Recepción", "Orden de recepción", "Cliente", "Almacén", "Proveedor",
        "Estado de la orden", "Recibida", "Líneas", "Cantidad recibida", "Dañada", "Aceptada",
    ]  # fmt: skip
    assert len(body) == 4  # Plata: B1, B2, RB-STOCK, RB-PEND
    assert {r[2] for r in body} == {"Comercial del Plata S.R.L."}
    assert sorted(r[8] for r in body) == ["10.000", "10.000", "20.000", "3.000"]
    assert response.data.count(b"\r\n") == 5  # CRLF record separator, header + 4 rows


def test_csv_is_the_default_format_and_uses_the_filters(rworld):
    response = export(rworld, "pending_orders", customer_id=rworld["andina"])
    assert response.headers["Content-Disposition"].endswith('.csv"')
    rows = parse_csv(response)
    assert len(rows) == 2 and rows[1][0] == rworld["pending_order"]["number"]


def test_csv_neutralises_formulas_in_text_cells(rworld):
    rows = parse_csv(export(rworld, "incidents", format="csv"))
    titles = {r[0]: r[4] for r in rows[1:]}
    assert sorted(titles.values()) == sorted(
        ["'=HYPERLINK(x)", "'+SUMA(1;2)", "'-2+3", "'@SUM(A1:A2)"]
    )
    assert not any(cell.startswith(("=", "+", "@")) for row in rows for cell in row)


@pytest.mark.parametrize("prefix", ["=", "+", "-", "@", "\t", "\r"])
def test_every_formula_prefix_is_neutralised_in_csv_and_xlsx(prefix):
    columns = [
        SimpleNamespace(key="t", label=f"{prefix}Etiqueta", type="string"),
        SimpleNamespace(key="n", label="Número", type="decimal"),
    ]
    value = f"{prefix}cmd|' /C calc'!A0"
    csv_bytes = exporters.build_csv(columns, [(value, Decimal("-5.500"))])
    rows = list(csv.reader(io.StringIO(csv_bytes.decode("utf-8-sig"), newline="")))
    assert rows[0][0] == "'" + f"{prefix}Etiqueta"  # headers too
    assert rows[1][0] == "'" + value
    assert rows[1][1] == "-5.500"  # numbers are never prefixed
    xlsx = sheet_rows(exporters.build_xlsx("Prueba", columns, [(value, Decimal("-5.500"))]))
    # (an XML parser normalises a bare CR to LF; the protective apostrophe is what matters)
    assert xlsx[0][0] == ("inlineStr", ("'" + f"{prefix}Etiqueta").replace("\r", "\n"))
    assert xlsx[1][0] == ("inlineStr", ("'" + value).replace("\r", "\n"))
    assert xlsx[1][1] == (None, "-5.500")


def test_text_that_only_contains_formula_characters_inside_is_left_alone():
    columns = [SimpleNamespace(key="t", label="T", type="string")]
    rows = list(
        csv.reader(
            io.StringIO(
                exporters.build_csv(columns, [("a=b+c",), ("",), (None,)]).decode("utf-8-sig")
            )
        )
    )
    assert rows[1] == ["a=b+c"] and rows[2] == [""] and rows[3] == [""]


# --------------------------------------------------------------------------- XLSX
def test_xlsx_is_a_valid_package_with_numbers_and_strings(rworld):
    response = export(rworld, "receipts", format="xlsx", customer_id=rworld["plata"])
    assert response.status_code == 200
    assert response.headers["Content-Type"] == XLSX_TYPE
    assert (
        response.headers["Content-Disposition"]
        == f'attachment; filename="receipts_{date.today().isoformat()}.xlsx"'
    )
    assert response.headers["Cache-Control"] == "no-store"
    with zipfile.ZipFile(io.BytesIO(response.data)) as archive:
        assert archive.testzip() is None
        names = set(archive.namelist())
        assert {
            "[Content_Types].xml", "_rels/.rels", "xl/workbook.xml",
            "xl/_rels/workbook.xml.rels", "xl/worksheets/sheet1.xml",
        } <= names  # fmt: skip
        for name in names:  # every part is well-formed XML
            ET.fromstring(archive.read(name))  # noqa: S314 - our own file
        workbook = ET.fromstring(archive.read("xl/workbook.xml"))  # noqa: S314
    assert workbook.find(".//m:sheet", NS).get("name") == "Recepciones"
    rows = sheet_rows(response.data)
    assert [c[1] for c in rows[0]][:3] == ["Recepción", "Orden de recepción", "Cliente"]
    assert len(rows) == 5
    first = rows[1]
    assert first[0][0] == "inlineStr" and first[0][1].startswith("RCP-")  # text
    assert first[2] == ("inlineStr", "Comercial del Plata S.R.L.")
    # Numeric columns are real numbers (no ``t`` attribute), not text.
    assert first[7][0] is None and first[7][1] == "1"  # integer: lines
    assert first[8][0] is None  # decimal: received quantity
    assert sorted(Decimal(r[8][1]) for r in rows[1:]) == [3, 10, 10, 20]
    # Dates are ISO text.
    assert first[6][0] == "inlineStr" and first[6][1].startswith("2026-")


def test_xlsx_neutralises_formulas_and_keeps_every_row(rworld):
    rows = sheet_rows(export(rworld, "incidents", format="xlsx").data)
    assert len(rows) == 5
    assert sorted(r[4][1] for r in rows[1:]) == sorted(
        ["'=HYPERLINK(x)", "'+SUMA(1;2)", "'-2+3", "'@SUM(A1:A2)"]
    )


def test_xlsx_sheet_name_is_sanitised_and_limited():
    columns = [SimpleNamespace(key="t", label="T", type="string")]
    data = exporters.build_xlsx("Stock: [a/b]* ?\\ " + "x" * 40, columns, [("v",)])
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        workbook = ET.fromstring(archive.read("xl/workbook.xml"))  # noqa: S314
    name = workbook.find(".//m:sheet", NS).get("name")
    assert len(name) <= 31 and not any(ch in name for ch in "[]:*?/\\")


def test_xlsx_strips_xml_illegal_characters():
    columns = [SimpleNamespace(key="t", label="T", type="string")]
    rows = sheet_rows(exporters.build_xlsx("R", columns, [("a\x00b\x0bc<&>",)]))
    assert rows[1][0] == ("inlineStr", "abc<&>")


def test_export_rejects_bad_requests(rworld):
    assert_error(export(rworld, "receipts", format="pdf"), 422)
    assert_error(export(rworld, "receipts", unknown="1"), 422)
    assert_error(export(rworld, "no_existe"), 404, "not_found")
    assert_error(export(rworld, "receipts", date_from="2026-03-31", date_to="2026-03-01"), 422)


# --------------------------------------------------------------------------- limit
def test_export_over_the_row_limit_is_422_and_not_registered(rworld):
    app = rworld["app"]
    before = len(register_rows(rworld))
    previous = app.config.get("EXPORT_MAX_ROWS")
    app.config["EXPORT_MAX_ROWS"] = 10
    try:
        for fmt in ("csv", "xlsx"):
            error = assert_error(export(rworld, "receipts", format=fmt), 422, "export_too_large")
            assert error["details"] == {"max_rows": 10, "total_rows": 11}
        assert len(register_rows(rworld)) == before  # nothing was served nor registered
        # Narrowing the filters brings the export under the limit; exactly at the limit is fine.
        assert export(rworld, "receipts", customer_id=rworld["plata"]).status_code == 200
        app.config["EXPORT_MAX_ROWS"] = 11
        assert export(rworld, "receipts").status_code == 200
        # The paged report is not limited by it.
        app.config["EXPORT_MAX_ROWS"] = 1
        listing = rworld["client"].get(f"{API}/reports/receipts", headers=rworld["admin"])
        assert listing.status_code == 200 and listing.get_json()["total"] == 11
    finally:
        if previous is None:
            app.config.pop("EXPORT_MAX_ROWS", None)
        else:
            app.config["EXPORT_MAX_ROWS"] = previous


def test_default_export_limit_is_50000(rworld):
    assert rworld["app"].config["EXPORT_MAX_ROWS"] == 50000


# --------------------------------------------------------------------------- register
def test_every_export_is_registered_audited_and_published(rworld):
    app = rworld["app"]
    before = {str(r["id"]) for r in register_rows(rworld)}
    response = export(
        rworld,
        "deliveries",
        format="xlsx",
        date_from="2026-03-01",
        date_to="2026-03-31",
        status="partial",
        carrier_id=rworld["carriers"]["TRANS1"]["id"],
        product_id=rworld["products"]["A2"],  # applicable, so it is registered
        operation_type="DISPATCH",
    )
    assert response.status_code == 200
    new = [r for r in register_rows(rworld) if str(r["id"]) not in before]
    assert len(new) == 1
    row = new[0]
    admin_id = fetch(app, "SELECT id FROM users WHERE email = 'admin@trace.local'")[0]["id"]
    assert row["user_id"] == admin_id and row["customer_id"] is None
    assert (row["report_code"], row["format"], row["row_count"]) == ("deliveries", "xlsx", 1)
    assert row["filters"]["status"] == "partial" and row["filters"]["date_from"] == "2026-03-01"
    assert row["filters"]["carrier_id"] == rworld["carriers"]["TRANS1"]["id"]
    assert row["created_at"] is not None
    # Audit trail (generic trigger) and the Mongo event.
    audit = fetch(
        app,
        "SELECT operation FROM audit_log WHERE entity_type = 'report_exports' AND entity_id = :id",
        id=row["id"],
    )
    assert [a["operation"] for a in audit] == ["INSERT"]
    with app.app_context():
        events = [
            e
            for e in mongo_events("report.exported")
            if e["payload"]["export_id"] == str(row["id"])
        ]
    assert len(events) == 1
    payload = events[0]["payload"]
    assert (payload["report_code"], payload["format"], payload["row_count"]) == (
        "deliveries",
        "xlsx",
        1,
    )
    assert events[0]["actor_user_id"] == str(admin_id)


def test_external_export_registers_its_forced_customer_and_filters(rworld):
    before = len(register_rows(rworld))
    response = export(rworld, "receipts", rworld["h_andina"], format="csv")
    assert response.status_code == 200
    rows = parse_csv(response)
    assert len(rows) == 1 + 7  # only Andina: 5 pipelines + scenario + pending
    assert {r[2] for r in rows[1:]} == {"Distribuidora Andina S.A."}
    latest = register_rows(rworld)
    assert len(latest) == before + 1
    assert str(latest[-1]["customer_id"]) == rworld["andina"]
    assert latest[-1]["filters"]["customer_id"] == rworld["andina"]  # forced customer is recorded
    assert latest[-1]["row_count"] == 7


def test_report_exports_is_append_only(rworld):
    export(rworld, "incidents")
    rows = register_rows(rworld)
    assert rows
    app = rworld["app"]
    for statement in (
        "UPDATE report_exports SET row_count = 999 WHERE id = :id",
        "DELETE FROM report_exports WHERE id = :id",
    ):
        with app.app_context():
            with pytest.raises(DBAPIError):
                db.session.execute(sa.text(statement), {"id": rows[-1]["id"]})
                db.session.commit()
            db.session.rollback()
            db.session.remove()
    assert (
        fetch(app, "SELECT row_count FROM report_exports WHERE id = :id", id=rows[-1]["id"])[0][
            "row_count"
        ]
        == rows[-1]["row_count"]
    )


def test_report_exports_constraints(rworld):
    app = rworld["app"]
    user_id = fetch(app, "SELECT id FROM users LIMIT 1")[0]["id"]
    for code, fmt, count in (("x", "pdf", 1), ("x", "csv", -1), ("  ", "csv", 1)):
        with app.app_context():
            with pytest.raises(DBAPIError):
                db.session.execute(
                    sa.text(
                        "INSERT INTO report_exports (id, user_id, report_code, format, row_count) "
                        "VALUES (gen_random_uuid(), :u, :c, :f, :n)"
                    ),
                    {"u": user_id, "c": code, "f": fmt, "n": count},
                )
                db.session.commit()
            db.session.rollback()
            db.session.remove()
