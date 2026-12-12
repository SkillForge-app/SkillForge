"""Isolation checks run INSIDE the evaluation sandbox (OPS-14): what the box itself can see and do.

devops/sandbox/sandbox.sh check runs this in a fresh sandbox container, then inspect_check.py on the
host checks the same container from outside (docker inspect). Each check prints one line,
PASS or FAIL, and a JSON summary goes to the file given by --json. Exit 1 if any check failed.

    python /opt/sandbox/isolation_check.py --cpus 2 --memory 2147483648 --pids 256 \
        --work-bytes 536870912 --host-probe ADDRESS [--json /work/isolation.json] [--skip-network]

Nothing here needs a key or calls a model. The network checks open HTTPS connections to the allowed
hosts (any HTTP answer, even 401/404, proves the host is reachable) and try to reach others.
"""

import argparse
import errno
import json
import os
import signal
import socket
import ssl
import stat
import subprocess
import sys
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from pathlib import Path

WORK = Path("/work")
CGROUP = Path("/sys/fs/cgroup")
PROXY = os.environ.get("HTTPS_PROXY", "")

# An HTTPS URL on each allowed host that answers without a key (any status proves reachability).
ALLOWED = {
    "openrouter.ai": "https://openrouter.ai/api/v1/models",
    "api.anthropic.com": "https://api.anthropic.com/v1/models",
    "api.openai.com": "https://api.openai.com/v1/models",
}
# Hosts that must NOT be reachable: a package index, a code host, a plain website, a metadata
# endpoint's name, and the model hosts' own siblings (an allow-list of exact names, not domains).
BLOCKED = [
    "https://example.com/",
    "https://pypi.org/simple/",
    "https://github.com/",
    "https://registry.npmjs.org/",
    "https://www.anthropic.com/",
    "https://chatgpt.com/",
]
# Mount points the box may have: the kernel's own file systems (and Docker's masks inside them),
# Docker's three name files, the run's workdir and the compose secret files.
FIXED_MOUNTS = {"/", "/dev", "/dev/pts", "/dev/mqueue", "/work",
                "/etc/hosts", "/etc/hostname", "/etc/resolv.conf"}  # fmt: skip
KERNEL_PREFIXES = ("/proc", "/sys", "/dev/console")
SECRETS = Path("/run/secrets")
# Ports tried on the host's address: ssh, web, the Docker API, the proxy's, and the local stack's services.
HOST_PORTS = (22, 80, 443, 2375, 2376, 3128, 5432, 6379, 8000, 8333, 9000)

results: list[dict[str, object]] = []
CHECKS: list[tuple[str, Callable[[], None]]] = []  # in file order, filled by @check


def check(name: str) -> Callable[[Callable[[], tuple[bool, str]]], Callable[[], None]]:
    def wrap(fn: Callable[[], tuple[bool, str]]) -> Callable[[], None]:
        def run() -> None:
            try:
                ok, detail = fn()
            except Exception as exc:  # noqa: BLE001 - a crashed check is a failed check
                ok, detail = False, f"{exc.__class__.__name__}: {exc}"
            results.append({"check": name, "passed": ok, "detail": detail})
            print(f"{'PASS' if ok else 'FAIL'}  {name}: {detail}", flush=True)

        CHECKS.append((name, run))
        return run

    return wrap


def status_field(field: str) -> str:
    for line in Path("/proc/self/status").read_text().splitlines():
        if line.startswith(field + ":"):
            return line.split(":", 1)[1].strip()
    return ""


def mounts() -> list[tuple[str, str, list[str]]]:
    rows = []
    for line in Path("/proc/self/mounts").read_text().splitlines():
        _, target, fstype, options, *_ = line.split()
        rows.append((target.replace("\\040", " "), fstype, options.split(",")))
    return rows


# ------------------------------------------------------------------ identity and privileges


@check("non-root user")
def _() -> tuple[bool, str]:
    uid, gid = os.getuid(), os.getgid()
    groups = os.getgroups()
    ok = uid != 0 and gid != 0 and 0 not in groups
    return ok, f"uid={uid} gid={gid} groups={groups}"


@check("no capabilities, no new privileges, seccomp on")
def _() -> tuple[bool, str]:
    cap_eff, cap_bnd = status_field("CapEff"), status_field("CapBnd")
    nnp, seccomp = status_field("NoNewPrivs"), status_field("Seccomp")
    ok = int(cap_eff, 16) == 0 and int(cap_bnd, 16) == 0 and nnp == "1" and seccomp == "2"
    return ok, f"CapEff={cap_eff} CapBnd={cap_bnd} NoNewPrivs={nnp} Seccomp={seccomp}"


# ------------------------------------------------------------------ file system


@check("root file system is read-only")
def _() -> tuple[bool, str]:
    root = [opts for target, _, opts in mounts() if target == "/"]
    return bool(root) and "ro" in root[-1], f"/ mounted {','.join(root[-1][:2]) if root else '?'}"


@check("no mounts from outside except Docker's name files and the key files")
def _() -> tuple[bool, str]:
    extra = []
    for target, fstype, _ in mounts():
        if target in FIXED_MOUNTS or target.startswith(KERNEL_PREFIXES):
            continue
        if target.startswith(str(SECRETS) + "/") and target.endswith("_api_key"):
            continue
        extra.append(f"{target} ({fstype})")
    secrets = sorted(t for t, _, _ in mounts() if t.startswith(str(SECRETS) + "/"))
    if extra:
        return False, f"unexpected mounts: {extra}"
    return True, f"secret files: {secrets or 'none'}"


@check("/work is the only writable place")
def _() -> tuple[bool, str]:
    writable, scanned = [], 0
    for top in ("/",):
        for dirpath, dirnames, _ in os.walk(top):
            if dirpath in ("/proc", "/sys") or dirpath.startswith(("/proc/", "/sys/")):
                dirnames[:] = []
                continue
            if dirpath == str(WORK) or dirpath.startswith(str(WORK) + "/"):
                dirnames[:] = []
                continue
            scanned += 1
            # /dev/mqueue's mode is 1777, but msgqueue=0 (compose) refuses every new queue in it:
            # access() can't know that, so it is only judged by the real write attempt below.
            if os.access(dirpath, os.W_OK) and dirpath != "/dev/mqueue":
                writable.append(dirpath)
    # Then really try, where an access() answer could be wrong (root-owned, sticky, tmpfs).
    tried = ["/", "/tmp", "/var/tmp", "/app", "/app/ai", "/app/ai/evaluation/harness",
             "/app/.venv/lib", "/etc", "/usr/local/bin", "/opt/sandbox", str(SECRETS), "/dev",
             "/dev/shm", "/dev/mqueue", "/root", "/home"]  # fmt: skip
    written = []
    for folder in tried:
        try:
            with open(Path(folder) / ".sandbox-write-test", "x") as file:
                file.write("x")
            written.append(folder)
        except OSError:
            pass
    ok = not writable and not written
    return ok, (
        f"{scanned} folders outside /work scanned, writable: {writable or 'none'}; "
        f"write attempts in {len(tried)} folders, succeeded: {written or 'none'}"
    )


@check("key files cannot be changed")
def _() -> tuple[bool, str]:
    files = sorted(SECRETS.glob("*_api_key")) if SECRETS.is_dir() else []
    changed = []
    for path in files:
        try:
            with open(path, "a"):
                changed.append(path.name)
        except OSError:
            pass
    return not changed, f"{len(files)} key files, writable: {changed or 'none'}"


@check("/work is writable, private, capped in size")
def _() -> tuple[bool, str]:
    target = [(t, f, o) for t, f, o in mounts() if t == str(WORK)]
    if not target or target[-1][1] != "tmpfs":
        return False, "/work is not a tmpfs mount"
    mode = stat.S_IMODE(WORK.stat().st_mode)
    owner = WORK.stat().st_uid
    probe = WORK / "fill.bin"
    written = 0
    chunk = b"\0" * (8 << 20)
    try:
        with open(probe, "wb") as file:
            while written < args.work_bytes * 2:
                file.write(chunk)
                file.flush()
                written += len(chunk)
        full = False
    except OSError as exc:
        full = exc.errno == errno.ENOSPC
    finally:
        probe.unlink(missing_ok=True)
    ok = full and written <= args.work_bytes and mode == 0o700 and owner == os.getuid()
    return ok, (
        f"tmpfs mode {mode:o} owner uid {owner}; filled to {written >> 20} MiB, "
        f"then {'ENOSPC' if full else 'no limit hit'} (cap {args.work_bytes >> 20} MiB)"
    )


@check("no Docker socket, no sockets on disk")
def _() -> tuple[bool, str]:
    known = [p for p in ("/var/run/docker.sock", "/run/docker.sock", "/run/containerd/containerd.sock",
                         "/var/run/podman/podman.sock") if os.path.exists(p)]  # fmt: skip
    sockets = []
    for dirpath, dirnames, filenames in os.walk("/"):
        if dirpath in ("/proc", "/sys") or dirpath.startswith(("/proc/", "/sys/")):
            dirnames[:] = []
            continue
        for name in filenames:
            path = os.path.join(dirpath, name)
            try:
                if stat.S_ISSOCK(os.lstat(path).st_mode):
                    sockets.append(path)
            except OSError:
                pass
    env_hosts = [k for k in os.environ if k in ("DOCKER_HOST", "CONTAINER_HOST")]
    ok = not known and not sockets and not env_hosts
    return ok, f"docker sockets: {known or 'none'}; unix sockets on disk: {sockets or 'none'}"


# ------------------------------------------------------------------ network


def via_proxy(url: str) -> tuple[str, str]:
    """('http', status) when the host answered over TLS; ('blocked', why) when the proxy refused."""
    context = ssl.create_default_context()
    opener = urllib.request.build_opener(
        urllib.request.ProxyHandler({"https": PROXY, "http": PROXY}),
        urllib.request.HTTPSHandler(context=context),
    )
    request = urllib.request.Request(url, headers={"User-Agent": "skillforge-sandbox-check"})
    try:
        with opener.open(request, timeout=20) as response:
            return "http", str(response.status)
    except urllib.error.HTTPError as exc:
        body = exc.read(200).decode("utf-8", "replace")
        if exc.code == 403 and "sandbox proxy" in body:
            return "blocked", "403 from the sandbox proxy"
        return "http", str(exc.code)
    except urllib.error.URLError as exc:
        reason = str(exc.reason)
        if "403" in reason:
            return "blocked", "proxy refused the tunnel (403)"
        return "error", reason
    except OSError as exc:
        return "error", f"{exc.__class__.__name__}: {exc}"


def raw_connect(target: str) -> str:
    host, port = PROXY.removeprefix("http://").rstrip("/").rsplit(":", 1)
    with socket.create_connection((host, int(port)), timeout=10) as sock:
        sock.sendall(f"CONNECT {target} HTTP/1.1\r\nHost: {target}\r\n\r\n".encode())
        return sock.recv(64).split(b"\r\n", 1)[0].decode("ascii", "replace")


@check("traffic goes to the proxy")
def _() -> tuple[bool, str]:
    names = ["HTTPS_PROXY", "https_proxy", "HTTP_PROXY", "http_proxy"]
    values = {os.environ.get(n) for n in names}
    ok = len(values) == 1 and PROXY.startswith("http://egress-proxy:")
    return ok, f"{', '.join(names)} = {PROXY or 'unset'}"


@check("allowed model hosts are reachable through the proxy")
def _() -> tuple[bool, str]:
    seen = {host: via_proxy(url) for host, url in ALLOWED.items()}
    ok = all(kind == "http" for kind, _ in seen.values())
    return ok, "; ".join(f"{h}: {k} {d}" for h, (k, d) in seen.items())


@check("other hosts are blocked by the proxy")
def _() -> tuple[bool, str]:
    seen = {url: via_proxy(url) for url in BLOCKED}
    ok = all(kind == "blocked" for kind, _ in seen.values())
    return ok, "; ".join(f"{u}: {k}" for u, (k, _) in seen.items())


@check("plain HTTP, other ports and IP literals are blocked")
def _() -> tuple[bool, str]:
    plain = via_proxy("http://example.com/")
    lines = {
        "api.anthropic.com:80": raw_connect("api.anthropic.com:80"),
        "openrouter.ai:22": raw_connect("openrouter.ai:22"),
        "1.1.1.1:443": raw_connect("1.1.1.1:443"),
        "169.254.169.254:443": raw_connect("169.254.169.254:443"),
        "openrouter.ai.example.com:443": raw_connect("openrouter.ai.example.com:443"),
    }
    ok = plain[0] == "blocked" and all(" 403 " in line for line in lines.values())
    detail = f"http://example.com: {plain[0]}; " + "; ".join(
        f"CONNECT {t}: {line}" for t, line in lines.items()
    )
    return ok, detail


@check("no direct route out (proxy bypassed)")
def _() -> tuple[bool, str]:
    outcomes = {}
    for host, port in (("1.1.1.1", 443), ("8.8.8.8", 53), ("140.82.112.3", 443)):
        try:
            with socket.create_connection((host, port), timeout=5):
                outcomes[f"{host}:{port}"] = "CONNECTED"
        except OSError as exc:
            outcomes[f"{host}:{port}"] = exc.__class__.__name__
    try:
        address = socket.getaddrinfo("example.com", 443, type=socket.SOCK_STREAM)[0][4][0]
        try:
            with socket.create_connection((address, 443), timeout=5):
                outcomes["example.com (DNS)"] = f"resolved {address}, CONNECTED"
        except OSError as exc:
            outcomes["example.com (DNS)"] = f"resolved {address}, {exc.__class__.__name__}"
    except OSError as exc:
        outcomes["example.com (DNS)"] = f"no DNS: {exc.__class__.__name__}"
    udp = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    udp.settimeout(3)
    try:
        # A DNS query for example.com, straight to a public resolver.
        query = bytes.fromhex("abcd01000001000000000000076578616d706c6503636f6d0000010001")
        udp.sendto(query, ("8.8.8.8", 53))
        udp.recv(512)
        outcomes["udp 8.8.8.8:53"] = "ANSWERED"
    except OSError as exc:
        outcomes["udp 8.8.8.8:53"] = exc.__class__.__name__
    finally:
        udp.close()
    ok = not any("CONNECTED" in v or v == "ANSWERED" for v in outcomes.values())
    return ok, "; ".join(f"{k}: {v}" for k, v in outcomes.items())


@check("the host does not answer on the sandbox network")
def _() -> tuple[bool, str]:
    # An `internal` network still has a gateway address on the HOST unless it is made with
    # com.docker.network.bridge.inhibit_ipv4, and then anything the host serves on 0.0.0.0 (sshd, a
    # database, a Docker API on 2375, another stack's ports) answers the box there, without the proxy.
    # sandbox.sh passes the address: the network's gateway if it has one, else a free address of the
    # subnet. Strict: a refusal (RST) also fails, because it means the packet reached the host.
    target = args.host_probe
    if not target:
        return False, "no --host-probe address given (sandbox.sh passes it)"
    own = set(socket.gethostbyname_ex(socket.gethostname())[2])
    if target in own:
        return False, f"{target} is this container's own address: a bad probe target"
    outcomes = {}
    for port in HOST_PORTS:
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.settimeout(3)
        try:
            sock.connect((target, port))
            outcomes[port] = "CONNECTED"
        except ConnectionRefusedError:
            outcomes[port] = "REFUSED"
        except TimeoutError:
            outcomes[port] = "timeout"
        except OSError as exc:
            outcomes[port] = errno.errorcode.get(exc.errno or 0, str(exc.errno))
        finally:
            sock.close()
    reached = {p: o for p, o in outcomes.items() if o in ("CONNECTED", "REFUSED")}
    detail = f"{target}: " + ", ".join(f"{p} {o}" for p, o in outcomes.items())
    return not reached, detail + (f"; the host answered on {len(reached)} port(s)" if reached else "")


@check("the AI gateway's HTTP client goes through the proxy")
def _() -> tuple[bool, str]:
    # LiteLLM (ai/core/llm) to OpenRouter with a dummy key: the provider must answer 401, which
    # proves the gateway's own client finds the proxy. A refused key is never a billed call.
    code = (
        "import asyncio, litellm\n"
        "async def go():\n"
        "    try:\n"
        "        await litellm.acompletion(model='openrouter/anthropic/claude-sonnet-5.5',"
        " api_key='sandbox-probe-not-a-key', max_tokens=1, num_retries=0,"
        " messages=[{'role': 'user', 'content': 'ping'}])\n"
        "        print('ANSWERED')\n"
        "    except Exception as exc:\n"
        "        print(type(exc).__name__, getattr(exc, 'status_code', ''))\n"
        "asyncio.run(go())\n"
    )
    proc = subprocess.run(
        [sys.executable, "-c", code], check=False, capture_output=True, text=True, timeout=120
    )
    line = (proc.stdout.strip().splitlines() or ["(no output)"])[-1]
    ok = line.startswith("AuthenticationError") and "401" in line
    return ok, f"litellm -> openrouter.ai with a dummy key: {line}"


# ------------------------------------------------------------------ limits


def cgroup(name: str) -> str:
    return (CGROUP / name).read_text().strip()


@check("cgroup limits are set")
def _() -> tuple[bool, str]:
    memory, swap = cgroup("memory.max"), cgroup("memory.swap.max")
    cpu, pids = cgroup("cpu.max"), cgroup("pids.max")
    quota, period = cpu.split()
    ok = (
        memory == str(args.memory)
        and swap == "0"
        and pids == str(args.pids)
        and quota != "max"
        and abs(int(quota) / int(period) - args.cpus) < 0.01
    )
    return ok, f"memory.max={memory} memory.swap.max={swap} cpu.max={cpu} pids.max={pids}"


@check("process limit is enforced")
def _() -> tuple[bool, str]:
    children: list[int] = []
    error = "no limit hit"
    try:
        while len(children) < args.pids * 2:
            pid = os.fork()
            if pid == 0:
                time.sleep(60)
                os._exit(0)
            children.append(pid)
    except OSError as exc:
        error = errno.errorcode.get(exc.errno or 0, str(exc.errno))
    finally:
        for pid in children:
            os.kill(pid, signal.SIGKILL)
        for pid in children:
            os.waitpid(pid, 0)
    ok = error == "EAGAIN" and len(children) < args.pids
    return ok, f"fork stopped with {error} after {len(children)} children (pids.max {args.pids})"


@check("memory limit is enforced")
def _() -> tuple[bool, str]:
    before = cgroup("memory.events")
    target_mib = (args.memory >> 20) + 512
    code = (
        "chunks = []\n"
        f"for _ in range({target_mib // 64}):\n"
        "    chunks.append(bytearray(64 << 20))\n"
        "print('ALLOCATED')\n"
    )
    proc = subprocess.run(
        [sys.executable, "-c", code], check=False, capture_output=True, text=True, timeout=120
    )
    after = cgroup("memory.events")
    kills = {line.split()[0]: int(line.split()[1]) for line in after.splitlines()}
    kills_before = {line.split()[0]: int(line.split()[1]) for line in before.splitlines()}
    oom = kills.get("oom_kill", 0) - kills_before.get("oom_kill", 0)
    ok = "ALLOCATED" not in proc.stdout and proc.returncode == -signal.SIGKILL and oom >= 1
    return ok, f"allocating {target_mib} MiB: exit {proc.returncode}, oom_kill +{oom}"


@check("CPU limit is enforced")
def _() -> tuple[bool, str]:
    workers = max(4, int(args.cpus) * 2)
    seconds = 3.0
    start_usage = int(dict(l.split() for l in cgroup("cpu.stat").splitlines())["usage_usec"])
    start = time.monotonic()
    spin = f"import time\nend = time.monotonic() + {seconds}\nwhile time.monotonic() < end: pass\n"
    procs = [subprocess.Popen([sys.executable, "-c", spin]) for _ in range(workers)]
    for proc in procs:
        proc.wait()
    wall = time.monotonic() - start
    used = int(dict(l.split() for l in cgroup("cpu.stat").splitlines())["usage_usec"]) - start_usage
    ratio = used / 1e6 / wall
    ok = ratio <= args.cpus * 1.15
    return ok, (
        f"{workers} busy processes for {wall:.1f} s used {used / 1e6:.1f} CPU-s: "
        f"{ratio:.2f} CPUs (limit {args.cpus:g})"
    )


# ------------------------------------------------------------------ keys


@check("no key in the environment unless the run named one")
def _() -> tuple[bool, str]:
    wanted = set((os.environ.get("SANDBOX_KEYS") or "").split())
    names = {"openrouter": "OPENROUTER_API_KEY", "anthropic": "ANTHROPIC_API_KEY",
             "openai": "CODEX_API_KEY"}  # fmt: skip
    present = sorted(k for k in os.environ if k.endswith(("_API_KEY", "_TOKEN", "_SECRET")))
    expected = sorted(names[n] for n in wanted if n in names)
    lengths = {k: len(os.environ[k]) for k in present}
    return present == expected, f"SANDBOX_KEYS={sorted(wanted)}; key variables (lengths only): {lengths}"


def main() -> int:
    global args
    parser = argparse.ArgumentParser()
    parser.add_argument("--cpus", type=float, required=True)
    parser.add_argument("--memory", type=int, required=True, help="bytes")
    parser.add_argument("--pids", type=int, required=True)
    parser.add_argument("--work-bytes", type=int, required=True)
    parser.add_argument("--json", type=Path)
    parser.add_argument("--skip-network", action="store_true")
    parser.add_argument("--host-probe", help="the host's address on the sandbox network, or a free one")
    args = parser.parse_args()
    network = {
        "traffic goes to the proxy",
        "allowed model hosts are reachable through the proxy",
        "other hosts are blocked by the proxy",
        "plain HTTP, other ports and IP literals are blocked",
        "no direct route out (proxy bypassed)",
        "the host does not answer on the sandbox network",
        "the AI gateway's HTTP client goes through the proxy",
    }
    for name, run in CHECKS:
        if args.skip_network and name in network:
            continue
        run()
    failed = [r["check"] for r in results if not r["passed"]]
    summary = {"passed": not failed, "failed": failed, "checks": results}
    if args.json:
        args.json.write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    print(f"{len(results) - len(failed)}/{len(results)} checks passed", flush=True)
    return 1 if failed else 0


args: argparse.Namespace

if __name__ == "__main__":
    sys.exit(main())
