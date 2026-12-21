"""CSV and XLSX writers for report exports (no third-party dependency).

- CSV: UTF-8 with BOM (Excel), ``,`` separator, text cells that could be read as a formula
  (``= + - @`` or a leading tab / carriage return) are prefixed with ``'``.
- XLSX: a minimal valid OOXML package written by hand with ``zipfile`` (inline strings, same
  sanitising of text cells; numbers are written as numbers).
"""

from __future__ import annotations

import csv
import io
import re
import zipfile
from collections.abc import Iterable, Sequence
from datetime import date, datetime
from decimal import Decimal
from typing import Any
from xml.sax.saxutils import escape

CSV_CONTENT_TYPE = "text/csv"  # werkzeug appends ``; charset=utf-8``
XLSX_CONTENT_TYPE = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")
_XML_ILLEGAL = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f\ufffe\uffff]")
_SHEET_NAME_ILLEGAL = re.compile(r"[\[\]:*?/\\]")


def neutralize_formula(text: str) -> str:
    """Prefix text that a spreadsheet would evaluate as a formula."""
    return "'" + text if text.startswith(FORMULA_PREFIXES) else text


def _plain(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, Decimal):
        return format(value, "f")
    if isinstance(value, datetime | date):
        return value.isoformat()
    return str(value)


def _cell_text(value: Any, col_type: str) -> str:
    text = _plain(value)
    # Numbers and dates never carry a formula (a negative number starts with "-").
    return neutralize_formula(text) if col_type == "string" else text


def build_csv(columns: Sequence[Any], rows: Iterable[Sequence[Any]]) -> bytes:
    buffer = io.StringIO(newline="")
    writer = csv.writer(buffer, delimiter=",", quoting=csv.QUOTE_MINIMAL, lineterminator="\r\n")
    writer.writerow([neutralize_formula(col.label) for col in columns])
    types = [col.type for col in columns]
    for row in rows:
        writer.writerow([_cell_text(value, kind) for value, kind in zip(row, types, strict=True)])
    return b"\xef\xbb\xbf" + buffer.getvalue().encode("utf-8")


# --------------------------------------------------------------------------------------------- #
# XLSX
# --------------------------------------------------------------------------------------------- #
def _column_ref(index: int) -> str:
    letters = ""
    index += 1
    while index:
        index, remainder = divmod(index - 1, 26)
        letters = chr(65 + remainder) + letters
    return letters


def _xml_text(text: str) -> str:
    return escape(_XML_ILLEGAL.sub("", text))


def _sheet_cell(ref: str, value: Any, col_type: str) -> str:
    if value is None:
        return ""
    if col_type in ("integer", "decimal") and isinstance(value, int | float | Decimal):
        return f'<c r="{ref}"><v>{_plain(value)}</v></c>'
    text = _xml_text(_cell_text(value, col_type))
    return f'<c r="{ref}" t="inlineStr"><is><t xml:space="preserve">{text}</t></is></c>'


def _sheet_xml(columns: Sequence[Any], rows: Iterable[Sequence[Any]]) -> str:
    parts = [
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>',
        '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">',
        "<sheetData>",
    ]
    header = "".join(
        _sheet_cell(f"{_column_ref(i)}1", col.label, "string") for i, col in enumerate(columns)
    )
    parts.append(f'<row r="1">{header}</row>')
    types = [col.type for col in columns]
    for row_number, row in enumerate(rows, start=2):
        cells = "".join(
            _sheet_cell(f"{_column_ref(i)}{row_number}", value, kind)
            for i, (value, kind) in enumerate(zip(row, types, strict=True))
        )
        parts.append(f'<row r="{row_number}">{cells}</row>')
    parts.append("</sheetData></worksheet>")
    return "".join(parts)


def _sheet_name(name: str) -> str:
    cleaned = _SHEET_NAME_ILLEGAL.sub(" ", name).strip().strip("'")
    return (cleaned or "Reporte")[:31]


def build_xlsx(title: str, columns: Sequence[Any], rows: Iterable[Sequence[Any]]) -> bytes:
    content_types = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" '
        'ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        '<Override PartName="/xl/workbook.xml" '
        'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
        '<Override PartName="/xl/worksheets/sheet1.xml" '
        'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
        "</Types>"
    )
    root_rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" '
        'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" '
        'Target="xl/workbook.xml"/>'
        "</Relationships>"
    )
    workbook = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
        'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
        f'<sheets><sheet name="{_xml_text(_sheet_name(title))}" sheetId="1" r:id="rId1"/></sheets>'
        "</workbook>"
    )
    workbook_rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" '
        'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" '
        'Target="worksheets/sheet1.xml"/>'
        "</Relationships>"
    )
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("[Content_Types].xml", content_types)
        archive.writestr("_rels/.rels", root_rels)
        archive.writestr("xl/workbook.xml", workbook)
        archive.writestr("xl/_rels/workbook.xml.rels", workbook_rels)
        archive.writestr("xl/worksheets/sheet1.xml", _sheet_xml(columns, rows))
    return buffer.getvalue()
