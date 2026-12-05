"""pins_only_diff: only a change limited to model pins (and the lines quoting them) takes the shortened procedure."""
from __future__ import annotations

import hashlib
import importlib.util
import json
import shutil
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("sf_pins_only_diff", ROOT / "hermes" / "ci" / "pins_only_diff.py")
pod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(pod)

FILES = ("hermes/model_pins.json", "hermes/verify_model_pins.py", "hermes/README.md",
         "workflows/MODEL_ROUTING_POLICY.md", "workflows/KANBAN_CONTRACT.md")


def _sums(root: Path) -> None:
    rows = []
    for path in sorted(p for p in root.rglob("*") if p.is_file() and p.name != "SHA256SUMS"):
        rows.append(f"{hashlib.sha256(path.read_bytes()).hexdigest()}  {path.relative_to(root).as_posix()}")
    (root / "SHA256SUMS").write_text("\n".join(rows) + "\n", encoding="utf-8")


def _tree(base: Path, name: str) -> Path:
    root = base / name
    for rel in FILES:
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(ROOT / rel, root / rel)
    (root / "hermes/other.py").write_text("RULE = 1\n", encoding="utf-8")
    _sums(root)
    return root


def _replace(path: Path, old: str, new: str) -> None:
    text = path.read_text(encoding="utf-8")
    assert old in text, (path, old)
    path.write_text(text.replace(old, new), encoding="utf-8")


class PinsOnlyDiffTests(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.base = Path(self.td.name)
        self.old = _tree(self.base, "old")
        self.new = _tree(self.base, "new")
        self.pins = json.loads((ROOT / "hermes/model_pins.json").read_text(encoding="utf-8"))
        self.reviewer = self.pins["roles"]["security_review"]["model"]

    def tearDown(self):
        self.td.cleanup()

    def _write_pins(self, mutate) -> None:
        data = json.loads((self.new / "hermes/model_pins.json").read_text(encoding="utf-8"))
        mutate(data)
        (self.new / "hermes/model_pins.json").write_text(json.dumps(data, indent=1, sort_keys=True) + "\n", encoding="utf-8")

    def _change_reviewer(self, model: str) -> None:
        self._write_pins(lambda d: d["roles"]["security_review"].__setitem__("model", model))
        for rel in ("hermes/README.md", "workflows/MODEL_ROUTING_POLICY.md", "workflows/KANBAN_CONTRACT.md"):
            _replace(self.new / rel, self.reviewer, model)

    def test_unchanged_pins_are_not_a_pins_only_change(self):
        with self.assertRaisesRegex(pod.NotPinsOnly, "pins_unchanged"):
            pod.judge(self.old, self.new)

    def test_reviewer_change_with_quoting_lines_and_sums_is_pins_only(self):
        self._change_reviewer("gpt-6.2-sol")
        _sums(self.new)
        result = pod.judge(self.old, self.new)
        self.assertTrue(result["pins_only"])
        self.assertTrue(result["reviewer_changed"])
        self.assertIn(f"security_review.model: {self.reviewer} -> gpt-6.2-sol", result["changed_fields"])

    def test_grok_change_alone_is_pins_only_without_reviewer_change(self):
        self._write_pins(lambda d: d["roles"]["grok"].__setitem__("model", "grok-4.8"))
        result = pod.judge(self.old, self.new)
        self.assertFalse(result["reviewer_changed"])
        self.assertEqual(result["changed_files"], ["hermes/model_pins.json"])

    def test_other_file_change_is_refused(self):
        self._write_pins(lambda d: d["roles"]["grok"].__setitem__("model", "grok-4.8"))
        (self.new / "hermes/other.py").write_text("RULE = 0\n", encoding="utf-8")
        with self.assertRaisesRegex(pod.NotPinsOnly, "non_pin_file_changed:hermes/other.py"):
            pod.judge(self.old, self.new)

    def test_loosened_validator_in_new_tree_is_refused(self):
        self._write_pins(lambda d: d["roles"]["grok"].__setitem__("model", "grok-4.8"))
        _replace(self.new / "hermes/verify_model_pins.py", 'if reviewer["provider"] != "openai-codex":', "if False:")
        with self.assertRaisesRegex(pod.NotPinsOnly, "non_pin_file_changed:hermes/verify_model_pins.py"):
            pod.judge(self.old, self.new)

    def test_document_change_outside_pin_line_is_refused(self):
        self._change_reviewer("gpt-6.2-sol")
        _replace(self.new / "hermes/README.md", "## Polityka modeli", "## Polityka modeli (zmieniona)")
        with self.assertRaisesRegex(pod.NotPinsOnly, "doc_change_outside_pin_line:hermes/README.md"):
            pod.judge(self.old, self.new)

    def test_new_pins_breaking_a_rule_are_refused_by_the_accepted_validator(self):
        self._write_pins(lambda d: d["roles"]["security_review"].__setitem__("provider", "openrouter"))
        with self.assertRaisesRegex(pod.NotPinsOnly, "new_pins_refused_by_accepted_validator"):
            pod.judge(self.old, self.new)

    def test_added_file_and_sums_for_unchanged_file_are_refused(self):
        self._write_pins(lambda d: d["roles"]["grok"].__setitem__("model", "grok-4.8"))
        (self.new / "hermes/extra.py").write_text("x = 1\n", encoding="utf-8")
        with self.assertRaisesRegex(pod.NotPinsOnly, "file_set_differs"):
            pod.judge(self.old, self.new)
        (self.new / "hermes/extra.py").unlink()
        _replace(self.new / "SHA256SUMS", "  hermes/other.py", "  hermes/other.py ")
        with self.assertRaisesRegex(pod.NotPinsOnly, "sums_change_outside_changed_files"):
            pod.judge(self.old, self.new)


if __name__ == "__main__":
    unittest.main()
