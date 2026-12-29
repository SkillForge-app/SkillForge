"""The OPS-20 load test: a burst of design runs and compile runs, then quiet, while recording how long each job
waited and how many workers ran. Run by devops/autoscale/autoscale.sh (`prove`, `baseline`) as the one-shot
`autoscale-load` service; it needs no Docker socket and no model key.

The design-run load is made of two kinds of job on the real queue `skills`, run by the real RQ workers:
  - "sim": RQ jobs that call time.sleep(D). A design run spends nearly all its time waiting on model calls, so for
    the queue and the workers it is a job that holds one worker for D seconds. Fake LLM mode answers at once, so
    without these a fake design run would hold a worker for about a second and no queue would ever form.
  - "api": real design runs through the API (POST /api/v1/design-runs), in fake LLM mode: Backend's own enqueue
    and job code, to show the real path is measured too.
Compile runs are real: POST /api/v1/runs from the spec version of a completed fake design run, claimed from
PostgreSQL by the compile workers.

The scenario (all times from the start, seeded so every run is the same):
  t=0       SPIKE (4) sim jobs of SPIKE_DURATION (60) s at once, plus API_SPIKE (2) real design runs: 6 at once
  t=20      COMPILE_BURST compile runs at once
  t=90..    SUSTAINED sim jobs, one every SUSTAINED_EVERY s (+-3 s), each 45-75 s; one real design run every 4th
  then      quiet: it waits until every job ended and the worker count is back at its minimum (scale-down)

It writes, to OUT (a folder):
  jobs.csv         every job: queue, kind, enqueued/started (container clock), wait_s
  samples.csv      every 2 s: ready, running, oldest wait, replicas and desired replicas per service
  summary.json     p50/p95/max wait per queue, the target and whether it was met, scale-up and scale-down times

Login: Backend keeps projects to their owner (BE-04), so every API call carries a token. autoscale.sh signs in
the way devops/compose/integration-check.sh and devops/release/smoke.sh do (devops/demo/seed.py token in the
api container, a new account each run) and hands the token over on stdin, the first line: never in the
environment or on a command line.
"""
from __future__ import annotations

import csv
import json
import math
import os
import random
import sys
import threading
import time
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

API = os.environ.get("LOAD_API", "http://api:8000/api/v1")
METRICS = os.environ.get("LOAD_METRICS", "http://autoscaler:9108/metrics")
OUT = Path(os.environ.get("LOAD_OUT", "/out"))
TARGET = float(os.environ.get("AUTOSCALE_WAIT_TARGET", "30"))
SPIKE = int(os.environ.get("LOAD_SPIKE", "4"))
SPIKE_DURATION = float(os.environ.get("LOAD_SPIKE_DURATION", "60"))
API_SPIKE = int(os.environ.get("LOAD_API_SPIKE", "2"))
COMPILE_BURST = int(os.environ.get("LOAD_COMPILE_BURST", "20"))
SUSTAINED = int(os.environ.get("LOAD_SUSTAINED", "20"))
SUSTAINED_EVERY = float(os.environ.get("LOAD_SUSTAINED_EVERY", "12"))
SUSTAINED_START = 90.0
QUIET_TIMEOUT = float(os.environ.get("LOAD_QUIET_TIMEOUT", "600"))
SEED = int(os.environ.get("LOAD_SEED", "20"))
SCENARIO = os.environ.get("LOAD_SCENARIO", "full")  # full | spike (the baseline: t=0 only)
TOKEN = ""  # the access token, read from stdin in main (see the top)


def say(msg: str) -> None:
    print(f"loadgen: {msg}", flush=True)


def now_utc() -> datetime:
    return datetime.now(timezone.utc)


def http(method: str, path: str, body: dict | None = None) -> dict:
    data = json.dumps(body).encode() if body is not None else None
    headers = {"Content-Type": "application/json", "Authorization": f"Bearer {TOKEN}"}
    req = urllib.request.Request(API + path, data=data, method=method, headers=headers)
    with urllib.request.urlopen(req, timeout=20) as resp:
        return json.loads(resp.read() or b"{}")


def scrape() -> dict[tuple[str, str], float]:
    """The autoscaler's gauges we graph: {(metric, label value): value}."""
    want = ("skillforge_queue_depth", "skillforge_queue_running_jobs", "skillforge_queue_oldest_job_age_seconds",
            "skillforge_autoscaler_replicas", "skillforge_autoscaler_desired_replicas")
    out = {}
    with urllib.request.urlopen(METRICS, timeout=5) as resp:
        for line in resp.read().decode().splitlines():
            if line.startswith(want):
                name, _, rest = line.partition("{")
                label = rest.split('"')[1]
                out[(name, label)] = float(line.rsplit(" ", 1)[1])
    return out


def pct(values: list[float], p: float) -> float:
    """Nearest-rank percentile: the smallest value with at least p% of values at or below it."""
    if not values:
        return float("nan")
    s = sorted(values)
    return s[max(0, math.ceil(p / 100 * len(s)) - 1)]


class Load:
    def __init__(self) -> None:
        import psycopg
        from redis import Redis
        from rq import Queue

        self.redis = Redis.from_url(os.environ.get("REDIS_URL", "redis://redis:6379/0"))
        self.queue = Queue("skills", connection=self.redis)
        self.db = psycopg.connect(os.environ["AUTOSCALE_DATABASE_URL"], autocommit=True,
                                  options="-c default_transaction_read_only=on")
        self.rng = random.Random(SEED)
        self.sim_ids: list[str] = []
        self.api_runs: list[str] = []
        self.compile_runs: list[str] = []
        self.samples: list[dict] = []
        # Every skills job seen since the start, kept as last seen: Backend's design-run jobs keep their result
        # (and their hash) for RQ's default 500 s only, so they are recorded while the run goes on, not at the end.
        self.rq_rows: dict[str, dict] = {}
        self.rq_lock = threading.Lock()
        self.t0 = 0.0
        self.start_utc = now_utc()
        self.stop_sampling = threading.Event()
        self.run_tag = self.start_utc.strftime("%H%M%S")

    # ---------------------------------------------------------------- what we submit
    def sim(self, seconds: float, n: int) -> None:
        job_id = f"ops20-load-{self.run_tag}-{n:03d}"
        self.queue.enqueue("time.sleep", round(seconds, 1), job_id=job_id, result_ttl=7200, failure_ttl=7200,
                           job_timeout=900, description=f"ops20 simulated design run ({seconds:.0f} s)")
        self.sim_ids.append(job_id)

    def api_design(self, project: str) -> None:
        run = http("POST", "/design-runs", {"project_id": project, "targets": ["claude"],
                                            "request": "A skill that writes release notes from merged pull requests"})
        self.api_runs.append(run["id"])

    def compile_burst(self, project: str, spec: str, n: int) -> None:
        for _ in range(n):
            run = http("POST", "/runs", {"project_id": project, "spec_version_id": spec,
                                         "target_platform": "claude_code"})
            self.compile_runs.append(run["id"])

    # ---------------------------------------------------------------- what we record
    def sampler(self) -> None:
        while not self.stop_sampling.is_set():
            t = time.monotonic() - self.t0
            try:
                m = scrape()
                row = {"t": round(t, 1)}
                for q, s, short in (("skills", "worker", "w"), ("compile", "compile-worker", "c")):
                    row[f"{short}_ready"] = m.get(("skillforge_queue_depth", q))
                    row[f"{short}_running"] = m.get(("skillforge_queue_running_jobs", q))
                    row[f"{short}_oldest_s"] = m.get(("skillforge_queue_oldest_job_age_seconds", q))
                    row[f"{short}_replicas"] = m.get(("skillforge_autoscaler_replicas", s))
                    row[f"{short}_desired"] = m.get(("skillforge_autoscaler_desired_replicas", s))
                self.samples.append(row)
                self.rq_jobs()
            except Exception as exc:  # a missed sample is a gap in the graph, not a failed test
                say(f"sample at t={t:.0f}s failed: {exc}")
            self.stop_sampling.wait(2)

    def rq_jobs(self) -> list[dict]:
        """Every skills job enqueued since the start: ours (sim) and the API's design runs (Backend's job ids).
        Called every 2 s by the sampler; a job whose hash has expired keeps its last recorded row."""
        with self.rq_lock:
            return self._rq_jobs()

    def _rq_jobs(self) -> list[dict]:
        ids = set(self.sim_ids)
        for key in ("rq:finished:skills", "rq:failed:skills", "rq:wip:skills"):
            ids |= {m.decode().split(":", 1)[0] for m in self.redis.zrange(key, 0, -1)}
        ids |= {m.decode() for m in self.redis.lrange("rq:queue:skills", 0, -1)}
        for job_id in ids:
            enq, started, ended, status, desc = self.redis.hmget(
                f"rq:job:{job_id}", "enqueued_at", "started_at", "ended_at", "status", "description")
            enq_t = parse(enq)
            if enq_t is None or enq_t < self.start_utc:
                continue
            started_t = parse(started)
            self.rq_rows[job_id] = {
                "queue": "skills",
                "kind": "sim" if job_id in self.sim_ids else "api",
                "id": job_id,
                "status": (status or b"").decode(),
                "enqueued": enq_t.isoformat(),
                "started": started_t.isoformat() if started_t else "",
                "wait_s": round((started_t - enq_t).total_seconds(), 2) if started_t else "",
                "ran_s": round((parse(ended) - started_t).total_seconds(), 1) if started_t and parse(ended) else "",
            }
        return list(self.rq_rows.values())

    def compile_jobs(self) -> list[dict]:
        if not self.compile_runs:
            return []
        with self.db.cursor() as cur:
            cur.execute(
                """SELECT id::text, status, attempts, created_at, started_at, completed_at FROM jobs
                   WHERE job_type = 'compiler_run' AND compilation_id::text = ANY(%s)""", (self.compile_runs,))
            rows = cur.fetchall()
        return [{
            "queue": "compile", "kind": "api", "id": jid, "status": st,
            "enqueued": created.isoformat(),
            "started": started.isoformat() if started else "",
            "wait_s": round((started - created).total_seconds(), 2) if started and attempts == 1 else "",
            "ran_s": round((done - started).total_seconds(), 1) if started and done else "",
        } for jid, st, attempts, created, started, done in rows]

    def all_done(self) -> bool:
        if any(r["status"] not in ("finished", "failed") for r in self.rq_jobs()):
            return False
        return all(r["status"] in ("completed", "failed") for r in self.compile_jobs())

    # ---------------------------------------------------------------- the scenario
    def run(self) -> int:
        OUT.mkdir(parents=True, exist_ok=True)
        self.wait_for_api()
        project = http("POST", "/projects", {"name": f"ops20 load {self.run_tag}",
                                             "description": "devops/autoscale/loadgen.py"})["id"]
        spec = self.spec_version(project) if COMPILE_BURST and SCENARIO == "full" else None
        self.wait_for_quiet("before the load")
        self.start_utc = now_utc()

        self.t0 = time.monotonic()
        sampler = threading.Thread(target=self.sampler, daemon=True)
        sampler.start()
        n = 0
        say(f"t=0: {SPIKE} simulated design runs of {SPIKE_DURATION:.0f} s, {API_SPIKE} real (fake-mode) design runs")
        for _ in range(SPIKE):
            n += 1
            self.sim(SPIKE_DURATION, n)
        for _ in range(API_SPIKE):
            self.api_design(project)
        if SCENARIO == "full":
            self.at(20)
            say(f"t=20: {COMPILE_BURST} compile runs")
            self.compile_burst(project, spec, COMPILE_BURST)
            for i in range(SUSTAINED):
                self.at(SUSTAINED_START + i * SUSTAINED_EVERY + self.rng.uniform(-3, 3))
                n += 1
                self.sim(self.rng.uniform(45, 75), n)
                if i % 4 == 3:
                    self.api_design(project)
            say(f"t={self.elapsed():.0f}: sustained load submitted ({SUSTAINED} simulated, "
                f"{SUSTAINED // 4} real design runs)")
        while not self.all_done():
            time.sleep(5)
        jobs_done_at = self.elapsed()
        say(f"t={jobs_done_at:.0f}: every job ended; waiting for the workers to scale back down")
        back_at = None
        deadline = time.monotonic() + QUIET_TIMEOUT
        while time.monotonic() < deadline:
            m = scrape()
            if (m.get(("skillforge_autoscaler_replicas", "worker")) == float(os.environ.get("AUTOSCALE_WORKER_MIN", 1))
                    and m.get(("skillforge_autoscaler_replicas", "compile-worker"))
                    == float(os.environ.get("AUTOSCALE_COMPILE_MIN", 1))):
                back_at = self.elapsed()
                break
            time.sleep(2)
        time.sleep(6)  # a few more samples at the floor for the graph
        self.stop_sampling.set()
        sampler.join(5)
        return self.report(jobs_done_at, back_at)

    def report(self, jobs_done_at: float, back_at: float | None) -> int:
        jobs = sorted(self.rq_jobs() + self.compile_jobs(), key=lambda r: r["enqueued"])
        write_csv(OUT / "jobs.csv", jobs)
        write_csv(OUT / "samples.csv", self.samples)
        summary = {"scenario": SCENARIO, "target_p95_wait_s": TARGET, "start_utc": self.start_utc.isoformat(),
                   "jobs_done_at_s": round(jobs_done_at, 1),
                   "back_to_min_at_s": round(back_at, 1) if back_at is not None else None, "queues": {}}
        ok = True
        for queue in ("skills", "compile"):
            waits = [r["wait_s"] for r in jobs if r["queue"] == queue and r["wait_s"] != ""]
            if not waits:
                continue
            failed = sum(1 for r in jobs if r["queue"] == queue and r["status"] == "failed")
            p95 = pct(waits, 95)
            met = p95 < TARGET
            ok &= met
            peak = max((s.get("w_replicas" if queue == "skills" else "c_replicas") or 0) for s in self.samples)
            summary["queues"][queue] = {
                "jobs": len(waits), "failed": failed, "p50_wait_s": pct(waits, 50), "p95_wait_s": p95,
                "max_wait_s": max(waits), "over_target": sum(1 for w in waits if w >= TARGET),
                "target_met": met, "peak_replicas": peak,
            }
        summary["target_met"] = ok
        first_up = next((s["t"] for s in self.samples if (s.get("w_replicas") or 0) > 1), None)
        summary["worker_first_above_min_at_s"] = first_up
        summary["prometheus"] = self.prometheus()
        (OUT / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")
        say(json.dumps(summary, indent=2))
        try:
            sys.path.insert(0, str(Path(__file__).parent))
            import graphs

            say(f"graph: {graphs.render(OUT)}")
        except Exception as exc:  # the numbers are the evidence; a broken graph must not hide them
            say(f"graph failed: {exc}")
        return 0 if ok or SCENARIO != "full" else 1

    def prometheus(self) -> dict | None:
        """The same run as Prometheus saw it (the autoscaler's exported histogram), and whether OpsQueueWaitHigh
        went pending or firing. None when Prometheus isn't running (LOAD_PROMETHEUS empty or unreachable)."""
        base = os.environ.get("LOAD_PROMETHEUS", "")
        if not base:
            return None
        time.sleep(12)  # two scrapes after the last job, so the histogram holds every wait
        span = f"{math.ceil(self.elapsed()) + 30}s"

        def query(q: str) -> dict:
            url = f"{base}/api/v1/query?" + urllib.parse.urlencode({"query": q})
            with urllib.request.urlopen(url, timeout=10) as resp:
                result = json.loads(resp.read())["data"]["result"]
            # NaN (a queue with no jobs: 0/0) is left out: summary.json stays valid JSON.
            return {r["metric"].get("queue", r["metric"].get("alertstate", "")): float(r["value"][1])
                    for r in result if math.isfinite(float(r["value"][1]))}

        try:
            return {
                "window": span,
                "p95_wait_s_histogram": query(
                    f"histogram_quantile(0.95, sum by (le, queue) "
                    f"(increase(skillforge_queue_wait_seconds_bucket[{span}])))"),
                "share_over_target": query(
                    f'1 - sum by (queue) (increase(skillforge_queue_wait_seconds_bucket{{le="30.0"}}[{span}])) '
                    f"/ sum by (queue) (increase(skillforge_queue_wait_seconds_count[{span}]))"),
                "jobs_counted": query(f"sum by (queue) (increase(skillforge_queue_wait_seconds_count[{span}]))"),
                "OpsQueueWaitHigh_states_seen": query(
                    f'max by (alertstate) (max_over_time(ALERTS{{alertname="OpsQueueWaitHigh"}}[{span}]))'),
            }
        except Exception as exc:
            say(f"prometheus: {exc}")
            return None

    # ---------------------------------------------------------------- helpers
    def elapsed(self) -> float:
        return time.monotonic() - self.t0

    def at(self, t: float) -> None:
        delay = t - self.elapsed()
        if delay > 0:
            time.sleep(delay)

    def wait_for_api(self) -> None:
        for _ in range(60):
            try:
                urllib.request.urlopen(API.rsplit("/api/", 1)[0] + "/health", timeout=4)
                return
            except Exception:
                time.sleep(2)
        raise SystemExit("loadgen: the API never answered /health")

    def spec_version(self, project: str) -> str:
        """A spec version to compile: from one fake design run, before the clock starts."""
        run = http("POST", "/design-runs", {"project_id": project, "targets": ["claude"],
                                            "request": "A skill that writes press releases for product launches"})
        for _ in range(90):
            got = http("GET", f"/design-runs/{run['id']}")
            if got.get("status") == "completed" and got.get("spec_version_id"):
                return got["spec_version_id"]
            if got.get("status") == "failed":
                raise SystemExit(f"loadgen: the warm-up design run failed: {got}")
            time.sleep(2)
        raise SystemExit("loadgen: the warm-up design run did not complete in 180 s")

    def wait_for_quiet(self, when: str) -> None:
        """Start from the floor: empty queues and the minimum worker counts, so every run starts the same."""
        for _ in range(int(QUIET_TIMEOUT / 2)):
            m = scrape()
            if (m.get(("skillforge_queue_depth", "skills")) == 0 and m.get(("skillforge_queue_running_jobs", "skills")) == 0
                    and m.get(("skillforge_autoscaler_replicas", "worker")) == float(os.environ.get("AUTOSCALE_WORKER_MIN", 1))):
                return
            time.sleep(2)
        raise SystemExit(f"loadgen: the queue or the workers never came back to the floor {when}")


def parse(value) -> datetime | None:
    if not value:
        return None
    if isinstance(value, bytes):
        value = value.decode()
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None


def write_csv(path: Path, rows: list[dict]) -> None:
    if not rows:
        path.write_text("")
        return
    with path.open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)


def read_token() -> str:
    """The access token, the first line on stdin (autoscale.sh pipes it in)."""
    token = "" if sys.stdin is None or sys.stdin.isatty() else sys.stdin.readline().strip()
    if not token:
        raise SystemExit("loadgen: no access token on stdin: run it through devops/autoscale/autoscale.sh "
                         "prove|baseline, which signs in first")
    return token


if __name__ == "__main__":
    TOKEN = read_token()
    sys.exit(Load().run())
