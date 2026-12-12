"""OPS-13's addition to BE-19's locustfile: loaded next to it (`-f locustfile.py,perf_listener.py`),
it defines no users and changes nothing in the test. It only listens.

Locust's own "Aggregated" row mixes HTTP requests with the locustfile's synthetic FLOW events
(end-to-end, design and compilation completions), which BE-19's doc says must not be counted as HTTP
requests. This listener keeps them apart and writes $PERF_RESULTS/run.json when Locust quits:
HTTP-only count, failures, RPS and percentiles; each FLOW's count, failures and percentiles; SSE
stream counts; Locust's exception count; and the run window (for the Prometheus queries).
"""

import json
import math
import os
import time
from collections import defaultdict

from locust import events

_started: float | None = None
_stopped: float | None = None
_http: list[float] = []
_http_failures = 0
_by_name: dict[tuple[str, str], dict] = defaultdict(lambda: {"times": [], "failures": 0})
_flows: dict[str, dict] = defaultdict(lambda: {"times": [], "failures": 0})


@events.test_start.add_listener
def _on_start(environment, **_kwargs):
    global _started
    _started = time.time()


@events.request.add_listener
def _on_request(request_type, name, response_time, exception=None, **_kwargs):
    global _http_failures
    if request_type == "FLOW":
        _flows[name]["times"].append(response_time)
        _flows[name]["failures"] += exception is not None
        return
    _http.append(response_time)
    _http_failures += exception is not None
    entry = _by_name[(request_type, name)]
    entry["times"].append(response_time)
    entry["failures"] += exception is not None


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
            f"{method} {name}": stats(v["times"], v["failures"])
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
    }
    with open(os.path.join(out, "run.json"), "w", encoding="utf-8") as f:
        json.dump(report, f, indent=2)
