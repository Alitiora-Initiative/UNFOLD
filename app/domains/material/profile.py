"""Profile caller-supplied text. This does not call a model or save a workspace."""
from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass

from app.core.result import Failure, Result, failure, success

MAX_CHARS = 400_000
MAX_ROWS = 5_000
MAX_COLUMNS = 32
_INTEGER = re.compile(r"^-?(?:0|[1-9]\d*)$")


@dataclass(frozen=True, slots=True)
class ColumnProfile:
    name: str
    kind: str


@dataclass(frozen=True, slots=True)
class MaterialProfile:
    kind: str
    characters: int
    line_count: int
    sha256: str
    columns: tuple[ColumnProfile, ...]
    row_count: int


def profile_material(text: str) -> Result[MaterialProfile]:
    """Classify text the caller already holds and measure its table, if any."""
    if not isinstance(text, str):
        return failure("MATERIAL_TYPE", "Material must be text.")
    if text == "":
        return failure("EMPTY_MATERIAL", "Material is empty.")
    if "\x00" in text:
        return failure("BINARY_MATERIAL", "Material contains a NUL byte.")
    if len(text) > MAX_CHARS:
        return failure("MATERIAL_TOO_LARGE", "Material exceeds the character cap.", details={"characters": len(text)})
    if text.strip() == "":
        return failure("EMPTY_MATERIAL", "Material is only whitespace.")
    normalized = text.replace("\r\n", "\n").replace("\r", "\n")
    digest = hashlib.sha256(text.encode("utf-8")).hexdigest()
    line_count = len(normalized.split("\n"))
    if _looks_like_json(normalized.strip()):
        try:
            parsed = json.loads(normalized.strip())
        except json.JSONDecodeError as exc:
            return failure("JSON_INVALID", "JSON did not parse.", details={"reason": exc.msg})
        entries = len(parsed) if isinstance(parsed, (dict, list)) else 1
        return success(MaterialProfile("json", len(text), line_count, digest, (), entries))
    built = _build_table(normalized)
    if isinstance(built, Failure):
        return built
    if built is None:
        kind = "markdown" if re.search(r"(?m)^#{1,6}\s", normalized) else "prose"
        return success(MaterialProfile(kind, len(text), line_count, digest, (), 0))
    kind, columns, row_count = built
    return success(MaterialProfile(kind, len(text), line_count, digest, columns, row_count))


def split_csv_record(record: str) -> Result[tuple[str, ...]]:
    """Split one CSV record. Quotes and doubled quotes follow RFC 4180."""
    fields: list[str] = []
    current: list[str] = []
    quoted = False
    index = 0
    while index < len(record):
        character = record[index]
        if quoted:
            if character == '"':
                if index + 1 < len(record) and record[index + 1] == '"':
                    current.append('"')
                    index += 2
                    continue
                quoted = False
            else:
                current.append(character)
            index += 1
            continue
        if character == '"':
            quoted = True
        elif character == ",":
            fields.append("".join(current))
            current = []
        else:
            current.append(character)
        index += 1
    if quoted:
        return failure("CSV_UNTERMINATED_QUOTE", "CSV record has an unterminated quote.")
    fields.append("".join(current))
    return success(tuple(fields))


def _looks_like_json(text: str) -> bool:
    return (text.startswith("{") and text.endswith("}")) or (text.startswith("[") and text.endswith("]"))


def _build_table(text: str) -> tuple[str, tuple[ColumnProfile, ...], int] | Failure | None:
    lines = [line for line in text.split("\n") if line.strip() != ""]
    if len(lines) < 2:
        return None
    sample = lines[:20]
    if all("\t" in line and line.count("\t") == sample[0].count("\t") and '"' not in line for line in sample):
        return _finish("tsv", [line.split("\t") for line in lines])
    sample_rows: list[tuple[str, ...]] = []
    for line in sample:
        parsed = split_csv_record(line)
        if isinstance(parsed, Failure):
            return None
        sample_rows.append(parsed.value)
    width = len(sample_rows[0])
    if width < 2 or any(len(row) != width for row in sample_rows):
        return None
    rows: list[list[str]] = []
    for line in lines:
        parsed = split_csv_record(line)
        if isinstance(parsed, Failure):
            return parsed
        rows.append(list(parsed.value))
    return _finish("csv", rows)


def _finish(kind: str, rows: list[list[str]]) -> tuple[str, tuple[ColumnProfile, ...], int] | Failure:
    if len(rows) < 2:
        return failure("TABLE_SHAPE", "A table needs a header and at least one row.")
    header = [cell.strip() for cell in rows[0]]
    if any(name == "" for name in header) or len(header) != len(set(header)):
        return failure("CSV_BAD_HEADER", "Header names must be unique and non-empty.")
    if len(header) > MAX_COLUMNS:
        return failure("TABLE_TOO_WIDE", "The table exceeds the column cap.", details={"columns": len(header)})
    body = rows[1:]
    if len(body) > MAX_ROWS:
        return failure("TABLE_TOO_TALL", "The table exceeds the row cap.", details={"rows": len(body)})
    for line_number, row in enumerate(body, start=2):
        if len(row) != len(header):
            return failure("CSV_FIELD_COUNT", "A row does not match the header.", details={"line": line_number})
    columns: list[ColumnProfile] = []
    for column_index, name in enumerate(header):
        integer = all(row[column_index].strip() == "" or _INTEGER.fullmatch(row[column_index].strip()) for row in body)
        columns.append(ColumnProfile(name, "integer" if integer else "text"))
    return kind, tuple(columns), len(body)
