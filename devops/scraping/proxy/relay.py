"""A one-port TCP relay (OPS-09): the crawler's only path to the object store.

SeaweedFS (`weed mini`, compose.yaml's `objectstore`) also listens, with no authentication, on its master
(9333), filer (8888) and gRPC ports. Anything that can reach the `objectstore` container can read and write
every bucket through the filer, and change the S3 identities, without a key. So the crawler is NOT on a
network with `objectstore`: it reaches this relay, which forwards one port (the S3 API, 8333) to it and
nothing else. The S3 API still checks the crawler's own, bucket-scoped key.

The target name is resolved per connection, so an object store that restarts with a new address is found.
One log line per connection (client, bytes, seconds, or the error), never payloads. Standard library only.

    python relay.py --listen-port 8333 --target objectstore:8333
    python relay.py --healthcheck --listen-port 8333
"""

import argparse
import asyncio
import json
import socket
import sys
import time

CONNECT_TIMEOUT = 10.0
IDLE_TIMEOUT = 300.0
MAX_CONNECTIONS = 64


def log(**fields: object) -> None:
    print(json.dumps({"ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), **fields}, sort_keys=True), flush=True)


async def pipe(reader, writer, count: list[int]) -> None:
    try:
        while True:
            data = await asyncio.wait_for(reader.read(65536), IDLE_TIMEOUT)
            if not data:
                break
            count[0] += len(data)
            writer.write(data)
            await writer.drain()
    except (OSError, TimeoutError):
        pass
    finally:
        try:
            writer.close()
        except OSError:
            pass


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--listen", default="0.0.0.0")
    parser.add_argument("--listen-port", type=int, required=True)
    parser.add_argument("--target", help="host:port")
    parser.add_argument("--healthcheck", action="store_true")
    args = parser.parse_args()
    if args.healthcheck:
        try:
            socket.create_connection(("127.0.0.1", args.listen_port), timeout=3).close()
            return 0
        except OSError:
            return 1
    host, _, port_text = (args.target or "").rpartition(":")
    if not host or not port_text.isdigit():
        parser.error("--target host:port")
    port = int(port_text)
    slots = asyncio.Semaphore(MAX_CONNECTIONS)

    async def handle(client_r, client_w) -> None:
        peer = client_w.get_extra_info("peername")
        client, start = (peer[0] if peer else "?"), time.monotonic()
        async with slots:
            try:
                up_r, up_w = await asyncio.wait_for(asyncio.open_connection(host, port), CONNECT_TIMEOUT)
            except (OSError, TimeoutError) as exc:
                log(event="relay", client=client, target=args.target, error=exc.__class__.__name__)
                client_w.close()
                return
            sent, received = [0], [0]
            await asyncio.gather(pipe(client_r, up_w, sent), pipe(up_r, client_w, received))
            log(event="relay", client=client, target=args.target, bytes_up=sent[0], bytes_down=received[0],
                seconds=round(time.monotonic() - start, 3))

    async def serve() -> None:
        server = await asyncio.start_server(handle, args.listen, args.listen_port)
        log(event="start", listen=f"{args.listen}:{args.listen_port}", target=args.target)
        async with server:
            await server.serve_forever()

    try:
        asyncio.run(serve())
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
