"""After one mode's load (OPS-13): Prometheus query results for the run window, the container resource
samples, and one summary with a verdict. Runs in the Locust container (it shares the api's network,
where Prometheus is reachable), called by devops/perf/run.sh once per mode (SSE and polling are
measured separately, each in its own results folder):

    python /app/perf/summarize.py /results <locust exit> <users> <run time s> <acceptance 0|1> \
        <failed jobs> <drained 0|1>

<failed jobs> and <drained> come from run.sh's database and queue checks after this mode's load.
Writes /results/prometheus/*.json (raw query results), /results/summary.json and /results/summary.md,
which include a per-phase breakdown of the end-to-end time (PHASES below) from Locust's per-generation
timelines and the server's timestamps (rq-jobs.txt, design-runs.txt, compilations.txt, from run.sh).

    python /app/perf/summarize.py --compare <results root>

prints SSE against polling, phase by phase, from both modes' summary.json (run.sh puts it at the top of
the run's summary.md).
Exits 0 only when every BE-19 target held (TARGETS below; README.md, "Pass criteria"). With
<acceptance> 1 (the `full` profile, not custom) the load itself must also be BE-19's: 10 users for
5 minutes. Otherwise it must be the load run.sh asked for, and the run is not BE-19 acceptance.
"""

import csv
import json
import math
import os
import re
import sys
import urllib.parse
import urllib.request
from datetime import datetime, timezone

PROM = "http://prometheus:9090/api/v1"
# BE-19's targets, agreed between Backend and DevOps. Fake AI only: they measure the platform (API,
# queue, workers, SSE), never a model. "API p95" is Locust's client-side p95 over every real HTTP
# request of the mode (the locustfile's synthetic FLOW events are not requests).
TARGETS = {
    "users": 10,
    "run_time_s": 300,
    "api_p95_ms": 500,
    "e2e_p95_ms": 30_000,
    "error_rate_below": 0.01,
    "sse_failures": 0,
    "failed_jobs": 0,
}
# Prometheus' own scrapes and the health checks are not load.
NOT_LOAD = 'handler!~"/metrics|/health|/ready"'


def query(path: str, **params) -> dict:
    url = f"{PROM}/{path}?{urllib.parse.urlencode(params)}"
    with urllib.request.urlopen(url, timeout=30) as response:
        return json.load(response)


def scalar(result: dict) -> float | None:
    data = result.get("data", {}).get("result", [])
    if not data:
        return None
    value = float(data[0]["value"][1])
    return None if math.isnan(value) else value


def fmt_ms(value) -> str:
    return "n/a" if value is None else f"{value / 1000:.2f} s" if value >= 1000 else f"{value:.0f} ms"


def fmt_kib(value) -> str:
    return "n/a" if value is None else f"{value / 1024:.1f} KiB"


def fmt_s(value) -> str:
    return "n/a" if value is None else fmt_ms(value * 1000)


def mem_mib(text: str) -> float:
    match = re.match(r"([\d.]+)\s*([KMG]i?B|B)", text.strip())
    if not match:
        return 0.0
    number, unit = float(match.group(1)), match.group(2)
    return number * {"B": 1 / 2**20, "KiB": 1 / 1024, "KB": 1 / 1024, "MiB": 1, "MB": 1,
                     "GiB": 1024, "GB": 1024}[unit]


# ---------------------------------------------------------------- where the time goes
# One generation's end-to-end time, cut into phases at points in time that follow each other: Locust's
# timeline (perf_listener.py) for the client's side, design-runs.txt / compilations.txt (Postgres) and
# rq-jobs.txt (Redis) for the server's (run.sh writes them). One Docker host, one clock. Each phase runs
# from the previous point to its own, so a generation's phases add up to its end-to-end time exactly.
# Means add up across phases; percentiles do not.
PHASES = [
    ("client", "Project / Create, then the design request is sent", "design_create_start"),
    # When the API asks no questions, Design / Create enqueues the design job itself, before it answers:
    # the next two points are then absent and the phase after them runs from the request to the enqueue.
    ("api", "Design / Create (API: request analysis; only when it asks questions)", "design_create_end"),
    ("client", "needs_input reaches the client, answers sent (SSE: first stream; polling: first poll)",
     "answers_start"),
    ("api", "Design request until its job is enqueued (Answers' screening, or all of Create's analysis "
     "when no questions)", "design_enqueued"),
    ("queue", "Design queue wait (RQ: enqueued until a worker starts it)", "design_started"),
    ("worker", "Design worker execution (until `completed` is committed)", "design_completed"),
    ("notify", "Design completion until the client sees it (SSE `done` event / a status poll)",
     "design_seen"),
    ("api", "Compilation / Create until its job row exists", "compile_created"),
    ("queue", "Compilation queue wait (until the compile-worker claims the job)", "compile_started"),
    ("worker", "Compilation worker execution (until the compilation is completed)", "compile_completed"),
    ("notify", "Compilation completion until the client sees it (status polls, both modes)",
     "compile_seen"),
    ("client", "Download and ZIP check, end of the task", "e2e_end"),
]
E2E_MEASURED = (
    "End-to-end is the locustfile's `Generation / End-to-End` flow: client-side time from just before "
    "`POST /projects` to after the downloaded ZIP is checked, in one Locust task (the 1-3 s wait between "
    "tasks is not in it). Design completion is seen through SSE in SSE mode and by polling "
    "`GET /design-runs/{id}` every 1 s in polling mode; the compilation is polled every 1 s in both modes."
)


def _float(text: str) -> float | None:
    return None if text in ("-", "") else float(text)


def _rq_time(text: str) -> float | None:
    if text in ("-", ""):
        return None
    try:
        return datetime.fromisoformat(text.replace("Z", "+00:00")).replace(tzinfo=timezone.utc).timestamp()
    except ValueError:
        return None


def _rows(path: str) -> list[list[str]]:
    if not os.path.exists(path):
        return []
    with open(path, encoding="utf-8") as f:
        return [line.split() for line in f if line.strip()]


def breakdown(out: str, generations: list[dict]) -> dict:
    """Per-phase statistics over this mode's successful generations, or why there are none."""
    rq: dict[str, list[str]] = {}
    for row in _rows(os.path.join(out, "rq-jobs.txt")):
        # The latest sample of each job wins (a job is sampled until Redis expires it).
        if len(row) == 6:
            rq[row[0]] = row
    designs = {r[0]: r for r in _rows(os.path.join(out, "design-runs.txt")) if len(r) == 5}
    compiles = {r[0]: r for r in _rows(os.path.join(out, "compilations.txt")) if len(r) == 9}

    phases: dict[str, list[float]] = {label: [] for _, label, _ in PHASES}
    e2e: list[float] = []
    used = 0
    missing: dict[str, int] = {}
    counts: dict[str, list[int]] = {"sse_streams": [], "design_polls": [], "compilation_polls": []}
    for gen in generations:
        if not gen.get("ok"):
            continue
        design = designs.get(gen.get("design_run_id") or "")
        comp = compiles.get(gen.get("compilation_id") or "")
        job = rq.get(design[1]) if design else None
        points = {
            "e2e_start": gen.get("e2e_started_at"),
            "design_create_start": (gen.get("design_create") or [None])[0],
            "design_create_end": (gen.get("design_create") or [None, None])[1],
            "answers_start": (gen.get("design_answers") or [None])[0],
            "design_enqueued": _rq_time(job[2]) if job else None,
            "design_started": _rq_time(job[3]) if job else None,
            "design_completed": _float(design[3]) if design else None,
            "design_seen": gen.get("design_seen_at"),
            "compile_created": _float(comp[5]) if comp else None,
            "compile_started": _float(comp[6]) if comp else None,
            "compile_completed": _float(comp[2]) if comp else None,
            "compile_seen": gen.get("compilation_seen_at"),
            "e2e_end": gen.get("e2e_ended_at"),
        }
        # A run the API answered without questions has no answers step: that phase is simply absent.
        optional = {"design_create_end", "answers_start"} if gen.get("design_answers") is None else set()
        if optional:
            points["design_create_end"] = points["answers_start"] = None
        absent = [k for k, v in points.items() if v is None and k not in optional]
        if absent:
            for k in absent:
                missing[k] = missing.get(k, 0) + 1
            continue
        used += 1
        e2e.append(points["e2e_end"] - points["e2e_start"])
        previous = points["e2e_start"]
        for _, label, key in PHASES:
            if points[key] is None:
                continue
            phases[label].append(points[key] - previous)
            previous = points[key]
        for key in counts:
            counts[key].append(gen.get(key, 0))

    def describe(values: list[float]) -> dict:
        ms = [v * 1000 for v in values]
        return {"n": len(ms), "mean_ms": sum(ms) / len(ms) if ms else None,
                "p50_ms": percentile(ms, 50), "p95_ms": percentile(ms, 95), "max_ms": max(ms) if ms else None}

    return {
        "how_e2e_is_measured": E2E_MEASURED,
        "generations_ok": sum(1 for g in generations if g.get("ok")),
        "generations_used": used,
        "missing_points": missing,
        "e2e": describe(e2e),
        "phases": [{"kind": kind, "phase": label, **describe(phases[label])} for kind, label, _ in PHASES],
        "per_generation_mean": {k: (sum(v) / len(v) if v else None) for k, v in counts.items()},
    }


def percentile(values: list[float], p: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    return ordered[max(0, math.ceil(p / 100 * len(ordered)) - 1)]


def breakdown_lines(b: dict) -> list[str]:
    lines = ["### Where the end-to-end time goes", "", b["how_e2e_is_measured"], ""]
    if not b["generations_used"]:
        return lines + [f"No breakdown: none of the {b['generations_ok']} successful generations has every "
                        f"timestamp (missing: {b['missing_points'] or 'no generations'})."]
    e2e = b["e2e"]
    lines += [
        f"{b['generations_used']} of {b['generations_ok']} successful generations"
        + (f" (the rest lack: {b['missing_points']})" if b["missing_points"] else "")
        + f". Their end-to-end mean is {fmt_ms(e2e['mean_ms'])}, p50 {fmt_ms(e2e['p50_ms'])}, "
        f"p95 {fmt_ms(e2e['p95_ms'])}. The phases' means add up to the end-to-end mean; percentiles do not.",
        "",
        "| Phase | Kind | mean | p50 | p95 | max | share of mean |",
        "|---|---|---:|---:|---:|---:|---:|",
    ]
    for p in b["phases"]:
        if not p["n"]:
            continue
        share = p["mean_ms"] / e2e["mean_ms"] if e2e["mean_ms"] else 0
        lines.append(f"| {p['phase']} | {p['kind']} | {fmt_ms(p['mean_ms'])} | {fmt_ms(p['p50_ms'])} | "
                     f"{fmt_ms(p['p95_ms'])} | {fmt_ms(p['max_ms'])} | {share:.0%} |")
    per = b["per_generation_mean"]
    lines += ["", "Per generation, on average: "
              f"{per['sse_streams'] or 0:.1f} SSE streams, {per['design_polls'] or 0:.1f} design status polls, "
              f"{per['compilation_polls'] or 0:.1f} compilation status polls."]
    return lines


def compare(root: str) -> int:
    """SSE against polling, phase by phase, from each mode's summary.json (markdown on stdout)."""
    modes = {}
    for mode in ("sse", "polling"):
        with open(os.path.join(root, mode, "summary.json"), encoding="utf-8") as f:
            modes[mode] = json.load(f).get("breakdown") or {}
    sse, poll = modes["sse"], modes["polling"]
    if not sse.get("generations_used") or not poll.get("generations_used"):
        print("## SSE vs polling\n\nNo comparison: a mode has no complete breakdown (see its section).")
        return 0
    lines = ["## SSE vs polling: where the difference is (means)", "",
             "| Phase | SSE | Polling | SSE - polling |", "|---|---:|---:|---:|"]
    diffs = []
    for s, p in zip(sse["phases"], poll["phases"]):
        if s["mean_ms"] is None and p["mean_ms"] is None:
            continue
        d = (s["mean_ms"] or 0) - (p["mean_ms"] or 0)
        diffs.append((abs(d), d, s["phase"]))
        lines.append(f"| {s['phase']} | {fmt_ms(s['mean_ms'])} | {fmt_ms(p['mean_ms'])} | "
                     f"{'+' if d >= 0 else '-'}{fmt_ms(abs(d))} |")
    d = sse["e2e"]["mean_ms"] - poll["e2e"]["mean_ms"]
    lines.append(f"| **End-to-end** | **{fmt_ms(sse['e2e']['mean_ms'])}** | **{fmt_ms(poll['e2e']['mean_ms'])}** "
                 f"| **{'+' if d >= 0 else '-'}{fmt_ms(abs(d))}** |")
    top = sorted(diffs, reverse=True)[:3]
    lines += ["", "Largest differences: " + "; ".join(
        f"{label} ({'+' if dd >= 0 else '-'}{fmt_ms(abs(dd))})" for _, dd, label in top) + ".",
        f"End-to-end p95: SSE {fmt_ms(sse['e2e']['p95_ms'])}, polling {fmt_ms(poll['e2e']['p95_ms'])}."]
    print("\n".join(lines))
    return 0


def main() -> int:
    if len(sys.argv) == 3 and sys.argv[1] == "--compare":
        return compare(sys.argv[2])
    if len(sys.argv) != 8:
        print(__doc__, file=sys.stderr)
        return 2
    out = sys.argv[1]
    locust_exit, users, run_time_s, acceptance, failed_jobs, drained = map(int, sys.argv[2:8])
    with open(os.path.join(out, "run.json"), encoding="utf-8") as f:
        run = json.load(f)
    start, end = run["started_at"], run["ended_at"]
    window = f"{math.ceil(end - start) + 10}s"

    # ---------------------------------------------------------------- Prometheus, the server's view
    os.makedirs(os.path.join(out, "prometheus"), exist_ok=True)
    instant = {
        "requests_by_status": f"sum by (status) (increase(http_requests_total{{{NOT_LOAD}}}[{window}]))",
        "server_p50_s": f"histogram_quantile(0.5, sum by (le) (increase(http_request_duration_seconds_bucket{{{NOT_LOAD}}}[{window}])))",
        "server_p95_s": f"histogram_quantile(0.95, sum by (le) (increase(http_request_duration_seconds_bucket{{{NOT_LOAD}}}[{window}])))",
        "server_p95_by_route_s": f"histogram_quantile(0.95, sum by (le, handler) (increase(http_request_duration_seconds_bucket{{{NOT_LOAD}}}[{window}])))",
        "queue_depth_max": f'max_over_time(redis_key_size{{key="rq:queue:skills"}}[{window}])',
    }
    ranged = {
        "rps_by_status": f"sum by (status) (rate(http_requests_total{{{NOT_LOAD}}}[30s]))",
        "p95_by_route_s": f"histogram_quantile(0.95, sum by (le, handler) (rate(http_request_duration_seconds_bucket{{{NOT_LOAD}}}[30s])))",
        "queue_depth": 'max by (key) (redis_key_size{key=~"rq:queue:.*"})',
    }
    prom: dict = {}
    try:
        for name, expr in instant.items():
            result = query("query", query=expr, time=f"{end:.3f}")
            prom[name] = result
            with open(os.path.join(out, "prometheus", f"{name}.json"), "w", encoding="utf-8") as f:
                json.dump({"query": expr, "time": end, **result}, f, indent=2)
        for name, expr in ranged.items():
            result = query("query_range", query=expr, start=f"{start:.3f}", end=f"{end:.3f}", step="5")
            with open(os.path.join(out, "prometheus", f"{name}.range.json"), "w", encoding="utf-8") as f:
                json.dump({"query": expr, "start": start, "end": end, "step": 5, **result}, f, indent=2)
    except OSError as exc:
        print(f"summarize: WARNING Prometheus queries failed ({exc}); Locust's numbers stand", flush=True)

    server = {
        "requests_by_status": {
            r["metric"].get("status", "?"): round(float(r["value"][1]))
            for r in prom.get("requests_by_status", {}).get("data", {}).get("result", [])
        },
        "p50_s": scalar(prom.get("server_p50_s", {})),
        "p95_s": scalar(prom.get("server_p95_s", {})),
        "queue_depth_max": scalar(prom.get("queue_depth_max", {})),
    }

    # ---------------------------------------------------------------- docker stats samples
    resources: dict = {}
    # Running replicas of each service at each sample: the autoscaler changes them during the load.
    replicas: dict = {}
    stats_file = os.path.join(out, "docker-stats.csv")
    if os.path.exists(stats_file):
        with open(stats_file, encoding="utf-8") as f:
            for row in csv.reader(f):
                if len(row) != 4 or row[0] == "time":
                    continue
                when, name, cpu, mem = row
                service = re.sub(r"^skillforge-perf-|-run-[0-9a-f]+$|-\d+$", "", name)
                replicas.setdefault(service, {}).setdefault(when, set()).add(name)
                entry = resources.setdefault(service, {"cpu": [], "mem": []})
                try:
                    entry["cpu"].append(float(cpu.rstrip("%")))
                except ValueError:
                    pass
                entry["mem"].append(mem_mib(mem.split("/")[0]))
    resources = {
        service: {
            "cpu_mean_pct": round(sum(v["cpu"]) / len(v["cpu"]), 1) if v["cpu"] else None,
            "cpu_max_pct": round(max(v["cpu"]), 1) if v["cpu"] else None,
            "mem_max_mib": round(max(v["mem"]), 1) if v["mem"] else None,
            "samples": len(v["cpu"]),
            "replicas_max": max((len(n) for n in replicas.get(service, {}).values()), default=None),
        }
        for service, v in sorted(resources.items())
    }

    # ---------------------------------------------------------------- the autoscaler's decisions (OPS-20)
    # run.sh saves this mode's part of its JSON decision log. Replicas start at 1 of each per mode.
    autoscaler = None
    log_file = os.path.join(out, "autoscaler.log")
    if os.path.exists(log_file):
        autoscaler = {"replicas_max": {"worker": 1, "compile-worker": 1}, "scale_ups": 0,
                      "scale_downs": 0, "problems": []}
        with open(log_file, encoding="utf-8") as f:
            for line in f:
                try:
                    entry = json.loads(line)
                except ValueError:
                    continue
                kind = entry.get("event")
                if kind == "scaled":
                    service = entry.get("service")
                    if service in autoscaler["replicas_max"]:
                        autoscaler["replicas_max"][service] = max(
                            autoscaler["replicas_max"][service], int(entry.get("replicas_to", 0)))
                    autoscaler["scale_ups" if entry.get("direction") == "up" else "scale_downs"] += 1
                elif kind in ("scale_error", "error") or (kind == "config_check" and not entry.get("match")):
                    autoscaler["problems"].append(f"{kind} {entry.get('service', '')}".strip())

    # ---------------------------------------------------------------- verdict
    http, sse = run["http"], run["sse"]
    flow_failures = sum(v["failures"] for v in run["flows"].values())
    e2e = run["flows"].get("Generation / End-to-End", {})
    completed = e2e.get("count", 0) - e2e.get("failures", 0)
    error_rate = run["http_error_rate"]
    stopped = run.get("load_stopped_at")
    load_s = (stopped - run["started_at"]) if stopped else None
    want_users = TARGETS["users"] if acceptance else users
    want_s = TARGETS["run_time_s"] if acceptance else run_time_s
    is_sse = run["mode"] == "sse"
    sse_failures = sse["stream_failures"] + sse["completion_failures"]

    def ok_max(value, limit) -> bool:
        return value is not None and value <= limit

    # (target, required, measured, met): BE-19's targets first, then the checks kept from before.
    rows = [
        (f"Load{' (BE-19)' if acceptance else ''}", f"{want_users} users, >= {want_s} s",
         f"{run['users']} users, {'n/a' if load_s is None else f'{load_s:.0f} s'}",
         run["users"] == want_users and load_s is not None and load_s >= want_s - 1),
        ("API p95 (client, all HTTP requests)", f"<= {fmt_ms(TARGETS['api_p95_ms'])}",
         fmt_ms(http["p95_ms"]), ok_max(http["p95_ms"], TARGETS["api_p95_ms"])),
        ("End-to-end generation p95", f"<= {fmt_ms(TARGETS['e2e_p95_ms'])}",
         f"{fmt_ms(e2e.get('p95_ms'))} ({completed} completed)",
         completed > 0 and ok_max(e2e.get("p95_ms"), TARGETS["e2e_p95_ms"])),
        ("HTTP error rate", f"< {TARGETS['error_rate_below']:.0%}",
         "n/a" if error_rate is None else f"{error_rate:.2%} ({http['failures']} of {http['count']})",
         error_rate is not None and error_rate < TARGETS["error_rate_below"]),
        *([("SSE failures (streams + completions)", f"{TARGETS['sse_failures']}",
            f"{sse_failures} ({sse['streams']} streams, {sse['completions']} completions)",
            sse["completions"] > 0 and sse_failures == TARGETS["sse_failures"]),
           ("SSE reconnects verified (Last-Event-ID)", "every completion",
            f"{sse['reconnects_verified']} of {sse['completions']}",
            sse["completions"] > 0 and sse["reconnects_verified"] == sse["completions"])]
          if is_sse else []),
        ("Failed jobs (design runs, compilations, jobs)", f"{TARGETS['failed_jobs']}",
         str(failed_jobs), failed_jobs == TARGETS["failed_jobs"]),
        ("Queues drained within 2 min after the load", "yes", "yes" if drained else "no",
         drained == 1),
        ("Failed generations (flows)", "0", str(flow_failures), flow_failures == 0),
        ("Locust exceptions", "0", str(run["exceptions"]), run["exceptions"] == 0),
        ("Locust exit code", "0", str(locust_exit), locust_exit == 0),
        *([("Autoscaler (OPS-20) worked: no scale errors, configuration matched", "yes",
            "yes" if not autoscaler["problems"] else ", ".join(sorted(set(autoscaler["problems"]))),
            not autoscaler["problems"])] if autoscaler else []),
    ]
    checks = {name: met for name, _, _, met in rows}
    passed = all(checks.values())
    timing = breakdown(out, run.get("generations", []))
    summary = {"passed": passed, "acceptance": bool(acceptance), "targets": TARGETS,
               "autoscaler": autoscaler, "breakdown": timing,
               "checks": checks, "locust_exit": locust_exit, "failed_jobs": failed_jobs,
               "drained": bool(drained), "load_s": load_s, "run": run, "server": server,
               "resources": resources}
    summary["run"] = {k: v for k, v in run.items() if k != "generations"}
    with open(os.path.join(out, "summary.json"), "w", encoding="utf-8") as f:
        json.dump(summary, f, indent=2)

    lines = [
        f"## {run['mode']}: {'PASSED' if passed else 'FAILED'}",
        "",
        f"Mode {run['mode']}, {run['users']} users, spawn rate {run['spawn_rate']}/s, "
        f"{run['duration_s']:.0f} s from first spawn to the last user's stop. Fake AI only.",
        *([] if acceptance else ["", "**Not a BE-19 acceptance run**: only the `full` profile, "
                                     "unchanged, at sources.env's commit and on a GitHub runner "
                                     "(perf.yml), is. The targets are checked against the load this "
                                     "run asked for."]),
        "",
        "| Target | Required | Measured | Met |",
        "|---|---|---|:---:|",
        *[f"| {name} | {want} | {got} | {'yes' if met else '**NO**'} |" for name, want, got, met in rows],
        "",
        "| Measure | Value |",
        "|---|---:|",
        f"| HTTP requests | {http['count']} |",
        f"| HTTP failures (error rate) | {http['failures']} ({(run['http_error_rate'] or 0) * 100:.2f}%) |",
        f"| HTTP throughput | {http['rps']:.2f} req/s |",
        f"| HTTP p50 / p95 / p99 (client) | {fmt_ms(http['p50_ms'])} / {fmt_ms(http['p95_ms'])} / {fmt_ms(http['p99_ms'])} |",
        f"| Generations completed (failed) | {e2e.get('count', 0) - e2e.get('failures', 0)} ({e2e.get('failures', 0)}) |",
        f"| End-to-end p50 / p95 | {fmt_ms(e2e.get('p50_ms'))} / {fmt_ms(e2e.get('p95_ms'))} |",
        f"| SSE streams (failed) | {sse['streams']} ({sse['stream_failures']}) |",
        f"| SSE completions (failed), reconnects verified | {sse['completions']} ({sse['completion_failures']}), {sse['reconnects_verified']} |",
        f"| Exceptions | {run['exceptions']} |",
        f"| Server p50 / p95 (Prometheus, until headers) | {fmt_s(server['p50_s'])} / {fmt_s(server['p95_s'])} |",
        f"| Server requests by status (Prometheus) | {server['requests_by_status'] or 'n/a'} |",
        f"| Max RQ queue depth | {server['queue_depth_max'] if server['queue_depth_max'] is not None else 'n/a'} |",
        *([f"| Max workers reached (autoscaler; worker / compile-worker, from 1 each) | "
           f"{autoscaler['replicas_max']['worker']} / {autoscaler['replicas_max']['compile-worker']} "
           f"({autoscaler['scale_ups']} scale-ups, {autoscaler['scale_downs']} scale-downs) |"]
          if autoscaler else []),
        "",
        *breakdown_lines(timing),
        "",
        "| Flow | count | failed | p50 | p95 |",
        "|---|---:|---:|---:|---:|",
        *[f"| {name} | {v['count']} | {v['failures']} | {fmt_ms(v['p50_ms'])} | {fmt_ms(v['p95_ms'])} |"
          for name, v in run["flows"].items()],
        "",
        "| Request | count | failed | p50 | p95 | max | mean size |",
        "|---|---:|---:|---:|---:|---:|---:|",
        *[f"| {name} | {v['count']} | {v['failures']} | {fmt_ms(v['p50_ms'])} | {fmt_ms(v['p95_ms'])} | {fmt_ms(v['max_ms'])} | "
          f"{fmt_kib(v.get('bytes_mean'))} |"
          for name, v in run["by_name"].items()],
        "",
        "| Container (per replica) | Max replicas seen | CPU mean | CPU max | Memory max |",
        "|---|---:|---:|---:|---:|",
        *[f"| {name} | {v['replicas_max']} | {v['cpu_mean_pct']}% | {v['cpu_max_pct']}% | {v['mem_max_mib']} MiB |"
          for name, v in resources.items()],
    ]
    with open(os.path.join(out, "summary.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    print("\n".join(lines), flush=True)
    return 0 if passed else 1


if __name__ == "__main__":
    sys.exit(main())
