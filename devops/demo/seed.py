"""Demo seed data (OPS, Codespaces demo), through Backend's own API, never straight into the tables.

devops/demo/demo.sh runs it inside the api container (ai/ is at /app/ai, PyYAML is installed; no
host Python needed), with the demo account's login in the environment:

    docker compose ... exec -T -e SEED_DEMO_EMAIL -e SEED_DEMO_PASSWORD api python - MODE < devops/demo/seed.py

MODE:
  base    (demo.sh up) the project "SkillForge demo"
  skills  (demo.sh seed-demo, integration-day.sh --seed-demo) one project per AI seed benchmark
          skill (ai/evaluation/benchmarks/seed/skills/*.yaml: title as name, summary as
          description); a skill whose `spec:` file exists (ai/examples/skillspec/: review-nda,
          ai-engineer, marketing-strategist) gets that SkillSpec as version 1, checked by
          Backend's own validator (a 422 is reported, not hidden)
  check   (demo.sh status) exit 0 if "SkillForge demo" is there, 1 if not; creates nothing
  token   (devops/compose/integration-check.sh) signs in as the account and prints only its access
          token on stdout, for a caller that talks to the API itself; creates no project

Account: SEED_DEMO_EMAIL (default demo@example.com) with SEED_DEMO_PASSWORD, logged in, or
registered on the first run. A Backend with login keeps projects private to their owner, so the
seed belongs to the demo account: sign in to the web app as it. Without SEED_DEMO_PASSWORD (check
only) it asks without a token, which only a Backend without login answers.

Messages go to stderr, so stdout carries only what a mode returns (token's token).

Idempotent: a project with the same name is not created again, and a project that already has a
version gets no new one. Exit 0 when everything is there, 1 when anything could not be loaded.
"""

import json
import os
import sys
import urllib.error
import urllib.request
from pathlib import Path

API = "http://127.0.0.1:8000/api/v1"
AI = Path("/app/ai")
SKILLS = AI / "evaluation" / "benchmarks" / "seed" / "skills"
BASE_PROJECT = {
    "name": "SkillForge demo",
    "description": "Seeded by devops/demo/seed.py for the Codespaces demo.",
}
TOKEN = ""


def say(message: str) -> None:
    print(f"seed: {message}", file=sys.stderr, flush=True)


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


def sign_in(email: str, password: str) -> str:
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
                f"seed: ERROR: {email} exists with another password. Set SEED_DEMO_PASSWORD to its "
                "password, or SEED_DEMO_EMAIL to another account."
            ) from None
        raise
    say(f"registered the demo account {email}")
    return created["token"]["access_token"]


def projects() -> dict[str, dict]:
    return {project["name"]: project for project in call("GET", "/projects")}


def ensure_project(existing: dict[str, dict], name: str, description: str) -> dict:
    project = existing.get(name)
    if project is None:
        project = call("POST", "/projects", {"name": name, "description": description})
        existing[name] = project
        say(f"created project {name!r} ({project['id']})")
    else:
        say(f"project {name!r} already there")
    return project


def seed_skills(existing: dict[str, dict]) -> int:
    import yaml  # in the api image (AI's dependencies); only this mode needs it

    skills = sorted(SKILLS.glob("*.yaml"))
    if not skills:
        raise SystemExit(f"seed: ERROR: no seed skills in {SKILLS} (is ai/ in the api image?)")
    failed = 0
    for path in skills:
        skill = yaml.safe_load(path.read_text(encoding="utf-8"))
        name = skill["title"]
        project = ensure_project(existing, name, f"{skill['summary']} (seed benchmark skill {skill['name']})")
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
    say(f"{len(skills)} seed skills" + (" (with warnings)" if failed else ""))
    return failed


def main(mode: str) -> int:
    global TOKEN
    if mode not in ("base", "skills", "check", "token"):
        raise SystemExit(f"seed: ERROR: unknown mode {mode!r} (base, skills, check, token)")
    email = os.environ.get("SEED_DEMO_EMAIL") or "demo@example.com"
    password = os.environ.get("SEED_DEMO_PASSWORD", "")
    if password:
        if len(password) < 12:
            raise SystemExit("seed: ERROR: SEED_DEMO_PASSWORD must be 12 characters or more")
        TOKEN = sign_in(email, password)
    elif mode != "check":
        raise SystemExit("seed: ERROR: SEED_DEMO_PASSWORD is not set (demo.sh sets it)")
    if mode == "token":
        print(TOKEN)
        return 0

    existing = projects()
    if mode == "check":
        return 0 if BASE_PROJECT["name"] in existing else 1
    if mode == "base":
        ensure_project(existing, BASE_PROJECT["name"], BASE_PROJECT["description"])
        return 0
    failed = seed_skills(existing)
    say(f"sign in to the web app as {email} to see them")
    return failed


if __name__ == "__main__":
    sys.exit(main(sys.argv[1] if len(sys.argv) > 1 else "base"))
