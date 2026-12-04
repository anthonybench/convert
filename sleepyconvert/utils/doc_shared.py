"""Shared helpers for document conversions."""

from __future__ import annotations

import re
from html import escape
from pathlib import Path

from bs4 import BeautifulSoup
from markdown import markdown
from markdownify import markdownify
from pypdf import PdfReader

from sleepyconvert.utils.pdf_render import writePdfFromHtml

MARKDOWN_INDENT = 4
_LIST_MARKER = re.compile(r"^( *)(?:[-*+]|\d+[.)])\s")
_FENCE = re.compile(r"^( *)(```|~~~)")


def convertHtmlMd(input_path: Path, output_path: Path) -> None:
    """Convert between HTML and Markdown documents.

    Parameters:
        input_path: The source document path.
        output_path: The destination document path.

    Returns:
        None.
    """

    match (input_path.suffix.lower(), output_path.suffix.lower()):
        case (".html", ".md"):
            output_path.write_text(
                markdownify(input_path.read_text(encoding="utf-8")), encoding="utf-8"
            )
        case (".md", ".html"):
            html_content = markdown(input_path.read_text(encoding="utf-8"))
            output_path.write_text(html_content, encoding="utf-8")
        case _:
            raise ValueError(
                f"Unsupported HTML/Markdown conversion: {input_path.suffix} -> {output_path.suffix}"
            )


def convertHtmlPdf(input_path: Path, output_path: Path) -> None:
    """Convert between HTML and PDF documents.

    Parameters:
        input_path: The source document path.
        output_path: The destination document path.

    Returns:
        None.
    """

    match (input_path.suffix.lower(), output_path.suffix.lower()):
        case (".html", ".pdf"):
            writePdfFromHtml(
                output_path=output_path, html_content=input_path.read_text(encoding="utf-8")
            )
        case (".pdf", ".html"):
            plain_text = extractTextFromPdf(input_path=input_path)
            output_path.write_text(renderHtmlFromText(text_content=plain_text), encoding="utf-8")
        case _:
            raise ValueError(
                f"Unsupported HTML/PDF conversion: {input_path.suffix} -> {output_path.suffix}"
            )


def convertMdPdf(input_path: Path, output_path: Path) -> None:
    """Convert between Markdown and PDF documents.

    Parameters:
        input_path: The source document path.
        output_path: The destination document path.

    Returns:
        None.
    """

    match (input_path.suffix.lower(), output_path.suffix.lower()):
        case (".md", ".pdf"):
            markdown_content = normalizeListIndent(input_path.read_text(encoding="utf-8"))
            html_content = markdown(markdown_content, extensions=["extra", "sane_lists"])
            writePdfFromHtml(output_path=output_path, html_content=html_content)
        case (".pdf", ".md"):
            plain_text = extractTextFromPdf(input_path=input_path)
            output_path.write_text(plain_text, encoding="utf-8")
        case _:
            raise ValueError(
                f"Unsupported Markdown/PDF conversion: {input_path.suffix} -> {output_path.suffix}"
            )


def extractTextFromHtml(html_content: str) -> str:
    """Extract visible text from an HTML string.

    Parameters:
        html_content: The HTML content to parse.

    Returns:
        The extracted plain-text content.
    """

    soup = BeautifulSoup(html_content, "html.parser")
    return soup.get_text(separator="\n", strip=True)


def extractTextFromPdf(input_path: Path) -> str:
    """Extract plain text from a PDF file.

    Parameters:
        input_path: The source PDF file path.

    Returns:
        The extracted plain-text content.
    """

    pdf_reader = PdfReader(str(input_path))
    page_text = [page.extract_text() or "" for page in pdf_reader.pages]
    return "\n\n".join(text.strip() for text in page_text if text.strip())


def renderHtmlFromText(text_content: str) -> str:
    """Render plain text as a simple HTML document.

    Parameters:
        text_content: The text content to wrap in HTML.

    Returns:
        An HTML document string.
    """

    escaped_text = escape(text_content)
    return f"<html><body><pre>{escaped_text}</pre></body></html>"


def normalizeListIndent(markdown_content: str) -> str:
    """Rescale nested list indentation to the 4 spaces Python-Markdown expects.

    Editors and formatters such as prettier nest lists with 2 or 3 spaces, which
    Python-Markdown flattens into a single level. Indentation inside list blocks is
    rescaled; lines outside lists are left untouched.

    Parameters:
        markdown_content: The Markdown source.

    Returns:
        The Markdown source with list nesting indented by 4 spaces per level.
    """

    lines = markdown_content.splitlines()
    indents = [
        len(match.group(1))
        for line in lines
        if (match := _LIST_MARKER.match(line)) and match.group(1)
    ]
    unit = min(indents, default=MARKDOWN_INDENT)
    if unit >= MARKDOWN_INDENT:
        return markdown_content

    def rescale(indent: int) -> int:
        """Map an indent measured in ``unit`` steps onto 4-space steps.

        Parameters:
            indent: The original number of leading spaces.

        Returns:
            The rescaled number of leading spaces.
        """

        return indent // unit * MARKDOWN_INDENT + indent % unit

    result: list[str] = []
    in_list = False
    fence_shift: int | None = None
    for line in lines:
        indent = len(line) - len(line.lstrip(" "))
        fence = _FENCE.match(line)
        if fence_shift is not None:
            result.append(" " * fence_shift + line if line.strip() else line)
            if fence:
                fence_shift = None
            continue
        if _LIST_MARKER.match(line) and indent == 0:
            in_list = True
        elif line.strip() and indent == 0:
            in_list = False
        if not in_list or not line.strip():
            if fence:
                fence_shift = 0
            result.append(line)
            continue
        shift = rescale(indent) - indent
        if fence:
            fence_shift = shift
        result.append(" " * shift + line)
    return "\n".join(result) + ("\n" if markdown_content.endswith("\n") else "")
