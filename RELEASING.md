# Releasing

EndurancePy is published to [PyPI](https://pypi.org/) via GitHub Actions using
**Trusted Publishing** (OIDC) — no API token is stored in the repository.

## One-time setup (PyPI Trusted Publisher)

On PyPI, add a *trusted publisher* for the project (Account → Publishing, or the
project's *Settings → Publishing*) with:

- **Owner**: `RomainFl50`
- **Repository**: `EndurancePy`
- **Workflow**: `release.yml`
- **Environment**: `pypi`

(For the very first release you can create a "pending" publisher before the
project exists on PyPI.) Optionally protect the `pypi` GitHub Environment with
required reviewers.

## Cutting a release

Keep the compatibility baseline fixed throughout development. After a successful
publication, in the next development branch, run the tests against the previous
baseline first. From the newly published sources run
`python tools/public_api.py --snapshot released_api.json` with that release
installed. Review the differences against `tests/fixtures/released_api.json`
and the release notes before replacing that fixture. Update the command
reference in `tests/test_cli_compatibility.py` for newly published options.
Rerun the compatibility tests. Regenerating the documentation alone never
updates the baseline.

Before a feature release, run `python tools/check_coverage.py FOLDER` and
`python tools/check_performance.py`, with a `FOLDER` outside Git, and copy the new table to [`docs/coverage.md`](docs/coverage.md).

1. Update [`CHANGELOG.md`](CHANGELOG.md): move `Unreleased` entries under a new
   `## [X.Y.Z] - YYYY-MM-DD` section and update the link references.
2. Bump `version` in [`pyproject.toml`](pyproject.toml).
3. Commit and merge to `main`.
4. Tag and push:

   ```bash
   git tag vX.Y.Z
   git push origin vX.Y.Z
   ```

5. The **release** workflow builds the sdist + wheel, runs `twine check`, and
   publishes to PyPI. (You can also dispatch it manually to build without
   publishing — the publish step only runs for `v*` tags.)
6. The **docs** workflow publishes the documentation site for the same tag. Check that
   <https://romainfl50.github.io/EndurancePy/> shows the new version, its release notes
   and the data notice. The two workflows are independent: if the PyPI upload fails or
   waits for approval, the site is already ahead of the package. For a trial before a
   release, dispatch the workflow from `main`.
   The `github-pages` environment must accept `v*` tags as well as `main` (*Settings →
   Environments → github-pages → Deployment branches and tags*).

## Versioning

This project follows [Semantic Versioning](https://semver.org/). The API is frozen since
0.9.0: [docs/stability.md](docs/stability.md) says what a release must keep and how to
remove something.
