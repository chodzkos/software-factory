#!/usr/bin/env python3
"""Decide mechanically whether a successor candidate is a *pins-only* change of an accepted one.

A pins-only change may take the shortened procedure (review of a few lines -> CI -> staging with reviewer
qualification and G9 -> production). Everything else takes the full procedure. The verdict is
PINS_ONLY_DIFF_OK only if ALL of the following hold for the two candidate trees:

- the same set of files with the same modes (no file added, removed or re-moded);
- only these files differ: hermes/model_pins.json, the three pin-quoting documents, SHA256SUMS;
- in the documents, every changed line is a line that quotes the reviewer pin (checked by line pattern);
- in SHA256SUMS, every changed line is the line of a file that is allowed to differ;
- the NEW pins pass the OLD (accepted) validator, and the NEW documents pass the OLD validator's document check.
The old tree's validator is used on purpose: a pins-only change cannot change the rules that judge it.

Usage: pins_only_diff.py OLD_TREE NEW_TREE      (exit 0 = pins-only, 1 = not pins-only / refused)
"""
from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import re
import stat
import sys
from pathlib import Path

PINS = "hermes/model_pins.json"
DOCS = {
    "hermes/README.md": re.compile(r"^\| `reviewer-gpt` \|"),
    "workflows/MODEL_ROUTING_POLICY.md": re.compile(r"^- provider pinned to "),
    "workflows/KANBAN_CONTRACT.md": re.compile(r"^`reviewer-gpt` jest przypięty do "),
}
SUMS = "SHA256SUMS"
ALLOWED = {PINS, SUMS, *DOCS}
SKIP_DIRS = {".git", "__pycache__"}


class NotPinsOnly(ValueError):
    pass


def tree(root: Path) -> dict[str, tuple[int, str]]:
    out: dict[str, tuple[int, str]] = {}
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(d for d in dirnames if d not in SKIP_DIRS)
        for name in filenames:
            path = Path(dirpath) / name
            st = path.lstat()
            rel = path.relative_to(root).as_posix()
            if stat.S_ISLNK(st.st_mode):
                raise NotPinsOnly(f"symlink:{rel}")
            out[rel] = (stat.S_IMODE(st.st_mode), hashlib.sha256(path.read_bytes()).hexdigest())
    return out


def _changed_lines(old: str, new: str) -> list[str]:
    a, b = old.splitlines(), new.splitlines()
    if len(a) != len(b):
        raise NotPinsOnly("line_count_changed")
    return [y for x, y in zip(a, b) if x != y] + [x for x, y in zip(a, b) if x != y]


def _old_validator(old_root: Path):
    spec = importlib.util.spec_from_file_location("sf_old_verify_model_pins", old_root / "hermes" / "verify_model_pins.py")
    if spec is None or spec.loader is None:
        raise NotPinsOnly("old_validator_missing")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def judge(old_root: Path, new_root: Path) -> dict:
    old, new = tree(old_root), tree(new_root)
    if set(old) != set(new):
        raise NotPinsOnly("file_set_differs:" + ",".join(sorted(set(old) ^ set(new))[:5]))
    changed = sorted(p for p in old if old[p] != new[p])
    for rel in changed:
        if old[rel][0] != new[rel][0]:
            raise NotPinsOnly(f"mode_changed:{rel}")
        if rel not in ALLOWED:
            raise NotPinsOnly(f"non_pin_file_changed:{rel}")
    if PINS not in changed:
        raise NotPinsOnly("pins_unchanged")
    for rel, pattern in DOCS.items():
        if rel in changed:
            lines = _changed_lines((old_root / rel).read_text(encoding="utf-8"), (new_root / rel).read_text(encoding="utf-8"))
            if not all(pattern.match(line) for line in lines):
                raise NotPinsOnly(f"doc_change_outside_pin_line:{rel}")
    if SUMS in changed:
        lines = _changed_lines((old_root / SUMS).read_text(encoding="utf-8"), (new_root / SUMS).read_text(encoding="utf-8"))
        names = {line.split("  ", 1)[1] if "  " in line else "" for line in lines}
        if not names <= (set(changed) - {SUMS}):
            raise NotPinsOnly("sums_change_outside_changed_files")
    validator = _old_validator(old_root)
    try:
        new_pins = validator.load(new_root / PINS)
        validator.check_docs(new_pins, new_root)
    except validator.PinsError as exc:
        raise NotPinsOnly(f"new_pins_refused_by_accepted_validator:{exc}") from None
    old_pins = json.loads((old_root / PINS).read_text(encoding="utf-8"))
    fields = []
    for role, entry in new_pins["roles"].items():
        for key, value in entry.items():
            if old_pins["roles"].get(role, {}).get(key) != value:
                fields.append(f"{role}.{key}: {old_pins['roles'].get(role, {}).get(key)} -> {value}")
    return {"pins_only": True, "changed_files": changed, "changed_fields": fields,
            "reviewer_changed": any(f.startswith("security_review.") for f in fields)}


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print("usage: pins_only_diff.py OLD_TREE NEW_TREE", file=sys.stderr)
        return 2
    try:
        result = judge(Path(argv[0]), Path(argv[1]))
    except (NotPinsOnly, OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        print(f"PINS_ONLY_DIFF_REFUSED: {exc}")
        return 1
    print("PINS_ONLY_DIFF_OK " + json.dumps(result, ensure_ascii=False, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
