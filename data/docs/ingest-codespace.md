# Running `python -m skillforge_data.ingest` in a Codespace

The command crawls a list of URLs and processes every page with AI's real code (extract, chunk, embed) into PostgreSQL. What it does and what it prints:
the top of `data/skillforge_data/ingest.py`. This file is the exact steps for a Codespace (Linux, a terminal at the repository root).

**Tried in a Codespace (2 January 2027):** one real page of docs.python.org was fetched and processed into 2 chunks, visible in `knowledge_chunks`; the tests ran on
PostgreSQL (840 passed, 0 skipped) and the 7 `ai_real` tests passed. The steps follow the repository's own files (`compose.yaml`, `data/docs/ai-install.md`, `CLAUDE.md` of `data/`).
If a step fails, write down the command and the first lines of the error.

What the command needs, read from AI's code: **no LLM key.** The embedding model (`bge-small-en-v1.5`, about 66 MB) runs inside the process and is downloaded once.
The fetch of the pages needs the network. Nothing here sends a secret anywhere.

## 1. PostgreSQL with pgvector (Docker Compose)

From the repository root:

```bash
cp .env.example .env            # once; the password is POSTGRES_PASSWORD in this file. Never commit .env
docker compose up -d postgres
docker compose ps               # wait until postgres is "healthy"
```

The first start (an empty volume) creates the schemas in this order: `data/db/init/*.sql`, `data/db/schema-draft.sql`, `data/db/knowledge_views.sql`, `data/db/roles-local.sql`.
The database listens on `127.0.0.1:5433`. To start again from nothing: `docker compose down -v`, then `docker compose up -d postgres` (this wipes the local data).

## 2. Install `data` and AI's package

Python 3.11.5 or newer. From the repository root (one virtual environment for both):

```bash
python -m venv .venv-ingest && source .venv-ingest/bin/activate
cd data
pip install -e ".[dev]"
pip install uv                                        # only to export AI's pinned dependencies
(cd ../ai && uv export --locked --no-emit-project --format requirements-txt -o /tmp/ai-req.txt)
pip install -r /tmp/ai-req.txt
pip install --no-deps -e ../ai
pip check                                             # must say: No broken requirements found.
```

**Never `pip install skillforge`**: that name on PyPI is not our package (see `data/docs/ai-install.md`). AI's package is installed from the path only.

## 3. Download the embedding model once

```bash
export SKILLFORGE_MODEL_CACHE="$HOME/skillforge-models"
python -m core.llm.local_embed download               # the `embedding` role; checks the pinned sha256
export HF_HUB_OFFLINE=1                               # from now on nothing is downloaded
ls "$SKILLFORGE_MODEL_CACHE"/Qdrant--bge-small-en-v1.5-onnx-Q/*/   # model_optimized.onnx and the tokenizer files
```

Put the two `export` lines in every new terminal (or in your shell profile). `HF_HUB_OFFLINE=1` is what DevOps sets in staging and production.

## 4. The connection and the deny-list

```bash
set -a; source ../.env; set +a                        # POSTGRES_PASSWORD (from the root .env)
export DATABASE_URL="postgresql://skillforge:${POSTGRES_PASSWORD}@127.0.0.1:5433/skillforge"
: > /tmp/deny-list.txt                                # an EMPTY list: nothing removed yet
export SKILLFORGE_DENY_LIST=/tmp/deny-list.txt
```

**Without a readable `SKILLFORGE_DENY_LIST` the command stops before it fetches anything** (an unknown list is never treated as an empty one). An empty file means "no URL removed".
If the user of a site asked for a URL to be removed, use the real list (`data/docs/remove-url.md`), not an empty one.

## 5. The tests

From `data/`, with the database running and the variables of step 4:

```bash
pytest -q -rs                       # the default run; the tests that need PostgreSQL run now instead of being skipped
pytest -m ai_real -rs               # the tests against AI's real package (needs step 2)
```

Look at the last line: `0 failed`, and at the `-rs` list: every `SKIPPED` must have a reason you understand (a database that is not reachable is **not** acceptable here).
`test_ingest.py` is the one of this command; `test_analytics_sql.py` and `test_crawl_requests_sql.py` also need the database.

## 6. The command, on five pages

A file with one URL per line (`URL<TAB>label` for a licence label is allowed; blank lines and `#` lines are ignored). **Only URLs of sites whose terms and `robots.txt`
allow it, and only after the owner of this work said which.** The command obeys `robots.txt` and the rate limits of the crawler, but it does not decide for you.

```bash
cat > /tmp/urls.txt <<'EOF'
# one URL per line
https://example.org/
EOF
python -m skillforge_data.ingest --urls /tmp/urls.txt --domain technology/ai --pipeline-version ingest-try-1 --limit 5
```

It prints **one JSON object** on stdout (the log lines go to stderr). Read these fields: `status` (`succeeded`, `partial`, or `failed`), `pages_fetched`, `pages_processed`,
`pages_rejected` and `rejected_reasons`, `pages_blocked` (robots.txt or the deny-list), `pages_failed` and `errors`, `documents`, `chunks`, `embeddings`, and `per_domain`.
Exit code 0: `succeeded` or `partial`. 1: a step failed, or every page failed. 2: refused before fetching, because the database already serves another chunk config or
embedding version (the new rows would never be seen).

Check the result in the database:

```bash
docker compose exec postgres psql -U skillforge -d skillforge -c \
  "SELECT count(*) AS chunks_visible FROM knowledge.knowledge_chunks"
```

**Several domains at once:** `--manifest data/seed/kb-sources.tsv` (instead of `--urls` and `--domain`; a TSV `URL<TAB>domain[<TAB>licence label]`) runs one crawl for each domain.
That file is a **draft for Zaid's review and is not crawled yet**: use `--limit 5` and look at the JSON first.

Run the same command again: the pages that did not change are counted in `pages_unchanged`, and the number of chunks stays the same.

## 7. Stop

```bash
docker compose stop postgres        # the data stays in the volume
```

`docker compose down -v` wipes the data.
