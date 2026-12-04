"""CLI tests for EPUB and plain-text conversions."""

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


def testTxtToEpub(tmp_path: Path, checkEpub: Callable[[Path], dict[str, bytes]]) -> None:
    """Verify plain text becomes a valid EPUB, keeping line breaks and escaping markup.

    Parameters:
        tmp_path: Temporary directory provided by pytest.
        checkEpub: EPUB structural validator fixture.

    Returns:
        None.
    """

    input_path = tmp_path / "notes.txt"
    input_path.write_text("Line one <tag> & more\nLine two\n\nNext paragraph\n", "utf-8")
    output_path = tmp_path / "notes.epub"

    _convert(input_path, output_path)

    members = checkEpub(output_path)
    chapter = members["OEBPS/section1.xhtml"].decode()
    assert "<p>Line one &lt;tag&gt; &amp; more<br/>Line two</p>" in chapter
    assert "<p>Next paragraph</p>" in chapter
    assert b"<dc:title>notes</dc:title>" in members["OEBPS/content.opf"]


def testEpubToTxt(tmp_path: Path) -> None:
    """Verify EPUB files can be converted into plain-text files.

    Parameters:
        tmp_path: Temporary directory provided by pytest.

    Returns:
        None.
    """

    output_path = tmp_path / "out.txt"
    _convert(_makeEpub(tmp_path), output_path)

    content = output_path.read_text(encoding="utf-8")
    assert "Alpha" in content and "Second chapter." in content
    assert "<" not in content
