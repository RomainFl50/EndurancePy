# Plan de test manuel — 0.9.0 (des chiffres sûrs et une API figée)

Objectif : vérifier sur de **vraies courses** (portail Al Kamel) ce que la 0.9.0 change, la
suite offline étant déjà verte. La 0.9.0 n'ajoute pas d'analyse. Elle corrige des chiffres,
lit toutes les saisons et fige l'API avant la 1.0.0.

> **Rapports et exports contiennent des données d'Al Kamel Systems.** Les garder hors du
> dépôt et du site, ne pas les partager, et les supprimer après le test.

## Critères de fin du plan 0.9.0

| « C'est réussi si » | Vérifié par | Où |
|---|---|---|
| Spa 2024 a les bonnes neutralisations et positions, et aucun écart trompeur | Notebook, puis **toi** | § 2 et § 8 |
| Le rapport dit « Unknown » quand la preuve manque | Notebook, puis **toi** | § 3 et § 8 |
| Les anciennes courses et la pluie sont lues | Notebook | § 4 |
| Une nouvelle session retrouve toujours la vraie course | Notebook | § 5 |
| Un second export ne laisse rien d'ancien et ne touche pas à tes fichiers | Notebook | § 5 |
| Le tableau de couverture, la liste garantie et la règle de retrait se comprennent | **Toi** | § 6 et § 8 |
| Les limites de temps, de mémoire et de taille sont tenues | Outil et notebook | § 7 |
| Ce plan est suivi sur une vraie course | **Toi** | § 8 |

## 1. Pré-requis

```bash
pip install -e ".[dev,interactive,plot]" notebook
python -m pytest -q -n auto   # attendu : tout passe (tests réseau ignorés)
```

> **Version exécutable** : le notebook
> [`examples/test_plan_0_9_0.ipynb`](../examples/test_plan_0_9_0.ipynb) déroule les § 2 à 5
> et une partie du § 7. Il imprime 47 contrôles en ✅/❌, et sa dernière cellule échoue
> s'il reste un ❌ ou s'il manque un contrôle.

Le cache est dans le dossier temporaire du système, ou dans `ENDURANCEPY_CACHE`. **Ne jamais
le placer dans le dépôt** : le notebook s'arrête si c'est le cas. Chiffres relevés le
2026-12-29 sous Windows 10. Chaque course est relue une fois avec la 0.9.0 : la première
exécution demande une connexion.

## 2. Spa 2024, où le chronomètre s'est arrêté

| | 0.8.0 | Attendu |
|---|---|---|
| Drapeaux rouges | 2 | **1** |
| Voitures de sécurité | 4 | **3** |
| Positions fausses | 17 | **0** |
| Écarts autour du drapeau rouge | faux | **vides**, tours 87 à 96 |

✅ Critère : le notebook refait l'ordre de chaque tour avec l'heure de la journée, sans passer
par le calcul du package, et trouve les mêmes positions.

## 3. Ce que le rapport ne peut pas prouver

On garde les quatre premières heures de Fuji 2024.

✅ Critères :
- Durée : « Unknown », avec le dernier passage connu. La 0.8.0 disait « 4 h 00 min ».
- Neutralisations : « Up to the last known lap ».
- La course complète garde sa durée, 6 h 02 min.

## 4. Les anciennes courses et la pluie

✅ Critères :
- Le Mans 2012 : 14 530 tours, alors que son fichier est mal nommé.
- Spa 2013 et les autres : chaque tour a une classe, une équipe et un écart dans la classe.
- ELMS 2013, Red Bull Ring et Hungaroring : classement final, et non celui de la première
  heure.
- Imola 2024 : de la pluie. Fuji 2024 : la colonne reste vide, sans dire « sec ».

## 5. Les fichiers locaux et les exports

✅ Critères :
- Un fichier donné sous le nom de Fuji 2024 ne sert qu'à sa session.
- Un export Parquet par-dessus un export CSV retire les CSV. Il garde `mes-notes.txt` et
  le tableau modifié.
- Un export de tours de la 0.8 se relit, sans ses neuf colonnes inutiles.

## 6. La couverture et l'API

```bash
python tools/check_coverage.py /chemin/hors/du/depot
python tools/public_api.py   # ne doit rien changer
```

✅ Critères, relevés le 2026-12-29 :
- 288 courses trouvées, **aucun échec**. Chaque analyse et le rapport tournent sur chacune.
- Le tableau est celui de [`coverage.md`](coverage.md), sans aucun résultat.
- Les [garanties](api/guaranteed.md), la [règle de retrait](stability.md) et le
  [guide de migration](migration.md) sont dans le site construit ici, sans avertissement :

```bash
# Dans un environnement à part, en Python 3.13
pip install -r docs/requirements.txt -e .
python -m sphinx -W --keep-going -b html docs docs/_build/html
```

Ouvrir ensuite `docs/_build/html/index.html`.

## 7. Les 24 Heures du Mans 2024

```bash
python tools/check_performance.py
```

| | Limite | Relevé |
|---|---|---|
| Chargement, sans téléchargement | 15 s | 2 à 5 s |
| Rapport | 15 s | 3 à 8 s |
| Mémoire | 500 Mo | 218 Mo |
| Taille du rapport | 10 Mo | 6,2 Mo |

L'outil fait trois essais, chacun dans un nouveau processus, et garde le pire. Il
travaille dans un dossier temporaire, supprimé à la fin. Fermer les autres programmes avant
de mesurer.

## 8. À juger à l'œil

Pour qui ne lit pas le code. Lancer le notebook : son § 12 donne le chemin des fichiers.
Compter un quart d'heure.

1. [ ] `spa-2024.html` : le récit colle à ton souvenir, avec un seul drapeau rouge. Les
   courbes d'écart s'interrompent autour de lui, et rien n'y paraît faux.
2. [ ] `fuji-coupee.html` : on comprend tout de suite que la fin de la course manque.
3. [ ] `couleurs-positions.html` et `couleurs-temps-au-tour.html` : on distingue les cinq
   voitures sans effort.
4. [ ] `le-mans-2024.html` s'ouvre et répond bien, réseau coupé.
5. [ ] Dans le site construit au § 6, ou sur GitHub : la page [Coverage](coverage.md) se
   comprend sans explication.
6. [ ] La page [Move from 0.8 to 0.9](migration.md) dit quoi faire, sans jargon inutile.
7. [ ] La page [Stability](stability.md) dit clairement ce qui ne changera plus, et la
   [liste garantie](api/guaranteed.md) se parcourt facilement.
8. [ ] Facultatif : si tu as un script ou un notebook écrit pour la 0.8, il marche encore.

**Ensuite, supprimer le dossier** que le § 12 du notebook affiche : il contient les rapports
et les exports.

## 9. Reste à faire côté release

Suivre [`RELEASING.md`](../RELEASING.md), puis cocher :

- [ ] <https://romainfl50.github.io/EndurancePy/> affiche la version 0.9.0, avec les pages
  « Coverage », « Stability » et « Move from 0.8 to 0.9 ».
- [ ] `pip install --upgrade "endurancepy[interactive]"` dans un environnement neuf, puis
  `endurancepy report 2024 WEC "Le Mans" -o le-mans.html`, lancé hors du dépôt.
