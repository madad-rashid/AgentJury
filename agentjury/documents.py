"""Read text, Word (.docx) and PDF files as the text reviewers will see.

Extraction is local. Word files are read with the standard library; PDFs need
the optional ``pypdf`` package. Layout is lost: reviewers see text and simple
tables, never images, charts, comments, headers or footers. ``notes`` says what
was left out so a person does not assume it was reviewed.
"""

from __future__ import annotations

import re
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from xml.etree import ElementTree

MAX_PART_BYTES = 50_000_000
_W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
_FALLBACK = "{http://schemas.openxmlformats.org/markup-compatibility/2006}Fallback"
_SKIP = {_W + "del", _W + "moveFrom", _W + "instrText", _W + "pPr", _W + "rPr", _FALLBACK}
_WRAPPERS = {_W + "sdt", _W + "sdtContent", _W + "customXml", _W + "ins", _W + "moveTo"}
_UNSUPPORTED = {".doc", ".rtf", ".odt", ".xls", ".xlsx", ".ppt", ".pptx"}


class DocumentError(ValueError):
    """A file that cannot be read as text. The message never echoes its content."""


@dataclass
class Document:
    text: str
    notes: list[str] = field(default_factory=list)


def load(path: Path) -> Document:
    suffix = path.suffix.lower()
    if suffix == ".docx":
        return _docx(path)
    if suffix == ".pdf":
        return _pdf(path)
    if suffix in _UNSUPPORTED:
        raise DocumentError(f"{path.name}: {suffix} files are not supported. Save it as .docx, .pdf or plain text.")
    try:
        return Document(path.read_text(encoding="utf-8"))
    except UnicodeDecodeError:
        raise DocumentError(f"{path.name} is not UTF-8 text. Save it as UTF-8, .docx or .pdf.") from None


# -- Word -------------------------------------------------------------------


def _part(archive: zipfile.ZipFile, name: str) -> ElementTree.Element | None:
    try:
        info = archive.getinfo(name)
    except KeyError:
        return None
    if info.file_size > MAX_PART_BYTES:
        raise DocumentError("The Word file is too large to read safely.")
    data = archive.read(info)
    if data[:2] in (b"\xff\xfe", b"\xfe\xff") or b"\x00" in data:
        # Word writes UTF-8. In UTF-16 or UTF-32 the search below would not see a declaration.
        raise DocumentError("The Word file uses a text encoding that Word does not write; it was not read.")
    if b"<!DOCTYPE" in data or b"<!ENTITY" in data:
        raise DocumentError("The Word file contains XML declarations that Word does not write; it was not read.")
    return ElementTree.fromstring(data)


def _inline(node: ElementTree.Element) -> str:
    pieces: list[str] = []
    for child in node:
        if child.tag in _SKIP:
            continue
        if child.tag == _W + "t":
            pieces.append(child.text or "")
        elif child.tag == _W + "tab":
            pieces.append("\t")
        elif child.tag in (_W + "br", _W + "cr"):
            pieces.append("\n")
        elif child.tag == _W + "noBreakHyphen":
            pieces.append("-")
        elif child.tag == _W + "footnoteReference":
            pieces.append(f"[note {child.get(_W + 'id')}]")
        elif child.tag == _W + "endnoteReference":
            pieces.append(f"[endnote {child.get(_W + 'id')}]")
        elif child.tag == _W + "p":  # a text box nested in a paragraph
            pieces.append("\n" + _inline(child) + "\n")
        else:
            pieces.append(_inline(child))
    return "".join(pieces)


def _paragraph(node: ElementTree.Element) -> str:
    text = _inline(node).strip()
    if not text:
        return ""
    style = node.find(f"{_W}pPr/{_W}pStyle")
    name = (style.get(_W + "val") or "") if style is not None else ""
    heading = re.fullmatch(r"[Hh]eading\s?([1-6])", name)
    if heading:
        return "#" * int(heading.group(1)) + " " + text
    if name == "Title":
        return "# " + text
    if node.find(f"{_W}pPr/{_W}numPr") is not None or name.startswith("List"):
        return "- " + text
    return text


def _children(parent: ElementTree.Element, tag: str) -> list[ElementTree.Element]:
    """Direct rows or cells, looking through content controls but not nested tables."""
    found: list[ElementTree.Element] = []
    for child in parent:
        if child.tag == _W + tag:
            found.append(child)
        elif child.tag in _WRAPPERS:
            found += _children(child, tag)
    return found


def _table(node: ElementTree.Element) -> str:
    lines: list[str] = []
    for row in _children(node, "tr"):
        cells: list[str] = []
        for cell in _children(row, "tc"):
            cells.append(" ".join(" ".join(_blocks(cell)).split()).replace("|", "\\|"))
            span = cell.find(f"{_W}tcPr/{_W}gridSpan")
            width = span.get(_W + "val", "1") if span is not None else "1"
            cells += [""] * (min(int(width), 100) - 1 if width.isdigit() else 0)
        if cells:
            lines.append("| " + " | ".join(cells) + " |")
            if len(lines) == 1:
                lines.append("|" + " --- |" * len(cells))
    return "\n".join(lines)


def _blocks(node: ElementTree.Element) -> list[str]:
    blocks: list[str] = []
    for child in node:
        if child.tag == _W + "p":
            blocks.append(_paragraph(child))
        elif child.tag == _W + "tbl":
            blocks.append(_table(child))
        elif child.tag in _WRAPPERS:
            blocks += _blocks(child)
    return [block for block in blocks if block]


def _docx(path: Path) -> Document:
    try:
        with zipfile.ZipFile(path) as archive:
            root = _part(archive, "word/document.xml")
            if root is None:
                raise DocumentError(f"{path.name} is not a readable Word document.")
            body = root.find(_W + "body")
            blocks = _blocks(body) if body is not None else []
            for name, kind, label in (("word/footnotes.xml", "footnote", "note"),
                                      ("word/endnotes.xml", "endnote", "endnote")):
                notes_root = _part(archive, name)
                for item in (notes_root if notes_root is not None else []):
                    if item.tag == _W + kind and item.get(_W + "type") is None:
                        blocks.append(f"[{label} {item.get(_W + 'id')}] " + " ".join(_blocks(item)))
            names = archive.namelist()
    except (zipfile.BadZipFile, ElementTree.ParseError, RuntimeError, NotImplementedError):
        raise DocumentError(f"{path.name} is not a readable Word document (it may be damaged or "
                            "password-protected).") from None
    text = "\n\n".join(blocks)
    if not text.strip():
        raise DocumentError(f"{path.name} contains no readable text.")
    notes = ["read as text from Word; headers, footers, comments and automatic numbering are not included"]
    pictures = sum(1 for name in names if name.startswith(("word/media/", "word/charts/chart")))
    if pictures:
        notes.append(f"{pictures} image(s) or chart(s) are not reviewed")
    if any(root.find(f".//{_W}{tag}") is not None for tag in ("del", "ins", "moveFrom")):
        notes.append("tracked changes are read as if accepted")
    return Document(text, notes)


# -- PDF --------------------------------------------------------------------


def _pdf(path: Path) -> Document:
    try:
        from pypdf import PdfReader
    except ImportError:
        raise DocumentError('Reading PDFs needs an extra package. Run: pip install "agentjury[documents]"') from None
    try:
        reader = PdfReader(path)
        if reader.is_encrypted and not reader.decrypt(""):
            raise DocumentError(f"{path.name} is password-protected.")
        pages = [(page.extract_text() or "").strip() for page in reader.pages]
    except (DocumentError, OSError):
        raise
    except Exception:  # noqa: BLE001 - malformed PDFs fail in many ways
        raise DocumentError(f"{path.name} is not a readable PDF.") from None
    empty = [str(number) for number, text in enumerate(pages, 1) if not text]
    if len(empty) == len(pages):
        raise DocumentError(f"{path.name} contains no readable text. It may be a scan; run text recognition first.")
    notes = ["read as text from PDF; images, charts and layout are not included, and table columns may be lost"]
    if empty:
        shown = ", ".join(empty[:10]) + (", …" if len(empty) > 10 else "")
        notes.append(f"no text was found on page(s) {shown}, so they are not reviewed")
    return Document("\n\n".join(f"[page {number}]\n{text}" for number, text in enumerate(pages, 1) if text), notes)
