"""The evaluation sandbox's only way out (OPS-14): an allow-list HTTPS proxy.

The sandbox container sits on an `internal` compose network with no route to anywhere. This proxy is
the one service on both that network and an outside one. It accepts only

    CONNECT <host>:443

where <host> is, exactly, one of the names in allowlist.txt (the model API hosts). Everything else is
refused with 403 and logged: plain-HTTP requests (GET http://...), other ports, IP literals, other
names, and any allowed name that resolves to a non-public address (loopback, private, link-local:
so a poisoned DNS answer can't turn the proxy against the runner's own network). An allowed name
that does not resolve (after a few tries) or does not answer gets 502: an outage, not a refusal.

It never sees a key: after CONNECT the client speaks TLS straight to the model host through the
tunnel, and this process only copies bytes. It logs one JSON line per connection (client address,
host, port, decision, reason, byte counts, duration), never headers or payloads.

Standard library only, so it runs on the same pinned Python image as the sandbox, with no extra
image to pin and scan.

    python egress_proxy.py --allowlist allowlist.txt [--listen 0.0.0.0] [--port 3128]
    python egress_proxy.py --healthcheck     # exit 0 if the proxy answers on 127.0.0.1:3128
"""

import argparse
import asyncio
import ipaddress
import json
import socket
import sys
import time
from pathlib import Path

ALLOWED_PORT = 443
HEAD_LIMIT = 8192  # bytes of request head accepted before CONNECT is answered
HEAD_TIMEOUT = 10.0  # seconds to send the request head
CONNECT_TIMEOUT = 10.0  # seconds to reach the upstream host
IDLE_TIMEOUT = 600.0  # a tunnel with no traffic either way for this long is closed
MAX_CONNECTIONS = 64
DNS_ATTEMPTS = 3  # tries to resolve an allowed name before answering 502


def log(**fields: object) -> None:
    fields = {"ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), **fields}
    print(json.dumps(fields, sort_keys=True), flush=True)


def load_allowlist(path: Path) -> frozenset[str]:
    names = set()
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.split("#", 1)[0].strip().lower()
        if not line:
            continue
        if any(c in line for c in "*:/ ") or line.endswith("."):
            raise ValueError(f"allowlist: exact host names only, got {raw!r}")
        names.add(line)
    if not names:
        raise ValueError("allowlist: no hosts")
    return frozenset(names)


def parse_connect(head: bytes) -> tuple[str, int] | str:
    """(host, port) for a well-formed CONNECT, else the reason it is refused."""
    try:
        request_line = head.split(b"\r\n", 1)[0].decode("ascii")
    except UnicodeDecodeError:
        return "non-ascii request line"
    parts = request_line.split(" ")
    if len(parts) != 3 or not parts[2].startswith("HTTP/1."):
        return "malformed request line"
    method, target, _ = parts
    if method != "CONNECT":
        return f"method {method[:16]} (only CONNECT)"
    host, sep, port_text = target.rpartition(":")
    if not sep or not port_text.isdigit():
        return "CONNECT target without a port"
    return host.lower().rstrip("."), int(port_text)


class DNSFailure(Exception):
    """The name did not resolve: an outage, answered 502, not a policy refusal (403)."""


async def resolve_public(host: str, port: int) -> tuple[list[str], str | None]:
    """(addresses, None) for `host`, IPv4 first, if all of them are public; else ([], reason).

    IPv4 first: a Docker bridge network usually has no IPv6 route, and a model host that also
    publishes AAAA records must not fail because of it (the caller tries each address in turn).
    Raises DNSFailure when the name does not resolve after DNS_ATTEMPTS tries (Docker's embedded
    DNS forwards to the host's resolver, which can fail for a moment)."""
    loop = asyncio.get_running_loop()
    infos: list = []
    for attempt in range(1, DNS_ATTEMPTS + 1):
        try:
            infos = await loop.getaddrinfo(host, port, type=socket.SOCK_STREAM)
            break
        except OSError as exc:
            if attempt == DNS_ATTEMPTS:
                raise DNSFailure(f"dns: {exc.__class__.__name__} after {attempt} tries") from exc
            await asyncio.sleep(0.5 * attempt)
    addresses = list(dict.fromkeys(info[4][0] for info in infos))
    if not addresses:
        raise DNSFailure("dns: no address")
    for address in addresses:
        if not ipaddress.ip_address(address.split("%", 1)[0]).is_global:
            return [], f"{host} resolves to a non-public address"
    addresses.sort(key=lambda address: ":" in address)  # IPv4 first, order otherwise kept
    return addresses, None


async def open_first(addresses: list[str], port: int):
    """Connect to the first address that answers; raises the last error if none does."""
    last: Exception = OSError("no address")
    for address in addresses:
        try:
            return await asyncio.wait_for(asyncio.open_connection(address, port), CONNECT_TIMEOUT)
        except (OSError, TimeoutError) as exc:
            last = exc
    raise last


async def pipe(reader: asyncio.StreamReader, writer: asyncio.StreamWriter, count: list[int]) -> None:
    try:
        while True:
            data = await asyncio.wait_for(reader.read(65536), IDLE_TIMEOUT)
            if not data:
                break
            count[0] += len(data)
            writer.write(data)
            await writer.drain()
    except (OSError, TimeoutError, asyncio.IncompleteReadError):
        pass
    finally:
        try:
            writer.close()
        except OSError:
            pass


class Proxy:
    def __init__(self, allowlist: frozenset[str]) -> None:
        self.allowlist = allowlist
        self.slots = asyncio.Semaphore(MAX_CONNECTIONS)

    async def handle(self, client_r: asyncio.StreamReader, client_w: asyncio.StreamWriter) -> None:
        peer = client_w.get_extra_info("peername")
        client = peer[0] if peer else "?"
        start = time.monotonic()
        async with self.slots:
            try:
                await self._handle(client, client_r, client_w, start)
            finally:
                client_w.close()

    async def _refuse(self, client_w: asyncio.StreamWriter, **fields: object) -> None:
        log(decision="deny", **fields)
        try:
            client_w.write(
                b"HTTP/1.1 403 Forbidden\r\nContent-Type: text/plain\r\nConnection: close\r\n"
                b"Content-Length: 41\r\n\r\nblocked by the SkillForge sandbox proxy\r\n"
            )
            await client_w.drain()
        except OSError:
            pass

    async def _bad_gateway(self, client_w: asyncio.StreamWriter, **fields: object) -> None:
        log(decision="error", **fields)
        try:
            client_w.write(b"HTTP/1.1 502 Bad Gateway\r\nConnection: close\r\n\r\n")
            await client_w.drain()
        except OSError:
            pass

    async def _handle(self, client: str, client_r, client_w, start: float) -> None:
        try:
            head = await asyncio.wait_for(client_r.readuntil(b"\r\n\r\n"), HEAD_TIMEOUT)
        except (asyncio.IncompleteReadError, asyncio.LimitOverrunError, TimeoutError, OSError):
            await self._refuse(client_w, client=client, reason="no complete request head")
            return
        target = parse_connect(head)
        if isinstance(target, str):
            await self._refuse(client_w, client=client, reason=target)
            return
        host, port = target
        if host not in self.allowlist:
            await self._refuse(client_w, client=client, host=host, port=port, reason="host not allowed")
            return
        if port != ALLOWED_PORT:
            await self._refuse(client_w, client=client, host=host, port=port, reason="port not allowed")
            return
        try:
            addresses, problem = await resolve_public(host, port)
        except DNSFailure as exc:
            await self._bad_gateway(client_w, client=client, host=host, port=port, reason=str(exc))
            return
        if problem:
            await self._refuse(client_w, client=client, host=host, port=port, reason=problem)
            return
        try:
            up_r, up_w = await open_first(addresses, port)
        except (OSError, TimeoutError) as exc:
            await self._bad_gateway(client_w, client=client, host=host, port=port,
                                    reason=f"upstream: {exc.__class__.__name__}")  # fmt: skip
            return
        client_w.write(b"HTTP/1.1 200 Connection established\r\n\r\n")
        await client_w.drain()
        log(decision="allow", client=client, host=host, port=port)
        sent, received = [0], [0]
        await asyncio.gather(pipe(client_r, up_w, sent), pipe(up_r, client_w, received))
        log(decision="closed", client=client, host=host, port=port, bytes_up=sent[0],
            bytes_down=received[0], seconds=round(time.monotonic() - start, 3))  # fmt: skip


async def serve(listen: str, port: int, allowlist: frozenset[str]) -> None:
    proxy = Proxy(allowlist)
    server = await asyncio.start_server(proxy.handle, listen, port, limit=HEAD_LIMIT)
    log(decision="start", listen=f"{listen}:{port}", allowlist=sorted(allowlist))
    async with server:
        await server.serve_forever()


def healthcheck(port: int) -> int:
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=3) as sock:
            sock.sendall(b"CONNECT healthcheck.invalid:443 HTTP/1.1\r\n\r\n")
            return 0 if sock.recv(64).startswith(b"HTTP/1.1 403") else 1
    except OSError:
        return 1


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--allowlist", type=Path, default=Path(__file__).with_name("allowlist.txt"))
    parser.add_argument("--listen", default="0.0.0.0")
    parser.add_argument("--port", type=int, default=3128)
    parser.add_argument("--healthcheck", action="store_true")
    args = parser.parse_args()
    if args.healthcheck:
        return healthcheck(args.port)
    allowlist = load_allowlist(args.allowlist)
    try:
        asyncio.run(serve(args.listen, args.port, allowlist))
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
