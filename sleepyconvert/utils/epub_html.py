"""EPUB and HTML conversion logic."""

from __future__ import annotations

from pathlib import Path

from sleepyconvert.utils.epub_shared import convertViaHtmlDocument


def convertEpubHtml(input_path: Path, output_path: Path) -> None:
    """Convert between EPUB and HTML document files.

    Parameters:
        input_path: The source file path.
        output_path: The destination file path.

    Returns:
        None.
    """

    convertViaHtmlDocument(input_path=input_path, output_path=output_path)
