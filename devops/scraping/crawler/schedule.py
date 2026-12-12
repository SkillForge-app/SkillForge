"""DE-14's daily job, scheduled (OPS-09): `python -m skillforge_data.daily --retention` once a day.

Runs in the `crawler-schedule` service (compose.scraping.yaml): the crawler image, the crawler's networks and
the crawler's own database role and S3 key. Data Engineering's command decides what it does; this file only
decides when, and whether `--apply` is passed.

    python schedule.py            wait for SCRAPING_DAILY_AT (UTC) every day, run the job, repeat
    python schedule.py --once     run the job now, once, and exit with its exit code

Settings (environment):
    SCRAPING_DAILY_AT         HH:MM, UTC. Default 03:30.
    SCRAPING_RETENTION_APPLY  exactly `true`: pass --apply (the job really deletes). `false` or unset: a dry run,
                              which DE's command rolls back. Any other value ("1", "yes", "True") is refused and the
                              service does not start, so a typo can't switch deletion on, or quietly leave it off.
    SCRAPING_JOB_TIMEOUT      seconds before a run is stopped (SIGTERM, then SIGKILL 30 s later). Default 3600.

One JSON log line per event (`scraping.schedule`). DE's own lines (`daily.step`) pass through unchanged.
Health: /tmp/scraping-schedule.json holds a heartbeat (written every 30 s) and the last run's exit code;
`python schedule.py --healthcheck` fails if the heartbeat is older than 120 s or the last run failed. So a
failed night shows as `unhealthy` until the next run succeeds.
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


def settings() -> tuple[tuple[int, int], bool, int]:
    at = os.environ.get("SCRAPING_DAILY_AT", "03:30").strip()
    hh, sep, mm = at.partition(":")
    if not (sep and hh.isdigit() and mm.isdigit() and 0 <= int(hh) < 24 and 0 <= int(mm) < 60):
        raise SystemExit(f"schedule: SCRAPING_DAILY_AT must be HH:MM (UTC), got {at!r}")
    flag = os.environ.get("SCRAPING_RETENTION_APPLY", "false")
    if flag not in ("true", "false", ""):
        raise SystemExit(f"schedule: SCRAPING_RETENTION_APPLY must be exactly true or false, got {flag!r}; "
                         "nothing was run")  # fmt: skip
    timeout = os.environ.get("SCRAPING_JOB_TIMEOUT", "3600")
    if not timeout.isdigit() or int(timeout) <= 0:
        raise SystemExit(f"schedule: SCRAPING_JOB_TIMEOUT must be a positive number of seconds, got {timeout!r}")
    return (int(hh), int(mm)), flag == "true", int(timeout)


def command(apply: bool) -> list[str]:
    # Through the entrypoint every time: it reads the secret files again, so a rotated password or key
    # (scraping.sh secrets --rotate, then up) is used by the next run without restarting this service.
    return [ENTRYPOINT, sys.executable, "-m", "skillforge_data.daily", "--retention"] + (["--apply"] if apply else [])


def next_run(now: datetime, at: tuple[int, int]) -> datetime:
    run = now.replace(hour=at[0], minute=at[1], second=0, microsecond=0)
    return run if run > now else run + timedelta(days=1)


def write_state(**fields: object) -> None:
    try:
        state = json.loads(STATE.read_text()) if STATE.exists() else {}
    except (OSError, ValueError):
        state = {}
    state.update(fields, heartbeat=time.time())
    tmp = STATE.with_suffix(".tmp")
    tmp.write_text(json.dumps(state))
    tmp.replace(STATE)


class Stop(Exception):
    pass


def on_signal(signum, _frame) -> None:
    raise Stop(signal.Signals(signum).name)


def run_job(apply: bool, timeout: int) -> int:
    argv = command(apply)
    mode = "apply" if apply else "dry-run"
    log("run", mode=mode, command=" ".join(argv[2:]))
    started = time.monotonic()
    child = subprocess.Popen(argv)
    try:
        code = child.wait(timeout=timeout)
    except subprocess.TimeoutExpired:
        log("timeout", mode=mode, seconds=timeout)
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
    log("done", mode=mode, exit_code=code, seconds=seconds)
    write_state(last_exit_code=code, last_run=datetime.now(UTC).isoformat(timespec="seconds"), last_mode=mode)
    return code


def healthcheck() -> int:
    try:
        state = json.loads(STATE.read_text())
    except (OSError, ValueError):
        return 1
    if time.time() - float(state.get("heartbeat", 0)) > STALE_SECONDS:
        return 1
    return 0 if state.get("last_exit_code", 0) == 0 else 1


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--once", action="store_true", help="run the job now, once")
    parser.add_argument("--healthcheck", action="store_true")
    args = parser.parse_args()
    if args.healthcheck:
        return healthcheck()
    at, apply, timeout = settings()
    signal.signal(signal.SIGTERM, on_signal)
    signal.signal(signal.SIGINT, on_signal)
    try:
        if args.once:
            return run_job(apply, timeout)
        write_state()
        while True:
            due = next_run(datetime.now(UTC), at)
            log("waiting", next_run=due.isoformat(timespec="seconds"), mode="apply" if apply else "dry-run")
            while (left := (due - datetime.now(UTC)).total_seconds()) > 0:
                time.sleep(min(HEARTBEAT_SECONDS, left))
                write_state()
            run_job(apply, timeout)
    except Stop as stop:
        log("stopped", signal=str(stop))
        return 0


if __name__ == "__main__":
    sys.exit(main())
