# Security (OPS-11)

What checks the repository for security problems, where the results show up, and who handles them; how the
stack is served over HTTPS; and what each department still has to add. Where each secret lives and how to
rotate it: [secrets.md](secrets.md) (OPS-05).

OPS-11 is done when no critical finding is open. The evidence, as of 6 Dec 2026, is in
[OPS-11 evidence](#ops-11-evidence-6-dec-2026).

## What runs

| Check | What it looks for | When | Blocks a merge? |
|---|---|---|---|
| gitleaks (`ci.yml`, `secret-scan` job) | Secrets in the history being merged (`main` + the PR); config `devops/ci/gitleaks.toml`; checked non-secrets in `devops/ci/gitleaksignore` | Every PR and push to `main` | **Yes**, through `ci-ok` |
| GitHub secret scanning + push protection | Known secret formats; push protection rejects a push that contains one | Every push | Push protection blocks the push |
| CodeQL (`.github/workflows/codeql.yml`) | Code weaknesses in Python, JavaScript/TypeScript and the workflows themselves | PRs to `main`, pushes to `main`, Mondays | No |
| Trivy (`.github/workflows/trivy.yml`) | Known HIGH/CRITICAL vulnerabilities in lock files (`ai/uv.lock`, …) and misconfigurations (Dockerfiles, compose, Terraform) | PRs to `main`, pushes to `main`, Mondays | No |
| Trivy, department branches (`.github/workflows/trivy-branches.yml`, job `trivy-critical`) | The same scan, on PRs into `AI`, `Backend`, `Frontend`, `Data-Engineering` and `DevOps`: HIGH and CRITICAL in the job summary | PRs into a department branch | The job **fails on CRITICAL**; it is not a required check |
| Dependabot alerts | Known vulnerabilities in dependencies | When an advisory is published | No |
| Dependabot updates (`.github/dependabot.yml`) | Version updates (Mondays, grouped, at most 3 open PRs per ecosystem, releases ≥ 14 days old) and security updates (when an alert opens), for `/`, `/ai`, `/backend`, `/data`, `/frontend` | Weekly / on alert | Their PRs need `ci-ok` and a review, like any PR |

`ci-ok` is the only required check. CodeQL and Trivy on `main` report and never block, so a new finding doesn't
stop the team. CodeQL scans only the languages present on `main`: today `actions` and Python;
JavaScript/TypeScript joins when `frontend/` reaches `main`.

Why the department-branch scan exists: Dependabot, CodeQL and `trivy.yml` only see `main`, and `backend/`,
`frontend/` and most of `data/` are not on `main` yet. Without it, a department's vulnerable lock file would
only be found after it merged. A PR into a department branch runs it once that branch (or the PR) has the
workflow file, that is, after this file reaches `main` and the department merges `main`.

## Where results show up

- **Security tab → Code scanning:** CodeQL (`/language:…`) and Trivy (`trivy`) findings for `main` and PRs to it.
- **Security tab → Dependabot:** vulnerable dependencies. Dependabot opens fix PRs labelled `dependencies`.
- **Security tab → Secret scanning:** secrets GitHub found; push-protection bypasses are listed there too.
- **PR checks:** gitleaks fails `ci-ok`. CodeQL and Trivy add annotations on the PR's changed lines. On PRs into
  a department branch, `trivy-critical` writes its table to the job summary and fails on a CRITICAL.

## Who handles alerts

The DevOps lead (`zaid2658a-debug`) watches the Security tab and triages:

- **Critical and high:** within a week. Fix it, or dismiss it with a reason (false positive, used in tests, not
  reachable). The owning department fixes code in its own folder. An alert is dismissed only after the lead
  and the owning department agree, never to make a number go down.
- **A real secret:** rotate it first, with whoever owns the key. Removing it from Git does not make it safe again:
  the repo is public and the history is copied. Then remove it.
- **Dependabot PRs:** reviewed by the owning department (CODEOWNERS), like any PR. The lead can approve them
  because Dependabot, not the lead, is the author.

## OPS-11 evidence (6 Dec 2026)

### Open alerts on `main`: 19, none critical

Secret scanning: 0 open (secret scanning and push protection are on). CodeQL: 0 open (its one result, #31, is a
URL check in a live test and was dismissed as "used in tests"). All 19 open alerts are in `ai/uv.lock` on `main`,
which is behind `AI`:

| Group | Alerts | Severity | Package: `main` → fixed | Status |
|---|---|---|---|---|
| (a) Closes when `AI` reaches `main` | Dependabot #58, Trivy #37 (CVE-2026-126190) | high | soupsieve 3.0.4 → 4.0.1 on `AI` | Fixed on `AI` |
| (a) | Dependabot #42, Trivy #36 (CVE-2026-112940) | high | filelock 3.32.7 → 4.2.1 on `AI` | Fixed on `AI` |
| (a) | Dependabot #43–#54 (12) | 9 medium, 3 low | filelock 3.32.7 → 4.2.1 on `AI` | Fixed on `AI` |
| (a) | Dependabot #39 | low | setuptools 84.0.0 → 84.1.0 on `AI` | Fixed on `AI` |
| (b) Needs a fix: AI | Dependabot #61, #62 (GHSA-vfhw-gfwp-vxfj, GHSA-5gvf-7wqf-r4cv) | medium | lxml-html-clean 0.4.5 → 0.4.7 | **AI upgrades from 10 Dec** |
| (c) Not applicable | none | | | |

- **17 close when `AI` reaches `main`.** `Data-Engineering` and `DevOps` carry the same old `ai/uv.lock` as
  `main`; they neither fix nor block this.
- **The 2 lxml-html-clean alerts:** it comes in as `lxml[html-clean]`, through trafilatura → justext. justext's
  `preprocessor()` uses `Cleaner(safe_attrs_only=False)` (#62's condition; `comments=True`, so not #61's), but
  trafilatura only imports justext's paragraph classifier, not `preprocessor()`, and the pipeline extracts text;
  it never serves cleaned HTML to a browser. Low real risk, and the upgrade is cheap, so it is fixed rather than
  dismissed. 0.4.7 was released 2026-11-26, so the two-week rule allows it from **10 Dec**: a targeted re-lock
  with `exclude-newer` moved to 2026-11-27 or later (AI owns `ai/pyproject.toml`).

### Department branches: Trivy, run locally

The `trivy-branches.yml` scan (Trivy 0.76.0, the pinned binary, `vuln,misconfig`, HIGH and CRITICAL), run on
each branch's tree:

| Branch (commit) | CRITICAL | HIGH |
|---|---|---|
| `AI` (a5a609d) | 0 | 0 |
| `Backend` (b1826fe) | 0 | 1: `backend/Dockerfile` runs as root (DS-0002) |
| `Frontend` (06bb38b) | **1** | 1 |
| `Data-Engineering` (8a151e8) | 0 | 2: filelock, soupsieve in `ai/uv.lock` (closed by `AI`, above) |
| `DevOps` (af20e07) | 0 | 2: the same two |
| `main` (419a846) | 0 | 2: the same two (= Trivy #36, #37) |

- **Frontend, CRITICAL:** `cross-spawn` 7.0.6 in `frontend/package-lock.json`, CVE-2026-137199 (command
  injection on Windows when spawning batch files), and its HIGH sibling CVE-2026-137198 (argument injection on
  Windows). 7.1.0 fixes these initial advisories, but 7.1.1 fixes an additional HIGH Windows command-injection
  advisory (GHSA-w3gc-668g-rf8f), so do not stop at 7.1.0. Pin 7.1.1 when the two-week rule allows it (planned
  12 Dec); 7.1.2 is a later batch-file PATH bug fix and becomes eligible after its own two-week window. It comes
  in through `shadcn` (a CLI, listed in `apps/web`'s `dependencies`) → `execa`, and through `eslint`. Only
  Windows is affected (dev machines, not the Linux images). Until it is fixed, `trivy-critical` fails on PRs into
  `Frontend`, and it becomes a critical on `main` when `Frontend` merges. See the Frontend asks below.
- **Backend, HIGH:** `backend/Dockerfile` has no `USER`. Compose and CI build the API from
  `devops/docker/python.Dockerfile` instead (uid 10001), so this is only a problem if someone runs Backend's own
  Dockerfile. Backend can add a non-root user or remove the file.

## HTTPS

**Model.** No container speaks TLS. Every port is published on `127.0.0.1` only. In a codespace, GitHub's port
forwarding terminates TLS at `https://<codespace>-<port>.<forwarding domain>/` and passes plain HTTP to the port.
Every forwarded port starts Private (GitHub login required); only 3000 (web) may be made Public, by hand, on
demo day. Production TLS is OPS-16.

| Service | Port | Codespaces | Served over HTTPS as |
|---|---|---|---|
| web (Next.js) | 3000 | forwarded; the only port that may be Public | the app, and the API under `/api` (below) |
| api (uvicorn) | 8000 | forwarded, **Private** | only for you (`/docs` in dev); browsers reach it through web |
| Grafana | 3001 | forwarded, Private | `compose.monitoring.https.yaml` (below) |
| Prometheus, Alertmanager | 9090, 9093 | Private, no auth | never Public |
| objectstore (S3) | 9000 | forwarded, **Private** (integration day's package downloads) | presigned download links (`S3_PUBLIC_ENDPOINT`, [compose.md, Codespaces](compose.md#codespaces)); never Public: with it Public, anyone holding a link could download until it expires |
| postgres, redis | 5433, 6379 | never forwarded | not HTTP |

**api (`devops/docker/python.Dockerfile`, target `api`).** uvicorn runs with:

- `--proxy-headers --forwarded-allow-ips <subnets>`: the scheme and client address come from
  `X-Forwarded-Proto`/`-For`, but only from the subnets the container is directly attached to, which is its
  compose network. They are read from its routing table when it starts, not pinned in `compose.yaml`, because a
  fixed subnet would clash when a second project runs from the same file (the backup drills,
  `docker compose -p <name>`). Never the default route and never `0.0.0.0/0`. If none is found, the API does not
  start. Tested: a request through the published port (from the network's gateway) with
  `X-Forwarded-Proto: https` gets an `https://` redirect; the same header from an untrusted address is ignored.
  uvicorn uses `X-Forwarded-Proto` only when it holds a single value, and never uses `X-Forwarded-Host`. So
  behind the web rewrite, which adds its own hop, the API cannot learn its public address from headers. That is
  why Backend needs a configured public base URL for OAuth (below).
- `--no-server-header`: no `server: uvicorn`.

The `compose` workflow's `api` job checks both. The API's healthcheck uses `/health`, not `/openapi.json`, so it
keeps working when Backend turns the schema off outside dev.

**Grafana.** `devops/monitoring/compose.monitoring.https.yaml`, added by `monitor.sh` (and `demo.sh`) only when
`CODESPACES=true`. It sets:

- `GF_SERVER_ROOT_URL=https://<codespace>-3001.<domain>/`
- a secure session cookie
- HSTS (`max-age=86400`, this host only)
- Grafana's default CSP

On a laptop Grafana stays plain `http://127.0.0.1:3001`, unchanged. Without the overlay Grafana already sends
`X-Content-Type-Options: nosniff`, `X-Frame-Options: deny` and `Cache-Control: no-store`. Tested with the pinned
image, with and without the overlay; `ci-checks.sh` checks the overlay renders the https root URL and is refused
outside a codespace.

## Same-origin API (decision, 6 Dec 2026)

The browser talks to one origin, the web app's. The Next.js server forwards `/api/*` to the API:

```
browser ──https──> <codespace>-3000 (web, Next.js) ──rewrite /api/:path*──> http://api:8000/api/:path*
```

- **No CORS.** The browser never calls another origin, so the API needs no `CORSMiddleware`; Backend should not
  add one. If one is ever needed, it gets an explicit origin list, never `*`.
- **The API stays Private.** Port 8000 is never made Public; only 3000 is, on demo day.
- Every API route is under `/api/v1/` (plus `/health`, and `/docs` in dev), so `/api/:path*` covers all of them
  and keeps the path unchanged.
- **`/metrics` and `/ready` are outside `/api/`** (Backend BE-19/20), so the rewrite never forwards them: a
  browser on port 3000 gets the web app's 404, never the API's request counts. Only Prometheus reads `/metrics`,
  inside the compose network. Checked by the integration check's run ([compose.md](compose.md#evidence)).

## What each department adds

### Backend

1. **Security headers middleware**, in `backend/app/main.py`:

   ```python
   from fastapi import Request

   DOCS_PATHS = ("/docs", "/redoc", "/openapi.json")

   @app.middleware("http")
   async def security_headers(request: Request, call_next):
       response = await call_next(request)
       headers = response.headers
       headers.setdefault("X-Content-Type-Options", "nosniff")
       headers.setdefault("X-Frame-Options", "DENY")
       headers.setdefault("Referrer-Policy", "no-referrer")
       headers.setdefault("Cross-Origin-Resource-Policy", "same-origin")
       # JSON only: nothing may load, run or frame. Swagger UI (dev only) loads from a CDN, so it is left out.
       if not request.url.path.startswith(DOCS_PATHS):
           headers.setdefault("Content-Security-Policy", "default-src 'none'; frame-ancestors 'none'")
       # 2. below
       if request.url.path.startswith("/api/v1/auth") or "authorization" in request.headers:
           headers["Cache-Control"] = "no-store"
       return response
   ```

   No HSTS here: the browser never talks to the API directly; web sets it.
2. **`Cache-Control: no-store` on auth responses**, and on every response to a request with an `Authorization`
   header (in the middleware above), so tokens and user data are never stored by a browser or a proxy.
3. **`/docs`, `/redoc` and `/openapi.json` off outside dev:**

   ```python
   docs = settings.DEBUG
   app = FastAPI(
       title=settings.APP_NAME,
       version=settings.APP_VERSION,
       docs_url="/docs" if docs else None,
       redoc_url="/redoc" if docs else None,
       openapi_url="/openapi.json" if docs else None,
   )
   ```

   `app.openapi()` still works, so a script that exports the schema for Frontend is unaffected. DevOps already
   moved the compose healthcheck and the CI check to `/health`.
4. **A public base URL for OAuth.** `request.url_for("oauth_callback", …)` builds the callback from the request.
   Behind the rewrite that is `http://api:8000/…`, not the address the browser used (see HTTPS above), so the
   provider's callback check fails. Add `PUBLIC_BASE_URL` to `Settings` (no default outside dev) and build the
   URL from it:

   ```python
   redirect_uri = f"{settings.PUBLIC_BASE_URL.rstrip('/')}/api/v1/auth/{provider}/callback"
   ```

   DevOps sets it: `http://localhost:3000` locally, `https://<codespace>-3000.<domain>` in a codespace. That is
   also the callback URL to register with GitHub and Google. **Done** in Backend `cb91c5e` (BE-20,
   `routes/auth.py`); compose sets `PUBLIC_BASE_URL` for the api, and `demo.sh` the codespace's.
5. (HIGH, above) `backend/Dockerfile`: add a non-root `USER`, or remove the file if `python.Dockerfile` is the one
   in use. **Done** in Backend `cb91c5e` (`USER 10001:10001`).

### Frontend (Omar)

1. **`frontend/apps/web/next.config.ts`:** add the rewrite, the headers and `poweredByHeader: false`. Keep the
   existing settings as they are:

   ```ts
   import type { NextConfig } from "next";

   const isDev = process.env.NODE_ENV !== "production";

   // Where the Next.js server reaches the API. Read at BUILD time: a standalone build fixes its rewrites.
   // The image is built with http://api:8000 (the compose service); `npm run dev` uses the default.
   const apiInternalUrl = process.env.API_INTERNAL_URL ?? "http://127.0.0.1:8000";

   const csp = [
     "default-src 'self'",
     // Next.js injects inline scripts; a nonce-based CSP (middleware) can replace 'unsafe-inline' later.
     `script-src 'self' 'unsafe-inline'${isDev ? " 'unsafe-eval'" : ""}`,
     "style-src 'self' 'unsafe-inline'",
     "img-src 'self' data: blob:",
     "font-src 'self'",
     // Same origin only: the API is under /api. ws: is for hot reload in dev.
     `connect-src 'self'${isDev ? " ws:" : ""}`,
     "object-src 'none'",
     "base-uri 'self'",
     "form-action 'self'",
     "frame-ancestors 'none'",
   ].join("; ");

   const securityHeaders = [
     { key: "Content-Security-Policy", value: csp },
     { key: "X-Content-Type-Options", value: "nosniff" },
     { key: "X-Frame-Options", value: "DENY" },
     { key: "Referrer-Policy", value: "strict-origin-when-cross-origin" },
     { key: "Permissions-Policy", value: "camera=(), microphone=(), geolocation=(), payment=()" },
     // One day: a codespace's address changes. Browsers ignore it over plain http (local dev).
     { key: "Strict-Transport-Security", value: "max-age=86400" },
   ];

   const nextConfig: NextConfig = {
     // ...the existing settings: output: "standalone", experimental, cacheComponents,
     // partialPrefetching, turbopack...
     poweredByHeader: false,
     async rewrites() {
       return [{ source: "/api/:path*", destination: `${apiInternalUrl}/api/:path*` }];
     },
     async headers() {
       return [{ source: "/:path*", headers: securityHeaders }];
     },
   };

   export default nextConfig;
   ```

2. **`frontend/apps/web/lib/api/client.ts`: same origin by default.** Today an empty
   `NEXT_PUBLIC_API_BASE_URL` throws. With the rewrite the browser calls `/api/v1/...` on its own origin, so the
   base URL is `""`:

   ```ts
   export function createApiClient(baseUrl = process.env.NEXT_PUBLIC_API_BASE_URL ?? "") {
     return createClient<paths>({ baseUrl });
   }
   ```

   Every API call today is in a `"use client"` component, so a relative URL works. Code that calls the API from
   the server (none today) would use `API_INTERNAL_URL` instead.
3. **`cross-spawn` (CRITICAL, above):** when the two-week rule allows it, pin at least 7.1.1 (not 7.1.0;
   7.1.1 fixes the additional GHSA-w3gc-668g-rf8f). Use an exact override such as
   `"overrides": { "cross-spawn": "7.1.1" }` in `frontend/package.json` and regenerate
   `frontend/package-lock.json`. Recheck advisories and release age on the update date. Also consider moving
   `shadcn` (a CLI) to `devDependencies`.
4. **Test after the change:** log in, create a request, and watch the job progress page update. All of these go
   through the rewrite. Check the response headers in the browser's dev tools; the CSP must not block anything
   (the console says if it does).

### DevOps: lands together with the Frontend change

- `web.Dockerfile` and `compose.yaml`: build arg `API_INTERNAL_URL=http://api:8000`, and
  `NEXT_PUBLIC_API_BASE_URL` empty (same origin). Frontend's client and `/api/*` rewrite now support this.
- `compose.yaml` and `demo.sh`: set Backend's `PUBLIC_BASE_URL` once Backend reads it.
- `docs/devops/demo-codespaces.md` and `demo.sh status`: the API docs link goes away outside dev.

### AI

- Merge `AI` into `main` (closes 17 of the 19 alerts, both highs among them).
- From 10 Dec: lxml-html-clean 0.4.7 (#61, #62), targeted re-lock as above.

## Known limits

- **`ai/` updates and `exclude-newer`:** `ai/pyproject.toml` only allows releases older than its `[tool.uv]
  exclude-newer` date. A Dependabot update (or security fix) newer than that date cannot be locked, so its PR fails
  until AI moves the date on purpose. AI owns that file.
- **backend/, data/, frontend/:** `backend/` uses `uv` (`backend/uv.lock`), `frontend/` uses `npm`
  (`frontend/package-lock.json`). Both entries are in `dependabot.yml` already; until each folder is on `main`
  their update runs report "no dependency files", and they start working when it merges. `data/` uses `pip` on
  `data/pyproject.toml`, because it has no lock file yet; it switches to `uv` once it has a `uv.lock`.
- **Container image scanning** (Trivy on each built image) is not set up yet; the filesystem scan covers the lock
  files the images are built from.
