"""Hardened CSV and Excel (.xlsx) parser for institutional bulk imports."""

from __future__ import annotations

import csv
import io
import os
import re
import zipfile
from dataclasses import dataclass
from typing import Literal

import openpyxl

from app.core.errors import BadRequestError

FileFormat = Literal["csv", "xlsx"]

ALLOWED_HEADERS: frozenset[str] = frozenset(
    {
        "full_name",
        "email",
        "phone",
        "institutional_identifier",
        "department_code",
        "graduation_year",
        "account_type",
        "role_code",
    }
)
REQUIRED_HEADERS: frozenset[str] = frozenset({"full_name", "email"})
FORBIDDEN_HEADERS: frozenset[str] = frozenset(
    {
        "password",
        "password_hash",
        "passwd",
        "pwd",
        "pass",
        "access_token",
        "refresh_token",
        "activation_token",
        "reset_token",
        "token",
        "secret",
        "tenant_id",
        "college_id",
        "university_id",
    }
)

_MAX_ZIP_ENTRIES = 100
_MAX_COMPRESSION_RATIO = 100.0
_XLSX_MAGIC = b"PK\x03\x04"
_FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")
_SAFE_FILENAME_RE = re.compile(r"[^a-zA-Z0-9._-]+")


@dataclass(frozen=True, slots=True)
class ParsedImportRow:
    row_number: int  # 1-indexed spreadsheet row (>= 2)
    values: dict[str, str]
    formula_rejected_columns: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class ParsedImportFile:
    sanitized_filename: str
    file_format: FileFormat
    headers: tuple[str, ...]
    rows: tuple[ParsedImportRow, ...]


def sanitize_filename(filename: str | None) -> str:
    """Strip directory traversal components and return a safe display basename."""
    raw = (filename or "import.csv").replace("\\", "/")
    base = os.path.basename(raw).strip()
    if not base or base in {".", ".."}:
        base = "import.csv"
    cleaned = _SAFE_FILENAME_RE.sub("_", base)
    return cleaned[:255] or "import.csv"


def _detect_format(filename: str) -> FileFormat:
    lower = filename.lower()
    if lower.endswith(".csv"):
        return "csv"
    if lower.endswith(".xlsx"):
        return "xlsx"
    raise BadRequestError(
        "Unsupported file format. Only '.csv' and '.xlsx' files are accepted.",
        code="UNSUPPORTED_IMPORT_FORMAT",
    )


def _normalize_header(raw: object) -> str:
    return str(raw or "").strip().lower().replace(" ", "_").replace("-", "_")


def _validate_headers(raw_headers: list[str]) -> tuple[str, ...]:
    normalized = [_normalize_header(h) for h in raw_headers]
    if not normalized or all(not h for h in normalized):
        raise BadRequestError("Import file contains no header row.", code="EMPTY_IMPORT_FILE")
    if len(set(normalized)) != len(normalized):
        raise BadRequestError(
            "Import file contains duplicate column headers.",
            code="DUPLICATE_IMPORT_HEADERS",
        )
    forbidden_found = sorted(set(normalized) & FORBIDDEN_HEADERS)
    if forbidden_found:
        raise BadRequestError(
            "Import file contains forbidden columns.",
            code="FORBIDDEN_IMPORT_COLUMNS",
            details={"columns": forbidden_found},
        )
    unknown = sorted(h for h in normalized if h and h not in ALLOWED_HEADERS)
    if unknown:
        raise BadRequestError(
            "Import file contains unexpected columns.",
            code="UNKNOWN_IMPORT_COLUMNS",
            details={"columns": unknown},
        )
    missing = sorted(REQUIRED_HEADERS - set(normalized))
    if missing:
        raise BadRequestError(
            "Import file is missing required columns.",
            code="MISSING_IMPORT_COLUMNS",
            details={"columns": missing},
        )
    return tuple(normalized)


def _is_formula_cell(value: str, *, field_name: str) -> bool:
    if not value:
        return False
    # Allow leading '+' only for numeric phone numbers (e.g., +91...)
    if field_name == "phone" and value.startswith("+") and value[1:].replace(" ", "").isdigit():
        return False
    return value.startswith(_FORMULA_PREFIXES)


def _normalize_row(
    row_number: int,
    headers: tuple[str, ...],
    raw_cells: list[object],
) -> ParsedImportRow | None:
    values: dict[str, str] = {}
    flagged: list[str] = []
    has_any_content = False

    for idx, header in enumerate(headers):
        if not header:
            continue
        cell_val = raw_cells[idx] if idx < len(raw_cells) else None
        text_val = "" if cell_val is None else str(cell_val).strip()
        if text_val:
            has_any_content = True
        if _is_formula_cell(text_val, field_name=header):
            flagged.append(header)
        values[header] = text_val

    if not has_any_content:
        return None
    return ParsedImportRow(
        row_number=row_number,
        values=values,
        formula_rejected_columns=tuple(flagged),
    )


def _parse_csv(
    content: bytes, *, max_rows: int
) -> tuple[tuple[str, ...], tuple[ParsedImportRow, ...]]:
    if b"\x00" in content:
        raise BadRequestError("Malformed CSV file (null bytes detected).", code="MALFORMED_IMPORT")
    try:
        decoded = content.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise BadRequestError(
            "CSV file must be valid UTF-8 text.", code="MALFORMED_IMPORT"
        ) from exc

    reader = csv.reader(io.StringIO(decoded, newline=""))
    try:
        raw_header = next(reader)
    except StopIteration as exc:
        raise BadRequestError("CSV file is empty.", code="EMPTY_IMPORT_FILE") from exc

    headers = _validate_headers(raw_header)
    parsed_rows: list[ParsedImportRow] = []
    for row_idx, raw_row in enumerate(reader, start=2):
        row = _normalize_row(row_idx, headers, list(raw_row))
        if row is None:
            continue
        parsed_rows.append(row)
        if len(parsed_rows) > max_rows:
            raise BadRequestError(
                f"Import file exceeds maximum allowed row count ({max_rows}).",
                code="IMPORT_ROW_LIMIT_EXCEEDED",
            )
    if not parsed_rows:
        raise BadRequestError("Import file contains no data rows.", code="EMPTY_IMPORT_FILE")
    return headers, tuple(parsed_rows)


def _validate_xlsx_zip_safety(content: bytes, *, max_uncompressed_bytes: int) -> None:
    if not content.startswith(_XLSX_MAGIC):
        raise BadRequestError(
            "File content is not a valid .xlsx workbook.", code="MALFORMED_IMPORT"
        )
    try:
        with zipfile.ZipFile(io.BytesIO(content)) as zf:
            infos = zf.infolist()
            if len(infos) > _MAX_ZIP_ENTRIES:
                raise BadRequestError(
                    "Workbook exceeds safe internal entry limit.", code="UNSAFE_IMPORT_WORKBOOK"
                )
            total_uncompressed = 0
            total_compressed = 0
            for info in infos:
                name_lower = info.filename.lower()
                if ".." in name_lower or name_lower.startswith("/"):
                    raise BadRequestError(
                        "Workbook contains unsafe archive paths.", code="UNSAFE_IMPORT_WORKBOOK"
                    )
                if "vbaproject.bin" in name_lower:
                    raise BadRequestError(
                        "Macro-enabled workbooks are not permitted.",
                        code="UNSAFE_IMPORT_WORKBOOK",
                    )
                total_uncompressed += info.file_size
                total_compressed += max(info.compress_size, 1)
            if total_uncompressed > max_uncompressed_bytes:
                raise BadRequestError(
                    "Workbook uncompressed size exceeds safety limit.",
                    code="UNSAFE_IMPORT_WORKBOOK",
                )
            if (total_uncompressed / max(total_compressed, 1)) > _MAX_COMPRESSION_RATIO:
                raise BadRequestError(
                    "Workbook compression ratio exceeds safety limit.",
                    code="UNSAFE_IMPORT_WORKBOOK",
                )
    except zipfile.BadZipFile as exc:
        raise BadRequestError(
            "Malformed or corrupted .xlsx workbook.", code="MALFORMED_IMPORT"
        ) from exc


def _parse_xlsx(
    content: bytes,
    *,
    max_rows: int,
    max_uncompressed_bytes: int,
) -> tuple[tuple[str, ...], tuple[ParsedImportRow, ...]]:
    _validate_xlsx_zip_safety(content, max_uncompressed_bytes=max_uncompressed_bytes)
    try:
        wb = openpyxl.load_workbook(io.BytesIO(content), read_only=True, data_only=True)
    except Exception as exc:
        raise BadRequestError(
            "Unable to read .xlsx workbook.", code="MALFORMED_IMPORT"
        ) from exc

    try:
        ws = wb.active
        if ws is None:
            raise BadRequestError("Workbook contains no active sheet.", code="EMPTY_IMPORT_FILE")
        row_iter = ws.iter_rows(values_only=True)
        try:
            raw_header_tuple = next(row_iter)
        except StopIteration as exc:
            raise BadRequestError("Workbook is empty.", code="EMPTY_IMPORT_FILE") from exc
        headers = _validate_headers([str(h or "") for h in raw_header_tuple])

        parsed_rows: list[ParsedImportRow] = []
        for row_idx, raw_row_tuple in enumerate(row_iter, start=2):
            row = _normalize_row(row_idx, headers, list(raw_row_tuple))
            if row is None:
                continue
            parsed_rows.append(row)
            if len(parsed_rows) > max_rows:
                raise BadRequestError(
                    f"Import file exceeds maximum allowed row count ({max_rows}).",
                    code="IMPORT_ROW_LIMIT_EXCEEDED",
                )
        if not parsed_rows:
            raise BadRequestError("Workbook contains no data rows.", code="EMPTY_IMPORT_FILE")
        return headers, tuple(parsed_rows)
    finally:
        wb.close()


def parse_import_file(
    *,
    filename: str | None,
    content: bytes,
    max_file_bytes: int,
    max_rows: int,
    max_uncompressed_bytes: int,
) -> ParsedImportFile:
    """Validate and parse an uploaded CSV or XLSX file entirely in memory."""
    safe_name = sanitize_filename(filename)
    file_format = _detect_format(safe_name)
    if not content:
        raise BadRequestError("Import file is empty.", code="EMPTY_IMPORT_FILE")
    if len(content) > max_file_bytes:
        raise BadRequestError(
            f"Import file exceeds maximum allowed size ({max_file_bytes} bytes).",
            code="IMPORT_FILE_TOO_LARGE",
        )
    if file_format == "csv":
        headers, rows = _parse_csv(content, max_rows=max_rows)
    else:
        headers, rows = _parse_xlsx(
            content, max_rows=max_rows, max_uncompressed_bytes=max_uncompressed_bytes
        )
    return ParsedImportFile(
        sanitized_filename=safe_name,
        file_format=file_format,
        headers=headers,
        rows=rows,
    )
