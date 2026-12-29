# Frontend PR previews (OPS-08)

Every same-repo PR that changes `frontend/` gets its own copy of the web app at
`https://pr-<N>-skillforge-web-preview.<account-subdomain>.workers.dev`, talking to the staging API.
The workflow comments the URL on the PR, updates it on every push, and deletes the preview when the
PR closes or merges. It is free: one Cloudflare Worker on the Workers Free plan, with one Worker
Preview per PR. No domain is needed and nothing is paid.

| File | What it is |
|---|---|
| [`../../.github/workflows/frontend-preview.yml`](../../.github/workflows/frontend-preview.yml) | The workflow: `build` (no secrets), `deploy`, `cleanup` |
| `wrangler.jsonc` | The Worker `skillforge-web-preview`. The workflow copies it into `frontend/apps/web/` on the runner |
| `open-next.config.ts` | OpenNext's config (no cache bindings). Copied the same way |
| `package.json`, `package-lock.json`, `.npmrc` | The pinned OpenNext and wrangler versions. `deploy` and `cleanup` install wrangler from this lock file |

Both config files are DevOps's. Frontend never commits a `wrangler.jsonc` or an `open-next.config.ts`:
the build stops if one is in `frontend/apps/web/`.

## Why Workers and not Pages

The app is not a static site. It is Next.js 16 with `output: "standalone"`, a server rewrite of
`/api/:path*`, security headers set in `next.config.ts`, and seven routes with a dynamic segment
whose IDs exist only at run time (`/skills/[skillId]/…`, `/skills/jobs/[jobId]…`,
`/skills/requests/[requestId]/…`).

| Option | Verdict |
|---|---|
| **Cloudflare Pages, static export** (`output: "export"`) | No. A static export needs every dynamic ID at build time (`generateStaticParams`), and job and request IDs are created by the API. It also drops `rewrites()` and `headers()`, which are the same-origin API and the CSP. Frontend would have to move every ID into a query string |
| **Cloudflare Pages, `next-on-pages`** | No. Deprecated: Cloudflare sends Next.js apps to Workers |
| **Cloudflare Workers + OpenNext** (chosen) | Yes, with one Frontend config change (below). Free plan. `wrangler preview` creates and deletes one named Preview per PR on `*.workers.dev`. The bundle is 5.4 MiB raw, 1.1 MiB gzipped (Free plan limit: 64 MiB raw) |
| **Vercel Hobby** (the alternative) | Runs Next.js as is and makes previews with no adapter. But the Hobby plan is for personal, non-commercial use, its previews sit behind Vercel login by default, and it needs a Vercel account linked to the GitHub org. Kept as the fallback if OpenNext stops working |

Cloudflare recommends `vinext` (Next.js on Vite) for **new** apps on Workers. It replaces `next build`
with a different toolchain, which is Frontend's decision, not a preview detail. OpenNext keeps
`next build`.

## How a preview reaches the API

```
browser ──https──> pr-12-skillforge-web-preview.<sub>.workers.dev   (the Preview: Next.js in the Worker)
                    ├─ pages, JS, CSS: from the Worker and its static assets
                    └─ /api/*  ── fetch ──> https://56-228-58-27.sslip.io/api/*   (staging, OPS-04)
                                             Caddy ─> web (Next rewrite) ─> api
```

- `frontend/apps/web/lib/api/client.ts` uses `NEXT_PUBLIC_API_BASE_URL`, which is empty by default, so the
  browser calls same-origin `/api/...`. The job-progress page also opens `EventSource('/api/v1/design-runs/<id>/events')`
  with a hard-coded relative path.
- `next.config.ts` rewrites `/api/:path*` to `API_INTERNAL_URL`, which is read **at build time**. The
  workflow sets it to `PREVIEW_API_ORIGIN` (the repo variable, default `https://56-228-58-27.sslip.io`).
  The Worker then proxies `/api/*` to staging.
- So the browser never leaves the preview's own origin. There is no CORS, the CSP's `connect-src 'self'`
  still holds, and Backend's session cookie (host-only, `HttpOnly; Secure; SameSite=Lax`) becomes a
  first-party cookie of the preview host. A direct cross-origin call from `*.workers.dev` to `sslip.io` would need
  CORS with credentials, `SameSite=None` cookies (third-party: blocked by Safari and by any browser
  that blocks third-party cookies), a CSP change, and an SSE change. That design is rejected.

Checked locally, on Windows and on Linux (`node:24.21.0-bookworm`, the `.nvmrc` version). The test
used the `build` job's own steps on Frontend `3d46741` with its own lock (`next` 16.4.6), the two
changes below, and a fake API behind the `/api` rewrite. The proxy forwards `Cookie`, `Origin` and
`X-CSRF-Token`, and sends the API's own `Host`. `Set-Cookie` comes back unchanged. SSE streams: events
sent 1.5 s apart arrived 1.5 s apart. The page headers (CSP, `X-Frame-Options`, HSTS) are intact.
Not yet checked: a real Cloudflare deployment and the real staging host.

## What Frontend must change

1. **Turn `cacheComponents: true` off** in `next.config.ts`, and `partialPrefetching` with it.
   OpenNext says "Cache Components are not fully supported on Cloudflare yet"
   ([opennextjs-cloudflare#1318](https://github.com/opennextjs/opennextjs-cloudflare/pull/1318)). With it on, the
   built Worker answers **500 on every page**: workerd cancels the request ("code had hung and would
   never generate a response"). Off, every page answers 200. The `build` job runs the Worker
   locally before deploying, and names this cause when it sees that error.
   The app uses no `"use cache"`, `cacheLife` or `cacheTag`. The flag only gives the seven
   dynamic pages a prerendered `<Suspense>` fallback shell. Turning it off makes them render per request,
   on staging and production too, because there is one `next.config.ts`. So this is Frontend's call.
   The other choice is no previews until OpenNext supports it.
2. **Fix the existing build failure, which has nothing to do with previews.** On the Frontend branch, `next build` fails its type check on
   `apps/web/test/job-progress.test.tsx`: it uses `toBeInTheDocument` and similar matchers, but the lock has no
   `@testing-library/jest-dom` types. Add the types, or leave `test/` out of `tsconfig.json`'s build.

Frontend adds no dependency and no file for previews: the workflow installs OpenNext and wrangler
with `--no-save`.

**Next.js version.** OpenNext is pinned at 1.20.20 (accepts `next >=16.4.5`; Frontend has 16.4.6).
OpenNext 1.21.x needs `next >=16.5.2`. 16.5.2 came out on 15 Dec, so the 14-day cooldown below rules it out
until 29 Dec. Whoever moves this folder's pins to 1.21.x must first have Frontend on 16.5.2 or later.
The build stops with OpenNext's "unsupported Next.js version" message otherwise.

## What Backend must change

1. **Accept the preview origins in `require_browser_origin`** (`backend/app/api/routes/auth.py`).
   It allows exactly one `Origin`, `PUBLIC_BASE_URL`. The browser on a preview sends
   `Origin: https://pr-<N>-skillforge-web-preview.<sub>.workers.dev`, so
   `POST /api/v1/auth/browser/register`, `/browser/login` and `/logout` return **403** from a
   preview. Proposal: an optional setting, for example `BROWSER_EXTRA_ORIGIN_REGEX`, full-match only,
   **empty by default and in production**. Staging sets it to
   `^https://pr-[0-9]+-skillforge-web-preview\.<sub>\.workers\.dev$` (DevOps gives `<sub>` once the
   account exists). Only this account can create names under its `workers.dev` subdomain, so the
   pattern cannot match a stranger's site. Everything else in the session model works as is.
2. **No CORS, no cookie change.** Do not add `CORSMiddleware` or `SameSite=None` for previews:
   requests are same-origin through the proxy.
3. **OAuth (GitHub, Google) does not work on previews.** The callback URL comes from
   `PUBLIC_BASE_URL`, so it lands on staging, not on the preview. Previews use email and password.
   No change is asked.
4. Nothing for rate limits: Backend's quotas are per user, not per IP. Through the proxy, every
   preview request arrives from a Cloudflare address.

Until (1) lands, previews show every page, and anything that needs no login works against staging.
Sign-in fails with 403.

## One-time setup (the user, in a browser)

1. **Cloudflare account.** Sign up at dash.cloudflare.com (free, email only, no card). Use a team
   address you control, not a personal one.
2. **workers.dev subdomain.** Dashboard → **Workers & Pages** → on first visit, pick the account's
   `workers.dev` subdomain (for example `skillforge`). It becomes `<sub>` in every preview URL, and goes into
   Backend's origin pattern.
3. **API token.** Dashboard → profile icon → **My Profile → API Tokens** (or **Manage Account →
   Account API Tokens**) → **Create Token** → template **Edit Cloudflare Workers** → **Account
   Resources:** *Include → this account only*. **Zone Resources:** *none needed* (no domain). Set
   an expiry date (and rotate before it, below). Copy the token once.
   The template grants more than previews need, but it is what Cloudflare documents for CI. A
   custom token with **Account → Workers Scripts → Edit** (+ **Account Settings → Read**) should be
   enough; try it first if you prefer least privilege.
4. **Account ID.** Dashboard → **Workers & Pages** → right column **Account ID** → copy.
5. **GitHub.** Run `bash devops/github/setup-org.sh` (creates the `preview` environment, no rules)
   or create it by hand: repo → **Settings → Environments → New environment** → `preview`. Then in
   `preview` → **Environment secrets → Add secret**:
   - `CLOUDFLARE_API_TOKEN`: the token from step 3
   - `CLOUDFLARE_ACCOUNT_ID`: the id from step 4
6. Optional: repo **Settings → Secrets and variables → Actions → Variables → New repository variable**
   `PREVIEW_API_ORIGIN` if staging moves (default `https://56-228-58-27.sslip.io`, `https://` only).

Without step 5, `build` still runs on every Frontend PR, and `deploy` and `cleanup` print a notice and pass.

## Rollout

- The workflow runs from the PR's **base** branch. So Frontend PRs into `Frontend` get previews only after
  this file is on `main` and `main` is merged into `Frontend`. PRs into `main` that change `frontend/`
  get previews once it is on `main`.
- It is not part of `ci-ok`: a failing preview never blocks a merge.
- Fork PRs and Dependabot PRs get no secrets, so they get no previews. Forks are skipped; Dependabot's
  `deploy` prints the notice.

## Limits and cost

- Workers Free: 100,000 requests a day for the whole account, 10 ms CPU per request (streaming a
  proxied response costs almost none), 100 Previews per Worker (the oldest is deleted beyond that), and
  100 deployments per Preview. `cleanup` deletes each PR's Preview, so the count stays near the number of open PRs.
- Previews are public: anyone with the URL can open them, like staging itself. They show
  unreleased UI. Cloudflare Access (free up to 50 users) can put a login in front later.
- `wrangler preview` is in open beta (wrangler 4.135+). Pinned here at 4.171.0.

## Versions

`package.json` pins exact versions, and `package-lock.json` was made with
`npm install --package-lock-only --before=<date>`, so the whole tree is at least 14 days old: the
Dependabot cooldown rule (`.github/dependabot.yml`). The `build` job's `--no-save` install uses
`--before` "14 days ago" for the same reason. Dependabot updates this folder (`/devops/previews`).
For a bump: update both pins, run the lock command again, and check that the PR's `build` job passes.

## Security

- `build` runs the PR's code (npm install scripts, `next.config.ts`) with **no secrets** and a
  read-only token. `deploy` and `cleanup` hold the Cloudflare token but run no PR code. They use wrangler
  from this folder's lock file (`npm ci --ignore-scripts`) and upload the built files.
- The token lives in the `preview` environment, so only jobs that name `preview` can read it. A
  same-repo PR can still edit the workflow itself, as with every repository secret. The token is
  scoped to one free account that holds nothing but this Worker.
- Rotation: create a new token (step 3), replace the `preview` secret, delete the old token. A PR
  push checks it.
- If the token leaks, delete it in Cloudflare first, then follow [`../secrets.md`](../secrets.md).

## Not verified yet (first real run)

Everything above was run locally, except the parts that need the account:
- the exact JSON shape of `wrangler preview --json` (the workflow reads `.preview.urls[0]` as
  Cloudflare's example does, and falls back to the first matching URL in the output);
- `wrangler preview delete --worker-name` with no config file, and its "not found" message (the workflow
  treats `not found` / `does not exist` as nothing to delete);
- whether the token template's permissions are enough for Previews (Cloudflare says "edit Workers
  Scripts and the resources used by the Preview": this Worker uses none);
- the real staging host behind the proxy (the staging stack is not applied yet).
