"""Demo seed data (OPS, Codespaces demo), through Backend's own API, never straight into the tables.

devops/demo/demo.sh runs it inside the api container (no host Python needed):
    docker compose ... exec -T -e DEMO_USER_PASSWORD api python - < devops/demo/seed.py
    docker compose ... exec -T -e DEMO_USER_PASSWORD api python - --check < devops/demo/seed.py

Since Backend's BE-16/BE-17 every project route needs a login, and every project has an owner. So it
logs in as the demo user (registering it the first time) and creates the projects as that user.
--check only reports: exit 0 when the demo user exists and owns every seed project, 1 otherwise.

Idempotent: the user and a project with the same name are never created twice. The password is a
local placeholder unless DEMO_USER_PASSWORD is set; it is never printed.
"""

import json
import os
import sys
import urllib.error
import urllib.request

API = "http://127.0.0.1:8000/api/v1"
DEMO_EMAIL = "demo@example.com"
DEMO_NAME = "SkillForge demo user"
# LOCAL placeholder, like .env.example's passwords: anyone who reaches the API can register anyway.
DEMO_PASSWORD = os.environ.get("DEMO_USER_PASSWORD") or "local-dev-only-demo-password"
PROJECTS = [
    {
        "name": "SkillForge demo",
        "description": "Seeded by devops/demo/seed.py for the Codespaces demo.",
    },
]


def call(method: str, path: str, body: dict | None = None, token: str | None = None) -> object:
    data = None if body is None else json.dumps(body).encode()
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    request = urllib.request.Request(API + path, data=data, method=method, headers=headers)
    with urllib.request.urlopen(request, timeout=10) as response:
        return json.load(response)


def login(register: bool) -> str | None:
    """The demo user's token; registers the user first when `register` and it doesn't exist."""
    credentials = {"email": DEMO_EMAIL, "password": DEMO_PASSWORD}
    try:
        return call("POST", "/auth/login", credentials)["token"]["access_token"]
    except urllib.error.HTTPError as error:
        if error.code != 401:
            raise
        if not register:
            return None
    try:
        created = call("POST", "/auth/register", {**credentials, "full_name": DEMO_NAME})
    except urllib.error.HTTPError as error:
        if error.code == 409:
            sys.exit(
                f"seed: {DEMO_EMAIL} exists with another password: set DEMO_USER_PASSWORD to it, "
                "or reset the data (demo.sh reset)"
            )
        raise
    print(f"seed: created user {DEMO_EMAIL}")
    return created["token"]["access_token"]


def main() -> int:
    check = sys.argv[1:] == ["--check"]
    token = login(register=not check)
    if token is None:
        return 1
    existing = {project["name"] for project in call("GET", "/projects", token=token)}
    if check:
        return 0 if all(project["name"] in existing for project in PROJECTS) else 1
    for project in PROJECTS:
        if project["name"] in existing:
            print(f"seed: project {project['name']!r} already there (owner {DEMO_EMAIL})")
        else:
            created = call("POST", "/projects", project, token=token)
            print(f"seed: created project {created['name']!r} ({created['id']}), owner {DEMO_EMAIL}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
