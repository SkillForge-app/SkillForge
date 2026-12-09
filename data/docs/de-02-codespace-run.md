# DE-02: the 1M-chunk benchmark is not measured

Status, 30 November 2026: **1M is not measured: no server is available before delivery.** (DevOps: "no server available to run it before
delivery. The DE-02 1M target stays 'not measured'".)

- DE-02, "Done when": *similarity query under 100 ms on a 1M-chunk test set*. **Not shown.** [de-02-benchmark.md](de-02-benchmark.md) measured
  100k and 500k; everything it says about 1M is an **estimate**.
- The demo's Codespace has **7.9 GB of RAM** (DevOps' measurement), with a laptop as backup. This benchmark is **not** planned on either: the
  laptop of the benchmark (7.7 GB) stopped the 1M index build at 688,000 vectors after 94 minutes.

## What it needs, if a server is available later

Nothing here was run. The numbers come from `de-02-benchmark.md` and the constants of `bench/capacity_model.py`.

**The machine**
- **More RAM than 7.9 GB.** The benchmark asks for at least 4 GB free **for the database**; building 1M vectors in memory needs about 2.1 GB of
  `maintenance_work_mem`, with `--shm-size` at least as big, beside `shared_buffers` and the operating system. DE has not worked out or measured
  the smallest total that is enough.
- Disk for about 3.3 GB of tables and about 1.9 GB of index, plus the image and working space.
- Docker, Python 3.11.5 or newer with `psycopg`, and the repository.
- **Whoever pays approves first.** Only random generated data goes to it: no page content, no database dump.

**The run** (scripts in [data/bench/](../bench/))
1. Start a container whose name contains `bench`, as in `de-02-benchmark.md` section 2.1, with port 5434 on `127.0.0.1` only. Raise
   `--shm-size`, `--memory` and `maintenance_work_mem` to fit the machine, and write the settings down.
2. On Linux, `run.sh` needs a workaround: it calls `.venv/Scripts/python`, the Windows layout. In `data/`:
   `mkdir -p .venv/Scripts && ln -s ../bin/python .venv/Scripts/python` (or fix `run.sh`).
3. Rehearse at 100k. The output folder must be an **absolute** path (`run.sh` changes directory):
   `bash data/bench/create_db.sh`, `bash data/bench/run.sh 100000 100k "$HOME/bench-out"`, `bash data/bench/drop_db.sh`.
4. 1M: `bash data/bench/create_db.sh`, then `MWM=<memory> WORKERS=<n> bash data/bench/run.sh 1000000 1M "$HOME/bench-out"`, then from `data/`:
   `.venv/bin/python bench/cache_effect.py` (cold and warm passes).
5. Copy the logs off the machine, then remove the container, its volume and the machine.

**It worked when**
- `SELECT count(*) FROM knowledge.embeddings` gives 1000000;
- the build log shows `CREATE INDEX` without an error, and without `hnsw graph no longer fits into maintenance_work_mem` (else the build went to disk: say so);
- the index is near 1.9 GB;
- every query case has p50, p95 and p99, the GIN cases use the GIN index, and the unfiltered case uses `embeddings_hnsw_cosine_idx`;
- the container was not restarted or killed for memory.

**Reading the result:** a case counts only if it returns 10 rows. The plan does not say which percentile "under 100 ms" means: agree on it
**before** the run. There is no prediction of query or build time. One run on one machine is not staging, which "Done when" also names.
Add the numbers to `de-02-benchmark.md` with the machine, the settings and the commit, whatever they show.
