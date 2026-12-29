# Plan de test manuel — 0.6.0 (stratégie approfondie)

Objectif : vérifier sur des **données réelles** (portail Al Kamel) tout ce qui a
été ajouté par la 0.6.0, la suite offline étant déjà verte. Périmètre :

- Dates : `LapStartDate`, `Session.start`, `Session.observed_duration`, `date=`
  pour un fichier local, et `Hour` corrigé avant 2016.
- `endurancepy.track_intervals(source, cars=, pair=, in_class=)` — temps jusqu'à
  la voiture passée juste avant, à trois lignes par tour.
- `endurancepy.pit_stop_cost(source, window=)` — coût estimé de chaque arrêt.
- `endurancepy.undercuts(source, max_laps=, max_gap=)` — arrêts décalés entre
  rivales d'une même classe.
- `endurancepy.day_night_pace(source, night_start=, night_end=)` et
  `endurancepy.best_worst_stints(source, min_laps=)` — pilotes.
- Graphiques : `plot_strategy(..., show_stop_durations=True)`,
  `plot_race_trace(..., undercuts=True)`, et `SF` affiché comme voiture de sécurité.
- Cache : plus d'arrêt brutal à la sortie d'un script sous Linux.

## Critères de fin de la ROADMAP

| Critère | Où le vérifier |
|---|---|
| Un notebook raconte une course de 24 h et une de 6 h, toutes deux avec drapeaux | [`test_plan_0_6_0.ipynb`](../examples/test_plan_0_6_0.ipynb), parties A et B |
| Un échantillon d'arrêts correspond au document officiel | § 4 : Imola, Spa et Bahreïn 2024 |
| Les intervalles à l'arrivée correspondent à `GAP_PREVIOUS`, voitures du même tour | § 3 : 26 sur 26 au Mans ; 16 sur 22 à Spa, les 6 autres expliqués |
| Voitures doublées, secteurs manquants, arrêts décalés : tests synthétiques | § 0 |

## 0. Pré-requis

```bash
pip install -e ".[dev,interactive,plot]" pdfplumber notebook
python -m pytest -q -n auto   # attendu : tout passe (tests réseau ignorés)
python -m pytest -v tests/test_intervals.py tests/test_undercut.py tests/test_pit_cost.py
```

Les cas synthétiques demandés par la ROADMAP sont notamment :

- **voitures doublées** : `test_lapped_traffic_between_same_lap_finishers`,
  `test_lapped_at_the_closing_line` ;
- **secteurs manquants** : `test_missing_lines_and_ties` ;
- **arrêts décalés** : `test_undercut_at_equal_lap_count`,
  `test_same_lap_stops_excluded_but_both_can_face_a_third_car`,
  `test_session_and_defaults_at_three_laps_and_just_under_thirty_seconds`.

> **Version exécutable** : le notebook
> [`examples/test_plan_0_6_0.ipynb`](../examples/test_plan_0_6_0.ipynb) déroule
> ce plan sur Le Mans 2024 et Spa 2024, avec les contrôles automatisables imprimés
> en ✅/❌. Sa dernière cellule échoue s'il reste un ❌. Seuls le PDF d'Imola et de
> Bahreïn (§ 4) et les critères « à juger » ne s'y trouvent pas.

Le cache du notebook est dans le dossier temporaire du système, ou dans
`ENDURANCEPY_CACHE`. **Ne jamais le placer dans le dépôt.** Les chiffres ci-dessous
ont été relevés le 2026-12-25. Si Al Kamel corrige ses fichiers, un écart n'est pas
forcément une régression : comparer d'abord le nombre de tours.

## 1. Dates et durée

```python
import endurancepy as ep
from endurancepy import plotting

ep.Cache.enable_cache("/chemin/hors/du/depot")  # le dossier doit exister

le_mans = ep.get_session(2024, "WEC", "Le Mans", "Race")
le_mans.load()
spa = ep.get_session(2024, "WEC", "Spa", "Race")
spa.load()
print(spa.start, spa.observed_duration, spa.laps["Time"].max())
```

| | Le Mans 2024 | Spa 2024 |
|---|---|---|
| Tours, voitures | 15 593, 62 | 4 410, 37 |
| `start` | 15/06 16:00:26.602 | 11/05 13:01:04.011 |
| `observed_duration` | 24:06:24.548 | 7:56:26.580 |
| Dernière valeur de `Time` | 24:06:24.548 | 6:00:00.514 |

✅ Critères :
- Aucun tour sans date ; `LapStartDate + LapTime` retombe sur `Hour`, y compris
  après minuit au Mans et après le drapeau rouge de Spa.
- À Spa, la durée réelle dépasse l'horloge de session de près de deux heures :
  cette horloge s'est arrêtée pendant l'interruption.
- Fichier local sans `date=` : `LapStartDate` et `start` à `NaT`. Avec
  `date="2024-05-11"` : mêmes dates que la session.

`Hour` avant 2016 (fichiers à la minute près) :

```python
old = ep.get_session(2013, "WEC", "Silverstone", "Race")
old.load()
print(old.laps["Hour"].min(), old.laps["Hour"].max())  # 12.02 -> 18.02
plotting.add_day_night(plotting.plot_lap_evolution(old), old).show()
```

✅ Critères : `Hour` entre 12 h et 18 h 02, et **aucune** bande de nuit. Sur ces
fichiers, les dates peuvent être fausses d'une minute au plus.

## 2. Drapeaux

```python
print(spa.track_status)
```

✅ Critères :
- `SF` donne `SafetyCar`, jamais `SlowZone`. `Message` et `laps["TrackStatus"]`
  gardent `SF`.
- Le Mans : trois périodes `SF`, aucun drapeau rouge. Spa : premier drapeau rouge
  relevé à la ligne à 17:13:36.

## 3. `track_intervals`

```python
intervals = ep.track_intervals(le_mans)
print(intervals["Line"].value_counts())
final = ep.track_intervals(le_mans, pair=("50", "7"))
print(final[final["Line"].eq("Finish") & final["LapNumber"].eq(311)])  # 14.221 s
```

✅ Critères :
- 46 772 lignes au Mans, 13 227 à Spa ; aucun intervalle négatif.
- Les voitures à des tours différents sont présentes (`LapDifference != 0`).
- **Le Mans** : pour les 26 paires de voitures classées de suite dans le même tour,
  l'intervalle à l'arrivée égale l'écart officiel au millième.
- **Spa** : 16 paires sur 22. Les six autres touchent les n° 7, 85 ou 88, dont le
  temps au classement dépasse de 5 s exactement leur passage à la ligne.
  L'API donne les passages enregistrés : c'est attendu.
- Après le drapeau rouge de Spa, les intervalles se recalculent à l'identique avec
  les dates réelles.

## 4. `pit_stop_cost`

```python
costs = ep.pit_stop_cost(spa)
print(costs["Neutralised"].value_counts(dropna=False))
green = costs[costs["Neutralised"].eq(False).fillna(False)]
print(green.groupby("Class")[["PitTime", "Cost"]].median())
```

| | Le Mans 2024 | Spa 2024 |
|---|---|---|
| Visites (les mêmes que `pit_stops`) | 1 548 | 209 |
| Coûts estimés | 1 463 | 200 |
| Visites neutralisées | 362 | 59 |
| Coût médian Hypercar, hors neutralisation | 1:17.646 | 1:14.792 |
| Coût médian LMP2 | 1:29.270 | — |
| Coût médian LMGT3 | 1:21.122 | 1:10.732 |

✅ Critères :
- À Spa, sept visites (n° 12, 36, 51, 55, 60, 83, 91) n'ont pas de coût parce que la
  course était arrêtée : aucun coût n'atteint une heure.
- `Neutralised` est **manquant**, pas faux, quand la source n'a pas de drapeaux
  (Silverstone 2013).
- À juger : le coût médian est proche de `PitTime`. Un coût isolé contient aussi
  réparations, pénalités, trafic et erreurs : ne pas le lire seul.

### Le document officiel des arrêts

Le PDF donne les heures d'entrée et de sortie. Leur différence doit égaler `PitTime`.

```python
import io
import re
from collections import Counter

import pandas as pd
import pdfplumber

import endurancepy as ep
from endurancepy.alkamel import client

ROOT = "https://files.alkamelcloud.com/wec/results/13_2024/"
DOCUMENTS = {
    "Imola": "02_IMOLA/526_FIA%20WEC/202404211300_Race/Hour%206/"
    "20_PitStops_Race_Hour%206.PDF",
    "Spa": "03_SPA%20FRANCORCHAMPS/536_FIA%20WEC/202405111300_Race/Hour%206/"
    "20_PitStops_Race_Hour%206.PDF",
    "Bahrain": "08_BAHRAIN%20INTERNATIONAL%20CIRCUIT/575_FIA%20WEC/"
    "202411021400_Race/Hour%208/20_PitStops_Race_Hour%208.PDF",
}
CLOCK = r"(\d\d:\d\d:\d\d\.\d{3})"

for event, path in DOCUMENTS.items():
    with pdfplumber.open(io.BytesIO(client.download(ROOT + path))) as pdf:
        text = "\n".join(page.extract_text() for page in pdf.pages)
    official = Counter(
        pd.Timedelta(out) - pd.Timedelta(into)
        for into, out in re.findall(CLOCK + r"\D+?" + CLOCK, text)
    )
    race = ep.get_session(2024, "WEC", event, "Race")
    race.load()
    visits = ep.pit_stop_cost(race)
    same = official == Counter(visits["PitTime"].dropna())
    print(event, sum(official.values()), len(visits), same)
```

| Course | Arrêts dans le PDF | Visites | Durées identiques |
|---|---|---|---|
| Imola 2024 | 301 | 302 | oui |
| Spa 2024 | 207 | 209 | oui |
| Bahreïn 2024 | 285 | 288 | oui |

Les visites absentes des PDF (1, 2 et 3) n'ont ni tour de sortie ni `PitTime`, donc
pas de coût. **Ce que ce contrôle ne prouve pas** : la comparaison porte sur
l'ensemble des durées de la course, pas voiture par voiture, et aucun document
officiel ne donne le coût lui-même. Aucun PDF n'a été trouvé pour la course du Mans.

## 5. `undercuts`

```python
exchanges = ep.undercuts(le_mans)
swaps = exchanges[exchanges["Adjacent"] & exchanges["OrderChanged"]]
print(len(exchanges), len(swaps))
```

| `max_gap="30s"` | Le Mans 2024 | Spa 2024 |
|---|---|---|
| Échanges | 1 186 | 330 |
| `Adjacent` | 438 | 67 |
| `OrderChanged` | 298 | 46 |
| `Neutralised` | 143 | 81 |
| Places échangées entre voisines | 156 | 23 |

✅ Critères :
- Arrêts toujours décalés de 1 à 3 tours ; jamais deux arrêts au même tour.
- `GapBefore` et `GapAfter` se recalculent avec les dates réelles, drapeau rouge
  compris.
- Spa, n° 6 et 12 aux tours 94 et 95 : −0.500 s puis +2.966 s. La n° 12 passe
  devant, sous neutralisation, et gagne la course.
- Spa à `max_gap="120s"` : 528 lignes. Les faux échanges de la n° 60 autour du
  tour 88, face aux n° 59, 85 et 92, n'y sont pas.
- À juger : quelques échanges correspondent au récit de la course. La table dit ce
  qui s'est passé, pas pourquoi.

## 6. Pilotes

```python
print(ep.day_night_pace(le_mans))
print(ep.day_night_pace(le_mans, night_start=22, night_end=6))
print(ep.best_worst_stints(le_mans, min_laps=5))
```

✅ Critères :
- Le Mans : 185 pilotes. Antonio Fuoco (n° 50) : 42 tours de jour à 3:32.124,
  32 de nuit à 3:36.995, soit +4.871 s ; meilleur relais 20, pire relais 11.
- `best_worst_stints` : 184 pilotes, dont 2 avec un seul relais retenu et `Worst*`
  manquant. À Spa : 98 pilotes, dont 11.
- Spa finit à 20 h 57 : 32 pilotes ont des tours « de nuit » avec les heures par
  défaut, aucun avec `night_start=21.5`. Leurs colonnes de nuit sont alors
  manquantes, jamais à zéro.
- À juger : rien n'est corrigé de la météo ni du trafic. Un grand écart au Mans peut
  venir de la pluie.

## 7. Graphiques

```python
hypercars = le_mans.laps.pick_classes("HYPERCAR")
plotting.plot_strategy(hypercars, show_stop_durations=True).show()

fig = plotting.plot_race_trace(le_mans, undercuts=True)
plotting.add_track_status(fig, le_mans)
plotting.add_day_night(fig, le_mans)
fig.show()
```

✅ Critères :
- `plot_strategy` : la durée de chaque arrêt est à la fin du relais (540 étiquettes
  pour les Hypercar du Mans, 207 pour tout Spa). Une étiquette trop large est cachée
  et apparaît en zoomant ; le survol donne la durée au millième.
- `plot_race_trace` : triangle si la première à s'arrêter a gagné du temps, losange
  si c'est la seconde. Chaque marque est sur la ligne de la voiture qui a gagné.
- Le Mans : **une** bande orange « Safety car » par période `SF`, soit trois, et une
  bande de nuit. Spa : le drapeau rouge, puis une bande orange.
- Limite connue : à Spa, les lignes suivent l'horloge de session brute, donc
  l'interruption n'y apparaît pas entière. Les écarts du survol sont corrigés.

## 8. Cache et cas limites

Le défaut corrigé (`terminate called without an active exception`, code −6) ne se
produisait que sous Linux, vu avec Python 3.10 et pandas 2.3, et par intermittence.
Dans cette configuration :

```bash
python -m pytest -q tests/test_cache_robustness.py -k "arrow_threads or two_processes"
```

Puis, une fois Spa en cache, relire et quitter aussitôt, une centaine de fois :

```bash
export ENDURANCEPY_CACHE=/chemin/hors/du/depot
for i in $(seq 100); do
  python -c 'import endurancepy as ep; ep.get_session(2024, "WEC", "Spa", "Race").load()' \
    || echo "échec : code $?"
done
```

✅ Critères : aucun échec. Ailleurs que sous Linux avec un pandas antérieur à 3.1, ces
commandes vérifient la relecture, **pas** la correction. La CI couvre Python 3.10.

✅ Autres critères : les cinq tables rendent un DataFrame vide bien typé pour une
entrée vide ; sans temps de secteur 1, seuls les passages S1 disparaissent.

## 9. Reste à faire côté release

Ce plan n'inclut ni le passage à `0.6.0` dans `pyproject.toml`, ni la section
`## [0.6.0]` du CHANGELOG, ni la mise à jour de « Where we are » dans la ROADMAP :
ils vont dans la PR de release. Suivre ensuite [`RELEASING.md`](../RELEASING.md).
