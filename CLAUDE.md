# CLAUDE.md

EndurancePy loads endurance-racing timing & results data (WEC, ELMS, IMSA, …)
from the Al Kamel archives, with a FastF1-style API. `src/` layout, Hatchling,
Python ≥ 3.11.

## Repository map

```
src/endurancepy/
  _cli.py            endurancepy report: check options, load a race, call report()
  __main__.py        python -m endurancepy runs the same command
  core.py            Session / Laps / Lap / SessionResults data objects; the
                     pick_* filters (pick_cars, pick_classes, pick_fastest, …)
  alkamel/           the portal-specific layer:
    client.py          anonymous cache-aware CSV/JSON download; legacy URL helper
    manifests.py       public settings -> season indexes -> document trees
    discovery.py       season/event/session resolution, choice of the files
    matching.py        event/session names as typed -> folder names; never guesses
    analysis.py        Analysis CSV -> Laps — the core parser (stints, pit
                       in/out, positions, gaps, Hour, PitTime)
    clock.py           time of day + session clock -> LapStartDate, start, duration
    classification.py  Classification CSV -> SessionResults
    weather.py         Weather CSV -> weather_data
    qualifying.py      qualifying session labels -> stage, classes and race
    timeparse.py       tolerant duration parsing (SS.mmm … H:MM:SS.mmm, >24h)
    headers.py         tolerant Al Kamel CSV reading (BOM, stray spaces, …)
  strategy.py        race-craft tables: pit_stops, stint_summary,
                     driver_summary, lead_changes, battles, time_lost,
                     fuel_corrected
  _clock.py          shared per-car session clock offset helper (intervals,
                     pit_cost, undercut)
  intervals.py       track_intervals: time to the car ahead at S1, S2 and finish
  pit_cost.py        pit_stop_cost: in-lap + out-lap minus two reference laps
  undercut.py        undercuts: gaps of same-class rivals across staggered stops
  drivers.py         day_night_pace, best_worst_stints
  pace.py            driver_pace: ranking of drivers over several races
  qualifying.py      qualifying_order: qualifying + Hyperpole -> one order per class
                     (rules in docs/qualifying.md)
  entries.py         entry_metadata: car or driver list of a meeting (vehicle,
                     tyre supplier, FIA categories)
  comparison.py      manufacturer_pace: makes within their class, round by round
  trends.py          season_form, qualifying_vs_race
  plotting/          colors.py (palettes), style.py (matplotlib), and the Plotly
                     charts by family: race.py, pace.py, strategy.py,
                     standings.py, overlays.py, _common.py; _highlight.py picks
                     the cars that stand out; charts.py re-exports the charts
  events.py          EventSchedule / Event (get_sessions, get_dates, get_race)
  results.py         SessionResults derivation from the laps
  season.py          get_season / Season: load rounds, combine results
  standings.py       compute_standings, PointsScheme, POINTS_PRESETS
  _types.py          column schemas, empty columns, unclassified statuses
  track_status.py    flag timeline from the laps
  reporting/         report(): _race.py (facts, what is unknown), _classes.py (classes
                     of both files, doubts about a winner), _crossings.py (what laps
                     without a time can prove), _real_time.py (real time of each
                     crossing: two clocks must agree), _header.py, _sections.py,
                     _charts.py, _page.py (HTML, escaping, data notice), _assets.py
                     (CSS, script)
  exports.py         export / read_export and the fixed table schema registry
  cache.py           two-stage cache: raw HTTP (requests-cache/SQLite) +
                     parsed DataFrames (Parquet), namespaced by PARSER_VERSION
tests/               offline suite + synthetic fixtures; invented_race.py writes the
                     files of a whole fictional race, also for the gallery; report_page.py reads a report;
                     test_integration_network.py is network-marked (self-skips)
tools/               check_coverage.py: loads the races of the four series, lists what is
                     missing or odd; for maintainers, writes outside Git only.
                     check_sdist.py: the source archive only holds the package.
                     check_performance.py: time, memory and report size of Le Mans
                     2024 against the agreed limits; run it before a release.
                     public_api.py: writes docs/api/guaranteed.md from the code
examples/            network-based scripts, executed offline in CI via the faked
                     download layer (test_examples.py); the notebooks are only
                     linted there, so run them by hand
docs/                guides and API reference (api/) of the site, built by Sphinx:
                     conf.py lists the published pages, which hold no real
                     results. gallery.md is code run at build time on an invented
                     race: _ext/gallery_charts.py runs it, _ext/gallery.py is the
                     Sphinx part. The rest is internal: design notes
                     (analyse_fastf1.md), evidence (verification_notes.md) and
                     manual test plans (test_plan_<version>.md)
.claude/agents/      race-analyst.md: agent for users of the package; update it
                     when the public API changes (checked by test_agent.py)
ROADMAP.md           milestone planning; CHANGELOG.md follows Keep a Changelog
```

## Commands

```bash
pip install -e ".[dev,interactive,plot]"   # dev install (plotly + matplotlib extras)
python -m pytest -q -n auto                # full suite, offline
python -m ruff format . && python -m ruff check .   # ruff also lints notebooks (.ipynb)
python -m mypy src                         # targets 3.12 (see pyproject comment)
# Site, in its own Python 3.13 venv: pip install -r docs/requirements.txt -e .
python -m sphinx -W --keep-going -b html docs docs/_build/html
```

## Conventions

- Lap/sector durations stay `pandas.Timedelta` (FastF1 parity); human-readable
  rendering is a display concern (`format_laptime` / `format_timedelta`).
- **No raw Al Kamel data in the repo.** Fixtures are synthetic; tests and the
  examples run offline by monkeypatching `endurancepy.alkamel.client.download`
  (see `tests/test_examples.py` for the canonical pattern).
- JSON discovery tests patch `endurancepy.alkamel.client.download_json` (keyword
  `payload` for the settings POST); CSV tests still patch `client.download`.
  `tests/conftest.py::mock_manifests` is the synthetic portal fixture.
- Analysis tables (`strategy.py`) accept a `Session`, a `Laps` or a plain
  `DataFrame`, and return typed-but-empty DataFrames instead of raising when
  the input has nothing to say.
- Chart tests guard optional deps with `pytest.importorskip("plotly")`. CI
  installs the extras, so they run there; a separate job uses the wheel alone.
- Offline tests fail when they reach the network (`tests/conftest.py`).
- **Best laps are official.** `IsPersonalBest` holds the source's marker, and is
  missing on every lap when the source has none. `core._best_lap_times` is the
  only place that decides which laps count. A car without a marked lap has no
  best lap.
- **One pit visit = one in-lap** (`PitInTime`, `PitTime`); `PitOutTime` is on the
  next lap and `Stint` starts there. `PIT_TIME` on lap 1 is only an outing.
- **Names are never guessed.** Resolve events through `discovery.find_event` and
  sessions through `resolve_session_files`; pass the year.
- Bump `PARSER_VERSION` in `cache.py` when parsed values change after a release.
- A new public name goes in `docs/api/` (checked by `test_docs.py`).
- **The API is frozen** (`docs/stability.md`). `test_public_api.py` fails when it changes:
  preserve released guarantees throughout 0.x and 1.x. Follow the deprecation
  rules before removal (2.0.0 at the earliest). Run `python tools/public_api.py`
  to update the page. Only refresh the released baseline as in `RELEASING.md`.
- New user-facing work: update `CHANGELOG.md` (under `## [Unreleased]`) and
  `ROADMAP.md` in the same PR.

## Source 2 — public Al Kamel archives (verified 2026-12-24)

- WEC/ELMS use `*.alkamelcloud.com`. POST public settings at
  `https://5ucg0oksmg.execute-api.us-west-2.amazonaws.com/dev/v2/settings`,
  JSON `{"url":"fiawec.alkamelcloud.com"}` (or `elms.alkamelcloud.com`). Require
  `requiresAuth is False` AND `sections.results.dataAccess == "free"`; otherwise
  raise `SessionNotAvailableError`. Never register/login, solve Turnstile, send
  cookies/Authorization or impersonate a browser.
- `galleriesUrl` points to `seasons_index` (`seasons[].manifestUrl`) or
  `series_index` (`series[].indexUrl` -> season indexes). Relative URLs resolve
  from the **origin of galleriesUrl**. Keep season ids as `NN_YYYY` (including
  `NN_YYYY-YYYY` superseasons); nonseason entries like `zz_test` are excluded.
- Season manifests contain recursive `folders[].children[]`; document leaves
  have `url`. Find the timestamped session folder by `^\d{12}_`, then take its
  three parents as season/event/series. Race CSVs may be under `NN_Hour N`, `NH` or
  `N Hours`, and the laps of Le Mans 2011 and 2012 in a file named `Analsysis`;
  select the numerically latest hour per kind, not the last traversal item. A
  file without an hour is the complete race (ELMS 2013). A classification that
  stops before the laps is intermediate and ignored.
  `ResultFile.download_url` preserves the resolved absolute URL and `url(host)`
  uses it. Existing CSV parsers and the legacy URL helper remain unchanged.
- `Session.load()` without a source/season reuses the parsed laps, classification
  and weather, stored as one snapshot, else resolves the year and discovers the
  files. A session that started less than 3 days ago is never stored parsed, and
  neither are files given by the user.
  `requests-cache` caches settings POSTs as well as GETs. Stale-on-error is
  disabled; HTTP errors, redirects and invalid JSON stop with
  `SessionNotAvailableError`. No guessed endpoint fallback.
- WEC 2026 / Monza Race verified: 5,660 laps, 35 cars, 314 weather rows, final
  Hour 6. ELMS, Asian Le Mans Series and Le Mans Cup manifests work too,
  including ELMS 2024 and 2025, which returned HTML in November. IMSA's current
  host serves a legacy HTML portal and has no settings entry at the common
  endpoint (404): do not claim that IMSA discovery works, or work around it.
- Details, curl reproduction and validation limits:
  [`docs/alkamel-public-manifests.md`](docs/alkamel-public-manifests.md).
  Network tests are opt-in: `ENDURANCEPY_NETWORK=1 python -m pytest -m network`.

## Development workflow (branch → PR → main)

Every change, however small, goes through the same pipeline — never commit to
`main` directly.

1. **Branch from up-to-date `main`.** `git checkout main && git pull`, then
   create the branch: `X.Y.Z-<slug>` for a milestone (e.g. `0.4.0-strategy`),
   `<type>/<slug>` (`feat/…`, `fix/…`, `docs/…`, `chore/…`) for anything
   smaller. One branch = one purpose; don't mix a milestone with drive-by fixes.
2. **Test-first.** For a change of behaviour, extend the offline suite (synthetic
   fixtures) with the failing test, then implement. Pushed commits stay green.
3. **Local gate before every push** (CI also runs other Python and dependency
   versions, and the wheel without extras):
   `python -m ruff format . && python -m ruff check . && python -m mypy src &&
   python -m pytest -q -n auto --cov=endurancepy --cov-fail-under=90`.
4. **Docs ride in the same branch**: `CHANGELOG.md` (`## [Unreleased]`),
   `ROADMAP.md`, and — for a feature milestone — the manual test plan
   (`docs/test_plan_<version>.md`) plus its notebook in `examples/`.
5. **PR to `main`**, conventional title. Wait for CI green; **squash-merge** so
   `main` reads one commit per PR (`<summary> (#NN)`), then **delete the branch**
   (local and remote) — stale branches linger otherwise.
6. `main` is therefore always releasable; tags only ever point at `main`
   (release procedure below).

Keep at most one long-lived milestone branch open at a time; rebase it on
`main` before opening the PR if `main` moved.

## Release methodology (merge → tag → publish)

Generic procedure for every release; `RELEASING.md` is the reference.

1. **Validate before merging.** CI green on the release PR; for a feature
   milestone, run the corresponding manual test plan against a real race
   (e.g. `docs/test_plan_<version>.md` + its notebook in `examples/`).
2. **Cut the release notes in the same PR** as the version bump: move the
   `## [Unreleased]` entries under `## [X.Y.Z] - YYYY-MM-DD`, update the
   compare links at the bottom, bump `version` in `pyproject.toml`. Leave an
   empty `## [Unreleased]` section for the next cycle.
3. **Merge to `main`.** The tag must point at a `main` commit that contains
   the bumped version — the wheel is built from the tagged commit.
4. **Tag and push:**

   ```bash
   git checkout main && git pull origin main
   git tag vX.Y.Z && git push origin vX.Y.Z
   ```

5. **Publishing is automatic.** The `v*` tag triggers
   `.github/workflows/release.yml`: build sdist + wheel, `twine check`, then
   PyPI via Trusted Publishing (OIDC, GitHub environment `pypi` — no token).
6. **Verify:** the documentation site and the PyPI page show the new version and
   `pip install --upgrade endurancepy` imports with the right `__version__`.
   Optionally create the GitHub Release from the tag with the CHANGELOG section.

Rules:

- **Never move or reuse a pushed tag** — if the release is broken, fix on
  `main` and cut the next patch version (PyPI refuses reused versions anyway).
- A merged-but-never-published milestone **keeps its own dated CHANGELOG
  section** (dated from its merge to `main`, compare-link on the merge commit),
  but gets no retroactive tag or PyPI upload — it first ships in the next
  published version, and both sections cross-reference each other
  (precedent: 0.3.0, first shipped in `v0.4.0`).
- Skipped tags are fine; silent republishes are not.
