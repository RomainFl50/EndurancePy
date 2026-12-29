"""The maintainers' check of the whole archive, on an invented one."""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

from invented_race import SMALL_FIELD, race_files, without_column

_TOOL = Path(__file__).parents[1] / "tools" / "check_coverage.py"
_FOLDER = "Results/13_2024/04_LAC D'AMBRE/267_FIA WEC"


@pytest.fixture(scope="module")
def tool() -> ModuleType:
    spec = importlib.util.spec_from_file_location("check_coverage", _TOOL)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def files() -> Any:
    return race_files(field=SMALL_FIELD, hours=2.0)


@pytest.fixture
def run(
    tool: ModuleType,
    mock_manifests: Any,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> Any:
    """Check an archive given as ``path: content`` and return its races."""

    def install(archive: dict[str, bytes]) -> list[dict[str, Any]]:
        mock_manifests([f"{_FOLDER}/{path}" for path in archive], seasons=("13_2024",))

        def download(url: str) -> bytes:
            return next(
                content
                for path, content in archive.items()
                if url.endswith(path.replace(" ", "%20"))
            )

        monkeypatch.setattr("endurancepy.alkamel.client.download", download)
        monkeypatch.setattr(tool, "_run_analyses", lambda session: [])
        tool.main([str(tmp_path), "--series", "WEC", "--jobs", "1"])
        races: list[dict[str, Any]] = json.loads(
            (tmp_path / "races.json").read_text(encoding="utf-8")
        )
        return races

    return install


def test_a_race_without_defect_only_lacks_what_it_does_not_give(
    run: Any, files: Any, tmp_path: Path
) -> None:
    race = "202406151500_Race"
    [entry] = run(
        {
            f"{race}/23_Analysis_Race.CSV": files.analysis,
            f"{race}/05_Classification_Race.CSV": files.classification,
            f"{race}/26_Weather_Race.CSV": files.weather,
        }
    )

    # The invented race has neither sectors nor a direction of the wind.
    *sectors, wind = entry["findings"]
    assert [text[:18] for text in sectors] == [
        f"laps: Sector{n}Time " for n in (1, 2, 3)
    ]
    assert wind == "weather: nothing in WindDirection"
    assert entry["status"]["classification"] == entry["status"]["flags"] == "yes"
    assert entry["status"]["rain"] == "absent"
    assert entry["status"]["driver categories"] == "absent"
    table = (tmp_path / "coverage.md").read_text(encoding="utf-8")
    assert "| WEC | 2024 | 1 | partial | yes | yes | partial | absent |" in table


def test_what_is_missing_or_not_read_is_reported(
    run: Any, files: Any, tmp_path: Path
) -> None:
    race = "202406151500_Race"
    [entry] = run(
        {
            f"{race}/23_Analysis_Race.CSV": without_column(files.analysis, "CLASS"),
            f"{race}/2024_TRACK_RACE.CSV": b"",
        }
    )

    assert entry["status"]["laps"] == "partial"
    assert entry["status"]["classification"] == "absent"
    assert any(text.startswith("laps: Class missing") for text in entry["findings"])
    assert "files: '2024_TRACK_RACE.CSV' is not used" in entry["findings"]
    findings = (tmp_path / "findings.md").read_text(encoding="utf-8")
    assert "## files: N is not used (1)" in findings


def test_a_classification_that_stops_early_is_reported(run: Any, files: Any) -> None:
    short = race_files(field=SMALL_FIELD, hours=1.0)
    race = "202406151500_Race"
    [entry] = run(
        {
            f"{race}/23_Analysis_Race.CSV": files.analysis,
            f"{race}/05_Classification_Race.CSV": short.classification,
        }
    )

    assert entry["status"]["classification"] == "partial"
    assert "both: the classification stops before the laps" in entry["findings"]


def test_a_bad_file_does_not_hide_the_others(run: Any, files: Any) -> None:
    race = "202406151500_Race"
    [entry] = run(
        {
            f"{race}/23_Analysis_Race.CSV": files.analysis,
            f"{race}/05_Classification_Race.CSV": files.classification,
            f"{race}/26_Weather_Race.CSV": b"",
        }
    )

    assert entry["status"]["weather"] == "failed"
    assert entry["status"]["classification"] == entry["status"]["flags"] == "yes"
    assert any(text.startswith("load: weather: ") for text in entry["findings"])


@pytest.mark.parametrize(
    ("column", "finding"),
    [
        ("TOTAL_TIME", "classification: Time missing"),
        ("FL_TIME", "classification: BestLapTime missing"),
        ("LAPS", "classification: Laps missing"),
    ],
)
def test_a_classification_without_its_figures_is_partial(
    run: Any, files: Any, column: str, finding: str
) -> None:
    race = "202406151500_Race"
    [entry] = run(
        {
            f"{race}/23_Analysis_Race.CSV": files.analysis,
            f"{race}/05_Classification_Race.CSV": without_column(
                files.classification, column
            ),
        }
    )

    assert entry["status"]["classification"] == "partial"
    assert any(text.startswith(finding) for text in entry["findings"])


@pytest.mark.parametrize(
    ("label", "expected"),
    [
        ("Race", True),
        ("Race2", True),
        ("Road to Le Mans Race 1", True),
        ("Race (Final)", True),
        ("Qualifying - Race 1", False),
        ("Free Practice 1", False),
    ],
)
def test_the_names_of_a_race(tool: ModuleType, label: str, expected: bool) -> None:
    assert bool(tool._RACE.fullmatch(label)) is expected


def test_a_sensor_at_zero_is_reported(run: Any, files: Any) -> None:
    header, *rows = files.weather.decode().strip().split("\n")
    column = header.split(";").index("PRESSURE")
    lines = [row.split(";") for row in rows]
    zeros = [";".join([*r[:column], "0", *r[column + 1 :]]) for r in lines]
    race = "202406151500_Race"
    [entry] = run(
        {
            f"{race}/23_Analysis_Race.CSV": files.analysis,
            f"{race}/26_Weather_Race.CSV": "\n".join([header, *zeros]).encode(),
        }
    )

    assert entry["status"]["weather"] == "partial"
    assert "weather: Pressure is always 0" in entry["findings"]


def test_two_races_with_the_same_name_are_both_checked(run: Any, files: Any) -> None:
    entries = run(
        {
            "202406151500_Race/23_Analysis_Race.CSV": files.analysis,
            "202406171500_Race/23_Analysis_Race.CSV": without_column(
                files.analysis, "CLASS"
            ),
        }
    )

    assert len(entries) == 2
    lacks = ["laps: Class missing" in str(entry["findings"]) for entry in entries]
    assert lacks == [False, True]  # each one from its own folder
    for entry in entries:
        assert entry["status"]["laps"] != "failed"
        assert entry["status"]["flags"] == "yes"
        assert any("is ambiguous" in text for text in entry["findings"])


def test_the_files_never_go_in_a_git_repository(
    tool: ModuleType, tmp_path: Path
) -> None:
    (tmp_path / ".git").mkdir()

    with pytest.raises(SystemExit, match="Git repository"):
        tool.main([str(tmp_path / "data")])
