# AI-15: wording-only SkillSpec refinement

## Scope and acceptance

AI-15 refines ordinary wording in the `ai-engineer`, `marketing-strategist`, and `review-nda`
SkillSpecs. The canonical examples in `examples/skillspec/` remain unchanged; the proposed edited
copies are kept as validation fixtures in `tests/fixtures/ai15/`.

The AI refiner is an explicit step after Backend compilation. It sends each compiled Markdown
artifact to the wording prompt, stages all results separately, and checks the package. If a
refined artifact fails, it makes one repair call with that artifact's check errors; if the repair
still fails, returns empty content, or raises an LLM error, that artifact is restored byte-for-byte
from the original package. The output directory is published after all package invariants pass.
Non-Markdown files are copied byte-for-byte. A sibling `<output-name>.ai15-refiner.json` report
lists successfully refined files separately from files that fell back to their originals. The
check requires:

- The same package files, frontmatter presence and keys, and unchanged frontmatter values except
  `description`.
- The same headings in the same order, fenced code blocks, inline code, path literals, commands,
  link targets, and list structure.
- Descriptions within the platform's `PLATFORM_LIMITS` and no XML-like tags in visible prose.
- No output directory until invariants pass, either on the refined artifacts or on the originals
  restored as fallbacks.

The checker lives in `evaluation/ai15_package_check.py`. It shares the XML-tag rule with
`core/spec/validator.py` through `contains_xml_tag`; it does not duplicate that rule.
Code, Markdown autolinks, and generic type notation are excluded from the visible-prose XML scan.

## Reproducible check

Compile the pre-refinement and refined SkillSpecs with the Backend compiler pinned to commit
`af265589004bc070fbe0e3e9dfba9114ad32d211` (`abdo/skillspec-compiler`). That pinned compiler
commit is not reproducible from the current `main` branch until BE-09 lands. (BE-09 has since
landed on origin/Backend, at `6401120`: E19 below uses that commit.) Place each compiled
skill package under its own directory, then run the refiner separately for Claude and Codex:

```powershell
python -m evaluation.ai15_refiner `
  --before C:\path\to\claude\ai-engineer `
  --after C:\path\to\claude\ai-engineer-refined `
  --platform claude `
  --live
```

`--live` permits real, paid model calls; the CLI refuses them unless this flag is present. Use it
only after cost approval. The command writes to a new output directory and refuses to overwrite
one. To compare previously compiled package trees without running the refiner:

```powershell
python -m evaluation.ai15_package_check `
  --before C:\path\to\packages-before `
  --after C:\path\to\packages-after
```

The comparison baseline used the original SkillSpecs from AI branch commit
`95a2da28bf3fe87ace57578a130a7d13d6eb3b9c`; edited examples are test fixtures and not canonical
source files.

## Verification

- Unit tests exercise the prompt, fixture validation, the live-call guard, package output staging,
  invariant rejection, and the CLI/checker paths. No live model calls are made by the tests.
- No paid refiner execution was run as part of that change (#30). E19 below is the first.
- Earlier compiler verification passed for 23 compiled Claude and Codex files and 35 pinned
  Backend compiler tests; those results predate the integrated AI refiner.

This is the AI-owned interim package check, not a replacement for the Backend's future official
post-compilation package validator. Backend's validator is now available (BE-09):
E19 below runs it on refined packages, and keeps the wording-only checks.

## E19: checked against BE-09's package validator

BE-09's compiler and package validator are on origin/Backend at `6401120` (#73,
`backend/app/compiler/package_validator.py`, `validate_package`). E19 runs the refiner on real
compiled packages and then runs that validator on them. The code is `evaluation/ai15/`.

**What it runs.** Three seed skills from E15 (`E15:architect-seed-2026-11-29`, the same run as
the book's `nda-review` package): `review-nda`, plus `ai-engineer` and `marketing-strategist`, the
two other skills this doc already scopes. Claude Code only. For each one:

1. Compile E15's spec with Backend's `ClaudeCompiler` at `6401120`. It runs offline, from a
   `git archive` of `backend/` in a temp folder, in the sandbox environment (no key, no HTTP).
   Then run `validate_package(files, "claude_code")` on the compiled package. This is the
   baseline: if it fails, the run stops before any model call.
2. Run the refiner on the whole compiled package (`CLAUDE.md`, the agent, the commands and
   `SKILL.md`; `.claude/settings.json` is copied byte for byte).
3. Run Backend's validator on the refined package. Then run two structure checks:
   - `compare_packages`, the check the refiner gates itself on;
   - an independent skeleton check, `evaluation/ai15/structure.py`. It compares the file list,
     the non-Markdown bytes, the frontmatter keys and their values except `description`, every
     heading and list marker, labelled fields, code blocks, bare URLs and `$ARGUMENTS`-style
     placeholders. Without it, the result would rest on the refiner's own check.

**The rule, fixed before the run** (`evaluation/ai15/__init__.py`, `RULE`; first written in
f298b5d, amended on 2026-12-08 by the AI Lead, before any live call, to add (c)):

> AI-15 PASSES if all 3 refined packages (review-nda, ai-engineer, marketing-strategist; Claude
> Code) pass: a package passes only if (a) BE-09's package validator passes on it
> (validate_package, platform claude_code, at the Backend commit named in the report), (b) it
> has no structural diff (the AI-15 package check, compare_packages, and the independent
> skeleton check both report nothing), and (c) at least one of its files was actually changed
> by the refiner (a file that fell back to the original does not count). It FAILS if any
> package fails (a), (b) or (c), or the refiner gives no refined package for any reason other
> than a provider error, a timeout or the budget (a rejected package, an invalid or empty model
> reply). A package left without a refined output by a provider error, a timeout or the budget,
> with no measured failure elsewhere, leaves the verdict NOT DECIDED (a new run is needed).
> Reported, not gated: how many Markdown files were refined or fell back to the original, and
> the cost.

**Why (c).** A file that falls back is the compiled original, so it passes (a) and (b). Without
(c), a package whose files all fell back would pass without being refined.

```powershell
cd ai
# Plan only: compiles, runs the baseline validator, prints the call count and cost. No model call.
python -m evaluation.ai15 run --source-run <E15 run folder> --backend-ref 6401120
# The paid run (after cost approval), capped by --budget-usd:
python -m evaluation.ai15 run --source-run <E15 run folder> --backend-ref 6401120 --live --budget-usd <cap>
```

The E15 run folder is not in Git: it holds request text. The command checks it against E15's
registered `source_sha256`. The report goes to `evaluation/ai15/reports/`, and the id-only
tracked run goes to `evaluation/ai15/reports/runs/<run>/predictions.jsonl`. `reproduce check`
re-scores that file with the same `score()`.

### Result: AI-15 PASSED (E19, run 7 Dec 2026 23:40 UTC)

Report: [`ai15-verify-2026-12-07`](../../evaluation/ai15/reports/ai15-verify-2026-12-07.md),
registered as `E19:ai15-verify-2026-12-07`. Run at 46bb7fa, after the amended rule.

| Skill | Markdown files | Refined | Fell back | Changed | Validator before / after | Structure checks |
|---|---|---|---|---|---|---|
| review-nda | 5 | 5 | 0 | 4 | pass / pass | no diff |
| ai-engineer | 6 | 6 | 0 | 5 | pass / pass | no diff |
| marketing-strategist | 5 | 5 | 0 | 3 | pass / pass | no diff |

- **Cost:** $0.2362 in 16 calls, no repair call and no provider error. The estimate before the run
  was $0.4066 expected (budget $0.50).
- **What changed:** commas, articles, "Acts as" to "You act as", and lower-case after a colon in
  command descriptions. The three `SKILL.md` files and marketing-strategist's `CLAUDE.md` came
  back unchanged.
- **More than wording, in two descriptions** (measured, not gated: description text is free under
  both checks). The compiler had cut review-nda's `review-nda` command description off at
  "…share or rec…"; the refiner completed it ("…share or receive.") and dropped the skill title.
  `prepare-negotiation-points` gained ", then draft neutral questions or revisions for them",
  taken from its own step 2. Both are faithful to the package, but they add meaning, which the
  prompt's "wording only" does not intend. A follow-up could hold descriptions to the original
  facts, or have the compiler stop truncating them.
- **Not covered:** Codex packages, the other 7 seed skills, and reference files (the compiler
  emits none).
