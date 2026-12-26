# Plan de test manuel — 0.8.0 (partager les résultats)

Objectif : vérifier sur de **vraies courses** (portail Al Kamel) ce que la 0.8.0 ajoute, la
suite offline étant déjà verte. Périmètre :

- `endurancepy.report(session, path)` : un [rapport](report.md) dans un seul fichier HTML ;
- la commande `endurancepy report 2024 WEC "Le Mans"` ;
- `endurancepy.export` et `endurancepy.read_export` : les [exports](exports.md) CSV et
  Parquet ;
- le site de documentation et sa [galerie](gallery.md), sur une course inventée.

> **Rapports et exports contiennent des données d'Al Kamel Systems.** Les garder hors du
> dépôt et du site, ne pas les partager, et les supprimer après le test.

## Critères de fin du plan 0.8.0

| « C'est réussi si » | Vérifié par | Où |
|---|---|---|
| Dans un environnement neuf, la commande crée un rapport | Commandes | § 1 |
| Il s'ouvre dans un vrai navigateur, réseau coupé | **Toi** | § 8, points 1 et 2 |
| Sans Plotly, le message nomme l'option à installer | Commandes et notebook | § 1 et § 4 |
| Les cinq premiers de chaque classe se distinguent, sur 24 h et sur 6 h | Notebook (couleurs), puis **toi** | § 2 et § 8, point 3 |
| Une course sans drapeaux et une course sans classement affichent leurs avertissements | Notebook, puis **toi** | § 3 et § 8, point 5 |
| Chaque tableau couvert retrouve ses valeurs et ses types | `tests/test_exports.py` et notebook | § 5 |
| L'avertissement sur les données est partout où il est prévu | Notebook, puis **toi** | § 6 |
| Taille et temps du rapport du Mans 2024 notés | Notebook | § 2 |
| Le site est en ligne après la publication | **Toi**, le jour de la release | § 9 |
| Ce plan est suivi sur une vraie course | Notebook, puis **toi** | § 8 |

## 0. Pré-requis

```bash
pip install -e ".[dev,interactive,plot]" notebook
python -m pytest -q -n auto   # attendu : tout passe (tests réseau ignorés)
```

> **Version exécutable** : le notebook
> [`examples/test_plan_0_8_0.ipynb`](../examples/test_plan_0_8_0.ipynb) déroule les § 2 à 6
> et imprime 122 contrôles en ✅/❌. Sa dernière cellule échoue s'il reste un ❌. Restent
> l'installation neuve (§ 1), les points à juger (§ 8) et la mise en ligne (§ 9).

Le cache est dans le dossier temporaire du système, ou dans `ENDURANCEPY_CACHE`. **Ne jamais
le placer dans le dépôt** : le notebook s'arrête avant d'écrire si c'est le cas. Les chiffres ont été relevés le 2026-12-26 sous Windows 10,
Python 3.13, pandas 3.1.2 et Plotly 7.3.0. Le temps dépend de l'ordinateur. Si Al Kamel
corrige ses fichiers, un écart n'est pas forcément une régression : comparer d'abord le
nombre de tours.

## 1. Installation neuve

Avant la publication, on installe le wheel construit depuis la branche. Après, remplacer
son chemin par `endurancepy`.

```powershell
python -m pip install build
python -m build --wheel --outdir C:\Temp\wheel
$wheel = (Get-ChildItem C:\Temp\wheel\*.whl).FullName

python -m venv C:\Temp\neuf
C:\Temp\neuf\Scripts\python -m pip install "$wheel[interactive]"
python -m venv C:\Temp\sans-plotly
C:\Temp\sans-plotly\Scripts\python -m pip install $wheel

cd C:\Temp
C:\Temp\neuf\Scripts\endurancepy report 2024 WEC "Le Mans"
C:\Temp\sans-plotly\Scripts\endurancepy report 2024 WEC Imola
```

✅ Critères :
- La première commande affiche le chemin de `2024-WEC-Le-Mans-Race.html`, puis la notice
  sur les données.
- La seconde n'écrit aucun fichier et finit par
  `pip install "endurancepy[interactive]"`.
- Relevé pour la première, téléchargement et lecture compris : 12 s avec un cache vide,
  3 à 6 s ensuite.

## 2. Le rapport sur 24 h et sur 6 h

```python
import endurancepy as ep

ep.Cache.enable_cache("/chemin/hors/du/depot")  # le dossier doit exister

session = ep.get_session(2024, "WEC", "Le Mans", "Race")
session.load()
ep.report(session, "/chemin/hors/du/depot/le-mans.html")
```

| Course | Tours | Voitures | Graphiques | Taille | Temps de `report()` |
|---|---|---|---|---|---|
| Le Mans 2024 (24 h) | 15 593 | 62 | 11 | **6,07 Mo** | **2 à 3 s** |
| Fuji 2024 (6 h) | 7 042 | 36 | 8 | 5,40 Mo | environ 1 s |

✅ Critères :
- Six parties, dans l'ordre : résultats, déroulé, écarts, relais, arrêts, rythme.
- Vainqueurs du Mans : n° 50 (Hypercar), 22 (LMP2) et 91 (LMGT3). À Fuji : n° 6 et 54.
- Dans chaque classe, les cinq premiers du classement ont cinq couleurs différentes, les
  mêmes sur le déroulé, les écarts et les relais. Le notebook les lit dans le classement
  chargé.
- Le fichier n'appelle aucune adresse extérieure, et interdit au navigateur de le faire.

## 3. Ce que le rapport ne sait pas

Le notebook retire une information d'une copie de Fuji. Le Mans 2020 est un vrai cas : ses
fichiers n'ont pas de drapeaux.

✅ Critères :
- **Sans drapeaux** : « Neutralisations unknown », ni « None recorded », ni décompte
  d'aucun type, ni bande sur les graphiques. Le vainqueur de chaque classe reste.
- **Sans classement publié** : « Order estimated from the laps », et aucun vainqueur dans
  aucune classe.
- **Sans durée des arrêts** : « duration unknown », et le même nombre d'arrêts pour chaque
  voiture.
- Les deux notices sont en haut et en bas de chacun de ces rapports.

## 4. La commande et ses pièges

| Commande tapée après `endurancepy report` | Attendu |
|---|---|
| `2024 WEC "Le Mans"` une seconde fois | Refus : le fichier existe. Il reste intact ; `--overwrite` le remplace |
| `2020 WEC "Le Mans"` | Refus : « 2020 is part of season 09_2019-2020: use 2019 or pass --season 09_2019-2020 » |
| `2019 WEC "Le Mans"` | La course du **19 septembre 2020**. Le titre dit 2020, le nom du fichier garde 2019 |
| `2020 WEC "Le Mans" --season 09_2019-2020` | Exactement le même rapport |
| `2018 WEC Spa` | La course du 5 mai 2018, première des deux de la saison 2018-2019 |
| `2024 WEC Fuji --session FP1`, puis `Hyperpole` | Refus : ce n'est pas une course |
| `2024 WEC Atlantis` | Refus, avec la liste des huit manches |
| `2024 IMSA Daytona` | Refus : pas de recherche automatique, utiliser des fichiers locaux |

**Le piège de l'année.** On tape l'année où la saison **commence**. En WEC, cela ne change que
pour 2018-2019 et 2019-2020. Lire toujours la ligne « Found … », qui donne la saison et la
date de la course trouvée.

✅ Critères : chaque refus tient en une phrase, sans texte d'erreur Python, n'écrit aucun
fichier et ne modifie aucun de ceux qui existent. Les courses trouvées ont la date, les
vainqueurs et les tours du classement chargé.

## 5. Les exports

```python
ep.export(session, "/chemin/hors/du/depot/le-mans")  # CSV
ep.export(session, "/chemin/hors/du/depot/le-mans-parquet", format="parquet")
laps = ep.read_export("/chemin/hors/du/depot/le-mans/laps.csv")
```

✅ Critères :
- Le Mans 2024, Fuji 2024 et Spa 2025 : tours, classement, météo et drapeaux relus à
  l'identique dans les deux formats, valeurs et types compris.
- Les 26 tableaux du [guide](exports.md#supported-tables), calculés sur ces courses et tous
  non vides, sont relus à l'identique dans les deux formats.
- La colonne du numéro de la n° `007`, à Spa 2025, ne contient que `007`.
- Un export existant n'est pas écrasé : après le refus, ses octets sont les mêmes.

## 6. La notice sur les données

| Endroit | Vérifié par |
|---|---|
| En haut et en bas de chaque rapport | Notebook |
| Dans le message final de la commande | Notebook |
| Dans `NOTICE.txt` de chaque dossier d'export, avec la version | Notebook |
| Sur l'accueil et au bas de chaque page du site | **Toi**, § 8, point 9 |

## 7. La galerie

```bash
# Dans un environnement à part, en Python 3.13
pip install -r docs/requirements.txt -e .
python -m sphinx -W --keep-going -b html docs docs/_build/html
```

✅ Critères :
- La construction finit sans avertissement, sans réseau. `docs/_build/` n'est pas suivi par
  Git.
- `tests/test_gallery.py` vérifie que chaque graphique vient de la course inventée, et que
  tous les graphiques Plotly du package y sont.
- Le rapport d'exemple dit « invented race » dans son titre. Son championnat est inventé et
  son pied de page dit que les données sont fictives. Si `report()` change et que ces
  remplacements ne trouvent plus leur texte, la construction s'arrête.
- Deux constructions donnent les mêmes fichiers, quel que soit le jour.

## 8. À juger à l'œil

Pour qui ne lit pas le code. Lancer le notebook : son § 9 donne le chemin des rapports.
Compter un quart d'heure.

1. [ ] **Couper le Wi-Fi**, puis ouvrir `Le-Mans-2024.html` d'un double-clic. La page
   s'affiche et les graphiques apparaissent en descendant.
2. [ ] Toujours sans réseau : passer la souris sur une courbe, cliquer sur une voiture grise
   dans la légende, zoomer puis double-cliquer. Tout répond.
3. [ ] **Le Mans, puis Fuji** : dans chaque classe, les cinq premiers se distinguent sans
   effort sur le déroulé, les écarts et les relais.
4. [ ] Le récit du Mans colle à ton souvenir : victoire de la n° 50 devant la n° 7, longues
   voitures de sécurité la nuit et le matin.
5. [ ] `fuji-sans-drapeaux.html` et `fuji-sans-classement.html` : on comprend tout de suite
   ce qui manque.
6. [ ] La notice en haut du rapport se lit et se comprend.
7. [ ] Sur un téléphone, ou une fenêtre très étroite : le texte ne déborde pas et les
   graphiques restent lisibles. Ne pas envoyer le fichier à quelqu'un d'autre pour le test.
8. [ ] **La galerie** : on comprend dès le début que tout est inventé, et l'exemple de
   rapport ouvert seul le dit aussi. Regarder en clair et en sombre.
9. [ ] La notice est sur l'accueil du site et en bas de ses pages.
10. [ ] Le CSV `laps.csv` s'importe dans Excel en suivant le
    [guide](exports.md#csv-in-excel-and-pandas), et `007` reste `007`.

Déjà vu à l'écran le 2026-12-26, avec Edge sans réseau : les 11 graphiques du Mans, les 8 de
Fuji et ceux de la galerie se dessinent, à 1 280 pixels de large et, pour la galerie, à 390.
Cela ne remplace pas les points 1 à 8.

**Ensuite, supprimer les rapports et les exports.**

## 9. Reste à faire côté release

Ce plan n'inclut ni le passage à `0.8.0` dans `pyproject.toml`, ni la section `## [0.8.0]` du
CHANGELOG, ni le lien vers le site dans le README : ils vont dans la PR de release. Suivre
[`RELEASING.md`](../RELEASING.md), puis cocher :

- [ ] <https://romainfl50.github.io/EndurancePy/> s'ouvre et affiche la version 0.8.0.
- [ ] La galerie et son rapport d'exemple s'ouvrent en ligne.
- [ ] Les plans de test et les notes internes n'y sont pas.
- [ ] Le § 1 refait avec `pip install "endurancepy[interactive]"`, depuis PyPI.
