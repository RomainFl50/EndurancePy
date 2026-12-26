"""Sphinx directives of the gallery: they show some code, run it and show its result.

``chart`` runs code that leaves a Plotly figure in ``fig``. ``example-report`` runs code
that writes the report given as its argument. Both use the invented race of
``gallery_charts``. Plotly and the script of the charts are only loaded by the pages
that hold a chart, once for all of them.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import gallery_charts
from docutils import nodes
from docutils.parsers.rst import Directive
from plotly.offline import get_plotlyjs
from sphinx.application import Sphinx
from sphinx.util.docutils import SphinxDirective

from endurancepy.reporting._assets import SCRIPT


class _Run(SphinxDirective):
    has_content = True
    required_arguments = 1
    final_argument_whitespace = True

    def run(self) -> list[nodes.Node]:
        # The result also depends on the package: never keep it from an older build.
        self.env.note_reread()
        code = "\n".join(self.content)
        shown = nodes.literal_block(code, code, language="python")
        self.set_source_info(shown)
        return [shown, nodes.raw("", self.result(code), format="html")]

    def result(self, code: str) -> str:
        raise NotImplementedError


class Chart(_Run):
    """The argument is the title of the chart."""

    def result(self, code: str) -> str:
        self.env.metadata[self.env.docname]["charts"] = "yes"
        name = f"chart-{self.env.new_serialno('chart') + 1}"
        return gallery_charts.chart_html(code, name, self.arguments[0])


class ExampleReport(_Run):
    """The argument is the name of the report, written next to the page."""

    def result(self, code: str) -> str:
        name = self.arguments[0]
        target = Path(self.env.app.outdir) / name
        gallery_charts.write_report(code, target)
        size = target.stat().st_size / 1e6
        return (
            f'<p class="example-report"><a href="{name}">Open the example report</a> '
            f"<span>Invented race, teams and drivers. {size:.0f} MB, like any report: "
            "each one contains the chart library.</span></p>\n"
        )


def _write_scripts(app: Sphinx) -> None:
    static = Path(app.outdir) / "_static"
    static.mkdir(parents=True, exist_ok=True)
    for name, script in (("plotly.min.js", get_plotlyjs()), ("charts.js", SCRIPT)):
        (static / name).write_text(script, encoding="utf-8", newline="\n")


def _load_scripts(app: Sphinx, page: str, *_: Any) -> None:
    if "charts" in app.env.metadata.get(page, {}):
        app.add_css_file("gallery.css")
        app.add_js_file("plotly.min.js", loading_method="defer")
        app.add_js_file("charts.js", loading_method="defer")


def setup(app: Sphinx) -> dict[str, Any]:
    directives: dict[str, type[Directive]] = {
        "chart": Chart,
        "example-report": ExampleReport,
    }
    for name, directive in directives.items():
        app.add_directive(name, directive)
    app.connect("builder-inited", _write_scripts)
    app.connect("html-page-context", _load_scripts)
    return {"parallel_read_safe": True, "parallel_write_safe": True}
