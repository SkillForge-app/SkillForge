"""Health checks for the two workers in compose.yaml (OPS-03). Exit 0 healthy, 1 not.

    python /app/devops/worker_health.py rq        # the `worker` service (RQ, queue `skills`)
    python /app/devops/worker_health.py compile   # the `compile-worker` service

rq:      a worker started in THIS container (same hostname, and its pid is alive here) is registered
         in Redis, and its last heartbeat is younger than its TTL (RQ_WORKER_TTL, the value the
         worker was started with: RQ does not store it in Redis). RQ refreshes the heartbeat at least
         every `worker_ttl - 15` seconds, also while idle, so this catches a worker that lost Redis
         or hung outside a job.
compile: `python -m backend.app.worker` is running in this container, and PostgreSQL answers, since
         the compile worker takes its jobs from there. Backend's compile worker has no heartbeat, so
         a loop that is alive but stuck is not detected (devops/compose.md, "What Backend could add").

Prints one line either way; never prints a URL (it holds the database password).
"""

import os
import socket
import sys
from datetime import UTC, datetime
from pathlib import Path


def own_processes() -> list[str]:
    commands = []
    for proc in Path("/proc").iterdir():
        if proc.name.isdigit():
            try:
                commands.append((proc / "cmdline").read_bytes().replace(b"\0", b" ").decode())
            except OSError:
                continue
    return commands


def check_rq() -> str:
    from redis import Redis
    from rq import Worker

    connection = Redis.from_url(os.environ["REDIS_URL"], socket_timeout=5, socket_connect_timeout=5)
    host = socket.gethostname()
    now = datetime.now(UTC)
    ttl = int(os.environ.get("RQ_WORKER_TTL", "420"))
    for worker in Worker.all(connection=connection):
        if worker.hostname != host or not worker.pid or not Path(f"/proc/{worker.pid}").exists():
            continue
        beat = worker.last_heartbeat
        if beat is None:
            continue
        if beat.tzinfo is None:
            beat = beat.replace(tzinfo=UTC)
        age = (now - beat).total_seconds()
        if age > ttl:
            raise SystemExit(f"rq worker {worker.name}: last heartbeat {age:.0f} s ago")
        queues = ",".join(worker.queue_names())
        return f"rq worker {worker.name} ({worker.get_state()}, queues {queues}, heartbeat {age:.0f} s ago)"
    if any(worker.hostname is None for worker in Worker.all(connection=connection)):
        # Seen after the host slept longer than the TTL: the worker's Redis key expired, and the next
        # heartbeat re-created it with only `last_heartbeat`. RQ still runs jobs; restarting fixes it.
        raise SystemExit(
            f"no RQ worker of this container ({host}) is registered in Redis, and one worker entry has"
            " lost its details (host asleep longer than RQ_WORKER_TTL?): docker compose restart worker"
        )
    raise SystemExit(f"no RQ worker of this container ({host}) is registered in Redis")


def check_compile() -> str:
    import psycopg

    if not any("-m backend.app.worker" in command for command in own_processes()):
        raise SystemExit("python -m backend.app.worker is not running")
    url = os.environ["DATABASE_URL"].replace("postgresql+psycopg://", "postgresql://", 1)
    with psycopg.connect(url, connect_timeout=5) as connection:
        connection.execute("SELECT 1")
    return "compile worker running; PostgreSQL answers"


def main() -> int:
    checks = {"rq": check_rq, "compile": check_compile}
    if len(sys.argv) != 2 or sys.argv[1] not in checks:
        print("usage: worker_health.py rq|compile", file=sys.stderr)
        return 2
    try:
        print(checks[sys.argv[1]](), flush=True)
    except SystemExit as exc:
        print(f"unhealthy: {exc}", flush=True)
        return 1
    except Exception as exc:  # noqa: BLE001 -- Redis or PostgreSQL down, and so on: unhealthy, with why
        print(f"unhealthy: {type(exc).__name__}: {exc}"[:300], flush=True)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
