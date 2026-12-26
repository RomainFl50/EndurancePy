"""Style and script of the page. Nothing here may point outside the file."""

from __future__ import annotations

FONT = (
    "'Bahnschrift', 'DIN Alternate', 'Roboto Condensed', 'Avenir Next', "
    "'Segoe UI', system-ui, sans-serif"
)

STYLE = """
:root {
  --ink: #1b1b18; --soft: #5b5a53; --rule: #dedcd3; --paper: #fbfaf6; --class: #777;
  --face: FONT;
}
* { box-sizing: border-box; }
html { scroll-padding-top: 4rem; -webkit-text-size-adjust: 100%; }
body {
  margin: 0 auto; padding: 0 clamp(1rem, 4vw, 3rem) 3rem; max-width: 78rem;
  color: var(--ink); background: var(--paper);
  font: 1rem/1.5 system-ui, 'Segoe UI', sans-serif;
}
h1, h2, h3, .car, .overline, .key strong, th, td.n { font-family: var(--face); }
h1, h2, h3 { line-height: 1.1; text-wrap: balance; overflow-wrap: anywhere; }
h1 { margin: 0 0 1.75rem; font-size: clamp(2.5rem, 1.5rem + 5vw, 5rem); }
h2 {
  margin: 0 0 .75rem; padding-top: .6rem; border-top: 6px solid var(--ink);
  font-size: clamp(1.75rem, 1.3rem + 1.6vw, 2.5rem);
}
h3 {
  margin: 0 0 .75rem; padding-left: .7rem; border-left: .5rem solid var(--class);
  font-size: 1.4rem;
}
p { margin: 0 0 1rem; max-width: 70ch; }
a { color: inherit; text-underline-offset: .2em; }
a:hover { text-decoration-thickness: 2px; }
:focus-visible { outline: 3px solid #0b57d0; outline-offset: 2px; }
.notice, footer { color: var(--soft); font-size: .8125rem; line-height: 1.45; }
.notice { max-width: none; margin: 0; padding: .75rem 0;
  border-bottom: 1px solid var(--rule); }
.overline { margin: 2.5rem 0 .35rem; font-size: 1.125rem; }
.winners { list-style: none; margin: 0 0 2rem; padding: 0; display: grid;
  grid-template-columns: repeat(auto-fit, minmax(15rem, 1fr)); gap: 1.5rem; }
.winners li { border-top: .5rem solid var(--class); padding-top: .6rem; }
.winners .label { display: block; font-size: .9375rem; }
.car { display: block; font-size: 3.5rem; line-height: 1.05; }
.who b { display: block; }
.who { overflow-wrap: anywhere; }
dl { margin: 0 0 1.5rem; }
dl div { display: grid; grid-template-columns: 9rem 1fr; gap: 1rem; padding: .45rem 0;
  border-top: 1px solid var(--rule); }
dt { color: var(--soft); }
dd { margin: 0; }
.care { margin: 0 0 1.5rem; padding: .9rem 1.1rem; background: #fff3cf;
  border: 1px solid #d9b44a; }
.care ul { margin: 0; padding-left: 1.1rem; }
.contents { position: sticky; top: 0; z-index: 5; display: flex; gap: 1.25rem;
  align-items: baseline; padding: .7rem 0; background: var(--paper);
  border-bottom: 1px solid var(--ink); }
.contents span { color: var(--soft); }
.contents ul { display: flex; gap: 1.25rem; margin: 0; padding: 0; list-style: none;
  overflow-x: auto; white-space: nowrap; }
.contents a, .parts a { display: inline-block; padding: .2rem 0; }
main > section { margin-top: 4rem; }
.intro { color: var(--soft); }
.parts { display: flex; flex-wrap: wrap; gap: .25rem 1.25rem; margin-bottom: 1.5rem; }
.class { margin: 0 0 3rem; }
.scroll { overflow-x: auto; margin: 0 0 1.75rem; }
table { border-collapse: collapse; min-width: min(100%, 46rem); font-size: .9375rem; }
.wide table { min-width: 100%; }
caption { padding: 0 0 .4rem; text-align: left; font-weight: 600; }
caption span { position: sticky; left: 0; display: inline-block;
  max-width: min(100%, calc(100vw - 2rem)); }
.titled caption { position: absolute; width: 1px; height: 1px; padding: 0;
  overflow: hidden; clip-path: inset(50%); }
.scroll { position: relative; }
th, td { padding: .4rem .9rem .4rem 0; border-bottom: 1px solid var(--rule);
  text-align: left; vertical-align: top; }
th:last-child, td:last-child { padding-right: 0; }
thead th { border-bottom: 2px solid var(--ink); white-space: nowrap; font-weight: 600; }
tbody th { font-size: 1.0625rem; }
.n { text-align: right; font-variant-numeric: tabular-nums; white-space: nowrap; }
td small { display: block; color: var(--soft); font-size: .8125rem; }
.n + :not(.n) { padding-left: 1rem; }
.out td, .out th { color: var(--soft); }
.key strong { font-size: 1.75rem; line-height: 1; margin-right: .25rem; }
figure button { font: inherit; font-weight: 600; margin-bottom: .5rem;
  padding: .35rem .8rem;
  color: var(--ink); background: none; border: 2px solid var(--ink); cursor: pointer; }
figure button:hover { color: var(--paper); background: var(--ink); }
.chart .legendtoggle:focus { outline: none; stroke: #0b57d0; stroke-width: 3px;
  stroke-opacity: 1; }
figure { margin: 0 0 1.75rem; }
figcaption { margin-bottom: .5rem; font-weight: 600; max-width: 80ch; }
.chart { width: 100%; }
footer { margin-top: 4rem; padding-top: 1rem; border-top: 1px solid var(--ink); }
footer p { margin-bottom: .5rem; }
@media (max-width: 40rem) {
  dl div { grid-template-columns: 1fr; gap: 0; }
  .contents span { display: none; }
  .car { font-size: 2.75rem; }
}
@media print {
  body { background: #fff; padding: 0; font-size: 10pt; }
  .contents, .parts, figure button { display: none; }
  .scroll { overflow: visible; }
  main > section { margin-top: 2rem; }
  h2, h3, .intro, caption, figcaption { break-after: avoid; }
  tr, figure, .winners li { break-inside: avoid; }
  thead { display: table-header-group; }
}
""".replace("FONT", FONT)

SCRIPT = """
(() => {
  const charts = [...document.querySelectorAll('.chart')];
  const touch = matchMedia('(pointer: coarse)').matches;
  const short = {'Safety car': 'SC', 'Red flag': 'Red', 'Code 60': 'C60'};
  const config = {
    responsive: true, displaylogo: false, displayModeBar: touch ? false : 'hover',
    modeBarButtonsToRemove: ['select2d', 'lasso2d'],
  };

  function layoutFor(chart, layout) {
    if (touch) layout.dragmode = false;  // a finger scrolls the page
    if (chart.clientWidth < 700) {
      layout.margin = {...layout.margin, l: 48, r: 4};
      layout.legend = {
        ...layout.legend, title: {}, orientation: 'h', x: 0, y: -0.14, yanchor: 'top',
      };
      for (const label of layout.annotations || [])
        label.text = short[label.text] || label.text;
    }
    return layout;
  }

  function draw(chart) {
    if (chart.dataset.drawn) return;
    chart.dataset.drawn = 'yes';
    const data = document.getElementById(chart.id + '-data');
    const figure = JSON.parse(data.textContent);
    chart.replaceChildren();
    const layout = layoutFor(chart, figure.layout);
    if (layout.yaxis.range) addWholeView(chart, layout.yaxis.range.slice());
    Plotly.newPlot(chart, figure.data, layout, config);
    openLegend(chart);
    chart.on('plotly_afterplot', () => openLegend(chart));
  }

  // The first view leaves out the cars far behind: one button shows them.
  function addWholeView(chart, first) {
    const button = document.createElement('button');
    button.type = 'button';
    button.textContent = 'Show every car';
    let whole = false;
    button.addEventListener('click', () => {
      whole = !whole;
      button.textContent = whole ? 'Leave out the cars far behind' : 'Show every car';
      Plotly.relayout(chart, whole
        ? {'yaxis.autorange': true} : {'yaxis.range': first.slice()});
    });
    chart.before(button);
  }

  // Plotly draws its legend for a mouse only: let the keyboard reach each entry.
  function openLegend(chart) {
    const entries = [...chart.querySelectorAll('.legend .traces')];
    entries.forEach((entry, index) => {
      const toggle = entry.querySelector('.legendtoggle');
      const trace = entry.__data__ && entry.__data__[0] && entry.__data__[0].trace;
      if (!toggle || !trace) return;
      const name = entry.querySelector('.legendtext').textContent;
      toggle.setAttribute('tabindex', '0');
      toggle.setAttribute('role', 'button');
      toggle.setAttribute('aria-label', name);
      toggle.setAttribute('aria-pressed', String(trace.visible === true));
      toggle.onkeydown = event => {
        if (event.key !== 'Enter' && event.key !== ' ') return;
        event.preventDefault();
        const group = trace.legendgroup;
        const traces = chart.data.map((t, n) => n).filter(
          n => group ? chart.data[n].legendgroup === group : n === trace.index);
        chart.dataset.focus = index;
        Plotly.restyle(
          chart, {visible: trace.visible === true ? 'legendonly' : true}, traces);
      };
    });
    if (chart.dataset.focus === undefined) return;
    const next = entries[chart.dataset.focus];
    delete chart.dataset.focus;
    if (next) next.querySelector('.legendtoggle').focus({preventScroll: true});
  }

  const seen = new IntersectionObserver(entries => {
    for (const entry of entries) {
      if (!entry.isIntersecting) continue;
      seen.unobserve(entry.target);
      draw(entry.target);
    }
  }, {rootMargin: '400px'});
  charts.forEach(chart => seen.observe(chart));

  // Paper has no scrolling: draw everything, at the width of a page.
  addEventListener('beforeprint', () => charts.forEach(chart => {
    draw(chart);
    Plotly.relayout(chart, {width: 700});
  }));
  addEventListener('afterprint', () => charts.forEach(
    chart => Plotly.relayout(chart, {width: null, autosize: true})));
})();
"""
