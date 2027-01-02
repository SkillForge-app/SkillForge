# FE-04 — Generated API client

**Status:** Generated API types now include Design Runs, SkillSpec versions, Compilation Runs, and Benchmark operations.

**Contract:** [`openapi/openapi.json`](../../openapi/openapi.json), OpenAPI 3.1.0, AgentForge Backend 0.1.0

**Source:** [Backend contract in PR #111](https://github.com/SkillForge-app/SkillForge/blob/46807825a370af545b1f6455ec37cda6901e4a1d/backend/contracts/openapi.v1.json), commit `46807825a370af545b1f6455ec37cda6901e4a1d`

## What FE-04 adds

- `openapi-typescript` generates `apps/web/lib/api/schema.d.ts` from the backend contract.
- `openapi-fetch` creates a typed HTTP client from the generated paths and operations.
- `projectsApi` and `repositoriesApi` expose typed calls for project and repository operations.
- `designRunsApi` exposes create, read, answer, gap-check and decision operations for Design Runs.
- The snapshot in `frontend/openapi/openapi.json` is a copy of Backend's
  `backend/contracts/openapi.v1.json`. The `/evaluations*` and `/optimizations*` paths and their
  clients were removed in P0-6: Backend does not serve them.
- Generated paths also include SkillSpec versions and diff, Compilation Runs and ZIP download,
  Benchmark tasks/runs, and scorecards.
- `npm run api:generate` regenerates the types after an OpenAPI change.
- `npm run api:check` regenerates them and checks for a stale generated file.
- Frontend CI runs that check on every pull request and push to `main`.

The generated schema is the source for request and response types. Do not edit `schema.d.ts` by
hand. The CRUD input aliases in `projects.ts` and `repositories.ts` refer directly to generated
operation request bodies; they do not duplicate the wire schemas.

## Using the client

Browser requests use the same-origin `/api` path by default (`NEXT_PUBLIC_API_BASE_URL` is empty).
Next.js rewrites that path to the API server, so a Codespaces browser never needs to reach the
private `api:8000` service directly. During local `next dev`, the default rewrite target is
`http://127.0.0.1:8000`; Docker builds set it to `http://api:8000`. Set `API_INTERNAL_URL` only
when the server-side target differs. Set `NEXT_PUBLIC_API_BASE_URL` only when intentionally calling
an external API origin directly.

```ts
import { createApiClient } from "@/lib/api/client";
import { projectsApi } from "@/lib/api/projects";

const api = projectsApi(createApiClient());
const { data, error } = await api.get(projectId);
```

The API functions return the typed `{ data, error, response }` result from `openapi-fetch`; a page
should handle loading, validation errors, network failures, and success before updating the UI.

## Backend behavior confirmed on 1 November 2026

- Projects and Repositories endpoints currently do not require authentication. This describes the
  current implementation; it does not settle the final product security model.
- `404` means a project or repository was not found.
- Deleting a project returns `409` when related records prevent deletion. Repositories are not
  cascade-deleted, so they must be deleted first; other related records can also prevent deletion.
- `422` covers validation errors, including `null` for a required field. The `detail` value can be
  a string or an array, depending on the error source.
- In `PATCH`, omitted fields stay unchanged. `null` clears Project `description` or Repository
  `default_branch`; `name`, `provider`, and `repository_url` cannot be null.
- `provider` is currently a free string from 1 to 50 characters.
- Local development proxies `/api/*` to `http://127.0.0.1:8000`; Compose and Codespaces proxy `/api/*`
  to the private `api:8000` service. DevOps does not have a fixed staging hostname; each Codespace receives
  its own web URL.

## Current contract boundary

The local contract was copied from the `be-03-openapi-contract` branch at the source commit listed
above. It is the Frontend's current contract snapshot; re-fetch it and regenerate the types when
Backend updates or merges the contract. Do not hand-write `schema.d.ts`.

## Contract items to confirm with Backend

- The updated contract now correctly makes `ProjectUpdate.name`, `RepositoryUpdate.provider`, and
  `RepositoryUpdate.repository_url` optional but non-nullable, and gives
  `DesignRunResponse.status` the agreed enum. The regenerated types reflect both fixes.
- `DesignRunResponse.progress`, `questions`, and `issues` are still arrays of arbitrary objects
  (`additionalProperties: true`). Please confirm whether this is intentional for v1 or publish
  typed item schemas so the generated client can validate the fields the progress and question UIs
  consume.
- Error responses now include `404`/`409` where defined, and validation `detail` supports a string
  or an array. Continue handling unknown response bodies safely.

List operations currently return arrays without pagination. This is fine for an initial small
workspace; add pagination before project/repository lists can grow large.
