"""Season form and qualifying comparisons with synthetic classifications and laps."""

import pandas as pd
import pytest

import endurancepy as ep
from endurancepy.core import Laps, Session, SessionResults
from endurancepy.exceptions import SessionNotAvailableError

td = pd.Timedelta


@pytest.fixture
def race():
    session = Session(2024, ep.Series.WEC, "Test", "Race")
    session._results = SessionResults(
        {
            "CarNumber": ["01", "2", "3", "4"],
            "Class": ["P", "GT", "GT", "GT"],
            "Position": [1, 2, 3, 4],
            "PositionInClass": [1, 1, 2, 3],
            "Status": ["Classified"] * 3 + [" Retired "],
            "Manufacturer": ["Enso", "ENSO", "Other", "Enso"],
            "Crew": ["Al", "René Blanc; Li", "Ben", "LI; Blanc Rene"],
            "BestLapTime": [td("1s")] * 4,
        },
        index=[1, 2, 2, 3],
        session=session,
    )
    # Car 2 has two fully green laps (102, 106). Lap 4 resumes after SF.
    session._laps = Laps(
        {
            "CarNumber": ["2"] * 8 + ["3", "3", "4", "4"],
            "LapNumber": [*range(1, 9), 1, 2, 1, 2],
            "TrackStatus": ["GF", "GF", "SF"] + ["GF"] * 9,
            "LapTime": pd.to_timedelta(
                [95, 102, 190, 130, 106, 170, 140, None, 110, 100, 120, 110], unit="s"
            ),
            "PitInTime": [None] * 5 + [td("1s")] + [None] * 6,
            "PitOutTime": [None] * 6 + [td("2s")] + [None] * 5,
        },
        session=session,
    )
    return session


@pytest.fixture
def order():
    return pd.DataFrame(
        {
            "CarNumber": [3, 2, 4, 1],
            "QualifyingPositionInClass": [1, 3, 2, 1],
            "QualifyingPosition": [2, 4, 3, 1],
            "BestLapTime": [td("99s"), td("100s"), td("100s"), td("95s")],
        },
        index=[7, 7, 4, 1],
    )


def test_order_and_pace(race, order):
    copies = [frame.copy() for frame in (race.results, race.laps, order)]
    table = ep.qualifying_vs_race({4: race}, {4: order}, round_names=["Le Mans"])
    assert table.RoundNumber.tolist() == [4] * 4
    assert table.EventName.tolist() == ["Le Mans"] * 4
    cars = table.set_index("CarNumber")
    assert pd.isna(cars.loc["01", "QualifyingPosition"])  # leading zero matters
    assert cars.loc["2", "PlacesGainedInClass"] == 2
    assert cars.loc["2", "PlacesGained"] == 2
    assert cars.loc["3", "PlacesGainedInClass"] == -1
    assert cars.loc["3", "PlacesGained"] == -1
    assert not cars.loc["4", "Classified"]
    assert cars.loc["4", "QualifyingPositionInClass"] == 2
    for name in ("FinishPosition", "PlacesGained"):
        for suffix in ("", "InClass"):
            assert str(cars[name + suffix].dtype) == "Int64"
            assert pd.isna(cars.loc["4", name + suffix])
    assert cars.loc["2", "RaceMedianLap"] == td("104s")
    assert cars.loc["2", "RaceBestLap"] == td("102s")
    assert cars.loc["2", "RaceToQualifyingDelta"] == td("4s")
    assert cars.loc["2", "RaceToQualifyingPct"] == pytest.approx(4)
    for frame, copy in zip((race.results, race.laps, order), copies, strict=True):
        pd.testing.assert_frame_equal(frame, copy)


def test_lap_selection(race, order):
    all_flags = ep.qualifying_vs_race([race], [order], green_only=False)
    assert all_flags.iloc[1].RaceMedianLap == td("106s")
    assert all_flags.iloc[1].RaceBestLap == td("95s")
    race._laps = race.laps.drop(columns="TrackStatus")
    form = ep.season_form([race.results])
    assert form.iloc[1].RaceMedianLap == td("118s")
    race.laps["PitInTime"] = td("1s")
    assert ep.season_form([race]).RaceMedianLap.isna().all()
    assert ep.season_form([race], green_only=False).iloc[1].RaceMedianLap == td("130s")


def test_nonpositive_times_do_not_count_as_clean_laps(race, order):
    race._laps = Laps(
        {
            "CarNumber": ["2"] * 4 + ["3"] * 2,
            "LapNumber": [1, 2, 3, 4, 1, 2],
            "TrackStatus": ["GF"] * 6,
            "LapTime": pd.to_timedelta([None, 0, -1, 102, 0, -1], unit="s"),
        }
    )
    cars = ep.qualifying_vs_race([race], [order]).set_index("CarNumber")
    assert cars.loc["2", "RaceBestLap"] == cars.loc["2", "RaceMedianLap"] == td("102s")
    assert cars.loc["2", "RaceToQualifyingDelta"] == td("2s")
    assert pd.isna(cars.loc["3", "RaceMedianLap"])
    # Invalid clean times must not suppress the fallback to a valid pit lap.
    race.laps["PitInTime"] = [None, None, None, td("1s"), None, None]
    form = ep.season_form([race], green_only=False).set_index("CarNumber")
    assert form.loc["2", "RaceMedianLap"] == td("102s")
    assert pd.isna(form.loc["3", "RaceBestLap"])


def test_group_pace_and_form_stay_within_round_and_class():
    def session(numbers, positions, medians):
        race = Session(2024, ep.Series.WEC, "Test", "Race")
        race._results = SessionResults(
            {
                "CarNumber": numbers,
                "Class": ["P"] * 3 + ["GT"] * 2,
                "Manufacturer": ["A"] * 3 + ["B", "C"],
                "PositionInClass": positions,
            }
        )
        race._laps = Laps(
            {
                "CarNumber": [n for car in numbers for n in (car.strip(), car)],
                "LapNumber": [2, 3] * 5,
                "LapTime": pd.to_timedelta(
                    [t + offset for t in medians for offset in (-1, 1)], unit="s"
                ),
            }
        )
        return race

    races = {
        3: session(
            ["1", "2", "4", "3", "5"], [1, 3, 2, 1, 2], [120, 100, 110, 150, 125]
        ),
        2: session(
            [" 1 ", "2", "3", "4", "5"], [3, 1, 2, 2, 1], [95, 90, 80, 110, 100]
        ),
    }
    cars = ep.season_form(races, by="CarNumber")
    assert cars.RoundNumber.tolist() == [2] * 5 + [3] * 5
    assert cars.CarNumber.iloc[0] == "1"
    assert cars.ClassPaceGapPct.tolist() == [18.75, 12.5, 0, 10, 0, 20, 0, 10, 20, 0]
    changes = cars[cars.RoundNumber == 3].set_index("CarNumber").FinishChangeInClass
    assert changes["1"] == 2 and changes["2"] == -2
    assert changes.loc[["3", "4"]].isna().all()  # changed class

    makes = ep.season_form(races, by="Manufacturer")
    first = makes[(makes.RoundNumber == 2) & (makes.Manufacturer == "A")].iloc[0]
    assert first.Cars == 3 and first.Classified
    assert pd.isna(first.FinishPosition) and first.FinishPositionInClass == 1
    assert first.RaceBestLap == td("79s")
    assert first.RaceMedianLap == td("90s")
    assert first.ClassPaceGapPct == 12.5


@pytest.mark.parametrize("by", ["Manufacturer", "Crew"])
def test_grouped_form_by_class(race, by):
    later = pd.DataFrame(race.results.iloc[[1, 2]]).assign(
        Manufacturer=["Enso", "Other"],
        Crew=["Li; Rene Blanc", "Ben"],
        Position=[3, 2],
        PositionInClass=[2, 1],
    )
    table = ep.season_form({5: later, 2: race, 3: later}, by=by)
    assert table.RoundNumber.unique().tolist() == [2, 3, 5]
    assert len(table[table.Class == "P"]) == 1
    group = table[(table.Class == "GT") & (table[by] == later.iloc[0][by])]
    assert group.Cars.tolist() == [2, 1, 1]
    first = group.iloc[0]
    assert first.Classified and first.Status == "Classified"
    assert first.FinishPosition == 2 and first.FinishPositionInClass == 1
    assert first.RaceMedianLap == td("107s")  # (104 + 110) / 2
    assert first.ClassPaceGap == td("7s")
    assert first.ClassPaceGapPct == pytest.approx(7)
    assert group.iloc[1].FinishChangeInClass == -1
    assert pd.isna(group.iloc[2].FinishChangeInClass)  # round 4 missing
    assert pd.isna(group.iloc[1].RaceMedianLap)


def test_missing_hyperpole_and_classification_only(race):
    race._laps = None
    q = pd.DataFrame(race.results)
    order = ep.qualifying_order({"Qualifying": q, "Hyperpole": q.iloc[:0]})
    table = ep.qualifying_vs_race([race], [order])
    assert table.QualifyingPositionInClass.isna().all()
    assert table.PlacesGainedInClass.isna().all()
    assert table.QualifyingBestLap.notna().all()
    assert table.RaceBestLap.isna().all()
    assert table.RaceMedianLap.isna().all()
    assert table.RaceToQualifyingPct.isna().all()
    assert table.RaceToQualifyingDelta.isna().all()


def test_crew_identity_keeps_driver_boundaries():
    rows = pd.DataFrame(
        {
            "CarNumber": [1, 2, 3],
            "Class": ["GT"] * 3,
            "Crew": ["Al Lee; Bo Yu", "Yu Bo;Lee Al", "Al Yu; Bo Lee"],
        }
    )
    crews = ep.season_form([rows], by="Crew")
    assert crews.set_index("Crew").Cars.to_dict() == {
        "Yu Bo;Lee Al": 2,
        "Al Yu; Bo Lee": 1,
    }


def test_named_mapping_and_class_spelling(race, order):
    later = pd.DataFrame(race.results.iloc[[1]]).assign(
        Class="gt", Manufacturer=" Énso ", PositionInClass=2
    )
    races = {"Spa": race, "Le Mans": later}
    makes = ep.season_form(races, by="Manufacturer")
    group = makes[(makes.Class == "gt") & (makes.Manufacturer == "Énso")]
    assert group.EventName.tolist() == ["Spa", "Le Mans"]
    assert group.iloc[1].FinishChangeInClass == -1
    result = ep.qualifying_vs_race(races, {"Le Mans": None, "Spa": order})
    assert result.iloc[1].PlacesGainedInClass == 2
    assert pd.isna(result.iloc[-1].PlacesGainedInClass)
    with pytest.raises(ValueError, match="round_names"):
        ep.season_form(races, round_names=["A", "B"])
    with pytest.raises(ValueError, match="qualifying"):
        ep.qualifying_vs_race(races, {"Le Mans": None, "Imola": order})


def test_missing_pace_in_group(race):
    race._laps = race.laps[race.laps.CarNumber != "4"]
    table = ep.season_form([race], by="Manufacturer")
    group = table[(table.Class == "GT") & (table.Manufacturer == "Enso")].iloc[0]
    assert group.Cars == 2 and group.RaceMedianLap == td("104s")
    assert group.ClassPaceGap == td("4s")


def test_conflicting_qualifying_class(race, order):
    with pytest.raises(ValueError, match=r"Round 4 .*Le Mans.*Class.*2, 3, 4"):
        ep.qualifying_vs_race(
            {4: race}, {4: order.assign(Class="P")}, round_names=["Le Mans"]
        )


def test_season(mock_manifests, monkeypatch, race, order):
    mock_manifests(
        [
            f"Results/13_2024/{event}/267_FIA WEC/202405041330_Race/"
            "01_Classification.CSV"
            for event in ("01_TEST", "03_LE MANS")
        ],
        seasons=("13_2024",),
    )
    season = ep.get_season(2024, "WEC")
    assert ep.qualifying_vs_race(season).empty
    season._sessions = {(1, "race"): race, (3, "race"): race}
    supplied = ep.qualifying_vs_race(season, {1: order, 3: None})
    assert supplied.RoundNumber.unique().tolist() == [1, 3]
    assert supplied.EventName.unique().tolist() == ["TEST", "LE MANS"]
    assert ep.season_form(season).RoundNumber.equals(supplied.RoundNumber)

    def fetch(event):
        if event["RoundNumber"] == 3:
            raise SessionNotAvailableError("missing")
        return order

    monkeypatch.setattr("endurancepy.trends.qualifying_order", fetch)
    pd.testing.assert_frame_equal(ep.qualifying_vs_race(season), supplied)


def test_partial_results_and_generator():
    results = pd.DataFrame(
        {"CarNumber": [8, None], "PositionInClass": [2, 1], "EventName": ["Spa", "Spa"]}
    )
    order = pd.DataFrame(
        {"CarNumber": ["8"], "QualifyingPositionInClass": [3], "BestLapTime": [td(0)]}
    )
    table = ep.qualifying_vs_race(iter([pd.DataFrame(), results]), [None, order])
    row = table.iloc[0]
    assert len(table) == 1 and row.RoundNumber == 2 and row.EventName == "Spa"
    assert row.PlacesGainedInClass == 1 and pd.isna(row.PlacesGained)
    assert pd.isna(row.QualifyingBestLap)
    # Unlike a class-only table, an explicitly empty overall place withholds
    # the finish even if the source still gives an ordinal within the class.
    withheld = ep.season_form([results.assign(Position=pd.NA)]).iloc[0]
    assert not withheld.Classified and pd.isna(withheld.FinishPositionInClass)
    assert ep.season_form([results], by="Crew").empty
    assert ep.season_form([pd.DataFrame({"Position": [1]})]).empty


@pytest.mark.parametrize("status", ["DNF", "NC", "Disqualified", "DQ", "EXC", "DNS"])
def test_unclassified(status):
    frame = pd.DataFrame({"CarNumber": [7], "Status": [status], "Position": [1]})
    row = ep.season_form([frame]).iloc[0]
    assert not row.Classified and pd.isna(row.FinishPosition)


def test_empty_schemas(race, order):
    for empty, full in (
        (ep.season_form([]), ep.season_form([race])),
        (ep.season_form({}, by="Crew"), ep.season_form([race], by="Crew")),
        (ep.qualifying_vs_race([]), ep.qualifying_vs_race([race], [order])),
    ):
        assert empty.empty
        assert empty.dtypes.equals(full.dtypes)
        assert str(empty.RaceMedianLap.dtype) == "timedelta64[ns]"
        assert str(empty.Classified.dtype) == "boolean"


@pytest.mark.parametrize(
    "kwargs",
    [
        {"by": "Team"},
        {"green_only": 1},
        {"round_names": []},
        {"round_names": "A"},
        {"round_names": [1]},
    ],
)
def test_bad_options(race, kwargs):
    with pytest.raises(ValueError):
        ep.season_form([race], **kwargs)


@pytest.mark.parametrize(
    "orders", [None, [], [1], {2: None}, {True: None}, [pd.DataFrame({"x": [1]})]]
)
def test_bad_orders(race, orders):
    with pytest.raises(ValueError, match="qualifying"):
        ep.qualifying_vs_race([race], orders)


def test_bad_inputs(race, order):
    for source in ({False: race}, {0: race}, [1], None):
        with pytest.raises(ValueError):
            ep.season_form(source)
    with pytest.raises(ValueError, match="green_only"):
        ep.qualifying_vs_race([], green_only=None)
    with pytest.raises(ValueError, match="CarNumber"):
        ep.qualifying_vs_race([race], [pd.concat([order, order])])
    with pytest.raises(ValueError, match="CarNumber"):
        ep.season_form([pd.concat([race.results, race.results])])
    with pytest.raises(ValueError, match="Position"):
        ep.season_form([race.results.assign(Position=1.5)])
