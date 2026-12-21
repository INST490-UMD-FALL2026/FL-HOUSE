"""Reads the raw county sales files, the Duval fixed-width sale records and the Leon sales history
CSV, and turns each sale row into a dictionary with clean dates and book/page numbers. Also puts
sale dates into the study periods (2012-2019, 2020-2022, 2023-2026).
"""

from __future__ import annotations
import csv
from dataclasses import dataclass, field
from datetime import datetime
import hashlib
import re
from typing import BinaryIO, Iterator

LEON_HEADER = [
    "PARCEL_ID",
    "SALE_DATE",
    "SALE_PRICE",
    "BOOK",
    "PAGE",
    "SALETYPE",
    "INSTRUMENT_TYPE",
    "INSTRUMENT_DESC",
    "QUAL_CODE",
    "GRANTOR",
    "GRANTEE",
]
DATE_PATTERN = re.compile(
    "(\\d{1,2})/(\\d{1,2})/(\\d{4})(?: (\\d{1,2}):(\\d{2})(?::(\\d{2}))?(?: (AM|PM))?)?"
)


def source_date(value: str) -> tuple[str | None, str | None]:
    value = value.strip()
    if not value:
        return (None, "missing_sale_date")
    m = DATE_PATTERN.fullmatch(value)
    if not m:
        return (None, "invalid_sale_date")
    month, day, year, hour, minute, second, ampm = m.groups()
    try:
        h = int(hour or 0)
        if ampm:
            if not 1 <= h <= 12:
                raise ValueError
            h = h % 12 + (12 if ampm == "PM" else 0)
        dt = datetime(int(year), int(month), int(day), h, int(minute or 0), int(second or 0))
    except ValueError:
        return (None, "invalid_sale_date")
    return (dt.date().isoformat(), None)


def period_for_date(value: str | None) -> str:
    if value is None:
        return "unassigned"
    year = datetime.strptime(value, "%Y-%m-%d").year
    return (
        "2012-2019"
        if 2012 <= year <= 2019
        else "2020-2022"
        if 2020 <= year <= 2022
        else "2023-2026"
        if 2023 <= year <= 2026
        else "outside"
    )


def canonical_book_page(value: str) -> str | None:
    value = value.strip()
    if not value:
        return None
    return str(int(value)) if value.isascii() and value.isdigit() else value


@dataclass(frozen=True)
class ParsedRow:
    source_row: int
    end_line: int
    row_sha256: str
    kind: str
    fields: dict = field(default_factory=dict)
    errors: tuple[str, ...] = ()


def _row(raw: bytes, line: int, kind: str, fields=None, errors=(), end=None) -> ParsedRow:
    return ParsedRow(
        line,
        end or line,
        hashlib.sha256(raw.rstrip(b"\r\n")).hexdigest(),
        kind,
        fields or {},
        tuple(errors),
    )


def duval_rows(stream: BinaryIO) -> Iterator[ParsedRow]:
    for line, raw in enumerate(stream, 1):
        record = raw.rstrip(b"\r\n")
        kind = record[:5]
        if kind != b"00003":
            yield _row(raw, line, "owner_block" if kind == b"00001" else "other_record")
            continue
        if len(record) != 156:
            yield _row(raw, line, "sale", errors=("malformed_sale_width",))
            continue
        try:
            text = record.decode("cp1252", errors="strict")
        except UnicodeError:
            yield _row(raw, line, "sale", errors=("invalid_encoding",))
            continue
        sale_date, error = source_date(text[95:120])
        record_date, record_error = source_date(text[120:145])
        errors = [error] if error else []
        if record_error and text[120:145].strip():
            errors.append("invalid_record_date")
        parcel = text[5:17].strip()
        if not parcel:
            errors.append("missing_parcel_id")
        yield _row(
            raw,
            line,
            "sale",
            {
                "county": "duval",
                "parcel_id": parcel,
                "sale_date": sale_date,
                "record_date": record_date,
                "book_raw": text[72:80].strip(),
                "page_raw": text[80:88].strip(),
                "qualification_code": text[88:90].strip(),
                "qualification_class": "unmapped",
                "qualification_map_version": None,
                "instrument_type": text[91:93].strip(),
                "qualification_source_code": text[93:95].strip(),
                "transfer_kind": "unknown",
                "transfer_map_version": None,
                "seller_present": bool(text[22:72].strip()),
                "buyer_present": False,
                "party_payload": "withheld_pending_protection_and_classification",
            },
            errors,
        )


class _CSVLines:
    def __init__(self, stream: BinaryIO):
        self.stream, self.line, self.raw = (stream, 0, [])

    def __iter__(self):
        return self

    def __next__(self):
        raw = next(self.stream)
        self.line += 1
        self.raw.append(raw)
        return raw.decode("utf-8", errors="strict")


def leon_rows(stream: BinaryIO) -> Iterator[ParsedRow]:
    lines = _CSVLines(stream)
    reader = csv.reader(lines, strict=True)
    try:
        header = next(reader)
    except (StopIteration, UnicodeError, csv.Error) as exc:
        raise ValueError("Leon CSV header missing or unreadable") from exc
    if header:
        header[0] = header[0].lstrip("\ufeff")
    if header != LEON_HEADER:
        raise ValueError("Leon CSV header does not match pinned SalesHistory layout")
    while True:
        lines.raw = []
        start = lines.line + 1
        try:
            row = next(reader)
        except StopIteration:
            return
        except (UnicodeError, csv.Error):
            yield _row(
                b"".join(lines.raw), start, "sale", errors=("malformed_csv",), end=lines.line
            )
            continue
        raw = b"".join(lines.raw)
        if len(row) != len(LEON_HEADER):
            yield _row(raw, start, "sale", errors=("malformed_sale_width",), end=lines.line)
            continue
        r = dict(zip(LEON_HEADER, row))
        parcel = r["PARCEL_ID"]
        if parcel.startswith('="') and parcel.endswith('"'):
            parcel = parcel[2:-1]
        sale_date, error = source_date(r["SALE_DATE"])
        errors = [error] if error else []
        if not parcel.strip():
            errors.append("missing_parcel_id")
        yield _row(
            raw,
            start,
            "sale",
            {
                "county": "leon",
                "parcel_id": parcel,
                "sale_date": sale_date,
                "record_date": None,
                "book_raw": r["BOOK"].strip(),
                "page_raw": r["PAGE"].strip(),
                "qualification_code": r["QUAL_CODE"].strip(),
                "qualification_class": "unmapped",
                "qualification_map_version": None,
                "instrument_type": r["INSTRUMENT_TYPE"].strip(),
                "transfer_kind": "unknown",
                "transfer_map_version": None,
                "seller_present": bool(r["GRANTOR"].strip()),
                "buyer_present": bool(r["GRANTEE"].strip()),
                "party_payload": "withheld_pending_protection_and_classification",
            },
            errors,
            end=lines.line,
        )
