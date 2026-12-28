"""A stand-in for the two GitHub API calls the retention job makes to verify PACKAGE_RETENTION_DELETE_APPROVED.

Standard library only. The unit tests run it in a thread; test-stack.sh runs it in a container on the throwaway
stack's network and points the job at it (PACKAGE_RETENTION_GITHUB_API). Never used by a deployment.

    python github_stub.py [--port 8080]

The runs it knows (any other id: 404, as GitHub answers for a run that does not exist):

    1000000001  passed, the retention workflow, head commit on DevOps       -> verified (on_branch DevOps)
    1000000002  the retention workflow, conclusion failure                  -> refused
    1000000003  passed, another workflow (ci.yml)                           -> refused
    1000000004  passed, the retention workflow, head on neither branch      -> refused
    1000000005  GitHub's rate limit (403, x-ratelimit-remaining 0)          -> refused
    1000000006  the retention workflow, still in progress                   -> refused
    1000000007  passed, the retention workflow, head commit only on main    -> verified (on_branch main)
    1000000008  an answer that is not JSON                                  -> refused
    1000000009  passed, the retention workflow, on DevOps, created 8 days ago -> refused (older than 7 days)
    1000000010  passed, the retention workflow, on DevOps, created tomorrow   -> refused (in the future)
    1000000011  passed, the retention workflow, on DevOps, no created_at      -> refused

Every other run was created an hour before the stub started.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import UTC, datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

REPO = "SkillForge-app/SkillForge"
WORKFLOW = ".github/workflows/package-retention.yml"
ON_DEVOPS = "a" * 40
ON_NEITHER = "b" * 40
ON_MAIN = "c" * 40
PASSED = 1000000001
FAILED = 1000000002
OTHER_WORKFLOW = 1000000003
NOT_MERGED = 1000000004
RATE_LIMITED = 1000000005
IN_PROGRESS = 1000000006
ON_MAIN_ONLY = 1000000007
NOT_JSON = 1000000008
TOO_OLD = 1000000009
IN_THE_FUTURE = 1000000010
UNDATED = 1000000011


def created(age: timedelta) -> str:
    return (datetime.now(UTC) - age).strftime("%Y-%m-%dT%H:%M:%SZ")  # GitHub's format


def a_run(
    run_id: int,
    sha: str,
    path: str = WORKFLOW,
    status: str = "completed",
    conclusion: str | None = "success",
    age: timedelta | None = timedelta(hours=1),
):
    run = {
        "id": run_id,
        "path": path,
        "status": status,
        "conclusion": conclusion,
        "head_sha": sha,
        "html_url": f"https://github.com/{REPO}/actions/runs/{run_id}",
        "repository": {"full_name": REPO},
    }
    if age is not None:
        run["created_at"] = created(age)
    return run


RUNS = {
    PASSED: a_run(PASSED, ON_DEVOPS),
    FAILED: a_run(FAILED, ON_DEVOPS, conclusion="failure"),
    OTHER_WORKFLOW: a_run(OTHER_WORKFLOW, ON_DEVOPS, path=".github/workflows/ci.yml"),
    NOT_MERGED: a_run(NOT_MERGED, ON_NEITHER),
    IN_PROGRESS: a_run(IN_PROGRESS, ON_DEVOPS, status="in_progress", conclusion=None),
    ON_MAIN_ONLY: a_run(ON_MAIN_ONLY, ON_MAIN),
    TOO_OLD: a_run(TOO_OLD, ON_DEVOPS, age=timedelta(days=8)),
    IN_THE_FUTURE: a_run(IN_THE_FUTURE, ON_DEVOPS, age=-timedelta(days=1)),
    UNDATED: a_run(UNDATED, ON_DEVOPS, age=None),
}
# compare/<branch>...<sha>: "behind" when the commit is on the branch; "diverged" otherwise.
ON = {("DevOps", ON_DEVOPS), ("main", ON_MAIN)}
RUN_PATH = re.compile(rf"/repos/{REPO}/actions/runs/([0-9]+)")
COMPARE_PATH = re.compile(rf"/repos/{REPO}/compare/([A-Za-z0-9_.-]+)\.\.\.([0-9a-f]{{40}})")


class Handler(BaseHTTPRequestHandler):
    seen: list[str] = []  # the paths asked, for the unit tests

    def answer(self, code: int, body: object, headers: dict[str, str] | None = None) -> None:
        raw = body if isinstance(body, bytes) else json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        for name, value in (headers or {}).items():
            self.send_header(name, value)
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self) -> None:  # noqa: N802 - http.server's name
        path = self.path.split("?", 1)[0]
        Handler.seen.append(path)
        if m := RUN_PATH.fullmatch(path):
            run_id = int(m.group(1))
            if run_id == RATE_LIMITED:
                return self.answer(
                    403,
                    {"message": "API rate limit exceeded"},
                    {"x-ratelimit-remaining": "0", "x-ratelimit-reset": "1798761600"},
                )
            if run_id == NOT_JSON:
                return self.answer(200, b"<html>not the API</html>")
            if run_id in RUNS:
                return self.answer(200, RUNS[run_id])
        elif m := COMPARE_PATH.fullmatch(path):
            status = "behind" if (m.group(1), m.group(2)) in ON else "diverged"
            return self.answer(200, {"status": status, "ahead_by": 0 if status == "behind" else 1, "files": []})
        return self.answer(404, {"message": "Not Found"})

    def log_message(self, *_args) -> None:
        pass


def serve(port: int = 0, host: str = "127.0.0.1") -> ThreadingHTTPServer:
    return ThreadingHTTPServer((host, port), Handler)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=8080)
    args = parser.parse_args()
    server = serve(args.port, "0.0.0.0")  # noqa: S104 - the throwaway stack's network only
    print("github-stub: ready", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        sys.exit(0)
