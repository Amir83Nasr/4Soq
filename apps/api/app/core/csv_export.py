"""Streaming CSV responses for export endpoints."""

from __future__ import annotations

import csv
import io
from collections.abc import Iterable, Iterator, Sequence

from fastapi.responses import StreamingResponse

# Hard ceiling for one export. Counted before streaming so the client gets a
# clear error instead of a silently truncated file.
EXPORT_MAX_ROWS = 50_000

# Flush the buffer roughly every 64k characters; keeps memory flat on big
# exports without a round-trip per row.
_CHUNK_CHARS = 64_000


def _encode_rows(
    headers: Sequence[str],
    rows: Iterable[Sequence[str]],
    encoding: str = "utf-8",
) -> Iterator[bytes]:
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\r\n")
    writer.writerow(headers)
    for row in rows:
        writer.writerow(row)
        if buffer.tell() >= _CHUNK_CHARS:
            yield buffer.getvalue().encode(encoding)
            buffer.seek(0)
            buffer.truncate(0)
    if buffer.tell():
        yield buffer.getvalue().encode(encoding)


def csv_response(
    filename: str,
    headers: Sequence[str],
    rows: Iterable[Sequence[str]],
    *,
    excel_sep: bool = False,
) -> StreamingResponse:
    """A downloadable UTF-8 CSV (with BOM) that Excel decodes correctly.

    Windows Excel splits columns using the system list separator, which is not
    always a comma (e.g. Persian/regional settings can use `;`), so the whole
    row lands in one cell. When `excel_sep` is set the file starts with Excel's
    `sep=,` directive (hidden by Excel) to force comma splitting. It is only
    emitted for Windows clients: Excel for Mac does not support `sep=` and
    loses the UTF-8 BOM when the directive is present.

    Windows Excel also ignores a UTF-8 BOM whenever the `sep=` line is present
    and decodes the file with the system ANSI code page, turning Persian into
    mojibake. The `sep=` variant is therefore encoded as UTF-16 LE, whose BOM
    Excel honours regardless of the directive.
    """

    def body() -> Iterator[bytes]:
        encoding = "utf-16-le" if excel_sep else "utf-8"
        # UTF-8 BOM: without it Excel opens Persian headers as mojibake.
        yield b"\xff\xfe" if excel_sep else b"\xef\xbb\xbf"
        if excel_sep:
            yield "sep=,\r\n".encode(encoding)
        # U+200F (RLM) hints right-to-left direction for Persian readers.
        yield "‏".encode(encoding)
        yield from _encode_rows(headers, rows, encoding)

    return StreamingResponse(
        body(),
        media_type="text/csv",
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            "Cache-Control": "private, no-store",
        },
    )
