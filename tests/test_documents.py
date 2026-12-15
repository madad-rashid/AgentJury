"""Word and PDF files are read as text, and what is left out is said."""

import zipfile

import pytest

from agentjury import cli
from agentjury.documents import DocumentError, load

NS = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'


def docx(path, body, **parts):
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("word/document.xml", f"<w:document {NS}><w:body>{body}</w:body></w:document>")
        for name, content in parts.items():
            archive.writestr(name.replace("__", "/"), content)
    return path


def p(text, style=""):
    props = f'<w:pPr><w:pStyle w:val="{style}"/></w:pPr>' if style else ""
    return f"<w:p>{props}<w:r><w:t>{text}</w:t></w:r></w:p>"


def test_word_headings_lists_tables_and_split_runs(tmp_path):
    cell = "<w:tc>{}</w:tc>"
    table = "<w:tbl>" + "".join(
        "<w:tr>" + "".join(cell.format(p(value)) for value in row) + "</w:tr>"
        for row in (("Item", "Fee"), ("A|B", "10"))) + "</w:tbl>"
    body = (p("Title text", "Title") + p("Part", "Heading2") + p("Point", "ListBullet")
            + "<w:p><w:r><w:t>Fees are </w:t></w:r><w:r><w:t>10.</w:t></w:r></w:p>" + table)
    document = load(docx(tmp_path / "a.docx", body))
    assert document.text == ("# Title text\n\n## Part\n\n- Point\n\nFees are 10.\n\n"
                             "| Item | Fee |\n| --- | --- |\n| A\\|B | 10 |")
    assert "comments" in document.notes[0]


def test_word_deleted_text_is_skipped_and_gaps_are_reported(tmp_path):
    body = ("<w:p><w:del><w:r><w:delText>old</w:delText><w:t>gone</w:t></w:r></w:del>"
            "<w:ins><w:r><w:t>new</w:t></w:r></w:ins>"
            '<w:r><w:footnoteReference w:id="2"/></w:r></w:p>')
    notes = f'<w:footnotes {NS}><w:footnote w:id="0" w:type="separator"/><w:footnote w:id="2">{p("Source: X")}</w:footnote></w:footnotes>'
    document = load(docx(tmp_path / "a.docx", body, **{"word/footnotes.xml": notes,
                                                                "word/media/image1.png": "x"}))
    assert document.text == "new[note 2]\n\n[note 2] Source: X"
    assert any("1 image" in note for note in document.notes) and any("tracked" in note for note in document.notes)


@pytest.mark.parametrize("make,message", [
    (lambda f: f.write_bytes(b"not a zip"), "not a readable Word"),
    (lambda f: docx(f, ""), "no readable text"),
])
def test_bad_word_files_give_a_clear_error(tmp_path, make, message):
    path = tmp_path / "a.docx"
    make(path)
    with pytest.raises(DocumentError, match=message):
        load(path)


def test_word_file_with_entity_declarations_is_refused(tmp_path):
    path = tmp_path / "a.docx"
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("word/document.xml", '<!DOCTYPE x [<!ENTITY a "b">]><x>&a;</x>')
    with pytest.raises(DocumentError, match="declarations"):
        load(path)


def pdf(path, text):
    stream = f"BT /F1 12 Tf 72 720 Td ({text}) Tj ET".encode() if text else b""
    objects = [b"<< /Type /Catalog /Pages 2 0 R >>", b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
               b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R "
               b"/Resources << /Font << /F1 5 0 R >> >> >>",
               b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream",
               b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    data, offsets = b"%PDF-1.4\n", []
    for number, item in enumerate(objects, 1):
        offsets.append(len(data))
        data += b"%d 0 obj\n" % number + item + b"\nendobj\n"
    start = len(data)
    data += b"xref\n0 6\n0000000000 65535 f \n" + b"".join(b"%010d 00000 n \n" % o for o in offsets)
    path.write_bytes(data + b"trailer << /Size 6 /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % start)
    return path


def test_pdf_text_and_scans(tmp_path):
    pytest.importorskip("pypdf")
    document = load(pdf(tmp_path / "a.pdf", "Fees are 10."))
    assert document.text == "[page 1]\nFees are 10." and "PDF" in document.notes[0]
    with pytest.raises(DocumentError, match="scan"):
        load(pdf(tmp_path / "scan.pdf", ""))
    (tmp_path / "bad.pdf").write_bytes(b"nope")
    with pytest.raises(DocumentError, match="not a readable PDF"):
        load(tmp_path / "bad.pdf")


def test_unsupported_and_non_utf8_files(tmp_path):
    (tmp_path / "a.xlsx").write_bytes(b"x")
    (tmp_path / "a.txt").write_bytes(b"\xff\xfe\x00")
    for name, message in (("a.xlsx", "not supported"), ("a.txt", "not UTF-8")):
        with pytest.raises(DocumentError, match=message):
            load(tmp_path / name)


def test_cli_reads_word_and_says_what_is_missing(tmp_path, capsys):
    assert cli.main(["check", str(docx(tmp_path / "a.docx", p("2 + 2 = 5")))]) == 1
    captured = capsys.readouterr()
    assert "works out to 4" in captured.out and "a.docx: read as text from Word" in captured.err
    with pytest.raises(SystemExit, match="Cannot read"):
        cli.main(["check", str(tmp_path / "missing.md")])


@pytest.mark.parametrize("encoding", ["utf-16", "utf-16-le", "utf-16-be", "utf-32"])
def test_word_file_in_an_encoding_that_hides_declarations_is_refused(tmp_path, encoding):
    path = tmp_path / "a.docx"
    xml = '<?xml version="1.0" encoding="UTF-16"?><!DOCTYPE x [<!ENTITY a "b">]><x>&a;</x>'
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("word/document.xml", xml.encode(encoding))
    with pytest.raises(DocumentError, match="encoding"):
        load(path)
