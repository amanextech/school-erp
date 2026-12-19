"""Reading an uploaded student file (STU-008): CSV and XLSX, with hard limits and no extra dependency.

The file's type is decided from its bytes, never from its name or declared content type. An XLSX is a ZIP:
it is opened with bounded member count and bounded uncompressed size, only the first worksheet, the shared
strings and the cell styles are read, and nothing is evaluated (a formula cell never yields its cached value: it is
handed on as an unsafe ``=FORMULA`` marker so the row is refused). A CSV must be UTF-8 text.

Every data row keeps its *source* number: the physical line of the CSV record (a quoted field that spans lines
counts them) or the worksheet row number of the XLSX. Blank rows are skipped but never renumber what follows.
Nothing is silently dropped: a CSV record wider than the header, or an XLSX with a value beyond the column limit, is
reported (the caller marks the row; a worksheet beyond the limit is refused whole).

A spreadsheet date is recognised from the cell itself (a numeric cell whose number format is a date format) and is
handed on as ISO text. A plain number is never turned into a date.
"""

from __future__ import annotations

import csv
import io
import re
import zipfile
from datetime import date, timedelta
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
FORMULA_MARKER = "=FORMULA"
# Built-in spreadsheet number formats that show a calendar date (not a time alone).
_BUILTIN_DATE_FORMATS = frozenset({14, 15, 16, 17, 22, *range(27, 32), 36, *range(50, 59)})
_FIRST_SAFE_SERIAL = 61  # before this the 1900 leap-year quirk makes a serial ambiguous
_LAST_SERIAL = 2958465  # 9999-12-31

SourceRow = tuple[int, list[str]]


def detect_format(raw: bytes) -> str:
    if raw[:4] == b"PK\x03\x04":
        return "XLSX"
    if raw[:4] in (b"PK\x05\x06", b"PK\x07\x08") or raw[:2] in (b"MZ", b"\x7fE") or raw[:5] == b"%PDF-":
        raise InvalidInput("Only CSV and XLSX files can be imported.")
    if raw[:8] == b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1":
        raise InvalidInput("Legacy .xls files are not supported; save the file as XLSX or CSV.")
    return "CSV"


def read_table(raw: bytes) -> tuple[str, list[str], list[SourceRow]]:
    """(format, header, [(source row number, cells)]). Raises ``InvalidInput`` for anything unreadable or over a limit.

    A data row has at least as many cells as the header; a wider one is returned as it is so the caller can refuse it.
    """
    if not raw:
        raise InvalidInput("The file is empty.")
    if len(raw) > MAX_BYTES:
        raise InvalidInput(f"The file is larger than {MAX_BYTES // (1024 * 1024)} MiB.")
    fmt = detect_format(raw)
    rows = _read_xlsx(raw) if fmt == "XLSX" else _read_csv(raw)
    rows = [(n, r) for n, r in rows if any(c.strip() for c in r)]
    if not rows:
        raise InvalidInput("The file has no rows.")
    header = [h.strip() for h in rows[0][1]]
    while header and not header[-1]:  # trailing empty header cells are not columns
        header.pop()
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
    return fmt, header, [(n, r + [""] * max(0, width - len(r))) for n, r in data]


def _read_csv(raw: bytes) -> list[SourceRow]:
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
    out: list[SourceRow] = []
    filled = 0
    previous_line = 0
    reader = csv.reader(io.StringIO(text, newline=""), dialect)
    try:
        for row in reader:
            first_line = previous_line + 1  # a record starts on the line after the last line the previous one used
            previous_line = reader.line_num
            cells = [_cell(c) for c in row]
            if any(c.strip() for c in cells):
                filled += 1
                if filled > MAX_ROWS + 1:
                    raise InvalidInput(f"The file has more than {MAX_ROWS} data rows.")
            out.append((first_line, cells))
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


def _read_xlsx(raw: bytes) -> list[SourceRow]:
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
        date_styles = _date_styles(archive) if "xl/styles.xml" in names else frozenset()
        try:
            root = ET.fromstring(_bounded(archive, sheet))
        except ET.ParseError as exc:
            raise InvalidInput("The XLSX worksheet is malformed.") from exc
    rows: list[SourceRow] = []
    previous = 0
    filled = 0
    for row in root.iterfind(".//m:sheetData/m:row", _NS):
        try:
            number = int(row.get("r") or previous + 1)
        except ValueError as exc:
            raise InvalidInput("The XLSX worksheet has an invalid row number.") from exc
        if number <= previous:
            raise InvalidInput("The XLSX worksheet rows are not in order.")
        previous = number
        cells: dict[int, str] = {}
        for c in row.iterfind("m:c", _NS):
            ref = _REF.match(c.get("r", ""))
            if ref is None:
                continue
            index = _col_index(ref.group(1))
            value = _cell(_cell_value(c, shared, date_styles))
            if index >= MAX_COLUMNS:
                if value:  # a value there would be lost: refuse the file instead
                    raise InvalidInput(f"The file has more than {MAX_COLUMNS} columns.")
                continue
            cells[index] = value
        width = max(cells) + 1 if cells else 0
        line = [cells.get(i, "") for i in range(width)]
        if any(v.strip() for v in line):
            filled += 1
            if filled > MAX_ROWS + 1:
                raise InvalidInput(f"The file has more than {MAX_ROWS} data rows.")
        rows.append((number, line))
    return rows


def _cell_value(c, shared: list[str], date_styles: frozenset[int]) -> str:
    if c.find("m:f", _NS) is not None:
        return FORMULA_MARKER  # never evaluated and never trusted: the row is refused where the cell is used
    kind = c.get("t")
    if kind == "inlineStr":
        return "".join(t.text or "" for t in c.iterfind(".//m:t", _NS))
    v = c.find("m:v", _NS)
    value = "" if v is None or v.text is None else v.text
    if kind == "s":
        try:
            return shared[int(value)]
        except (ValueError, IndexError) as exc:
            raise InvalidInput("The XLSX file has an invalid string reference.") from exc
    if kind in (None, "n") and value and _style(c) in date_styles:
        return _serial_to_iso(value)
    return value


def _style(c) -> int:
    try:
        return int(c.get("s") or 0)
    except ValueError:
        return 0


def _serial_to_iso(value: str) -> str:
    """A date-formatted numeric cell as ISO text; ``#INVALID_DATE`` when the number is not a usable date serial."""
    try:
        serial = float(value)
    except ValueError:
        return "#INVALID_DATE"
    whole = int(serial)
    if not (_FIRST_SAFE_SERIAL <= whole <= _LAST_SERIAL):
        return "#INVALID_DATE"
    try:
        return (date(1899, 12, 30) + timedelta(days=whole)).isoformat()
    except OverflowError:
        return "#INVALID_DATE"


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


def _is_date_code(code: str) -> bool:
    plain = re.sub(r'"[^"]*"|\[[^\]]*\]|\\.|_.|\*.', "", code).lower()
    return "y" in plain or "d" in plain


def _date_styles(archive: zipfile.ZipFile) -> frozenset[int]:
    """Indexes of the cell formats (``s`` attribute) whose number format shows a calendar date."""
    try:
        root = ET.fromstring(_bounded(archive, "xl/styles.xml"))
    except ET.ParseError as exc:
        raise InvalidInput("The XLSX styles are malformed.") from exc
    custom = {
        int(n.get("numFmtId", "-1")): n.get("formatCode", "") for n in root.iterfind("m:numFmts/m:numFmt", _NS)
    }
    found: set[int] = set()
    for index, xf in enumerate(root.iterfind("m:cellXfs/m:xf", _NS)):
        try:
            fmt_id = int(xf.get("numFmtId", "0"))
        except ValueError:
            continue
        if fmt_id in _BUILTIN_DATE_FORMATS or (fmt_id in custom and _is_date_code(custom[fmt_id])):
            found.add(index)
    return frozenset(found)
