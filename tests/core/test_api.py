"""Tests for the programmatic library API."""

from __future__ import annotations

from pathlib import Path

import pytest

from sleepyconvert.api import canConvert, convertFile


def testCanConvert() -> None:
    """Verify conversion support is reported per category.

    Returns:
        None.
    """

    assert canConvert("md", "epub")
    assert canConvert(".PDF", ".epub")
    assert canConvert("txt", "html")
    assert not canConvert("md", "md")
    assert not canConvert("csv", "epub")
    assert not canConvert("docx", "epub")


def testConvertFileLeavesSleepyConfigAlone(tmp_path: Path, isolatedSleepyConfig: Path) -> None:
    """Verify the API converts without reading or writing the sleepy config.

    Parameters:
        tmp_path: Temporary directory provided by pytest.
        isolatedSleepyConfig: The isolated params file fixture.

    Returns:
        None.
    """

    isolatedSleepyConfig.unlink()
    source = tmp_path / "a.md"
    source.write_text("# Title\n\nBody\n", encoding="utf-8")

    result = convertFile(source, tmp_path / "nested" / "a.epub")

    assert result == (tmp_path / "nested" / "a.epub").resolve()
    assert result.is_file()
    assert not isolatedSleepyConfig.exists()


def testConvertFileRejectsBadInput(tmp_path: Path) -> None:
    """Verify unsupported pairs and missing inputs raise.

    Parameters:
        tmp_path: Temporary directory provided by pytest.

    Returns:
        None.
    """

    with pytest.raises(ValueError):
        convertFile(tmp_path / "a.csv", tmp_path / "a.epub")
    with pytest.raises(FileNotFoundError):
        convertFile(tmp_path / "missing.md", tmp_path / "a.epub")
