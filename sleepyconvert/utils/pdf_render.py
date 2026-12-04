"""Render HTML into a styled PDF using reportlab's layout engine.

Headings, paragraphs, inline emphasis, links, lists, code blocks, block quotes,
horizontal rules and tables keep their formatting instead of being flattened
into plain text. Images are replaced by their alt text.
"""

from __future__ import annotations

import re
from html import escape
from pathlib import Path

from bs4 import BeautifulSoup, NavigableString, Tag
from reportlab.lib import colors
from reportlab.lib.pagesizes import letter
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import inch
from reportlab.pdfgen.canvas import Canvas
from reportlab.platypus import (
    Flowable,
    HRFlowable,
    KeepTogether,
    ListFlowable,
    ListItem,
    Paragraph,
    Preformatted,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)

PAGE_MARGIN = 0.9 * inch
BODY_FONT = "Helvetica"
BOLD_FONT = "Helvetica-Bold"
MONO_FONT = "Courier"
BODY_SIZE = 10.5
CODE_SIZE = 8.5
CODE_MAX_LINE = 90
TEXT_COLOR = colors.HexColor("#1f2328")
MUTED_COLOR = colors.HexColor("#59636e")
RULE_COLOR = colors.HexColor("#d1d9e0")
CODE_BG = colors.HexColor("#f6f8fa")
INLINE_CODE_BG = "#eff1f3"
LINK_COLOR = "#0969da"

_HEADING_SIZES = {"h1": 22.0, "h2": 17.0, "h3": 14.0, "h4": 12.0, "h5": 11.0, "h6": 10.5}
_CONTAINER_TAGS = frozenset(
    {"html", "body", "div", "section", "article", "main", "header", "footer", "figure", "dl"}
)
_SKIPPED_TAGS = frozenset({"head", "script", "style", "title", "nav", "template"})


def _buildStyles() -> dict[str, ParagraphStyle]:
    """Build the paragraph styles used for each kind of block.

    Returns:
        A mapping of style name to ``ParagraphStyle``.
    """

    body = ParagraphStyle(
        "body",
        fontName=BODY_FONT,
        fontSize=BODY_SIZE,
        leading=BODY_SIZE * 1.5,
        textColor=TEXT_COLOR,
        spaceAfter=8,
    )
    styles: dict[str, ParagraphStyle] = {"body": body}
    for tag_name, size in _HEADING_SIZES.items():
        styles[tag_name] = ParagraphStyle(
            tag_name,
            parent=body,
            fontName=BOLD_FONT,
            fontSize=size,
            leading=size * 1.25,
            spaceBefore=size * 0.9,
            spaceAfter=size * 0.45,
            textColor=MUTED_COLOR if tag_name == "h6" else TEXT_COLOR,
        )
    styles["quote"] = ParagraphStyle("quote", parent=body, textColor=MUTED_COLOR, spaceAfter=4)
    styles["code"] = ParagraphStyle(
        "code",
        fontName=MONO_FONT,
        fontSize=CODE_SIZE,
        leading=CODE_SIZE * 1.4,
        textColor=TEXT_COLOR,
    )
    styles["cell"] = ParagraphStyle("cell", parent=body, spaceAfter=0, leading=BODY_SIZE * 1.3)
    styles["header_cell"] = ParagraphStyle("header_cell", parent=styles["cell"], fontName=BOLD_FONT)
    return styles


def _inlineMarkup(node: Tag | NavigableString) -> str:
    """Convert inline HTML into reportlab paragraph markup.

    Parameters:
        node: The element or text node to convert.

    Returns:
        A markup string understood by ``reportlab.platypus.Paragraph``.
    """

    if isinstance(node, NavigableString):
        return escape(re.sub(r"\s+", " ", str(node)), quote=False)

    inner = "".join(_inlineMarkup(child) for child in node.children)
    match node.name:
        case "strong" | "b":
            return f"<b>{inner}</b>"
        case "em" | "i" | "cite" | "dfn" | "var":
            return f"<i>{inner}</i>"
        case "u" | "ins":
            return f"<u>{inner}</u>"
        case "del" | "s" | "strike":
            return f"<strike>{inner}</strike>"
        case "sup":
            return f"<super>{inner}</super>"
        case "sub":
            return f"<sub>{inner}</sub>"
        case "code" | "kbd" | "samp":
            return (
                f'<font face="{MONO_FONT}" size="{BODY_SIZE - 1}" '
                f'backColor="{INLINE_CODE_BG}">{inner}</font>'
            )
        case "a":
            href = node.get("href")
            if isinstance(href, str) and href and not href.startswith("#"):
                return f'<a href="{escape(href)}" color="{LINK_COLOR}"><u>{inner}</u></a>'
            return inner
        case "br":
            return "<br/>"
        case "img":
            alt = node.get("alt")
            return f"<i>[{escape(alt)}]</i>" if isinstance(alt, str) and alt else ""
        case _ if node.name in _SKIPPED_TAGS:
            return ""
        case _:
            return inner


def _paragraph(markup: str, style: ParagraphStyle) -> Paragraph:
    """Build a paragraph, falling back to plain text if the markup is rejected.

    Parameters:
        markup: The reportlab paragraph markup.
        style: The style to apply.

    Returns:
        A ``Paragraph`` flowable.
    """

    try:
        return Paragraph(markup.strip(), style)
    except ValueError:
        plain = BeautifulSoup(markup, "html.parser").get_text()
        return Paragraph(escape(plain, quote=False), style)


def _isBlock(node: Tag | NavigableString) -> bool:
    """Report whether a node renders as a block rather than inline content.

    Parameters:
        node: The node to inspect.

    Returns:
        True for block-level elements.
    """

    return isinstance(node, Tag) and (
        node.name in _CONTAINER_TAGS
        or node.name in _HEADING_SIZES
        or node.name
        in {"p", "ul", "ol", "pre", "blockquote", "hr", "table", "li", "dt", "dd", "figcaption"}
    )


def _blocks(parent: Tag, styles: dict[str, ParagraphStyle], text_style: str) -> list[Flowable]:
    """Convert an element's children into a list of flowables.

    Runs of inline content between block elements are grouped into paragraphs.

    Parameters:
        parent: The element whose children are converted.
        styles: The style sheet from ``_buildStyles``.
        text_style: The style name used for plain paragraphs.

    Returns:
        The flowables in document order.
    """

    flowables: list[Flowable] = []
    inline_run: list[str] = []

    def flushInline() -> None:
        """Emit any pending inline content as a paragraph.

        Returns:
            None.
        """

        markup = "".join(inline_run).strip()
        if markup:
            flowables.append(_paragraph(markup, styles[text_style]))
        inline_run.clear()

    for child in parent.children:
        if isinstance(child, Tag) and child.name in _SKIPPED_TAGS:
            continue
        if not _isBlock(child):
            inline_run.append(_inlineMarkup(child))
            continue
        flushInline()
        flowables.extend(_block(child, styles, text_style))
    flushInline()
    return flowables


def _block(node: Tag, styles: dict[str, ParagraphStyle], text_style: str) -> list[Flowable]:
    """Convert one block-level element into flowables.

    Parameters:
        node: The block element.
        styles: The style sheet from ``_buildStyles``.
        text_style: The style name used for plain paragraphs.

    Returns:
        The flowables for the element.
    """

    match node.name:
        case name if name in _HEADING_SIZES:
            return [_paragraph(_inlineMarkup(node), styles[name])]
        case "p" | "dt" | "dd" | "figcaption" | "li":
            return _blocks(node, styles, text_style)
        case "ul" | "ol":
            return [_list(node, styles, text_style)]
        case "pre":
            return [_codeBlock(node, styles)]
        case "blockquote":
            return [_quote(node, styles)]
        case "hr":
            return [
                HRFlowable(
                    width="100%", thickness=1, color=RULE_COLOR, spaceBefore=6, spaceAfter=10
                )
            ]
        case "table":
            return [_table(node, styles)]
        case _:
            return _blocks(node, styles, text_style)


def _list(node: Tag, styles: dict[str, ParagraphStyle], text_style: str) -> ListFlowable:
    """Convert a ``ul`` or ``ol`` element into a list flowable.

    Parameters:
        node: The list element.
        styles: The style sheet from ``_buildStyles``.
        text_style: The style name used for item text.

    Returns:
        A ``ListFlowable`` with nested lists preserved.
    """

    item_style = ParagraphStyle("item", parent=styles[text_style], spaceAfter=2)
    item_styles = {**styles, text_style: item_style}
    items = [
        ListItem(_blocks(item, item_styles, text_style) or [Spacer(0, 0)])
        for item in node.find_all("li", recursive=False)
    ]
    ordered = node.name == "ol"
    start = node.get("start")
    return ListFlowable(
        items,
        bulletType="1" if ordered else "bullet",
        bulletFormat="%s." if ordered else None,
        start=int(start) if ordered and isinstance(start, str) and start.isdigit() else None,
        bulletFontName=BODY_FONT,
        bulletFontSize=BODY_SIZE,
        bulletColor=TEXT_COLOR,
        leftIndent=18,
        bulletDedent=12 if ordered else 10,
        spaceAfter=6,
    )


def _codeBlock(node: Tag, styles: dict[str, ParagraphStyle]) -> Table:
    """Render a ``pre`` element as a shaded, monospaced block.

    Parameters:
        node: The ``pre`` element.
        styles: The style sheet from ``_buildStyles``.

    Returns:
        A single-cell table holding the preformatted text.
    """

    code = Preformatted(
        node.get_text().rstrip("\n"), styles["code"], maxLineLength=CODE_MAX_LINE, newLineChars=""
    )
    block = Table([[code]], colWidths=["100%"])
    block.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, -1), CODE_BG),
                ("BOX", (0, 0), (-1, -1), 0.5, RULE_COLOR),
                ("LEFTPADDING", (0, 0), (-1, -1), 8),
                ("RIGHTPADDING", (0, 0), (-1, -1), 8),
                ("TOPPADDING", (0, 0), (-1, -1), 6),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
            ]
        )
    )
    block.spaceAfter = 10
    return block


def _quote(node: Tag, styles: dict[str, ParagraphStyle]) -> Table:
    """Render a ``blockquote`` with a left rule and muted text.

    Parameters:
        node: The ``blockquote`` element.
        styles: The style sheet from ``_buildStyles``.

    Returns:
        A single-cell table holding the quoted blocks.
    """

    block = Table([[_blocks(node, styles, "quote") or [Spacer(0, 0)]]], colWidths=["100%"])
    block.setStyle(
        TableStyle(
            [
                ("LINEBEFORE", (0, 0), (0, -1), 3, RULE_COLOR),
                ("LEFTPADDING", (0, 0), (-1, -1), 12),
                ("TOPPADDING", (0, 0), (-1, -1), 2),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 0),
            ]
        )
    )
    block.spaceAfter = 8
    return block


def _table(node: Tag, styles: dict[str, ParagraphStyle]) -> Table:
    """Render an HTML table with a shaded header row and light grid.

    Parameters:
        node: The ``table`` element.
        styles: The style sheet from ``_buildStyles``.

    Returns:
        A ``Table`` flowable.
    """

    rows: list[list[Paragraph]] = []
    header_rows = 0
    for row in node.find_all("tr"):
        cells = row.find_all(["th", "td"], recursive=False)
        is_header = bool(cells) and all(cell.name == "th" for cell in cells)
        if is_header and len(rows) == header_rows:
            header_rows += 1
        style = styles["header_cell"] if is_header else styles["cell"]
        rows.append([_paragraph(_inlineMarkup(cell), style) for cell in cells])
    if not rows:
        return Table([[""]])
    width = max(len(row) for row in rows)
    rows = [row + [Paragraph("", styles["cell"])] * (width - len(row)) for row in rows]

    table = Table(rows, colWidths=[f"{100 / width}%"] * width, repeatRows=header_rows)
    commands: list[tuple[object, ...]] = [
        ("GRID", (0, 0), (-1, -1), 0.5, RULE_COLOR),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LEFTPADDING", (0, 0), (-1, -1), 6),
        ("RIGHTPADDING", (0, 0), (-1, -1), 6),
    ]
    if header_rows:
        commands.append(("BACKGROUND", (0, 0), (-1, header_rows - 1), CODE_BG))
    table.setStyle(TableStyle(commands))
    table.spaceAfter = 10
    return table


def _keepHeadingsWithNext(flowables: list[Flowable]) -> list[Flowable]:
    """Glue each heading to the flowable after it so headings never end a page.

    Parameters:
        flowables: The document flowables.

    Returns:
        The flowables with headings wrapped in ``KeepTogether``.
    """

    result: list[Flowable] = []
    index = 0
    while index < len(flowables):
        current = flowables[index]
        is_heading = isinstance(current, Paragraph) and current.style.name in _HEADING_SIZES
        if is_heading and index + 1 < len(flowables):
            result.append(KeepTogether([current, flowables[index + 1]]))
            index += 2
            continue
        result.append(current)
        index += 1
    return result


def writePdfFromHtml(output_path: Path, html_content: str, title: str = "") -> None:
    """Write HTML content into a styled PDF file.

    Parameters:
        output_path: The destination PDF file path.
        html_content: The HTML document or fragment to render.
        title: The PDF metadata title; defaults to the output file name.

    Returns:
        None.
    """

    styles = _buildStyles()
    soup = BeautifulSoup(html_content, "html.parser")
    root = soup.body or soup
    flowables = _keepHeadingsWithNext(_blocks(root, styles, "body")) or [Spacer(0, 0)]

    def drawFooter(canvas: Canvas, document: SimpleDocTemplate) -> None:
        """Draw the page number at the bottom of each page.

        Parameters:
            canvas: The page canvas.
            document: The document being built.

        Returns:
            None.
        """

        canvas.saveState()
        canvas.setFont(BODY_FONT, 8)
        canvas.setFillColor(MUTED_COLOR)
        canvas.drawCentredString(letter[0] / 2, PAGE_MARGIN / 2, str(document.page))
        canvas.restoreState()

    document = SimpleDocTemplate(
        str(output_path),
        pagesize=letter,
        leftMargin=PAGE_MARGIN,
        rightMargin=PAGE_MARGIN,
        topMargin=PAGE_MARGIN,
        bottomMargin=PAGE_MARGIN,
        title=title or output_path.stem,
    )
    document.build(flowables, onFirstPage=drawFooter, onLaterPages=drawFooter)
