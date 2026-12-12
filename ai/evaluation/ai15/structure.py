"""An independent structure check for AI-15: did the refiner change anything but wording?

Written separately from `evaluation/ai15_package_check.py` (the check the refiner gates itself
on), so E19 does not rest on that check alone. Two packages have the same structure when:

- they hold the same files (relative paths), and every non-Markdown file is byte-identical;
- per Markdown file: the same frontmatter keys in the same order, and the same values except
  `description`;
- the body has the same block skeleton: every heading line exactly; every list item's indent
  and marker; every labelled field (`**Label:** value` or `Label: value` alone on a line) with
  its label, and its value too when the value is one token (a name, a version, a path: data,
  not prose); fenced code blocks exactly; blockquotes, table rows (by cell count) and
  paragraphs by position (consecutive paragraph lines are one paragraph);
- the same bare URLs and `$PLACEHOLDER` tokens (e.g. `$ARGUMENTS`) in the same order.

Prose inside a paragraph, list item, quote or description may change. That is the wording.
"""

import re
from pathlib import Path

import yaml

_FENCE = re.compile(r"^ {0,3}(`{3,}|~{3,})")
_HEADING = re.compile(r"^ {0,3}#{1,6}[ \t]")
_ITEM = re.compile(r"^([ \t]*)([-*+]|\d+[.)])[ \t]+(.*)$")
_BOLD_FIELD = re.compile(r"^\*\*([^*\n]+?):\*\*[ \t]*(.*)$")
_PLAIN_FIELD = re.compile(r"^([A-Z][A-Za-z ]{0,30}):[ \t]+(\S.*)$")
_URL = re.compile(r"https?://[^\s)>\]`\"']+")
_PLACEHOLDER = re.compile(r"\$[A-Z][A-Z0-9_]*")

Block = tuple[str, ...]


def _field(text: str) -> Block | None:
    match = _BOLD_FIELD.match(text) or _PLAIN_FIELD.match(text)
    if match is None:
        return None
    label, value = match.group(1), match.group(2).strip()
    one_token = bool(value) and not re.search(r"\s", value)
    return ("field", label, value if one_token else "")


def _split_frontmatter(text: str) -> tuple[list[str] | None, dict[str, object] | None, str]:
    lines = text.splitlines(keepends=True)
    if not lines or lines[0].strip() != "---":
        return None, None, text
    for end in range(1, len(lines)):
        if lines[end].strip() == "---":
            data = yaml.safe_load("".join(lines[1:end])) or {}
            if not isinstance(data, dict):
                raise ValueError("frontmatter is not a mapping")
            return [str(k) for k in data], data, "".join(lines[end + 1 :])
    raise ValueError("unterminated frontmatter")


def skeleton(body: str) -> list[Block]:
    """The block skeleton of a Markdown body (see the module docstring)."""
    out: list[Block] = []
    in_paragraph = False
    fence: str | None = None
    code: list[str] = []
    for line in body.replace("\r\n", "\n").split("\n"):
        if fence is not None:
            code.append(line)
            if line.strip().startswith(fence) and line.strip().strip(fence[0]) == "":
                out.append(("code", "\n".join(code)))
                fence, code = None, []
            continue
        opening = _FENCE.match(line)
        if opening:
            fence, code, in_paragraph = opening.group(1), [line], False
            continue
        if not line.strip():
            in_paragraph = False
            continue
        if _HEADING.match(line):
            out.append(("heading", line.rstrip()))
            in_paragraph = False
            continue
        item = _ITEM.match(line)
        if item:
            label = _field(item.group(3))
            out.append(("item", item.group(1) + item.group(2), *(label[1:] if label else ())))
            in_paragraph = False
            continue
        if line.lstrip().startswith(">"):
            if not (out and out[-1] == ("quote",)):
                out.append(("quote",))
            in_paragraph = False
            continue
        if line.lstrip().startswith("|"):
            out.append(("table", str(line.strip().strip("|").count("|") + 1)))
            in_paragraph = False
            continue
        field = _field(line.strip())
        if field is not None:
            out.append(field)
            in_paragraph = False
            continue
        if not in_paragraph:
            out.append(("paragraph",))
            in_paragraph = True
    if fence is not None:
        out.append(("code-unclosed", "\n".join(code)))
    return out


def _markdown_errors(before: str, after: str) -> list[str]:
    try:
        keys_before, meta_before, body_before = _split_frontmatter(before)
        keys_after, meta_after, body_after = _split_frontmatter(after)
    except (ValueError, yaml.YAMLError) as exc:
        return [f"frontmatter unreadable ({type(exc).__name__})"]
    errors = []
    if keys_before != keys_after:
        errors.append("frontmatter keys or their order changed")
    elif meta_before is not None and meta_after is not None:
        for key in keys_before or []:
            if key != "description" and meta_before[key] != meta_after[key]:
                errors.append(f"frontmatter value {key!r} changed")
    a, b = skeleton(body_before), skeleton(body_after)
    if a != b:
        at = next(
            (i for i, (x, y) in enumerate(zip(a, b, strict=False)) if x != y), min(len(a), len(b))
        )
        errors.append(
            f"block skeleton changed at block {at + 1} ({len(a)} blocks before, {len(b)} after)"
        )
    if _URL.findall(before) != _URL.findall(after):
        errors.append("bare URLs changed")
    if _PLACEHOLDER.findall(before) != _PLACEHOLDER.findall(after):
        errors.append("$PLACEHOLDER tokens changed")
    return errors


def skeleton_errors(before_root: Path, after_root: Path) -> list[str]:
    """Every structural difference between two package folders; empty when only wording differs."""
    before = {
        p.relative_to(before_root).as_posix(): p for p in before_root.rglob("*") if p.is_file()
    }
    after = {p.relative_to(after_root).as_posix(): p for p in after_root.rglob("*") if p.is_file()}
    errors = []
    if before.keys() != after.keys():
        errors.append(
            f"file list changed (missing: {sorted(before.keys() - after.keys())}; "
            f"added: {sorted(after.keys() - before.keys())})"
        )
    for name in sorted(before.keys() & after.keys()):
        old, new = before[name].read_bytes(), after[name].read_bytes()
        if not name.lower().endswith(".md"):
            if old != new:
                errors.append(f"{name}: non-Markdown file changed")
            continue
        try:
            found = _markdown_errors(old.decode("utf-8"), new.decode("utf-8"))
        except UnicodeDecodeError:
            found = ["not UTF-8"]
        errors.extend(f"{name}: {e}" for e in found)
    return errors


__all__ = ["skeleton", "skeleton_errors"]
