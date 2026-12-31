"""Self-contained, read-only HTML for a LiveDiff rollout report."""

from collections import Counter
from html import escape

_CSS = """
:root {color-scheme:dark; --line:#2b3748; --dim:#a8b8cd; --ink:#eff5fb; --panel:#15202f}
* {box-sizing:border-box}
body {margin:0; background:#101722; color:var(--ink); font:15px/1.5 system-ui,sans-serif; overflow-wrap:anywhere}
main {max-width:1120px; padding:30px 4vw 48px; margin:auto}
header,.brand,.stats,.legend,.bar,.pair {display:flex; align-items:center; flex-wrap:wrap; gap:8px 20px}
header {justify-content:space-between; padding-bottom:18px; border-bottom:1px solid var(--line)}
.brand {gap:12px; font-size:21px; font-weight:700; letter-spacing:-.5px}
header small {font-weight:500; font-size:15px; letter-spacing:0}
h1 {letter-spacing:-.04em; font-size:clamp(29px,4vw,43px); line-height:1.12; margin:32px 0 12px}
h2 {font-size:19px; margin:26px 0 10px; letter-spacing:-.02em}
code {font:14px/1.5 Menlo,Consolas,monospace; overflow-wrap:anywhere}
small,.stats,footer,.dim,dt {color:var(--dim); font-size:14px}
.stats strong {color:var(--ink); font-variant-numeric:tabular-nums}
.before {color:#ffbc78} .after {color:#57e6bb} .mixed,.partial,.ambiguous,.other {color:#cfbaff}
.unobserved {color:#b6c4d6}
.bar {gap:3px; flex-wrap:nowrap; margin:22px 0 9px; border-radius:3px; overflow:hidden}
.bar i {height:7px; background:currentColor}
.legend {font-size:13px; font-weight:600}
.sheet {border:1px solid var(--line); border-radius:12px; background:var(--panel)}
.grid {display:grid; grid-template-columns:1fr minmax(110px,.8fr) repeat(var(--n),minmax(0,1.2fr)) 14px;
       gap:14px; align-items:center; padding:14px 20px}
.grid>* {min-width:0}
.columns {color:var(--dim); font-size:13px}
.columns code {display:block; color:var(--ink)}
details {border-top:1px solid var(--line)}
summary {cursor:pointer; list-style:none; border-radius:6px}
summary::-webkit-details-marker {display:none}
summary::after {content:"+"; color:var(--dim); font:18px monospace}
details[open]>summary::after {content:"−"}
summary:focus-visible {outline:3px solid #92cfff; outline-offset:2px}
summary:hover,details[open]>summary {background:#1d2b3d}
.mobile {display:none}
.cell small {display:block; font-size:13px}
.overall {font-weight:700}
.evidence {padding:4px 20px 12px; background:#101722; border-radius:0 0 12px 12px}
.item {padding:12px 0}
.item+.item,.review+.review {border-top:1px solid var(--line)}
.item code {font-size:13px}
.review {padding:12px 20px; display:flex; flex-wrap:wrap; gap:6px 20px; justify-content:space-between}
.candidates {margin-top:22px; padding-top:10px}
.candidates summary {display:flex; justify-content:space-between; padding:10px 0; gap:14px}
dt {float:left; clear:left; width:100px}
dd {margin:4px 0 4px 110px}
footer {border-top:1px solid var(--line); margin-top:16px; padding-top:16px}
@media (max-width:760px) {
  .columns {display:none} .mobile {display:block}
  .grid {grid-template-columns:1fr auto 14px; padding:14px; gap:8px}
  summary::after {grid-column:3; grid-row:1}
  .cell {grid-column:1/-1; display:flex; justify-content:space-between; gap:10px}
  .cell>* {min-width:0} .cell :last-child {text-align:right}
  .cell code {font-size:12px} .evidence,.review {padding-inline:14px}
  dt {float:none} dd {margin:0 0 10px} header {gap:6px}
}
"""


def _e(value):
    return escape(str(value))


def _name(binding):
    return _e(binding["module"]) + "." + _e(binding["qualname"])


def _status(value):
    return f'<span class="{_e(value)}">{_e(value.title())}</span>'


def _counts(cells, *, bar=False):
    counts = Counter(c["status"] for c in cells)
    segments, labels = [], []
    for name in ("before", "after", "ambiguous", "other", "unobserved"):
        if n := counts[name]:
            segments.append(f'<i class="{name}" style="flex:{n}"></i>')
            labels.append(f'<span class="{name}">{n} {name}</span>')
    strip = f'<div class="bar" aria-hidden="true">{"".join(segments)}</div>' if bar else ""
    return strip + f'<span class="legend">{"".join(labels)}</span>'


def _evidence(cell):
    fields = [f'{key.replace("_", " ")} · {_e(cell[key])}'
              for key in ("pid", "instance", "captured_at") if key in cell]
    digest = f'<div><code>{_e(cell["digest"])}</code></div>' if cell.get("digest") else ""
    reason = f'<code>{_e(cell["reason"])}</code>' if cell.get("reason") else ""
    return f"""<div class="item">
<div class="pair"><code>{_name(cell)}</code>{_status(cell['status'])}{reason}</div>
{digest}<small>{' &nbsp; '.join(fields)}</small></div>"""


def _worker(row, compact):
    cells = row["bindings"]
    if compact:
        brief = _counts(cells) if cells else "<small>No comparable targets</small>"
        columns = f'<span class="cell">{brief}</span>'
    else:
        columns = ""
        for cell in cells:
            label = _status(cell["status"])
            if cell["status"] == "unobserved" and cell.get("reason"):
                label = f'<small>{_e(cell["reason"].replace("_", " "))}</small>'
            columns += (f'<span class="cell"><code class="mobile dim">{_name(cell)}</code>'
                        f'<span>{label}</span></span>')
    reason = f'<code>{_e(row["reason"])}</code>' if row.get("reason") else ""
    return f"""<details><summary class="grid"><code>{_e(row['worker'])}</code>
<span class="overall">{_status(row['status'])}</span>{columns}</summary>
<div class="evidence">{reason}{''.join(map(_evidence, cells))}</div></details>"""


def _review(plan, unexpected):
    items = []
    for item in plan["review"]:
        label = _e(item["path"])
        if item.get("qualname"):
            label += " · " + _e(item["qualname"])
        items.append(f'<div class="review"><code>{label}</code><code>{_e(item["reason"])}</code></div>')
    for worker in unexpected:
        items.append(f'<div class="review"><code>{_e(worker)}</code>Outside expected roster</div>')
    if not items:
        return ""
    return f'<h2>Needs separate review</h2><div class="sheet">{"".join(items)}</div>'


def _candidates(plan):
    targets = []
    for item in plan["targets"]:
        targets.append(f"""<div class="item">
<div class="pair"><code>{_name(item)}</code><small>{_e(item['path'])}</small></div>
<div class="before">Before · <code>{_e(item['before']['digest'])}</code></div>
<div class="after">After · <code>{_e(item['after']['digest'])}</code></div></div>""")
    return f"""<details class="candidates"><summary><span>Git candidates &amp; function fingerprints
<code class="dim">{_e(plan['before'][:10])} → {_e(plan['after'][:10])}</code></span></summary>
<dl><dt>Source root</dt><dd><code>{_e(plan['source_root'])}</code></dd>
<dt class="before">Before</dt><dd><code>{_e(plan['before'])}</code></dd>
<dt class="after">After</dt><dd><code>{_e(plan['after'])}</code></dd></dl>
{''.join(targets)}</details>"""


def _headline(summary):
    old = len(summary["workers_with_before"])
    if not summary["targets"]:
        return "No comparable functions"
    if old:
        return "1 worker still matches old code" if old == 1 else f"{old} workers still match old code"
    if summary["all_after"]:
        return "All checked bindings match the new code"
    if summary["all_bindings_after"]:
        return "All bindings match after. Review the remaining changes."
    return "Rollout remains unverified"


def render_html(report: dict) -> str:
    """Render existing verdicts. No source lookup, process access or clock reads."""
    if not isinstance(report, dict) or report.get("schema") != "livediff.rollout.v1":
        raise ValueError("expected a livediff.rollout.v1 report")
    plan, s, rows = report["plan"], report["summary"], report["workers"]
    targets, window = plan["targets"], s["window"]
    compact = not 1 <= len(targets) <= 3
    headings = "Binding checks" if compact else "".join(
        f'<span>{_e(t["module"])}<code>{_e(t["qualname"])}</code></span>' for t in targets
    )
    cells = [c for row in rows for c in row["bindings"]]
    workers_label = "expected worker" if s["expected"] == 1 else "expected workers"
    targets_label = "target function" if s["targets"] == 1 else "target functions"
    time_range = "No dated snapshots"
    if window["first"]:
        time_range = f'{_e(window["first"])} to {_e(window["last"])}'
    age = window["max_age_seconds"]
    limit = "Age limit off" if age is None else f"Maximum age {_e(age)} s"
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>LiveDiff · Rollout report</title><style>{_CSS}</style></head><body><main>
<header><div class="brand">
<svg width="30" height="30" viewBox="0 0 36 32" fill="none" stroke-width="5" aria-hidden="true">
<path stroke="#ffbc78" d="M2 6h21M2 16h10"/><path stroke="#57e6bb" d="M21 16h11M11 26h21"/></svg>
LiveDiff <small>Rollout report</small></div>
<small>CPython {_e(plan['runtime']['version'])} · optimize {_e(plan['runtime']['optimize'])}</small></header>
<h1>{_headline(s)}</h1>
<div class="stats"><span><strong>{_e(s['expected'])}</strong> {workers_label}</span>
<span><strong>{_e(s['targets'])}</strong> {targets_label}</span>
<span><strong>{_e(s['observed'])} / {_e(s['checks'])}</strong> bindings observed</span>
<span><strong>{_e(s['classified'])}</strong> uniquely matched</span></div>
{_counts(cells, bar=True) if cells else ''}
<h2>Worker evidence</h2>
<div class="sheet" style="--n:{1 if compact else len(targets)}">
<div class="columns grid"><span>Worker</span><span>Overall</span>{headings}</div>
{''.join(_worker(w, compact) for w in rows)}</div>
{_review(plan, s['unexpected'])}
{_candidates(plan)}
<footer><div>Capture window · {time_range} · {limit}</div>
<p>Read-only snapshot comparison. Matches cover the named bindings at capture time.
Globals, aliases, request execution and behavior remain unverified.</p></footer>
</main></body></html>"""
