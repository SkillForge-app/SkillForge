"""Every alert has a runbook (OPS-18). Run by devops/monitoring/ci-checks.sh, and by you:

    python devops/monitoring/check_runbooks.py              # check the repository; exit 1 on any problem
    python devops/monitoring/check_runbooks.py --selftest   # prove each check fails on a broken copy

For every rule in ai/ops/alerts.yaml and devops/monitoring/rules/*.yaml it fails when:
  - the rule has no runbook_url, or the URL isn't a path relative to the repository;
  - the file doesn't exist, or its #anchor matches no heading (GitHub's anchor rules);
  - a DevOps runbook (devops/runbooks/...) lacks one of the four sections ("What it means", "How to check",
    "How to fix", "When to escalate"); an anchored section elsewhere (AI's runbook) lacks AI_SECTION_LABELS;
  - the index, devops/runbooks/README.md, misses the alert, lists one that doesn't exist, or disagrees on its
    severity, team or link;
  - a file in devops/runbooks/alerts/ belongs to no rule.
In the on-call documents (devops/runbooks/, devops/oncall.md, devops/incidents/) it also fails on a broken
relative link or anchor, and on anything that looks like contact details or a token: those never go in the repo.
Needs PyYAML (in AI's locked environment, like the exporter's self-test).
"""
from __future__ import annotations

import argparse
import re
import shutil
import sys
import tempfile
import unicodedata
from pathlib import Path

import yaml

RULE_FILES = ("ai/ops/alerts.yaml", "devops/monitoring/rules/*.yaml")
INDEX = "devops/runbooks/README.md"
ALERT_DIR = "devops/runbooks/alerts"
DEVOPS_RUNBOOKS = "devops/runbooks/"
DEVOPS_SECTIONS = ("What it means", "How to check", "How to fix", "When to escalate")
# AI's sections (ai/docs/ai/runbook.md) use bold labels. Today they have "Means" and "Do"; once AI's runbook has
# "Check" and "Escalate" in every section (the AI-branch PR) and that reaches DevOps, add them here.
AI_SECTION_LABELS = ("Means", "Do")
ONCALL_DOCS = ("devops/runbooks/**/*.md", "devops/oncall.md", "devops/incidents/*.md")
NEVER_IN_REPO = {
    "an email address": re.compile(r"\b[\w.+-]+@[\w-]+\.[\w.-]+\b"),
    "a phone number": re.compile(r"\+\d{1,3}[\s-]?\(?\d{2,4}\)?[\s-]?\d{3,4}[\s-]?\d{3,4}\b"),
    "a Telegram chat id": re.compile(r"(?<![\w.])-100\d{6,}\b"),
    "a Telegram bot token": re.compile(r"\b\d{8,10}:[A-Za-z0-9_-]{30,}\b"),
    "a GitHub token": re.compile(r"\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{20,}\b|\bgithub_pat_[A-Za-z0-9_]{20,}\b"),
    "an API key": re.compile(r"\bsk-[A-Za-z0-9-]{20,}\b"),
}
LINK = re.compile(r"(?<!!)\[[^\]]*\]\(([^)\s]+)\)")
INDEX_ROW = re.compile(r"^\|\s*`(?P<alert>[A-Za-z0-9_]+)`\s*\|\s*(?P<severity>\w+)\s*\|\s*(?P<team>\w+)\s*\|\s*\[[^\]]*\]\((?P<link>[^)\s]+)\)\s*\|\s*$")


def slug(heading: str) -> str:
    """GitHub's anchor for a heading: lower case, punctuation removed, spaces to hyphens."""
    text = re.sub(r"[`*_~]|<[^>]+>", "", heading).strip().lower()
    text = "".join(ch for ch in text if ch in " -_" or unicodedata.category(ch)[0] in "LN")
    return text.replace(" ", "-")


def headings(path: Path) -> list[tuple[int, str, int]]:
    """(level, text, line index) of each heading outside code fences."""
    found, fenced = [], False
    for i, line in enumerate(path.read_text(encoding="utf-8").splitlines()):
        if line.lstrip().startswith(("```", "~~~")):
            fenced = not fenced
            continue
        m = None if fenced else re.match(r"^(#{1,6})\s+(.+?)\s*#*\s*$", line)
        if m:
            found.append((len(m.group(1)), m.group(2), i))
    return found


def anchors(path: Path) -> dict[str, int]:
    seen: dict[str, int] = {}
    result: dict[str, int] = {}
    for _, text, i in headings(path):
        base = slug(text)
        n = seen.get(base, 0)
        seen[base] = n + 1
        result[base if n == 0 else f"{base}-{n}"] = i
    return result


def section(path: Path, line: int) -> str:
    """The text from the heading at `line` to the next heading of the same or a higher level."""
    lines = path.read_text(encoding="utf-8").splitlines()
    level = next(lv for lv, _, i in headings(path) if i == line)
    end = next((i for lv, _, i in headings(path) if i > line and lv <= level), len(lines))
    return "\n".join(lines[line:end])


def load_rules(root: Path) -> list[dict]:
    rules = []
    for pattern in RULE_FILES:
        for file in sorted(root.glob(pattern)):
            for group in (yaml.safe_load(file.read_text(encoding="utf-8")) or {}).get("groups", []):
                for rule in group.get("rules", []):
                    if "alert" in rule:
                        rules.append({**rule, "_file": file.relative_to(root).as_posix()})
    return rules


def check_target(root: Path, where: str, target: str, errors: list[str]) -> tuple[Path, str] | None:
    """Check that a repo-relative `path#anchor` exists. Returns the file and anchor, or None."""
    path_part, _, anchor = target.partition("#")
    file = root / path_part
    if not path_part or not file.exists():
        errors.append(f"{where}: {path_part or target!r} does not exist")
        return None
    if anchor and file.is_file() and anchor not in anchors(file):
        errors.append(f"{where}: no heading for #{anchor} in {path_part}")
        return None
    return file, anchor


def check(root: Path) -> list[str]:
    errors: list[str] = []
    rules = load_rules(root)
    if not rules:
        return [f"no alert rules found under {', '.join(RULE_FILES)}"]
    by_name = {}
    for rule in rules:
        name, where = rule["alert"], f"{rule['_file']}: {rule['alert']}"
        if name in by_name:
            errors.append(f"{where}: the alert name is used twice")
        by_name[name] = rule
        url = (rule.get("annotations") or {}).get("runbook_url")
        if not url:
            errors.append(f"{where}: no runbook_url")
            continue
        if re.match(r"^[a-z]+:", url) or url.startswith("/"):
            errors.append(f"{where}: runbook_url must be relative to the repository, not {url!r}")
            continue
        found = check_target(root, where, url, errors)
        if not found:
            continue
        file, anchor = found
        rel = file.relative_to(root).as_posix()
        if rel.startswith(DEVOPS_RUNBOOKS):
            names = {text.strip() for level, text, _ in headings(file) if level == 2}
            for wanted in DEVOPS_SECTIONS:
                if wanted not in names:
                    errors.append(f"{where}: {rel} has no '## {wanted}' section")
        elif anchor:
            text = section(file, anchors(file)[anchor])
            for label in AI_SECTION_LABELS:
                if f"**{label}:**" not in text:
                    errors.append(f"{where}: the section #{anchor} in {rel} has no **{label}:**")

    index = root / INDEX
    if not index.exists():
        errors.append(f"{INDEX} does not exist")
    else:
        listed: dict[str, re.Match] = {}
        for line in index.read_text(encoding="utf-8").splitlines():
            m = INDEX_ROW.match(line)
            if m:
                listed[m["alert"]] = m
        for name, rule in by_name.items():
            m = listed.get(name)
            if m is None:
                errors.append(f"{INDEX}: no row for the alert {name}")
                continue
            labels = rule.get("labels") or {}
            for field in ("severity", "team"):
                if m[field] != str(labels.get(field)):
                    errors.append(f"{INDEX}: {name}'s {field} is {m[field]}, the rule says {labels.get(field)}")
            link = (index.parent / m["link"].split("#")[0]).resolve()
            target = (root / str((rule.get("annotations") or {}).get("runbook_url", "")).split("#")[0]).resolve()
            same_anchor = m["link"].partition("#")[2] == str((rule.get("annotations") or {}).get("runbook_url", "")).partition("#")[2]
            if link != target or not same_anchor:
                errors.append(f"{INDEX}: {name}'s link {m['link']} is not its runbook_url")
        for name in set(listed) - set(by_name):
            errors.append(f"{INDEX}: lists {name}, but no rule has that name")

    urls = {str((r.get("annotations") or {}).get("runbook_url", "")).split("#")[0] for r in rules}
    for file in sorted((root / ALERT_DIR).glob("*.md")):
        rel = file.relative_to(root).as_posix()
        if rel not in urls:
            errors.append(f"{rel}: no alert rule links it (rename it, or remove it with its alert)")

    for pattern in ONCALL_DOCS:
        for file in sorted(root.glob(pattern)):
            rel = file.relative_to(root).as_posix()
            text = file.read_text(encoding="utf-8")
            for n, line in enumerate(text.splitlines(), 1):
                for label, regex in NEVER_IN_REPO.items():
                    if regex.search(line):
                        errors.append(f"{rel}:{n}: looks like {label}; contact details and tokens never go in the repo")
                for target in LINK.findall(line):
                    if re.match(r"^[a-z]+:", target):
                        continue
                    if target.startswith("#"):
                        if target[1:] not in anchors(file):
                            errors.append(f"{rel}:{n}: no heading for {target}")
                        continue
                    path_part, _, anchor = target.partition("#")
                    dest = (file.parent / path_part).resolve()
                    if not dest.exists():
                        errors.append(f"{rel}:{n}: the link {target} goes nowhere")
                    elif anchor and dest.is_file() and anchor not in anchors(dest):
                        errors.append(f"{rel}:{n}: the link {target} has no such heading")
    return errors


# ------------------------------------------------------------------ self-test
COPY = ("ai/ops/*.yaml", "ai/docs/**/*.md", "devops/**/*.md", "devops/monitoring/rules/*.yaml", "docs/**/*.md")


def _copy(root: Path, dest: Path) -> None:
    for pattern in COPY:
        for file in root.glob(pattern):
            target = dest / file.relative_to(root)
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(file, target)


def _edit(path: Path, old: str, new: str) -> None:
    text = path.read_text(encoding="utf-8")
    assert old in text, f"self-test: {old!r} not in {path}"
    path.write_text(text.replace(old, new, 1), encoding="utf-8")


def selftest(root: Path) -> int:
    cases = {
        "an alert without runbook_url": lambda r: _edit(
            r / "devops/monitoring/rules/ops.yaml", "runbook_url: devops/runbooks/alerts/queuebacklog.md", "x_url: none"),
        "a runbook_url to a missing file": lambda r: (r / "devops/runbooks/alerts/servicedown.md").unlink(),
        "an anchor with no heading (AI's runbook)": lambda r: _edit(
            r / "ai/docs/ai/runbook.md", "### AILatencyHigh", "### AILatencyIsHigh"),
        "a DevOps runbook without its escalation section": lambda r: _edit(
            r / "devops/runbooks/alerts/queuebacklog.md", "## When to escalate", "## Escalation"),
        "an AI section without its labels": lambda r: _edit(
            r / "ai/docs/ai/runbook.md", "### AIUnpricedModel", "### AIUnpricedModel\n\n### Spacer"),
        "an alert missing from the index": lambda r: _edit(
            r / INDEX, "| `AISkillCostDrift` |", "| AISkillCostDrift |"),
        "an index row with the wrong severity": lambda r: _edit(
            r / INDEX, "| `ServiceDown` | page |", "| `ServiceDown` | ticket |"),
        "an alert runbook no rule links": lambda r: (r / ALERT_DIR / "oldalert.md").write_text("# old\n", encoding="utf-8"),
        "a broken link in the on-call policy": lambda r: _edit(
            r / "devops/oncall.md", "(runbooks/README.md)", "(runbooks/READ-ME.md)"),
        "an email address in the on-call policy": lambda r: _edit(
            r / "devops/oncall.md", "| Backup |", "| Backup (someone@example.org) |"),
        "a Telegram chat id in a runbook": lambda r: _edit(
            r / "devops/runbooks/llm-budget.md", "# The LLM budget runs out", "# The LLM budget runs out\n\nchat -1001234567890"),
    }
    failed = 0
    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp) / "base"
        _copy(root, base)
        problems = check(base)
        print(f"{'ok  ' if not problems else 'FAIL'} the unchanged copy passes")
        failed += bool(problems)
        for line in problems:
            print(f"       {line}")
        for number, (name, mutate) in enumerate(cases.items(), 1):
            work = Path(tmp) / f"case{number}"
            shutil.copytree(base, work)
            mutate(work)
            caught = check(work)
            print(f"{'ok  ' if caught else 'FAIL'} caught: {name}" + (f" ({caught[0]})" if caught else ""))
            failed += not caught
    print("check_runbooks self-test:", "passed" if not failed else f"{failed} FAILED")
    return 1 if failed else 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[2])
    parser.add_argument("--selftest", action="store_true")
    args = parser.parse_args()
    if args.selftest:
        return selftest(args.root)
    errors = check(args.root)
    for line in errors:
        print(f"check_runbooks: {line}", file=sys.stderr)
    rules = len(load_rules(args.root))
    print(f"check_runbooks: {rules} alerts, " + ("all have a runbook" if not errors else f"{len(errors)} problem(s)"))
    return 1 if errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
