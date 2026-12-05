"""pins_only_diff: only a change limited to model pins (and the lines quoting them) takes the shortened procedure.

Works on candidate ARCHIVES (SOURCE_MANIFEST.json + member bytes), so working-tree artefacts cannot hide a change.
"""
from __future__ import annotations

import hashlib
import importlib.util
import io
import json
import tempfile
import unittest
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("sf_pins_only_diff", ROOT / "hermes" / "ci" / "pins_only_diff.py")
pod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(pod)

FILES = ("hermes/model_pins.json", "hermes/verify_model_pins.py", "hermes/README.md",
         "workflows/MODEL_ROUTING_POLICY.md", "workflows/KANBAN_CONTRACT.md")


def _files() -> dict[str, bytes]:
    files = {rel: (ROOT / rel).read_bytes() for rel in FILES}
    files["hermes/other.py"] = b"RULE = 1\n"
    return files


def _with_sums(files: dict[str, bytes]) -> dict[str, bytes]:
    rows = [f"{hashlib.sha256(d).hexdigest()}  {p}" for p, d in sorted(files.items()) if p != "SHA256SUMS"]
    return {**files, "SHA256SUMS": ("\n".join(rows) + "\n").encode()}


def _zip(path: Path, files: dict[str, bytes], extra_members: dict[str, bytes] | None = None, mode_of=None) -> Path:
    rows = [dict(path=pod.SF + p, size=len(d), mode=(mode_of or {}).get(p, 0o644), sha256=hashlib.sha256(d).hexdigest())
            for p, d in sorted(files.items())]
    manifest = dict(schema=1, files=rows)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("SOURCE_MANIFEST.json", json.dumps(manifest, sort_keys=True))
        for p, d in sorted(files.items()):
            z.writestr(pod.SF + p, d)
        for name, d in (extra_members or {}).items():
            z.writestr(name, d)
    path.write_bytes(buf.getvalue())
    return path


class PinsOnlyDiffTests(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.base = Path(self.td.name)
        self.files = _with_sums(_files())
        self.old = _zip(self.base / "old.zip", self.files)
        with zipfile.ZipFile(self.old) as z:
            self.old_sha = hashlib.sha256(z.read("SOURCE_MANIFEST.json")).hexdigest()
        self.reviewer = json.loads(self.files["hermes/model_pins.json"])["roles"]["security_review"]["model"]

    def tearDown(self):
        self.td.cleanup()

    def judge(self, new):
        return pod.judge(self.old, new, self.old_sha)

    def _new(self, mutate, sums=True, **kw) -> Path:
        files = dict(self.files)
        mutate(files)
        return _zip(self.base / "new.zip", _with_sums(files) if sums else files, **kw)

    @staticmethod
    def _pins(files, role, key, value):
        data = json.loads(files["hermes/model_pins.json"])
        data["roles"][role][key] = value
        files["hermes/model_pins.json"] = (json.dumps(data, indent=1, sort_keys=True) + "\n").encode()

    def _reviewer(self, files, model):
        self._pins(files, "security_review", "model", model)
        for rel in ("hermes/README.md", "workflows/MODEL_ROUTING_POLICY.md", "workflows/KANBAN_CONTRACT.md"):
            files[rel] = files[rel].replace(self.reviewer.encode(), model.encode())

    def test_unchanged_pins_are_not_a_pins_only_change(self):
        with self.assertRaisesRegex(pod.NotPinsOnly, "pins_unchanged"):
            self.judge(self._new(lambda f: None))

    def test_reviewer_change_with_quoting_lines_and_sums_is_pins_only(self):
        result = self.judge(self._new(lambda f: self._reviewer(f, "gpt-6.2-sol")))
        self.assertTrue(result["reviewer_changed"])
        self.assertIn(f"security_review.model: {self.reviewer} -> gpt-6.2-sol", result["changed_fields"])

    def test_grok_change_alone_is_pins_only_without_reviewer_change(self):
        result = self.judge(self._new(lambda f: self._pins(f, "grok", "model", "grok-4.8")))
        self.assertFalse(result["reviewer_changed"])
        self.assertEqual(result["changed_files"], ["SHA256SUMS", "hermes/model_pins.json"])

    def test_other_file_or_loosened_validator_is_refused(self):
        def other(f):
            self._pins(f, "grok", "model", "grok-4.8"); f["hermes/other.py"] = b"RULE = 0\n"
        with self.assertRaisesRegex(pod.NotPinsOnly, "non_pin_file_changed:.*hermes/other.py"):
            self.judge(self._new(other))
        def loosen(f):
            self._pins(f, "grok", "model", "grok-4.8")
            f["hermes/verify_model_pins.py"] = f["hermes/verify_model_pins.py"].replace(b'!= "openai-codex"', b'== "never"')
        with self.assertRaisesRegex(pod.NotPinsOnly, "non_pin_file_changed:.*verify_model_pins.py"):
            self.judge(self._new(loosen))

    def test_document_change_beyond_the_model_name_is_refused(self):
        def doc(f):
            self._reviewer(f, "gpt-6.2-sol")
            f["hermes/README.md"] = f["hermes/README.md"].replace(b"jedyny security reviewer", b"security reviewer")
        with self.assertRaisesRegex(pod.NotPinsOnly, "doc_change_beyond_model_name:hermes/README.md"):
            self.judge(self._new(doc))

    def test_new_pins_breaking_a_rule_are_refused_by_the_accepted_validator(self):
        with self.assertRaisesRegex(pod.NotPinsOnly, "new_pins_refused_by_accepted_validator"):
            self.judge(self._new(lambda f: self._pins(f, "security_review", "provider", "openrouter")))

    def test_hidden_members_added_files_modes_and_bad_bytes_are_refused(self):
        bump = lambda f: self._pins(f, "grok", "model", "grok-4.8")
        with self.assertRaisesRegex(pod.NotPinsOnly, "unlisted_members"):
            self.judge(self._new(bump, extra_members={pod.SF + "hermes/__pycache__/guard.cpython-311.pyc": b"x"}))
        with self.assertRaisesRegex(pod.NotPinsOnly, "file_set_differs"):
            self.judge(self._new(lambda f: (bump(f), f.__setitem__("hermes/extra.py", b"x = 1\n"))))
        with self.assertRaisesRegex(pod.NotPinsOnly, "mode_changed"):
            self.judge(self._new(bump, mode_of={"hermes/model_pins.json": 0o755}))
        bad = self._new(bump)
        raw = bad.read_bytes().replace(b"grok-4.8", b"grok-4.9")
        bad.write_bytes(raw)
        with self.assertRaises((pod.NotPinsOnly, zipfile.BadZipFile)):
            self.judge(bad)

    def test_old_archive_must_be_the_accepted_predecessor(self):
        new = self._new(lambda f: self._pins(f, "grok", "model", "grok-4.8"))
        with self.assertRaisesRegex(pod.NotPinsOnly, "old_archive_is_not_the_accepted_predecessor"):
            pod.judge(self.old, new, "0" * 64)

    def test_sums_change_for_an_unchanged_file_is_refused(self):
        def sums(f):
            self._pins(f, "grok", "model", "grok-4.8")
            f["SHA256SUMS"] = _with_sums(dict(f))["SHA256SUMS"].replace(b"  hermes/other.py", b"  hermes/other.py ")
        with self.assertRaisesRegex(pod.NotPinsOnly, "sums_change_outside_changed_files"):
            self.judge(self._new(sums, sums=False))

    def test_pin_change_without_sums_update_is_refused(self):
        with self.assertRaisesRegex(pod.NotPinsOnly, "sums_not_updated"):
            self.judge(self._new(lambda f: self._pins(f, "grok", "model", "grok-4.8"), sums=False))

    def test_sums_line_must_carry_the_new_file_hash(self):
        def stale(f):
            old_sums = f["SHA256SUMS"]
            self._pins(f, "grok", "model", "grok-4.8")
            new_sums = _with_sums(dict(f))["SHA256SUMS"]
            line = next(l for l in new_sums.decode().splitlines() if l.endswith("  hermes/model_pins.json"))
            f["SHA256SUMS"] = new_sums.replace(line.encode(), ("0" * 64 + "  hermes/model_pins.json").encode())
            assert f["SHA256SUMS"] != old_sums
        with self.assertRaisesRegex(pod.NotPinsOnly, "sums_hash_mismatch:hermes/model_pins.json"):
            self.judge(self._new(stale, sums=False))


if __name__ == "__main__":
    unittest.main()
