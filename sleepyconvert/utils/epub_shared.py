"""Shared helpers for EPUB (and plain-text) document conversions.

Every document format is funneled through one intermediate representation,
``HtmlDocument`` (a title plus ordered HTML sections). Readers turn a source file
into an ``HtmlDocument``; writers turn an ``HtmlDocument`` into a target file. Any
doc-category pair can therefore be converted as ``read -> HtmlDocument -> write``.

The EPUB writer emits an EPUB 3 package (with an EPUB 2 ``toc.ncx`` fallback so
older e-readers such as stock Kobo firmware get a table of contents), embedding
local images referenced by the source and splitting the book into chapters at
top-level headings.
"""

from __future__ import annotations

import base64
import mimetypes
import posixpath
import re
import uuid
import zipfile
from dataclasses import dataclass, field
from datetime import datetime, timezone
from html import escape
from io import BytesIO
from pathlib import Path
from urllib.parse import unquote, urlsplit
from xml.etree import ElementTree

from bs4 import BeautifulSoup, NavigableString, Tag
from markdown import markdown
from markdownify import markdownify
from PIL import Image

from sleepyconvert.utils.doc_shared import (
    extractTextFromHtml,
)
from sleepyconvert.utils.pdf_render import writePdfFromHtml

MARKDOWN_EXTENSIONS = ["extra", "sane_lists", "toc"]
PDF_PAGES_PER_SECTION = 10

# Tags kept when sanitizing HTML for the EPUB; any other tag is unwrapped (its
# children are kept) and tags in ``_DROPPED_TAGS`` are removed with their content.
_ALLOWED_TAGS = frozenset(
    {
        "a", "abbr", "b", "blockquote", "br", "caption", "cite", "code", "dd", "del", "dfn",
        "div", "dl", "dt", "em", "figcaption", "figure", "h1", "h2", "h3", "h4", "h5", "h6",
        "hr", "i", "img", "ins", "kbd", "li", "mark", "ol", "p", "pre", "q", "s", "samp",
        "section", "small", "span", "strong", "sub", "sup", "table", "tbody", "td", "tfoot",
        "th", "thead", "tr", "u", "ul", "var",
    }
)  # fmt: skip
_DROPPED_TAGS = frozenset(
    {
        "audio", "button", "canvas", "embed", "form", "head", "iframe", "input", "link",
        "map", "math", "meta", "nav", "noscript", "object", "script", "select", "source",
        "style", "svg", "template", "textarea", "title", "video",
    }
)  # fmt: skip
_ALLOWED_ATTRIBUTES = frozenset(
    {"alt", "colspan", "href", "id", "lang", "rowspan", "src", "start", "title"}
)
_CONTAINER_TAGS = frozenset({"article", "body", "div", "main", "section"})
_NATIVE_IMAGE_TYPES = {
    ".gif": "image/gif",
    ".jpeg": "image/jpeg",
    ".jpg": "image/jpeg",
    ".png": "image/png",
    ".svg": "image/svg+xml",
}
_FIXED_ZIP_TIME = (1980, 1, 1, 0, 0, 0)

EPUB_STYLESHEET = """\
body { font-family: serif; line-height: 1.45; margin: 0 0.4em; }
h1, h2, h3, h4, h5, h6 { font-family: sans-serif; line-height: 1.2; page-break-after: avoid; }
pre { font-family: monospace; font-size: 0.85em; white-space: pre-wrap; word-wrap: break-word; }
code { font-family: monospace; font-size: 0.9em; }
blockquote { margin: 1em 1.5em; font-style: italic; }
table { border-collapse: collapse; margin: 1em 0; }
th, td { border: 1px solid #555; padding: 0.2em 0.4em; }
img { max-width: 100%; height: auto; }
"""


@dataclass(frozen=True)
class DocSection:
    """One chapter of an ``HtmlDocument``.

    Parameters:
        title: The chapter title used in the table of contents.
        body_html: The chapter's HTML body fragment.
    """

    title: str
    body_html: str


@dataclass(frozen=True)
class HtmlDocument:
    """Format-neutral intermediate representation of a document.

    Parameters:
        title: The document title.
        sections: The ordered chapters of the document.
        base_dir: Directory that relative resource paths (e.g. images) resolve
            against, or ``None`` when the document has no local resources.
        modified: The source's last-modified time, recorded in EPUB metadata.
    """

    title: str
    sections: tuple[DocSection, ...]
    base_dir: Path | None = None
    modified: datetime = field(default_factory=lambda: datetime.now(timezone.utc))

    def toHtml(self) -> str:
        """Join every section into one HTML body fragment.

        Returns:
            The concatenated HTML of all sections.
        """

        return "\n".join(section.body_html for section in self.sections)


@dataclass
class _EpubImages:
    """Registry of images embedded into an EPUB being written.

    Parameters:
        items: Mapping of in-book href to ``(media_type, bytes)``.
        by_source: Mapping of a source key (path or data URI) to its in-book href.
    """

    items: dict[str, tuple[str, bytes]] = field(default_factory=dict)
    by_source: dict[str, str] = field(default_factory=dict)

    def add(self, source_key: str, suffix: str, data: bytes) -> str | None:
        """Register an image, converting formats e-readers may not support to PNG.

        Parameters:
            source_key: A key identifying the source, used to de-duplicate.
            suffix: The source's lowercase file suffix (e.g. ``.png``).
            data: The raw image bytes.

        Returns:
            The in-book href of the image, or ``None`` when it cannot be decoded.
        """

        if source_key in self.by_source:
            return self.by_source[source_key]

        media_type = _NATIVE_IMAGE_TYPES.get(suffix)
        if media_type is None:
            try:
                with Image.open(BytesIO(data)) as image:
                    buffer = BytesIO()
                    image.convert("RGBA").save(buffer, format="PNG")
            except Exception:
                return None
            data, suffix, media_type = buffer.getvalue(), ".png", "image/png"

        href = f"images/img{len(self.items) + 1}{'.jpg' if suffix == '.jpeg' else suffix}"
        self.items[href] = (media_type, data)
        self.by_source[source_key] = href
        return href


# --------------------------------------------------------------------------- #
# Generic conversion entry points
# --------------------------------------------------------------------------- #


def convertViaHtmlDocument(input_path: Path, output_path: Path) -> None:
    """Convert between any two document formats via ``HtmlDocument``.

    Parameters:
        input_path: The source document path (md, html, txt, pdf or epub).
        output_path: The destination document path (md, html, txt, pdf or epub).

    Returns:
        None.
    """

    writeDocument(document=readDocument(input_path), output_path=output_path)


def readDocument(input_path: Path) -> HtmlDocument:
    """Read any supported document file into an ``HtmlDocument``.

    Parameters:
        input_path: The source document path.

    Returns:
        The parsed document.
    """

    modified = datetime.fromtimestamp(input_path.stat().st_mtime, tz=timezone.utc)
    fallback_title = input_path.stem

    match input_path.suffix.lower():
        case ".md":
            body_html = markdown(_readText(input_path), extensions=MARKDOWN_EXTENSIONS)
            title = _firstHeadingText(body_html) or fallback_title
            sections = splitHtmlIntoSections(body_html=body_html, fallback_title=title)
            return HtmlDocument(title, sections, input_path.parent, modified)
        case ".html" | ".htm":
            soup = BeautifulSoup(_readText(input_path), "html.parser")
            head_title = soup.title.get_text(strip=True) if soup.title else ""
            body = soup.body if soup.body is not None else soup
            body_html = body.decode_contents()
            title = head_title or _firstHeadingText(body_html) or fallback_title
            sections = splitHtmlIntoSections(body_html=body_html, fallback_title=title)
            return HtmlDocument(title, sections, input_path.parent, modified)
        case ".txt":
            body_html = textToHtml(text_content=_readText(input_path), reflow=False)
            return HtmlDocument(
                fallback_title, (DocSection(fallback_title, body_html),), None, modified
            )
        case ".pdf":
            return _readPdf(input_path=input_path, title=fallback_title, modified=modified)
        case ".epub":
            return readEpub(input_path=input_path)
        case _:
            raise ValueError(f"Unsupported document format: {input_path.suffix}")


def writeDocument(document: HtmlDocument, output_path: Path) -> None:
    """Write an ``HtmlDocument`` in the format implied by ``output_path``.

    Parameters:
        document: The document to write.
        output_path: The destination path; its suffix selects the format.

    Returns:
        None.
    """

    match output_path.suffix.lower():
        case ".epub":
            writeEpub(document=document, output_path=output_path)
        case ".html" | ".htm":
            output_path.write_text(renderHtmlPage(document=document), encoding="utf-8")
        case ".md":
            output_path.write_text(
                markdownify(document.toHtml(), heading_style="ATX").strip() + "\n",
                encoding="utf-8",
            )
        case ".txt":
            output_path.write_text(
                extractTextFromHtml(html_content=document.toHtml()) + "\n", encoding="utf-8"
            )
        case ".pdf":
            writePdfFromHtml(
                output_path=output_path, html_content=document.toHtml(), title=document.title
            )
        case _:
            raise ValueError(f"Unsupported document format: {output_path.suffix}")


def renderHtmlPage(document: HtmlDocument) -> str:
    """Render an ``HtmlDocument`` as a standalone HTML page.

    Parameters:
        document: The document to render.

    Returns:
        A complete HTML document string.
    """

    return (
        '<!DOCTYPE html>\n<html>\n<head>\n<meta charset="utf-8"/>\n'
        f"<title>{escape(document.title)}</title>\n</head>\n<body>\n"
        f"{document.toHtml()}\n</body>\n</html>\n"
    )


# --------------------------------------------------------------------------- #
# Readers
# --------------------------------------------------------------------------- #


def _readText(input_path: Path) -> str:
    """Read a text file as UTF-8, tolerating a BOM and invalid bytes.

    Parameters:
        input_path: The file to read.

    Returns:
        The decoded text.
    """

    return input_path.read_text(encoding="utf-8-sig", errors="replace")


def _firstHeadingText(body_html: str) -> str:
    """Return the text of the first ``h1`` in an HTML fragment.

    Parameters:
        body_html: The HTML fragment to search.

    Returns:
        The heading text, or an empty string when there is none.
    """

    heading = BeautifulSoup(body_html, "html.parser").find("h1")
    return heading.get_text(" ", strip=True) if heading else ""


def textToHtml(text_content: str, reflow: bool) -> str:
    """Render plain text as HTML paragraphs.

    Paragraphs are separated by blank lines. With ``reflow`` off, line breaks
    inside a paragraph are preserved; with it on (for PDF-extracted text), lines
    are joined into flowing paragraphs, rejoining words hyphenated across lines.

    Parameters:
        text_content: The plain text.
        reflow: Whether to join wrapped lines into flowing paragraphs.

    Returns:
        An HTML fragment of ``<p>`` elements.
    """

    paragraphs = (_reflowLines if reflow else _splitParagraphs)(text_content)
    rendered = []
    for paragraph in paragraphs:
        lines = [escape(line) for line in paragraph]
        rendered.append(f"<p>{'<br/>'.join(lines)}</p>")
    return "\n".join(rendered)


def _splitParagraphs(text_content: str) -> list[list[str]]:
    """Split text into paragraphs (lists of lines) at blank lines.

    Parameters:
        text_content: The plain text.

    Returns:
        The paragraphs, each a list of its lines.
    """

    paragraphs: list[list[str]] = []
    current: list[str] = []
    for line in text_content.splitlines():
        if line.strip():
            current.append(line.rstrip())
        elif current:
            paragraphs.append(current)
            current = []
    if current:
        paragraphs.append(current)
    return paragraphs


def _reflowLines(text_content: str) -> list[list[str]]:
    """Join visually wrapped lines (as extracted from a PDF) into paragraphs.

    A paragraph ends at a blank line, or after a noticeably short line that ends
    in terminal punctuation.

    Parameters:
        text_content: The extracted text.

    Returns:
        The paragraphs, each a single-element list holding the joined text.
    """

    lines = [line.strip() for line in text_content.splitlines()]
    longest = max((len(line) for line in lines), default=0)
    paragraphs: list[list[str]] = []
    current = ""

    for line in lines:
        if not line:
            if current:
                paragraphs.append([current])
                current = ""
            continue
        if current.endswith("-") and line[:1].islower():
            current = current[:-1] + line
        else:
            current = f"{current} {line}" if current else line
        if len(line) < 0.7 * longest and line[-1:] in ".!?:\"'”’":
            paragraphs.append([current])
            current = ""

    if current:
        paragraphs.append([current])
    return paragraphs


def _readPdf(input_path: Path, title: str, modified: datetime) -> HtmlDocument:
    """Read a PDF's text into an ``HtmlDocument``, one section per page group.

    Parameters:
        input_path: The source PDF path.
        title: The document title.
        modified: The source's last-modified time.

    Returns:
        The parsed (text-only) document.
    """

    from pypdf import PdfReader

    pages = [page.extract_text() or "" for page in PdfReader(str(input_path)).pages]
    if len(pages) <= PDF_PAGES_PER_SECTION:
        body_html = textToHtml("\n\n".join(pages), reflow=True)
        return HtmlDocument(title, (DocSection(title, body_html),), None, modified)

    sections = []
    for start in range(0, len(pages), PDF_PAGES_PER_SECTION):
        group = pages[start : start + PDF_PAGES_PER_SECTION]
        section_title = f"Pages {start + 1}–{start + len(group)}"
        sections.append(DocSection(section_title, textToHtml("\n\n".join(group), reflow=True)))
    return HtmlDocument(title, tuple(sections), None, modified)


def splitHtmlIntoSections(body_html: str, fallback_title: str) -> tuple[DocSection, ...]:
    """Split an HTML body into chapters at its top-level headings.

    Splits at ``h1`` when there are at least two of them at the top level,
    otherwise at ``h2`` likewise, otherwise returns a single section. A lone
    wrapper element (e.g. ``<main>`` or ``<div>``) is looked through.

    Parameters:
        body_html: The HTML body fragment.
        fallback_title: Title for a section that has no heading of its own.

    Returns:
        The ordered sections.
    """

    soup = BeautifulSoup(body_html, "html.parser")
    children = list(soup.contents)
    while True:
        element_children = [child for child in children if isinstance(child, Tag)]
        text_children = [
            child for child in children if isinstance(child, NavigableString) and child.strip()
        ]
        if (
            len(element_children) == 1
            and not text_children
            and element_children[0].name in _CONTAINER_TAGS
        ):
            children = list(element_children[0].contents)
            continue
        break

    split_level = None
    for level in ("h1", "h2"):
        if sum(1 for child in children if isinstance(child, Tag) and child.name == level) >= 2:
            split_level = level
            break
    if split_level is None:
        return (DocSection(fallback_title, body_html),)

    sections: list[DocSection] = []
    current_title = fallback_title
    current_parts: list[str] = []
    for child in children:
        if isinstance(child, Tag) and child.name == split_level:
            if "".join(current_parts).strip():
                sections.append(DocSection(current_title, "".join(current_parts)))
            current_title = child.get_text(" ", strip=True) or fallback_title
            current_parts = []
        current_parts.append(str(child))
    if "".join(current_parts).strip():
        sections.append(DocSection(current_title, "".join(current_parts)))
    return tuple(sections)


def readEpub(input_path: Path) -> HtmlDocument:
    """Read an EPUB into an ``HtmlDocument``, inlining images as data URIs.

    Parameters:
        input_path: The source EPUB path.

    Returns:
        The parsed document, one section per spine item.
    """

    modified = datetime.fromtimestamp(input_path.stat().st_mtime, tz=timezone.utc)
    with zipfile.ZipFile(input_path) as archive:
        container = ElementTree.fromstring(archive.read("META-INF/container.xml"))
        rootfile = container.find(".//{*}rootfile")
        if rootfile is None:
            raise ValueError(f"EPUB has no rootfile: {input_path}")
        opf_path = rootfile.attrib["full-path"]
        opf_dir = posixpath.dirname(opf_path)
        package = ElementTree.fromstring(archive.read(opf_path))

        title_element = package.find(".//{*}metadata/{*}title")
        title = (title_element.text or "").strip() if title_element is not None else ""
        title = title or input_path.stem

        manifest = {
            item.attrib["id"]: (
                posixpath.normpath(posixpath.join(opf_dir, unquote(item.attrib["href"]))),
                item.attrib.get("media-type", ""),
            )
            for item in package.iterfind(".//{*}manifest/{*}item")
        }
        names = set(archive.namelist())

        sections: list[DocSection] = []
        for itemref in package.iterfind(".//{*}spine/{*}itemref"):
            item_path, media_type = manifest.get(itemref.attrib.get("idref", ""), ("", ""))
            if item_path not in names or "html" not in media_type:
                continue
            soup = BeautifulSoup(archive.read(item_path).decode("utf-8", "replace"), "html.parser")
            body = soup.body if soup.body is not None else soup
            for image in body.find_all("img"):
                image_path = posixpath.normpath(
                    posixpath.join(posixpath.dirname(item_path), unquote(image.get("src", "")))
                )
                if image_path in names:
                    image_type = mimetypes.guess_type(image_path)[0] or "image/png"
                    encoded = base64.b64encode(archive.read(image_path)).decode("ascii")
                    image["src"] = f"data:{image_type};base64,{encoded}"
            body_html = body.decode_contents()
            section_title = (
                _firstHeadingOfAnyLevel(body)
                or (soup.title.get_text(strip=True) if soup.title else "")
                or f"Section {len(sections) + 1}"
            )
            sections.append(DocSection(section_title, body_html))

    if not sections:
        raise ValueError(f"EPUB has no readable content: {input_path}")
    return HtmlDocument(title, tuple(sections), None, modified)


def _firstHeadingOfAnyLevel(element: Tag) -> str:
    """Return the text of the first heading (``h1``–``h3``) inside an element.

    Parameters:
        element: The element to search.

    Returns:
        The heading text, or an empty string when there is none.
    """

    heading = element.find(["h1", "h2", "h3"])
    return heading.get_text(" ", strip=True) if heading else ""


# --------------------------------------------------------------------------- #
# EPUB writer
# --------------------------------------------------------------------------- #


def writeEpub(document: HtmlDocument, output_path: Path) -> None:
    """Write an ``HtmlDocument`` as an EPUB 3 file.

    Parameters:
        document: The document to write.
        output_path: The destination ``.epub`` path.

    Returns:
        None.
    """

    images = _EpubImages()
    soups = [
        _sanitizeForEpub(section.body_html, document.base_dir, images)
        for section in document.sections
    ]
    section_hrefs = [f"section{index + 1}.xhtml" for index in range(len(soups))]

    anchor_hrefs: dict[str, str] = {}
    for href, soup in zip(section_hrefs, soups):
        for element in soup.find_all(id=True):
            anchor_hrefs.setdefault(element["id"], href)
    for soup in soups:
        for link in soup.find_all("a", href=True):
            if link["href"].startswith("#") and link["href"][1:] in anchor_hrefs:
                link["href"] = f"{anchor_hrefs[link['href'][1:]]}{link['href']}"

    chapters = [
        (href, section.title or document.title, _renderXhtml(section.title, str(soup)))
        for href, section, soup in zip(section_hrefs, document.sections, soups)
    ]
    content_hash = uuid.uuid5(
        uuid.NAMESPACE_URL, document.title + "".join(xhtml for _, _, xhtml in chapters)
    )
    book_id = f"urn:uuid:{content_hash}"

    files: list[tuple[str, bytes]] = [
        ("META-INF/container.xml", _containerXml().encode("utf-8")),
        ("OEBPS/content.opf", _contentOpf(document, book_id, chapters, images).encode("utf-8")),
        ("OEBPS/nav.xhtml", _navXhtml(document.title, chapters).encode("utf-8")),
        ("OEBPS/toc.ncx", _tocNcx(document.title, book_id, chapters).encode("utf-8")),
        ("OEBPS/style.css", EPUB_STYLESHEET.encode("utf-8")),
    ]
    files += [(f"OEBPS/{href}", xhtml.encode("utf-8")) for href, _, xhtml in chapters]
    files += [(f"OEBPS/{href}", data) for href, (_, data) in images.items.items()]

    with zipfile.ZipFile(output_path, "w") as archive:
        archive.writestr(
            zipfile.ZipInfo("mimetype", _FIXED_ZIP_TIME),
            "application/epub+zip",
            compress_type=zipfile.ZIP_STORED,
        )
        for name, data in files:
            archive.writestr(
                zipfile.ZipInfo(name, _FIXED_ZIP_TIME), data, compress_type=zipfile.ZIP_DEFLATED
            )


def _sanitizeForEpub(body_html: str, base_dir: Path | None, images: _EpubImages) -> BeautifulSoup:
    """Reduce an HTML fragment to markup that is safe and valid inside EPUB XHTML.

    Drops scripts, styles and interactive elements, unwraps unknown tags, keeps
    only an allowlist of attributes, embeds local and data-URI images, and
    unwraps links that point at other local files (they are not in the book).

    Parameters:
        body_html: The HTML fragment.
        base_dir: Directory relative image paths resolve against, if any.
        images: The registry receiving embedded images.

    Returns:
        The sanitized fragment.
    """

    soup = BeautifulSoup(body_html, "html.parser")
    for element in soup.find_all(True):
        if element.decomposed:
            continue
        if element.name in _DROPPED_TAGS:
            element.decompose()
            continue
        if element.name not in _ALLOWED_TAGS:
            element.unwrap()
            continue
        element.attrs = {
            name: value if isinstance(value, str) else " ".join(value)
            for name, value in element.attrs.items()
            if name in _ALLOWED_ATTRIBUTES
        }
        match element.name:
            case "img":
                _embedImage(element, base_dir, images)
            case "a":
                href = element.get("href", "")
                scheme = urlsplit(href).scheme
                if href and not href.startswith("#") and scheme not in ("http", "https", "mailto"):
                    element.unwrap()
            case _:
                pass
    return soup


def _embedImage(image: Tag, base_dir: Path | None, images: _EpubImages) -> None:
    """Embed an ``<img>``'s source in the EPUB, or replace it with its alt text.

    Parameters:
        image: The image element (modified in place).
        base_dir: Directory relative image paths resolve against, if any.
        images: The registry receiving embedded images.

    Returns:
        None.
    """

    source = image.get("src", "").strip()
    href: str | None = None

    match urlsplit(source).scheme:
        case "data":
            header, _, payload = source.partition(",")
            if ";base64" in header:
                media_type = header[5:].split(";")[0]
                suffix = mimetypes.guess_extension(media_type) or ".bin"
                try:
                    data = base64.b64decode(payload)
                except ValueError:
                    data = b""
                if data:
                    href = images.add(source[:200] + str(len(source)), suffix, data)
        case "":
            if base_dir is not None and source:
                image_path = (base_dir / unquote(urlsplit(source).path)).resolve()
                if image_path.is_file():
                    href = images.add(
                        str(image_path), image_path.suffix.lower(), image_path.read_bytes()
                    )
        case _:
            pass

    if href is None:
        alt_text = image.get("alt", "").strip()
        if alt_text:
            image.replace_with(f"[{alt_text}]")
        else:
            image.decompose()
        return
    image["src"] = href
    image["alt"] = image.get("alt", "")


def _renderXhtml(title: str, body_fragment: str) -> str:
    """Wrap a sanitized fragment in an XHTML document, verifying well-formedness.

    If the markup is still not well-formed XML, the chapter falls back to its
    plain text so a single bad chapter never produces an unreadable book.

    Parameters:
        title: The chapter title.
        body_fragment: The sanitized HTML fragment.

    Returns:
        A complete XHTML document string.
    """

    def wrap(fragment: str) -> str:
        return (
            '<?xml version="1.0" encoding="utf-8"?>\n<!DOCTYPE html>\n'
            '<html xmlns="http://www.w3.org/1999/xhtml" xmlns:epub="http://www.idpf.org/2007/ops">\n'
            f"<head>\n<title>{escape(title)}</title>\n"
            '<link rel="stylesheet" type="text/css" href="style.css"/>\n</head>\n'
            f"<body>\n{fragment}\n</body>\n</html>\n"
        )

    xhtml = wrap(body_fragment)
    try:
        ElementTree.fromstring(re.sub(r"<!DOCTYPE[^>]*>", "", xhtml))
    except ElementTree.ParseError:
        xhtml = wrap(textToHtml(extractTextFromHtml(body_fragment), reflow=False))
    return xhtml


def _containerXml() -> str:
    """Return the ``META-INF/container.xml`` pointing at the package document.

    Returns:
        The container XML.
    """

    return (
        '<?xml version="1.0" encoding="utf-8"?>\n'
        '<container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">\n'
        "  <rootfiles>\n"
        '    <rootfile full-path="OEBPS/content.opf" media-type="application/oebps-package+xml"/>\n'
        "  </rootfiles>\n</container>\n"
    )


def _contentOpf(
    document: HtmlDocument,
    book_id: str,
    chapters: list[tuple[str, str, str]],
    images: _EpubImages,
) -> str:
    """Return the OPF package document (metadata, manifest and spine).

    Parameters:
        document: The document being written.
        book_id: The book's unique identifier.
        chapters: ``(href, title, xhtml)`` for each chapter, in reading order.
        images: The embedded images.

    Returns:
        The OPF XML.
    """

    modified = document.modified.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    manifest = [
        '<item id="nav" href="nav.xhtml" media-type="application/xhtml+xml" properties="nav"/>',
        '<item id="ncx" href="toc.ncx" media-type="application/x-dtbncx+xml"/>',
        '<item id="css" href="style.css" media-type="text/css"/>',
    ]
    manifest += [
        f'<item id="s{index + 1}" href="{href}" media-type="application/xhtml+xml"/>'
        for index, (href, _, _) in enumerate(chapters)
    ]
    manifest += [
        f'<item id="i{index + 1}" href="{href}" media-type="{media_type}"/>'
        for index, (href, (media_type, _)) in enumerate(images.items.items())
    ]
    spine = [f'<itemref idref="s{index + 1}"/>' for index in range(len(chapters))]
    return (
        '<?xml version="1.0" encoding="utf-8"?>\n'
        '<package xmlns="http://www.idpf.org/2007/opf" version="3.0" unique-identifier="book-id">\n'
        '  <metadata xmlns:dc="http://purl.org/dc/elements/1.1/">\n'
        f'    <dc:identifier id="book-id">{book_id}</dc:identifier>\n'
        f"    <dc:title>{escape(document.title)}</dc:title>\n"
        "    <dc:language>en</dc:language>\n"
        f'    <meta property="dcterms:modified">{modified}</meta>\n'
        "  </metadata>\n"
        "  <manifest>\n    " + "\n    ".join(manifest) + "\n  </manifest>\n"
        '  <spine toc="ncx">\n    ' + "\n    ".join(spine) + "\n  </spine>\n"
        "</package>\n"
    )


def _navXhtml(title: str, chapters: list[tuple[str, str, str]]) -> str:
    """Return the EPUB 3 navigation document.

    Parameters:
        title: The book title.
        chapters: ``(href, title, xhtml)`` for each chapter, in reading order.

    Returns:
        The navigation XHTML.
    """

    entries = "\n".join(
        f'      <li><a href="{href}">{escape(chapter_title)}</a></li>'
        for href, chapter_title, _ in chapters
    )
    return (
        '<?xml version="1.0" encoding="utf-8"?>\n<!DOCTYPE html>\n'
        '<html xmlns="http://www.w3.org/1999/xhtml" xmlns:epub="http://www.idpf.org/2007/ops">\n'
        f"<head><title>{escape(title)}</title></head>\n<body>\n"
        '  <nav epub:type="toc" id="toc">\n'
        f"    <h1>{escape(title)}</h1>\n    <ol>\n{entries}\n    </ol>\n  </nav>\n"
        "</body>\n</html>\n"
    )


def _tocNcx(title: str, book_id: str, chapters: list[tuple[str, str, str]]) -> str:
    """Return the EPUB 2 NCX table of contents (for older readers).

    Parameters:
        title: The book title.
        book_id: The book's unique identifier.
        chapters: ``(href, title, xhtml)`` for each chapter, in reading order.

    Returns:
        The NCX XML.
    """

    points = "\n".join(
        f'    <navPoint id="p{index + 1}" playOrder="{index + 1}">'
        f"<navLabel><text>{escape(chapter_title)}</text></navLabel>"
        f'<content src="{href}"/></navPoint>'
        for index, (href, chapter_title, _) in enumerate(chapters)
    )
    return (
        '<?xml version="1.0" encoding="utf-8"?>\n'
        '<ncx xmlns="http://www.daisy.org/z3986/2005/ncx/" version="2005-1">\n'
        f'  <head><meta name="dtb:uid" content="{book_id}"/></head>\n'
        f"  <docTitle><text>{escape(title)}</text></docTitle>\n"
        f"  <navMap>\n{points}\n  </navMap>\n</ncx>\n"
    )
