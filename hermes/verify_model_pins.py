#!/usr/bin/env python3
"""Validate hermes/model_pins.json, the single source of truth for the factory's pinned models.

The file may change model *versions*; it may not change the factory's routing *rules*. Those rules live here, in
reviewed code, and a pins file that breaks any of them is refused:

- the security reviewer is a GPT model on native OpenAI (`openai-codex`) and is exactly the `reviewer-gpt` profile;
- the primary role is a GPT model on `openai-codex`;
- every API model name is an explicit version (contains a digit; no moving alias such as `latest` or `auto`);
- Claude execution keeps the two classes the execution guard knows (`sonnet` normal, `opus` deep) and their profiles;
- profile lists, roles and fields are exactly the expected ones (no extra keys, no duplicates).

Usage:
  verify_model_pins.py [PINS]                 validate, print MODEL_PINS_OK
  verify_model_pins.py --get ROLE.FIELD [PINS] validate, then print one value (used by bootstrap_profiles.sh)
  verify_model_pins.py --docs ROOT [PINS]     validate, then check that the documents quote the pinned reviewer model
Standard library only. Exit code 0 = OK, 1 = refused (message on stderr).
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path
from typing import Any

SCHEMA = "sf-model-pins/v1"
DEFAULT_PINS = Path(__file__).resolve().parent / "model_pins.json"
API_ROLES = ("security_review", "primary", "grok", "gemini")
CLAUDE_ROLES = {"claude_normal": ("sonnet", ["coder-claude", "reviewer-claude"]),
                "claude_deep": ("opus", ["architect-claude-opus"])}
ROLE_FIELDS = {"security_review": {"provider", "model", "profiles"}, "primary": {"provider", "model"},
               "grok": {"provider", "model", "profiles"}, "gemini": {"provider", "model", "profiles"},
               "claude_normal": {"class", "profiles"}, "claude_deep": {"class", "profiles"}}
FIXED_PROFILES = {"security_review": ["reviewer-gpt"], "grok": ["auditor-grok", "critic"],
                  "gemini": ["docs", "quick-reviewer", "task-decomposer"]}
NAME_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{0,79}$")
MOVING_ALIASES = ("latest", "auto", "default", "preview-latest")
NON_OPENAI_VENDORS = ("anthropic", "claude", "claude-code")


class PinsError(ValueError):
    pass


def _strict_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for key, value in pairs:
        if key in out:
            raise PinsError(f"duplicate_key:{key}")
        out[key] = value
    return out


def _reject_constant(name: str) -> Any:
    raise PinsError(f"non_finite_number:{name}")


def load(path: Path) -> dict[str, Any]:
    try:
        raw = path.read_text(encoding="utf-8")
    except OSError as exc:
        raise PinsError(f"pins_unreadable:{exc.__class__.__name__}") from None
    try:
        data = json.loads(raw, object_pairs_hook=_strict_object, parse_constant=_reject_constant)
    except json.JSONDecodeError as exc:
        raise PinsError(f"pins_not_json:{exc.msg}") from None
    validate(data)
    return data


def _api_name(value: Any, where: str) -> str:
    if not isinstance(value, str) or not NAME_RE.match(value):
        raise PinsError(f"bad_name:{where}")
    return value


def validate(data: Any) -> None:
    if not isinstance(data, dict) or set(data) != {"schema", "roles"}:
        raise PinsError("top_level_keys")
    if data["schema"] != SCHEMA:
        raise PinsError("schema")
    roles = data["roles"]
    if not isinstance(roles, dict) or set(roles) != set(ROLE_FIELDS):
        raise PinsError("role_set")
    for role, fields in ROLE_FIELDS.items():
        entry = roles[role]
        if not isinstance(entry, dict) or set(entry) != fields:
            raise PinsError(f"role_fields:{role}")
    for role in API_ROLES:
        entry = roles[role]
        provider = _api_name(entry["provider"], f"{role}.provider")
        model = _api_name(entry["model"], f"{role}.model")
        if not any(ch.isdigit() for ch in model) or any(alias in model for alias in MOVING_ALIASES):
            raise PinsError(f"model_not_an_explicit_version:{role}")
        if provider in MOVING_ALIASES:
            raise PinsError(f"provider_not_explicit:{role}")
    for role, expected in FIXED_PROFILES.items():
        if roles[role]["profiles"] != expected:
            raise PinsError(f"profiles:{role}")
    reviewer = roles["security_review"]
    if reviewer["provider"] != "openai-codex" or "gpt" not in reviewer["model"]:
        raise PinsError("security_reviewer_must_be_native_openai")
    if any(v in reviewer["provider"] or v in reviewer["model"] for v in NON_OPENAI_VENDORS):
        raise PinsError("security_reviewer_same_vendor_as_claude_implementer")
    primary = roles["primary"]
    if primary["provider"] != "openai-codex" or "gpt" not in primary["model"]:
        raise PinsError("primary_must_be_gpt_on_openai_codex")
    for role, (cls, profiles) in CLAUDE_ROLES.items():
        if roles[role]["class"] != cls or roles[role]["profiles"] != profiles:
            raise PinsError(f"claude_class_policy:{role}")


def get(data: dict[str, Any], dotted: str) -> str:
    parts = dotted.split(".")
    if len(parts) != 2 or parts[0] not in ROLE_FIELDS or parts[1] not in ROLE_FIELDS[parts[0]] or parts[1] == "profiles":
        raise PinsError(f"unknown_field:{dotted}")
    return str(data["roles"][parts[0]][parts[1]])


def check_docs(data: dict[str, Any], root: Path) -> None:
    """The documents must quote the pinned security reviewer exactly, and nothing else as its pin."""
    reviewer = data["roles"]["security_review"]
    pair = f"{reviewer['provider']}/{reviewer['model']}"
    checks = {
        "hermes/README.md": (re.compile(r"^\| `reviewer-gpt` \|.*$", re.M), f"`{pair}`"),
        "workflows/MODEL_ROUTING_POLICY.md": (re.compile(r"^- provider pinned to .*$", re.M),
                                              f"model pinned to `{reviewer['model']}`"),
        "workflows/KANBAN_CONTRACT.md": (re.compile(r"^`reviewer-gpt` jest przypięty do .*$", re.M), f"`{pair}`"),
    }
    for rel, (line_re, needle) in checks.items():
        try:
            text = (root / rel).read_text(encoding="utf-8")
        except OSError:
            raise PinsError(f"doc_missing:{rel}") from None
        lines = line_re.findall(text)
        if len(lines) != 1 or needle not in lines[0]:
            raise PinsError(f"doc_pin_mismatch:{rel}")
        if "model_pins.json" not in text:
            raise PinsError(f"doc_does_not_name_pins_file:{rel}")


def main(argv: list[str]) -> int:
    args = list(argv)
    try:
        if args[:1] == ["--get"]:
            if len(args) not in (2, 3):
                raise PinsError("usage")
            data = load(Path(args[2]) if len(args) == 3 else DEFAULT_PINS)
            print(get(data, args[1]))
            return 0
        if args[:1] == ["--docs"]:
            if len(args) not in (2, 3):
                raise PinsError("usage")
            data = load(Path(args[2]) if len(args) == 3 else DEFAULT_PINS)
            check_docs(data, Path(args[1]))
            print("MODEL_PINS_DOCS_OK")
            return 0
        if len(args) > 1 or (args and args[0].startswith("-")):
            raise PinsError("usage")
        load(Path(args[0]) if args else DEFAULT_PINS)
        print("MODEL_PINS_OK")
        return 0
    except PinsError as exc:
        print(f"MODEL_PINS_REFUSED: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
