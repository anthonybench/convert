"""CLI tests for EPUB and PDF conversions."""

from __future__ import annotations

from pathlib import Path
from typing import Callable

from typer.testing import CliRunner

from sleepyconvert.main import app

runner = CliRunner()


def _convert(input_path: Path, output_path: Path) -> None:
    """Run the CLI on a conversion and assert it succeeded.

    Parameters:
        input_path: The source file path.
        output_path: The destination file path.

    Returns:
        None.
    """

    result = runner.invoke(app, [str(input_path), str(output_path)])
    assert result.exit_code == 0, result.output
    assert output_path.exists()


def _makeEpub(tmp_path: Path) -> Path:
    """Build a two-chapter EPUB fixture via the Markdown converter.

    Parameters:
        tmp_path: Temporary directory provided by pytest.

    Returns:
        The EPUB path.
    """

    source = tmp_path / "fixture.md"
    source.write_text("# Alpha\n\nFirst *chapter*.\n\n# Beta\n\nSecond chapter.\n", "utf-8")
    epub_path = tmp_path / "fixture.epub"
    _convert(source, epub_path)
    return epub_path


def testPdfToEpub(tmp_path: Path, checkEpub: Callable[[Path], dict[str, bytes]]) -> None:
    """Verify a multi-page PDF's text becomes a valid EPUB with page-group chapters.

    Parameters:
        tmp_path: Temporary directory provided by pytest.
        checkEpub: EPUB structural validator fixture.

    Returns:
        None.
    """

    from reportlab.lib.pagesizes import letter
    from reportlab.pdfgen.canvas import Canvas

    input_path = tmp_path / "scan.pdf"
    canvas = Canvas(str(input_path), pagesize=letter)
    for page_number in range(1, 13):
        canvas.drawString(72, 700, f"Page number {page_number} text.")
        canvas.showPage()
    canvas.save()
    output_path = tmp_path / "scan.epub"

    _convert(input_path, output_path)

    members = checkEpub(output_path)
    assert "Page number 1 text." in members["OEBPS/section1.xhtml"].decode()
    assert "Page number 12 text." in members["OEBPS/section2.xhtml"].decode()
    assert "Pages 11–12" in members["OEBPS/nav.xhtml"].decode()


def testEpubToPdf(tmp_path: Path) -> None:
    """Verify EPUB files can be converted into PDF files without truncating lines.

    Parameters:
        tmp_path: Temporary directory provided by pytest.

    Returns:
        None.
    """

    from pypdf import PdfReader

    source = tmp_path / "long.md"
    source.write_text("# Long\n\n" + " ".join(["word"] * 60) + " FINALWORD\n", "utf-8")
    epub_path = tmp_path / "long.epub"
    _convert(source, epub_path)
    output_path = tmp_path / "out.pdf"

    _convert(epub_path, output_path)

    text = "".join(page.extract_text() or "" for page in PdfReader(str(output_path)).pages)
    assert "Long" in text
    assert "FINALWORD" in text
