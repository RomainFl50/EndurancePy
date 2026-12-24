"""Rebuild the 2024 WEC LMGT3 teams trophy from race and Hyperpole results."""

import pandas as pd

import endurancepy as ep


def lmgt3() -> ep.Standings:
    season = ep.get_season(2024, "WEC")
    season.load(sessions=("Race", "Hyperpole LMGT3", "Hyperpole"), laps=False)
    races = season.results()
    if set(races.RoundNumber) != set(season.schedule.RoundNumber) or races.empty:
        raise ValueError("Missing race classifications")
    poles = pd.concat([season.results("Hyperpole LMGT3"), season.results("Hyperpole")])

    # In 2024 the Qatar LMGT3 field was the championship entry list.
    entries = races.loc[
        (races.RoundNumber == 1) & (races.Class == "LMGT3"), "CarNumber"
    ]
    rounds, names = [], []
    for number, race in races[races.CarNumber.isin(entries)].groupby("RoundNumber"):
        pole = poles[(poles.RoundNumber == number) & poles.CarNumber.isin(entries)]
        if pole.empty:
            raise ValueError(f"Missing LMGT3 Hyperpole for round {number}")
        race = race.copy()
        race["PositionInClass"] = race.Position.rank(method="min")
        race["QualifyingPositionInClass"] = race.CarNumber.map(
            pole.set_index("CarNumber").Position.rank(method="min")
        )
        rounds.append(race)
        names.append(race.EventName.iloc[0])
    return ep.compute_standings(
        rounds, points="wec_2024", per_class=True, round_names=names
    )


if __name__ == "__main__":
    print(lmgt3().to_string(index=False))
