"""Model pins: one reviewed source of truth for model versions; routing rules stay in reviewed code."""
from __future__ import annotations

import copy
import importlib.util
import json
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PINS = ROOT / "hermes" / "model_pins.json"
VERIFY = ROOT / "hermes" / "verify_model_pins.py"
BOOTSTRAP = ROOT / "hermes" / "bootstrap_profiles.sh"
GUARD = ROOT / "hermes" / "plugins" / "factory-execution-guards" / "guard.py"


def _load_module():
    spec = importlib.util.spec_from_file_location("sf_verify_model_pins", VERIFY)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


vmp = _load_module()


def _pins() -> dict:
    return json.loads(PINS.read_text(encoding="utf-8"))


class ModelPinsFileTests(unittest.TestCase):
    def test_repository_pins_are_valid_and_readable_per_field(self):
        data = vmp.load(PINS)
        self.assertEqual(vmp.get(data, "security_review.provider"), "openai-codex")
        for dotted in ("security_review.model", "primary.provider", "primary.model", "grok.provider", "grok.model",
                       "gemini.provider", "gemini.model", "claude_normal.class", "claude_deep.class"):
            with self.subTest(field=dotted):
                self.assertTrue(vmp.get(data, dotted))

    def test_profile_lists_and_unknown_fields_are_not_readable_through_get(self):
        data = vmp.load(PINS)
        for dotted in ("grok.profiles", "security_review", "nope.model", "primary.extra"):
            with self.subTest(field=dotted), self.assertRaises(vmp.PinsError):
                vmp.get(data, dotted)

    def test_invariants_refuse_broken_pins(self):
        cases = {
            "reviewer_not_native_openai": lambda d: d["roles"]["security_review"].__setitem__("provider", "openrouter"),
            "reviewer_moving_alias": lambda d: d["roles"]["security_review"].__setitem__("model", "gpt-latest"),
            "reviewer_without_version": lambda d: d["roles"]["security_review"].__setitem__("model", "gpt-sol"),
            "reviewer_claude_vendor": lambda d: d["roles"]["security_review"].__setitem__("model", "claude-5-opus"),
            "reviewer_not_gpt_family": lambda d: d["roles"]["security_review"].__setitem__("model", "o9-2026"),
            "reviewer_other_profile": lambda d: d["roles"]["security_review"].__setitem__("profiles", ["reviewer-claude"]),
            "primary_not_gpt": lambda d: d["roles"]["primary"].__setitem__("model", "grok-4.7"),
            "primary_not_codex": lambda d: d["roles"]["primary"].__setitem__("provider", "openrouter"),
            "claude_classes_swapped": lambda d: d["roles"]["claude_normal"].__setitem__("class", "opus"),
            "claude_profiles_changed": lambda d: d["roles"]["claude_deep"].__setitem__("profiles", ["coder-claude"]),
            "grok_profiles_changed": lambda d: d["roles"]["grok"].__setitem__("profiles", ["critic"]),
            "extra_role": lambda d: d["roles"].__setitem__("fast", {"provider": "openai-codex", "model": "gpt-6"}),
            "missing_role": lambda d: d["roles"].pop("gemini"),
            "extra_field": lambda d: d["roles"]["grok"].__setitem__("fallback", "grok-4.6"),
            "bad_name": lambda d: d["roles"]["grok"].__setitem__("model", "grok 4.7"),
            "schema": lambda d: d.__setitem__("schema", "sf-model-pins/v2"),
        }
        for name, mutate in cases.items():
            with self.subTest(case=name):
                data = copy.deepcopy(_pins())
                mutate(data)
                with self.assertRaises(vmp.PinsError):
                    vmp.validate(data)

    def test_strict_json_refuses_duplicate_keys_and_non_finite_numbers(self):
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "pins.json"
            for raw in ('{"schema": "sf-model-pins/v1", "schema": "sf-model-pins/v1", "roles": {}}',
                        '{"schema": NaN, "roles": {}}', "not json"):
                with self.subTest(raw=raw[:30]):
                    path.write_text(raw, encoding="utf-8")
                    with self.assertRaises(vmp.PinsError):
                        vmp.load(path)

    def test_cli_exit_codes(self):
        ok = subprocess.run(["python3", "-I", "-B", str(VERIFY), str(PINS)], capture_output=True, text=True, timeout=30)
        self.assertEqual((ok.returncode, ok.stdout.strip()), (0, "MODEL_PINS_OK"))
        with tempfile.TemporaryDirectory() as td:
            bad = Path(td) / "pins.json"
            data = _pins()
            data["roles"]["security_review"]["provider"] = "xai-oauth"
            bad.write_text(json.dumps(data), encoding="utf-8")
            run = subprocess.run(["python3", "-I", "-B", str(VERIFY), "--get", "security_review.model", str(bad)],
                                 capture_output=True, text=True, timeout=30)
            self.assertEqual(run.returncode, 1)
            self.assertEqual(run.stdout, "")
            self.assertIn("security_reviewer_must_be_native_openai", run.stderr)


class ModelPinsDocumentsTests(unittest.TestCase):
    def test_documents_quote_the_pinned_reviewer(self):
        vmp.check_docs(vmp.load(PINS), ROOT)

    def test_stale_document_pin_is_refused(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            for rel in ("hermes/README.md", "workflows/MODEL_ROUTING_POLICY.md", "workflows/KANBAN_CONTRACT.md"):
                (root / rel).parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(ROOT / rel, root / rel)
            data = _pins()
            data["roles"]["security_review"]["model"] = "gpt-9.9-sol"
            with self.assertRaises(vmp.PinsError):
                vmp.check_docs(data, root)


class BootstrapUsesPinsTests(unittest.TestCase):
    def test_bootstrap_reads_every_model_from_pins_and_allows_no_override(self):
        text = BOOTSTRAP.read_text(encoding="utf-8")
        for line in ('SECURITY_REVIEW_PROVIDER="$(pin security_review.provider)"',
                     'SECURITY_REVIEW_MODEL="$(pin security_review.model)"',
                     'PINNED_PRIMARY_MODEL="$(pin primary.model)"', 'GROK_MODEL="$(pin grok.model)"',
                     'GEMINI_MODEL="$(pin gemini.model)"'):
            self.assertIn(line, text)
        self.assertIsNone(re.search(r'(SECURITY_REVIEW|GROK|GEMINI|PINNED_PRIMARY)_(PROVIDER|MODEL)="\$\{', text))
        self.assertIsNone(re.search(r"\b(gpt|grok|gemini)-[0-9]", text), "no literal model version in bootstrap")

    def test_pin_reader_fails_closed_without_calling_hermes(self):
        text = BOOTSTRAP.read_text(encoding="utf-8")
        function = re.search(r"(?m)^pin\(\) \{.*\}$", text)
        self.assertIsNotNone(function)
        with tempfile.TemporaryDirectory() as td:
            bad = Path(td) / "pins.json"
            bad.write_text('{"schema": "broken"}', encoding="utf-8")
            marker = Path(td) / "hermes-invoked"
            command = f'''set -eu
PINS_VERIFY={VERIFY}
MODEL_PINS={bad}
hermes() {{ touch {marker}; }}
{function.group(0)}
VALUE="$(pin security_review.model)"
echo "reached:$VALUE"
'''
            run = subprocess.run(["bash", "-c", command], capture_output=True, text=True, timeout=30)
            self.assertNotEqual(run.returncode, 0)
            self.assertNotIn("reached:", run.stdout)
            self.assertIn("model pins refused", run.stderr)
            self.assertFalse(marker.exists())

    def test_claude_classes_match_the_execution_guard(self):
        guard = GUARD.read_text(encoding="utf-8")
        self.assertIn('return "opus" if profile in CLAUDE_DEEP_PROFILES else "sonnet"', guard)
        deep = re.search(r"CLAUDE_DEEP_PROFILES\s*=\s*(\{[^}]*\}|frozenset\([^)]*\)|\([^)]*\))", guard)
        self.assertIsNotNone(deep)
        data = _pins()
        for profile in data["roles"]["claude_deep"]["profiles"]:
            self.assertIn(f'"{profile}"', deep.group(1))
        for profile in data["roles"]["claude_normal"]["profiles"]:
            self.assertNotIn(f'"{profile}"', deep.group(1))


if __name__ == "__main__":
    unittest.main()
