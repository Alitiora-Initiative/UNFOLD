# UNFOLD document ingestion and provenance

## Supported formats

The extraction service currently accepts TXT, Markdown, CSV, JSON, PDFs with selectable
text, DOCX and XLSX. Legacy XLS, macro-enabled XLSM, executable files, unknown ZIP files
and scanned PDFs without selectable text are not silently accepted.

All uploads are limited to 5 MiB. Extracted content is capped at 12,000 characters.
CSV extraction is bounded by rows and columns. PDF text extraction is bounded by page count.
DOCX/XLSX parsing reads specific members directly from the ZIP archive and never extracts
the uploaded archive to a filesystem directory.

## Office archive boundary

The parser rejects archives with excessive entries, aggregate uncompressed size, large XML
members or extreme compression ratios. It uses a hardened XML parser and does not resolve
external workbook relationships or fetch remote resources. Spreadsheet formulas are
exposed as text with any cached value labelled; the extractor never evaluates formulas,
macros or embedded code. XLSM is not in the allow-list.

## Provenance contract

Every successful extraction produces a server-owned provenance record:

- source filename and detected format
- SHA-256 digest of the original uploaded bytes
- original byte length and extracted character count
- whether extracted text was truncated
- bounded source locators and character ranges

Locators currently include CSV row numbers, PDF page numbers, DOCX paragraph/table-row
numbers and XLSX worksheet names, row numbers and cell references. The model cannot forge
or replace provenance. The API attaches authoritative provenance after schema validation,
then stores it inside the immutable AppDocument version. Refinements carry it forward;
restoring an earlier version creates a new version while retaining the corresponding
source metadata.

The service does not persist raw uploaded bytes. The digest verifies a later re-upload but
does not make the source recoverable.

## Not yet provisioned

Scanned PDF OCR requires a separate resource-limited OCR worker and a durable extraction
job path; it is not invoked inside the FastAPI process. Safe web ingestion requires an
egress-controlled fetch service, DNS/IP rebinding defenses, redirect limits, content
validation and SSRF adversarial tests. Audio transcription also needs a separately
provisioned, bounded worker. Until those services pass their security suites, these
formats remain unsupported.
