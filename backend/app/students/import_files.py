"""Reading an uploaded student file (STU-008): CSV and XLSX, with hard limits and no extra dependency.

The file's type is decided from its bytes, never from its name or declared content type. An XLSX is a ZIP:
it is opened with bounded member count and bounded uncompressed size, only the first worksheet and the shared
strings are read, and nothing is evaluated (formulas are never calculated; a formula cell yields its cached
value or nothing). A CSV must be UTF-8 text.
"""

from __future__ import annotations

import csv
import io
import re
import zipfile
from xml.etree import ElementTree as ET

from app.errors import InvalidInput

MAX_BYTES = 2 * 1024 * 1024
MAX_ROWS = 2000
MAX_COLUMNS = 40
MAX_CELL = 400
_MAX_MEMBERS = 64
_MAX_UNCOMPRESSED = 24 * 1024 * 1024
_NS = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
_REF = re.compile(r"^([A-Z]+)(\d+)$")


def detect_format(raw: bytes) -> str:
    if raw[:4] == b"PK\x03\x04":
        return "XLSX"
    if raw[:4] in (b"PK\x05\x06", b"PK\x07\x08") or raw[:2] in (b"MZ", b"\x7fE") or raw[:5] == b"%PDF-":
        raise InvalidInput("Only CSV and XLSX files can be imported.")
    if raw[:8] == b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1":
        raise InvalidInput("Legacy .xls files are not supported; save the file as XLSX or CSV.")
    return "CSV"


def read_table(raw: bytes) -> tuple[str, list[str], list[list[str]]]:
    """(format, header, data rows). Raises ``InvalidInput`` for anything unreadable or over a limit."""
    if not raw:
        raise InvalidInput("The file is empty.")
    if len(raw) > MAX_BYTES:
        raise InvalidInput(f"The file is larger than {MAX_BYTES // (1024 * 1024)} MiB.")
    fmt = detect_format(raw)
    rows = _read_xlsx(raw) if fmt == "XLSX" else _read_csv(raw)
    rows = [r for r in rows if any(c.strip() for c in r)]
    if not rows:
        raise InvalidInput("The file has no rows.")
    header = [h.strip() for h in rows[0]]
    if not any(header):
        raise InvalidInput("The first row must name the columns.")
    if len(header) > MAX_COLUMNS:
        raise InvalidInput(f"The file has more than {MAX_COLUMNS} columns.")
    lowered = [h.lower() for h in header if h]
    if len(set(lowered)) != len(lowered):
        raise InvalidInput("Column names must be unique.")
    data = rows[1:]
    if not data:
        raise InvalidInput("The file has a header but no data rows.")
    if len(data) > MAX_ROWS:
        raise InvalidInput(f"The file has more than {MAX_ROWS} data rows.")
    width = len(header)
    return fmt, header, [(r + [""] * width)[:width] for r in data]


def _read_csv(raw: bytes) -> list[list[str]]:
    if b"\x00" in raw:
        raise InvalidInput("The file is not a text CSV file.")
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise InvalidInput("CSV files must be UTF-8 encoded.") from exc
    try:
        sample = text[:4096]
        dialect = csv.Sniffer().sniff(sample, delimiters=",;\t") if sample else csv.excel
    except csv.Error:
        dialect = csv.excel
    csv.field_size_limit(MAX_CELL * 4)
    out: list[list[str]] = []
    try:
        for row in csv.reader(io.StringIO(text, newline=""), dialect):
            if len(out) > MAX_ROWS + 1:
                raise InvalidInput(f"The file has more than {MAX_ROWS} data rows.")
            out.append([_cell(c) for c in row])
    except csv.Error as exc:
        raise InvalidInput("The CSV file is malformed.") from exc
    return out


def _cell(value: str) -> str:
    value = value.replace("\r", " ").replace("\n", " ").strip()
    if len(value) > MAX_CELL:
        raise InvalidInput(f"A cell is longer than {MAX_CELL} characters.")
    return value


def _col_index(letters: str) -> int:
    n = 0
    for ch in letters:
        n = n * 26 + ord(ch) - 64
    return n - 1


def _read_xlsx(raw: bytes) -> list[list[str]]:
    try:
        archive = zipfile.ZipFile(io.BytesIO(raw))
    except zipfile.BadZipFile as exc:
        raise InvalidInput("The XLSX file is damaged.") from exc
    with archive:
        infos = archive.infolist()
        if len(infos) > _MAX_MEMBERS:
            raise InvalidInput("The XLSX file has too many parts.")
        if sum(i.file_size for i in infos) > _MAX_UNCOMPRESSED:
            raise InvalidInput("The XLSX file expands to more than the allowed size.")
        names = {i.filename for i in infos}
        if "xl/workbook.xml" not in names or any(n.startswith("xl/vbaProject") for n in names):
            raise InvalidInput("The file is not a plain XLSX workbook.")
        sheet = _first_sheet(archive, names)
        shared = _shared_strings(archive) if "xl/sharedStrings.xml" in names else []
        try:
            root = ET.fromstring(_bounded(archive, sheet))
        except ET.ParseError as exc:
            raise InvalidInput("The XLSX worksheet is malformed.") from exc
    rows: list[list[str]] = []
    for row in root.iterfind(".//m:sheetData/m:row", _NS):
        cells: dict[int, str] = {}
        for c in row.iterfind("m:c", _NS):
            ref = _REF.match(c.get("r", ""))
            if ref is None:
                continue
            index = _col_index(ref.group(1))
            if index >= MAX_COLUMNS:
                continue
            kind = c.get("t")
            if kind == "inlineStr":
                value = "".join(t.text or "" for t in c.iterfind(".//m:t", _NS))
            else:
                v = c.find("m:v", _NS)
                value = "" if v is None or v.text is None else v.text
                if kind == "s":
                    try:
                        value = shared[int(value)]
                    except (ValueError, IndexError) as exc:
                        raise InvalidInput("The XLSX file has an invalid string reference.") from exc
            cells[index] = _cell(value)
        if cells:
            width = max(cells) + 1
            rows.append([cells.get(i, "") for i in range(width)])
        else:
            rows.append([])
        if len(rows) > MAX_ROWS + 1 + 50:  # blank rows are dropped later; this bounds the loop
            raise InvalidInput(f"The file has more than {MAX_ROWS} data rows.")
    return rows


def _bounded(archive: zipfile.ZipFile, name: str) -> bytes:
    with archive.open(name) as handle:
        data = handle.read(_MAX_UNCOMPRESSED + 1)
    if len(data) > _MAX_UNCOMPRESSED:
        raise InvalidInput("The XLSX file expands to more than the allowed size.")
    return data


def _first_sheet(archive: zipfile.ZipFile, names: set[str]) -> str:
    sheets = sorted(n for n in names if re.fullmatch(r"xl/worksheets/sheet\d+\.xml", n))
    if not sheets:
        raise InvalidInput("The XLSX file has no worksheet.")
    return "xl/worksheets/sheet1.xml" if "xl/worksheets/sheet1.xml" in names else sheets[0]


def _shared_strings(archive: zipfile.ZipFile) -> list[str]:
    try:
        root = ET.fromstring(_bounded(archive, "xl/sharedStrings.xml"))
    except ET.ParseError as exc:
        raise InvalidInput("The XLSX shared strings are malformed.") from exc
    return ["".join(t.text or "" for t in si.iterfind(".//m:t", _NS)) for si in root.iterfind("m:si", _NS)]
