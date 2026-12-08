"""Graphs of a load-test run (OPS-20): one SVG from loadgen.py's samples.csv and jobs.csv, standard library only.

    python devops/autoscale/graphs.py devops/autoscale/evidence/<run>      # writes <run>/autoscale.svg

Three panels on one time axis (seconds from the start of the load), each with its own single y axis:
  1. workers running per service (the autoscaler's decisions, as they happened);
  2. jobs waiting for a worker, per queue;
  3. each job's queue wait, at the time it was enqueued, with the 30 s target.
Colour follows the entity in every panel: design runs / `worker` slot 1 (blue), compile runs / `compile-worker`
slot 2 (orange), the reference palette's first two categorical slots, light and dark.
"""
from __future__ import annotations

import csv
import json
import math
import sys
from datetime import datetime
from pathlib import Path
from xml.sax.saxutils import escape

W, LEFT, RIGHT, PANEL_H, GAP, TOP = 920, 64, 150, 170, 56, 96
SERIES = (("w", "skills", "design runs (worker)"), ("c", "compile", "compile runs (compile-worker)"))

STYLE = """
.viz { --surface:#ffffff; --text:#191919; --text2:#666666; --grid:#e6e6e6; --axis:#bdbdbd;
       --s1:#257de0; --s2:#f47230; --ref:#191919; }
@media (prefers-color-scheme: dark) {
  .viz { --surface:#191919; --text:#efefef; --text2:#9c9c9c; --grid:#333333; --axis:#555555;
         --s1:#338ced; --s2:#e76624; --ref:#efefef; }
}
.bg { fill: var(--surface); }
text { font: 12px system-ui, -apple-system, 'Segoe UI', sans-serif; fill: var(--text2); }
.title { font-size: 14px; font-weight: 600; fill: var(--text); }
.head { font-size: 16px; font-weight: 600; fill: var(--text); }
.label { fill: var(--text); }
.grid { stroke: var(--grid); stroke-width: 1; }
.axis { stroke: var(--axis); stroke-width: 1; }
.ref { stroke: var(--ref); stroke-width: 1.5; stroke-dasharray: 5 4; }
.l1 { stroke: var(--s1); stroke-width: 2; fill: none; stroke-linejoin: round; }
.l2 { stroke: var(--s2); stroke-width: 2; fill: none; stroke-linejoin: round; }
.d1 { fill: var(--s1); stroke: var(--surface); stroke-width: 2; }
.d2 { fill: var(--s2); stroke: var(--surface); stroke-width: 2; }
"""


def num(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def nice_max(v: float, floor: float) -> float:
    v = max(v, floor)
    mag = 10 ** math.floor(math.log10(v))
    for m in (1, 2, 2.5, 5, 10):
        if m * mag >= v:
            return m * mag
    return 10 * mag


def ticks(top: float, n: int = 4) -> list[float]:
    step = top / n
    return [round(i * step, 6) for i in range(n + 1)]


def fmt(v: float) -> str:
    return f"{v:g}"


def render(run: Path) -> Path:
    samples = list(csv.DictReader((run / "samples.csv").open()))
    jobs = list(csv.DictReader((run / "jobs.csv").open()))
    summary = json.loads((run / "summary.json").read_text())
    start = datetime.fromisoformat(summary["start_utc"])
    target = float(summary["target_p95_wait_s"])

    for j in jobs:
        j["t"] = (datetime.fromisoformat(j["enqueued"]) - start).total_seconds()
    t_end = max([num(s["t"]) or 0 for s in samples] + [j["t"] for j in jobs] + [60])
    t_end = math.ceil(t_end / 60) * 60
    plot_w = W - LEFT - RIGHT
    x = lambda t: LEFT + plot_w * t / t_end  # noqa: E731

    present = [(k, q, name) for k, q, name in SERIES
               if any(num(s.get(f"{k}_replicas")) for s in samples) or any(j["queue"] == q for j in jobs)]
    out: list[str] = []
    y0 = TOP

    def panel(title: str, unit: str, top: float, draw) -> None:
        nonlocal y0
        y = lambda v: y0 + PANEL_H - PANEL_H * v / top  # noqa: E731
        out.append(f'<text class="title" x="{LEFT}" y="{y0 - 14}">{escape(title)}</text>')
        for tv in ticks(top):
            out.append(f'<line class="grid" x1="{LEFT}" x2="{LEFT + plot_w}" y1="{y(tv):.1f}" y2="{y(tv):.1f}"/>')
            out.append(f'<text x="{LEFT - 8}" y="{y(tv) + 4:.1f}" text-anchor="end">{fmt(tv)}</text>')
        out.append(f'<text x="{LEFT - 8}" y="{y0 - 14}" text-anchor="end">{escape(unit)}</text>')
        for tm in range(0, int(t_end) + 1, 60):
            out.append(f'<line class="axis" x1="{x(tm):.1f}" x2="{x(tm):.1f}" y1="{y0 + PANEL_H}" y2="{y0 + PANEL_H + 4}"/>')
            out.append(f'<text x="{x(tm):.1f}" y="{y0 + PANEL_H + 17}" text-anchor="middle">{tm // 60}:00</text>')
        out.append(f'<line class="axis" x1="{LEFT}" x2="{LEFT + plot_w}" y1="{y0 + PANEL_H}" y2="{y0 + PANEL_H}"/>')
        draw(y)
        y0 += PANEL_H + GAP + 14

    def step_line(key: str, cls: str, y, label: str) -> None:
        pts, last = [], None
        for s in samples:
            t, v = num(s["t"]), num(s.get(key))
            if t is None or v is None:
                continue
            if last is not None:
                pts.append(f"{x(t):.1f},{y(last):.1f}")
            pts.append(f"{x(t):.1f},{y(v):.1f}")
            last = v
        if pts:
            out.append(f'<polyline class="{cls}" points="{" ".join(pts)}"/>')
            ly = float(pts[-1].split(",")[1])
            out.append(f'<text class="label" x="{LEFT + plot_w + 8}" y="{ly + 4:.1f}">{escape(label)}</text>')

    # 1. workers
    top = nice_max(max([num(s.get(f"{k}_replicas")) or 0 for s in samples for k, _, _ in present] + [1]), 4)

    def draw_workers(y):
        for i, (k, _, name) in enumerate(present, 1):
            step_line(f"{k}_replicas", f"l{i}", y, name.split(" (")[1].rstrip(")"))
    panel("Workers running", "workers", top, draw_workers)

    # 2. jobs waiting
    top = nice_max(max([num(s.get(f"{k}_ready")) or 0 for s in samples for k, _, _ in present] + [1]), 4)

    def draw_ready(y):
        for i, (k, _, name) in enumerate(present, 1):
            step_line(f"{k}_ready", f"l{i}", y, name.split(" (")[0])
    panel("Jobs waiting for a worker", "jobs", top, draw_ready)

    # 3. each job's wait
    waits = [num(j["wait_s"]) for j in jobs if num(j["wait_s"]) is not None]
    top = nice_max(max(waits + [target * 1.5]), 10)

    def draw_waits(y):
        out.append(f'<line class="ref" x1="{LEFT}" x2="{LEFT + plot_w}" y1="{y(target):.1f}" y2="{y(target):.1f}"/>')
        out.append(f'<text class="label" x="{LEFT + plot_w + 8}" y="{y(target) + 4:.1f}">target {fmt(target)} s (p95)</text>')
        for i, (_, q, name) in enumerate(present, 1):
            for j in jobs:
                w = num(j["wait_s"])
                if j["queue"] == q and w is not None:
                    out.append(f'<circle class="d{i}" cx="{x(j["t"]):.1f}" cy="{y(w):.1f}" r="4">'
                               f'<title>{escape(name)}: waited {w:.1f} s (enqueued at {j["t"]:.0f} s)</title></circle>')
    panel("Queue wait of each job, at the time it was enqueued", "seconds", top, draw_waits)

    # legend (identity never by colour alone: panels 1-2 are also direct-labelled)
    legend, lx = [], LEFT
    for i, (_, q, name) in enumerate(present, 1):
        legend.append(f'<circle class="d{i}" cx="{lx + 5}" cy="{TOP - 50}" r="5"/>'
                      f'<text class="label" x="{lx + 15}" y="{TOP - 46}">{escape(name)}</text>')
        lx += 20 + 7.2 * len(name) + 24
    q = summary.get("queues", {})
    head = " · ".join(f"{name.split(' (')[0]}: p95 wait {q[qq]['p95_wait_s']:.1f} s over {q[qq]['jobs']} jobs"
                      for _, qq, name in present if qq in q)
    h = y0 - GAP + 10
    svg = (f'<svg xmlns="http://www.w3.org/2000/svg" class="viz" width="{W}" height="{h:.0f}" viewBox="0 0 {W} {h:.0f}"'
           f' role="img" aria-label="{escape(head)}"><style>{STYLE}</style>'
           f'<rect class="bg" width="100%" height="100%"/>'
           f'<text class="head" x="{LEFT}" y="22">{escape(summary["scenario"])} run: {escape(head)}</text>'
           + "".join(legend) + "".join(out) + "</svg>\n")
    path = run / "autoscale.svg"
    path.write_text(svg)
    return path


if __name__ == "__main__":
    print(render(Path(sys.argv[1])))
