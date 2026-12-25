"""Use an installed wheel without any optional extra (run by CI, not by pytest)."""

from __future__ import annotations

import tempfile
from importlib.resources import files
from pathlib import Path

import endurancepy as ep
from endurancepy import plotting

FIXTURES = Path(__file__).parent / "fixtures"


def main() -> None:
    package = files("endurancepy")
    assert "site-packages" in str(package), f"not the installed wheel: {package}"
    assert package.joinpath("py.typed").is_file()
    assert ep.__version__ != "0.0.0"

    with tempfile.TemporaryDirectory() as cache:
        ep.Cache.enable_cache(cache)
        sources = (FIXTURES / "analysis_sample.csv", None)  # None: from the cache
        for source in sources:
            session = ep.get_session(2024, "WEC", "Le Mans", "Race")
            session.load(source=source)
            assert len(session.laps) == 11 and session.cars == ["8", "7", "83"]
        assert not ep.stint_summary(session).empty

    assert plotting.get_class_color("HYPERCAR").startswith("#")
    try:
        import plotly  # noqa: F401
    except ImportError:
        for draw in (
            lambda: plotting.plot_strategy(session),
            lambda: ep.report(session, "never-written.html"),
        ):
            try:
                draw()
            except ImportError as exc:
                assert "endurancepy[interactive]" in str(exc)
            else:
                raise AssertionError("a chart needs plotly") from None
    print(f"endurancepy {ep.__version__} works from {package}")


if __name__ == "__main__":
    main()
