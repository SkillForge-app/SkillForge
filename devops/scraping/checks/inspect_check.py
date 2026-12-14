"""Host-side half of the scraping isolation checks (OPS-09): `docker inspect`, run by devops/scraping/scraping.sh.

    python inspect_check.py targets --project P --side crawler|peer   the JSON for isolation_check.py --targets
    python inspect_check.py verify --project P --secrets DIR [--config FILE]
                                                                      the host-side checks (JSON lines, exit 1 on failure)

`verify` checks what the containers ARE, as Docker sees them, next to what isolation_check.py sees from inside:
  - the crawler containers: on the scraping and scraping-data networks only, read-only root file system, uid 10001,
    all capabilities dropped, no-new-privileges, not privileged, the memory/CPU/process limits, no published port,
    no mount but their secret files and the deny-list volume, read-only (so no Docker socket and no host folder),
    SKILLFORGE_DENY_LIST set to the file on that volume;
  - with --config (`docker compose config --format json`): the deny-list volume is mounted by crawler and
    crawler-schedule read-only and by remove-url read-write, and by no other service; remove-url has the database
    secret only, the scraping-data network only, and the same SKILLFORGE_DENY_LIST;
  - the networks: scraping and scraping-data are `internal`, scraping-egress is not; each holds only the services
    it should (scraping-egress: the proxy alone);
  - compose.yaml's services (api, workers, web, redis, objectstore): on none of the scraping networks;
  - the secret values (read from DIR) appear in no container's `docker inspect` and no container's log.
Standard library only; needs `docker` on PATH.
"""

import argparse
import ipaddress
import json
import subprocess
import sys
from pathlib import Path

CRAWLERS = {"crawler", "crawler-schedule"}
MEMBERS = {
    "scraping": {"crawler", "crawler-schedule", "scraping-proxy"},
    "scraping-data": {"crawler", "crawler-schedule", "remove-url", "postgres", "scraping-s3-relay"},
    "scraping-egress": {"scraping-proxy"},
}
INTERNAL = {"scraping": True, "scraping-data": True, "scraping-egress": False}
DENY_VOLUME = "scraping-deny-list"
DENY_DIR = "/var/lib/skillforge/deny"
DENY_LIST = f"{DENY_DIR}/deny-list.txt"
APP_SERVICES = {"api", "worker", "compile-worker", "web", "redis", "objectstore", "migrate", "model-init"}
RESULTS: list[dict] = []


def docker(*args: str) -> str:
    return subprocess.run(["docker", *args], check=True, capture_output=True, text=True, encoding="utf-8").stdout


def containers(project: str) -> list[dict]:
    ids = docker("ps", "-a", "-q", "--filter", f"label=com.docker.compose.project={project}").split()
    return json.loads(docker("inspect", *ids)) if ids else []


def service(c: dict) -> str:
    return c["Config"]["Labels"].get("com.docker.compose.service", "?")


def nets(c: dict, project: str) -> dict[str, dict]:
    """Network name without the project prefix -> its endpoint."""
    prefix = f"{project}_"
    return {name.removeprefix(prefix): ep for name, ep in (c["NetworkSettings"]["Networks"] or {}).items()}


def host_address(project: str, network: str, used: set[str]) -> tuple[str, str] | None:
    """(label, address) where the host is, or would be, on `network`.

    A network with a gateway: the gateway (the host's address on that bridge). An internal network made with
    inhibit_ipv4 has none: then the highest address of its subnet that no container holds (Docker hands out
    addresses from the bottom, so a container started after this, like the crawler run that probes it, does not
    take it). Either way, nothing may answer there from the crawler."""
    info = json.loads(docker("network", "inspect", f"{project}_{network}"))[0]
    configs = [cfg for cfg in (info.get("IPAM", {}).get("Config") or []) if ":" not in cfg.get("Subnet", ":")]
    if not configs:
        return None
    if configs[0].get("Gateway"):
        return f"{network} gateway", configs[0]["Gateway"]
    subnet = ipaddress.ip_network(configs[0]["Subnet"])
    free = next(str(subnet.broadcast_address - i) for i in range(1, 256) if str(subnet.broadcast_address - i) not in used)
    return f"{network} (no gateway; a free address)", free


def running(c: dict) -> bool:
    return c["State"]["Running"]


def targets(project: str, side: str) -> dict:
    all_c = containers(project)
    out: dict[str, list] = {"direct": [], "gateways": [], "control": []}
    if side == "crawler":
        # Everything on compose.yaml's default network, by its default-network address, on its service port (or a
        # port it does not listen on: a refusal would still mean the packet arrived, which fails the check).
        ports = {"api": 8000, "web": 3000, "redis": 6379, "objectstore": 9333, "postgres": 5432,
                 "scraping-api-standin": 8000, "scraping-s3-relay": 8333, "worker": 8000, "compile-worker": 8000}
        for c in all_c:
            ep = nets(c, project).get("default")
            if running(c) and ep and ep.get("IPAddress"):
                svc = service(c)
                out["direct"].append([f"{svc} on the default network", ep["IPAddress"], ports.get(svc, 80)])
                if svc == "objectstore":
                    out["direct"].append(["objectstore S3 port on the default network", ep["IPAddress"], 8333])
                    out["direct"].append(["objectstore filer on the default network", ep["IPAddress"], 8888])
        used = {ep.get("IPAddress") for c in all_c for ep in nets(c, project).values() if ep.get("IPAddress")}
        for network in ("default", "scraping", "scraping-data", "scraping-egress"):
            found = host_address(project, network, used)
            if found:
                out["gateways"].append(list(found))
    else:
        for c in all_c:
            svc = service(c)
            if not running(c):
                continue
            for network, ep in nets(c, project).items():
                if network.startswith("scraping") and svc in CRAWLERS | {"scraping-proxy"} and ep.get("IPAddress"):
                    port = 3128 if svc == "scraping-proxy" else 8000
                    out["direct"].append([f"{svc} on {network}", ep["IPAddress"], port])
            if svc in ("redis", "postgres"):
                out["control"].append([svc, svc, 6379 if svc == "redis" else 5432])
    return out


def record(group: str, check: str, ok: bool, detail: str = "") -> None:
    line = {"group": group, "check": check, "ok": bool(ok), "detail": detail}
    RESULTS.append(line)
    print(json.dumps(line, sort_keys=True), flush=True)


def config_checks(config: dict) -> None:
    """The compose model: who mounts the deny-list volume and how, and what remove-url gets."""
    services = config.get("services", {})
    mounts = {}
    for name, svc in services.items():
        for volume in svc.get("volumes") or []:
            if volume.get("type") == "volume" and volume.get("source") == DENY_VOLUME:
                mounts[name] = ("ro" if volume.get("read_only") else "rw", volume.get("target"))
    expected = {"crawler": ("ro", DENY_DIR), "crawler-schedule": ("ro", DENY_DIR), "remove-url": ("rw", DENY_DIR)}
    record("config", "deny-list volume: crawler and crawler-schedule read-only, remove-url read-write, no one else",
           mounts == expected, json.dumps(mounts, sort_keys=True))
    remove = services.get("remove-url", {})
    env = remove.get("environment") or {}
    record("config", "remove-url: SKILLFORGE_DENY_LIST is the crawler's file", env.get("SKILLFORGE_DENY_LIST") == DENY_LIST,
           str(env.get("SKILLFORGE_DENY_LIST")))
    for name in ("crawler", "crawler-schedule"):
        value = (services.get(name, {}).get("environment") or {}).get("SKILLFORGE_DENY_LIST")
        record("config", f"{name}: SKILLFORGE_DENY_LIST is set to the same file", value == DENY_LIST, str(value))
    sources = sorted(item.get("source") for item in remove.get("secrets") or [])
    record("config", "remove-url: the database secret only (no S3 key)", sources == ["scraping_db_password"]
           and env.get("SCRAPING_S3") == "none", f"secrets={sources} SCRAPING_S3={env.get('SCRAPING_S3')}")
    networks = sorted(remove.get("networks") or {})
    record("config", "remove-url: the scraping-data network only (no proxy, no internet)", networks == ["scraping-data"],
           ", ".join(networks))
    record("config", "remove-url: read-only root, uid 10001",
           remove.get("read_only") is True and remove.get("user") == "10001:10001",
           f"read_only={remove.get('read_only')} user={remove.get('user')}")


def verify(project: str, input_dir: Path, config: dict | None = None) -> int:
    if config is not None:
        config_checks(config)
    all_c = containers(project)
    by_service: dict[str, list[dict]] = {}
    for c in all_c:
        by_service.setdefault(service(c), []).append(c)

    for svc in sorted(CRAWLERS):
        found = by_service.get(svc, [])
        record("inspect", f"{svc}: a container exists", bool(found), f"{len(found)} container(s)")
        for c in found:
            host, name = c["HostConfig"], c["Name"].lstrip("/")
            joined = set(nets(c, project))
            record("inspect", f"{name}: networks are scraping and scraping-data only",
                   joined == {"scraping", "scraping-data"}, ", ".join(sorted(joined)))
            record("inspect", f"{name}: read-only root, uid 10001, not privileged",
                   host["ReadonlyRootfs"] and c["Config"]["User"] == "10001:10001" and not host["Privileged"],
                   f"ReadonlyRootfs={host['ReadonlyRootfs']} User={c['Config']['User']} Privileged={host['Privileged']}")
            record("inspect", f"{name}: all capabilities dropped, no-new-privileges",
                   "ALL" in (host.get("CapDrop") or []) and not host.get("CapAdd")
                   and "no-new-privileges:true" in (host.get("SecurityOpt") or []),
                   f"CapDrop={host.get('CapDrop')} CapAdd={host.get('CapAdd')} SecurityOpt={host.get('SecurityOpt')}")
            record("inspect", f"{name}: 1 GiB memory (no swap), 1 CPU, 128 processes",
                   host["Memory"] == 1024 ** 3 and host["MemorySwap"] == 1024 ** 3 and host["NanoCpus"] == 10 ** 9
                   and host["PidsLimit"] == 128,
                   f"Memory={host['Memory']} MemorySwap={host['MemorySwap']} NanoCpus={host['NanoCpus']} "
                   f"PidsLimit={host['PidsLimit']}")  # fmt: skip
            published = {k: v for k, v in (host.get("PortBindings") or {}).items() if v}
            record("inspect", f"{name}: no published port", not published, json.dumps(published) if published else "none")
            mounts = [(m["Type"], m["Destination"]) for m in c["Mounts"]]
            run_mounts = [m for m in mounts if m[0] == "bind" and m[1].startswith("/run/secrets/")]
            deny = [m for m in c["Mounts"] if m["Type"] == "volume" and m["Destination"] == DENY_DIR]
            bad = [m for m in mounts if m not in run_mounts and m != ("volume", DENY_DIR)]
            record("inspect", f"{name}: no mount but its 3 secret files and the deny-list volume (no Docker socket, "
                   "no host folder)", not bad and len(run_mounts) == 3 and len(deny) == 1,
                   ", ".join(d for _, d in mounts))  # fmt: skip
            record("inspect", f"{name}: the deny-list volume {project}_{DENY_VOLUME} is mounted read-only",
                   len(deny) == 1 and deny[0].get("Name") == f"{project}_{DENY_VOLUME}" and deny[0].get("RW") is False,
                   json.dumps([{k: m.get(k) for k in ("Name", "Destination", "RW")} for m in deny]))
            env = dict(item.split("=", 1) for item in c["Config"]["Env"] if "=" in item)
            record("inspect", f"{name}: SKILLFORGE_DENY_LIST={DENY_LIST}", env.get("SKILLFORGE_DENY_LIST") == DENY_LIST,
                   env.get("SKILLFORGE_DENY_LIST", "not set"))

    for network, expected in MEMBERS.items():
        info = json.loads(docker("network", "inspect", f"{project}_{network}"))[0]
        record("inspect", f"network {network}: internal={INTERNAL[network]}", info["Internal"] == INTERNAL[network],
               f"Internal={info['Internal']}")
        if INTERNAL[network]:
            inhibit = (info.get("Options") or {}).get("com.docker.network.bridge.inhibit_ipv4")
            gateways = [cfg.get("Gateway") for cfg in (info.get("IPAM", {}).get("Config") or []) if cfg.get("Gateway")]
            record("inspect", f"network {network}: the host has no address on it (inhibit_ipv4, no gateway)",
                   inhibit == "true" and not gateways, f"inhibit_ipv4={inhibit} gateways={gateways or 'none'}")
        members = {service(c) for c in all_c if network in nets(c, project)}
        record("inspect", f"network {network}: only {', '.join(sorted(expected))}", members <= expected,
               ", ".join(sorted(members)))

    for svc in sorted(APP_SERVICES):
        for c in by_service.get(svc, []):
            joined = sorted(n for n in nets(c, project) if n.startswith("scraping"))
            record("inspect", f"{c['Name'].lstrip('/')}: on no scraping network", not joined,
                   ", ".join(joined) or "none")

    values = []
    for path in sorted(input_dir.glob("scraping_*")):
        value = path.read_text(encoding="utf-8").strip()
        if value:
            values.append((path.name, value))
    record("secrets", "the crawler's 3 secret files are there", len(values) == 3, " / ".join(n for n, _ in values))
    dump = docker("inspect", *[c["Id"] for c in all_c]) if all_c else ""
    logs = ""
    for c in all_c:
        done = subprocess.run(["docker", "logs", c["Id"]], capture_output=True, text=True, encoding="utf-8",
                              errors="replace")  # fmt: skip
        logs += done.stdout + done.stderr
    for name, value in values:
        record("secrets", f"{name}: in no container's docker inspect", value not in dump, f"{len(all_c)} containers")
        record("secrets", f"{name}: in no container's log", value not in logs, f"{len(all_c)} containers")

    failed = [r for r in RESULTS if not r["ok"]]
    print(json.dumps({"summary": True, "mode": "inspect", "checks": len(RESULTS), "failed": len(failed)}), flush=True)
    return 1 if failed else 0


def main() -> int:
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="command", required=True)
    t = sub.add_parser("targets")
    t.add_argument("--project", required=True)
    t.add_argument("--side", choices=["crawler", "peer"], required=True)
    v = sub.add_parser("verify")
    v.add_argument("--project", required=True)
    v.add_argument("--secrets", dest="input_dir", metavar="SECRETS", type=Path, required=True)
    v.add_argument("--config", type=Path, help="`docker compose config --format json` of the project")
    args = parser.parse_args()
    if args.command == "targets":
        print(json.dumps(targets(args.project, args.side)))
        return 0
    config = json.loads(args.config.read_text(encoding="utf-8")) if args.config else None
    return verify(args.project, args.input_dir, config)


if __name__ == "__main__":
    sys.exit(main())
