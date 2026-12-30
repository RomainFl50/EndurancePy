"""Plot lap-time evolution for a real session (loaded over the network).

Requires the plotting extra (``pip install endurancepy[plot]``). Run with::

    python examples/plot_lap_evolution.py

Plot non-pit lap times against lap number, one colour per class. When flags
are available, keep only laps with a green flag at the line. No CSV needed.
"""

from __future__ import annotations

from pathlib import Path
from tempfile import mkdtemp

import endurancepy as ep
from endurancepy import plotting
from endurancepy.core import Session


def plot(session: Session, output: str | Path | None = None) -> Path:
    """Render the lap-time evolution scatter for a loaded session."""
    from matplotlib.backends.backend_agg import FigureCanvasAgg
    from matplotlib.figure import Figure

    laps = session.laps
    # Check the whole session before removing pit laps. A green finish-line
    # flag alone does not guarantee that the entire lap was green.
    has_flags = laps["TrackStatus"].fillna("").str.strip().ne("").any()
    clean = laps.pick_wo_box()
    if has_flags:
        clean = clean.pick_track_status("GF")
        status = (
            "Green at the line"
            if len(clean)
            else "No green flag recorded for non-pit laps"
        )
    else:
        status = "Flags unknown, showing non-pit laps"

    fig = Figure(figsize=(9, 5))
    FigureCanvasAgg(fig)
    ax = fig.add_subplot(111)
    seen: set[str] = set()
    for class_name in sorted(laps["Class"].dropna().unique()):
        color = plotting.get_class_color(class_name)
        for _, car_laps in clean.pick_classes(class_name).groupby("CarNumber"):
            valid = car_laps.dropna(subset=["LapNumber", "LapTime"])
            if valid.empty:
                continue
            ax.plot(
                valid["LapNumber"],
                valid["LapTime"].dt.total_seconds(),
                ".-",
                color=color,
                alpha=0.7,
                label=class_name if class_name not in seen else None,
            )
            seen.add(class_name)

    ax.set_xlabel("Lap number")
    ax.set_ylabel("Lap time")
    plotting.format_time_axis(ax, "y")
    ax.set_title(f"Lap-time evolution by class\n{status}")
    if seen:
        ax.legend()

    if output is None:
        folder = Path.home() / ".endurancepy" / "examples"
        folder.mkdir(parents=True, exist_ok=True)
        output = Path(mkdtemp(dir=folder, prefix="run-")) / "lap_evolution.png"
    output = Path(output)
    fig.savefig(output, dpi=120, bbox_inches="tight")
    return output


def main() -> None:
    ep.set_log_level("INFO")  # show discovery/download progress on stderr
    session = ep.get_session(2019, "WEC", "Spa", "Race")
    session.load(season="08_2018-2019")
    print("Saved", plot(session))


if __name__ == "__main__":
    main()
