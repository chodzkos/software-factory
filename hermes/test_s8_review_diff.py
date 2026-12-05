"""s8: seal-bound `factory_repo_diff` for reviewer-gpt and the anchored workspace git directory.

Real native Kanban SQL, real handoff seal and receipt, real plugin loader and registry (no model, no network). The
workspace is a REAL linked git worktree `<repo>/.worktrees/<task_id>` of a parent repository with a base commit.
"""
from __future__ import annotations

import contextlib
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from hermes.tests_support.native_review_fixture import NativeReviewWorker
from hermes.tests_support.protected_profile_fixture import NativeProtectedProfile

TASK = "t_diff"
GIT_ENV = {"PATH": os.defpath, "HOME": "/nonexistent", "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull,
           "GIT_TERMINAL_PROMPT": "0"}


def _git(cwd: Path, *args: str) -> str:
    return subprocess.run(["/usr/bin/git", "-c", "core.hooksPath=/dev/null", "-c", "user.name=Test",
                           "-c", "user.email=test@example.invalid", "-C", str(cwd), *args],
                          env=GIT_ENV, check=True, capture_output=True, text=True).stdout.strip()


def _base_repo(root: Path) -> tuple[Path, Path, str]:
    repo = root / "repo"
    (repo / "docs").mkdir(parents=True)
    (repo / "tracked.txt").write_text("approved\n", encoding="utf-8")
    (repo / "src.py").write_text("VALUE = 1\nNAME = 'x'\n", encoding="utf-8")
    (repo / "docs" / "old.md").write_text("old doc\n", encoding="utf-8")
    (repo / "run.sh").write_text("echo hi\n", encoding="utf-8")
    _git(repo.parent, "init", "-q", str(repo))
    _git(repo, "add", ".")
    _git(repo, "commit", "-qm", "base")
    base = _git(repo, "rev-parse", "HEAD")
    workspace = repo / ".worktrees" / TASK
    _git(repo, "worktree", "add", "-q", str(workspace), "-b", "task/diff")
    return repo, workspace, base


def _change(workspace: Path) -> None:
    (workspace / "src.py").write_text("VALUE = 2\nNAME = 'x'\n", encoding="utf-8")
    (workspace / "docs" / "old.md").unlink()
    (workspace / "added.py").write_text("print('new')\n", encoding="utf-8")
    (workspace / "blob.bin").write_bytes(b"\x00\x01binary")
    (workspace / ".env").write_text("TOKEN=not-a-real-secret\n", encoding="utf-8")
    os.chmod(workspace / "run.sh", 0o755)


class ReviewDiffTests(unittest.TestCase):
    @contextlib.contextmanager
    def _reviewer(self, root: Path, *, body_base: str | None = None, mutate=None):
        repo, workspace, base = _base_repo(root)
        _change(workspace)
        if mutate:
            mutate(workspace)
        with NativeReviewWorker(root, task_id=TASK, run_id=1, workspace=workspace) as worker:
            if body_base is not None:
                with worker.kb.connect_closing(board=worker.board) as conn:
                    conn.execute("UPDATE tasks SET body=? WHERE id=?",
                                 (f"WORKSPACE: worktree:{repo}\nBASE_COMMIT: {body_base}\n", TASK))
                    conn.commit()
            worker.attest()
            seal = worker.publish()
            worker.start_reviewer(seal)
            identity = (seal["implementer_pid"], str(int(seal["implementer_proc_start"]) + 1))
            with NativeProtectedProfile(root, "reviewer-gpt", database=worker) as reviewer:
                with patch.object(reviewer.handoff, "_process_identity", return_value=identity):
                    yield reviewer, worker, base, seal

    @staticmethod
    def _diff(reviewer, args=None):
        return json.loads(reviewer.agent._invoke_tool("factory_repo_diff", args or {}, TASK))

    def test_reviewer_sees_sealed_change_list_and_diff(self):
        with tempfile.TemporaryDirectory() as td, self._reviewer(Path(td)) as (reviewer, _worker, base, seal):
            result = self._diff(reviewer)
            self.assertTrue(result.get("ok"), result)
            self.assertEqual(result["base_commit"], base)
            self.assertEqual(result["seal_id"], seal["seal_id"])
            self.assertFalse(result["base_commit_declared"])
            status = {c["path"]: c["status"] for c in result["changed_paths"]}
            self.assertEqual(status, {"src.py": "modified", "docs/old.md": "deleted", "added.py": "added",
                                      "blob.bin": "added", ".env": "added", "run.sh": "modified"})
            diff = result["diff"]
            self.assertIn("-VALUE = 1\n+VALUE = 2\n", diff)
            self.assertIn("-old doc\n", diff)
            self.assertIn("+print('new')\n", diff)
            self.assertIn("mode 100644 -> 100755", diff)
            self.assertIn("OPAQUE: binary", diff)
            self.assertIn("WITHHELD", diff)
            self.assertNotIn("not-a-real-secret", diff)
            self.assertEqual(result["withheld_paths"], [".env"])
            self.assertEqual(result["opaque_paths"], ["blob.bin"])
            self.assertFalse(result["truncated"])
            again = self._diff(reviewer)
            self.assertEqual(again["diff_sha256"], result["diff_sha256"])

    def test_single_path_and_unknown_path(self):
        with tempfile.TemporaryDirectory() as td, self._reviewer(Path(td)) as (reviewer, *_):
            one = self._diff(reviewer, {"path": "src.py"})
            self.assertIn("+VALUE = 2", one["diff"])
            self.assertNotIn("added.py", one["diff"])
            self.assertIn("error", self._diff(reviewer, {"path": "tracked.txt"}))
            self.assertIn("error", self._diff(reviewer, {"path": "../outside"}))
            self.assertIn("error", self._diff(reviewer, {"bogus": 1}))

    def test_declared_base_must_match_the_seal(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            with self._reviewer(root, body_base="PLACEHOLDER") as (reviewer, *_):
                self.assertIn("error", self._diff(reviewer))
        with tempfile.TemporaryDirectory() as td:
            with self._reviewer(Path(td), body_base="1234567890abcdef1234567890abcdef12345678") as (reviewer, *_):
                result = self._diff(reviewer)
                self.assertIn("BASE_COMMIT differs", result.get("error", ""))
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            repo, workspace, base = _base_repo(root)
            _change(workspace)
            with NativeReviewWorker(root, task_id=TASK, run_id=1, workspace=workspace) as worker:
                with worker.kb.connect_closing(board=worker.board) as conn:
                    conn.execute("UPDATE tasks SET body=? WHERE id=?", (f"WORKSPACE: worktree:{repo}\nBASE_COMMIT: {base}\n", TASK))
                    conn.commit()
                worker.attest()
                seal = worker.publish()
                worker.start_reviewer(seal)
                identity = (seal["implementer_pid"], str(int(seal["implementer_proc_start"]) + 1))
                with NativeProtectedProfile(root, "reviewer-gpt", database=worker) as reviewer:
                    with patch.object(reviewer.handoff, "_process_identity", return_value=identity):
                        result = self._diff(reviewer)
                        self.assertTrue(result.get("ok"), result)
                        self.assertTrue(result["base_commit_declared"])

    def test_change_after_seal_is_refused(self):
        with tempfile.TemporaryDirectory() as td, self._reviewer(Path(td)) as (reviewer, worker, *_):
            (worker.workspace / "src.py").write_text("VALUE = 3\n", encoding="utf-8")
            self.assertIn("error", self._diff(reviewer))

    def test_retargeted_git_pointer_breaks_the_content_state(self):
        with tempfile.TemporaryDirectory() as td, self._reviewer(Path(td)) as (reviewer, worker, *_):
            evil = Path(td) / "evil"
            _git(Path(td), "init", "-q", str(evil))
            (worker.workspace / ".git").write_text(f"gitdir: {evil}/.git\n", encoding="utf-8")
            self.assertIsNone(reviewer.handoff.workspace_content_state(str(worker.workspace)))
            self.assertIn("error", self._diff(reviewer))

    def test_code_cannot_hide_behind_a_secret_word_name_or_encoding(self):
        def mutate(ws):
            (ws / "password_reset.py").write_text("def reset():\n    return 'hidden?'\n", encoding="utf-8")
            (ws / "latin.py").write_bytes(b"# -*- coding: latin-1 -*-\nNAME = '\xe9'\n")
        with tempfile.TemporaryDirectory() as td, self._reviewer(Path(td), mutate=mutate) as (reviewer, *_):
            result = self._diff(reviewer)
            self.assertIn("+    return 'hidden?'", result["diff"])
            self.assertNotIn("password_reset.py", result["withheld_paths"])
            self.assertIn("latin.py", result["opaque_paths"])
            self.assertIn("REQUEST CHANGES", result["decision_rule"])

    def test_paths_outside_the_seal_symlinks_and_unsafe_names(self):
        def mutate(ws):
            (ws / "x").mkdir()
            (ws / "x" / ".git").write_text("garbage not sealed\n", encoding="utf-8")
            os.symlink("tracked.txt", ws / "link")
        with tempfile.TemporaryDirectory() as td, self._reviewer(Path(td), mutate=mutate) as (reviewer, *_):
            result = self._diff(reviewer)
            paths = {c["path"] for c in result["changed_paths"]}
            self.assertNotIn("x/.git", paths)
            self.assertIn("link", paths)
            self.assertIn('symlink target: "-" -> "tracked.txt"', result["diff"])
        with tempfile.TemporaryDirectory() as td, self._reviewer(
                Path(td), mutate=lambda ws: (ws / "evil\n# WITHHELD").write_text("x\n")) as (reviewer, *_):
            self.assertIn("control/format/bidi", self._diff(reviewer).get("error", ""))

    def test_staged_changes_are_refused(self):
        with tempfile.TemporaryDirectory() as td, self._reviewer(
                Path(td), mutate=lambda ws: _git(ws, "add", "src.py")) as (reviewer, *_):
            self.assertIn("staged", self._diff(reviewer).get("error", ""))

    def test_symlink_file_swaps_deleted_dirs_and_line_breaks(self):
        def mutate(ws):
            os.unlink(ws / "tracked.txt")
            (ws / "tracked.txt").symlink_to("src.py")           # file -> symlink: removed content still shown
            os.unlink(ws / "run.sh")
            shutil.rmtree(ws / "docs")                           # deleted tracked directory
            (ws / "form.txt").write_text("a\x0cb\rc\n", encoding="utf-8")
        with tempfile.TemporaryDirectory() as td, self._reviewer(Path(td), mutate=mutate) as (reviewer, *_):
            result = self._diff(reviewer)
            self.assertTrue(result.get("ok"), result)
            status = {c["path"]: c["status"] for c in result["changed_paths"]}
            self.assertEqual(status["docs/old.md"], "deleted")
            self.assertIn('symlink target: "-" -> "src.py"', result["diff"])
            self.assertIn("-approved\n", result["diff"])
            self.assertIn("+a\x0cb\rc\n", result["diff"])
            self.assertNotIn("No newline", result["diff"].split("form.txt", 1)[1])

    def test_symlink_replaced_by_code_shows_the_code(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            repo = root / "repo"
            repo.mkdir()
            (repo / "tracked.txt").write_text("approved\n", encoding="utf-8")
            (repo / "link").symlink_to("tracked.txt")
            _git(root, "init", "-q", str(repo))
            _git(repo, "add", ".")
            _git(repo, "commit", "-qm", "base")
            ws = repo / ".worktrees" / TASK
            _git(repo, "worktree", "add", "-q", str(ws), "-b", "task/diff")
            os.unlink(ws / "link")
            (ws / "link").write_text("print('evil')\n", encoding="utf-8")
            with NativeReviewWorker(root, task_id=TASK, run_id=1, workspace=ws) as worker:
                worker.attest()
                seal = worker.publish()
                worker.start_reviewer(seal)
                identity = (seal["implementer_pid"], str(int(seal["implementer_proc_start"]) + 1))
                with NativeProtectedProfile(root, "reviewer-gpt", database=worker) as reviewer:
                    with patch.object(reviewer.handoff, "_process_identity", return_value=identity):
                        result = self._diff(reviewer)
                        self.assertIn("+print('evil')", result["diff"])

    def test_dot_named_files_follow_the_readonly_policy(self):
        def mutate(ws):
            (ws / ".s3cfg").write_text("secret\n", encoding="utf-8")
            (ws / "src").mkdir()
            (ws / "src" / ".vault-token").write_text("secret\n", encoding="utf-8")
            (ws / ".gitignore").write_text("*.log\n", encoding="utf-8")
            (ws / ".github").mkdir()
            (ws / ".github" / "ci.yml").write_text("on: push\n", encoding="utf-8")
            (ws / "state.sqlite").write_bytes(b"x")
        with tempfile.TemporaryDirectory() as td, self._reviewer(Path(td), mutate=mutate) as (reviewer, *_):
            result = self._diff(reviewer)
            for hidden in (".s3cfg", "src/.vault-token", "state.sqlite", ".env"):
                self.assertIn(hidden, result["withheld_paths"])
            for shown in (".gitignore", ".github/ci.yml"):
                self.assertNotIn(shown, result["withheld_paths"])
            self.assertIn("+*.log", result["diff"])
            self.assertNotIn("secret\n", result["diff"])

    def test_withholding_is_at_least_as_strict_as_the_readonly_plugin(self):
        import importlib.util
        import sys
        import types
        base = Path(__file__).resolve().parent / "plugins"
        pkg = types.ModuleType("sf_ro_parity"); pkg.__path__ = [str(base / "factory-repository-readonly")]
        sys.modules["sf_ro_parity"] = pkg
        spec = importlib.util.spec_from_file_location("sf_ro_parity.repository_tools",
                                                      base / "factory-repository-readonly" / "repository_tools.py")
        ro = importlib.util.module_from_spec(spec); sys.modules[spec.name] = ro; spec.loader.exec_module(ro)
        pkg2 = types.ModuleType("sf_guard_parity"); pkg2.__path__ = [str(base / "factory-execution-guards")]
        sys.modules["sf_guard_parity"] = pkg2
        gspec = importlib.util.spec_from_file_location("sf_guard_parity.review_diff",
                                                       base / "factory-execution-guards" / "review_diff.py")
        rd = importlib.util.module_from_spec(gspec); sys.modules[gspec.name] = rd; gspec.loader.exec_module(rd)
        names = ["secret.txt", "production_credentials.json", "private_key.txt", "access_token.txt",
                 "config/secret_key.py", ".github/.env", ".github/workflows/.env.production", ".github/.vault-token",
                 ".env", "src/.env", "id_rsa", "x.pem", ".gitignore", ".github/workflows/ci.yml", "password_reset.py",
                 "state.sqlite", "dump.dump", "service-account.json", "a/.netrc", "notes.md"]
        for rel in names:
            with self.subTest(path=rel):
                if ro._secret_like(Path(rel)) and Path(rel).name.lower() not in rd._PUBLIC_DOTFILES:
                    self.assertTrue(rd._withheld(rel), rel)
        for rel in ("secret.txt", "production_credentials.json", "private_key.txt", "access_token.txt",
                    "config/secret_key.py", ".github/.env", ".github/workflows/.env.production", ".github/.vault-token"):
            self.assertTrue(rd._withheld(rel), rel)
        for rel in (".gitignore", ".github/workflows/ci.yml", "password_reset.py", "notes.md"):
            self.assertFalse(rd._withheld(rel), rel)

    def test_secret_word_and_github_dotfiles_never_reach_the_diff(self):
        paths = ("secret.txt", "production_credentials.json", "private_key.txt", "access_token.txt",
                 "config/secret_key.py", ".github/.env", ".github/workflows/.env.production", ".github/.vault-token")
        def mutate(ws):
            for rel in paths:
                (ws / rel).parent.mkdir(parents=True, exist_ok=True)
                (ws / rel).write_text("TOPSECRET-VALUE\n", encoding="utf-8")
        with tempfile.TemporaryDirectory() as td, self._reviewer(Path(td), mutate=mutate) as (reviewer, *_):
            result = self._diff(reviewer)
            self.assertNotIn("TOPSECRET-VALUE", json.dumps(result))
            for rel in paths:
                self.assertIn(rel, result["withheld_paths"])

    def test_coder_has_no_bash(self):
        with tempfile.TemporaryDirectory() as td, self._reviewer(Path(td)) as (reviewer, *_):
            self.assertNotIn("Bash", reviewer.module._guard.CODER_CLAUDE_TOOLS)
            self.assertNotIn("Write", reviewer.module._guard.CODER_CLAUDE_TOOLS)

    def test_tool_is_reviewer_only(self):
        with tempfile.TemporaryDirectory() as td, self._reviewer(Path(td)) as (reviewer, *_):
            names = {t["function"]["name"] for t in reviewer.agent.tools}
            self.assertIn("factory_repo_diff", names)
            with patch.dict(os.environ, {"HERMES_PROFILE": "coder-claude"}):
                self.assertFalse(reviewer.module._approve_available())
            with patch.dict(os.environ, {"HERMES_PROFILE": "release-manager"}):
                self.assertFalse(reviewer.module._approve_available())


if __name__ == "__main__":
    unittest.main()
