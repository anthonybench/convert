"""CLI tests for EPUB and HTML conversions."""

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


def testHtmlToEpub(tmp_path: Path, checkEpub: Callable[[Path], dict[str, bytes]]) -> None:
    """Verify messy HTML is sanitized into a valid EPUB.

    Parameters:
        tmp_path: Temporary directory provided by pytest.
        checkEpub: EPUB structural validator fixture.

    Returns:
        None.
    """

    input_path = tmp_path / "page.html"
    input_path.write_text(
        "<html><head><title>My Page</title><style>p{}</style></head><body>"
        "<main><p onclick='x()' style='color:red'>Hello&nbsp;there<br>world"
        "<o:p>word</o:p><my-widget @click='y'>widget</my-widget></p>"
        "<script>alert(1)</script><img src='missing.png'></main></body></html>",
        encoding="utf-8",
    )
    output_path = tmp_path / "page.epub"

    _convert(input_path, output_path)

    members = checkEpub(output_path)
    chapter = members["OEBPS/section1.xhtml"].decode()
    assert "Hello" in chapter and "world" in chapter and "widget" in chapter
    assert "alert" not in chapter and "onclick" not in chapter and "style=" not in chapter
    assert b"<dc:title>My Page</dc:title>" in members["OEBPS/content.opf"]


def testEpubToHtml(tmp_path: Path) -> None:
    """Verify EPUB files can be converted into a single HTML page.

    Parameters:
        tmp_path: Temporary directory provided by pytest.

    Returns:
        None.
    """

    output_path = tmp_path / "out.html"
    _convert(_makeEpub(tmp_path), output_path)

    content = output_path.read_text(encoding="utf-8")
    assert "<title>Alpha</title>" in content
    assert "<em>chapter</em>" in content
    assert "Second chapter." in content
