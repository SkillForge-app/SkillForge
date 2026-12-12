"""Fake-mode check for the performance environment (OPS-13). Runs INSIDE a running service container,
fed on stdin by devops/perf/run.sh, before any load starts and again after the run:

    docker compose ... exec -T api python - api < devops/perf/fake_check.py

Exits 0 only if every check passes; run.sh refuses to start Locust otherwise. Checks:

1. Settings: SKILLFORGE_PIPELINE=fake and SKILLFORGE_LLM_BACKEND=fake, package upload off, and no model
   provider key (any *_API_KEY) in this process, in /run/secrets, or in ANY process of the container
   (/proc/<pid>/environ, which also covers what the image's entrypoint exported), and the service's own
   process (uvicorn, rq, the compile worker) runs with fake mode.
2. Code: the objects Backend and AI actually build from those settings, Backend's design pipeline
   (core_adapter.get_pipeline) and AI's LLM gateway (core.llm.gateway.get_gateway), are the fakes.
3. Network: no way out. A TCP connection to the model provider and to a public IP must both fail
   (compose.perf.yaml puts this service on an internal network only).

Prints names and verdicts, never a value.
"""

import os
import socket
import sys
from pathlib import Path

ROLE = sys.argv[1] if len(sys.argv) > 1 else "?"
# The long-running process each service must have, found by its command line.
MAIN_PROCESS = {
    "api": "uvicorn",
    "worker": "rq worker",
    "compile-worker": "backend.app.worker",
}
KEY_SUFFIXES = ("_API_KEY",)
problems: list[str] = []
notes: list[str] = []


def fail(message: str) -> None:
    problems.append(message)


def check_env(env: dict[str, str], where: str) -> None:
    for name in ("SKILLFORGE_PIPELINE", "SKILLFORGE_LLM_BACKEND"):
        value = env.get(name, "").strip().lower()
        if value != "fake":
            fail(f"{where}: {name} is {value or '(unset)'!r}, not 'fake'")
    if env.get("PACKAGE_STORAGE_ENABLED", "false").strip().lower() != "false":
        fail(f"{where}: PACKAGE_STORAGE_ENABLED is not false")
    for name, value in env.items():
        if name.endswith(KEY_SUFFIXES) and value.strip():
            fail(f"{where}: {name} is set")


def processes() -> list[tuple[int, str, dict[str, str]]]:
    found = []
    for proc in Path("/proc").iterdir():
        if not proc.name.isdigit():
            continue
        try:
            cmdline = (proc / "cmdline").read_bytes().replace(b"\0", b" ").decode(errors="replace")
            raw = (proc / "environ").read_bytes()
        except OSError:
            continue  # gone, or not ours to read
        env = {}
        for item in raw.split(b"\0"):
            name, sep, value = item.decode(errors="replace").partition("=")
            if sep:
                env[name] = value
        found.append((int(proc.name), cmdline.strip(), env))
    return found


# 1. Settings: this process, the secrets, every process of the container.
check_env(dict(os.environ), "exec environment")
secrets = Path("/run/secrets")
if secrets.is_dir():
    for item in secrets.iterdir():
        if item.name.endswith("api_key") and item.is_file() and item.stat().st_size > 0:
            fail(f"/run/secrets/{item.name} is not empty")
main = MAIN_PROCESS.get(ROLE)
main_seen = 0
for pid, cmdline, env in processes():
    if pid == os.getpid():
        continue
    for name, value in env.items():
        if name.endswith(KEY_SUFFIXES) and value.strip():
            fail(f"pid {pid} ({cmdline[:40]}): {name} is set")
    if main and main in cmdline:
        main_seen += 1
        check_env(env, f"pid {pid} ({main})")
if main and not main_seen:
    fail(f"no '{main}' process found to check")
else:
    notes.append(f"{main_seen} '{main}' process(es) checked")

# 2. Code: what Backend and AI build from those settings.
try:
    from core.llm.gateway import get_gateway

    gateway = type(get_gateway()).__name__
    if gateway != "FakeGateway":
        fail(f"AI's LLM gateway is {gateway}, not FakeGateway")
    else:
        notes.append("gateway FakeGateway")
except Exception as exc:  # noqa: BLE001 -- any failure here is a failed check
    fail(f"could not build AI's LLM gateway ({type(exc).__name__}: {exc})")
try:
    from backend.app.pipeline.core_adapter import get_pipeline

    pipeline = get_pipeline()
    inner = type(getattr(pipeline, "_inner", pipeline)).__name__
    if inner != "FakePipeline":
        fail(f"Backend's design pipeline is {inner}, not FakePipeline")
    else:
        notes.append("pipeline FakePipeline")
except Exception as exc:  # noqa: BLE001
    fail(f"could not build Backend's design pipeline ({type(exc).__name__}: {exc})")

# 3. Network: no way out.
for host in ("openrouter.ai", "1.1.1.1"):
    try:
        with socket.create_connection((host, 443), timeout=3):
            fail(f"reached {host}:443: this service has a way out")
    except OSError as exc:
        notes.append(f"{host}:443 unreachable ({type(exc).__name__})")

if problems:
    for problem in problems:
        print(f"fake-check: {ROLE}: FAIL {problem}", flush=True)
    sys.exit(1)
print(f"fake-check: {ROLE}: OK fake mode, no key, no egress ({'; '.join(notes)})", flush=True)
