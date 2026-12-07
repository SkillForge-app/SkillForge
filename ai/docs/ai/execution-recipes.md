# Execution recipes: running a skill headless in Claude Code and Codex (for BE)

For Backend, building the task "Headless runner adapters for Claude Code and Codex". These are the AI team's official recipes: how to run one test prompt against one compiled skill package on each platform, and what to record about the run. This document replaces the v0 sent to Backend on WhatsApp; the changes from v0 are in section 7.

**How this was checked (2026-12-05).** Every flag and field below was checked against the official docs listed in section 8. Neither `claude` nor `codex` was installed on the machine used, so no `--help` output was checked, and no model call was made. Anything the docs don't state is marked **unverified**.

## 1. What the adapter does

- **One run** = one prompt × one skill version × one platform × one model.
- **A fresh temp root per run,** deleted afterwards (after the raw output is saved elsewhere):

  ```text
  <tmp>/home/                      empty: HOME for the CLI (section 4)
  <tmp>/work/                      the CLI's working directory, holding only the skill package:
      .claude/skills/<slug>/       Claude Code
      .agents/skills/<slug>/       Codex
  ```

  - **Only what the compiler (BE-09) wrote.** No `CLAUDE.md`, `AGENTS.md`, `.claude/settings.json` or `.mcp.json`. Without `--bare`, `claude -p` "runs the hooks in a project's `.claude/settings.json` and connects the MCP servers in its `.mcp.json`, even in a folder you've never trusted."
- **The adapter returns the raw output plus the usage record (section 5).** It doesn't parse triggers or judge the answer: deciding whether the skill loaded is AI's job (AI-17), from the raw output.
- **No real calls in CI.** Backend's tests use a fake `claude` / `codex` binary (the binary path comes from config, or the fake is first on `PATH`). The fake prints a recorded stdout fixture shaped like sections 2 and 3, exits with a chosen code, or sleeps past a short test timeout. Real runs happen only in the worker.

## 2. Claude Code

Run from `<tmp>/work/`, as an argument list (never a shell string: the prompt is user text):

```python
argv = [
    claude_bin, "-p", prompt,
    "--output-format", "json",          # AI-17 trigger runs: "stream-json", "--verbose"
    "--model", model,                   # from config
    "--max-turns", "10",
    "--max-budget-usd", "0.50",
    "--allowedTools", "Read,Grep,Glob",
]
```

| Flag | Status | Note |
|---|---|---|
| `-p "<prompt>"` | Verified | Non-interactive (print) mode |
| `--output-format json` | Verified | One JSON object: "result, session ID, and metadata" |
| `--output-format stream-json --verbose` | Verified | Newline-delimited JSON. Use it for trigger detection: it carries the run's `tool_use` and `tool_result` blocks. The docs' streaming example passes `--verbose`; they don't say it is required with `stream-json`, so keep it. The final line is the `type: "result"` message |
| `--model <m>` | Verified | An alias or a full model name; we pass the full name from config |
| `--max-turns 10` | Verified | Print mode only. What the CLI does at the limit is **unverified** (the Agent SDK reports result subtype `error_max_turns`) |
| `--max-budget-usd 0.50` | Verified | Print mode only. A client-side estimate: "Spend can pass the cap, so leave headroom." The SDK subtype `error_max_budget_usd` is **unverified** for the CLI |
| `--allowedTools "Read,Grep,Glob"` | Verified | Comma-separated, as in the docs' headless example. **It pre-approves these tools; it doesn't restrict to them.** "Calls to tools you didn't list run if they need no approval." In a `-p` run, "a call that needs approval is denied" (such as Bash or Edit). Denials appear in the result's `permission_denials` |
| `ANTHROPIC_API_KEY` | **Unverified** for this recipe | The docs state it for `--bare` mode only. We can't use `--bare`: it skips skill auto-discovery, which is exactly what we test. That non-bare `-p` authenticates from `ANTHROPIC_API_KEY` is unverified; confirm it on the first staging run |
| `claude --version` | Verified | For `cli_version` |

- **Not in the recipe:** `--tools "Read,Grep,Glob"` would restrict the tool set. It is **unverified** whether that also hides the tool that loads skills, which would break every trigger test. Don't add it until AI-17 checks it.
- **Verified, optional:** `--no-session-persistence` ("sessions are not saved to disk", print mode only). It is harmless here, since the temp root is deleted anyway.

## 3. Codex

Run from `<tmp>/work/`, with `CODEX_API_KEY` set only in this process's environment (section 4):

```python
argv = [
    codex_bin, "exec",
    "--json",
    "--model", model,                   # from config
    "--sandbox", "read-only",
    "--skip-git-repo-check",            # added since v0: <tmp>/work/ is not a Git repository
    prompt,
]
```

| Flag | Status | Note |
|---|---|---|
| `codex exec "<prompt>"` | Verified | Non-interactive mode |
| `--json` | Verified | stdout becomes JSONL. Event types: `thread.started`, `turn.started`, `turn.completed`, `turn.failed`, `item.*` (`item.started`, `item.completed`) and `error`. Progress goes to stderr |
| `--model <m>` (`-m`) | Verified | "Override the configured model for this run" |
| `--sandbox read-only` | Verified | Also the `codex exec` default; pass it anyway. **Never `danger-full-access`,** and never `--dangerously-bypass-approvals-and-sandbox` (`--yolo`) |
| `--skip-git-repo-check` | Verified | "Codex requires commands to run inside a Git repository". A throwaway read-only directory is the "safe" case the docs allow this flag for |
| `CODEX_API_KEY` | Verified | "set `CODEX_API_KEY` only for the Codex invocation that needs it". Also: "`codex exec` reuses saved CLI authentication by default", so the worker must have no saved login (the empty `HOME` handles it) |
| `codex --version` | **Unverified** | Not on the pages read; check it in the worker image |

- **Item types** documented: agent messages, reasoning, command executions, file changes, MCP tool calls, web searches and plan updates. Only `agent_message` and `command_execution` appear as literal type strings. **No skill-load event is documented,** so keep the whole stdout: AI-17 decides from it.
- **Verified, optional:** `--ephemeral` ("Run without persisting session rollout files to disk") and `--ignore-user-config`.
- **Bundled system skills:** Codex also loads skills "bundled with Codex". They are the same in every run; AI-17 accounts for them.

## 4. Environment, keys and isolation

- **Build the child environment from scratch;** don't inherit the worker's. The worker already holds `ANTHROPIC_API_KEY` (the pipeline's fallback hop, [backend-integration.md](backend-integration.md) section 4), `OPENROUTER_API_KEY` and database DSNs, and none of them belong in a CLI run.

  ```python
  def child_env(home: str, key_name: str, key: str) -> dict[str, str]:
      # key_name: "ANTHROPIC_API_KEY" for claude, "CODEX_API_KEY" for codex
      return {"PATH": os.environ["PATH"], "HOME": home, key_name: key}
  ```

- **`HOME` is the run's empty `<tmp>/home/`.** Both CLIs read the user's home:
  - Claude Code without `--bare` loads "anything configured in the working directory or `~/.claude`";
  - Codex reads skills from `$HOME/.agents/skills` and `/etc/codex/skills`.
  - The worker image must have nothing in `/etc/codex/skills`. Whether an empty `HOME` isolates every user-level setting of each CLI is **unverified**.
- **Never put keys in code or logs.** Don't log the child environment, and don't log a CLI's stderr unfiltered.
- **Models and keys come from config.** Their names and final values are set with OPS-14. Whether the runner uses its own Anthropic key, separate from the pipeline's fallback key, is also decided there.

## 5. Timeout and the usage record

**Timeout: 300 s wall clock,** on top of the CLIs' own limits. The CLI starts in its own process group; on timeout the whole group is killed (a CLI's tool calls are child processes):

```python
start = time.monotonic()
with open(raw_path, "wb") as out, open(raw_path + ".stderr", "wb") as err:
    proc = subprocess.Popen(argv, cwd=work_dir, env=env, stdin=subprocess.DEVNULL,
                            stdout=out, stderr=err, start_new_session=True)
    try:
        exit_code, timed_out = proc.wait(timeout=300), False
    except subprocess.TimeoutExpired:
        os.killpg(proc.pid, signal.SIGKILL)
        proc.wait()
        exit_code, timed_out = None, True
wall_ms = int((time.monotonic() - start) * 1000)
```

**One usage record per run:**

| Field | Claude Code | Codex |
|---|---|---|
| `platform` | `claude_code` | `codex` (DE-12's closed list) |
| `cli_version` | `claude --version` | `codex --version` (**unverified**) |
| `model` | The value passed to `--model` | The value passed to `--model` |
| `skill_id`, `skill_version`, `prompt_id` | From the job | From the job |
| `exit_code` | The process's exit code; `null` when `timed_out` | Same |
| `timed_out` | `true` when the 300 s timeout killed it | Same |
| `wall_ms` | The adapter's clock (above), so both platforms compare and a killed run has one | Same |
| `input_tokens` | Final JSON `usage.input_tokens` (**unverified** field name) | Sum of `usage.input_tokens` over `turn.completed` events |
| `output_tokens` | `usage.output_tokens` (**unverified**) | Sum of `usage.output_tokens` |
| `cached_tokens` | `usage.cache_read_input_tokens` (**unverified**) | Sum of `usage.cached_input_tokens` |
| `cost_usd` | Final JSON `total_cost_usd` (verified) | `null`: Codex reports no cost. AI computes it later from prices |
| `raw_output_path` | Saved stdout | Saved stdout (JSONL) |

- **Claude's final JSON** is the single object with `--output-format json`, or the last `type: "result"` line with `stream-json`. Its `usage` object's sub-fields aren't listed in the docs (the SDK type `NonNullableUsage` isn't expanded there). It is also **unverified** whether it covers the whole run or only the last turn. `duration_ms` stays in the raw output; `wall_ms` is the adapter's.
- **Codex's documented `usage`** is `input_tokens`, `cached_input_tokens`, `output_tokens` and `reasoning_output_tokens`. Whether `output_tokens` includes the reasoning tokens is **unverified**; the raw output keeps both.
- **No final JSON or no `turn.completed`** (timeout, crash, auth error): the token fields and `cost_usd` are `null`. The record is still written.

## 6. What is still unverified

To check on the first staging runs, or with `--help` in the worker image (no model call needed for the version and help checks):
- Claude: `ANTHROPIC_API_KEY` for a non-bare `-p` run; the `usage` sub-field names and their scope; what `--max-turns` and `--max-budget-usd` do at the limit; whether `--tools` hides the skill-loading tool.
- Codex: `codex --version`; whether `output_tokens` includes `reasoning_output_tokens`.
- Both: whether an empty `HOME` isolates all user-level configuration.

## 7. Changes from v0

- **Codex: `--skip-git-repo-check` added.** Without it, `codex exec` in a fresh temp directory refuses to run.
- **A child environment built from scratch and an empty `HOME` per run.** Both CLIs load user-level skills and settings, and the worker's environment holds other keys.
- **`--allowedTools` explained:** it pre-approves, it doesn't restrict. The flag is unchanged.
- **`wall_ms` comes from the adapter's clock** on both platforms; **`exit_code` is `null` on a timeout.**

## 8. Sources (read 2026-12-05)

- Claude Code headless mode: <https://code.claude.com/docs/en/headless>
- Claude Code CLI reference: <https://code.claude.com/docs/en/cli-reference>
- Agent SDK TypeScript reference, for the result message type: <https://code.claude.com/docs/en/agent-sdk/typescript>
- Codex non-interactive mode: <https://developers.openai.com/codex/noninteractive>. The developers.openai.com Codex pages now redirect to learn.chatgpt.com: [non-interactive-mode](https://learn.chatgpt.com/docs/non-interactive-mode), [developer-commands](https://learn.chatgpt.com/docs/developer-commands?surface=cli) (CLI flags), [build-skills](https://learn.chatgpt.com/docs/build-skills) (skill locations) and [agent-approvals-security](https://learn.chatgpt.com/docs/agent-approvals-security)
