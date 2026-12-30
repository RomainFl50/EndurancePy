"""Private addresses accidentally passed to local readers."""

import traceback
from pathlib import Path
from urllib.request import OpenerDirector

import pandas as pd
import pytest

import endurancepy as ep
from endurancepy._local import read_local


class _Source:
    def __init__(self, path: str):
        self.path = path

    def __fspath__(self) -> str:
        return self.path

    def __str__(self) -> str:
        return "display.csv"


def _additional(source):
    ep.entry_metadata(pd.DataFrame({"CarNumber": ["007"]}), source)


@pytest.mark.parametrize(
    "reader",
    [
        ep.read_analysis,
        ep.read_weather,
        ep.read_classification,
        ep.entry_metadata,
        _additional,
        ep.read_export,
    ],
)
@pytest.mark.parametrize(
    "name",
    [
        "https://user:PRIVATE@example.test/results.csv",
        "example.test/laps.csv?token=PRIVATE.csv",
        "./laps.csv?token=PRIVATE.csv",
        "./race.parquet#PRIVATE.parquet",
        "example.test/results#PRIVATE.parquet",
        "https://example.test/PRIVATE.parquet",
        "user:PRIVATE@example.test/",
    ],
)
def test_local_error(reader, name, caplog, monkeypatch):
    def unexpected(*args, **kwargs):
        pytest.fail("The local reader tried to open a URL")

    monkeypatch.setattr(OpenerDirector, "open", unexpected)
    for source in (name, _Source(name)):
        if reader is ep.read_export and name.endswith("/"):
            with pytest.raises(ValueError, match="Expected a .csv"):
                reader(source)
            continue
        with pytest.raises(OSError) as caught:
            reader(source)
        error = caught.value
        assert "PRIVATE" not in str(error.filename)
        assert "PRIVATE" not in "".join(traceback.format_exception(error))
        assert "PRIVATE" not in caplog.text


@pytest.mark.parametrize("reader", [ep.read_analysis, ep.read_export])
@pytest.mark.parametrize("name", ["équipe #1.csv", "a@b.parquet", "absent/laps.csv"])
def test_missing_local_file_keeps_its_name(tmp_path: Path, reader, name):
    path = tmp_path / name
    with pytest.raises(FileNotFoundError) as caught:
        reader(_Source(str(path)))
    assert caught.value.filename == str(path)


@pytest.mark.parametrize(
    "name", ["//user:PRIVATE@host/share/a.csv", "//host/share/a?token=PRIVATE.csv"]
)
def test_private_address_never_opens_a_share(name):
    for source in (name, Path(name)):
        with pytest.raises(OSError) as caught:
            read_local(source, lambda _: pytest.fail("share lookup"))
        assert "PRIVATE" not in str(caught.value)


def test_local_share_with_a_number_sign():
    name = "//server/share/race #1.csv"
    assert read_local(name, lambda path: path.name) == "race #1.csv"


@pytest.mark.parametrize(
    "name", [r"\\?\C:\archive\race.csv", r"\\?\UNC\server\share\race.csv"]
)
def test_extended_windows_paths_are_passed_through(name):
    assert read_local(name, lambda path: path) == Path(name)
