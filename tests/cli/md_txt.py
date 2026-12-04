"""CLI tests for Markdown and plain-text conversions."""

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


def testMdToTxt(tmp_path: Path) -> None:
    """Verify .md files can be converted into .txt files.

    Parameters:
        tmp_path: Temporary directory provided by pytest.

    Returns:
        None.
    """

    input_path = tmp_path / "sample.md"
    input_path.write_text("# Hello\n\n**World**\n", encoding="utf-8")
    output_path = tmp_path / "sample.txt"

    _convert(input_path, output_path)

    content = output_path.read_text(encoding="utf-8")
    assert "Hello" in content and "World" in content and "**" not in content


def testTxtToMd(tmp_path: Path) -> None:
    """Verify .txt files can be converted into .md files.

    Parameters:
        tmp_path: Temporary directory provided by pytest.

    Returns:
        None.
    """

    input_path = tmp_path / "sample.txt"
    input_path.write_text("Hello\n\nWorld\n", encoding="utf-8")
    output_path = tmp_path / "sample.md"

    _convert(input_path, output_path)

    content = output_path.read_text(encoding="utf-8")
    assert "Hello" in content and "World" in content
