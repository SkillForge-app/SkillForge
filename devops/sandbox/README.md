# Evaluation sandbox (OPS-14)

Isolated containers for running AI-16 benchmarks and, later, Claude Code / Codex runs. No cloud: the same
files run with Docker on a laptop, in a codespace and on a GitHub runner.

**Done when "AI-16 runs benchmarks inside it":** the AI-16 harness (`python -m evaluation.harness run`,
unchanged) ran in the sandbox on all 10 skills of the seed benchmark 1.0.0 in fake mode. All 10 completed,
with no network connection at all ([evidence](#evidence)). A live run has not been made; the
[command that starts one](#a-live-run-not-run-yet) is below.

| File | What it is |
|---|---|
| `sandbox.sh` | The entry point: `build`, `check`, `fake`, `agents`, `live`, `down` |
| `compose.sandbox.yaml` | Its own compose project (not `compose.yaml`): `sandbox` + `egress-proxy`, two networks |
| `sandbox.Dockerfile` | Targets `sandbox`, `sandbox-agents` (+ claude, codex), `proxy` |
| `sources.env` | The pinned AI commit whose `ai/` is built in |
| `proxy/egress_proxy.py`, `proxy/allowlist.txt` | The allow-list proxy, the sandbox's only way out |
| `checks/isolation_check.py` | Isolation checks run inside the box |
| `checks/inspect_check.py` | Isolation checks run from the host (`docker inspect`) |
| `checks/fake_harness.py` | The fake-mode harness run |
| `agents/package.json`, `package-lock.json` | The pinned claude and codex CLIs |
| `entrypoint.sh` | Makes the run's folders and exports the requested keys |
| `.github/workflows/sandbox.yml` | CI: build, isolation checks, fake run, agent CLIs, on PRs into DevOps |

## What it isolates

One sandbox container per run. Each row is checked on every `sandbox.sh check`: "in" means by
`isolation_check.py` inside the box, "out" by `inspect_check.py` from the host.

| What | How | Checked |
|---|---|---|
| Writes | Read-only root file system. The only writable place is `/work`: a tmpfs (512 MiB, mode 0700, owned by the sandbox user, `nosuid,nodev`) made for this container and deleted with it. `HOME`, `TMPDIR` and caches point into it. No `/dev/shm` (`ipc: none`); `/dev/mqueue` is still mounted, but `ulimit msgqueue=0` refuses every new queue there | in: walks every folder outside `/proc` and `/sys` (about 5,500), finds none writable, and tries to write in 16 folders, refused in all. Fills `/work` up to ENOSPC at 512 MiB. out: `ReadonlyRootfs` |
| User and privileges | uid/gid 10001, no capabilities (`cap_drop: ALL`), `no-new-privileges`, Docker's default seccomp profile, not privileged, no devices | in: `CapEff`/`CapBnd` 0, `NoNewPrivs` 1, `Seccomp` 2. out: the same from the config |
| Host access | No host folder and no Docker socket. The only files from outside are the three key files (read-only bind mounts made by compose secrets) and Docker's `/etc/hosts`, `/etc/hostname`, `/etc/resolv.conf`. No published ports | in: the mount table, a search for any Unix socket on disk, `DOCKER_HOST`. out: `Mounts`, `Binds`, `Tmpfs`, `PortBindings` |
| The host | The `sandbox` network is made with `com.docker.network.bridge.inhibit_ipv4`, so the host has no address on it. Without that option an `internal` network still has a gateway address on the host, and anything the host serves on 0.0.0.0 answers the box there with no proxy in the way: a stand-in web server on the host answered **HTTP 200** from inside the box before the fix ([evidence](#evidence)) | in: TCP to the host's address on the network (its gateway; once there is none, a free address of the subnet) on 11 ports (ssh, web, the Docker API on 2375/2376, the proxy's, the local stack's): none may connect, and a refusal (RST) also fails, because it means the packet reached the host. out: the network has `inhibit_ipv4=true` and no gateway |
| Network | Only on the `sandbox` network, which is `internal` (no route out). `egress-proxy` is the only service also on an outside network. It allows `CONNECT <host>:443` for the exact names in `proxy/allowlist.txt` and nothing else: no plain HTTP, no other port, no IP literal, no subdomain, and no allowed name that resolves to a private, loopback or link-local address. Every decision is logged as one JSON line, without headers or payloads | in: the 3 allowed hosts answer over verified TLS; 6 other HTTPS hosts get 403; plain HTTP, ports 80/22, `1.1.1.1`, `169.254.169.254` and `openrouter.ai.example.com` get 403; direct TCP, UDP DNS and name lookups without the proxy all fail; LiteLLM (the AI gateway's client) reaches OpenRouter through the proxy (401 with a dummy key, so no billed call). out: the sandbox is on one network, it is `internal`, and the proxy is the only bridge |
| Limits | 2 CPUs, 2 GiB memory with no swap, 256 processes, core dumps off. Settable with `SANDBOX_CPUS`, `SANDBOX_MEMORY_BYTES`, `SANDBOX_PIDS`, `SANDBOX_WORK_BYTES` | in: the cgroup values, then each limit is hit. `fork` stops with EAGAIN before 256; allocating 2.5 GiB is OOM-killed; 4 busy processes get about 2.0 CPUs. out: `Memory`, `MemorySwap`, `NanoCpus`, `PidsLimit` |
| Keys | Compose **file** secrets `/run/secrets/{openrouter,anthropic,openai}_api_key`, never `environment:` (which `docker inspect` shows). They are empty unless `live --yes` writes one, and emptied again on exit. `SANDBOX_KEYS` (names only) says which to export to the run's process, so a run gets only the key it needs. Env-sourced secrets can't be used: compose copies them into the container's file system, which a read-only root refuses | in: the process has exactly the named key variables (lengths only are printed); the key files can't be changed. out: no secret-like variable in the container config. **Canary:** `check` puts a made-up key in the OpenRouter file and searches `docker inspect` (sandbox and proxy), both containers' logs and the check outputs for it: not found |

The allowed hosts, and why:

| Host | Used by |
|---|---|
| `openrouter.ai` | The AI gateway: every Claude role in `ai/core/llm/models.yaml`, so the harness's answer and judge calls |
| `api.anthropic.com` | The `models.yaml` fallback hop, and Claude Code (`claude -p`) |
| `api.openai.com` | Codex (`codex exec` with `CODEX_API_KEY`) |

Adding a host widens what code under test can reach: it needs a DevOps review and a row here.

**What it does not isolate:**
- The kernel is shared with the host (plain Docker, not gVisor or a VM). Seccomp, no capabilities and
  no-new-privileges reduce that surface; they don't remove it.
- Code in the box can send anything it reads to the allowed model hosts (with any key, including one it
  brings). The box holds no data except the run's own inputs and at most one key.
- `/work` allows exec (the CLIs need it). Whatever runs there is still bound by everything above.
- The egress proxy itself is on a normal bridge, so it can reach the host (it needs a route out). It is not
  code under test, and it refuses every name outside the allow-list and every allowed name that resolves to
  a private, loopback or link-local address.

## How to run

Needs bash, git, Docker with compose v2, and `python3` (or `python`) on the host. On Windows, use Git Bash.

```bash
bash devops/sandbox/sandbox.sh build      # export ai/ at the pinned commit, build the sandbox and proxy images
bash devops/sandbox/sandbox.sh check      # isolation checks       -> devops/sandbox/out/check/
bash devops/sandbox/sandbox.sh fake       # harness, fake mode     -> devops/sandbox/out/fake/
bash devops/sandbox/sandbox.sh build --agents && bash devops/sandbox/sandbox.sh agents   # claude + codex
bash devops/sandbox/sandbox.sh down       # if a run was interrupted
```

`out/`, `.build/` and `.secrets/` are gitignored. Each command starts its own containers and removes them
when it ends.

- **Results come out without a host mount.** `fake` writes the reports under `/work/out`, then streams them
  to stdout as a tar archive (logs go to stderr), and `sandbox.sh` unpacks the archive on the host. The
  instructions file for a live run goes in on stdin the same way.
- **Codespaces:** a 2-core / 8 GB codespace fits the default limits (2 CPUs, 2 GiB). Don't run it next to
  the full integration-day stack on a 2-core machine; stop that first, or set `SANDBOX_MEMORY_BYTES`.
- **GitHub runner:** `.github/workflows/sandbox.yml` runs `build`, `check`, `fake` (job "isolation + fake
  harness") and `build --agents`, `agents` (job "agent CLIs") on PRs into DevOps that touch
  `devops/sandbox/`. No secret; not a required check. The results are in the run's summary page.

### The pinned ai/

`sources.env` pins `SANDBOX_AI_REF`, a full SHA on the AI branch (now `03f1aa5`, AI after #45, with the AI-16
harness and #66's execution recipes; AI's CI passed on it). DevOps's own `ai/` has no `evaluation/harness/`
yet. `sandbox.sh build` exports that commit's `ai/` with `git archive` into `.build/ai/`, without touching the
working tree, the same way `devops/release/sources.env` pins backend/ and frontend/. The image records the
commit (label `org.skillforge.sandbox.ai-ref`, file `/etc/skillforge-sandbox-ai-ref`). To move it, open a PR
that changes the SHA, and rerun `check` and `fake`. `SANDBOX_AI_SRC=<folder>` builds another `ai/` folder,
for development only; the image then records `unpinned`.

Dependencies are installed as in `devops/docker/python.Dockerfile`'s `ai` target: AI's `uv.lock`
hash-checked, `ai/` as the editable `skillforge` package, the same base-image digest and uv, but no pgvector
extra (the harness reads no database). Keep the pins in step with that file.

### The fake-mode run

`checks/fake_harness.py` calls AI's CLI entry point (`evaluation.harness.__main__.main`) unchanged, once per
seed skill, with:
- `SKILLFORGE_LLM_BACKEND=fake` and no `--live`, so the harness's own guard refuses real calls;
- AI's `FakeGateway` with canned outputs for `evaluation/answer` and `evaluation/judge` (the judge scores
  that skill's exact rubric ids). The gateway still renders AI's real prompt files and checks input sizes.
  AI ships no fake fixtures for these two prompts, so without this every prompt would fail;
- a placeholder instructions file (not compiler output);
- `--out` under `/work/out`.

It fails unless every skill exits 0 with status `completed`, `live: false`, the release's `dataset_sha256`,
4 fake calls per prompt and cost 0. `sandbox.sh fake` also fails if the proxy logged any connection from the
box. **Fake output is not AI-16 evidence** (`ai/docs/ai/evaluation-harness.md`): it shows that the harness
runs in the box end to end on the real immutable release. It says nothing about skill quality.

### A live run (not run yet)

```bash
export OPENROUTER_API_KEY=...      # in a codespace: the Codespaces secret; never in a file
bash devops/sandbox/sandbox.sh live --skill ai-engineer --instructions path/to/compiled/CLAUDE.md
```

Without `--yes`, this prints the plan and starts nothing:

```text
sandbox: live AI-16 run (plan)
  ai/ commit     03f1aa55a9646cd95ffa06fe8d5033dbcda19a68
  release        seed 1.0.0 (/app/ai/evaluation/benchmarks/seed/releases/1.0.0)
  skill          ai-engineer: 8 test prompts -> 8 x 2 answers + up to 8 x 2 judge calls
  instructions   path/to/compiled/CLAUDE.md (sent in on stdin, never mounted)
  key            OPENROUTER_API_KEY from this shell -> the openrouter key file, emptied on exit
  network        the sandbox's proxy: openrouter.ai, api.anthropic.com, api.openai.com only
  output         devops/sandbox/out/live-<UTC stamp>/ (report.json, predictions.jsonl, report.md)
  in the box     python -m evaluation.harness run --release /app/ai/evaluation/benchmarks/seed/releases/1.0.0 --skill ai-engineer
                   --instructions /work/in/instructions.md --live --out /work/out/run
sandbox: plan only: nothing was started. Add --yes to make the live calls (they cost money).
```

With `--yes`, the command writes the key into the OpenRouter key file, sets `SANDBOX_KEYS=openrouter` and
`SKILLFORGE_LLM_BACKEND=litellm`, and runs the command shown under "in the box". The report comes back as a
tar archive on stdout, and the proxy log is saved next to it. `--limit N` runs the first N prompts only.
The `--yes` path has not been run: everything up to the first live call is tested, the call itself is not.
The instructions file must be BE-09 compiler output, as `evaluation-harness.md` requires.

### The agent CLIs (`sandbox-agents`)

Optional: `build --agents` adds Claude Code **2.1.331** and Codex **0.171.0**. These are the newest releases
at least two weeks old on 2026-12-08, the repository's supply-chain rule. `agents/package-lock.json` pins
every tarball by hash, and `npm ci --ignore-scripts` checks them. Claude Code's postinstall would only copy
its platform's native binary over a stub; the Dockerfile does that copy itself. Codex runs through its own
Node launcher. Node is the same image as `web.Dockerfile`'s. `/etc/codex/skills` is absent.
`DISABLE_AUTOUPDATER`, `CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC` and `DISABLE_TELEMETRY` are set (the proxy
would refuse those calls anyway).

`sandbox.sh agents` makes no model call. It prints both versions and whether each CLI's `--help` lists each
flag the [execution recipes](https://github.com/SkillForge-app/SkillForge/blob/AI/ai/docs/ai/execution-recipes.md)
use (the doc is on the AI branch). For
AI and Backend:
- **`codex --version` works** (`codex-cli 0.171.0`): one of the recipes' "unverified" items.
- **`claude --help` (2.1.331) does not list `--max-turns`.** Every other recipe flag is listed, both CLIs'.
  The flag may be accepted but hidden from help; only a real `-p` run can tell. Confirm it on the first
  staging run before relying on the turn cap.

The recipes' other open items (ANTHROPIC_API_KEY for a non-bare `-p` run, usage field names, an empty
`HOME` isolating all user config) need real runs and are still open. Running a CLI in the sandbox follows
the recipes: `SANDBOX_KEYS=anthropic` for `claude`, `openai` for `codex`, a fresh `/work` per run as the
temp root. Backend's adapters (BE) are not wired to this sandbox yet.

## Evidence

[`evidence/2026-12-08-local/`](evidence/2026-12-08-local/), recorded on Windows 11 with Docker Desktop
(Engine 29.9.3, Compose v5.7.0), with `ai/` at `03f1aa5`:

| File | Result |
|---|---|
| `isolation-inside.txt` | 19/19 checks passed |
| `isolation-outside.txt` | 9/9 checks passed, canary found nowhere |
| `isolation-proxy.log` | The proxy's decisions during the check: 3 hosts allowed, everything else denied |
| `fake-run.log`, `fake-run-summary.json` | 10/10 seed skills `completed`, 8/8 prompts each, 32 fake calls each, $0, `live: false`, dataset SHA-256 matches |
| `fake-run-ai-engineer-report.md`, `.json` | One harness report as written in the box ("Mode: fake (does not count)") |
| `fake-run-proxy.log` | Only the proxy's own start-up and healthcheck lines: 0 connections from the box |
| `agents.txt` | claude 2.1.331, codex-cli 0.171.0, recipe flags as above |
| `environment.txt` | Host, Docker version, the AI commit, image ids |

The PR's CI runs record the same checks on a GitHub runner (Ubuntu 24.04).

[`evidence/2026-12-12-inhibit-ipv4/`](evidence/2026-12-12-inhibit-ipv4/): the host-reachability fix, the same
machine (Docker 29.9.3, Docker Desktop, WSL2 kernel 6.18), the same pinned `ai/`. `before/` is the branch with
the two new checks but the old `compose.sandbox.yaml`; `after/` adds `inhibit_ipv4`.

| File | Before | After |
|---|---|---|
| `host-probe.txt` | The network has gateway `172.22.0.1` (the host). From the box, 9 of 10 ports there answer with RST, and a stand-in web server on the host (`--network host`, `0.0.0.0:18555`) answers **HTTP 200**, without the proxy | No gateway. The same server is not reached from the box at any address the host has: the egress and `docker0` gateways and `host.docker.internal` are "network unreachable", and `.1` of the subnet is now the egress proxy's own address. Control: from the proxy's container the server answers 200, so it was up |
| `inside.txt`, `.json` | **19/20**: "the host does not answer on the sandbox network" FAILS (10 of 11 ports answer) | **20/20** (the host probe: timeout or EHOSTUNREACH on all 11) |
| `outside.txt`, `.json` | **9/10**: "the host has no address on the sandbox network" FAILS (`inhibit_ipv4=None`, gateway `172.21.0.1`) | **10/10**, canary found nowhere |
| `fake-run.txt` | | 10/10 seed skills completed in fake mode, 0 connections at the proxy |

On this machine port 8000 on the gateway timed out rather than answering, in both runs: something in the
Docker Desktop VM drops it. The check needs every port to be unanswered, so one silent port does not make it
pass.

## Notes

- **Transient DNS:** the proxy resolves allowed names through Docker's DNS and the host's resolver. A name
  that does not resolve after 3 tries gets **502** and an `"error"` log line (an outage), never 403 (a
  refusal). One such blip was seen while this was built.
- **IPv4 first:** `api.openai.com` also publishes IPv6 addresses, and a Docker bridge network usually has no
  IPv6 route. The proxy tries the IPv4 addresses first, then the others, until one connects. Before that,
  one check run failed with 502 for that host.
- **Docker Desktop:** once, the `sandbox-agents` image failed to unpack (`lchown ... claude.exe: no such
  file or directory`) and built fine on the next try. If you see it, rerun `build --agents`.
- **Logs:** the proxy logs host names, ports, decisions and byte counts, never content. Nothing in
  `sandbox.sh` prints a key. Don't add `set -x` to `sandbox.sh` or `entrypoint.sh`.
