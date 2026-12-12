"""The crawler's only way out (OPS-09): an HTTP(S) forward proxy that refuses every non-public address.

The crawler containers sit on `internal` compose networks with no route to anywhere but the proxy, Postgres and
the S3 relay. This proxy is the one scraping service that is also on an outside network. Unlike the evaluation
sandbox's proxy (devops/sandbox/proxy/), it is not an allow-list: the crawler fetches the open web. What it stops
is server-side request forgery: a crawled page (a link, a redirect, a DNS answer) making the crawler reach an
internal service, the host, or a cloud metadata endpoint.

It accepts two kinds of request:

    CONNECT <host>:<port> HTTP/1.1                 HTTPS (httpx tunnels https:// URLs through it)
    GET|HEAD http://<host>[:<port>]/... HTTP/1.1   plain HTTP (httpx sends http:// URLs in absolute form)

and lets one through only if

  - the port is 80 or 443;
  - the host is a name with at least one dot, or an IP literal (a single label such as `postgres` or `api` is a
    compose service name, never a public site);
  - the host is not in denylist.txt or under a name in it (the model API hosts: the crawler has no reason to
    reach them, and holds no key for them);
  - EVERY address the host resolves to is public: not private (10/8, 172.16/12, 192.168/16, fc00::/7), not
    loopback, link-local (169.254/16, where cloud metadata lives, fe80::/10), carrier-grade NAT (100.64/10),
    multicast, reserved or unspecified, also when written as an IPv4-mapped, NAT64, 6to4 or Teredo IPv6
    address, and not in SCRAPING_PROXY_DENY_CIDRS (for the host's own public addresses).

It then connects to one of the addresses it checked, never to a name, so a second DNS answer (rebinding) can't
change where the connection goes. Each redirect hop is a new request to this proxy and is checked again.
Plain-HTTP requests are rewritten to origin form with `Connection: close`, one request per connection, with no
request body (GET and HEAD only: the crawler only reads). Refusals are 403 with the header
`X-SkillForge-Proxy: denied`; a name that does not resolve or an upstream that does not answer is 502.

It logs one JSON line per decision (client address, method, host, port, decision, reason, byte counts), never
paths, query strings, headers or bodies. Standard library only: it runs on the pinned Python image.

    python egress_proxy.py [--denylist denylist.txt] [--listen 0.0.0.0] [--port 3128]
    python egress_proxy.py --healthcheck     # exit 0 if the proxy refuses 127.0.0.1 on 127.0.0.1:3128
"""

import argparse
import asyncio
import ipaddress
import json
import os
import socket
import sys
import time
from pathlib import Path
from urllib.parse import urlsplit

ALLOWED_PORTS = frozenset({80, 443})
FORWARD_METHODS = frozenset({"GET", "HEAD"})
HEAD_LIMIT = 16384  # bytes of request head accepted
HEAD_TIMEOUT = 10.0  # seconds to send the request head
CONNECT_TIMEOUT = 10.0  # seconds to reach the upstream host
IDLE_TIMEOUT = 120.0  # a connection with no traffic either way for this long is closed
MAX_CONNECTIONS = 128
DNS_ATTEMPTS = 2
# Request headers that are about the hop to this proxy, not the request: never forwarded.
HOP_HEADERS = frozenset({b"proxy-connection", b"proxy-authorization", b"connection", b"keep-alive", b"te",
                         b"trailer", b"upgrade"})  # fmt: skip
NAT64 = ipaddress.ip_network("64:ff9b::/96")


def log(**fields: object) -> None:
    fields = {"ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), **fields}
    print(json.dumps(fields, sort_keys=True), flush=True)


def load_denylist(path: Path) -> frozenset[str]:
    names = set()
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.split("#", 1)[0].strip().lower()
        if not line:
            continue
        if any(c in line for c in "*:/ ") or line.endswith(".") or "." not in line:
            raise ValueError(f"denylist: plain domain names only, got {raw!r}")
        names.add(line)
    return frozenset(names)


def parse_cidrs(text: str) -> tuple:
    return tuple(ipaddress.ip_network(part.strip(), strict=False) for part in text.split(",") if part.strip())


def embedded_ipv4(ip):
    """The IPv4 address an IPv6 address carries (mapped, NAT64, 6to4, Teredo client), else the address itself."""
    if ip.version != 6:
        return ip
    if ip.ipv4_mapped is not None:
        return ip.ipv4_mapped
    if ip in NAT64:
        return ipaddress.IPv4Address(int(ip) & 0xFFFFFFFF)
    if ip.sixtofour is not None:
        return ip.sixtofour
    if ip.teredo is not None:
        return ip.teredo[1]
    return ip


def address_problem(address: str, extra_denied: tuple) -> str | None:
    """None if `address` is public and not denied, else why it is refused."""
    try:
        ip = ipaddress.ip_address(address.split("%", 1)[0])
    except ValueError:
        return "not an IP address"
    for candidate in {ip, embedded_ipv4(ip)}:
        if (not candidate.is_global or candidate.is_private or candidate.is_loopback or candidate.is_link_local
                or candidate.is_multicast or candidate.is_reserved or candidate.is_unspecified):
            return "non-public address"
        if any(candidate.version == net.version and candidate in net for net in extra_denied):
            return "address in SCRAPING_PROXY_DENY_CIDRS"
    return None


def host_problem(host: str, denylist: frozenset[str]) -> str | None:
    """Checks on the name alone, before any DNS lookup."""
    if not host or len(host) > 253:
        return "bad host"
    try:
        ipaddress.ip_address(host)
        return None  # an IP literal: checked as an address
    except ValueError:
        pass
    if "." not in host:
        return "single-label host (a service name, not a public site)"
    if any(c not in "abcdefghijklmnopqrstuvwxyz0123456789-._" for c in host):
        return "bad host"
    if any(host == name or host.endswith("." + name) for name in denylist):
        return "host denied (denylist.txt)"
    return None


class DNSFailure(Exception):
    """The name did not resolve: an outage, answered 502, not a policy refusal (403)."""


async def resolve_checked(host: str, port: int, extra_denied: tuple) -> tuple[list[str], str | None]:
    """(addresses, None), IPv4 first, if EVERY address of `host` is allowed; else ([], reason)."""
    loop = asyncio.get_running_loop()
    infos: list = []
    for attempt in range(1, DNS_ATTEMPTS + 1):
        try:
            infos = await loop.getaddrinfo(host, port, type=socket.SOCK_STREAM)
            break
        except OSError as exc:
            if attempt == DNS_ATTEMPTS:
                raise DNSFailure(f"dns: {exc.__class__.__name__}") from exc
            await asyncio.sleep(0.5)
    addresses = list(dict.fromkeys(info[4][0] for info in infos))
    if not addresses:
        raise DNSFailure("dns: no address")
    for address in addresses:
        problem = address_problem(address, extra_denied)
        if problem:
            return [], problem
    addresses.sort(key=lambda address: ":" in address)
    return addresses, None


async def open_first(addresses: list[str], port: int):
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


def parse_head(head: bytes) -> dict | str:
    """The request, or the reason it is refused."""
    try:
        text = head.decode("latin-1")
    except UnicodeDecodeError:
        return "undecodable request head"
    lines = text.split("\r\n")
    parts = lines[0].split(" ")
    if len(parts) != 3 or parts[2] not in ("HTTP/1.0", "HTTP/1.1"):
        return "malformed request line"
    method, target, version = parts
    headers = []
    for line in lines[1:]:
        if not line:
            continue
        name, sep, value = line.partition(":")
        if not sep or not name or name != name.strip():
            return "malformed header"
        headers.append((name.encode("latin-1"), value.strip().encode("latin-1")))
    if method == "CONNECT":
        host, sep, port_text = target.rpartition(":")
        if not sep or not port_text.isdigit():
            return "CONNECT target without a port"
        return {"method": method, "host": host.strip("[]").lower().rstrip("."), "port": int(port_text)}
    if method not in FORWARD_METHODS:
        return f"method {method[:16]} (only CONNECT, GET, HEAD)"
    if not target.lower().startswith("http://"):
        return "plain requests must use an absolute http:// URL"
    try:
        url = urlsplit(target)
        port = url.port or 80
    except ValueError:
        return "bad URL"
    if url.username or url.password:
        return "credentials in the URL"
    for name, value in headers:
        if name.lower() == b"transfer-encoding" or (name.lower() == b"content-length" and value != b"0"):
            return "request body"
    path = (url.path or "/") + (f"?{url.query}" if url.query else "")
    return {"method": method, "host": (url.hostname or "").rstrip("."), "port": port, "path": path,
            "version": version, "headers": headers, "netloc": url.netloc}  # fmt: skip


class Proxy:
    def __init__(self, denylist: frozenset[str], extra_denied: tuple) -> None:
        self.denylist = denylist
        self.extra_denied = extra_denied
        self.slots = asyncio.Semaphore(MAX_CONNECTIONS)

    async def handle(self, client_r: asyncio.StreamReader, client_w: asyncio.StreamWriter) -> None:
        peer = client_w.get_extra_info("peername")
        client = peer[0] if peer else "?"
        async with self.slots:
            try:
                await self._handle(client, client_r, client_w, time.monotonic())
            except Exception as exc:  # noqa: BLE001 - one bad connection must not stop the proxy
                log(decision="error", client=client, reason=f"internal: {exc.__class__.__name__}")
            finally:
                try:
                    client_w.close()
                except OSError:
                    pass

    async def _answer(self, client_w, status: bytes, decision: str, **fields: object) -> None:
        log(decision=decision, **fields)
        body = b"blocked by the SkillForge scraping proxy\r\n" if status.startswith(b"403") else b""
        try:
            client_w.write(b"HTTP/1.1 " + status + b"\r\nContent-Type: text/plain\r\nConnection: close\r\n"
                           + (b"X-SkillForge-Proxy: denied\r\n" if body else b"")
                           + b"Content-Length: " + str(len(body)).encode() + b"\r\n\r\n" + body)  # fmt: skip
            await client_w.drain()
        except OSError:
            pass

    async def _handle(self, client: str, client_r, client_w, start: float) -> None:
        try:
            head = await asyncio.wait_for(client_r.readuntil(b"\r\n\r\n"), HEAD_TIMEOUT)
        except (asyncio.IncompleteReadError, asyncio.LimitOverrunError, TimeoutError, OSError):
            await self._answer(client_w, b"403 Forbidden", "deny", client=client, reason="no complete request head")
            return
        request = parse_head(head)
        if isinstance(request, str):
            await self._answer(client_w, b"403 Forbidden", "deny", client=client, reason=request)
            return
        method, host, port = request["method"], request["host"], request["port"]
        fields = {"client": client, "method": method, "host": host, "port": port}
        if port not in ALLOWED_PORTS:
            await self._answer(client_w, b"403 Forbidden", "deny", **fields, reason="port not allowed")
            return
        problem = host_problem(host, self.denylist)
        if problem:
            await self._answer(client_w, b"403 Forbidden", "deny", **fields, reason=problem)
            return
        try:
            addresses, problem = await resolve_checked(host, port, self.extra_denied)
        except DNSFailure as exc:
            await self._answer(client_w, b"502 Bad Gateway", "error", **fields, reason=str(exc))
            return
        if problem:
            await self._answer(client_w, b"403 Forbidden", "deny", **fields, reason=problem)
            return
        try:
            up_r, up_w = await open_first(addresses, port)
        except (OSError, TimeoutError) as exc:
            await self._answer(client_w, b"502 Bad Gateway", "error", **fields,
                               reason=f"upstream: {exc.__class__.__name__}")  # fmt: skip
            return
        log(decision="allow", **fields)
        sent, received = [0], [0]
        if method == "CONNECT":
            client_w.write(b"HTTP/1.1 200 Connection established\r\n\r\n")
            await client_w.drain()
            await asyncio.gather(pipe(client_r, up_w, sent), pipe(up_r, client_w, received))
        else:
            lines = [f"{method} {request['path']} HTTP/1.1".encode("latin-1")]
            has_host = False
            for name, value in request["headers"]:
                if name.lower() in HOP_HEADERS:
                    continue
                has_host = has_host or name.lower() == b"host"
                lines.append(name + b": " + value)
            if not has_host:
                lines.append(b"Host: " + request["netloc"].encode("latin-1"))
            lines.append(b"Connection: close")
            out = b"\r\n".join(lines) + b"\r\n\r\n"
            sent[0] = len(out)
            up_w.write(out)
            await up_w.drain()
            # One request per connection, no body: nothing more is read from the client.
            await pipe(up_r, client_w, received)
            try:
                up_w.close()
            except OSError:
                pass
        log(decision="closed", **fields, bytes_up=sent[0], bytes_down=received[0],
            seconds=round(time.monotonic() - start, 3))  # fmt: skip


async def serve(listen: str, port: int, denylist: frozenset[str], extra_denied: tuple) -> None:
    proxy = Proxy(denylist, extra_denied)
    server = await asyncio.start_server(proxy.handle, listen, port, limit=HEAD_LIMIT)
    log(decision="start", listen=f"{listen}:{port}", denylist=sorted(denylist),
        deny_cidrs=[str(net) for net in extra_denied], ports=sorted(ALLOWED_PORTS))  # fmt: skip
    async with server:
        await server.serve_forever()


def healthcheck(port: int) -> int:
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=3) as sock:
            sock.sendall(b"CONNECT 127.0.0.1:443 HTTP/1.1\r\n\r\n")
            return 0 if sock.recv(64).startswith(b"HTTP/1.1 403") else 1
    except OSError:
        return 1


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--denylist", type=Path, default=Path(__file__).with_name("denylist.txt"))
    parser.add_argument("--listen", default="0.0.0.0")
    parser.add_argument("--port", type=int, default=3128)
    parser.add_argument("--healthcheck", action="store_true")
    args = parser.parse_args()
    if args.healthcheck:
        return healthcheck(args.port)
    denylist = load_denylist(args.denylist)
    extra_denied = parse_cidrs(os.environ.get("SCRAPING_PROXY_DENY_CIDRS", ""))
    try:
        asyncio.run(serve(args.listen, args.port, denylist, extra_denied))
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
