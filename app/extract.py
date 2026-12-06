"""Bounded, in-memory extraction for supported source files."""
import csv
import io
import json
from pathlib import Path

from pypdf import PdfReader


MAX_UPLOAD_BYTES = 5 * 1024 * 1024
ALLOWED_EXTENSIONS = {".txt", ".md", ".csv", ".json", ".pdf"}


def extract_source(filename: str, content: bytes) -> tuple[str, str]:
    """Return extracted text and type without persisting uploaded bytes."""
    suffix = Path(filename or "").suffix.lower()
    if suffix not in ALLOWED_EXTENSIONS:
        raise ValueError("Unsupported file type. Upload TXT, Markdown, CSV, JSON, or PDF.")
    if len(content) > MAX_UPLOAD_BYTES:
        raise ValueError("File is larger than the 5 MB upload limit.")
    if not content:
        raise ValueError("The uploaded file is empty.")

    if suffix in {".txt", ".md"}:
        return content.decode("utf-8-sig", errors="replace")[:12000], suffix[1:]

    if suffix == ".csv":
        text = content.decode("utf-8-sig", errors="replace")
        rows = list(csv.reader(io.StringIO(text)))
        if not rows:
            raise ValueError("The CSV file has no rows.")
        trimmed = rows[:31]
        return "\n".join(",".join(cell for cell in row[:12]) for row in trimmed), "csv"

    if suffix == ".json":
        try:
            parsed = json.loads(content.decode("utf-8-sig"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ValueError("The JSON file could not be parsed.") from exc
        return json.dumps(parsed, ensure_ascii=False, indent=2)[:12000], "json"

    try:
        reader = PdfReader(io.BytesIO(content), strict=False)
        pages = [page.extract_text() or "" for page in reader.pages[:30]]
        extracted = "\n\n".join(pages).strip()
    except Exception as exc:
        raise ValueError("The PDF could not be read. It may be encrypted or damaged.") from exc
    if not extracted:
        raise ValueError("No selectable text was found in this PDF. Scanned PDFs need OCR.")
    return extracted[:12000], "pdf"
