# Proposal: analytics event schema (DE-12), version 2

> **THIS IS A CONTRACT. Producer: Data Engineering. Consumers: Frontend and Backend. It needs a pull request approved by Frontend and Backend (label `contract-change`, review requested from both) before anything is applied.**
> Today it is a proposal: **nothing is applied**, `db/schema-draft.sql` and the views are not changed.

Status: proposal v2, 21 November 2026 (v1: 17 November). Nobody from Frontend or Backend has answered yet, so every event below is **my reading of the task plan** (*requests, success rate, cost, ratings*), not an agreement.
DE-12 in the task plan: *event schema and dashboards*. **Done when: the dashboard is used in the weekly review.** Needs: BE-18.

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
- **Deletion:** if an `actor_key` can be tied to an account, a deletion request must be able to run `DELETE ... WHERE actor_key = $1` (indexed). Open question 3 of `de-13-user-data.md`. A rating's `has_comment` says only that a comment exists, never what it says.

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
    actor_key      text,                                        -- anonymous account or session key, or NULL (system events)
    properties     jsonb       NOT NULL DEFAULT '{}'::jsonb CHECK (jsonb_typeof(properties) = 'object'),
    PRIMARY KEY (event_id, occurred_at),
    -- a safety net, not a guarantee: names that usually carry personal data or free text
    CHECK (NOT (properties ?| ARRAY['email', 'name', 'user_name', 'password', 'token', 'prompt', 'request_text', 'comment',
                                    'text', 'url', 'ip', 'ip_address', 'user_agent']))
) PARTITION BY RANGE (occurred_at);

CREATE INDEX events_name_time_idx ON analytics.events (event_name, occurred_at);
CREATE INDEX events_actor_idx ON analytics.events (actor_key) WHERE actor_key IS NOT NULL;

CREATE TABLE analytics.events_default PARTITION OF analytics.events DEFAULT;     -- events with a wrong clock land here, none is lost
CREATE TABLE analytics.events_2026_11 PARTITION OF analytics.events FOR VALUES FROM ('2026-11-01') TO ('2026-12-01');
```

Monthly partitions are created by a small job (not part of this proposal).

## Proposed events (v1 of each; **each row needs its producer's yes or no**)

`uuid`, `text`, `int` and `numeric` are JSON strings or numbers; an *enum* is a closed list written in the JSON Schema. **req** = required.

| Event | Producer | Fields (type) | Used for |
|---|---|---|---|
| `skill_requested` | backend | `request_id` uuid **req**; `domain` text (AI's `area/sub` value, if known); `platforms` text list (enum `claude`, `codex`) | requests per week and per domain |
| `skill_generated` | worker (AI pipeline run) | `request_id` uuid **req**; `outcome` enum **req** (`success`, `failure`, `rejected`); `duration_ms` int; `cost_usd` numeric; `input_tokens` int; `output_tokens` int; `model` text (a model id from the config); `failure_code` enum (a code, never an error text) | success rate, cost |
| `skill_downloaded` | frontend | `request_id` uuid **req**; `platform` enum (`claude`, `codex`) | conversion |
| `skill_rated` | frontend | `request_id` uuid **req**; `rating` int 1 to 5 **req**; `has_comment` boolean (never the comment) | ratings |
| `retrieval_called` | data | `domain` text; `passages` int; `latency_ms` int; `cache` enum (`hit`, `miss`) | knowledge use, cache (DE-09) |
| `crawl_run_finished` | data | `run_id` uuid **req**; `status` enum; `pages_fetched` int; `pages_failed` int; `duplicate_rate` numeric 0 to 1 | pipeline health (also DE-11) |

`request_id` ties a request, its result, its download and its rating together. It is the same random id in all of them and is not the user's id. `producer` is one of `frontend`, `backend`, `worker`, `data` (v1 had `ai`; the AI code runs in the worker).

## Dashboard query for the weekly review (draft)

```sql
-- Weekly review: requests, success rate, cost and rating, per week.
-- Each event type is counted from its own event; events are joined by request_id only when needed.
SELECT date_trunc('week', occurred_at) AS week,
       count(*) FILTER (WHERE event_name = 'skill_requested')                                            AS requests,
       round(100.0 * count(*) FILTER (WHERE event_name = 'skill_generated' AND properties->>'outcome' = 'success')
             / NULLIF(count(*) FILTER (WHERE event_name = 'skill_generated'), 0), 1)                      AS success_rate_pct,
       round(sum((properties->>'cost_usd')::numeric) FILTER (WHERE event_name = 'skill_generated'), 2)    AS cost_usd,
       round(avg((properties->>'rating')::numeric) FILTER (WHERE event_name = 'skill_rated'), 2)          AS avg_rating
FROM analytics.events
GROUP BY 1 ORDER BY 1 DESC;
```

**Tested (21 Nov 2026)** on a throwaway database (a transaction rolled back, the database dropped; the real one was not touched): the table with a monthly and a default partition; test events; the query above (3 requests, 66.7% success, cost 0.35, average rating 4.50);
the refusal of the properties `email`, `comment`, `url` and `request_text` and of the producer `ai`; the same event sent twice gives one row. One thing found: an event with a wrong clock (year 1999) lands in the default partition and the query shows it as its own week; a real dashboard
must filter `occurred_at` to a sane range and alert when the default partition is not empty. Volume was not tested.

The dashboard tool is open (plain SQL views, Metabase, Grafana): question 6.

## Questions for Frontend

1. Which user actions do you want measured (a page view, a generation started, a download, a rating, a share)? Please list the events you would send and their fields; the table above is only my guess.
2. Do you send an event through a Backend endpoint (my recommendation: one place that validates) or directly? Who creates `event_id` and `request_id`?
3. How do you identify a visitor before login (a session id)? Is a consent banner needed before any event, and which events are allowed without consent?
4. Which questions should the weekly review answer? Please write them as sentences ("how many requests per domain", "at which step do users leave"). The dashboards follow the questions.
5. Is `rating` really 1 to 5? Does a user rate a request or a skill version?

## Questions for Backend (BE-18)

1. Do you already log requests and costs somewhere? Is analytics a copy of that or a new source? Two sources give two answers to the same question.
2. What is `actor_key`: the account id, a hash of it, a session id? It must not lead to an email. Who creates it?
3. Where do events go: your service inserts into `analytics.events` (a role with `INSERT` only), or into a queue that a DE job reads?
4. Who produces `skill_generated`: the worker that runs AI's pipeline, or your service when the worker reports back? Do you know `cost_usd` at that moment, and is it the model cost only?
5. A new schema `analytics` in the shared database: acceptable? Who owns migrations (which tool) and who runs the monthly partition job?
6. Retention of events (assumption: 13 months raw, 24 months aggregates; nobody has agreed a number) and the deletion path (question 3 of `de-13-user-data.md`).

## Question for the owner

Who attends the weekly review and which tool should they open? The "Done when" is that the dashboard is *used*.

## Not proposed

Event collection from the browser (a script, a pixel), A/B testing, and per-user profiles.
