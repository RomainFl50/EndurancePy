"""Use the installed wheel alone, then with interactive (run by CI)."""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
from importlib.resources import files
from importlib.util import find_spec
from pathlib import Path
from shutil import which

import endurancepy as ep
from endurancepy import plotting
from endurancepy.alkamel import client, discovery

FIXTURES = Path(__file__).parent / "fixtures"


def command(folder: Path, interactive: bool) -> None:
    executable = which("endurancepy", path=str(Path(sys.executable).parent))
    assert executable
    # Install the fake archive in the child process, including the console script.
    (folder / "sitecustomize.py").write_text(
        """\
from pathlib import Path
from endurancepy.alkamel import client, discovery
from endurancepy.cache import Cache

Cache.offline_mode(True)
discovery.fetch_seasons = lambda host: ["13_2024"]
discovery.fetch_index = lambda *a, **kw: discovery.index_page(
    "Results/13_2024/01_LAC/01_WEC/202406011200_Race/Analysis.CSV"
)
client.download = lambda url: Path("analysis.csv").read_bytes()
""",
        encoding="utf-8",
    )
    (folder / "analysis.csv").write_bytes(
        (FIXTURES / "analysis_sample.csv").read_bytes()
    )

    env = dict(os.environ, PYTHONPATH=str(folder), ENDURANCEPY_CACHE=str(folder))

    def run(*args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [executable, *args],
            cwd=folder,
            env=env,
            capture_output=True,
            text=True,
        )

    assert "report" in run("--help").stdout
    assert ep.__version__ in run("--version").stdout
    result = run("report", "2024", "WEC", "Lac")
    assert "Traceback" not in result.stderr, result.stderr
    path = folder / "2024-WEC-Lac-Race.html"
    if interactive:
        assert result.returncode == 0, result.stderr
        assert result.stdout.splitlines()[0] == str(path)
        assert "Al Kamel Systems" in result.stdout
        assert "Plotly.newPlot" in path.read_text(encoding="utf-8")
        # A downstream reader can exit before we write even the first line.
        reader, writer = os.pipe()
        os.close(reader)
        with os.fdopen(writer, "wb") as stream:
            closed = subprocess.run(
                [executable, "report", "2024", "WEC", "Lac", "-o", "closed.html"],
                cwd=folder,
                env=env,
                stdout=stream,
                stderr=subprocess.PIPE,
            )
        assert closed.returncode == 0 and b"BrokenPipe" not in closed.stderr, closed
        assert (
            b"Exception ignored" not in closed.stderr
            and b"Traceback" not in closed.stderr
        )
        assert (folder / "closed.html").is_file()
    else:
        assert result.returncode == 1 and not path.exists()
        assert 'pip install "endurancepy[interactive]"' in result.stderr


def main() -> None:
    package = files("endurancepy")
    assert "site-packages" in str(package), f"not the installed wheel: {package}"
    assert package.joinpath("py.typed").is_file()
    assert ep.__version__ != "0.0.0"
    assert "endurancepy._cli" not in sys.modules
    interactive = "--interactive" in sys.argv
    assert (find_spec("plotly") is not None) == interactive
    with tempfile.TemporaryDirectory() as folder:
        command(Path(folder), interactive)

    with tempfile.TemporaryDirectory() as cache:
        ep.Cache.enable_cache(cache)
        ep.Cache.offline_mode(True)
        folder = "Results/13_2024/04_LE MANS/267_FIA WEC/202406151600_Race"
        records = discovery.index_page(f"{folder}/23_Analysis.CSV")
        discovery.fetch_seasons = lambda host: ["13_2024"]
        discovery.fetch_index = lambda *args, **kwargs: records
        downloads = [(FIXTURES / "analysis_sample.csv").read_bytes()]
        client.download = lambda url: downloads.pop()
        for _ in range(2):  # from the invented archive, then from the cache
            session = ep.get_session(2024, "WEC", "Le Mans", "Race")
            session.load()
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
