# Proposal: analytics event schema (DE-12), version 4 (after Frontend's and Backend's replies)

> **Backend asked to review these proposals before any pull request is opened** (from Backend's reply). Nothing is opened or applied until they have.

> **THIS IS A CONTRACT. Producer: Data Engineering. Consumers: Frontend and Backend. It needs a pull request approved by Frontend and Backend (label `contract-change`, review requested from both) before anything is applied.**
> Today it is a proposal: **nothing is applied**, `db/schema-draft.sql` and the views are not changed.

Status: proposal v4, 22 November 2026 (v1: 17 November, v2: 21 November, v3: Frontend's reply). **Frontend and Backend have answered about the events** (Backend: events come from both sides, see "Who writes"); the five events below come from Frontend's reply, as I understood it. Nothing is agreed until the pull request is approved by both.
Updated 26 November 2026 with AI's reply of 25 November about the cost (see below the events table); who writes `skill_request_completed` and `skill_request_failed` is **open**.
Updated 2 December 2026 with Backend's answers (next section). **Nothing in the SQL or in the JSON Schemas was changed or run by that update.**
Updated 10 December 2026 with the replies of 8 December (section "Replies of 8 December"). **Nothing in the SQL was changed.**

## Backend's answers (2 December 2026)

| Subject | Backend's answer | State |
|---|---|---|
| schema `analytics` in the shared database | accepted **in principle** ("مبدئيًا") | not final: the pull request and the migration tool are still to come |
| who owns what | **Backend owns the write interface and the validation; DE owns the table and the JSON Schemas** | agreed in the answer. **Open:** whether the interface is the SQL function `analytics.record_event` or a Python package (question 8) |
| `actor_key` | `HMAC-SHA256` over the **`internal_user_id`**; **the secret is at Backend** (option (b) of "Who writes") | answered. Effect: Backend can compute the key to delete a user's events; whoever holds the secret can link events to a user, and changing the secret cuts the link to old events |
| `request_id` | **not** the same as `actor_key` | answered |
| `cost_usd` | **LLM calls only**, in dollars, **6 decimals** | as AI had said |
| cost of a failed request (`budget_exceeded`) | **open** | open |
| a retry | **the same `event_id` and the same `occurred_at`** | answers question 9 (needed by `ON CONFLICT (event_id, occurred_at)`) |
| retention | **13 months raw and 24 months aggregated are not approved** | open: no number is agreed |

**Still open in this file:** who writes `skill_request_completed` and `skill_request_failed`; the cost of a failed request; what to send when a model's price is unknown; retention; where the write goes (a role with `INSERT` only or a queue, question 3); Frontend's answers; the dashboard tool; the weekly review owner.
DE-12 in the task plan: *event schema and dashboards*. **Done when: the dashboard is used in the weekly review.** Needs: BE-18.

## Replies of 8 December 2026

Where an older line below says Frontend's answer is missing, this section counts. The contract still needs its pull request, approved by Frontend and Backend.

- **Decided: there is no `skill_taken_down` event.** It is not needed (Frontend).
- **Frontend agreed to the five events and to the `cost_usd` rule** (model calls only, in USD with 6 decimals, once per request, in `skill_request_completed`).
- **Open, not approved: `platforms[]` in the `skill_request_*` events** (Frontend's proposal: one request can ask for several platforms).
  What follows if it is accepted:
  - `cost_usd` stays once, on `skill_request_completed`: it is the total of the request, **not a cost per platform**, so the dashboard cannot split cost by platform;
  - download and rating events keep **one** `platform`;
  - not settled: what the required `platform` column of the table holds for a request event with several platforms, and how requests and success rate are
    counted per platform.

## Design

- **One append-only table of events**, `analytics.events`, partitioned by month (assumption: a partition can be dropped for retention; a deletion by `actor_key` is the exception).
- **One envelope for all events**, the event's own fields in `properties jsonb`. A new event or a new optional property needs no migration.
- **Each event has a `schema_version`.** Inside a version, only additive changes (a new optional property). A rename, a removal or a type change is a new version; the old one is produced until every consumer has moved.
- **Validation of properties** is done by the writer (Backend's endpoint), against one JSON Schema per `(event_name, schema_version)` kept in the repository next to this proposal once approved. The database only enforces the envelope and refuses a short list of names that usually carry personal data.
- **Idempotent:** the producer creates `event_id`; sending the same event twice is harmless (`ON CONFLICT DO NOTHING`).

## Privacy notes (no personal data in any payload)

- **Never in `properties`:** names, emails, IP addresses, user agents, URLs typed or visited by a user, tokens, and **any free text typed by a user** (the request, a comment). The table refuses the property names `email`, `name`, `user_name`, `password`, `token`, `prompt`,
  `request_text`, `comment`, `text`, `url`, `ip`, `ip_address` and `user_agent`. This is a safety net; it cannot see personal data hidden under another name, so the JSON Schema of each event lists the allowed properties and nothing else.
- **Only** ids, counts, numbers, booleans and values from a closed list (for example `outcome`, `platform`, `failure_code`).
- **`actor_key`** is an anonymous key made by Backend (not the account id in clear, not reversible to an email). `request_id` and `event_id` are random ids, not derived from user data.
- **Deletion:** if an `actor_key` can be tied to an account, a deletion request must be able to run `DELETE ... WHERE actor_key = $1` (indexed). Open question 3 of `de-13-user-data.md`. A rating carries only the number 1 to 5: no comment and no flag about one.

## Proposed SQL

```sql
CREATE SCHEMA analytics;

CREATE TABLE analytics.events (
    event_id       uuid        NOT NULL,                       -- created by the producer: sending the same event twice is harmless
    event_name     text        NOT NULL CHECK (event_name ~ '^[a-z][a-z0-9_]*$'),
    schema_version integer     NOT NULL CHECK (schema_version >= 1),
    occurred_at    timestamptz NOT NULL,                       -- when it happened, by the producer's clock
    received_at    timestamptz NOT NULL DEFAULT now(),
    producer       text        NOT NULL CHECK (producer IN ('frontend', 'backend', 'worker', 'data')),
    source         text        NOT NULL CHECK (source IN ('api', 'worker')),               -- which side wrote the row: user events from the API, execution events from the worker
    platform       text        NOT NULL CHECK (platform IN ('claude_code', 'codex')),   -- required in every event: the dashboard is split by it
    actor_key      text,                                        -- anonymous account or session key, or NULL (system events)
    properties     jsonb       NOT NULL DEFAULT '{}'::jsonb CHECK (jsonb_typeof(properties) = 'object'),
    PRIMARY KEY (event_id, occurred_at),     -- a partitioned table cannot have a unique key without the partition column, so uniqueness of event_id is (event_id, occurred_at);
                                              -- the producer must send the same occurred_at when it retries (Backend question 9)
    -- a safety net, not a guarantee: names that usually carry personal data or free text
    CHECK (NOT (properties ?| ARRAY['email', 'name', 'user_name', 'password', 'token', 'prompt', 'request_text', 'comment',
                                    'text', 'url', 'ip', 'ip_address', 'user_agent']))
) PARTITION BY RANGE (occurred_at);

CREATE INDEX events_name_time_idx ON analytics.events (event_name, occurred_at);
CREATE INDEX events_platform_idx ON analytics.events (platform, occurred_at);
CREATE INDEX events_actor_idx ON analytics.events (actor_key) WHERE actor_key IS NOT NULL;

CREATE TABLE analytics.events_default PARTITION OF analytics.events DEFAULT;     -- events with a wrong clock land here, none is lost
CREATE TABLE analytics.events_2026_11 PARTITION OF analytics.events FOR VALUES FROM ('2026-11-01') TO ('2026-12-01');
```

Monthly partitions are created by a small job (not part of this proposal).

## Who writes: both sides, through one shared writer (**not tried**)

Backend's reply: events are written **by both sides**: the **API** writes user events (`skill_request_started`, and the ones from the interface it relays: `skill_package_downloaded`, `skill_rated`), and execution events come from the execution side. **Open:** who writes `skill_request_completed` and `skill_request_failed` (the worker, or a shared service at Backend); an earlier version of this file said the worker, which is not agreed. Each row says which side wrote it with `source` (`'api'` or `'worker'`); if a shared service writes these two, the allowed values of `source` and `producer` must be checked again.

- **`event_id`** is a UUID made by the **producer**, never by the database. It is the key of idempotency: a unique constraint (the primary key above) and the write `INSERT ... ON CONFLICT (event_id, occurred_at) DO NOTHING`, so a retry or a second writer cannot make a duplicate.
  (On a partitioned table the conflict target must contain the partition column. The producer therefore resends the **same** `occurred_at` on a retry. If that is not acceptable, the alternative is a small non-partitioned `analytics.event_ids` table with `event_id` as its key.)
- **One shared writer, so the validation exists once.** My proposal: a SQL function that both sides call, not two copies of the insert:

```sql
-- NOT TRIED. The one place that writes an event. Both the API and the worker call it.
CREATE FUNCTION analytics.record_event(
    p_event_id uuid, p_event_name text, p_schema_version integer, p_occurred_at timestamptz,
    p_producer text, p_source text, p_platform text, p_actor_key text, p_properties jsonb
) RETURNS boolean LANGUAGE sql AS $$
    WITH ins AS (
        INSERT INTO analytics.events (event_id, event_name, schema_version, occurred_at, producer, source, platform, actor_key, properties)
        VALUES (p_event_id, p_event_name, p_schema_version, p_occurred_at, p_producer, p_source, p_platform, p_actor_key, p_properties)
        ON CONFLICT (event_id, occurred_at) DO NOTHING
        RETURNING 1)
    SELECT EXISTS (SELECT 1 FROM ins);          -- true: written; false: it was already there
$$;
```

  The alternative is a Python interface (one function in a shared package) that does the same insert; both need the JSON Schema check of the properties, which a SQL function cannot do by itself. **Who owns the shared writer is Backend question 8.** My view: Backend owns it (they own the API and the worker), DE owns the table and the JSON Schemas.
- **`actor_key`**: **Backend chose (b) on 2 December** (HMAC-SHA256 of `internal_user_id`, secret at Backend); the text of both options stays for the record. The pseudonymous key: either **(a)** a random UUID that Backend generates for an account, kept in a mapping table at Backend (no email or username in analytics), or **(b)** `hex(HMAC-SHA256(secret, internal_user_id))`, computed by Backend from an **internal** user id, never from an email or a username; the secret stays in Backend's secret store.
  **Effect on DE-13 (deleting a user's data):** with **(b)** the key can be recomputed from the user id, so deleting is `DELETE FROM analytics.events WHERE actor_key = <computed>` with no mapping to keep; but whoever has the secret can link events to a user, and rotating the secret breaks the link to old events. With **(a)** nothing can be computed: Backend deletes the mapping row (user to key), after which the events are unlinkable (anonymous), and a hard delete of the events needs the key from that mapping **before** it is removed. Which one is Backend question 2.

## The five events (Frontend's reply; v1 of each; **each still needs its producer's yes**)

`uuid`, `text`, `int` and `numeric` are JSON strings or numbers; an *enum* is a closed list written in the JSON Schema. **req** = required.
**`platform` (`claude_code` or `codex`, more later) is required in every event** (a column of the envelope, not a property), because the dashboard is split by it.
`request_id` is one random uuid that ties the events of one request together; it is not the user's id.

| Event | Producer | Properties (type) | Meaning |
|---|---|---|---|
| `skill_request_started` | backend (written by the API: `source = 'api'`) | `request_id` uuid **req**; `domain` text (AI's `area/sub` value, if known) | a user asked for a skill |
| `skill_request_completed` | **open**: who writes it (the worker, or a shared service at Backend) | `request_id` uuid **req**; `duration_ms` int; `cost_usd` numeric, 6 decimals (see below); `input_tokens` int; `output_tokens` int; `model` text | the skill was generated |
| `skill_request_failed` | **open**: who writes it (the worker, or a shared service at Backend) | `request_id` uuid **req**; `failure_code` enum **req** (a code, never an error text); `duration_ms` int; a cost: **open** | generation failed or was rejected |
| `skill_package_downloaded` | frontend (it is written through the API: `source = 'api'`) | `request_id` uuid **req** | the user downloaded the package |
| `skill_rated` | frontend (it is written through the API: `source = 'api'`) | `request_id` uuid **req**; `rating` int **req**, **a whole number from 1 to 5** | the user rated the result |

- **Names:** these five are the only names. The old names are gone: `skill_requested` is now `skill_request_started`; `skill_generated` is split into `skill_request_completed` and `skill_request_failed`; `skill_downloaded` is now `skill_package_downloaded`. `retrieval_called` and `crawl_run_finished` (data's own) are **not part of this contract**: crawl health stays in `knowledge.crawl_runs` (DE-11), and retrieval use is a separate question for later.
- **`rating`** is a whole number from 1 to 5 (the JSON Schema and the writer refuse anything else). There is **no** `has_comment` and no feedback text: **no payload may carry personal data, the user's own text, or written feedback.**
- **`cost_usd`** (AI's reply, 25 November): the cost of the **LLM model calls only**, recorded **once per request**, in `skill_request_completed`, in **USD with 6 decimals**. It does not come from the interface. `cost_currency` is dropped: the unit is in the name.
- **Budget** (AI's reply): 1.50 USD per skill; when it is used up, the answer is `budget_exceeded`.
- **Open (not decided here):**
  - Is `skill_request_failed` recorded for a failed request, and does it carry the cost already spent? Until then, the cost of failed requests is **not** in these events, so a total of `cost_usd` is not the total model spend.
  - `budget_exceeded`: is it a `skill_request_failed` with `failure_code = 'budget_exceeded'` or something else, and is its cost recorded?
  - How `cost_usd` reaches the event and who writes it (the same question as who writes the two events).
  - What is sent when the price of a model is not known (AI's gateway then logs no cost): leave `cost_usd` out, or something else?
- **Wiring Frontend to the events waits for the final schema.** The interface should not send these events before the pull request is approved and merged.
- **This is a contract** (producer DE; consumers FE and BE): it needs a pull request approved by both before anything is applied.

## Weekly dashboard: definitions and SQL (**all "not tried": not run on any database**)

Every indicator is per `platform` and per week. `finished = completed + failed`.

| Indicator | Definition |
|---|---|
| Requests | count of `skill_request_started` |
| Success rate / failure rate | `completed / finished` and `failed / finished` (requests still running are not in the rate) |
| Downloads and download rate | count of `skill_package_downloaded`; downloads / `completed` |
| Total and average cost of successful requests | `sum(cost_usd)` and `sum(cost_usd) / completed`, over `skill_request_completed`; failed requests are not in it (open, above) |
| Ratings | count of `skill_rated`; average of `rating`; distribution of 1 to 5 |

```sql
-- NOT TRIED. Weekly review, per platform. Each indicator is counted from its own event.
SELECT date_trunc('week', occurred_at) AS week, platform,
       count(*) FILTER (WHERE event_name = 'skill_request_started')                                  AS requests,
       count(*) FILTER (WHERE event_name = 'skill_request_completed')                                AS completed,
       count(*) FILTER (WHERE event_name = 'skill_request_failed')                                   AS failed,
       round(100.0 * count(*) FILTER (WHERE event_name = 'skill_request_completed')
             / NULLIF(count(*) FILTER (WHERE event_name IN ('skill_request_completed', 'skill_request_failed')), 0), 1) AS success_pct,
       round(100.0 * count(*) FILTER (WHERE event_name = 'skill_request_failed')
             / NULLIF(count(*) FILTER (WHERE event_name IN ('skill_request_completed', 'skill_request_failed')), 0), 1) AS failure_pct,
       count(*) FILTER (WHERE event_name = 'skill_package_downloaded')                               AS downloads,
       round(100.0 * count(*) FILTER (WHERE event_name = 'skill_package_downloaded')
             / NULLIF(count(*) FILTER (WHERE event_name = 'skill_request_completed'), 0), 1)         AS download_pct,
       sum((properties->>'cost_usd')::numeric) FILTER (WHERE event_name = 'skill_request_completed') AS total_cost_usd,
       round(sum((properties->>'cost_usd')::numeric) FILTER (WHERE event_name = 'skill_request_completed')
             / NULLIF(count(*) FILTER (WHERE event_name = 'skill_request_completed'), 0), 6)         AS avg_cost_usd_per_success,
       count(*) FILTER (WHERE event_name = 'skill_rated')                                            AS ratings,
       round(avg((properties->>'rating')::numeric) FILTER (WHERE event_name = 'skill_rated'), 2)    AS avg_rating
FROM analytics.events
WHERE occurred_at >= now() - interval '12 weeks'          -- a sane range: a wrong clock lands in the default partition
GROUP BY 1, 2 ORDER BY 1 DESC, 2;

-- NOT TRIED. Rating distribution, 1 to 5, per platform and week.
SELECT date_trunc('week', occurred_at) AS week, platform, (properties->>'rating')::int AS rating, count(*) AS n
FROM analytics.events
WHERE event_name = 'skill_rated' AND occurred_at >= now() - interval '12 weeks'
GROUP BY 1, 2, 3 ORDER BY 1 DESC, 2, 3;
```

A note from the v2 test (which ran an older, simpler query on a throwaway database): an event with a wrong clock lands in the default partition, so a real dashboard filters `occurred_at` and alerts when the default partition is not empty. **The v3 events, the `platform` column and the queries above were not run at all.** The dashboard tool is still open (plain SQL views, Metabase, Grafana): question 6.

## Questions for Frontend

1. Which user actions do you want measured (a page view, a generation started, a download, a rating, a share)? Please list the events you would send and their fields; the table above is only my guess.
2. Do you send an event through a Backend endpoint (my recommendation: one place that validates) or directly? Who creates `event_id` and `request_id`?
3. How do you identify a visitor before login (a session id)? Is a consent banner needed before any event, and which events are allowed without consent?
4. Which questions should the weekly review answer? Please write them as sentences ("how many requests per domain", "at which step do users leave"). The dashboards follow the questions.
5. Frontend said a rating is a whole number from 1 to 5: please confirm it is a rating of one request (`request_id`), not of a skill version.

## Questions for Backend (BE-18)

1. Do you already log requests and costs somewhere? Is analytics a copy of that or a new source? Two sources give two answers to the same question.
2. ~~`actor_key`~~ **answered 2 December: (b), HMAC-SHA256 over `internal_user_id`, secret at Backend.** Still open: whether the internal user id is neither an email nor a username, and how the secret is rotated. Original question: **(a) a random UUID you generate and keep a mapping for, or (b) HMAC-SHA256(secret, internal user id) in hex?** Which one, who holds the secret or the mapping, and is there an internal user id that is not an email or a username? Either way no email or username in analytics. (The effect on DE-13 is described in "Who writes".)
3. Where do events go: your service inserts into `analytics.events` (a role with `INSERT` only), or into a queue that a DE job reads?
4. Who produces `skill_request_completed` and `skill_request_failed`: the worker that runs AI's pipeline, or your service when the worker reports back?
5. A new schema `analytics` in the shared database: acceptable? Who owns migrations (which tool) and who runs the monthly partition job?
6. Retention of events (assumption: 13 months raw, 24 months aggregates; **Backend, 2 December: these numbers are not approved**) and the deletion path (question 3 of `de-13-user-data.md`).
7. **Cost:** AI answered the unit (USD, 6 decimals, model calls only, once per request). **Open:** how does `cost_usd` reach `skill_request_completed`: the worker's event already carries it, or your service writes it? And is `skill_request_failed` (including `budget_exceeded`) recorded with its cost?
8. **The shared writer:** is a SQL function `analytics.record_event(...)` (above) acceptable, or do you prefer a Python interface in a shared package? **Who owns it?** And please confirm the API and the worker both call it (and with which database role).
9. **Idempotency:** can a producer resend the same `occurred_at` for a retry (needed by `ON CONFLICT (event_id, occurred_at)` on a partitioned table)? **Answered 2 December: yes, the same `event_id` and the same `occurred_at`.**

## Question for the owner

Who attends the weekly review and which tool should they open? The "Done when" is that the dashboard is *used*.

## Not proposed

Event collection from the browser (a script, a pixel), A/B testing, and per-user profiles.
