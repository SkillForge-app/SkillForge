"""AI-15 verification (E19): refine compiled seed packages, then run Backend's package validator.

AI-15's done-when: "Package validator still passes after refinement". The refiner
(`evaluation/ai15_refiner.py`, prompt `evaluation/ai15_refine`) existed with offline tests only.
This run checks it against BE-09's real validator.

    python -m evaluation.ai15 run --source-run <E15 run folder> --backend-ref 6401120   # plan only
    python -m evaluation.ai15 run ... --live --budget-usd 0.20                           # paid

Steps, per seed skill in SKILLS (Claude Code only):
1. compile the E15 spec with Backend's ClaudeCompiler at `--backend-ref` (a `git archive` of
   backend/ into a temp folder, run with this interpreter in the sandbox environment: no secret,
   no HTTP), and run Backend's `validate_package(files, "claude_code")` on it (the baseline; a
   failing baseline stops the run before any model call);
2. run the AI-15 refiner on the compiled package (`--live` only; without it the run prints the
   call count and cost estimate and stops);
3. run Backend's validator on the refined package, and the two structure checks: the AI-15
   package check (`compare_packages`, the check the refiner gates itself on) and an
   independent one (`structure.skeleton_errors`), so the result does not rest on the
   refiner's own check alone.

The rule (RULE) was written down before the run (commit recorded in the report's entry).
"""

SKILLS = ("review-nda", "ai-engineer", "marketing-strategist")
PLATFORM = "claude"  # the refiner's name for it
BACKEND_PLATFORM = "claude_code"  # Backend's
SOURCE_ENTRY = "E15:architect-seed-2026-11-29"

# Amended on 2026-12-08 by the AI Lead, before any live call: (c), at least one file changed.
RULE = (
    "AI-15 PASSES if all 3 refined packages (review-nda, ai-engineer, marketing-strategist; "
    "Claude Code) pass: a package passes only if (a) BE-09's package validator passes on it "
    "(validate_package, platform claude_code, at the Backend commit named in the report), (b) it "
    "has no structural diff (the AI-15 package check, compare_packages, and the independent "
    "skeleton check both report nothing), and (c) at least one of its files was actually changed "
    "by the refiner (a file that fell back to the original does not count). It FAILS if any "
    "package fails (a), (b) or (c), or the refiner gives no refined "
    "package for any reason other than a provider error, a timeout or the budget (a rejected "
    "package, an invalid or empty model reply). A package left without a refined output by a "
    "provider error, a timeout or the budget, with no measured failure elsewhere, leaves the "
    "verdict NOT DECIDED (a new run is needed). Reported, not gated: how many Markdown files "
    "were refined or fell back to the original, and the cost."
)

__all__ = ["BACKEND_PLATFORM", "PLATFORM", "RULE", "SKILLS", "SOURCE_ENTRY"]
