# P1-1 sign-in limits, P2-6 account and project delete

## P1-1: rate limits on sign-in and sign-up

`POST /auth/login`, `/auth/register`, `/auth/browser/login` and `/auth/browser/register`
count each attempt per client IP and per email, in a minute window and a day window, with
the BE-13 Redis quota script (`backend/app/services/auth_rate_limit.py`). The JSON and
browser routes share one budget. The check runs before the password is hashed or compared.

| Bucket | Per minute | Per day | Settings |
|---|---|---|---|
| Sign-in per IP | 30 | 1000 | `AUTH_LOGIN_PER_IP_PER_MINUTE`, `AUTH_LOGIN_PER_IP_PER_DAY` |
| Sign-in per email | 10 | 100 | `AUTH_LOGIN_PER_EMAIL_PER_MINUTE`, `AUTH_LOGIN_PER_EMAIL_PER_DAY` |
| Sign-up per IP | 20 | 200 | `AUTH_REGISTER_PER_IP_PER_MINUTE`, `AUTH_REGISTER_PER_IP_PER_DAY` |
| Sign-up per email | 5 | 20 | `AUTH_REGISTER_PER_EMAIL_PER_MINUTE`, `AUTH_REGISTER_PER_EMAIL_PER_DAY` |
| Account delete per user | 5 | 20 | `AUTH_DELETE_PER_USER_PER_MINUTE`, `AUTH_DELETE_PER_USER_PER_DAY` |

- Over a limit: `429`, `{"detail": "...", "error_code": "rate_limited"}`, `Retry-After` in seconds.
- Redis unreachable: `503`, `error_code: auth_limiter_unavailable`. It fails closed.
- Redis keys are `skillforge:auth-rl:<action>:<scope>:{<sha256 prefix>}:minute|day`; they never
  hold the email or the IP.
- `AUTH_RATE_LIMIT_ENABLED=false` turns the limits off for local work; staging and production
  refuse to start with it (`production_config.py`).
- `/auth/session` (polled on every page load) and `/auth/logout` are not limited.

Headroom: the heaviest known caller is the full perf run (10 Locust users, each registers and
signs in once from one IP within about 10 s). The integration check signs in about 6 times,
smoke once or twice.

The client IP is `request.client.host`. Behind the compose proxies that is the real client only
while uvicorn runs with `--proxy-headers --forwarded-allow-ips <compose subnets>` (OPS-11). If
the proxy chain hid the client, every user would share one per-IP bucket.

## P2-6: DELETE /projects/{id}

Deletes the project and everything under it, in one transaction
(`backend/app/services/project_deletion.py`):

1. `optimization_runs` (BE-22) on its spec versions (the spec or the best candidate) or on its
   evaluation runs
2. `evaluation_runs` on its spec versions or repositories (scores and artifacts cascade)
3. `jobs`, 4. `artifacts`, 5. `compilation_packages`, 6. `compilations`
7. `design_runs` (with `request_text`), 8. `spec_versions`, 9. `repositories`, 10. `projects`

It answers `409 project_busy` while a design run is queued, running or retry_later, or a job,
evaluation run or optimization run is queued or running. Jobs are never cancelled. The foreign keys stay RESTRICT;
`test_project_deletion.py` fails when a new key into these tables is not covered.

`safety_block_log` rows stay (ids only, P0-1).

## P2-6: DELETE /auth/me

Body: `{"password": "..."}`, or `{"confirm_email": "..."}` for an account without a password
(GitHub or Google only). Cookie sessions also need `X-CSRF-Token` and a valid `Origin`.

| Status | error_code | When |
|---|---|---|
| 204 | | deleted; the session cookie is cleared |
| 403 | `password_incorrect` / `confirmation_mismatch` | wrong confirmation |
| 409 | `project_busy` | a project has work queued or running: nothing is deleted |
| 409 | `last_admin` | the only active administrator |
| 429 | `rate_limited` | more than 5 tries a minute or 20 a day |

Order (`backend/app/services/account_deletion.py`): every owned project as above, the user's
ratings, the user's skills, `skill_requests`, `oauth_identities`, the user. Skills that are
public, taken down, on retention hold or have package rows are kept with the owner detached
(`user_id` null, `author_deleted_at` set, `request_id` null); the registry answers
`"user_id": null, "author_deleted": true`. Private drafts are deleted with their versions and
ratings. JWTs and other browser sessions stop working because the user row is gone.

## Files: storage_deletions and the purge command

A delete queues its files in `storage_deletions` in the same transaction: each compilation
package object key, each compilation's folders under `ARTIFACTS_DIR` (`<id>`,
`workspaces/<id>`) and each evaluation run's `benchmark_runs/<id>`. The API removes them right
after the commit. A failure keeps the row with `attempts`, the error class and a later
`next_attempt_at` (2, 4, 8 ... minutes, at most a day).

Retry what is left:

    python -m backend.app.services.storage_purge

Exit 0: every due row removed. Exit 1: some failed (they stay queued). Only compilation package
keys (`<project>/<compilation>/<sha256>/package.zip`) and the three folder shapes are accepted,
so a queued row can never remove a registry package.
