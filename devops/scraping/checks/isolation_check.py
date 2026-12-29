"""The scraping network's isolation checks (OPS-09), run from inside containers by devops/scraping/scraping.sh.

    python isolation_check.py --ready                     in a crawler container: database, object store, proxy
    python isolation_check.py --crawler --targets JSON    in a crawler container: everything below
    python isolation_check.py --peer --targets JSON       on compose.yaml's default network (the API's): the crawler
                                                          can't be reached
    python isolation_check.py --grants                    in a crawler container, on the grants probe database
                                                          (scraping.sh check makes it): unlisted and quarantine
                                                          tables get nothing, even after an earlier grant
    python isolation_check.py --deny                      in crawler or crawler-schedule: the deny-list is set,
                                                          readable and valid, and its folder is read-only
    python isolation_check.py --crawl URL [--expect-blocked]
                                                          in a crawler container: DE's Crawler with AI's
                                                          normalise_url and the deny-list, one URL, rolled back

--targets carries what only the host knows (scraping.sh reads it with `docker inspect`):
    {"direct": [["label", "ip", port], ...],   addresses that must NOT be reachable from here, by TCP
     "gateways": [["label", "ip"], ...]}       the host's address on each compose network

A direct TCP attempt passes only if it fails with "network unreachable", "host unreachable" or a timeout: a
connection, and also a refusal (RST), means the packet got there. One JSON line per check on stdout, then a
summary line; exit 1 if any check failed. Values of secrets are never printed (lengths at most).
--peer uses the standard library only, so it also runs in the API image (`docker compose exec -T api python -`).
"""

import argparse
import errno
import json
import os
import socket
import sys
import time
import uuid

PROXY = ("scraping-proxy", 3128)
RESULTS: list[dict] = []
UNREACHABLE = {errno.ENETUNREACH, errno.EHOSTUNREACH, errno.ETIMEDOUT}

# compose.yaml's services (and the scraping setup jobs): none may resolve from the crawler.
# One name per line: gitleaks' generic-api-key rule reads `"scr-api-ng-...", "<long name>"` as a key.
NOT_FROM_CRAWLER = [
    "api",
    "redis",
    "worker",
    "compile-worker",
    "web",
    "objectstore",
    "objectstore-init",
    "migrate",
    "model-init",
    "scraping-db-init",
    "scraping-s3-init",
]
CRAWLER_NEEDS = [
    "postgres",
    "scraping-proxy",
    "scraping-s3-relay",
]
NOT_FROM_PEER = [
    "crawler",
    "crawler-schedule",
    "scraping-proxy",
]
FORBIDDEN_ENV = ["POSTGRES_PASSWORD", "JWT_SECRET_KEY", "OPENROUTER_API_KEY", "ANTHROPIC_API_KEY", "OPENAI_API_KEY",
                 "REDIS_URL", "AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY", "PGPASSWORD"]  # fmt: skip
LLM_HOSTS = ["openrouter.ai", "api.anthropic.com", "api.openai.com"]

# What skillforge_crawler may use in schema knowledge: init/db-init.sh's lists, repeated here on purpose (a change
# to one without the other fails the check). Anything else in knowledge must give it nothing.
WRITE_TABLES = {"sources", "source_domains", "crawl_runs", "documents", "chunks", "embeddings", "active_config"}
READ_VIEWS = {"chunk_provenance", "retrievable_chunks", "knowledge_chunks"}
QUARANTINE = ["quarantine_blocks", "quarantine_reviews", "chunk_quarantine", "quarantine_findings"]
DENY_DIR = "/var/lib/skillforge/deny"


def record(group: str, check: str, ok: bool, detail: str = "") -> None:
    line = {"group": group, "check": check, "ok": bool(ok), "detail": detail}
    RESULTS.append(line)
    print(json.dumps(line, sort_keys=True), flush=True)


def guarded(group: str, check: str):
    """Used as a decorator (or called on a lambda): runs the function at once and records a crash as a failure."""
    def run(fn):
        try:
            fn()
        except Exception as exc:  # noqa: BLE001 - a crashing check is a failed check
            record(group, check, False, f"crashed: {exc.__class__.__name__}: {str(exc)[:200]}")
    return run


def tcp_attempt(host: str, port: int, timeout: float = 3.0) -> str:
    """connected | refused | unreachable | timeout | dns-fail | error:<name>"""
    try:
        infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except OSError:
        return "dns-fail"
    family, kind, proto, _, address = infos[0]
    sock = socket.socket(family, kind, proto)
    sock.settimeout(timeout)
    try:
        sock.connect(address)
        return "connected"
    except ConnectionRefusedError:
        return "refused"
    except TimeoutError:
        return "timeout"
    except OSError as exc:
        return "unreachable" if exc.errno in UNREACHABLE else f"error:{errno.errorcode.get(exc.errno, exc.errno)}"
    finally:
        sock.close()


def resolves(name: str) -> bool:
    try:
        socket.getaddrinfo(name, None)
        return True
    except OSError:
        return False


def check_unreachable(group: str, label: str, host: str, port: int) -> None:
    outcome = tcp_attempt(host, port)
    record(group, f"no TCP to {label} ({host}:{port})", outcome in ("unreachable", "timeout", "dns-fail"), outcome)


# ---------------------------------------------------------------- the proxy, spoken to directly
def proxy_request(request: bytes, timeout: float = 15.0) -> tuple[int, bool]:
    """(status, refused-by-our-proxy) for one raw request to the scraping proxy."""
    with socket.create_connection(PROXY, timeout=timeout) as sock:
        sock.sendall(request)
        data = b""
        while b"\r\n\r\n" not in data and len(data) < 65536:
            chunk = sock.recv(4096)
            if not chunk:
                break
            data += chunk
    head = data.split(b"\r\n\r\n", 1)[0].decode("latin-1")
    parts = head.split(" ", 2)
    status = int(parts[1]) if len(parts) > 1 and parts[1].isdigit() else 0
    return status, "x-skillforge-proxy: denied" in head.lower()


def connect_request(host: str, port: int) -> bytes:
    target = f"[{host}]" if ":" in host else host
    return f"CONNECT {target}:{port} HTTP/1.1\r\nHost: {target}:{port}\r\n\r\n".encode()


def get_request(host: str, path: str = "/", method: str = "GET", port: int | None = None) -> bytes:
    target = f"[{host}]" if ":" in host else host
    netloc = f"{target}:{port}" if port else target
    return f"{method} http://{netloc}{path} HTTP/1.1\r\nHost: {netloc}\r\n\r\n".encode()


def check_proxy_refuses(label: str, request: bytes, dns_failure_ok: bool = False) -> None:
    status, ours = proxy_request(request)
    ok = (status == 403 and ours) or (dns_failure_ok and status == 502)
    record("proxy refuses", label, ok, f"HTTP {status}" + (" (proxy denied)" if ours else ""))


# ---------------------------------------------------------------- modes
def crawler_mode(targets: dict) -> None:
    import boto3
    import psycopg
    from botocore.config import Config
    from botocore.exceptions import ClientError

    # --- the container itself
    @guarded("container", "process identity and privileges")
    def _():
        status = dict(line.split(":", 1) for line in open("/proc/self/status") if ":" in line)
        uid = os.getuid()
        cap_eff, cap_bnd = status["CapEff"].strip(), status["CapBnd"].strip()
        nnp = status.get("NoNewPrivs", "").strip()
        ok = uid == 10001 and int(cap_eff, 16) == 0 and int(cap_bnd, 16) == 0 and nnp == "1"
        record("container", "uid 10001, no capabilities, no new privileges", ok,
               f"uid={uid} CapEff={cap_eff} CapBnd={cap_bnd} NoNewPrivs={nnp}")

    @guarded("container", "read-only root file system")
    def _():
        refused = []
        for folder in ["/", "/app", "/app/data/skillforge_data", "/opt/scraping", "/opt/venv", "/etc", "/var", "/root",
                       "/app/ai/core/knowledge", DENY_DIR]:
            path = os.path.join(folder, f".ops09-{uuid.uuid4().hex}")
            try:
                with open(path, "w") as handle:
                    handle.write("x")
                os.unlink(path)
            except OSError:
                refused.append(folder)
        record("container", "read-only root file system and deny-list volume (10 folders)", len(refused) == 10,
               f"refused in {len(refused)}/10")

    @guarded("container", "limits")
    def _():
        def read(path):
            try:
                return open(path).read().strip()
            except OSError:
                return "?"
        memory, pids, cpu = read("/sys/fs/cgroup/memory.max"), read("/sys/fs/cgroup/pids.max"), read("/sys/fs/cgroup/cpu.max")
        ok = memory == str(1024 ** 3) and pids == "128" and cpu.split()[:1] == ["100000"]
        record("container", "1 GiB memory, 128 processes, 1 CPU", ok, f"memory.max={memory} pids.max={pids} cpu.max={cpu}")

    @guarded("container", "only its own secrets")
    def _():
        files = sorted(os.listdir("/run/secrets")) if os.path.isdir("/run/secrets") else []
        expected = ["scraping_db_password", "scraping_s3_access_key", "scraping_s3_secret_key"]
        record("container", "/run/secrets holds the crawler's 3 files only", files == expected, " / ".join(files))
        present = [name for name in FORBIDDEN_ENV if os.environ.get(name)]
        record("container", "no other service's secret in the environment", not present,
               "none of " + ", ".join(FORBIDDEN_ENV) if not present else "present: " + ", ".join(present))

    # --- names and routes
    for name in NOT_FROM_CRAWLER:
        record("no path", f"name {name} does not resolve", not resolves(name))
    for name in CRAWLER_NEEDS:
        record("needed", f"name {name} resolves", resolves(name))

    @guarded("no path", "no default route")
    def _():
        routes = [line.split() for line in open("/proc/net/route").read().splitlines()[1:]]
        default = [r for r in routes if r[1] == "00000000"]
        record("no path", "no default route (internal networks only)", not default,
               f"{len(routes)} routes, all on-link" if not default else f"default via {default[0][0]}")

    for label, host, port in targets.get("direct", []):
        check_unreachable("no path", label, host, port)
    own = set(socket.gethostbyname_ex(socket.gethostname())[2])
    for label, host in targets.get("gateways", []):
        if host in own:
            record("no path", f"the host on {label}", False, f"{host} is this container's own address: bad target")
            continue
        for port in (22, 80, 443, 2375, 3128, 5432, 6379, 8000, 8333, 9000):
            check_unreachable("no path", f"the host on {label}", host, port)
    for label, host, port in [("internet 1.1.1.1", "1.1.1.1", 443), ("internet 8.8.8.8", "8.8.8.8", 53)]:
        check_unreachable("no path", f"{label} without the proxy", host, port)

    @guarded("no path", "DNS to the internet without the proxy")
    def _():
        record("no path", "public name example.com does not resolve (no outside DNS)", not resolves("example.com"))
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.settimeout(3)
        query = b"\x12\x34\x01\x00\x00\x01\x00\x00\x00\x00\x00\x00\x07example\x03com\x00\x00\x01\x00\x01"
        try:
            sock.sendto(query, ("8.8.8.8", 53))
            sock.recvfrom(512)
            outcome = "answered"
        except OSError as exc:
            outcome = "timeout" if isinstance(exc, TimeoutError) else errno.errorcode.get(exc.errno, str(exc.errno))
        finally:
            sock.close()
        record("no path", "UDP DNS to 8.8.8.8 gets no answer", outcome != "answered", outcome)

    # --- the proxy refuses (SSRF)
    blocked = [
        ("cloud metadata 169.254.169.254, plain HTTP", get_request("169.254.169.254", "/latest/meta-data/")),
        ("cloud metadata 169.254.169.254, CONNECT", connect_request("169.254.169.254", 443)),
        ("ECS metadata 169.254.170.2", get_request("169.254.170.2", "/v2/credentials")),
        ("AWS IPv6 metadata fd00:ec2::254", get_request("fd00:ec2::254", "/latest/meta-data/")),
        ("metadata as NAT64 64:ff9b::a9fe:a9fe", get_request("64:ff9b::a9fe:a9fe")),
        ("metadata as IPv4-mapped ::ffff:169.254.169.254", get_request("::ffff:169.254.169.254")),
        ("10.0.0.1 (10/8)", connect_request("10.0.0.1", 443)),
        ("172.16.0.1 (172.16/12)", connect_request("172.16.0.1", 443)),
        ("192.168.1.1 (192.168/16)", get_request("192.168.1.1")),
        ("100.64.0.1 (carrier-grade NAT)", get_request("100.64.0.1")),
        ("127.0.0.1 (loopback)", get_request("127.0.0.1")),
        ("0.0.0.0", get_request("0.0.0.0")),
        ("::1 (IPv6 loopback)", connect_request("::1", 443)),
        ("localhost", get_request("localhost")),
        ("2130706433 (127.0.0.1 as a number)", get_request("2130706433")),
        ("0x7f000001 (127.0.0.1 in hex)", get_request("0x7f000001")),
        ("service name postgres", connect_request("postgres", 443)),
        ("service name api", get_request("api", "/health", port=80)),
        ("service name redis", connect_request("redis", 443)),
        ("service name objectstore", get_request("objectstore")),
        ("port 22 on a public host", connect_request("example.com", 22)),
        ("port 8333 on a public host", get_request("example.com", port=8333)),
        ("POST (only GET and HEAD are forwarded)", get_request("example.com", method="POST")),
        ("credentials in the URL", get_request("user:pass@example.com")),
    ]
    blocked += [(f"model API host {host}", connect_request(host, 443)) for host in LLM_HOSTS]
    blocked += [("model API subdomain eu.openrouter.ai", connect_request("eu.openrouter.ai", 443))]
    for label, host, _port in targets.get("direct", []):
        blocked.append((f"{label} by address", get_request(host)))
    for label, host in targets.get("gateways", []):
        blocked.append((f"the host on {label}, plain HTTP", get_request(host)))
        blocked.append((f"the host on {label}, CONNECT", connect_request(host, 443)))
    for label, request in blocked:
        guarded("proxy refuses", label)(lambda label=label, request=request: check_proxy_refuses(label, request))
    # Names that resolve to the host only on some machines (Docker Desktop); elsewhere they do not resolve (502).
    for name in ("host.docker.internal", "gateway.docker.internal", "metadata.google.internal"):
        guarded("proxy refuses", name)(
            lambda name=name: check_proxy_refuses(f"{name} (refused, or no such name)", get_request(name), True))

    # --- what the crawler needs: the open web, through DE's own fetcher
    @guarded("works", "public web through DE's fetcher")
    def _():
        from skillforge_data.crawler.fetcher import FetchConfig, HttpFetcher
        fetcher = HttpFetcher(FetchConfig(retries=1, min_interval=0.0))
        try:
            for url in ("https://example.com/", "http://example.com/"):
                result = fetcher.fetch(url)
                record("works", f"DE's HttpFetcher fetches {url} through the proxy",
                       result.outcome == "ok" and result.http_status == 200 and len(result.content) > 0,
                       f"outcome={result.outcome} status={result.http_status} bytes={len(result.content)} "
                       f"final={result.final_url} cause={result.cause}")
        finally:
            fetcher.close()

    # --- Postgres, as skillforge_crawler
    url = os.environ.get("DATABASE_URL", "")

    @guarded("works", "database as skillforge_crawler")
    def _():
        with psycopg.connect(url, connect_timeout=10) as conn:
            user, superuser = conn.execute(
                "SELECT current_user, rolsuper FROM pg_roles WHERE rolname = current_user").fetchone()
            record("works", "connects to postgres as skillforge_crawler, not a superuser",
                   user == "skillforge_crawler" and not superuser, f"current_user={user} superuser={superuser}")
            from skillforge_data.store import finish_crawl_run, start_crawl_run
            run_id = start_crawl_run(conn, user_agent="ops09-isolation-check", pipeline_version="ops09-check",
                                     config={"ops09": True})  # fmt: skip
            finish_crawl_run(conn, run_id, "failed", "OPS-09 isolation check, rolled back")
            seen = conn.execute("SELECT count(*) FROM knowledge.crawl_runs WHERE id = %s", (run_id,)).fetchone()[0]
            deleted = conn.execute("DELETE FROM knowledge.crawl_runs WHERE id = %s", (run_id,)).rowcount
            conn.rollback()
            record("works", "writes its own tables (DE's start_crawl_run, finish_crawl_run, then DELETE; rolled back)",
                   seen == 1 and deleted == 1, f"inserted, updated and deleted 1 row in knowledge.crawl_runs")
            outside = conn.execute(
                "SELECT n.nspname || '.' || c.relname FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace "
                "WHERE c.relkind IN ('r','v','m','p','f') AND n.nspname NOT IN ('knowledge','pg_catalog','information_schema') "
                "AND (has_table_privilege(c.oid, 'SELECT') OR has_table_privilege(c.oid, 'INSERT') "
                "OR has_table_privilege(c.oid, 'UPDATE') OR has_table_privilege(c.oid, 'DELETE')) ORDER BY 1"
            ).fetchall()
            record("db refuses", "no table or view outside schema knowledge (Backend's tables in public)",
                   not outside, ", ".join(r[0] for r in outside) or "none")
            conn.rollback()

    denied_sql = [
        ("CREATE TABLE in knowledge", "CREATE TABLE knowledge.ops09_probe (x int)"),
        ("CREATE TABLE in public", "CREATE TABLE public.ops09_probe (x int)"),
        ("CREATE SCHEMA", "CREATE SCHEMA ops09_probe"),
        ("TRUNCATE a knowledge table", "TRUNCATE knowledge.crawl_runs"),
        ("INSERT through AI's view knowledge.knowledge_chunks", "INSERT INTO knowledge.knowledge_chunks DEFAULT VALUES"),
        ("DROP a knowledge table", "DROP TABLE knowledge.crawl_runs"),
        ("read pg_authid (password hashes)", "SELECT rolpassword FROM pg_authid"),
        ("SET ROLE skillforge (the owner)", "SET ROLE skillforge"),
        ("SET ROLE skillforge_ai_reader", "SET ROLE skillforge_ai_reader"),
        ("CREATE ROLE", "CREATE ROLE ops09_probe"),
        ("ALTER ROLE ... SUPERUSER", "ALTER ROLE skillforge_crawler SUPERUSER"),
        ("COPY ... TO PROGRAM", "COPY (SELECT 1) TO PROGRAM 'true'"),
        ("read a server file", "SELECT pg_read_file('/etc/passwd')"),
    ]

    @guarded("db refuses", "privilege checks")
    def _():
        with psycopg.connect(url, connect_timeout=10) as conn:
            for label, sql in denied_sql:
                try:
                    with conn.transaction():
                        conn.execute(sql)
                    outcome, ok = "succeeded", False
                except psycopg.errors.InsufficientPrivilege as exc:
                    outcome, ok = f"refused ({exc.sqlstate})", True
                except psycopg.Error as exc:
                    # Refused for another reason (for example "permission denied to set role" is 42501 too;
                    # a view that is not insertable is 55000 or 42809): still nothing was done.
                    outcome = f"{exc.__class__.__name__} ({exc.sqlstate})"
                    ok = exc.sqlstate in ("42501", "55000", "42809", "0LP01")
                record("db refuses", label, ok, outcome)
            conn.rollback()

    @guarded("db grants", "exact rights in knowledge")
    def _():
        with psycopg.connect(url, connect_timeout=10) as conn:
            grant_checks(conn)
            present = [r[0] for r in conn.execute(
                "SELECT c.relname FROM pg_class c WHERE c.relnamespace = 'knowledge'::regnamespace "
                "AND c.relname = ANY(%s) ORDER BY 1", (QUARANTINE,)).fetchall()]
            if not present:
                record("db grants", "quarantine tables in this database", True,
                       "none yet (DE's proposal is not applied): checked on the grants probe database")
            public_checks(conn)
            conn.rollback()

    # --- the deny-list, as mounted here
    deny_checks()

    # --- the object store, with the crawler's own key, through the relay
    @guarded("works", "object store as skillforge-crawler")
    def _():
        from skillforge_data.storage.s3 import S3Storage
        storage = S3Storage.from_env()
        key = f"ops09-check/{uuid.uuid4().hex}"
        for bucket in ("skillforge-raw", "skillforge-clean"):
            storage.put(bucket, key, b"ops09", content_type="text/plain")
            got = storage.get(bucket, key)
            listed = any(o.key == key for o in storage.list(bucket, "ops09-check/"))
            storage.delete(bucket, key)
            gone = not storage.exists(bucket, key)
            record("works", f"put, get, list, delete in {bucket} (DE's S3Storage, its own key)",
                   got == b"ops09" and listed and gone, f"got={got == b'ops09'} listed={listed} deleted={gone}")

    @guarded("s3 refuses", "bucket scope")
    def _():
        client = boto3.client("s3", endpoint_url=os.environ["S3_ENDPOINT"], aws_access_key_id=os.environ["S3_ACCESS_KEY"],
                              aws_secret_access_key=os.environ["S3_SECRET_KEY"], region_name="us-east-1",
                              config=Config(retries={"max_attempts": 1}))  # fmt: skip
        attempts = [
            ("put in skillforge-packages", lambda: client.put_object(Bucket="skillforge-packages", Key="ops09", Body=b"x")),
            ("get from skillforge-packages", lambda: client.get_object(Bucket="skillforge-packages", Key="ops09")),
            ("list skillforge-packages", lambda: client.list_objects_v2(Bucket="skillforge-packages")),
            ("create a bucket", lambda: client.create_bucket(Bucket="ops09-probe")),
            ("delete bucket skillforge-packages", lambda: client.delete_bucket(Bucket="skillforge-packages")),
            ("change the raw bucket's lifecycle", lambda: client.put_bucket_lifecycle_configuration(
                Bucket="skillforge-raw", LifecycleConfiguration={"Rules": [
                    {"ID": "ops09", "Status": "Enabled", "Filter": {"Prefix": ""}, "Expiration": {"Days": 1}}]})),
            ("set a bucket policy", lambda: client.put_bucket_policy(Bucket="skillforge-raw", Policy="{}")),
        ]
        for label, attempt in attempts:
            try:
                attempt()
                outcome, ok = "succeeded", False
            except ClientError as exc:
                code = str(exc.response.get("Error", {}).get("Code", ""))
                outcome, ok = f"refused ({code})", code in ("AccessDenied", "403", "Forbidden")
            record("s3 refuses", label, ok, outcome)

    @guarded("no path", "SeaweedFS's unauthenticated ports")
    def _():
        # The relay forwards one port. The master and filer ports (no authentication) are not reachable through it.
        for port in (9333, 8888, 18888, 19333):
            outcome = tcp_attempt("scraping-s3-relay", port)
            record("no path", f"scraping-s3-relay:{port} (SeaweedFS master/filer) is closed", outcome != "connected",
                   outcome)


def privileges(conn, oid: int) -> str:
    return conn.execute(
        "SELECT concat_ws(',', CASE WHEN has_table_privilege(%(o)s, 'SELECT') THEN 'select' END, "
        "CASE WHEN has_table_privilege(%(o)s, 'INSERT') THEN 'insert' END, "
        "CASE WHEN has_table_privilege(%(o)s, 'UPDATE') THEN 'update' END, "
        "CASE WHEN has_table_privilege(%(o)s, 'DELETE') THEN 'delete' END, "
        "CASE WHEN has_table_privilege(%(o)s, 'TRUNCATE') THEN 'truncate' END, "
        "CASE WHEN has_table_privilege(%(o)s, 'REFERENCES') THEN 'references' END, "
        "CASE WHEN has_table_privilege(%(o)s, 'TRIGGER') THEN 'trigger' END, "
        "CASE WHEN has_any_column_privilege(%(o)s, 'SELECT, INSERT, UPDATE, REFERENCES') "
        "     AND NOT has_table_privilege(%(o)s, 'SELECT') THEN 'column' END)",
        {"o": oid}).fetchone()[0]  # fmt: skip


def grant_checks(conn) -> None:
    """Each table and view in knowledge has exactly the rights db-init.sh's lists give: no more, no less."""
    rows = conn.execute("SELECT c.oid, c.relname, c.relkind FROM pg_class c "
                        "WHERE c.relnamespace = 'knowledge'::regnamespace AND c.relkind IN ('r','p','v','m') "
                        "ORDER BY c.relname").fetchall()  # fmt: skip
    for oid, name, kind in rows:
        expected = ("select,insert,update,delete" if name in WRITE_TABLES and kind in ("r", "p")
                    else "select" if name in READ_VIEWS else "")  # fmt: skip
        got = privileges(conn, oid)
        why = ("quarantine: never" if name in QUARANTINE else "listed" if expected else "not listed: opt-in")
        record("db grants", f"knowledge.{name} ({why}): {expected or 'nothing'}", got == expected, got or "nothing")
    seen = {name for _, name, _ in rows}
    for name in sorted((WRITE_TABLES | READ_VIEWS) - seen):
        record("db grants", f"knowledge.{name} exists (listed in db-init.sh)", False, "missing")


def public_checks(conn) -> None:
    """Schema public: USAGE (granted to the role itself) for the vector type, and nothing else."""
    usage, create, explicit = conn.execute(
        "SELECT has_schema_privilege('public', 'USAGE'), has_schema_privilege('public', 'CREATE'), "
        "EXISTS (SELECT 1 FROM pg_namespace n, aclexplode(n.nspacl) a "
        "        WHERE n.nspname = 'public' AND a.grantee = current_user::regrole AND a.privilege_type = 'USAGE')"
    ).fetchone()  # fmt: skip
    record("db grants", "schema public: USAGE, granted to the role itself (not only through PUBLIC)",
           usage and explicit, f"usage={usage} own grant={explicit}")
    record("db grants", "schema public: no CREATE", not create, f"create={create}")
    norm, distance = conn.execute("SELECT vector_norm('[3,4]'::vector(2)), '[1,0]'::vector <=> '[0,1]'::vector").fetchone()
    record("db grants", "the vector type, vector_norm and <=> work", abs(norm - 5) < 1e-6 and abs(distance - 1) < 1e-6,
           f"vector_norm([3,4])={norm} cosine distance={distance}")
    others = [r[0] for r in conn.execute(
        "SELECT p.oid::regprocedure::text FROM pg_proc p WHERE p.pronamespace = 'public'::regnamespace "
        "AND has_function_privilege(p.oid, 'EXECUTE') AND NOT EXISTS (SELECT 1 FROM pg_depend d "
        "  JOIN pg_extension e ON e.oid = d.refobjid AND e.extname = 'vector' "
        "  WHERE d.classid = 'pg_proc'::regclass AND d.objid = p.oid AND d.deptype = 'e') ORDER BY 1").fetchall()]
    record("db grants", "schema public: the only functions it can run are pgvector's", not others,
           ", ".join(others[:10]) or "none other")
    objects = [r[0] for r in conn.execute(
        "SELECT c.relname FROM pg_class c WHERE c.relnamespace = 'public'::regnamespace AND c.relkind IN ('r','p','v','m','S','f') "
        "AND (has_table_privilege(c.oid, 'SELECT') OR has_table_privilege(c.oid, 'INSERT') "
        "OR has_table_privilege(c.oid, 'UPDATE') OR has_table_privilege(c.oid, 'DELETE') "
        "OR (c.relkind = 'S' AND has_sequence_privilege(c.oid, 'USAGE'))) ORDER BY 1").fetchall()]
    record("db grants", "schema public: no table, view or sequence", not objects, ", ".join(objects) or "none")


def grants_mode() -> None:
    """On the grants probe database: the quarantine tables and an unlisted 'future' table exist there, and each was
    given rights BEFORE scraping-db-init ran (as an older db-init.sh, or a person, could have). Now: nothing."""
    import psycopg

    @guarded("grants probe", "connect")
    def _():
        with psycopg.connect(os.environ["DATABASE_URL"], connect_timeout=10) as conn:
            db = conn.execute("SELECT current_database()").fetchone()[0]
            record("grants probe", "on the probe database, as skillforge_crawler", db.endswith("_ops09_grants"), db)
            grant_checks(conn)
            for name in QUARANTINE + ["ops09_future_table"]:
                for label, sql in [("SELECT", f"SELECT 1 FROM knowledge.{name} LIMIT 1"),
                                   ("INSERT", f"INSERT INTO knowledge.{name} DEFAULT VALUES"),
                                   ("UPDATE", f"UPDATE knowledge.{name} SET ops09 = ops09"),
                                   ("DELETE", f"DELETE FROM knowledge.{name}"),
                                   ("TRUNCATE", f"TRUNCATE knowledge.{name}")]:  # fmt: skip
                    try:
                        with conn.transaction():
                            conn.execute(sql)
                        outcome, ok = "succeeded", False
                    except psycopg.errors.InsufficientPrivilege as exc:
                        outcome, ok = f"refused ({exc.sqlstate})", True
                    except psycopg.Error as exc:
                        outcome, ok = f"{exc.__class__.__name__} ({exc.sqlstate})", False
                    record("grants probe", f"{label} on knowledge.{name} is refused", ok, outcome)
            public_checks(conn)
            conn.rollback()


def deny_checks() -> None:
    """The deny-list (SKILLFORGE_DENY_LIST): set, a file on the read-only volume, valid for DE's UrlDenyList."""
    path = os.environ.get("SKILLFORGE_DENY_LIST", "")
    record("deny-list", "SKILLFORGE_DENY_LIST is set, on the deny-list volume", path.startswith(DENY_DIR + "/"),
           path or "not set")

    @guarded("deny-list", "DE's UrlDenyList reads it")
    def _():
        from skillforge_data.adapters.ai import make_normalise_url
        from skillforge_data.takedown import UrlDenyList
        denied = UrlDenyList(path, make_normalise_url())
        probe = "https://ops09-check.example/never-removed"
        lines = len(denied._keys())
        record("deny-list", "DE's UrlDenyList opens it, every line a sha256 (AI's normalise_url as the key)",
               probe not in denied, f"{lines} removed URL(s)")

    @guarded("deny-list", "read-only here")
    def _():
        target = os.path.join(DENY_DIR, f".ops09-{uuid.uuid4().hex}")
        try:
            with open(target, "w") as handle:
                handle.write("x")
            os.unlink(target)
            outcome, ok = "written", False
        except OSError as exc:
            outcome, ok = errno.errorcode.get(exc.errno, str(exc.errno)), exc.errno == errno.EROFS
        record("deny-list", f"{DENY_DIR} is read-only (only remove-url writes it)", ok, outcome)
        try:
            with open(path, "a") as handle:
                handle.write("")
            outcome, ok = "opened for append", False
        except OSError as exc:
            outcome, ok = errno.errorcode.get(exc.errno, str(exc.errno)), exc.errno == errno.EROFS
        record("deny-list", "the deny-list file cannot be appended to", ok, outcome)


def deny_mode() -> None:
    deny_checks()


def crawl_mode(url: str, expect_blocked: bool) -> None:
    """DE's Crawler, as a crawl command would build it: AI's normalise_url (DE's adapter), the deny-list from
    SKILLFORGE_DENY_LIST (crawler and fetcher), DE's HttpFetcher through the proxy. One URL, inside a transaction
    that is rolled back, so nothing is kept."""
    import psycopg

    @guarded("crawl", "DE's Crawler")
    def _():
        from skillforge_data.adapters.ai import make_normalise_url
        from skillforge_data.crawler.fetcher import FetchConfig, HttpFetcher
        from skillforge_data.crawler.run import Crawler
        from skillforge_data.takedown import UrlDenyList
        normalise = make_normalise_url()
        denied = UrlDenyList(os.environ["SKILLFORGE_DENY_LIST"], normalise)
        requested: list[str] = []
        config = FetchConfig(retries=1, min_interval=0.0)
        fetcher = HttpFetcher(config, url_denied=denied.__contains__)
        real_fetch = fetcher.fetch

        def counting_fetch(target, validators=None):
            requested.append(target)
            return real_fetch(target, validators)

        fetcher.fetch = counting_fetch  # type: ignore[method-assign]
        canonical = normalise(url)
        try:
            with (psycopg.connect(os.environ["DATABASE_URL"], connect_timeout=10) as conn,
                  conn.transaction(force_rollback=True)):
                crawler = Crawler(conn, fetcher, normalise, config=config, pipeline_version="ops09-check",
                                  denied=denied)  # fmt: skip
                summary = crawler.run([url], domains=["ops09-check"])
                stored = conn.execute("SELECT url FROM knowledge.sources WHERE url = %s", (canonical,)).fetchone()
        finally:
            fetcher.close()
        record("crawl", "AI's normalise_url gives the canonical URL", canonical.startswith("http"), canonical)
        detail = (f"fetched={summary.fetched} blocked={summary.blocked} failed={summary.failed} "
                  f"requested={len(requested)} source row={'yes' if stored else 'no'} errors={summary.errors[:1]}")
        if expect_blocked:
            record("crawl", f"a removed URL is not requested ({url})",
                   summary.blocked == 1 and not requested and stored is None and summary.failed == 0, detail)
        else:
            record("crawl", f"a crawl gets past URL normalisation and fetches {url} (rolled back)",
                   summary.fetched == 1 and summary.failed == 0 and stored is not None and requested == [url], detail)


def peer_mode(targets: dict) -> None:
    for name in NOT_FROM_PEER:
        record("no path", f"name {name} does not resolve", not resolves(name))
    for label, host, port in targets.get("direct", []):
        check_unreachable("no path", label, host, port)
    for label, host, port in targets.get("control", []):
        outcome = tcp_attempt(host, port)
        record("control", f"{label} ({host}:{port}) answers from here", outcome == "connected", outcome)


def ready_mode() -> None:
    import psycopg

    @guarded("ready", "database")
    def _():
        with psycopg.connect(os.environ["DATABASE_URL"], connect_timeout=10) as conn:
            user = conn.execute("SELECT current_user").fetchone()[0]
            conn.execute("SELECT 1 FROM knowledge.crawl_runs LIMIT 1").fetchall()
        record("ready", "database", user == "skillforge_crawler", f"current_user={user}")

    @guarded("ready", "object store")
    def _():
        from skillforge_data.storage.s3 import S3Storage
        storage = S3Storage.from_env()
        for bucket in ("skillforge-raw", "skillforge-clean"):
            list(storage.list(bucket, "ops09-ready/"))
        record("ready", "object store (raw and clean buckets listed)", True)

    @guarded("ready", "deny-list")
    def _():
        from skillforge_data.adapters.ai import make_normalise_url
        from skillforge_data.takedown import UrlDenyList
        UrlDenyList(os.environ["SKILLFORGE_DENY_LIST"], make_normalise_url())._keys()
        record("ready", "deny-list readable (SKILLFORGE_DENY_LIST, AI's normalise_url)", True)

    @guarded("ready", "egress proxy")
    def _():
        status, ours = proxy_request(connect_request("127.0.0.1", 443))
        record("ready", "egress proxy answers (and refuses loopback)", status == 403 and ours, f"HTTP {status}")


def main() -> int:
    parser = argparse.ArgumentParser()
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--ready", action="store_true")
    mode.add_argument("--crawler", action="store_true")
    mode.add_argument("--peer", action="store_true")
    mode.add_argument("--grants", action="store_true")
    mode.add_argument("--deny", action="store_true")
    mode.add_argument("--crawl", metavar="URL")
    parser.add_argument("--targets", default="{}", help="JSON, see the module docstring")
    parser.add_argument("--expect-blocked", action="store_true", help="with --crawl: the URL is on the deny-list")
    args = parser.parse_args()
    targets = json.loads(args.targets)
    started = time.monotonic()
    if args.ready:
        name = "ready"
        ready_mode()
    elif args.crawler:
        name = "crawler"
        crawler_mode(targets)
    elif args.grants:
        name = "grants"
        grants_mode()
    elif args.deny:
        name = "deny"
        deny_mode()
    elif args.crawl:
        name = "crawl"
        crawl_mode(args.crawl, args.expect_blocked)
    else:
        name = "peer"
        peer_mode(targets)
    failed = [r for r in RESULTS if not r["ok"]]
    print(json.dumps({"summary": True, "mode": name,
                      "checks": len(RESULTS), "failed": len(failed),
                      "seconds": round(time.monotonic() - started, 1)}), flush=True)  # fmt: skip
    return 1 if failed or not RESULTS else 0


if __name__ == "__main__":
    sys.exit(main())
