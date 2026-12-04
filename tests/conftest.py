"""Shared pytest fixtures for sleepyconvert tests."""

from __future__ import annotations

from pathlib import Path

import pytest

from sleepyconvert.core.sleepy_params import (
    DEFAULT_PARAMS_SNIPPET,
    PARAMS_PATH_ENV_VAR,
)


@pytest.fixture(autouse=True)
def isolatedSleepyConfig(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Point the shared sleepy config at a throwaway file for every test.

    Pre-seeding the file keeps tests from writing to the real
    ``~/sleepyconfig`` and avoids the first-run "wrote defaults" message in
    command output.

    Parameters:
        tmp_path: Pytest temporary directory fixture.
        monkeypatch: Pytest monkeypatch fixture.

    Returns:
        The path to the isolated params file.
    """

    params_path = tmp_path / "sleepyconfig" / "params.yml"
    params_path.parent.mkdir(parents=True, exist_ok=True)
    params_path.write_text(DEFAULT_PARAMS_SNIPPET, encoding="utf-8")
    monkeypatch.setenv(PARAMS_PATH_ENV_VAR, str(params_path))
    return params_path


def _checkEpub(epub_path: Path) -> dict[str, bytes]:
    """Assert an EPUB is structurally valid and return its members.

    Checks the ``mimetype`` entry comes first and is stored uncompressed, that the
    container points at a parseable OPF, that every manifest item exists, and
    that every XHTML/XML member is well-formed.

    Parameters:
        epub_path: The EPUB file to check.

    Returns:
        Mapping of member name to its bytes.
    """

    import zipfile
    from xml.etree import ElementTree

    with zipfile.ZipFile(epub_path) as archive:
        infos = archive.infolist()
        assert infos[0].filename == "mimetype"
        assert infos[0].compress_type == zipfile.ZIP_STORED
        members = {info.filename: archive.read(info.filename) for info in infos}

    assert members["mimetype"] == b"application/epub+zip"
    for name, data in members.items():
        if name.endswith((".xhtml", ".xml", ".opf", ".ncx")):
            ElementTree.fromstring(data.replace(b"<!DOCTYPE html>", b""))

    container = ElementTree.fromstring(members["META-INF/container.xml"])
    opf_path = container.find(".//{*}rootfile").attrib["full-path"]
    package = ElementTree.fromstring(members[opf_path])
    opf_dir = opf_path.rsplit("/", 1)[0]
    for item in package.iterfind(".//{*}manifest/{*}item"):
        assert f"{opf_dir}/{item.attrib['href']}" in members
    return members


@pytest.fixture
def checkEpub() -> object:
    """Provide the EPUB structural validator to tests.

    Returns:
        A callable ``(epub_path) -> dict[str, bytes]``.
    """

    return _checkEpub
