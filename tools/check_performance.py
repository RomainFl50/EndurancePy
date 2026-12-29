"""Measure a 24-hour race against the limits of time, memory and size.

For maintainers, not part of the package. Close the other programs first.

    python tools/check_performance.py

The race is first downloaded to a temporary folder, deleted at the end. It is then
loaded and reported in new processes that only read the downloads. The highest of each
figure counts. The exit code is 1 above a limit.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import endurancepy as ep
from endurancepy.exceptions import SessionNotAvailableError

RACE = (2024, "WEC", "Le Mans", "Race")
#: Of the complete race: fewer laps would be measured for nothing.
LAPS = 15593
RUNS = 3
#: Agreed for the computer of the maintainer, with a good margin.
LIMITS = {
    "load (s)": 15.0,
    "report (s)": 15.0,
    "memory (MB)": 500.0,
    "report size (MB)": 10.0,
}


def _peak_memory() -> float:
    """The most memory that this process has used, in MB."""
    if sys.platform == "win32":
        import ctypes
        from ctypes import wintypes

        class Counters(ctypes.Structure):
            _fields_ = [
                ("cb", wintypes.DWORD),
                ("PageFaultCount", wintypes.DWORD),
                ("PeakWorkingSetSize", ctypes.c_size_t),
                ("others", ctypes.c_size_t * 7),
            ]

        counters = Counters(cb=ctypes.sizeof(Counters))
        process = ctypes.windll.kernel32.GetCurrentProcess
        process.restype = wintypes.HANDLE
        read = ctypes.windll.psapi.GetProcessMemoryInfo
        read.argtypes = [wintypes.HANDLE, ctypes.POINTER(Counters), wintypes.DWORD]
        if not read(process(), ctypes.byref(counters), counters.cb):
            raise ctypes.WinError()
        return float(counters.PeakWorkingSetSize / 1e6)
    import resource

    unit = 1 if sys.platform == "darwin" else 1024
    return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss * unit / 1e6


def measure(folder: Path) -> dict[str, float]:
    """Load the race from its downloads, write its report, and return the figures.

    ``folder`` belongs to this tool: its parsed tables are deleted.
    """
    ep.Cache.enable_cache(folder)
    ep.Cache.clear_cache()  # only the parsed tables: the downloads stay
    ep.Cache.offline_mode(True)
    session = ep.get_session(*RACE)
    start = time.perf_counter()
    session.load()
    loaded = time.perf_counter()
    if len(session.laps) != LAPS or not session._results_published:
        raise SessionNotAvailableError("The race is not complete: nothing to compare.")
    begun = time.perf_counter()
    page = ep.report(session, folder / "performance.html", overwrite=True)
    written = time.perf_counter()
    size = page.stat().st_size / 1e6
    figures = (loaded - start, written - begun, _peak_memory(), size)
    return dict(zip(LIMITS, figures, strict=True))


def _new_process(folder: Path) -> dict[str, float]:
    command = [sys.executable, str(Path(__file__)), "--once", str(folder)]
    run = subprocess.run(command, stdout=subprocess.PIPE, text=True, check=True)
    figures: dict[str, float] = json.loads(run.stdout.splitlines()[-1])
    return figures


def main(arguments: list[str] | None = None) -> int:
    """Run the command."""
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    # Used by this tool itself: one run, in this process, without the limits.
    parser.add_argument("--once", type=Path, help=argparse.SUPPRESS)
    options = parser.parse_args(arguments)
    if options.once:
        print(json.dumps(measure(options.once)))
        return 0

    with tempfile.TemporaryDirectory(prefix="endurancepy-performance-") as name:
        folder = Path(name)
        ep.Cache.enable_cache(folder)
        ep.get_session(*RACE).load()  # downloads the files
        ep.Cache._close_http_session()  # Windows cannot delete an open file
        runs = [_new_process(folder) for _ in range(RUNS)]
    highest = {name: max(run[name] for run in runs) for name in LIMITS}
    for name, limit in LIMITS.items():
        told = "ok" if highest[name] <= limit else "TOO HIGH"
        print(f"{name:18}{highest[name]:8.1f}  limit {limit:g}  {told}")
    return int(any(highest[name] > limit for name, limit in LIMITS.items()))


if __name__ == "__main__":
    raise SystemExit(main())
