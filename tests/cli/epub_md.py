"""CLI tests for EPUB and Markdown conversions."""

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


def testMdToEpub(tmp_path: Path, checkEpub: Callable[[Path], dict[str, bytes]]) -> None:
    """Verify Markdown becomes a valid EPUB split into chapters with images embedded.

    Parameters:
        tmp_path: Temporary directory provided by pytest.
        checkEpub: EPUB structural validator fixture.

    Returns:
        None.
    """

    from PIL import Image

    (tmp_path / "img").mkdir()
    Image.new("RGB", (4, 4), "red").save(tmp_path / "img" / "dot.png")
    Image.new("RGB", (4, 4), "blue").save(tmp_path / "img" / "dot.webp")
    input_path = tmp_path / "guide.md"
    input_path.write_text(
        "# Setup\n\nSee [usage](#usage) and ![dot](img/dot.png) ![w](img/dot.webp)\n\n"
        "```python\nprint('x < y')\n```\n\n"
        "# Usage\n\n| a | b |\n|---|---|\n| 1 | 2 |\n\n"
        "![remote](https://example.com/x.png) [other](other.md)\n",
        encoding="utf-8",
    )
    output_path = tmp_path / "guide.epub"

    _convert(input_path, output_path)

    members = checkEpub(output_path)
    assert "OEBPS/section1.xhtml" in members
    assert "OEBPS/section2.xhtml" in members
    assert "OEBPS/images/img1.png" in members
    assert "OEBPS/images/img2.png" in members  # webp re-encoded as png
    first = members["OEBPS/section1.xhtml"].decode()
    second = members["OEBPS/section2.xhtml"].decode()
    assert 'href="section2.xhtml#usage"' in first
    assert "print(&#x27;x &lt; y&#x27;)" in first or "print('x &lt; y')" in first
    assert "[remote]" in second and "example.com" not in second
    assert "other.md" not in second and "other" in second
    assert b"<dc:title>Setup</dc:title>" in members["OEBPS/content.opf"]


def testEpubToMd(tmp_path: Path) -> None:
    """Verify EPUB files can be converted into Markdown files.

    Parameters:
        tmp_path: Temporary directory provided by pytest.

    Returns:
        None.
    """

    output_path = tmp_path / "out.md"
    _convert(_makeEpub(tmp_path), output_path)

    content = output_path.read_text(encoding="utf-8")
    assert "# Alpha" in content
    assert "*chapter*" in content
    assert "# Beta" in content
