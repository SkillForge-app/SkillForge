"""OPS-13's addition to BE-19's locustfile: loaded next to it (`-f locustfile.py,perf_listener.py`),
it defines no users and changes nothing in the test. It only listens.

Locust's own "Aggregated" row mixes HTTP requests with the locustfile's synthetic FLOW events
(end-to-end, design and compilation completions), which BE-19's doc says must not be counted as HTTP
requests. This listener keeps them apart and writes $PERF_RESULTS/run.json when Locust quits:
HTTP-only count, failures, RPS and percentiles; each FLOW's count, failures and percentiles; SSE
stream counts; Locust's exception count; and the run window (for the Prometheus queries).

It also keeps one timeline per generation (`generations` in run.json), so summarize.py can split the
end-to-end time into phases: when each request of the task started and ended (wall clock, the same
clock as the database's and Redis's on one Docker host), the design run and compilation it created,
and when the client saw each completion. The locustfile fires its events from the user's own
greenlet, so the current greenlet says which generation an event belongs to.
"""

import json
import math
import os
import time
from collections import defaultdict

import gevent
from locust import events

_started: float | None = None
_stopped: float | None = None
_http: list[float] = []
_http_failures = 0
_by_name: dict[tuple[str, str], dict] = defaultdict(lambda: {"times": [], "failures": 0})
_flows: dict[str, dict] = defaultdict(lambda: {"times": [], "failures": 0})
_bytes: dict[tuple[str, str], list[int]] = defaultdict(list)
# The generation each user's greenlet is in, and every finished one.
_current: dict = {}
_generations: list[dict] = []
# Requests whose start and end the timeline keeps, by the locustfile's request name.
_TIMED = {
    "Project / Create": "project_create",
    "Design / Create": "design_create",
    "Design / Answers": "design_answers",
    "Compilation / Create": "compilation_create",
    "Compilation / Download": "download",
}
# Requests the timeline counts per generation (how often a client asked before it saw completion).
_COUNTED = {"Design / Status": "design_polls", "Design / SSE Stream": "sse_streams",
            "Compilation / Status": "compilation_polls"}


def _response_id(response) -> str | None:
    try:
        data = response.json()
    except Exception:  # noqa: BLE001 - a failed request has no body worth reading
        return None
    return data.get("id") if isinstance(data, dict) else None


def _timeline(request_type, name, response_time, exception, kwargs) -> None:
    now = time.time()
    key = gevent.getcurrent()
    if request_type == "FLOW":
        gen = _current.get(key)
        if gen is None:
            return
        if name == "Design / Completion":
            gen["design_seen_at"] = now if exception is None else None
        elif name == "Compilation / Completion":
            gen["compilation_seen_at"] = now if exception is None else None
        elif name == "Generation / End-to-End":
            gen["e2e_ms"] = response_time
            gen["e2e_ended_at"] = now
            gen["e2e_started_at"] = now - response_time / 1000
            gen["ok"] = exception is None
            _generations.append(_current.pop(key))
        return
    if name == "Project / Create":
        # The task's first request: a new generation (the previous one, if any, has ended).
        _current[key] = {"design_polls": 0, "sse_streams": 0, "compilation_polls": 0}
    gen = _current.get(key)
    if gen is None:
        return
    if name in _COUNTED:
        gen[_COUNTED[name]] += 1
    if name in _TIMED:
        started = kwargs.get("start_time") or (now - response_time / 1000)
        gen[_TIMED[name]] = [started, started + response_time / 1000]
        if exception is None and name in ("Design / Create", "Compilation / Create"):
            response = kwargs.get("response")
            ident = _response_id(response) if response is not None else None
            gen["design_run_id" if name == "Design / Create" else "compilation_id"] = ident


@events.test_start.add_listener
def _on_start(environment, **_kwargs):
    global _started
    _started = time.time()


@events.request.add_listener
def _on_request(request_type, name, response_time, exception=None, **kwargs):
    global _http_failures
    try:
        _timeline(request_type, name, response_time, exception, kwargs)
    except Exception:  # noqa: BLE001 - the breakdown must never break the load test
        pass
    if request_type == "FLOW":
        _flows[name]["times"].append(response_time)
        _flows[name]["failures"] += exception is not None
        return
    _http.append(response_time)
    _http_failures += exception is not None
    entry = _by_name[(request_type, name)]
    entry["times"].append(response_time)
    entry["failures"] += exception is not None
    length = kwargs.get("response_length")
    if isinstance(length, int) and length > 0:
        _bytes[(request_type, name)].append(length)


@events.test_stop.add_listener
def _on_stop(environment, **_kwargs):
    global _stopped
    _stopped = time.time()


def percentile(values: list[float], p: float) -> float | None:
    """Nearest-rank percentile, in ms."""
    if not values:
        return None
    ordered = sorted(values)
    return ordered[max(0, math.ceil(p / 100 * len(ordered)) - 1)]


def stats(times: list[float], failures: int) -> dict:
    return {
        "count": len(times),
        "failures": failures,
        "mean_ms": sum(times) / len(times) if times else None,
        "p50_ms": percentile(times, 50),
        "p90_ms": percentile(times, 90),
        "p95_ms": percentile(times, 95),
        "p99_ms": percentile(times, 99),
        "max_ms": max(times) if times else None,
    }


@events.quitting.add_listener
def _on_quit(environment, **_kwargs):
    out = os.environ.get("PERF_RESULTS")
    if not out:
        return
    end = time.time()
    start = _started or end
    duration = max(end - start, 1e-9)
    runner = environment.runner
    exceptions = sum(int(e.get("count", 1)) for e in getattr(runner, "exceptions", {}).values())
    sse = _by_name.get(("GET", "Design / SSE Stream"), {"times": [], "failures": 0})
    sse_done = _flows.get("Design / SSE Completion", {"times": [], "failures": 0})
    report = {
        "started_at": start,
        "load_stopped_at": _stopped,
        "ended_at": end,
        "duration_s": duration,
        "mode": os.environ.get("SKILLFORGE_LOAD_MODE", "polling"),
        "users": environment.parsed_options.num_users if environment.parsed_options else None,
        "spawn_rate": environment.parsed_options.spawn_rate if environment.parsed_options else None,
        "http": {**stats(_http, _http_failures), "rps": len(_http) / duration},
        "http_error_rate": (_http_failures / len(_http)) if _http else None,
        "by_name": {
            f"{method} {name}": {
                **stats(v["times"], v["failures"]),
                "bytes_mean": (sum(_bytes[(method, name)]) / len(_bytes[(method, name)])
                               if _bytes[(method, name)] else None),
            }
            for (method, name), v in sorted(_by_name.items(), key=lambda kv: kv[0][1])
        },
        "flows": {name: stats(v["times"], v["failures"]) for name, v in sorted(_flows.items())},
        "sse": {
            "streams": len(sse["times"]),
            "stream_failures": sse["failures"],
            "completions": len(sse_done["times"]),
            "completion_failures": sse_done["failures"],
            # Every successful SSE completion disconnected after its first event and resumed with
            # Last-Event-ID (the locustfile fails the flow otherwise).
            "reconnects_verified": len(sse_done["times"]) - sse_done["failures"],
        },
        "exceptions": exceptions,
        # One timeline per finished generation (wall-clock seconds; see the module docstring).
        "generations": _generations,
    }
    with open(os.path.join(out, "run.json"), "w", encoding="utf-8") as f:
        json.dump(report, f, indent=2)
