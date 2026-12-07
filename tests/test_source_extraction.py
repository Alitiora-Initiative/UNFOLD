import io
import zipfile

import pytest

from app.extract import extract_source_with_provenance, safe_source_filename


WORD_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
SHEET_NS = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
DOC_REL_NS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
PKG_REL_NS = "http://schemas.openxmlformats.org/package/2006/relationships"


def make_zip(parts, compression=zipfile.ZIP_DEFLATED):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", compression=compression) as archive:
        for name, value in parts.items():
            archive.writestr(name, value)
    return buffer.getvalue()


def test_docx_extraction_retains_paragraph_and_table_provenance():
    document = f"""<?xml version="1.0" encoding="UTF-8"?>
    <w:document xmlns:w="{WORD_NS}"><w:body>
      <w:p><w:r><w:t>Quarterly revenue</w:t></w:r></w:p>
      <w:tbl><w:tr>
        <w:tc><w:p><w:r><w:t>Month</w:t></w:r></w:p></w:tc>
        <w:tc><w:p><w:r><w:t>Revenue</w:t></w:r></w:p></w:tc>
      </w:tr></w:tbl>
    </w:body></w:document>"""
    content = make_zip({"word/document.xml": document})
    result = extract_source_with_provenance("finance.docx", content)

    assert result.source_type == "docx"
    assert "Quarterly revenue" in result.text
    assert "Month | Revenue" in result.text
    assert result.provenance["filename"] == "finance.docx"
    assert result.provenance["sha256"]
    assert any("paragraph 1" in item["locator"] for item in result.provenance["segments"])
    assert any("table 1 row 1" in item["locator"] for item in result.provenance["segments"])


def test_xlsx_extraction_resolves_shared_strings_and_preserves_cell_locations():
    workbook = f"""<workbook xmlns="{SHEET_NS}" xmlns:r="{DOC_REL_NS}">
      <sheets><sheet name="Sales" sheetId="1" r:id="rId1"/></sheets>
    </workbook>"""
    relationships = f"""<Relationships xmlns="{PKG_REL_NS}">
      <Relationship Id="rId1" Target="worksheets/sheet1.xml"
       Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet"/>
    </Relationships>"""
    shared = f"""<sst xmlns="{SHEET_NS}">
      <si><t>Month</t></si><si><t>January</t></si><si><t>Revenue</t></si>
    </sst>"""
    sheet = f"""<worksheet xmlns="{SHEET_NS}"><sheetData>
      <row r="1"><c r="A1" t="s"><v>0</v></c><c r="B1" t="s"><v>2</v></c></row>
      <row r="2"><c r="A2" t="s"><v>1</v></c><c r="B2"><v>4200</v></c></row>
    </sheetData></worksheet>"""
    content = make_zip({
        "xl/workbook.xml": workbook,
        "xl/_rels/workbook.xml.rels": relationships,
        "xl/sharedStrings.xml": shared,
        "xl/worksheets/sheet1.xml": sheet,
    })
    result = extract_source_with_provenance("sales.xlsx", content)

    assert result.source_type == "xlsx"
    assert "A1=Month" in result.text
    assert "A2=January" in result.text
    assert "B2=4200" in result.text
    assert any("Sales" in item["locator"] and "row 2" in item["locator"] for item in result.provenance["segments"])


def test_office_parser_rejects_entity_expansion_and_malformed_xml():
    xml = f"""<!DOCTYPE w:document [<!ENTITY boom "expanded">]>
    <w:document xmlns:w="{WORD_NS}"><w:body><w:p><w:r><w:t>&boom;</w:t></w:r></w:p></w:body></w:document>"""
    content = make_zip({"word/document.xml": xml})
    with pytest.raises(ValueError, match="unsafe or malformed XML"):
        extract_source_with_provenance("hostile.docx", content)


def test_office_parser_rejects_high_compression_ratio():
    payload = b"A" * 300_000
    content = make_zip({"word/document.xml": payload.decode("ascii")})
    with pytest.raises(ValueError, match="compression ratio"):
        extract_source_with_provenance("bomb.docx", content)


def test_legacy_excel_and_macro_enabled_workbooks_are_not_claimed_as_xlsx():
    with pytest.raises(ValueError, match="Unsupported file type"):
        extract_source_with_provenance("legacy.xls", b"binary")
    with pytest.raises(ValueError, match="Unsupported file type"):
        extract_source_with_provenance("macro.xlsm", b"binary")


def test_uploaded_filename_is_normalized_before_provenance_storage():
    assert safe_source_filename("../../private/report.docx") == "report.docx"
    assert safe_source_filename(r"C:\\Users\\Alice\\source.xlsx") == "source.xlsx"
    assert safe_source_filename("unsafe" + chr(0) + "name.pdf") == "unsafex00name.pdf"
    assert safe_source_filename("") == "source"
