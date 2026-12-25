# Plan de test manuel — 0.7.0 (récits de saison)

Objectif : vérifier sur des **données réelles** (portail Al Kamel) tout ce qui a
été ajouté par la 0.7.0, la suite offline étant déjà verte. Périmètre :

- `endurancepy.qualifying_order(event, race=)` — un ordre par classe, qualifications et
  Hyperpole réunies.
- `endurancepy.entry_metadata(..., level=, overrides=, categories=)` — voitures ou
  pilotes d'une manche ; `Vehicle` et `Tyres` dans `Session.results`.
- `endurancepy.manufacturer_pace(source, classes=, by_round=)` — rythme des marques dans
  leur classe.
- `endurancepy.season_form(races, by=)` et `endurancepy.qualifying_vs_race(races)`.
- `plotting.plot_standings_evolution(source, metric=, top=)`.
- `VSC` reconnu comme voiture de sécurité virtuelle.

## Critères de fin de la ROADMAP

| Critère | Où le vérifier | État |
|---|---|---|
| Un notebook suit un titre manche par manche | [`test_plan_0_7_0.ipynb`](../examples/test_plan_0_7_0.ipynb), partie A : les constructeurs Hypercar 2024 | Rempli |
| Il compare le rythme en qualification et en course pour une classe | Partie B : l'Hypercar | Rempli |
| Il finit sur les classements publiés | Partie D et § 6 ci-dessous : cinq documents officiels | Rempli, **avec un défaut** : trois totaux de constructeurs sont trop bas d'un ou deux points |

## 0. Pré-requis

```bash
pip install -e ".[dev,interactive,plot,pdf]" notebook
python -m pytest -q -n auto   # attendu : tout passe (tests réseau ignorés)
```

> **Version exécutable** : le notebook
> [`examples/test_plan_0_7_0.ipynb`](../examples/test_plan_0_7_0.ipynb) déroule ce plan
> sur la saison 2024 du WEC, avec les contrôles imprimés en ✅/❌. Sa dernière cellule
> échoue s'il reste un ❌. ⚠️ signale l'écart connu du § 6. Restent les critères
> « à juger », rassemblés au § 7.

Le cache du notebook est dans le dossier temporaire du système, ou dans
`ENDURANCEPY_CACHE`. **Ne jamais le placer dans le dépôt.** Les chiffres ci-dessous ont
été relevés le 2026-12-25. Si Al Kamel corrige ses fichiers, un écart n'est pas forcément
une régression : comparer d'abord le nombre de tours.

## 1. Saison et engagés

```python
import endurancepy as ep
from endurancepy import plotting

ep.Cache.enable_cache("/chemin/hors/du/depot")  # le dossier doit exister

season = ep.get_season(2024, "WEC")
season.load()
le_mans = season.schedule.get_event_by_round(4)
cars = ep.entry_metadata(le_mans)
drivers = ep.entry_metadata(le_mans, level="driver")
print(drivers["Category"].value_counts(dropna=False))
```

✅ Critères :
- Huit courses : 11 211, 6 825, 4 410, 15 593, 7 796, 5 675, 7 042 et 7 486 tours.
- `Vehicle` et `Tyres` toujours remplis : `M` en Hypercar, `G` en LMGT3 et LMP2.
- Le Mans : 62 voitures, 186 pilotes (79 `P`, 40 `G`, 34 `S`, 31 `B`). Kyffin Simpson et
  Jack Hawksworth n'ont pas de catégorie publiée. La course seule n'en donne aucune :
  elles viennent des essais.
- Une valeur donnée par l'appelant l'emporte, sans modifier la source.

## 2. `qualifying_order`

```python
orders = {
    n: ep.qualifying_order(season.schedule.get_event_by_round(n)) for n in season.races()
}
print([order.issues for order in orders.values()])
```

✅ Critères :
- `issues` vide pour les huit manches. Pôles Hypercar : n° 5, 50, 5, 6, 7, 51, 2 et 8.
- Spa : la n° 50 a un temps mais aucune place, car il a été retiré.
- Le Mans 2025, sans ordre publié : pôles n° 12, 29 (LMP2) et 27 (LMGT3), et
  `QualifyingPosition` vide.
- Sepang 2025 (ASLMS) : sans `race=`, une erreur donne les deux choix ; pôles LMP2 n° 5
  puis n° 49.

## 3. Forme et titre, manche par manche

```python
form = ep.season_form(season)
makes = ep.season_form(season, by="Manufacturer")
print(form[form["CarNumber"] == "6"])
```

✅ Critères :
- 317 lignes, une par voiture et par manche. Arrivées de la n° 6 : 1, 2, 2, 4, 2, 6, 1, 10.
- Le rythme de la n° 6 se recalcule à la main, à l'identique, sur les huit courses.
- `by="Manufacturer"` compte aussi les équipes privées : trois victoires Porsche, dont
  celle de la n° 12 à Spa.

Points officiels après chaque manche (documents des huit courses) :

| | R1 | R2 | R3 | R4 | R5 | R6 | R7 | R8 |
|---|---|---|---|---|---|---|---|---|
| Toyota | 23 | 48 | 60 | 96 | 122 | **147** | 151 | **190** |
| Porsche | **39** | **57** | **83** | **108** | **126** | 136 | **161** | 188 |
| Ferrari | 18 | 31 | 49 | 99 | 109 | 128 | 134 | 137 |

✅ Critères : le calcul donne le même leader après chaque manche. Chaque point de
`plot_standings_evolution` est le classement recalculé à cette manche, et le dernier est
le classement final.

## 4. Qualification et course

```python
comparison = ep.qualifying_vs_race(season, orders)
hypercar = comparison[comparison["Class"] == "HYPERCAR"]
rounds = ep.manufacturer_pace(season, classes="HYPERCAR")
summary = ep.manufacturer_pace(season, classes="HYPERCAR", by_round=False)
```

✅ Critères :
- 153 lignes Hypercar. Arrivée des voitures en pôle : 3, 4, –, 4, 4, –, – et 1.
- Plus gros gain : la n° 7 au Mans, de la 23e à la 2e place.
- Une voiture non classée n'a pas de gain. Une qualification absente (`None`) garde les
  lignes, avec des gains inconnus.
- Écart moyen sur la saison, en % du meilleur :

| | Qualification | Course |
|---|---|---|
| Toyota | 0,37 | 0,17 |
| Ferrari | 0,25 | 0,22 |
| Porsche | 0,32 | 0,29 |
| Cadillac | 0,70 | 0,35 |
| BMW | 0,87 | 0,46 |
| Alpine | 1,03 | 0,55 |
| Lamborghini | 1,65 | 0,79 |
| Peugeot | 1,28 | 0,81 |
| Isotta Fraschini (5 manches) | 3,16 | 2,71 |

À lire avec prudence :

- La colonne « Qualification » vient du notebook : c'est la meilleure voiture de la
  marque, face à la pôle. « Course » est `MeanGapPct`, la médiane de toutes ses voitures.
- `QualifyingBestLap` est le temps de la **dernière** séance disputée. La n° 20 à Bahreïn
  a ainsi un écart négatif (−0,09 %) : son temps en Hyperpole a sept secondes de retard.
- En LMGT3, seul un pilote Bronze peut qualifier la voiture (règlement 2024). L'écart à
  la course y est souvent proche de zéro, voire négatif : ce n'est pas une erreur.

## 5. `VSC`

Aucun drapeau `VSC` dans les courses de WEC 2024, 2025 et 2026, ni d'ELMS 2026 (30
courses). Le notebook **simule** donc : les tours `SF` d'Imola sont renommés `VSC`.

✅ Critères : `VirtualSafetyCar` dans la chronologie, mêmes `Neutralised` que sous `SF`
dans `pit_stop_cost` et `undercuts`, une bande « VSC » sur le graphique. **Ce contrôle ne
prouve pas** qu'Al Kamel écrit bien `VSC` dans ses fichiers.

## 6. Les classements publiés

Source : documents officiels « After Race — FINAL » de la FIA, datés du 03/11/2024 et
publiés par Al Kamel, le chronométreur du championnat, dans le dossier
[Final Championships](https://files.alkamelcloud.com/wec/results/13_2024/08_BAHRAIN%20INTERNATIONAL%20CIRCUIT/575_FIA%20WEC/Final%20Championships/02_2024_Hypercar_World_Endurance_Manufacturers_Championship_After_Bahrain.pdf)
de Bahreïn. Consultés le 2026-12-25. Règles :
[règlement sportif 2024](https://www.fia.com/sites/default/files/2024_fia_world_endurance_championship_sporting_regulations_marked-v1.9.pdf).

| Titre | Totaux identiques | Ordre |
|---|---|---|
| Constructeurs Hypercar | **6 sur 9** | identique |
| Pilotes Hypercar | 61 sur 61 | identique, à une égalité près |
| Coupe du monde des équipes Hypercar | 4 sur 4 | identique |
| Équipes LMGT3 | 18 sur 18 | identique |
| Pilotes LMGT3 | 65 sur 65 | identique pour ceux qui ont des points |

### Ce que l'appelant doit faire

`season.standings(points="wec_2024", by="Manufacturer", per_class=True, best_only=True)`
donne le titre à **Porsche** (183 à 166) : ce n'est pas le classement officiel. Il faut,
avant de compter :

1. **Garder les voitures de la saison complète** (art. 15.3.3) et renuméroter les places,
   en course comme en qualification. Les voitures supplémentaires du Mans sont
   « transparentes ».
2. **Pour les constructeurs, retirer les équipes privées** n° 12, 38, 83 et 99
   (art. 15.2.2).
3. **Pour les pilotes, ne pas compter l'arrivée de celui qui a conduit moins d'une heure**
   (art. 13.2.5). Sans cette règle, trois totaux sont trop hauts : Chatin (+10, Austin),
   Lynn (+12, Bahreïn) et Gounon (+2, Spa). Le temps est estimé avec les tours, arrêts
   déduits : 59:46, 59:10 et 36:00. Le document garde le point de la pôle dans ce cas
   (Gatting à São Paulo).

### L'écart qui reste : un défaut de `best_only`

| | Officiel | Calculé | Pôles perdues |
|---|---|---|---|
| Toyota | 190 | 189 | 1 (n° 7 à São Paulo) |
| Porsche | 188 | 186 | 2 (n° 5 au Qatar et à Spa) |
| Ferrari | 137 | 136 | 1 (n° 51 à Austin) |

L'art. 15.3.2 donne un point à la pôle, quelle que soit la place à l'arrivée.
`best_only=True` ne garde que la voiture la mieux classée, et perd ce point quand la pôle
est à l'autre voiture. Reproduction, sans réseau :

```python
import pandas as pd

race = pd.DataFrame(
    {
        "CarNumber": ["1", "2"],
        "Manufacturer": ["A", "A"],
        "Class": ["HYPERCAR", "HYPERCAR"],
        "PositionInClass": [1, 2],
        "QualifyingPositionInClass": [2, 1],
    }
)
ep.compute_standings(
    [race], points="wec_2024", by="Manufacturer", per_class=True, best_only=True
)  # 25 points ; attendu 26
```

Ces pôles expliquent **tout** l'écart, après chacune des huit manches. L'ordre final ne
change pas ici, mais le titre s'est joué à deux points : le défaut peut inverser un
résultat. Il n'est pas corrigé dans cette version du plan. Après la correction, les
contrôles des sections 5 et 13 du notebook passeront à ❌ : retirer alors ces lignes et
mettre ce tableau à jour.

### Rangs

- Les équipiers partagent un rang officiel (1, 1, 1, 2…) ; `Position` les numérote à la
  suite (1, 2, 3, 4…).
- Bortolotti et Mortara (2 points, mêmes arrivées) sont dans l'ordre inverse : le
  règlement ne les sépare pas par leurs résultats, et le calcul finit par le nom.

## 7. À juger à l'œil

- **Le graphique du championnat** : on voit Porsche mener cinq manches, Toyota passer à
  Austin, Porsche reprendre la tête à Fuji et Toyota gagner à Bahreïn. Toyota, Ferrari et
  Cadillac sont dans des rouges voisins ; Alpine, BMW et Peugeot dans des bleus voisins.
  Tirets et symboles suffisent-ils ?
- **Le survol** : points, points de la manche, rang et victoires. Un clic sur la légende
  isole une marque.
- **Le récit** : la forme des n° 6 et 8 et les gains de la n° 7 collent-ils au souvenir de
  la saison ?
- **Le rythme** : les écarts entre marques sont plausibles, sans y lire la Balance of
  Performance.
- **Les messages** : `order.issues` et l'erreur de Sepang se comprennent sans la
  documentation.

## 8. Reste à faire côté release

Décider d'abord du défaut de `best_only` (§ 6). Ce plan n'inclut ni le passage à `0.7.0`
dans `pyproject.toml`, ni la section `## [0.7.0]` du CHANGELOG, ni la mise à jour de
« Where we are » dans la ROADMAP et de la liste du README : ils vont dans la PR de release.
Suivre ensuite [`RELEASING.md`](../RELEASING.md).
