"""Check that the source archive only holds the package (run by CI and the release).

    python tools/check_sdist.py dist

Tests, internal documents and examples stay on GitHub. The folder must hold exactly
one archive, and a damaged one is refused.
"""

from __future__ import annotations

import re
import sys
import tarfile
from pathlib import Path

_ALLOWED = re.compile(
    r"src/endurancepy/([\w/]+\.py|py\.typed)"
    r"|CHANGELOG\.md|LICENSE|README\.md|pyproject\.toml|PKG-INFO|\.gitignore"
)
_REQUIRED = {"LICENSE", "src/endurancepy/__init__.py", "src/endurancepy/py.typed"}


def problems(folder: Path) -> list[str]:
    """What is wrong with the archive of ``folder``, or an empty list."""
    archives = sorted(folder.glob("*.tar.gz"))
    if len(archives) != 1:
        return [f"expected one source archive in {folder}, found {len(archives)}"]
    try:
        with tarfile.open(archives[0], "r:gz") as archive:
            names = {m.name.partition("/")[2] for m in archive if not m.isdir()}
            # tarfile stops before the end of the gzip data, where its checksum is.
            while archive.fileobj and archive.fileobj.read(1 << 20):
                pass
    except (tarfile.TarError, EOFError, OSError) as exc:
        return [f"damaged archive: {exc}"]
    unexpected = sorted(name for name in names if not _ALLOWED.fullmatch(name))
    missing = sorted(_REQUIRED - names)
    return [f"unexpected file: {name}" for name in unexpected] + [
        f"missing file: {name}" for name in missing
    ]


def main() -> int:
    if len(sys.argv) != 2:
        print("usage: python tools/check_sdist.py FOLDER", file=sys.stderr)
        return 2
    found = problems(Path(sys.argv[1]))
    for problem in found:
        print(problem, file=sys.stderr)
    return 1 if found else 0


if __name__ == "__main__":
    raise SystemExit(main())
