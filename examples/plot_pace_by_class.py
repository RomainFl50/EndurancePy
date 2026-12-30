"""Plot race pace by class for a real session (loaded over the network).

Requires the plotting extra (``pip install endurancepy[plot]``). Run with::

    python examples/plot_pace_by_class.py

Show non-pit laps by class. When flags are available, keep only laps with a
green flag at the line. No CSV path needed.
"""

from __future__ import annotations

from pathlib import Path
from tempfile import mkdtemp

import endurancepy as ep
from endurancepy import plotting
from endurancepy.core import Session


def plot(session: Session, output: str | Path | None = None) -> Path:
    """Render the pace-by-class box plot for a loaded session."""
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

    data, labels, colors = [], [], []
    for class_name in sorted(laps["Class"].dropna().unique()):
        # Representative pace: laps within 107% of the class best (drops the
        # safety-car / heavy-traffic laps that would otherwise skew the box).
        cls = clean.pick_classes(class_name).pick_quicklaps()
        seconds = cls["LapTime"].dropna().dt.total_seconds()
        if len(seconds):
            data.append(seconds.to_numpy())
            labels.append(class_name)
            colors.append(plotting.get_class_color(class_name))

    fig = Figure(figsize=(8, 5))
    FigureCanvasAgg(fig)
    ax = fig.add_subplot(111)
    if data:
        box = ax.boxplot(data, patch_artist=True)
        for patch, color in zip(box["boxes"], colors, strict=False):
            patch.set_facecolor(color)
        ax.set_xticks(range(1, len(labels) + 1))
        ax.set_xticklabels(labels)
    ax.set_ylabel("Lap time")
    plotting.format_time_axis(ax, "y")
    ax.set_title(f"Race pace by class (within 107% of class best)\n{status}")

    if output is None:
        folder = Path.home() / ".endurancepy" / "examples"
        folder.mkdir(parents=True, exist_ok=True)
        output = Path(mkdtemp(dir=folder, prefix="run-")) / "pace_by_class.png"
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
