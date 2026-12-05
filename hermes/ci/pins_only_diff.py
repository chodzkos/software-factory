#!/usr/bin/env python3
"""Decide mechanically whether a successor candidate archive is a *pins-only* change of an accepted one.

A pins-only change may take the shortened procedure (review of a few lines -> CI -> staging with reviewer
qualification and G9 -> production). Everything else takes the full procedure. The comparison works on the two
candidate ARCHIVES (their SOURCE_MANIFEST.json and member bytes), never on directory trees, so caches, symlinks or
special files in a working tree cannot hide a change. PINS_ONLY_DIFF_OK only if ALL of the following hold:

- both archives are well-formed: every manifest row is a member whose bytes match sha256 and size, no extra members;
- the same set of paths with the same modes;
- only these software-factory files differ: hermes/model_pins.json, the three pin-quoting documents, SHA256SUMS;
- in each document, every changed line equals the old line with the old reviewer model replaced by the new one;
- SHA256SUMS changes too; every changed file has its SHA256SUMS line changed, every changed line is the line of a file
  that is allowed to differ, and its new hash is the sha256 of that file's new bytes;
- the NEW pins and documents pass the OLD (accepted) archive's validator. A pins-only change therefore cannot change the
  rules that judge it. The OLD archive must be the accepted, owner-held archive (its sha256 pinned by the caller).

Usage: pins_only_diff.py OLD.zip NEW.zip OLD_MANIFEST_SHA256   (exit 0 = pins-only, 1 = not pins-only / refused)
OLD_MANIFEST_SHA256 is the accepted predecessor's manifest hash; a different OLD archive is refused.
"""
from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import shutil
import sys
import tempfile
import zipfile
from pathlib import Path

SF = "candidate/software-factory/"
PINS = "hermes/model_pins.json"
VALIDATOR = "hermes/verify_model_pins.py"
DOCS = ("hermes/README.md", "workflows/MODEL_ROUTING_POLICY.md", "workflows/KANBAN_CONTRACT.md")
SUMS = "SHA256SUMS"
ALLOWED = {PINS, SUMS, *DOCS}


class NotPinsOnly(ValueError):
    pass


def _strict(pairs):
    out = {}
    for k, v in pairs:
        if k in out:
            raise NotPinsOnly(f"duplicate_key:{k}")
        out[k] = v
    return out


def read_archive(path: Path) -> tuple[dict[str, tuple[int, str]], dict[str, bytes], bytes]:
    """Rows {path: (mode, sha256)} and software-factory member bytes, after checking every row against its member."""
    with zipfile.ZipFile(path) as z:
        if z.testzip() is not None:
            raise NotPinsOnly(f"bad_zip:{path.name}")
        raw = z.read("SOURCE_MANIFEST.json")
        manifest = json.loads(raw, object_pairs_hook=_strict)
        rows: dict[str, tuple[int, str]] = {}
        data: dict[str, bytes] = {}
        for row in manifest["files"]:
            p = row["path"]
            if p in rows or not isinstance(p, str) or p.startswith("/") or ".." in p.split("/"):
                raise NotPinsOnly(f"manifest_path:{p}")
            member = z.read(p)
            if hashlib.sha256(member).hexdigest() != row["sha256"] or len(member) != row["size"]:
                raise NotPinsOnly(f"member_mismatch:{p}")
            rows[p] = (int(row["mode"]), row["sha256"])
            if p.startswith(SF):
                data[p[len(SF):]] = member
        if set(z.namelist()) != set(rows) | {"SOURCE_MANIFEST.json"}:
            raise NotPinsOnly(f"unlisted_members:{path.name}")
    return rows, data, raw


def _pairs(old: str, new: str) -> list[tuple[str, str]]:
    a, b = old.splitlines(), new.splitlines()
    if len(a) != len(b):
        raise NotPinsOnly("line_count_changed")
    return [(x, y) for x, y in zip(a, b) if x != y]


def _old_validator(source: bytes):
    with tempfile.TemporaryDirectory(prefix="sf-pins-only-") as td:
        path = Path(td) / "verify_model_pins.py"
        path.write_bytes(source)
        spec = importlib.util.spec_from_file_location("sf_old_verify_model_pins", path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
    return module


def judge(old_zip: Path, new_zip: Path, expected_old_manifest: str) -> dict:
    old_rows, old_data, old_raw = read_archive(old_zip)
    if hashlib.sha256(old_raw).hexdigest() != expected_old_manifest:
        raise NotPinsOnly("old_archive_is_not_the_accepted_predecessor")
    new_rows, new_data, _ = read_archive(new_zip)
    if set(old_rows) != set(new_rows):
        raise NotPinsOnly("file_set_differs:" + ",".join(sorted(set(old_rows) ^ set(new_rows))[:5]))
    changed = sorted(p for p in old_rows if old_rows[p] != new_rows[p])
    for p in changed:
        if old_rows[p][0] != new_rows[p][0]:
            raise NotPinsOnly(f"mode_changed:{p}")
        if not p.startswith(SF) or p[len(SF):] not in ALLOWED:
            raise NotPinsOnly(f"non_pin_file_changed:{p}")
    rel = {p[len(SF):] for p in changed}
    if PINS not in rel:
        raise NotPinsOnly("pins_unchanged")
    validator = _old_validator(old_data[VALIDATOR])
    root = Path(tempfile.mkdtemp(prefix="sf-pins-only-docs-"))
    try:
        for d in DOCS:
            (root / d).parent.mkdir(parents=True, exist_ok=True)
            (root / d).write_bytes(new_data[d])
        (root / PINS).parent.mkdir(parents=True, exist_ok=True)
        (root / PINS).write_bytes(new_data[PINS])
        try:
            new_pins = validator.load(root / PINS)
            validator.check_docs(new_pins, root)
        except validator.PinsError as exc:
            raise NotPinsOnly(f"new_pins_refused_by_accepted_validator:{exc}") from None
    finally:
        shutil.rmtree(root)
    old_pins = json.loads(old_data[PINS])
    old_model = old_pins["roles"]["security_review"]["model"]
    new_model = new_pins["roles"]["security_review"]["model"]
    for d in DOCS:
        if d in rel:
            for x, y in _pairs(old_data[d].decode("utf-8"), new_data[d].decode("utf-8")):
                if old_model == new_model or x.replace(old_model, new_model) != y:
                    raise NotPinsOnly(f"doc_change_beyond_model_name:{d}")
    if SUMS not in rel:
        raise NotPinsOnly("sums_not_updated")
    if SUMS in rel:
        names, new_lines = set(), []
        for x, y in _pairs(old_data[SUMS].decode("utf-8"), new_data[SUMS].decode("utf-8")):
            for line in (x, y):
                names.add(line.split("  ", 1)[1] if "  " in line else "")
            new_lines.append(y)
        if not names <= (rel - {SUMS}):
            raise NotPinsOnly("sums_change_outside_changed_files")
        if not (rel - {SUMS}) <= names:
            raise NotPinsOnly("sums_line_not_updated:" + ",".join(sorted((rel - {SUMS}) - names)))
        for y in new_lines:
            digest, _, name = y.partition("  ")
            if hashlib.sha256(new_data[name]).hexdigest() != digest:
                raise NotPinsOnly(f"sums_hash_mismatch:{name}")
    fields = []
    for role, entry in new_pins["roles"].items():
        for key, value in entry.items():
            before = old_pins["roles"].get(role, {}).get(key)
            if before != value:
                fields.append(f"{role}.{key}: {before} -> {value}")
    return {"pins_only": True, "changed_files": sorted(rel), "changed_fields": fields,
            "reviewer_changed": any(f.startswith("security_review.") for f in fields),
            "old_manifest_sha256": hashlib.sha256(old_raw).hexdigest()}


def main(argv: list[str]) -> int:
    if len(argv) != 3:
        print("usage: pins_only_diff.py OLD.zip NEW.zip OLD_MANIFEST_SHA256", file=sys.stderr)
        return 2
    try:
        result = judge(Path(argv[0]), Path(argv[1]), argv[2])
    except (NotPinsOnly, OSError, KeyError, ValueError, UnicodeDecodeError, zipfile.BadZipFile) as exc:
        print(f"PINS_ONLY_DIFF_REFUSED: {exc.__class__.__name__}: {exc}")
        return 1
    print("PINS_ONLY_DIFF_OK " + json.dumps(result, ensure_ascii=False, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
