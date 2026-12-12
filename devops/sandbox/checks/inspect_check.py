"""Isolation checks run on the HOST against a running sandbox container (OPS-14), from `docker inspect`.

isolation_check.py checks what the box can do from inside; this checks how Docker was told to run it,
which the box itself can't see (mount sources, the network's `internal` flag, the configured limits,
what `docker inspect` would show anyone with Docker access). Run by devops/sandbox/sandbox.sh check.

    python inspect_check.py --container NAME --proxy NAME --cpus 2 --memory BYTES --pids 256 \
        --canary-file FILE [--log FILE ...] [--json FILE]
    python inspect_check.py --host-probe-for CONTAINER
        prints the address isolation_check.py --host-probe tries: the host's address on the container's
        (one) network, or, when the network has no gateway (inhibit_ipv4), its highest free address

--canary-file holds a made-up key that sandbox.sh put in the openrouter key file for this check:
it must appear nowhere in `docker inspect` or in the given logs. Standard library only.
"""

import argparse
import ipaddress
import json
import re
import subprocess
import sys
from pathlib import Path

results: list[dict[str, object]] = []


def record(name: str, ok: bool, detail: str) -> None:
    results.append({"check": name, "passed": ok, "detail": detail})
    print(f"{'PASS' if ok else 'FAIL'}  {name}: {detail}", flush=True)


def inspect(kind: str, name: str) -> tuple[dict, str]:
    raw = subprocess.run(
        ["docker", kind, "inspect", name], check=True, capture_output=True, text=True
    ).stdout
    return json.loads(raw)[0], raw


def ipv4_configs(network: dict) -> list[dict]:
    return [cfg for cfg in (network.get("IPAM", {}).get("Config") or []) if ":" not in cfg.get("Subnet", ":")]


def host_probe_address(container: str) -> str:
    """The host's address on the container's network (its gateway), or, when the network has none (made with
    inhibit_ipv4), the highest address of the subnet that no container holds. Docker hands out addresses
    from the bottom, so no container takes it during the check. Either way, nothing may answer there."""
    box, _ = inspect("container", container)
    names = list(box["NetworkSettings"]["Networks"])
    if len(names) != 1:
        raise SystemExit(f"inspect_check: {container} is on {len(names)} networks, expected 1")
    network, _ = inspect("network", names[0])
    configs = ipv4_configs(network)
    if not configs:
        raise SystemExit(f"inspect_check: network {names[0]} has no IPv4 subnet")
    if configs[0].get("Gateway"):
        return configs[0]["Gateway"]
    used = {ep.get("IPv4Address", "").split("/")[0] for ep in (network.get("Containers") or {}).values()}
    subnet = ipaddress.ip_network(configs[0]["Subnet"])
    for step in range(1, 1024):
        candidate = str(subnet.broadcast_address - step)
        if candidate not in used:
            return candidate
    raise SystemExit(f"inspect_check: no free address in {subnet}")


def main() -> int:
    if sys.argv[1:2] == ["--host-probe-for"]:
        if len(sys.argv) != 3:
            raise SystemExit("usage: inspect_check.py --host-probe-for CONTAINER")
        print(host_probe_address(sys.argv[2]))
        return 0
    parser = argparse.ArgumentParser()
    parser.add_argument("--container", required=True)
    parser.add_argument("--proxy", required=True)
    parser.add_argument("--cpus", type=float, required=True)
    parser.add_argument("--memory", type=int, required=True)
    parser.add_argument("--pids", type=int, required=True)
    parser.add_argument("--canary-file", type=Path, required=True)
    parser.add_argument("--log", type=Path, action="append", default=[])
    parser.add_argument("--json", type=Path)
    args = parser.parse_args()

    box, box_raw = inspect("container", args.container)
    proxy, proxy_raw = inspect("container", args.proxy)
    host = box["HostConfig"]

    record(
        "read-only root, not privileged",
        host["ReadonlyRootfs"] is True and host["Privileged"] is False,
        f"ReadonlyRootfs={host['ReadonlyRootfs']} Privileged={host['Privileged']}",
    )
    caps_ok = host.get("CapDrop") == ["ALL"] and not host.get("CapAdd")
    nnp = "no-new-privileges:true" in (host.get("SecurityOpt") or [])
    record(
        "all capabilities dropped, no new privileges, no shared memory",
        caps_ok and nnp and host.get("IpcMode") == "none" and not host.get("Devices"),
        f"CapDrop={host.get('CapDrop')} CapAdd={host.get('CapAdd')} SecurityOpt={host.get('SecurityOpt')} "
        f"IpcMode={host.get('IpcMode')} Devices={host.get('Devices')}",
    )
    record(
        "runs as the sandbox user",
        box["Config"]["User"] == "10001:10001",
        f"User={box['Config']['User']}",
    )
    limits = {
        "Memory": (host["Memory"], args.memory),
        "MemorySwap": (host["MemorySwap"], args.memory),
        "NanoCpus": (host["NanoCpus"], int(args.cpus * 1e9)),
        "PidsLimit": (host["PidsLimit"], args.pids),
    }
    record(
        "CPU, memory (no swap) and process limits configured",
        all(have == want for have, want in limits.values()),
        " ".join(f"{k}={have} (want {want})" for k, (have, want) in limits.items()),
    )

    mounts = box["Mounts"]
    bad = []
    for mount in mounts:
        dest, kind = mount["Destination"], mount["Type"]
        api_file = kind == "bind" and re.fullmatch(r"/run/secrets/[a-z]+_api_key", dest)
        if api_file and not mount["RW"]:
            continue
        if kind == "tmpfs" and dest == "/work":
            continue
        bad.append(f"{kind}:{mount.get('Source', '')}->{dest} rw={mount['RW']}")
    tmpfs = host.get("Tmpfs") or {}
    socket_anywhere = "docker.sock" in box_raw
    record(
        "no host folder, no Docker socket: only read-only key files and the /work tmpfs",
        not bad and list(tmpfs) == ["/work"] and not socket_anywhere and not host.get("Binds"),
        f"mounts={[m['Destination'] for m in mounts]} tmpfs={tmpfs} unexpected={bad or 'none'} "
        f"docker.sock mentioned={socket_anywhere}",
    )
    record(
        "nothing published to the host",
        not host.get("PortBindings") and not box["NetworkSettings"].get("Ports"),
        f"PortBindings={host.get('PortBindings')} Ports={box['NetworkSettings'].get('Ports')}",
    )

    box_networks = sorted(box["NetworkSettings"]["Networks"])
    proxy_networks = sorted(proxy["NetworkSettings"]["Networks"])
    internal = {name: inspect("network", name)[0]["Internal"] for name in box_networks}
    shared = set(box_networks) & set(proxy_networks)
    proxy_out = [n for n in proxy_networks if n not in box_networks]
    proxy_out_internal = {name: inspect("network", name)[0]["Internal"] for name in proxy_out}
    record(
        "sandbox only on an internal network; the proxy is the only bridge out",
        len(box_networks) == 1
        and all(internal.values())
        and shared == set(box_networks)
        and len(proxy_out) == 1
        and not any(proxy_out_internal.values()),
        f"sandbox: {internal} (name: internal); proxy also on: {proxy_out_internal}",
    )
    # `internal` alone still gives the host an address on the bridge (the gateway), where the host answers
    # the box on every port it serves on 0.0.0.0. inhibit_ipv4 leaves the bridge without one.
    host_side = {}
    for name in box_networks:
        network = inspect("network", name)[0]
        host_side[name] = (
            (network.get("Options") or {}).get("com.docker.network.bridge.inhibit_ipv4"),
            [cfg["Gateway"] for cfg in ipv4_configs(network) if cfg.get("Gateway")],
        )
    record(
        "the host has no address on the sandbox network (inhibit_ipv4, no gateway)",
        bool(host_side) and all(inhibit == "true" and not gateways for inhibit, gateways in host_side.values()),
        "; ".join(f"{n}: inhibit_ipv4={i} gateway={g or 'none'}" for n, (i, g) in host_side.items()),
    )

    env = box["Config"]["Env"]
    # Not secrets: SANDBOX_KEYS holds key names; GPG_KEY is the official Python image's public
    # release-signing key fingerprint (set by the base image, the same in every python:* image).
    allowed_names = {"SANDBOX_KEYS", "GPG_KEY"}
    flagged = [e.split("=", 1)[0] for e in env
               if re.search(r"KEY|TOKEN|SECRET|PASSWORD", e.split("=", 1)[0])
               and e.split("=", 1)[0] not in allowed_names]  # fmt: skip
    record(
        "no key in the container's configuration (environment)",
        not flagged,
        f"variables named like secrets: {flagged or 'none'}; SANDBOX_KEYS="
        + next((e.split("=", 1)[1] for e in env if e.startswith("SANDBOX_KEYS=")), "unset"),
    )
    canary = args.canary_file.read_text(encoding="utf-8").strip()
    if len(canary) < 16:
        record("the test key appears nowhere outside the box", False, "canary file too short")
    else:
        places = {"docker inspect (sandbox)": box_raw, "docker inspect (proxy)": proxy_raw}
        for path in args.log:
            places[path.name] = path.read_text(encoding="utf-8", errors="replace")
        leaks = [name for name, text in places.items() if canary in text]
        record(
            "the test key appears nowhere outside the box",
            not leaks,
            f"searched {sorted(places)}: found in {leaks or 'none'}",
        )

    failed = [r["check"] for r in results if not r["passed"]]
    if args.json:
        args.json.write_text(
            json.dumps({"passed": not failed, "failed": failed, "checks": results}, indent=2) + "\n",
            encoding="utf-8",
        )
    print(f"{len(results) - len(failed)}/{len(results)} checks passed", flush=True)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
