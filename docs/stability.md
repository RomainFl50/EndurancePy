# Stability

EndurancePy follows [Semantic Versioning](https://semver.org/). The guarantees
introduced in 0.9.0 apply to subsequent 0.x releases, 1.0.0 and every 1.x release.

## What is guaranteed

The [guaranteed API](api/guaranteed.md) lists it all: functions, charts, objects and
their filters, errors, table columns, the command and the extras. For each of them:

- the name, the arguments, their order and their default values stay. So do the listed
  values of an argument, such as `kind="box"`;
- a table keeps its columns, with the same name, type and meaning;
- an error stays a subclass of the same error;
- the environment variable `ENDURANCEPY_CACHE` keeps choosing the cache folder.

Import these names from `endurancepy`, `endurancepy.core`, `endurancepy.plotting` or
`endurancepy.exceptions`.

A minor version can **add** a function, an optional argument, a column, a section of the
report or a value. So choose columns by name, not by position, and do not rely on the
number of columns. To create a session, an event or a season, use the `get_` functions.

## What can change at any time

- Every other name: those that start with `_`, the other modules (`endurancepy.alkamel`
  included), and the methods of `Cache` that are not in the list.
- The content of the cache folder. A new version may read the races again.
- **Figures that were wrong.** A correction is not a break. The release notes describe it.
- What the archive publishes. A column always exists, but it can be empty.
- The colours and layout of the charts, the look and wording of the report, and the text
  of errors, warnings, logs and of the command.
- The files written by `export`, until 1.0.0. See [Save and reload tables](exports.md).
- The oldest Python, pandas and other dependency versions supported. A minor version can
  drop those that no longer get fixes.

## How something is removed

1. A minor version announces it. The old name still works, and shows a `FutureWarning`
   that gives the replacement. Columns and extras cannot show a warning, so they are
   announced in the documentation and in the "Deprecated" section of the release notes.
2. A **major** version can remove it once the guarantee above expires, at the
   earliest in 2.0.0. Its migration guide explains how to update existing code.

Nothing on the list is removed or renamed in a minor or patch version. The only exception
would be a security problem with no other solution.

The removals of 0.9.0 were made before this rule. See
[Move from 0.8 to 0.9](migration.md).
