# Analytics event schema (DE-12), version 5: the agreed contract

> **Version 5 replaces every earlier draft of this file (v1 to v4).** Where an older text said something else, this file counts. The older text was removed or rewritten here; the history is in git.

> **THIS IS A CONTRACT. Producer: Data Engineering. Consumers: Frontend and Backend. It needs a pull request approved by Frontend and Backend (label `contract-change`, review requested from both) before anything is applied.**
> The contract is merged (#153 and #170). **The table is not applied yet:** `db/schema-draft.sql` and the views are not changed; the migration is Backend's. The SQL below is a **proposal for that migration**, tried on PostgreSQL.

Status: **Agreed contract, version 5 (merged in #153 and #170). The table is not applied yet: the migration is Backend's.**
A decision that Backend has not confirmed is marked **proposed**; a decision without that mark was confirmed by the person named. The one still proposed: decision 11.
DE-12 in the task plan: *event schema and dashboards*. **Done when: the dashboard is used in the weekly review.** Needs: BE-18.

**Tried locally on 13 December 2026 (PostgreSQL 18):** `data/tests/test_analytics_sql.py` applies the SQL below (table, checks, `analytics.valid_platforms()`, the writer and the three dashboard queries) on small data, and `data/tests/test_analytics_contract.py` checks the five JSON Schemas: **67 passed (24 SQL and 43 schemas).** **A deliberate break:** with the `CASE` taken out of `valid_platforms()` (so that it gives NULL for a missing list), **2 of the 24 SQL tests failed** (a request event with no `platforms`, and the function on its own); with the `CASE` back, 24 passed. **Not tried:** a role that is not a superuser, the monthly partitions, and the real writer of Backend.

## Decisions of 13 December 2026

| # | Decision | State |
|---|---|---|
| 1 | **Five events:** `skill_request_started`, `skill_request_completed`, `skill_request_failed`, `skill_package_downloaded`, `skill_rated`. There is **no** `skill_taken_down`. | Frontend, 8 December |
| 2 | **Platforms:** `claude_code`, `codex`, `chatgpt`, `generic`. | Backend agreed (BE-23) |
| 3 | **`platforms[]`** (an array) is in the `skill_request_*` events **only**: at least one element, none twice. | **Agreed:** Backend (Abdo), 21 December, review on #153 (platforms) |
| 4 | **The `platform` column** of the table is **nullable**; it is **required** for `skill_package_downloaded` only (a `CHECK`); for `skill_rated` it is **optional** (decision 16). *DE's addition:* for the three `skill_request_*` events it must be **empty** (their platforms are in `platforms[]`), so a request is never counted twice. | **Agreed:** Backend (Abdo), 21 December, review on #153 (platforms) |
| 5 | **Counting:** requests, completed and failed are counted **per platform with `unnest`** of `platforms[]`: a request for two platforms counts once for each. **The cost is the total of the request**, not a cost per platform; the dashboard does not split cost by platform. | **Agreed:** Backend (Abdo), 21 December, review on #153 (platforms, cost) |
| 6 | **Who writes:** `skill_request_started` is written by the **API** (`source = 'api'`). `skill_request_completed` and `skill_request_failed` are written by the **execution side (the worker)**, through **Backend's writer**, with `source = 'worker'`. **One exception, decision 15:** a failure that happens before the worker starts is written by the API. | **Agreed:** Backend (Abdo), 21 December, review on #153 (event ownership) |
| 7 | **`budget_exceeded`** is a `skill_request_failed` with `failure_code = 'budget_exceeded'`. It may carry `cost_usd`: what was spent until the stop. **`cost_usd` is allowed on a failed event only for this code** (the schema refuses it for any other code). | AI agreed, 19 December. **Agreed:** Backend (Abdo), 21 December, review on #153 (failure codes, cost) |
| 8 | **`cost_usd`:** model calls (LLM) **only**, in USD, **6 decimals**, **once**, on `skill_request_completed` (and on a `budget_exceeded` failure, see 7). If the price of a model is not known, **the field is left out.** | Backend and AI, 2 and 25 November (the rule); the failed request and the missing price: AI agreed, 19 December. **Agreed:** Backend (Abdo), 21 December, review on #153 |
| 9 | **Retention:** raw events **13 months**; aggregates **24 months**, **without `actor_key`**. | **Agreed:** Backend (Abdo), 2 January 2027 (policy and contract; the deletion mechanism is still to be verified). (On 2 December Backend had said that no number was approved.) |
| 10 | **Deletion of a user's events:** Backend computes the `actor_key` (HMAC) and deletes within **30 days** of the account's deletion. Changing the HMAC secret makes the old events anonymous (the key can no longer be recomputed). | HMAC: Backend, 2 December. The 30 days: **Agreed:** Backend (Abdo), 2 January 2027 (policy and contract; the deletion mechanism is still to be verified). The function that deletes is in "Deleting a user's events" below. |
| 11 | **`schema_version = 1`** for all five events. **Compatibility:** inside a version, only **an optional field may be added**. A rename, a removal, a type change or a new required field is a new version. | proposed 13 December, to confirm in the PR review |
| 12 | **How the event is written** (a SQL function or a Python package) is **Backend's decision**; the contract (the events, the fields, the schemas) does not change with it. | **Backend's decision** (Abdo, 2 January 2027) |
| 13 | **`cost_usd` is a decimal string** (`"0.123456"`), not a JSON number: a number loses exactness for money (the dashboard casts it with `::numeric`). **At most 6 decimals, not negative** (no sign), LLM model calls only, **left out when the price of the model is not known**. Frontend keeps it as a **string**: no conversion to `Number`, no floating point arithmetic. | **Agreed:** Frontend (14 December), AI (Zaid, 15 December), Backend (Abdo, 18 December) |
| 14 | **`failure_code` is an open code with the pattern `^[a-z][a-z0-9_]{0,63}(\.[a-z][a-z0-9_]{0,63})?$`**: a name, or a name, **one dot** and a category (`blocked.<category>`); never an error text. **The list is not closed in the schema** (a pattern, not an enum; a new code needs no new `schema_version`). The **known codes** (worker, compiler, AI) are listed in "The five events". Frontend shows a **general message** for any code it does not know. | Worker codes: Backend (Abdo), 17 December. AI's codes: Zaid, 15 December. Frontend: 14 December. **The compiler's codes are proposed by Backend and not yet tied to the execution** |
| 15 | **A failure before the worker starts** (for example `budget_exceeded` or `invalid_request` found by the API) is a `skill_request_failed` written by **Backend's API**: `producer = 'backend'`, `source = 'api'`. Otherwise it stays `producer = 'worker'`, `source = 'worker'`. No other pair is accepted (the schema pairs them: worker with worker, backend with api). Only for `budget_exceeded` may it carry `cost_usd` (decision 7). | **Backend decision (Abdo), 21 December**, review on #153 |
| 16 | **A download and a rating are about a skill version.** `skill_package_downloaded` and `skill_rated` carry **`skill_id` (uuid) and `skill_version` (integer, from 1), both required** in `properties`. **`request_id` is optional** on both, and is the `skill_requests.id` (not `design_runs.id`). **On `skill_rated` the `platform` column is optional** (a rating is of the skill version as a whole); on `skill_package_downloaded` it stays required. **This changes v1 before anything is applied, so `schema_version` stays 1.** | **Backend decision (Abdo), 2 January 2027** |

Decisions 13 and 14 were first choices of DE, inside the decisions of 13 December. Decision 15 is Backend's (21 December) and decision 16 too (2 January 2027). Decisions 9, 10 and 12 were agreed by Backend on 2 January 2027. Decision 11 (`schema_version`) stays proposed.

## Design

- **One append-only table of events**, `analytics.events`, partitioned by month (assumption: a partition can be dropped for retention; a deletion by `actor_key` is the exception).
- **One envelope for all events**, the event's own fields in `properties jsonb`. A new event or a new optional property needs no migration.
- **Each event has a `schema_version`** (1 for the five). Compatibility: decision 11.
- **Validation** is done by the writer (Backend's), against the JSON Schema of the event, kept in `data/contracts/analytics/v1/`. The database only enforces the envelope and refuses a short list of names that usually carry personal data.
- **Idempotent:** the producer creates `event_id`; sending the same event twice is harmless (`ON CONFLICT DO NOTHING`). On a retry the producer sends **the same `event_id` and the same `occurred_at`** (Backend, 2 December).

## Privacy (no personal data in any payload)

- **Never in `properties`:** names, emails, IP addresses, user agents, URLs typed or visited by a user, tokens, and **any free text typed by a user** (the request, a comment). The table refuses the property names `email`, `name`, `user_name`, `password`, `token`, `prompt`,
  `request_text`, `comment`, `text`, `url`, `ip`, `ip_address` and `user_agent`. This is a safety net; it cannot see personal data hidden under another name, so **each JSON Schema lists the allowed fields and nothing else** (`additionalProperties: false`).
- **Only** ids, counts, numbers, booleans and values from a closed list (`platform`, `platforms`, `rating`) or a code (`failure_code`).
- **`actor_key`** is an anonymous key made by Backend: `hex(HMAC-SHA256(secret, internal_user_id))`, 64 hexadecimal characters (not the account id in clear, not reversible to an email). `request_id` and `event_id` are random ids, not derived from user data. `request_id` is **not** the same as `actor_key`.
- **Effect of the HMAC (Backend's choice of 2 December):** whoever holds the secret can link events to a user, and Backend can recompute the key to delete a user's events; changing the secret cuts the link to the old events.
- A rating carries only the number 1 to 5: no comment and no flag about one.

## The five events (v1)

`uuid`, `int` and `text` are JSON strings or numbers; `cost_usd` is a decimal string (decision 13). **req** = required. Every event also has the envelope: `event_id`, `event_name`, `schema_version`, `occurred_at`, `producer`, `source`, `actor_key` (optional, or null), `properties`.
`request_id` is one random uuid that ties the events of one request together (it is the `skill_requests.id`); it is not the user's id. On a download and a rating it is **optional**: those two events are about a skill version (`skill_id`, `skill_version`), not only about a request.

| Event | `producer` / `source` | `platform` column | Properties |
|---|---|---|---|
| `skill_request_started` | `backend` / `api` | empty | `request_id` uuid **req**; `platforms` array **req** (1 to 4 of the four values, no duplicate); `domain` text (one value, optional; its rule is copied from the database, see below) |
| `skill_request_completed` | `worker` / `worker` | empty | `request_id` **req**; `platforms` **req**; `duration_ms` int ≥ 0; `cost_usd` (decimal string, at most 6 decimals, not negative; the whole request, LLM only; left out if the price is unknown); `input_tokens` int ≥ 0; `output_tokens` int ≥ 0; `model` text |
| `skill_request_failed` | `worker` / `worker`, **or `backend` / `api`** for a failure before the worker starts (decision 15) | empty | `request_id` **req**; `platforms` **req**; `failure_code` code **req** (pattern of decision 14); `duration_ms` int ≥ 0; `cost_usd` (**allowed only when `failure_code` is `budget_exceeded`**: what was spent until the stop; same form, left out if the price is unknown) |
| `skill_package_downloaded` | **`backend` / `api`** (the schema also accepts `frontend`; see below) | **required** | `skill_id` uuid **req**; `skill_version` int ≥ 1 **req**; `request_id` uuid (optional: the `skill_requests.id`) |
| `skill_rated` | **`backend` / `api`** (the schema also accepts `frontend`; see below) | optional | `skill_id` uuid **req**; `skill_version` int ≥ 1 **req**; `rating` int **req**, a whole number from 1 to 5; `request_id` uuid (optional) |

- **`failure_code`: the known codes (Backend, Abdo, 17 December; AI, Zaid, 15 December).** A list of what is known, **not a closed list**: the JSON Schema checks the **pattern**, so a new code needs no new `schema_version`, and Frontend shows a general message for a code it does not know. A code that two sides send is written once.
  - **Worker** (Backend, 17 December; the five marked * are also AI's): `queue_unavailable`, `worker_failure`, `pipeline_initialization_failed`, `internal_error`, `gap_check_unavailable`, `clarification_loop`, `missing_safety_clearance`, `safety_clearance_mismatch`, `missing_analysis`, `open_questions`*, `empty_result`, `invalid_spec`*, `description_refused`, `provider_unavailable`*, `budget_exceeded`*, `deadline_exceeded`*, `job_timeout`.
  - **Compiler** (**proposed by Backend**; it will be tied to the execution by a structured `error_code`, not yet): `compile_timeout`, `compile_dependency_unavailable`, `package_storage_unavailable`, `package_creation_or_storage_failed`, `compile_failure`, `executor_failure`.
  - **AI only** (Zaid, 15 December): `invalid_request`, `not_screened`, `retry_later`, and `blocked.<category>` (for example `blocked.prompt_injection`; the categories are AI's and can grow).
  - **A failure to clean up files is not a code.** It is extra information in the log, not a field in the event's `properties`.
- **Names:** these five are the only names. The old names are gone: `skill_requested` is now `skill_request_started`; `skill_generated` is split into `skill_request_completed` and `skill_request_failed`; `skill_downloaded` is now `skill_package_downloaded`. `retrieval_called` and `crawl_run_finished` are **not part of this contract**: crawl health stays in `knowledge.crawl_runs` (DE-11).
- **`rating`** is a whole number from 1 to 5. There is **no** feedback text and no flag about one: **no payload may carry personal data, the user's own text, or written feedback.**
- **`cost_usd`** is the cost of the **LLM model calls only**, once per request, in **USD, a decimal string with at most 6 decimals and not negative** (decision 13); it is left out when the price of the model is not known. It is not a cost per platform. Total model spend = the cost of the completed requests **plus** the cost of the `budget_exceeded` failures. **Who has the cost (AI, Zaid, 19 December):** the gateway computes it (`total_usd` of the usage tracker, which is also what raises `budget_exceeded`), so `cost_usd` is available to Backend; the field is left out **only** when the model has no price. **The budget** is `skill_budget_usd` in `ai/core/ops/environments.yaml` (AI-20, E17): at 19 December **0.50 USD in production, 1.00 in staging and 5.00 in dev**. It is changed in that file, by a pull request, so **this contract points to the file and does not copy a number**. When it is used up, the answer is `budget_exceeded`.
- **Who writes a download and a rating (Backend, 2 January 2027):** Backend writes both, from its endpoints, with `producer = 'backend'` and `source = 'api'`. **The interface sends no event.** The schemas of the two events still accept `producer = 'frontend'`, and are left as they are; **the agreed producer is `backend`**.

## Files (`data/contracts/analytics/v1/`)

One JSON Schema (draft 2020-12, `additionalProperties: false`) per event, for **the whole event as written**: the envelope and `properties`.
`skill_request_started.schema.json`, `skill_request_completed.schema.json`, `skill_request_failed.schema.json`, `skill_package_downloaded.schema.json`, `skill_rated.schema.json`.
They fix the `producer` and `source` of each event (for `skill_request_failed`: `worker`/`worker` or `backend`/`api`, an `if/then` in the schema, decision 15; and `cost_usd` only with `failure_code = budget_exceeded`, also an `if/then`), `schema_version` as `1`, the four platforms, and the `platform` column (required for the two user events, **not allowed** for the three request events).
**`domain`:** the pattern `[^ ]` (at least one character that is not a space) is **copied from `knowledge.is_valid_domains()`** in `db/schema-draft.sql`, which asks of each element only that it is not NULL and not empty after `btrim` (spaces); it has **no format** such as `area/sub`, so none is invented here. (The function also asks for one value at least and no repeat, which applies to a list; this event carries one value.)
**Checked** by `data/tests/test_analytics_contract.py` (needs `jsonschema`, now in `[dev]` of `data/pyproject.toml`; no database): the five are valid draft 2020-12 schemas, a correct example of each passes, and the wrong ones are refused (39 cases, each changing one thing, including the pairs of decision 15 and the `cost_usd` rule of decision 7) (an extra field, an unknown platform, empty or repeated `platforms`, a rating outside 1 to 5 or not whole, a negative or 7-decimal cost, a failure code that is a sentence, a wrong version or source, a `platform` on a request event, none on a download, an empty domain).

## Proposed SQL (tried locally on PostgreSQL 18, 13 December: see the top)

```sql
CREATE SCHEMA analytics;

-- A CHECK cannot contain a subquery, so the list of platforms is checked by a function.
CREATE FUNCTION analytics.valid_platforms(p jsonb) RETURNS boolean LANGUAGE sql IMMUTABLE AS $$
    SELECT CASE WHEN jsonb_typeof(p) = 'array' THEN          -- a missing list (NULL) or a non-array is false, not NULL: a CHECK lets NULL through
        jsonb_array_length(p) >= 1
        AND p <@ '["claude_code", "codex", "chatgpt", "generic"]'::jsonb
        AND jsonb_array_length(p) = (SELECT count(DISTINCT v) FROM jsonb_array_elements_text(p) AS t(v))
    ELSE false END
$$;

CREATE TABLE analytics.events (
    event_id       uuid        NOT NULL,                       -- created by the producer: sending the same event twice is harmless
    event_name     text        NOT NULL CHECK (event_name ~ '^[a-z][a-z0-9_]*$'),
    schema_version integer     NOT NULL CHECK (schema_version >= 1),
    occurred_at    timestamptz NOT NULL,                       -- when it happened, by the producer's clock
    received_at    timestamptz NOT NULL DEFAULT now(),
    producer       text        NOT NULL CHECK (producer IN ('frontend', 'backend', 'worker', 'data')),
    source         text        NOT NULL CHECK (source IN ('api', 'worker')),               -- which side wrote the row: user events from the API, execution events from the worker
    platform       text        CHECK (platform IN ('claude_code', 'codex', 'chatgpt', 'generic')),   -- the column of a download (and of a rating, when it is known); a request event has its platforms in properties
    actor_key      text,                                        -- anonymous account or session key, or NULL (system events)
    properties     jsonb       NOT NULL DEFAULT '{}'::jsonb CHECK (jsonb_typeof(properties) = 'object'),
    PRIMARY KEY (event_id, occurred_at),     -- a partitioned table cannot have a unique key without the partition column, so uniqueness of event_id is (event_id, occurred_at);
                                              -- the producer must send the same occurred_at when it retries
    -- the platform is required for a download, optional for a rating (a rating is of the skill version), and must be empty for a request event (its platforms are in properties->'platforms')
    CHECK (event_name <> 'skill_package_downloaded' OR platform IS NOT NULL),
    CHECK (event_name NOT LIKE 'skill_request\_%' OR platform IS NULL),
    -- a request event has a non-empty list of platforms, each of the four, none twice (the JSON Schema checks the same; this is the safety net)
    CHECK (event_name NOT LIKE 'skill_request\_%' OR analytics.valid_platforms(properties -> 'platforms')),
    -- a safety net, not a guarantee: names that usually carry personal data or free text
    CHECK (NOT (properties ?| ARRAY['email', 'name', 'user_name', 'password', 'token', 'prompt', 'request_text', 'comment',
                                    'text', 'url', 'ip', 'ip_address', 'user_agent']))
) PARTITION BY RANGE (occurred_at);

CREATE INDEX events_name_time_idx ON analytics.events (event_name, occurred_at);
CREATE INDEX events_platform_idx ON analytics.events (platform, occurred_at) WHERE platform IS NOT NULL;
CREATE INDEX events_actor_idx ON analytics.events (actor_key) WHERE actor_key IS NOT NULL;

CREATE TABLE analytics.events_default PARTITION OF analytics.events DEFAULT;     -- events with a wrong clock land here, none is lost
CREATE TABLE analytics.events_2026_11 PARTITION OF analytics.events FOR VALUES FROM ('2026-11-01') TO ('2026-12-01');
```

- **Why a function:** a `CHECK` cannot contain a subquery in PostgreSQL, and the duplicate test needs one, so `analytics.valid_platforms()` holds it. It returns `false`, not NULL, for a missing or non-array list: a `CHECK` lets a NULL through, so a request event with no `platforms` would otherwise be accepted (found by reading, while writing the test; the test fails without it: see the top).
- Monthly partitions are created by a small job (not part of this proposal). **Retention:** the raw partitions older than 13 months are dropped; aggregates are kept 24 months without `actor_key` (the aggregate table is not in this proposal).

## The writer (tried on small data: `test_analytics_sql.py`)

Backend owns the write interface and the validation (Backend, 2 December); DE owns the table and the JSON Schemas. **Whether the writer is a SQL function or a Python package is Backend's decision** (decision 12); the contract does not change with it. Either way: the API writes `skill_request_started`, `skill_package_downloaded` and `skill_rated`; the worker's side writes `skill_request_completed` and `skill_request_failed`, through the same writer, with `source = 'worker'`; a failure before the worker starts is written by the API as `producer = 'backend'`, `source = 'api'` (decision 15). The table's `CHECK`s test only the lists of `producer` and `source` and the platform rules; the pairing and the `cost_usd` rule are the **writer's** job (it checks the JSON Schema), so the SQL has nothing to change for decision 15. The writer checks the properties against the JSON Schema, which a SQL function cannot do by itself. A sketch of the SQL form, for the record:

```sql
-- Tried (test_analytics_sql.py). The one place that writes an event.
CREATE FUNCTION analytics.record_event(
    p_event_id uuid, p_event_name text, p_schema_version integer, p_occurred_at timestamptz,
    p_producer text, p_source text, p_platform text, p_actor_key text, p_properties jsonb
) RETURNS boolean LANGUAGE sql SECURITY DEFINER SET search_path = analytics, pg_temp AS $$
    WITH ins AS (
        INSERT INTO analytics.events (event_id, event_name, schema_version, occurred_at, producer, source, platform, actor_key, properties)
        VALUES (p_event_id, p_event_name, p_schema_version, p_occurred_at, p_producer, p_source, p_platform, p_actor_key, p_properties)
        ON CONFLICT (event_id, occurred_at) DO NOTHING
        RETURNING 1)
    SELECT EXISTS (SELECT 1 FROM ins);          -- true: written; false: it was already there
$$;

-- The function is the ONLY way to write an event: the two roles below have no INSERT on the table. The role names are a proposal;
-- DevOps creates the roles (Backend's API and the worker's side), and Backend and DevOps may name them otherwise.
REVOKE ALL ON FUNCTION analytics.record_event(uuid, text, integer, timestamptz, text, text, text, text, jsonb) FROM PUBLIC;
GRANT USAGE ON SCHEMA analytics TO skillforge_backend, skillforge_worker;
GRANT EXECUTE ON FUNCTION analytics.record_event(uuid, text, integer, timestamptz, text, text, text, text, jsonb) TO skillforge_backend, skillforge_worker;
REVOKE INSERT, UPDATE, DELETE ON analytics.events FROM skillforge_backend, skillforge_worker;
```

(`p_platform` is null for a request event.)

- **`SECURITY DEFINER` with a fixed `search_path`** (`analytics, pg_temp`): the function runs with the rights of the table's owner, so the caller needs no right on the table. `EXECUTE` is taken from `PUBLIC` and given to **`skillforge_backend`** (the API) and **`skillforge_worker`** (the execution side) only. **Neither role has `INSERT` (or `UPDATE` or `DELETE`) on `analytics.events`**: the function is the only road for writing.
- **A failure to record an event (agreed with Backend, Abdo, 2 January 2027).** Recording an event must **never make the user's action fail**: a download or a rating that worked stays successful even if the event was not written. When the write fails, Backend **logs the error and retries with the same `event_id` and the same `occurred_at`**; the function ignores a duplicate (it returns `false`), so a retry is harmless. **Whether the retry runs from an outbox table or from a queue is Backend's choice;** the contract does not change with it.

## Deleting a user's events (decision 10)

Backend computes the `actor_key` and calls this function when an account is deleted (within 30 days). It is the **one** way to delete events by user: the role that writes events needs no `DELETE` on the table. `SECURITY DEFINER` (it runs with the rights of the table's owner), a fixed `search_path`, and `EXECUTE` for Backend's role only. **The role name is a proposal;** DevOps creates the role, Backend and DevOps may give it another name.

```sql
CREATE FUNCTION analytics.delete_actor_events(p_actor_key text) RETURNS bigint
LANGUAGE plpgsql SECURITY DEFINER SET search_path = analytics, pg_temp AS $$
DECLARE n bigint;
BEGIN
    IF p_actor_key IS NULL OR p_actor_key !~ '^[0-9a-f]{64}$' THEN
        RAISE EXCEPTION 'actor_key must be 64 hexadecimal characters' USING ERRCODE = '22023';     -- never delete "everything with a null key" by mistake
    END IF;
    DELETE FROM analytics.events WHERE actor_key = p_actor_key;
    GET DIAGNOSTICS n = ROW_COUNT;
    RETURN n;                                   -- how many events were deleted, to write in Backend's deletion log
END $$;

REVOKE ALL ON FUNCTION analytics.delete_actor_events(text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION analytics.delete_actor_events(text) TO skillforge_backend;
```

It deletes in every partition (a delete on the parent table). **Still to verify with Backend:** that the account deletion calls it within the 30 days, and that a failed call is retried and logged. Events of a user who was never given an `actor_key` (NULL) cannot be found by this function, by design.

## Weekly dashboard: definitions and SQL (the three queries are run by `test_analytics_sql.py` on small data)

Indicators are per `platform` and per week, except the cost. `finished = completed + failed`. **Requests, completed and failed are counted per platform by `unnest` of `platforms[]`**: a request for two platforms counts once for each, so **the sum over platforms is more than the number of requests**. Downloads and ratings use the `platform` column.

| Indicator | Definition |
|---|---|
| Requests | count of `skill_request_started`, per platform |
| Success rate / failure rate | `completed / finished` and `failed / finished`, per platform (requests still running are not in the rate) |
| Downloads and download rate | count of `skill_package_downloaded`; downloads / `completed`, per platform |
| Cost | **all platforms together**: `sum(cost_usd)` of completed requests, the average per completed request, and the spend of `budget_exceeded` failures |
| Ratings | count of `skill_rated`; distribution of 1 to 5 and the average, **per week** (a rating is of a skill version, so not per platform); per skill version when one is looked at: `properties ->> 'skill_id'` and `'skill_version'` |

```sql
-- Tried (test_analytics_sql.py). Weekly review, per platform. A request event counts once for each of its platforms.
WITH per_platform AS (
    SELECT date_trunc('week', e.occurred_at) AS week, e.event_name, p.platform, e.properties
    FROM analytics.events e
    CROSS JOIN LATERAL jsonb_array_elements_text(e.properties -> 'platforms') AS p(platform)
    WHERE e.event_name IN ('skill_request_started', 'skill_request_completed', 'skill_request_failed')
      AND e.occurred_at >= now() - interval '12 weeks'        -- a sane range: a wrong clock lands in the default partition
  UNION ALL
    SELECT date_trunc('week', occurred_at), event_name, platform, properties
    FROM analytics.events
    WHERE event_name = 'skill_package_downloaded' AND occurred_at >= now() - interval '12 weeks'
)
SELECT week, platform,
       count(*) FILTER (WHERE event_name = 'skill_request_started')                                   AS requests,
       count(*) FILTER (WHERE event_name = 'skill_request_completed')                                 AS completed,
       count(*) FILTER (WHERE event_name = 'skill_request_failed')                                    AS failed,
       round(100.0 * count(*) FILTER (WHERE event_name = 'skill_request_completed')
             / NULLIF(count(*) FILTER (WHERE event_name IN ('skill_request_completed', 'skill_request_failed')), 0), 1) AS success_pct,
       round(100.0 * count(*) FILTER (WHERE event_name = 'skill_request_failed')
             / NULLIF(count(*) FILTER (WHERE event_name IN ('skill_request_completed', 'skill_request_failed')), 0), 1) AS failure_pct,
       count(*) FILTER (WHERE event_name = 'skill_package_downloaded')                                AS downloads,
       round(100.0 * count(*) FILTER (WHERE event_name = 'skill_package_downloaded')
             / NULLIF(count(*) FILTER (WHERE event_name = 'skill_request_completed'), 0), 1)          AS download_pct
FROM per_platform
GROUP BY 1, 2 ORDER BY 1 DESC, 2;

-- Tried (test_analytics_sql.py). Cost per week, all platforms together (the cost is the total of a request, not of a platform).
SELECT date_trunc('week', occurred_at) AS week,
       count(*) FILTER (WHERE event_name = 'skill_request_completed')                                                  AS completed,
       sum((properties ->> 'cost_usd')::numeric) FILTER (WHERE event_name = 'skill_request_completed')                  AS total_cost_usd,
       round(sum((properties ->> 'cost_usd')::numeric) FILTER (WHERE event_name = 'skill_request_completed')
             / NULLIF(count(*) FILTER (WHERE event_name = 'skill_request_completed' AND properties ? 'cost_usd'), 0), 6) AS avg_cost_usd_per_success,
       sum((properties ->> 'cost_usd')::numeric) FILTER (WHERE event_name = 'skill_request_failed'
                                                          AND properties ->> 'failure_code' = 'budget_exceeded')       AS budget_exceeded_spend_usd
FROM analytics.events
WHERE event_name IN ('skill_request_completed', 'skill_request_failed') AND occurred_at >= now() - interval '12 weeks'
GROUP BY 1 ORDER BY 1 DESC;

-- Tried (test_analytics_sql.py). Rating distribution, 1 to 5, per week. A rating is of a skill version, not of a platform, so there is no platform here.
WITH rated AS (
    SELECT date_trunc('week', occurred_at) AS week, (properties ->> 'rating')::int AS rating
    FROM analytics.events
    WHERE event_name = 'skill_rated' AND occurred_at >= now() - interval '12 weeks'
)
SELECT week, rating, count(*) AS n,
       round(sum(rating * count(*)) OVER (PARTITION BY week) / sum(count(*)) OVER (PARTITION BY week), 2) AS avg_rating   -- the average of the week, from the grouped rows
FROM rated
GROUP BY week, rating ORDER BY week DESC, rating;
```

An event with a wrong clock lands in the default partition, so a real dashboard filters `occurred_at` and alerts when the default partition is not empty. The average cost counts only the completed requests that have a `cost_usd` (an unknown price leaves the field out). The dashboard tool is still open (plain SQL views, Metabase, Grafana).

## Open questions

**Backend (BE-18):**
1. Decisions 3 to 10 and 12 to 15 are agreed (21 December and 2 January 2027). Still proposed: 11 (`schema_version`).
2. Events are written through `analytics.record_event` by two roles, proposed as `skillforge_backend` and `skillforge_worker` (DevOps creates them; the names may change). Is that the split you want? The outbox or queue for the retry is yours (see "The writer").
3. A new schema `analytics` in the shared database: acceptable? Who owns migrations (which tool) and who runs the monthly partition job and the 13-month drop?
4. Is `internal_user_id` neither an email nor a username? How is the HMAC secret rotated (a rotation makes old events anonymous: decision 10)?
5. `failure_code`: when is the **compiler's** list tied to the execution (a structured `error_code`)?
6. Do you already log requests and costs somewhere? Two sources give two answers to the same question.
7. **Integration tests of the writer and its idempotency** (the same `event_id` and `occurred_at` sent twice writes one row; a wrong `producer`/`source` pair or a `cost_usd` on another code is refused) are **Backend's**: please add them to the writer's tests. DE's `test_analytics_contract.py` and `test_analytics_sql.py` test the schemas and the table, not Backend's writer.

**Frontend:**
8. Which questions should the weekly review answer? Please write them as sentences ("how many requests per platform", "at which step do users leave"); the dashboards follow the questions.
9. How do you identify a visitor before login (a consent banner?). (A rating is of a skill version: decision 16.)

**AI:** answered (Zaid, 19 December): the gateway computes the cost (`total_usd` in the usage tracker), so `cost_usd` is available to Backend; it is left out only when a model has no price (decision 8).

**The owner:** who attends the weekly review and which tool they open. The "Done when" is that the dashboard is *used*.

## Not proposed

Event collection from the browser (a script, a pixel), A/B testing, and per-user profiles.
