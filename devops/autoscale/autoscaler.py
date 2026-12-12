"""The worker autoscaler (OPS-20). Runs as the `autoscaler` service of devops/autoscale/compose.autoscale.yaml.

Every AUTOSCALE_INTERVAL seconds it reads two queues and resizes the worker behind each one:

    queue "skills"   RQ in Redis (design runs, benchmark runs)     -> compose service `worker`
    queue "compile"  rows of the `jobs` table in PostgreSQL         -> compose service `compile-worker`

with `docker compose up --no-deps --no-recreate --scale <service>=<n> <service>`, between a minimum and a maximum,
and exports what it saw and decided to Prometheus on :AUTOSCALE_METRICS_PORT (/metrics).

The policy (decide(), pure, tested in tests/test_policy.py):
  - demand = jobs running + jobs ready to run. Each worker runs one job at a time (an RQ worker forks one work
    horse; the compile worker runs one subprocess), so `demand` workers serve every ready job at once.
  - Up, fast: when a ready job has waited at least AUTOSCALE_UP_AFTER seconds and demand > replicas, go straight
    to min(demand, max): no one-at-a-time steps, a burst needs its workers now. Not again within
    AUTOSCALE_UP_COOLDOWN seconds, so workers that are still starting are not added twice.
  - Down, slow (the hysteresis): only to the HIGHEST demand seen in the last AUTOSCALE_DOWN_WINDOW seconds, only
    when the window is full, at most AUTOSCALE_DOWN_STEP replicas at a time, and not within AUTOSCALE_DOWN_COOLDOWN
    seconds of the last change. A dip between two jobs never removes a worker.
  - Never a busy worker: compose removes the highest-numbered replicas first, so those must be idle (RQ: the
    worker's state in Redis; compile: no compilation_executor process in the container). If one is busy, it
    removes only the idle ones above it, or waits.

Safety:
  - It only RESIZES a service that is already running (>= 1 container), never starts the stack.
  - It scales only when every existing replica's com.docker.compose.config-hash equals
    `docker compose config --hash` computed here: a new replica is then the same as the running ones (same image,
    environment, limits). A mismatch (for example the stack was started with other variables) stops scaling for
    that service and sets skillforge_autoscaler_config_match 0.
  - Services are an allow-list (worker, compile-worker); every argument it passes to docker is a fixed string or an
    integer it computed. No shell. It reads only numbers and timestamps from Redis and PostgreSQL (read-only
    transactions).

It has the Docker socket, which is root on the host: devops/autoscale/README.md, "Trust boundary".
"""
from __future__ import annotations

import dataclasses
import json
import logging
import math
import os
import subprocess
import sys
import time
from collections import deque
from datetime import datetime, timezone
from pathlib import Path

log = logging.getLogger("autoscaler")

# The queue -> service pairs this autoscaler may touch. Nothing else is ever passed to docker.
SERVICES = {"skills": "worker", "compile": "compile-worker"}

# Queue wait buckets (seconds). 30 is the target (README.md, "Target"), so "more than 5% of jobs over 30 s" is
# read exactly from the le="30.0" bucket, with no interpolation (devops/monitoring/rules/autoscale.yaml).
WAIT_BUCKETS = (1, 2.5, 5, 10, 15, 20, 30, 45, 60, 90, 120, 180, 300, 600, 900)


# ---------------------------------------------------------------- configuration
def _env_int(name: str, default: int) -> int:
    return int(os.environ.get(name, default))


def _env_float(name: str, default: float) -> float:
    return float(os.environ.get(name, default))


@dataclasses.dataclass(frozen=True)
class Limits:
    min: int
    max: int


@dataclasses.dataclass(frozen=True)
class Policy:
    up_after: float = 2.0  # a ready job must have waited this long before we add workers
    up_cooldown: float = 10.0
    down_window: float = 120.0  # scale down only to the peak demand of this window
    down_cooldown: float = 60.0
    down_step: int = 2


@dataclasses.dataclass(frozen=True)
class Config:
    enabled: bool
    interval: float
    project: str
    project_dir: str
    compose_files: tuple[str, ...]
    profiles: tuple[str, ...]
    limits: dict[str, Limits]
    policy: Policy
    wait_target: float
    metrics_port: int
    redis_url: str
    database_url: str
    queue_name: str

    @staticmethod
    def from_env() -> "Config":
        limits = {
            "worker": Limits(_env_int("AUTOSCALE_WORKER_MIN", 1), _env_int("AUTOSCALE_WORKER_MAX", 6)),
            "compile-worker": Limits(_env_int("AUTOSCALE_COMPILE_MIN", 1), _env_int("AUTOSCALE_COMPILE_MAX", 5)),
        }
        for service, lim in limits.items():
            if not 1 <= lim.min <= lim.max <= 20:
                raise SystemExit(f"autoscaler: {service}: need 1 <= min ({lim.min}) <= max ({lim.max}) <= 20")
        policy = Policy(
            up_after=_env_float("AUTOSCALE_UP_AFTER", 2),
            up_cooldown=_env_float("AUTOSCALE_UP_COOLDOWN", 10),
            down_window=_env_float("AUTOSCALE_DOWN_WINDOW", 120),
            down_cooldown=_env_float("AUTOSCALE_DOWN_COOLDOWN", 60),
            down_step=max(1, _env_int("AUTOSCALE_DOWN_STEP", 2)),
        )
        return Config(
            enabled=os.environ.get("AUTOSCALE_ENABLED", "true").lower() in ("1", "true", "yes"),
            interval=_env_float("AUTOSCALE_INTERVAL", 5),
            project=os.environ.get("AUTOSCALE_PROJECT") or own_project(),
            project_dir=os.environ.get("AUTOSCALE_PROJECT_DIR", "/project"),
            compose_files=tuple(f for f in os.environ.get("AUTOSCALE_COMPOSE_FILES", "compose.yaml").split(":") if f),
            profiles=("worker",),
            limits=limits,
            policy=policy,
            wait_target=_env_float("AUTOSCALE_WAIT_TARGET", 30),
            metrics_port=_env_int("AUTOSCALE_METRICS_PORT", 9108),
            redis_url=os.environ.get("REDIS_URL", "redis://redis:6379/0"),
            database_url=os.environ.get("AUTOSCALE_DATABASE_URL", ""),
            queue_name=os.environ.get("AUTOSCALE_RQ_QUEUE", "skills"),
        )


def own_project() -> str:
    """The compose project this container belongs to (its own label), so the autoscaler scales the stack it was
    started with: `-p ops20` included. Falls back to compose.yaml's name."""
    try:
        out = subprocess.run(
            ["docker", "inspect", os.environ.get("HOSTNAME", ""), "--format",
             '{{index .Config.Labels "com.docker.compose.project"}}'],
            capture_output=True, text=True, timeout=15, check=True,
        ).stdout.strip()
        return out or "skillforge"
    except (subprocess.SubprocessError, OSError):
        return "skillforge"


# ---------------------------------------------------------------- the policy (pure)
@dataclasses.dataclass(frozen=True)
class Observation:
    ready: int  # jobs that could start now
    running: int  # jobs a worker is running
    oldest_wait: float  # seconds the oldest ready job has waited (0 when none)
    replicas: int  # containers of the service


@dataclasses.dataclass
class PolicyState:
    history: deque = dataclasses.field(default_factory=deque)  # (time, demand)
    started: float | None = None  # when observation began (the down window needs a full window)
    last_up: float = -math.inf
    last_change: float = -math.inf


@dataclasses.dataclass(frozen=True)
class Decision:
    action: str  # up | down | hold
    target: int
    reason: str
    demand: int


def decide(obs: Observation, lim: Limits, pol: Policy, state: PolicyState, now: float) -> Decision:
    """What the service's replica count should be. Updates state.history; the caller records changes."""
    demand = obs.ready + obs.running
    if state.started is None:
        state.started = now
    state.history.append((now, demand))
    while state.history and state.history[0][0] < now - pol.down_window:
        state.history.popleft()

    if obs.replicas < lim.min:
        return Decision("up", lim.min, "below_min", demand)
    if obs.replicas > lim.max:
        return Decision("down", lim.max, "above_max", demand)

    # Up: jobs are waiting and there are fewer workers than jobs.
    if obs.ready > 0 and obs.oldest_wait >= pol.up_after and demand > obs.replicas:
        if obs.replicas >= lim.max:
            return Decision("hold", obs.replicas, "at_max", demand)
        if now - state.last_up < pol.up_cooldown:
            return Decision("hold", obs.replicas, "up_cooldown", demand)
        return Decision("up", min(demand, lim.max), "demand", demand)

    # Down: the peak demand of a FULL window is below the replica count.
    if obs.replicas > lim.min:
        if now - state.started < pol.down_window:
            return Decision("hold", obs.replicas, "warming_up", demand)
        peak = max(d for _, d in state.history)
        want = max(lim.min, peak)
        if want < obs.replicas:
            if now - state.last_change < pol.down_cooldown:
                return Decision("hold", obs.replicas, "down_cooldown", demand)
            return Decision("down", max(want, obs.replicas - pol.down_step), "idle_window", demand)
    return Decision("hold", obs.replicas, "steady", demand)


def safe_down_target(target: int, containers: list["Container"], busy: set[str]) -> tuple[int, str]:
    """Compose removes the highest-numbered replicas first. Remove only idle ones from the top: stop at the first
    busy container. Returns the replica count that removes no busy worker, and why it differs from `target`."""
    ordered = sorted(containers, key=lambda c: c.number, reverse=True)
    keep = len(ordered)
    for c in ordered:
        if keep <= target:
            break
        if c.short_id in busy:
            return keep, "busy_victim"
        keep -= 1
    return keep, ""


# ---------------------------------------------------------------- docker (compose CLI)
@dataclasses.dataclass(frozen=True)
class Container:
    id: str
    number: int
    state: str
    config_hash: str

    @property
    def short_id(self) -> str:  # the container's hostname, which RQ records for each worker
        return self.id[:12]


class Docker:
    def __init__(self, cfg: Config):
        self.cfg = cfg

    def _run(self, args: list[str], timeout: float = 60, env: dict | None = None) -> str:
        proc = subprocess.run(
            args, capture_output=True, text=True, timeout=timeout, env=env, cwd=self.cfg.project_dir, check=False
        )
        if proc.returncode != 0:
            raise RuntimeError(f"{' '.join(args[:4])}... exited {proc.returncode}: {proc.stderr.strip()[-500:]}")
        return proc.stdout

    def containers(self, service: str) -> list[Container]:
        assert service in SERVICES.values()
        out = self._run([
            "docker", "ps", "--all", "--no-trunc",
            "--filter", f"label=com.docker.compose.project={self.cfg.project}",
            "--filter", f"label=com.docker.compose.service={service}",
            "--format",
            '{{.ID}}\t{{.State}}\t{{.Label "com.docker.compose.container-number"}}'
            '\t{{.Label "com.docker.compose.config-hash"}}',
        ])
        found = []
        for line in out.splitlines():
            cid, state, number, chash = (line.split("\t") + ["", "", "", ""])[:4]
            if cid and state != "removing":
                found.append(Container(cid, int(number or 0), state, chash))
        return found

    def running_executor(self, container: Container) -> bool:
        """True when a compile worker container runs a compilation (its executor subprocess)."""
        # `pid` is required: the daemon parses ps's output and refuses it without a PID column.
        out = self._run(["docker", "top", container.id, "-eo", "pid,args"], timeout=15)
        return "backend.app.compilation_executor" in out

    def compose_env(self) -> dict:
        """The environment compose interpolates compose.yaml with: ours, minus EMPTY values (compose.yaml uses
        ${VAR:-default}, where empty and unset are the same, and .env then fills the rest), plus the provider key
        from our compose secret. The key must be SET (empty is fine: fake mode), or compose refuses `worker`."""
        env = {k: v for k, v in os.environ.items() if v != ""}
        key_file = Path("/run/secrets/openrouter_api_key")
        env["OPENROUTER_API_KEY"] = key_file.read_text().strip() if key_file.exists() else ""
        env["DOCKER_CONFIG"] = "/tmp/docker"
        return env

    def compose(self, *args: str, timeout: float = 120) -> str:
        cmd = ["docker", "compose", "--project-name", self.cfg.project, "--project-directory", self.cfg.project_dir]
        for f in self.cfg.compose_files:
            cmd += ["--file", f]
        for p in self.cfg.profiles:
            cmd += ["--profile", p]
        return self._run(cmd + list(args), timeout=timeout, env=self.compose_env())

    def config_hash(self, service: str) -> str:
        assert service in SERVICES.values()
        out = self.compose("config", f"--hash={service}").split()
        return out[1] if len(out) == 2 and out[0] == service else ""

    def scale(self, service: str, replicas: int) -> None:
        assert service in SERVICES.values() and isinstance(replicas, int) and 1 <= replicas <= 20
        self.compose(
            "up", "--detach", "--no-deps", "--no-recreate", "--no-build", "--pull", "never",
            "--scale", f"{service}={replicas}", service,
            timeout=300,  # a scale-down waits for the removed workers to stop (stop_grace_period)
        )


# ---------------------------------------------------------------- queues
def _parse_ts(value) -> datetime | None:
    if not value:
        return None
    if isinstance(value, bytes):
        value = value.decode()
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None


class RQQueue:
    """RQ 2.x in Redis: rq:queue:<q> (ready, oldest first), rq:wip:<q> (started, members job_id:execution_id),
    rq:finished:<q>, rq:failed:<q>, rq:workers:<q> -> rq:worker:<name> (state, hostname = container id)."""

    def __init__(self, url: str, name: str, client=None):
        if client is None:
            import redis

            client = redis.Redis.from_url(url, socket_timeout=5, socket_connect_timeout=5)
        self.r = client
        self.name = name
        self.seen: dict[str, float] = {}
        # Jobs that started before the autoscaler came up are not counted: the registries keep finished jobs for
        # their result TTL (up to hours), and a restart would count them again.
        self.since = datetime.now(timezone.utc)

    def observe(self) -> tuple[int, int, float, set[str]]:
        q = f"rq:queue:{self.name}"
        ready = self.r.llen(q)
        oldest = 0.0
        head = self.r.lindex(q, 0)
        if head:
            enq = _parse_ts(self.r.hget(f"rq:job:{head.decode()}", "enqueued_at"))
            if enq:
                oldest = max(0.0, (datetime.now(timezone.utc) - enq).total_seconds())
        busy_hosts: set[str] = set()
        running = 0
        for w in self.r.smembers(f"rq:workers:{self.name}"):
            state, host = self.r.hmget(w, "state", "hostname")
            if state == b"busy":
                running += 1
                if host:
                    busy_hosts.add(host.decode())
        return ready, running, oldest, busy_hosts

    def new_waits(self) -> list[float]:
        """Queue waits (started_at - enqueued_at) of jobs that started since we last looked, each counted once."""
        ids = set()
        for key in (f"rq:wip:{self.name}", f"rq:finished:{self.name}", f"rq:failed:{self.name}"):
            for member in self.r.zrange(key, 0, -1):
                ids.add(member.decode().split(":", 1)[0])
        waits = []
        now = time.time()
        for job_id in ids - self.seen.keys():
            enq, started = self.r.hmget(f"rq:job:{job_id}", "enqueued_at", "started_at")
            enq, started = _parse_ts(enq), _parse_ts(started)
            if enq and started:
                self.seen[job_id] = now
                if started >= self.since:
                    waits.append(max(0.0, (started - enq).total_seconds()))
        for job_id, t in list(self.seen.items()):
            if t < now - 7200:  # past every registry's TTL
                del self.seen[job_id]
        return waits


class CompileQueue:
    """Backend's compile jobs: `jobs` rows with job_type 'compiler_run', claimed by the compile worker when
    status = 'queued' and next_attempt_at is null or past (backend/app/services/job_service.py)."""

    READY = "status = 'queued' AND (next_attempt_at IS NULL OR next_attempt_at <= now())"

    def __init__(self, dsn: str):
        self.dsn = dsn
        self.conn = None
        self.since = None  # started_at watermark: jobs started before the autoscaler came up are not counted
        self.seen: set[str] = set()

    def _cursor(self):
        import psycopg

        if self.conn is None or self.conn.closed:
            self.conn = psycopg.connect(
                self.dsn, autocommit=True, connect_timeout=5,
                options="-c default_transaction_read_only=on -c statement_timeout=5000",
            )
        return self.conn.cursor()

    def observe(self) -> tuple[int, int, float]:
        with self._cursor() as cur:
            cur.execute(
                f"""SELECT count(*) FILTER (WHERE {self.READY}),
                           count(*) FILTER (WHERE status = 'running'),
                           coalesce(extract(epoch FROM now() - min(coalesce(next_attempt_at, created_at))
                                            FILTER (WHERE {self.READY})), 0),
                           now()
                    FROM jobs WHERE job_type = 'compiler_run'"""
            )
            ready, running, oldest, now = cur.fetchone()
        if self.since is None:
            self.since = now
        return int(ready), int(running), max(0.0, float(oldest))

    def new_waits(self) -> list[float]:
        """First attempts only: a retry's own wait is lost when the worker clears next_attempt_at on claim."""
        with self._cursor() as cur:
            cur.execute(
                """SELECT id::text, extract(epoch FROM started_at - created_at), started_at FROM jobs
                   WHERE job_type = 'compiler_run' AND attempts = 1 AND started_at >= %s ORDER BY started_at""",
                (self.since,),
            )
            rows = cur.fetchall()
        waits = []
        for job_id, wait, _started in rows:
            if job_id not in self.seen:
                self.seen.add(job_id)
                waits.append(max(0.0, float(wait)))
        if rows and len(self.seen) > 5000:
            # keep only the ids at the newest timestamp: older ones are below the new watermark
            self.since = rows[-1][2]
            self.seen = {r[0] for r in rows if r[2] == self.since}
        return waits


# ---------------------------------------------------------------- metrics
class Metrics:
    def __init__(self, cfg: Config):
        from prometheus_client import Counter, Gauge, Histogram

        q, s = ["queue"], ["service"]
        self.depth = Gauge("skillforge_queue_depth", "Jobs ready to run, waiting for a worker", q)
        self.running = Gauge("skillforge_queue_running_jobs", "Jobs a worker is running", q)
        self.oldest = Gauge("skillforge_queue_oldest_job_age_seconds", "How long the oldest ready job has waited", q)
        self.wait = Histogram(
            "skillforge_queue_wait_seconds", "Queue wait of each job: enqueued (or due) until a worker started it",
            q, buckets=WAIT_BUCKETS,
        )
        self.target = Gauge("skillforge_queue_wait_target_seconds", "The queue wait target (p95)", q)
        self.observe_errors = Counter("skillforge_autoscaler_observe_errors_total", "Failed queue reads", q)
        self.replicas = Gauge("skillforge_autoscaler_replicas", "Containers of the service", s)
        self.desired = Gauge("skillforge_autoscaler_desired_replicas", "What the policy wants", s)
        self.min = Gauge("skillforge_autoscaler_min_replicas", "Lower limit", s)
        self.max = Gauge("skillforge_autoscaler_max_replicas", "Upper limit", s)
        self.decisions = Counter(
            "skillforge_autoscaler_decisions_total", "Policy decisions, one per service per tick",
            ["service", "action", "reason"],
        )
        self.scale_errors = Counter(
            "skillforge_autoscaler_scale_errors_total",
            "Ticks where the service could not be scaled: a failed docker call or queue read", s,
        )
        self.last_scale = Gauge("skillforge_autoscaler_last_scale_timestamp_seconds", "When it last scaled", s)
        self.config_match = Gauge(
            "skillforge_autoscaler_config_match", "1 when every replica matches compose's config hash", s
        )
        self.enabled = Gauge("skillforge_autoscaler_enabled", "0: observe and export only (AUTOSCALE_ENABLED)")
        self.enabled.set(1 if cfg.enabled else 0)
        for queue, service in SERVICES.items():
            # Every labelled series exists from the start at 0, so increase() and rate() see the first event.
            self.wait.labels(queue)
            self.observe_errors.labels(queue)
            self.scale_errors.labels(service)
            self.target.labels(queue).set(cfg.wait_target)
            self.min.labels(service).set(cfg.limits[service].min)
            self.max.labels(service).set(cfg.limits[service].max)


def event(kind: str, **fields) -> None:
    """One JSON line per event on stdout: `docker compose logs autoscaler` is the decision log."""
    print(json.dumps({"ts": datetime.now(timezone.utc).isoformat(timespec="seconds"), "event": kind, **fields}),
          flush=True)


# ---------------------------------------------------------------- the loop
class Autoscaler:
    def __init__(self, cfg: Config):
        self.cfg = cfg
        self.docker = Docker(cfg)
        self.metrics = Metrics(cfg)
        self.queues = {"skills": RQQueue(cfg.redis_url, cfg.queue_name)}
        if cfg.database_url:
            self.queues["compile"] = CompileQueue(cfg.database_url)
        self.state = {service: PolicyState() for service in SERVICES.values()}
        self.hash_ok: dict[str, bool] = {}
        self.last_status = 0.0

    def tick(self) -> None:
        for queue, service in SERVICES.items():
            if queue not in self.queues:
                continue
            try:
                self.tick_one(queue, service)
            except Exception as exc:  # one queue's failure never stops the other
                # Counted like a failed scale: either way this service is not being scaled (OpsAutoscalerFailing).
                self.metrics.scale_errors.labels(service).inc()
                log.warning("%s: %s", service, exc)
                event("error", service=service, error=str(exc)[:300])

    def tick_one(self, queue: str, service: str) -> None:
        m, cfg = self.metrics, self.cfg
        source = self.queues[queue]
        try:
            if queue == "skills":
                ready, running, oldest, busy_hosts = source.observe()
            else:
                ready, running, oldest = source.observe()
                busy_hosts = None
            for w in source.new_waits():
                m.wait.labels(queue).observe(w)
        except Exception:
            m.observe_errors.labels(queue).inc()
            raise
        m.depth.labels(queue).set(ready)
        m.running.labels(queue).set(running)
        m.oldest.labels(queue).set(oldest)

        containers = self.docker.containers(service)
        replicas = len(containers)
        m.replicas.labels(service).set(replicas)
        if replicas == 0:  # the stack (or this profile) isn't up: never start it
            m.decisions.labels(service, "hold", "not_running").inc()
            m.desired.labels(service).set(0)
            return

        now = time.monotonic()
        st = self.state[service]
        d = decide(Observation(ready, running, oldest, replicas), cfg.limits[service], cfg.policy, st, now)
        target, reason = d.target, d.reason
        if d.action == "down":
            if busy_hosts is None:  # compile: look inside the containers about to go
                victims = sorted(containers, key=lambda c: c.number, reverse=True)[: replicas - target]
                busy_hosts = {c.short_id for c in victims if self.docker.running_executor(c)}
            target, why = safe_down_target(target, containers, busy_hosts)
            if target == replicas:
                d = Decision("hold", replicas, why or "steady", d.demand)
                reason = d.reason
        m.desired.labels(service).set(target)

        action = d.action if target != replicas else "hold"
        if action != "hold" and not self.config_matches(service, containers):
            action, reason = "hold", "config_mismatch"
        if action != "hold" and not cfg.enabled:
            action, reason = "hold", "disabled"
        m.decisions.labels(service, action, reason).inc()

        if time.time() - self.last_status >= 60 or action != "hold":
            event("status", service=service, queue=queue, ready=ready, running=running,
                  oldest_wait_s=round(oldest, 1), replicas=replicas, desired=target, action=action, reason=reason)
        if action == "hold":
            return
        t0 = time.monotonic()
        try:
            self.docker.scale(service, target)
        except Exception as exc:
            m.scale_errors.labels(service).inc()
            event("scale_error", service=service, target=target, error=str(exc)[:300])
            return
        st.last_change = time.monotonic()
        if action == "up":
            st.last_up = st.last_change
        m.last_scale.labels(service).set(time.time())
        m.replicas.labels(service).set(target)
        event("scaled", service=service, direction=action, replicas_from=replicas, replicas_to=target,
              reason=reason, demand=d.demand, took_s=round(time.monotonic() - t0, 1))

    def config_matches(self, service: str, containers: list[Container]) -> bool:
        """Every replica was created from the configuration compose computes here. Checked before each change
        (the hash is cheap); the result is exported."""
        want = self.docker.config_hash(service)
        have = {c.config_hash for c in containers}
        ok = bool(want) and have == {want}
        self.metrics.config_match.labels(service).set(1 if ok else 0)
        if ok != self.hash_ok.get(service):
            event("config_check", service=service, match=ok, compose_hash=want[:12],
                  replica_hashes=sorted(h[:12] for h in have))
            self.hash_ok[service] = ok
        return ok

    def run(self) -> None:
        from prometheus_client import start_http_server

        start_http_server(self.cfg.metrics_port)
        event("start", project=self.cfg.project, files=list(self.cfg.compose_files), enabled=self.cfg.enabled,
              limits={s: dataclasses.asdict(l) for s, l in self.cfg.limits.items()},
              policy=dataclasses.asdict(self.cfg.policy), wait_target_s=self.cfg.wait_target,
              compile_queue="compile" in self.queues)
        for service in SERVICES.values():
            try:
                cs = self.docker.containers(service)
                if cs:
                    self.config_matches(service, cs)
            except Exception as exc:
                event("error", service=service, error=str(exc)[:300])
        while True:
            started = time.monotonic()
            self.tick()
            if time.time() - self.last_status >= 60:
                self.last_status = time.time()
            time.sleep(max(0.5, self.cfg.interval - (time.monotonic() - started)))


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    Autoscaler(Config.from_env()).run()
    return 0


if __name__ == "__main__":
    sys.exit(main())
