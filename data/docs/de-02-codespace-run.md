# DE-02: running the 1M-chunk benchmark on a GitHub Codespace

Status: **a plan, 30 November 2026. Nothing in it was run.** Commands are written from the scripts in [data/bench/](../bench/), from
[de-02-benchmark.md](de-02-benchmark.md) and from DevOps' Codespaces guide (`docs/devops/demo-codespaces.md` on the `DevOps` branch).
GitHub's machine sizes, quotas and prices change: check them on the day.

Goal (DE-02, "Done when"): *similarity query under 100 ms on a 1M-chunk test set*. The vectors are random, so the run says something about
**speed and size**, nothing about quality (recall).

## 0. Money and account, before creating anything

- **The owner approves first.** The rebuild design says the same: a Codespace may cost money.
- **Who pays:** by DevOps' guide, the organization has no Codespaces billing, so GitHub bills **the personal account that creates the codespace**.
  - Check the avatar at the top right: it must be the account that is meant to pay, not a shared or work account.
  - Open github.com → Settings → **Billing**. Look at the Codespaces usage left, whether a payment method exists, and the budget for Codespaces.
    Per the DevOps guide, with **no payment method** usage is blocked at the end of the free quota. With one, set the budget so that it stops.
  - The "New with options" page says who pays. If it is not what you expect, stop.
- **Free quota** (DevOps guide, GitHub Free): 120 core-hours and 15 GB-month of storage a month. An 8-core machine uses 8 core-hours per hour,
  so **at most 15 hours of running time**, less if the account already used some. Whether a free account is offered the 8-core machine at all:
  **not checked**.
- **Storage is billed while the codespace exists, even when stopped.** Delete it at the end (section 7).
- Only random generated data goes to the codespace. **No page content and no database dump.**

## 1. Create the codespace

1. github.com → your own settings → Codespaces: **Default idle timeout** as long as allowed for this run, **retention** a few days.
2. The repository → **Code → Codespaces → ⋯ → New with options**: branch **`Data-Engineering`** (or `main`), machine **8-core, 32 GB**.
   That branch has no `.devcontainer/`, so GitHub's default image is used and DevOps' demo is not built.
3. In its terminal, check before anything else:

```bash
nproc                      # expect 8
free -h                    # expect about 32 GB
df -h /var/lib/docker /workspaces      # note the free space of both
docker version             # a server version must be printed
python3 --version          # data/ needs 3.11.5 or newer
git log -1 --oneline       # write down the commit that is measured
```

Stop here if the machine is not the one you asked for.

## 2. Python for the query script

Only `psycopg` is needed. **`run.sh` calls `.venv/Scripts/python`, the Windows layout**, which does not exist on Linux. The link below works
around it without changing the script (a real fix belongs in `run.sh`).

```bash
cd /workspaces/SkillForge/data
python3 -m venv .venv
.venv/bin/pip install "psycopg[binary]>=3.2"
mkdir -p .venv/Scripts && ln -s ../bin/python .venv/Scripts/python
cd ..
```

## 3. The benchmark container

Same image and digest as `compose.yaml`. The settings are **bigger than on the laptop**, so write them into the report.

```bash
docker run -d --name skillforge-bench-pg \
  -p 127.0.0.1:5434:5432 \
  --shm-size=5g \
  -v skillforge_bench_pgdata:/var/lib/postgresql \
  -e POSTGRES_USER=skillforge -e POSTGRES_PASSWORD=skillforge_dev \
  pgvector/pgvector:0.8.6-pg18@sha256:2ba9ca5f2e7daa0f0e7723cba1ee9167bab54efd3640516a44ac1a928dd67e7a \
  -c shared_buffers=4GB \
  -c maintenance_work_mem=4GB \
  -c max_parallel_maintenance_workers=7 \
  -c effective_cache_size=16GB \
  -c max_wal_size=2GB
until docker exec skillforge-bench-pg pg_isready -U skillforge; do sleep 2; done
```

- `--shm-size` must be at least `maintenance_work_mem`: the parallel HNSW build keeps its graph in shared memory.
- `maintenance_work_mem` starts at **4 GB**; the benchmark estimated about 2.1 GB to build 1M vectors in memory.
- Keep port 5434 **private**: do not forward it publicly.
- `shared_buffers`, `effective_cache_size` and the worker count are starting values of mine for 32 GB and 8 cores, not measured.

## 4. Rehearsal at 100k (cheap, finds mistakes early)

The output folder must be an **absolute** path (`run.sh` changes directory before the queries).

```bash
mkdir -p "$HOME/bench-out"
bash data/bench/create_db.sh
MWM=4GB WORKERS=7 bash data/bench/run.sh 100000 100k "$HOME/bench-out"
cat "$HOME/bench-out/100k-times.log" "$HOME/bench-out/100k-queries.log"
bash data/bench/drop_db.sh
```

Go on only if all three steps are in the times log and the queries log has p50/p95/p99 lines. **Drop the database between sizes:** the generator
uses the same ids again.

## 5. The 1M run

`nohup` keeps it running if the browser tab closes. **It does not stop the idle timeout from stopping the codespace**, as far as I know: keep the
tab open and look at it now and then (how GitHub counts background output as activity: **not checked**).

```bash
bash data/bench/create_db.sh
nohup env MWM=4GB WORKERS=7 bash data/bench/run.sh 1000000 1M "$HOME/bench-out" > "$HOME/bench-out/1M-run.log" 2>&1 &
tail -f "$HOME/bench-out/1M-times.log"          # Ctrl+C stops watching, not the run
```

While it builds, in a second terminal:

```bash
docker stats --no-stream skillforge-bench-pg
docker exec skillforge-bench-pg psql -U skillforge -d skillforge_bench -c \
  "SELECT phase, tuples_done, tuples_total FROM pg_stat_progress_create_index"
```

After the queries finish (the cold and warm passes):

```bash
cd data && .venv/bin/python bench/cache_effect.py | tee "$HOME/bench-out/1M-cache.log"; cd ..
```

**How long:** not known. On the laptop the 1M data loaded in 275 s, and the build was stopped after 94 minutes with a graph that no longer fit in
1 GB. Here the graph should fit in memory; do not plan on a number. **Stop and think** if the build is still running after a few hours: compare
`tuples_done` with the free core-hours left.

## 6. What to expect, and how to know it worked

Expected sizes, from the constants of `bench/capacity_model.py`, **worked out by hand for 1,000,000 chunks (the script was not run, and it prints
other sizes: 750k and 1.35M for "medium")**:

| | Expected | From |
|---|---|---|
| HNSW index | about **1.9 GB** | 1.95 KB per vector (measured at 100k and 500k) |
| Tables without the HNSW index | about **3.3 GB** | measured at 1M on the laptop. The model's 4.0 GB adds 0.7 KB of text per real chunk, which the benchmark's chunks do not have |
| Both together | about 5.2 GB | |
| RAM to keep the index cached | about **2.4 GB** | the model: index + 0.5 GB |
| Query and build time | **no prediction** | the model has none. The benchmark's *estimate* for p50, unfiltered, cached, was 45 to 90 ms |

The run **worked** when all of these are true:

1. `SELECT count(*) FROM knowledge.embeddings` gives **1000000**.
2. `1M-build.log` shows `CREATE INDEX` and **no** error. If it holds `hnsw graph no longer fits into maintenance_work_mem`, the build went to
   disk: note it, and the build time is not the in-memory one.
3. The index size is printed and is near 1.9 GB. Far from it means something else was built: find out why.
4. `1M-queries.log` has every case with p50, p95, p99, the GIN lines say `gin_index_used=True`, and the EXPLAIN of the unfiltered case uses
   `embeddings_hnsw_cosine_idx`.
5. The machine did not swap and no container restarted (`docker inspect -f '{{.RestartCount}} {{.State.OOMKilled}}' skillforge-bench-pg`).

**Did DE-02 pass?** Report p50, p95 and p99, cold (`pass 1`) and warm (`pass 2`). A case counts only if it returns **10 rows** (a filtered search
without iterative scan is fast because it returns fewer). The plan does not say which percentile "under 100 ms" means: **agree on it before the
run** (I would use p95). One run on one cloud machine is not staging, which the "Done when" also names.

## 7. Take the results, then delete everything

```bash
tar czf "$HOME/bench-out.tgz" -C "$HOME" bench-out
```

Download `bench-out.tgz` (file explorer → right click → Download) and check that it opens on your computer. Then:

```bash
docker rm -f skillforge-bench-pg
docker volume rm skillforge_bench_pgdata
```

github.com/codespaces → ⋯ → **Delete** (stopping is not enough: storage keeps counting). Then open the Billing page again and write down the
core-hours and storage the run used.

Afterwards, in a pull request: a new column in `de-02-benchmark.md` with the machine, the settings of section 3, the commit, and the numbers
as measured, including a failure if that is what happened.
