"""DE-14's daily jobs, scheduled (OPS-09). Two jobs, each once a day:

    retention  `python -m skillforge_data.daily --retention [--apply]`   at SCRAPING_DAILY_AT (03:30 UTC)
    checks     `python -m skillforge_data.daily --checks`                at SCRAPING_CHECKS_AT (04:00 UTC)

The checks are DE's data-quality monitoring (monitoring.run_checks): they only read, and are NEVER given --apply,
whatever SCRAPING_RETENTION_APPLY says. Runs in the `crawler-schedule` service (compose.scraping.yaml): the crawler
image, the crawler's networks and the crawler's own database role and S3 key. Data Engineering's command decides
what a job does; this file only decides when, and whether `--apply` is passed to retention.

    python schedule.py                    wait for each job's time (UTC) every day, run it, repeat
    python schedule.py --once             run retention now, once, and exit with its exit code
    python schedule.py --once --job NAME  run that job (retention or checks) now, once

One job runs at a time. If retention is still running at the checks' time, the checks start as soon as it ends.

Settings (environment):
    SCRAPING_DAILY_AT         retention's time, HH:MM, UTC. Default 03:30.
    SCRAPING_CHECKS_AT        the checks' time, HH:MM, UTC. Default 04:00.
    SCRAPING_RETENTION_APPLY  exactly `true`: pass --apply to retention (it really deletes). `false` or unset: a dry
                              run, which DE's command rolls back. Any other value ("1", "yes", "True") is refused and
                              the service does not start, so a typo can't switch deletion on, or quietly leave it off.
    SCRAPING_JOB_TIMEOUT      seconds before a run is stopped (SIGTERM, then SIGKILL 30 s later). Default 3600.

One JSON log line per event (`scraping.schedule`, with the job's name). DE's own lines (`daily.step`) pass through
unchanged. Health: /tmp/scraping-schedule.json holds a heartbeat (written every 30 s) and each job's last exit code;
`python schedule.py --healthcheck` fails if the heartbeat is older than 120 s or the last run of either job failed.
So a failed night shows as `unhealthy` until that job's next run succeeds.
"""

import argparse
import json
import os
import signal
import subprocess
import sys
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path

STATE = Path("/tmp/scraping-schedule.json")
ENTRYPOINT = "/opt/scraping/entrypoint.sh"
HEARTBEAT_SECONDS = 30
STALE_SECONDS = 120
KILL_GRACE = 30


def log(event: str, **fields: object) -> None:
    line = {"event": "scraping.schedule", "what": event, "ts": datetime.now(UTC).isoformat(timespec="seconds"),
            **fields}  # fmt: skip
    print(json.dumps(line, sort_keys=True), flush=True)


JOBS = ("retention", "checks")


def parse_at(name: str, default: str) -> tuple[int, int]:
    at = os.environ.get(name, default).strip()
    hh, sep, mm = at.partition(":")
    if not (sep and hh.isdigit() and mm.isdigit() and 0 <= int(hh) < 24 and 0 <= int(mm) < 60):
        raise SystemExit(f"schedule: {name} must be HH:MM (UTC), got {at!r}")
    return int(hh), int(mm)


def settings() -> tuple[dict[str, tuple[int, int]], bool, int]:
    times = {"retention": parse_at("SCRAPING_DAILY_AT", "03:30"), "checks": parse_at("SCRAPING_CHECKS_AT", "04:00")}
    flag = os.environ.get("SCRAPING_RETENTION_APPLY", "false")
    if flag not in ("true", "false", ""):
        raise SystemExit(f"schedule: SCRAPING_RETENTION_APPLY must be exactly true or false, got {flag!r}; "
                         "nothing was run")  # fmt: skip
    timeout = os.environ.get("SCRAPING_JOB_TIMEOUT", "3600")
    if not timeout.isdigit() or int(timeout) <= 0:
        raise SystemExit(f"schedule: SCRAPING_JOB_TIMEOUT must be a positive number of seconds, got {timeout!r}")
    return times, flag == "true", int(timeout)


def command(job: str, apply: bool) -> list[str]:
    # Through the entrypoint every time: it reads the secret files again, so a rotated password or key
    # (scraping.sh secrets --rotate, then up) is used by the next run without restarting this service.
    base = [ENTRYPOINT, sys.executable, "-m", "skillforge_data.daily"]
    if job == "checks":
        return base + ["--checks"]  # read-only: never --apply
    return base + ["--retention"] + (["--apply"] if apply else [])


def next_run(now: datetime, at: tuple[int, int]) -> datetime:
    run = now.replace(hour=at[0], minute=at[1], second=0, microsecond=0)
    return run if run > now else run + timedelta(days=1)


def read_state() -> dict:
    try:
        return json.loads(STATE.read_text()) if STATE.exists() else {}
    except (OSError, ValueError):
        return {}


def write_state(**fields: object) -> None:
    state = read_state()
    state.update(fields, heartbeat=time.time())
    tmp = STATE.with_suffix(".tmp")
    tmp.write_text(json.dumps(state))
    tmp.replace(STATE)


class Stop(Exception):
    pass


def on_signal(signum, _frame) -> None:
    raise Stop(signal.Signals(signum).name)


def run_job(job: str, apply: bool, timeout: int) -> int:
    argv = command(job, apply)
    mode = "read-only" if job == "checks" else "apply" if apply else "dry-run"
    log("run", job=job, mode=mode, command=" ".join(argv[2:]))
    started = time.monotonic()
    child = subprocess.Popen(argv)
    try:
        code = child.wait(timeout=timeout)
    except subprocess.TimeoutExpired:
        log("timeout", job=job, mode=mode, seconds=timeout)
        child.terminate()
        try:
            child.wait(timeout=KILL_GRACE)
        except subprocess.TimeoutExpired:
            child.kill()
            child.wait()
        code = 124
    except Stop:
        child.terminate()
        try:
            child.wait(timeout=KILL_GRACE)
        except subprocess.TimeoutExpired:
            child.kill()
        raise
    seconds = round(time.monotonic() - started, 3)
    log("done", job=job, mode=mode, exit_code=code, seconds=seconds)
    state = read_state()
    jobs = state.get("jobs", {})
    jobs[job] = {"exit_code": code, "run": datetime.now(UTC).isoformat(timespec="seconds"), "mode": mode}
    write_state(jobs=jobs)
    return code


def healthcheck() -> int:
    try:
        state = json.loads(STATE.read_text())
    except (OSError, ValueError):
        return 1
    if time.time() - float(state.get("heartbeat", 0)) > STALE_SECONDS:
        return 1
    return 0 if all(run.get("exit_code", 0) == 0 for run in state.get("jobs", {}).values()) else 1


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--once", action="store_true", help="run one job now, once")
    parser.add_argument("--job", choices=JOBS, default="retention", help="with --once: which job (default retention)")
    parser.add_argument("--healthcheck", action="store_true")
    args = parser.parse_args()
    if args.healthcheck:
        return healthcheck()
    times, apply, timeout = settings()
    signal.signal(signal.SIGTERM, on_signal)
    signal.signal(signal.SIGINT, on_signal)
    try:
        if args.once:
            return run_job(args.job, apply, timeout)
        write_state()
        start = datetime.now(UTC)
        due = {job: next_run(start, times[job]) for job in JOBS}
        while True:
            job = min(JOBS, key=lambda name: due[name])
            log("waiting", job=job, next_run=due[job].isoformat(timespec="seconds"),
                mode="read-only" if job == "checks" else "apply" if apply else "dry-run")  # fmt: skip
            while (left := (due[job] - datetime.now(UTC)).total_seconds()) > 0:
                time.sleep(min(HEARTBEAT_SECONDS, left))
                write_state()
            run_job(job, apply, timeout)
            # The same time tomorrow (never "now" again, even when the run ended within the same minute).
            due[job] = next_run(max(datetime.now(UTC), due[job]), times[job])
    except Stop as stop:
        log("stopped", signal=str(stop))
        return 0


if __name__ == "__main__":
    sys.exit(main())
