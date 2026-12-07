"""Bounded, in-memory document extraction with source provenance."""
import csv
import hashlib
import io
import json
import posixpath
from dataclasses import dataclass
from pathlib import Path
import zipfile
import xml.etree.ElementTree as ET

from defusedxml import ElementTree as SafeET
from pypdf import PdfReader


MAX_UPLOAD_BYTES = 5 * 1024 * 1024
MAX_EXTRACTED_CHARS = 12_000
MAX_ARCHIVE_ENTRIES = 512
MAX_ARCHIVE_UNCOMPRESSED_BYTES = 20 * 1024 * 1024
MAX_XML_MEMBER_BYTES = 10 * 1024 * 1024
MAX_ARCHIVE_COMPRESSION_RATIO = 150
MAX_SHEETS = 12
MAX_ROWS_PER_SHEET = 100
MAX_COLUMNS_PER_ROW = 12
ALLOWED_EXTENSIONS = {".txt", ".md", ".csv", ".json", ".pdf", ".docx", ".xlsx"}

WORD_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
SHEET_NS = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
DOC_REL_NS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
PKG_REL_NS = "http://schemas.openxmlformats.org/package/2006/relationships"


@dataclass(frozen=True)
class ExtractionResult:
    text: str
    source_type: str
    provenance: dict


def safe_source_filename(filename: str) -> str:
    """Reduce client-supplied upload metadata to a safe display filename."""
    candidate = (filename or "source").replace("\\", "/")
    basename = Path(candidate).name
    cleaned = "".join(char for char in basename if ord(char) >= 32 and ord(char) != 127)
    return cleaned[:180] or "source"


def _base_provenance(filename: str, source_type: str, content: bytes) -> dict:
    return {
        "filename": safe_source_filename(filename),
        "source_type": source_type,
        "sha256": hashlib.sha256(content).hexdigest(),
        "byte_length": len(content),
        "extracted_characters": 0,
        "truncated": False,
        "segments": [],
    }


def _finish(
    text: str,
    source_type: str,
    provenance: dict,
    *,
    truncated: bool = False,
) -> ExtractionResult:
    cleaned = text[:MAX_EXTRACTED_CHARS]
    provenance["extracted_characters"] = len(cleaned)
    provenance["truncated"] = bool(truncated or len(text) > MAX_EXTRACTED_CHARS)
    provenance["segments"] = [
        {**segment, "end": min(segment["end"], len(cleaned))}
        for segment in provenance["segments"]
        if segment["start"] < len(cleaned)
    ]
    return ExtractionResult(cleaned, source_type, provenance)


def _segment(provenance: dict, locator: str, start: int, end: int) -> None:
    if len(provenance["segments"]) < 128:
        provenance["segments"].append({
            "locator": locator[:180],
            "start": start,
            "end": end,
        })


def _zip_archive(content: bytes) -> zipfile.ZipFile:
    try:
        archive = zipfile.ZipFile(io.BytesIO(content))
        infos = archive.infolist()
        if not infos or len(infos) > MAX_ARCHIVE_ENTRIES:
            archive.close()
            raise ValueError("The Office document contains too many archive entries.")
        total = 0
        for info in infos:
            total += info.file_size
            if info.file_size > MAX_XML_MEMBER_BYTES and info.filename.endswith(".xml"):
                archive.close()
                raise ValueError("The Office document contains an oversized XML part.")
            if info.file_size > 0 and info.compress_size == 0:
                archive.close()
                raise ValueError("The Office document contains an invalid compressed part.")
            ratio = info.file_size / max(1, info.compress_size)
            if ratio > MAX_ARCHIVE_COMPRESSION_RATIO:
                archive.close()
                raise ValueError("The Office document has an unsafe compression ratio.")
        if total > MAX_ARCHIVE_UNCOMPRESSED_BYTES:
            archive.close()
            raise ValueError("The Office document expands beyond the extraction limit.")
        return archive
    except zipfile.BadZipFile as exc:
        raise ValueError("The Office document is not a valid ZIP-based file.") from exc


def _xml_part(archive: zipfile.ZipFile, name: str):
    try:
        info = archive.getinfo(name)
    except KeyError as exc:
        raise ValueError("The Office document is missing a required XML part.") from exc
    if info.file_size > MAX_XML_MEMBER_BYTES:
        raise ValueError("The Office document contains an oversized XML part.")
    try:
        return SafeET.fromstring(archive.read(name))
    except Exception as exc:
        raise ValueError("The Office document contains unsafe or malformed XML.") from exc


def _word_paragraph_text(paragraph) -> str:
    pieces = []
    for node in paragraph.iter():
        if node.tag == f"{{{WORD_NS}}}t" and node.text:
            pieces.append(node.text)
        elif node.tag == f"{{{WORD_NS}}}tab":
            pieces.append("\t")
        elif node.tag == f"{{{WORD_NS}}}br":
            pieces.append("\n")
    return "".join(pieces).strip()


def _extract_docx(filename: str, content: bytes) -> ExtractionResult:
    provenance = _base_provenance(filename, "docx", content)
    with _zip_archive(content) as archive:
        document = _xml_part(archive, "word/document.xml")
    body = document.find(f".//{{{WORD_NS}}}body")
    if body is None:
        raise ValueError("The Word document has no readable document body.")
    output = []
    length = 0
    paragraph_number = 0
    table_number = 0
    for child in list(body):
        if child.tag == f"{{{WORD_NS}}}p":
            paragraph_number += 1
            value = _word_paragraph_text(child)
            locator = f"word/document.xml paragraph {paragraph_number}"
            if value:
                start = length
                output.append(value)
                length += len(value) + 1
                _segment(provenance, locator, start, length - 1)
        elif child.tag == f"{{{WORD_NS}}}tbl":
            table_number += 1
            for row_index, row in enumerate(child.findall(f".//{{{WORD_NS}}}tr"), start=1):
                cells = []
                for cell_index, cell in enumerate(row.findall(f"./{{{WORD_NS}}}tc"), start=1):
                    paragraphs = [
                        _word_paragraph_text(p)
                        for p in cell.findall(f".//{{{WORD_NS}}}p")
                    ]
                    cells.append(" ".join(value for value in paragraphs if value))
                value = " | ".join(cells).strip()
                if value:
                    locator = f"word/document.xml table {table_number} row {row_index}"
                    start = length
                    output.append(value)
                    length += len(value) + 1
                    _segment(provenance, locator, start, length - 1)
        if length > MAX_EXTRACTED_CHARS:
            break
    if not output:
        raise ValueError("No readable paragraphs or table data were found in the Word document.")
    return _finish("\n".join(output), "docx", provenance)


def _shared_strings(archive: zipfile.ZipFile) -> list[str]:
    if "xl/sharedStrings.xml" not in archive.namelist():
        return []
    root = _xml_part(archive, "xl/sharedStrings.xml")
    return [
        "".join(node.text or "" for node in item.iter() if node.tag == f"{{{SHEET_NS}}}t")
        for item in root.findall(f"{{{SHEET_NS}}}si")
    ]


def _cell_value(cell, shared_strings: list[str]) -> str:
    cell_type = cell.attrib.get("t", "")
    formula = cell.find(f"{{{SHEET_NS}}}f")
    value = cell.find(f"{{{SHEET_NS}}}v")
    inline = cell.find(f"{{{SHEET_NS}}}is")
    raw = value.text if value is not None and value.text is not None else ""
    if cell_type == "s" and raw:
        try:
            raw = shared_strings[int(raw)]
        except (ValueError, IndexError) as exc:
            raise ValueError("The spreadsheet refers to an invalid shared string.") from exc
    elif cell_type == "inlineStr" and inline is not None:
        raw = "".join(node.text or "" for node in inline.iter() if node.tag == f"{{{SHEET_NS}}}t")
    elif cell_type == "b":
        raw = "TRUE" if raw == "1" else "FALSE" if raw == "0" else raw
    if formula is not None and formula.text:
        return f"={formula.text}" + (f" [cached: {raw}]" if raw else "")
    return raw


def _extract_xlsx(filename: str, content: bytes) -> ExtractionResult:
    provenance = _base_provenance(filename, "xlsx", content)
    with _zip_archive(content) as archive:
        workbook = _xml_part(archive, "xl/workbook.xml")
        relationships = _xml_part(archive, "xl/_rels/workbook.xml.rels")
        rel_targets = {}
        for relationship in relationships.findall(f"{{{PKG_REL_NS}}}Relationship"):
            if relationship.attrib.get("TargetMode") == "External":
                continue
            rel_id = relationship.attrib.get("Id")
            target = relationship.attrib.get("Target", "")
            if not rel_id or not target:
                continue
            member = target.lstrip("/") if target.startswith("/") else posixpath.normpath(posixpath.join("xl", target))
            if not member.startswith("xl/") or member.startswith("xl/../") or "/../" in member:
                raise ValueError("The spreadsheet contains a worksheet path outside its archive.")
            rel_targets[rel_id] = member
        shared_strings = _shared_strings(archive)
        sheets = workbook.findall(f".//{{{SHEET_NS}}}sheet")
        if not sheets:
            raise ValueError("The spreadsheet has no worksheets.")
        output = []
        length = 0
        cells_seen = 0
        for sheet in sheets[:MAX_SHEETS]:
            sheet_name = sheet.attrib.get("name", "Sheet")[:80]
            rel_id = sheet.attrib.get(f"{{{DOC_REL_NS}}}id")
            member = rel_targets.get(rel_id)
            if not member or member not in archive.namelist():
                raise ValueError("The spreadsheet references a missing worksheet.")
            worksheet = _xml_part(archive, member)
            rows = worksheet.findall(f".//{{{SHEET_NS}}}sheetData/{{{SHEET_NS}}}row")
            for row in rows[:MAX_ROWS_PER_SHEET]:
                row_values = []
                for cell in row.findall(f"{{{SHEET_NS}}}c")[:MAX_COLUMNS_PER_ROW]:
                    cells_seen += 1
                    if cells_seen > 5000:
                        raise ValueError("The spreadsheet exceeds the 5,000-cell extraction limit.")
                    value = _cell_value(cell, shared_strings)
                    if value:
                        row_values.append(f"{cell.attrib.get('r', '?')}={value}")
                if row_values:
                    value = " | ".join(row_values)
                    locator = f"sheet '{sheet_name}' row {row.attrib.get('r', '?')}"
                    start = length
                    output.append(value)
                    length += len(value) + 1
                    _segment(provenance, locator, start, length - 1)
                if length > MAX_EXTRACTED_CHARS:
                    break
            if length > MAX_EXTRACTED_CHARS:
                break
    if not output:
        raise ValueError("No cell values were found in the spreadsheet.")
    return _finish("\n".join(output), "xlsx", provenance)


def extract_source_with_provenance(filename: str, content: bytes) -> ExtractionResult:
    """Extract bounded text and exact source locators without persisting raw bytes."""
    suffix = Path(filename or "").suffix.lower()
    if suffix not in ALLOWED_EXTENSIONS:
        raise ValueError("Unsupported file type. Upload TXT, Markdown, CSV, JSON, PDF, DOCX, or XLSX.")
    if len(content) > MAX_UPLOAD_BYTES:
        raise ValueError("File is larger than the 5 MB upload limit.")
    if not content:
        raise ValueError("The uploaded file is empty.")

    source_type = suffix[1:]
    provenance = _base_provenance(filename, source_type, content)

    if suffix in {".txt", ".md"}:
        text = content.decode("utf-8-sig", errors="replace")
        _segment(provenance, "text lines 1-10000", 0, min(len(text), MAX_EXTRACTED_CHARS))
        return _finish(text, source_type, provenance)

    if suffix == ".csv":
        text = content.decode("utf-8-sig", errors="replace")
        output = []
        reader = csv.reader(io.StringIO(text))
        length = 0
        for row_number, row in enumerate(reader, start=1):
            if row_number > 101:
                break
            value = ",".join(cell for cell in row[:12])
            start = length
            output.append(value)
            length += len(value) + 1
            _segment(provenance, f"CSV row {row_number}", start, length - 1)
            if length > MAX_EXTRACTED_CHARS:
                break
        if not output:
            raise ValueError("The CSV file has no rows.")
        return _finish("\n".join(output), "csv", provenance)

    if suffix == ".json":
        try:
            parsed = json.loads(content.decode("utf-8-sig"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ValueError("The JSON file could not be parsed.") from exc
        text = json.dumps(parsed, ensure_ascii=False, indent=2)
        _segment(provenance, "JSON root ($)", 0, min(len(text), MAX_EXTRACTED_CHARS))
        return _finish(text, "json", provenance)

    if suffix == ".pdf":
        try:
            reader = PdfReader(io.BytesIO(content), strict=False)
            output = []
            length = 0
            for page_number, page in enumerate(reader.pages[:30], start=1):
                value = page.extract_text() or ""
                if value:
                    start = length
                    output.append(value)
                    length += len(value) + 2
                    _segment(provenance, f"PDF page {page_number}", start, length - 2)
                if length > MAX_EXTRACTED_CHARS:
                    break
            extracted = "\n\n".join(output).strip()
        except Exception as exc:
            raise ValueError("The PDF could not be read. It may be encrypted or damaged.") from exc
        if not extracted:
            raise ValueError("No selectable text was found in this PDF. Scanned PDFs need the isolated OCR worker.")
        return _finish(extracted, "pdf", provenance)

    if suffix == ".docx":
        return _extract_docx(filename, content)
    if suffix == ".xlsx":
        return _extract_xlsx(filename, content)
    raise ValueError("No extractor is registered for this file type.")


def extract_source(filename: str, content: bytes) -> tuple[str, str]:
    """Compatibility wrapper for callers that only need text and type."""
    result = extract_source_with_provenance(filename, content)
    return result.text, result.source_type
