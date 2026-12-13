"""Demo content (OPS): AI's seed benchmark skills as projects, through Backend's own API.

Backend has no seed command, so this goes through the same API as the web app, never straight into
the tables. devops/compose/integration-day.sh --seed-demo runs it inside the api container, where
ai/ is at /app/ai and PyYAML is installed (no host Python needed):

    docker compose ... exec -T -e SEED_DEMO_EMAIL -e SEED_DEMO_PASSWORD api python - < devops/demo/seed_demo.py

What it loads:
  - one project per seed benchmark skill (ai/evaluation/benchmarks/seed/skills/*.yaml): its title as
    the name, its summary as the description;
  - for a skill whose `spec:` file exists (ai/examples/skillspec/: review-nda, ai-engineer,
    marketing-strategist), that SkillSpec as the project's first version, checked by Backend's own
    validator (a 422 is reported, not hidden).

Owner: the demo account SEED_DEMO_EMAIL (registered on the first run, then logged in). Backends with
login make projects private to their owner, so sign in to the web app as that account to see them.

Idempotent: a project with the same name is not created again, and a project that already has a
version gets no new one. Exit 0 when everything is there, 1 when anything could not be loaded.
"""

import json
import os
import sys
import urllib.error
import urllib.request
from pathlib import Path

import yaml

API = "http://127.0.0.1:8000/api/v1"
AI = Path("/app/ai")
SKILLS = AI / "evaluation" / "benchmarks" / "seed" / "skills"
TOKEN = ""


def say(message: str) -> None:
    print(f"seed-demo: {message}", flush=True)


def call(method: str, path: str, body: dict | None = None) -> object:
    headers = {"Content-Type": "application/json"}
    if TOKEN:
        headers["Authorization"] = f"Bearer {TOKEN}"
    # default: YAML reads 2026-11-29 as a date; the API gets the ISO string the file has.
    data = None if body is None else json.dumps(body, default=lambda value: value.isoformat()).encode()
    request = urllib.request.Request(API + path, data=data, method=method, headers=headers)
    with urllib.request.urlopen(request, timeout=20) as response:
        return json.load(response)


def detail(error: urllib.error.HTTPError) -> str:
    try:
        return error.read().decode(errors="replace")[:400]
    except OSError:
        return ""


def log_in(email: str, password: str) -> str:
    """The demo account's token: logs in, registering the account on the first run."""
    login = {"email": email, "password": password}
    try:
        return call("POST", "/auth/login", login)["token"]["access_token"]
    except urllib.error.HTTPError as error:
        if error.code != 401:
            raise
    try:
        created = call("POST", "/auth/register", {**login, "full_name": "SkillForge demo"})
    except urllib.error.HTTPError as error:
        if error.code == 409:
            raise SystemExit(
                f"seed-demo: ERROR: {email} exists with another password. Set SEED_DEMO_PASSWORD to its "
                "password, or SEED_DEMO_EMAIL to another account."
            ) from None
        raise
    say(f"registered the demo account {email}")
    return created["token"]["access_token"]


def main() -> int:
    global TOKEN
    email = os.environ.get("SEED_DEMO_EMAIL") or "demo@example.com"
    password = os.environ.get("SEED_DEMO_PASSWORD", "")
    if len(password) < 12:
        raise SystemExit("seed-demo: ERROR: SEED_DEMO_PASSWORD must be set, 12 characters or more")
    TOKEN = log_in(email, password)

    skills = sorted(SKILLS.glob("*.yaml"))
    if not skills:
        raise SystemExit(f"seed-demo: ERROR: no seed skills in {SKILLS} (is ai/ in the api image?)")
    existing = {project["name"]: project for project in call("GET", "/projects")}
    failed = 0
    for path in skills:
        skill = yaml.safe_load(path.read_text(encoding="utf-8"))
        name = skill["title"]
        project = existing.get(name)
        if project is None:
            project = call(
                "POST",
                "/projects",
                {"name": name, "description": f"{skill['summary']} (seed benchmark skill {skill['name']})"},
            )
            say(f"created project {name!r}")
        else:
            say(f"project {name!r} already there")

        spec_file = skill.get("spec")
        if not spec_file:
            continue
        spec_path = AI / spec_file
        if not spec_path.is_file():
            say(f"  WARNING: {spec_file} is missing; {name!r} stays without a version")
            failed = 1
            continue
        if call("GET", f"/projects/{project['id']}/versions"):
            say(f"  {name!r} already has a version")
            continue
        spec = yaml.safe_load(spec_path.read_text(encoding="utf-8"))
        try:
            version = call("POST", f"/projects/{project['id']}/versions", {"spec": spec})
        except urllib.error.HTTPError as error:
            say(f"  WARNING: Backend refused {spec_file} ({error.code}): {detail(error)}")
            failed = 1
            continue
        say(f"  added {spec_file} as version {version['version_number']}")

    say(f"done: {len(skills)} seed skills; sign in as {email} to see them" + (" (with warnings)" if failed else ""))
    return failed


if __name__ == "__main__":
    sys.exit(main())
