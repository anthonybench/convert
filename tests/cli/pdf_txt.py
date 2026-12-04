"""CLI tests for PDF and plain-text conversions."""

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


from pypdf import PdfReader
from reportlab.lib.pagesizes import letter
from reportlab.pdfgen.canvas import Canvas


def testPdfToTxt(tmp_path: Path) -> None:
    """Verify .pdf files can be converted into .txt files.

    Parameters:
        tmp_path: Temporary directory provided by pytest.

    Returns:
        None.
    """

    input_path = tmp_path / "sample.pdf"
    canvas = Canvas(str(input_path), pagesize=letter)
    canvas.drawString(72, 700, "Hello World")
    canvas.save()
    output_path = tmp_path / "sample.txt"

    _convert(input_path, output_path)

    assert "Hello World" in output_path.read_text(encoding="utf-8")


def testTxtToPdf(tmp_path: Path) -> None:
    """Verify .txt files can be converted into .pdf files.

    Parameters:
        tmp_path: Temporary directory provided by pytest.

    Returns:
        None.
    """

    input_path = tmp_path / "sample.txt"
    input_path.write_text("Hello\n\nWorld\n", encoding="utf-8")
    output_path = tmp_path / "sample.pdf"

    _convert(input_path, output_path)

    text = "".join(page.extract_text() or "" for page in PdfReader(str(output_path)).pages)
    assert "Hello" in text and "World" in text
