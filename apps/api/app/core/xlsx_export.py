"""Excel (XLSX) responses for export endpoints."""

from __future__ import annotations

import io
import re
from collections.abc import Iterable, Sequence

import xlsxwriter  # pyright: ignore[reportMissingTypeStubs]
from fastapi import Response

# Hard ceiling for one export. Counted before building so the client gets a
# clear error instead of a silently truncated file.
EXPORT_MAX_ROWS = 50_000

_XLSX_MEDIA_TYPE = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
_SHEET_NAME = "داده‌ها"

# Exports use Latin digits and decimal points so Excel treats values as numbers
# and formulas/sorts behave predictably. Persian digits and separators from the
# display helpers are normalised here, at the single writer boundary.
_DIGIT_TABLE = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")
_NUMBER_RE = re.compile(r"^-?(?:0|[1-9]\d*)(?:\.\d+)?$")
_MAX_EXCEL_DIGITS = 15


def _normalize_text(value: str) -> str:
    return value.translate(_DIGIT_TABLE).replace("٫", ".").replace("٬", "")


def _as_number(text: str) -> int | float | None:
    if not _NUMBER_RE.match(text):
        return None
    integer_part = text.lstrip("-").split(".", 1)[0]
    # Longer identifiers (e.g. numeric SKUs) stay text: Excel keeps only 15 digits.
    if len(integer_part) > _MAX_EXCEL_DIGITS:
        return None
    if "." in text:
        return float(text)
    return int(text)


_MIN_COLUMN_WIDTH = 8
_MAX_COLUMN_WIDTH = 60
_FONT_NAME = "Tahoma"
_MONEY_FORMAT = "#,##0"


def _display_text(number: int | float, *, money: bool) -> str:
    if money:
        return f"{number:,.2f}".rstrip("0").rstrip(".")
    return str(number)


def xlsx_response(
    filename: str,
    headers: Sequence[str],
    rows: Iterable[Sequence[str]],
    *,
    money_columns: Sequence[int] = (),
) -> Response:
    """A downloadable RTL `.xlsx` workbook with a styled, frozen header row.

    Every cell is centered, columns are sized from their content, and numeric
    cells in `money_columns` use a three-digit thousands separator while
    remaining real Excel numbers.

    Excel handles Unicode, RTL layout, and column splitting natively, so unlike
    CSV there is no BOM/separator encoding that varies between Excel for Mac
    and Windows. Logical column order is kept as-is: `right_to_left()` makes
    Excel display the first column at the visual right edge.
    """
    output = io.BytesIO()
    workbook = xlsxwriter.Workbook(
        output,
        {
            "in_memory": True,
            "constant_memory": True,
            "strings_to_formulas": False,
            "strings_to_numbers": False,
            "strings_to_urls": False,
            "default_format_properties": {
                "font_name": _FONT_NAME,
                "font_size": 10,
                # Explicitly opt out of the theme scheme, or Excel renders the
                # complex-script text with the workbook theme font instead.
                "font_scheme": "none",
            },
        },
    )
    worksheet = workbook.add_worksheet(_SHEET_NAME)
    worksheet.right_to_left()
    worksheet.freeze_panes(1, 0)

    # Tahoma ships with Windows and Office for Mac and has strong Persian
    # glyph coverage, so the workbook renders consistently on both systems.
    base_format = {"font_name": _FONT_NAME, "font_size": 10, "font_scheme": "none"}
    header_format = workbook.add_format(
        {
            **base_format,
            "bold": True,
            "bg_color": "#E9E9E9",
            "border": 1,
            "border_color": "#BFBFBF",
            "align": "center",
            "valign": "vcenter",
            "text_wrap": True,
        }
    )
    data_format = workbook.add_format({**base_format, "align": "center", "valign": "vcenter"})
    money_format = workbook.add_format(
        {
            **base_format,
            "align": "center",
            "valign": "vcenter",
            "num_format": _MONEY_FORMAT,
        }
    )
    money_set = set(money_columns)
    widths = [0] * len(headers)
    for index, header in enumerate(headers):
        worksheet.write_string(0, index, header, header_format)
        widths[index] = len(header)
    worksheet.set_row(0, 24)

    for row_index, row in enumerate(rows, start=1):
        for column_index, value in enumerate(row):
            if column_index >= len(widths):
                break
            text = _normalize_text(value)
            if not text:
                continue
            number = _as_number(text)
            if number is None:
                worksheet.write_string(row_index, column_index, text, data_format)
                display = text
            else:
                is_money = column_index in money_set
                worksheet.write_number(
                    row_index,
                    column_index,
                    number,
                    money_format if is_money else data_format,
                )
                display = _display_text(number, money=is_money)
            if len(display) > widths[column_index]:
                widths[column_index] = len(display)

    for index, content_width in enumerate(widths):
        width = max(_MIN_COLUMN_WIDTH, min(_MAX_COLUMN_WIDTH, content_width + 2))
        worksheet.set_column(index, index, width)

    workbook.close()

    return Response(
        content=output.getvalue(),
        media_type=_XLSX_MEDIA_TYPE,
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            "Cache-Control": "private, no-store",
        },
    )
