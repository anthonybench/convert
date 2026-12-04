"""Programmatic API for using sleepyconvert as a library.

Unlike the CLI, these functions never read or write the shared sleepy config
(``~/sleepyconfig/params.yml``), never archive outputs and never print, which
makes them safe to call from services and containers:

```python
from sleepyconvert.api import convertFile

convertFile("notes.md", "notes.epub")
```
"""

from __future__ import annotations

from pathlib import Path

from sleepyconvert.core.config import SUPPORTED_EXTENSIONS
from sleepyconvert.utils import getConversionHandler

__all__ = ["canConvert", "convertFile", "SUPPORTED_EXTENSIONS"]


def _extensionCategory(extension: str) -> str | None:
    """Return the category of a lowercase, dot-less extension.

    Parameters:
        extension: The extension, e.g. ``md``.

    Returns:
        The category name, or ``None`` when unsupported.
    """

    for category_name, extensions in SUPPORTED_EXTENSIONS.items():
        if extension in extensions:
            return category_name
    return None


def canConvert(input_extension: str, output_extension: str) -> bool:
    """Report whether a conversion between two extensions is supported.

    Parameters:
        input_extension: The source extension, with or without a leading dot.
        output_extension: The destination extension, with or without a leading dot.

    Returns:
        ``True`` when both extensions share a category and differ.
    """

    source = input_extension.lower().lstrip(".")
    target = output_extension.lower().lstrip(".")
    category = _extensionCategory(source)
    return category is not None and source != target and category == _extensionCategory(target)


def convertFile(input_path: Path | str, output_path: Path | str) -> Path:
    """Convert a file, inferring the conversion from both paths' extensions.

    Parameters:
        input_path: The existing source file.
        output_path: The destination file; parent directories are created.

    Returns:
        The resolved output path.

    Raises:
        FileNotFoundError: When the input file does not exist.
        ValueError: When the extension pair is not a supported conversion.
    """

    source = Path(input_path).expanduser().resolve()
    target = Path(output_path).expanduser().resolve()
    source_extension = source.suffix.lower().lstrip(".")
    target_extension = target.suffix.lower().lstrip(".")

    if not canConvert(source_extension, target_extension):
        raise ValueError(f"Unsupported conversion: .{source_extension} -> .{target_extension}")
    if not source.is_file():
        raise FileNotFoundError(f"Input file does not exist: {source}")

    handler = getConversionHandler(
        input_extension=source_extension, output_extension=target_extension
    )
    target.parent.mkdir(parents=True, exist_ok=True)
    handler(source, target)
    return target
