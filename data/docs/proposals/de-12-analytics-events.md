# Proposal: analytics event schema (DE-12), version 2

> **THIS IS A CONTRACT. Producer: Data Engineering. Consumers: Frontend and Backend. It needs a pull request approved by Frontend and Backend (label `contract-change`, review requested from both) before anything is applied.**
> Today it is a proposal: **nothing is applied**, `db/schema-draft.sql` and the views are not changed.

Status: proposal v3, 22 November 2026 (v1: 17 November, v2: 21 November). **Frontend has answered** (the five events below come from their reply, as I understood it). Backend has not answered about the events yet. Nothing is agreed until the pull request is approved.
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
    platform       text        NOT NULL CHECK (platform IN ('claude_code', 'codex')),   -- required in every event: the dashboard is split by it
    actor_key      text,                                        -- anonymous account or session key, or NULL (system events)
    properties     jsonb       NOT NULL DEFAULT '{}'::jsonb CHECK (jsonb_typeof(properties) = 'object'),
    PRIMARY KEY (event_id, occurred_at),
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

## The five events (Frontend's reply; v1 of each; **each still needs its producer's yes**)

`uuid`, `text`, `int` and `numeric` are JSON strings or numbers; an *enum* is a closed list written in the JSON Schema. **req** = required.
**`platform` (`claude_code` or `codex`, more later) is required in every event** (a column of the envelope, not a property), because the dashboard is split by it.
`request_id` is one random uuid that ties the events of one request together; it is not the user's id.

| Event | Producer | Properties (type) | Meaning |
|---|---|---|---|
| `skill_request_started` | backend (API) | `request_id` uuid **req**; `domain` text (AI's `area/sub` value, if known) | a user asked for a skill |
| `skill_request_completed` | worker | `request_id` uuid **req**; `duration_ms` int; `cost` numeric (**Backend is the source**, see below); `cost_currency` text; `input_tokens` int; `output_tokens` int; `model` text | the skill was generated |
| `skill_request_failed` | worker | `request_id` uuid **req**; `failure_code` enum **req** (a code, never an error text); `duration_ms` int | generation failed or was rejected |
| `skill_package_downloaded` | frontend | `request_id` uuid **req** | the user downloaded the package |
| `skill_rated` | frontend | `request_id` uuid **req**; `rating` int **req**, **a whole number from 1 to 5** | the user rated the result |

- **Names:** these five are the only names. The old names are gone: `skill_requested` is now `skill_request_started`; `skill_generated` is split into `skill_request_completed` and `skill_request_failed`; `skill_downloaded` is now `skill_package_downloaded`. `retrieval_called` and `crawl_run_finished` (data's own) are **not part of this contract**: crawl health stays in `knowledge.crawl_runs` (DE-11), and retrieval use is a separate question for later.
- **`rating`** is a whole number from 1 to 5 (the JSON Schema and the writer refuse anything else). There is **no** `has_comment` and no feedback text: **no payload may carry personal data, the user's own text, or written feedback.**
- **`cost` comes from Backend, not from the interface**, so it is recorded in `skill_request_completed` and nowhere else. How Backend gets it to the event, and in which currency and unit, is Backend question 7. Until they answer, `cost` is a number in `cost_currency` (my guess: USD, per request).
- **Wiring Frontend to the events waits for the final schema.** The interface should not send these events before the pull request is approved and merged.
- **This is a contract** (producer DE; consumers FE and BE): it needs a pull request approved by both before anything is applied.

## Weekly dashboard: definitions and SQL (**all "not tried": not run on any database**)

Every indicator is per `platform` and per week. `finished = completed + failed`.

| Indicator | Definition |
|---|---|
| Requests | count of `skill_request_started` |
| Success rate / failure rate | `completed / finished` and `failed / finished` (requests still running are not in the rate) |
| Downloads and download rate | count of `skill_package_downloaded`; downloads / `completed` |
| Total and average cost | `sum(cost)` and `sum(cost) / completed`, over `skill_request_completed` (per successful request) |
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
       sum((properties->>'cost')::numeric) FILTER (WHERE event_name = 'skill_request_completed')     AS total_cost,
       round(sum((properties->>'cost')::numeric) FILTER (WHERE event_name = 'skill_request_completed')
             / NULLIF(count(*) FILTER (WHERE event_name = 'skill_request_completed'), 0), 4)         AS avg_cost_per_success,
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
2. What is `actor_key`: the account id, a hash of it, a session id? It must not lead to an email. Who creates it?
3. Where do events go: your service inserts into `analytics.events` (a role with `INSERT` only), or into a queue that a DE job reads?
4. Who produces `skill_request_completed` and `skill_request_failed`: the worker that runs AI's pipeline, or your service when the worker reports back?
5. A new schema `analytics` in the shared database: acceptable? Who owns migrations (which tool) and who runs the monthly partition job?
6. Retention of events (assumption: 13 months raw, 24 months aggregates; nobody has agreed a number) and the deletion path (question 3 of `de-13-user-data.md`).
7. **Cost:** it comes from Backend, so how does it reach `skill_request_completed`: an event from the worker that already carries it, or does your service write it? In which currency and unit (USD or tokens, per request, how many decimals), and is it the model cost only?

## Question for the owner

Who attends the weekly review and which tool should they open? The "Done when" is that the dashboard is *used*.

## Not proposed

Event collection from the browser (a script, a pixel), A/B testing, and per-user profiles.
