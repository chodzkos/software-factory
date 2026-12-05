"""Read-only, seal-bound view of the change under review for reviewer-gpt (`factory_repo_diff`).

The reviewer's repository tools show current file contents only. This module adds the comparison it needs to approve
responsibly: the paths changed between the task's base commit and the SEALED worktree state, and a bounded unified diff.

Trust rules (fail closed):
- the caller must be the active reviewer-gpt run of the task, bound to a valid implementer handoff seal — the same
  identity and seal checks as factory_review_approve (`handoff._reviewer_approval_context`);
- the base is the sealed `git_head`; it must equal the execution evidence `git_head_before` and, when the card declares
  one, the single `BASE_COMMIT:` line of the task body. The diff therefore covers what this implementer run changed
  on top of that commit (commits made earlier on the task branch are not part of it);
- the set of worktree paths is exactly the one the seal hashes (`git ls-files -c -o` through the anchored git dir),
  and the index must hold no staged change; base objects are read ONLY from the declared parent repository
  (`<REPOSITORY>/.git`, outside the implementer's edit scope) with `cat-file`/`ls-tree` (no filters, hooks, attributes,
  replace objects); worktree bytes are read in Python without following symlinks, with identity checks around reads;
  only bytes of CHANGED small files are retained, within a fixed budget;
- the workspace content state is recomputed after reading and must still equal the seal;
- nothing the implementer controls can hide a change silently: changed paths whose content is not shown are listed in
  `withheld_paths` (at least the readonly plugin's `_secret_like` policy — dot-named files, secret names and suffixes,
  the words credential/secret/private_key/access_token in a file name — plus secret and dot-named directories other
  than `.github`; the only exception is the short list of public repository dotfiles such as `.gitignore`) or `opaque_paths` (binary, non-UTF-8, over 1 MiB or over the retained
  budget, submodules, symlinks pointing outside the worktree, files cut by the output budget of a single-path call), and
  the reviewer instructions treat any such added or modified path as a reason to request changes unless the task
  criteria explicitly allow it. Changed path names or symlink targets with control, format, bidirectional, private-use
  or unassigned characters are refused (they could forge diff lines).
"""
from __future__ import annotations

import difflib
import hashlib
import json
import os
import re
import stat
import subprocess
import unicodedata
from pathlib import Path
from typing import Any, Callable, Mapping

from . import handoff as _handoff

MAX_FILES = 5000
MAX_TEXT_BYTES = 1024 * 1024              # larger files are opaque (hashed, never retained)
MAX_TOTAL_HASH_BYTES = 2 * 1024 ** 3      # streaming hash budget for the whole worktree
MAX_RETAINED_BYTES = 32 * 1024 * 1024     # bytes kept for rendering (both sides together)
MAX_OUTPUT_CHARS = 60_000
MAX_SINGLE_PATH_CHARS = 200_000
_HEX40 = re.compile(r"^[0-9a-f]{40}$")
_BASE_LINE = re.compile(r"^BASE_COMMIT:\s*(\S*)\s*$")
_SECRET_NAMES = frozenset({
    ".netrc", ".npmrc", ".pypirc", ".git-credentials", ".htpasswd", ".pgpass", "id_rsa", "id_dsa", "id_ecdsa",
    "id_ed25519", "auth.json", "credentials", "credentials.json", "secrets.json", "secrets.yaml", "secrets.yml",
    "service-account.json", "service_account.json",
})
_SECRET_SUFFIXES = (".pem", ".key", ".p12", ".pfx", ".jks", ".keystore", ".tfvars", ".dump", ".kdbx",
                    ".db", ".sqlite", ".sqlite3")
_SECRET_DIRS = frozenset({".ssh", ".aws", ".kube", ".docker", ".gnupg", ".config", ".factory-local", ".hermes"})
_PUBLIC_DOTFILES = frozenset({".gitignore", ".gitattributes", ".gitmodules", ".editorconfig", ".dockerignore",
                              ".pre-commit-config.yaml", ".gitlab-ci.yml"})
_PUBLIC_DOTDIRS = frozenset({".github"})
_SECRET_WORDS = ("credential", "secret", "private_key", "access_token")  # as factory-repository-readonly _secret_like
_UNSAFE_CATEGORIES = frozenset({"Cc", "Cf", "Cs", "Co", "Cn", "Zl", "Zp"})


class ReviewDiffError(RuntimeError):
    pass


def _withheld(rel: str) -> bool:
    """At least as strict as the readonly plugin's `_secret_like` (dot-named file, secret name/suffix, secret word in the
    name), plus secret directories and dot-named directories other than `.github`. The only deliberate exception is the
    short `_PUBLIC_DOTFILES` list of repository configuration files, which the reviewer must be able to see. The `.github`
    exception applies to the DIRECTORY only: a dot-named file inside it (e.g. `.github/.env`) is still withheld."""
    parts = rel.split("/")
    name, dirs = parts[-1].lower(), [part.lower() for part in parts[:-1]]
    return (
        (name.startswith(".") and name not in _PUBLIC_DOTFILES)
        or name in _SECRET_NAMES
        or name.endswith(_SECRET_SUFFIXES)
        or any(word in name for word in _SECRET_WORDS)
        or any(d in _SECRET_DIRS for d in dirs)
        or any(d.startswith(".") and d not in _PUBLIC_DOTDIRS for d in dirs)
    )


def _safe_name(value: str) -> str:
    if any(unicodedata.category(ch) in _UNSAFE_CATEGORIES for ch in value):
        raise ReviewDiffError("path or link target with control/format/bidi/unassigned characters: " + json.dumps(value)[:200])
    return value


def _lines(text: str) -> list[str]:
    """Split on newline ONLY (str.splitlines also splits on CR, FF, U+2028 ... and would invent line breaks)."""
    parts = text.split("\n")
    out = [part + "\n" for part in parts[:-1]]
    if parts[-1]:
        out.append(parts[-1])
    return out


def _git_objects(git_dir: str, args: list[str], *, stdin: bytes | None = None) -> bytes:
    git = _handoff._trusted_git_binary()
    if git is None:
        raise ReviewDiffError("trusted git unavailable")
    try:
        return subprocess.run(
            [git, "-c", "core.fsmonitor=false", "-c", "core.hooksPath=/dev/null", "-c", "diff.external=",
             "-c", "core.attributesfile=/dev/null", f"--git-dir={git_dir}", *args],
            input=stdin, check=True, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=60, cwd=git_dir,
            env={"PATH": os.defpath, "HOME": "/nonexistent", "LANG": "C", "LC_ALL": "C",
                 "XDG_CONFIG_HOME": "/nonexistent", "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull,
                 "GIT_TERMINAL_PROMPT": "0", "GIT_OPTIONAL_LOCKS": "0", "GIT_NO_REPLACE_OBJECTS": "1",
                 "GIT_NO_LAZY_FETCH": "1"},
            close_fds=True,
        ).stdout
    except (OSError, subprocess.SubprocessError) as exc:
        raise ReviewDiffError(f"git {args[0]} failed") from exc


def _parent_git_dir(repository: str) -> str:
    path = Path(repository) / ".git"
    try:
        info = path.lstat()
    except OSError as exc:
        raise ReviewDiffError("parent repository .git missing") from exc
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.geteuid():
        raise ReviewDiffError("parent repository .git must be an own real directory")
    return str(path)


def _declared_base(task: Any) -> str | None:
    body = getattr(task, "body", None)
    if not isinstance(body, str):
        raise ReviewDiffError("task body missing")
    values = [m.group(1) for m in (_BASE_LINE.match(line.strip()) for line in body.splitlines()) if m]
    if len(values) > 1:
        raise ReviewDiffError("duplicate BASE_COMMIT")
    if values and not _HEX40.match(values[0]):
        raise ReviewDiffError("BASE_COMMIT invalid")
    return values[0] if values else None


def _base_listing(git_dir: str, base: str) -> dict[str, tuple[str, str]]:
    if _git_objects(git_dir, ["cat-file", "-t", base]).strip() != b"commit":
        raise ReviewDiffError("base is not a commit in the parent repository")
    out: dict[str, tuple[str, str]] = {}
    for raw in _git_objects(git_dir, ["ls-tree", "-r", "-z", "--full-tree", base]).split(b"\0"):
        if not raw:
            continue
        meta, path = raw.split(b"\t", 1)
        mode, _kind, oid = meta.decode("ascii").split(" ")
        out[os.fsdecode(path)] = (mode, oid)
        if len(out) > MAX_FILES:
            raise ReviewDiffError("base tree too large")
    return out


def _base_blobs(git_dir: str, oids: list[str], budget: list[int]) -> dict[str, bytes | None]:
    """Bytes of the given base blobs: each up to MAX_TEXT_BYTES and within the budget, else None (never loaded)."""
    if not oids:
        return {}
    sizes: dict[str, int] = {}
    for line in _git_objects(git_dir, ["cat-file", "--batch-check"], stdin=("\n".join(oids) + "\n").encode()).splitlines():
        oid, kind, size = line.decode("ascii").split(" ")
        if kind != "blob":
            raise ReviewDiffError("unexpected object in base tree")
        sizes[oid] = int(size)
    wanted = []
    for oid in oids:
        if sizes[oid] <= MAX_TEXT_BYTES and sizes[oid] <= budget[0]:
            wanted.append(oid)
            budget[0] -= sizes[oid]
    out: dict[str, bytes | None] = {oid: None for oid in oids if oid not in wanted}
    if wanted:
        raw = _git_objects(git_dir, ["cat-file", "--batch"], stdin=("\n".join(wanted) + "\n").encode())
        pos = 0
        for oid in wanted:
            end = raw.index(b"\n", pos)
            header = raw[pos:end].split(b" ")
            if len(header) != 3 or header[0].decode("ascii") != oid or header[1] != b"blob" or int(header[2]) != sizes[oid]:
                raise ReviewDiffError("unexpected object in base tree")
            out[oid] = raw[end + 1:end + 1 + sizes[oid]]
            pos = end + 1 + sizes[oid] + 1
    return out


def _parents_are_real_dirs(root: Path, rel: str) -> bool:
    """True if every parent is a real directory, False if one is missing (path deleted); refuse anything else."""
    current = root
    for part in rel.split("/")[:-1]:
        current = current / part
        try:
            info = current.lstat()
        except FileNotFoundError:
            return False
        if not stat.S_ISDIR(info.st_mode):
            raise ReviewDiffError("path component is not a real directory: " + json.dumps(rel)[:200])
    return True


def _worktree_entry(root: Path, rel: str, budget: list[int], *, keep: bool = False) -> tuple[str, str, bytes | None] | None:
    """(git mode, git blob oid, bytes if keep and small) of a sealed path; None if deleted."""
    if not _parents_are_real_dirs(root, rel):
        return None
    path = root / rel
    try:
        info = path.lstat()
    except FileNotFoundError:
        return None
    if stat.S_ISLNK(info.st_mode):
        target = os.fsencode(os.readlink(path))
        if _handoff._stat_identity(path.lstat()) != _handoff._stat_identity(info):
            raise ReviewDiffError("worktree symlink changed while reading: " + json.dumps(rel)[:200])
        return "120000", hashlib.sha1(b"blob %d\0" % len(target) + target).hexdigest(), target
    if not stat.S_ISREG(info.st_mode):
        raise ReviewDiffError("special file in worktree: " + json.dumps(rel)[:200])
    fd = os.open(path, os.O_RDONLY | getattr(os, "O_CLOEXEC", 0) | getattr(os, "O_NOFOLLOW", 0))
    try:
        before = os.fstat(fd)
        if _handoff._stat_identity(before) != _handoff._stat_identity(info):
            raise ReviewDiffError("worktree file changed while reading: " + json.dumps(rel)[:200])
        budget[0] -= before.st_size
        if budget[0] < 0:
            raise ReviewDiffError("worktree too large for review diff")
        oid = hashlib.sha1(b"blob %d\0" % before.st_size)
        keep = keep and before.st_size <= MAX_TEXT_BYTES
        chunks, total = [], 0
        while True:
            chunk = os.read(fd, 1024 * 1024)
            if not chunk:
                break
            oid.update(chunk)
            total += len(chunk)
            if keep:
                chunks.append(chunk)
        after = os.fstat(fd)
        if _handoff._stat_identity(after) != _handoff._stat_identity(before) or total != before.st_size:
            raise ReviewDiffError("worktree file changed while reading: " + json.dumps(rel)[:200])
    finally:
        os.close(fd)
    mode = "100755" if info.st_mode & stat.S_IXUSR else "100644"
    return mode, oid.hexdigest(), b"".join(chunks) if keep else None


def _text(data: bytes | None) -> str | None:
    if data is None or b"\0" in data:
        return None
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        return None


def _render(rel: str, status: str, old: tuple[str, bytes | None] | None, new: tuple[str, bytes | None] | None,
            withheld: bool) -> tuple[str, bool]:
    """(text, opaque) for one changed path."""
    head = f"diff --factory a/{rel} b/{rel}\n# {status}"
    if old and new and old[0] != new[0]:
        head += f" mode {old[0]} -> {new[0]}"
    head += "\n"
    if withheld:
        return head + "# WITHHELD (secret-file name, secret directory or dot-named file): content not shown\n", False
    opaque = False
    if (old and old[0] == "120000") or (new and new[0] == "120000"):
        a = os.fsdecode(old[1]) if old and old[0] == "120000" and old[1] is not None else "-"
        b = os.fsdecode(new[1]) if new and new[0] == "120000" and new[1] is not None else "-"
        _safe_name(a)
        _safe_name(b)
        head += f"# symlink target: {json.dumps(a)} -> {json.dumps(b)}\n"
        if any(t != "-" and (t.startswith("/") or ".." in t.split("/")) for t in (a, b)):
            head += "# OPAQUE: symlink target outside the worktree\n"
            opaque = True
        # a symlink replaced by a file (or the reverse): the regular side's content is still part of the change
        old = old if old and old[0] != "120000" else None
        new = new if new and new[0] != "120000" else None
        if old is None and new is None:
            return head, opaque
    a = _text(old[1]) if old else ""
    b = _text(new[1]) if new else ""
    if a is None or b is None:
        return head + "# OPAQUE: binary, non-UTF-8, over 1 MiB or over the review byte budget; content not shown\n", True
    lines = difflib.unified_diff(_lines(a), _lines(b),
                                 fromfile=f"a/{rel}" if old else "/dev/null", tofile=f"b/{rel}" if new else "/dev/null")
    body = "".join(line if line.endswith("\n") else line + "\n\\ No newline at end of file\n" for line in lines)
    return head + body, opaque


def review_diff(args: Mapping[str, Any], *, content_state: Callable[[str], tuple[str, str] | None] = None) -> Mapping[str, Any]:
    content_state = content_state or _handoff.workspace_content_state
    if not isinstance(args, Mapping) or frozenset(args) - {"path"}:
        raise ReviewDiffError("diff arguments are not closed")
    only = args.get("path")
    if only is not None and (not isinstance(only, str) or not only or only.startswith("/") or ".." in only.split("/")
                             or len(only) > 1024):
        raise ReviewDiffError("path invalid")
    kb = _handoff._load_kanban_db()
    board = _handoff._selected_board(kb)
    with kb.connect_closing(board=board) as conn:
        task_id, _run, workspace, implementer_run, seal = _handoff._reviewer_approval_context(conn, kb, board, content_state)
        task = kb.get_task(conn, task_id)
    base = seal.get("git_head")
    if not isinstance(base, str) or not _HEX40.match(base):
        raise ReviewDiffError("sealed base invalid")
    evidence, _path, _raw = _handoff._execution_evidence(board, task_id, implementer_run)
    if evidence.get("git_head_before") != base:
        raise ReviewDiffError("sealed head differs from the head before the implementer run")
    declared = _declared_base(task)
    if declared is not None and declared != base:
        raise ReviewDiffError("BASE_COMMIT differs from the sealed head")
    repository = _handoff._declared_repository(task)
    if not repository:
        raise ReviewDiffError("declared repository missing")
    git_dir = _parent_git_dir(repository)
    root = Path(workspace).resolve(strict=True)
    try:
        staged = _handoff._run_git(str(root), ["diff", "--cached", "--name-only", "-z", "--no-ext-diff", "--no-textconv", "HEAD", "--"])
        listed = _handoff._run_git(str(root), ["ls-files", "-c", "-o", "-z"])
    except (OSError, subprocess.SubprocessError) as exc:
        raise ReviewDiffError("worktree listing failed") from exc
    if staged:
        raise ReviewDiffError("index holds staged changes; the review diff covers only unstaged worktree bytes")
    sealed_paths = {os.fsdecode(raw) for raw in listed.split(b"\0") if raw}
    if len(sealed_paths) > MAX_FILES:
        raise ReviewDiffError("worktree too large for review diff")
    base_rows = _base_listing(git_dir, base)
    hashed = [MAX_TOTAL_HASH_BYTES]
    current: dict[str, tuple[str, str, bytes | None]] = {}
    for rel in sorted(sealed_paths | set(base_rows)):
        if base_rows.get(rel, ("",))[0] == "160000":
            continue
        entry = _worktree_entry(root, rel, hashed)
        if entry is not None:
            current[rel] = entry
    changed: list[tuple[str, str]] = []
    for rel in sorted(set(base_rows) | set(current)):
        old_row, new = base_rows.get(rel), current.get(rel)
        if old_row and old_row[0] == "160000":
            changed.append((rel, "submodule"))  # never rendered; always opaque
        elif old_row is None:
            changed.append((rel, "added"))
        elif new is None:
            changed.append((rel, "deleted"))
        elif old_row[0] != new[0] or old_row[1] != new[1]:
            changed.append((rel, "modified"))
    for rel, _status in changed:
        _safe_name(rel)
    if only is not None and only not in {rel for rel, _ in changed}:
        raise ReviewDiffError("path is not among the changed paths")
    retained = [MAX_RETAINED_BYTES]
    for rel, status in changed:
        # second pass: keep the bytes of changed small regular files only, with the same identity as the first pass
        if status == "submodule" or rel not in current or current[rel][0] == "120000" or _withheld(rel):
            continue
        again = _worktree_entry(root, rel, [MAX_TOTAL_HASH_BYTES], keep=True)
        if again is None or again[:2] != current[rel][:2]:
            raise ReviewDiffError("worktree changed while reading: " + json.dumps(rel)[:200])
        if again[2] is not None and len(again[2]) <= retained[0]:
            retained[0] -= len(again[2])
            current[rel] = again
    regular_oids = sorted({base_rows[rel][1] for rel, st in changed
                           if rel in base_rows and st != "submodule" and base_rows[rel][0] != "120000" and not _withheld(rel)})
    texts = _base_blobs(git_dir, regular_oids, retained)
    link_oids = sorted({base_rows[rel][1] for rel, st in changed if rel in base_rows and base_rows[rel][0] == "120000"})
    texts.update(_base_blobs(git_dir, link_oids, [MAX_RETAINED_BYTES]))
    rendered, withheld_paths, opaque_paths, full = [], [], [], hashlib.sha256()
    for rel, status in changed:
        if status == "submodule":
            text, opaque, hidden = f"diff --factory a/{rel} b/{rel}\n# submodule path changed or replaced; OPAQUE\n", True, False
        else:
            old_row, new_entry = base_rows.get(rel), current.get(rel)
            old = (old_row[0], texts.get(old_row[1])) if old_row else None
            new = (new_entry[0], new_entry[2]) if new_entry else None
            hidden = _withheld(rel)
            text, opaque = _render(rel, status, old, new, hidden)
        if hidden:
            withheld_paths.append(rel)
        if opaque:
            opaque_paths.append(rel)
        full.update(text.encode("utf-8"))
        rendered.append((rel, text))
    state = content_state(str(root))
    if state is None or state != (seal.get("git_head"), seal.get("content_state_sha256")):
        raise ReviewDiffError("workspace differs from the sealed state")
    limit = MAX_SINGLE_PATH_CHARS if only else MAX_OUTPUT_CHARS
    shown, omitted, used = [], [], 0
    for rel, text in rendered:
        if only is not None and rel != only:
            continue
        if used + len(text) <= limit:
            shown.append(text)
            used += len(text)
        else:
            omitted.append(rel)
    if only is not None and omitted:
        opaque_paths = sorted(set(opaque_paths) | set(omitted))
    change_list = [{"path": rel, "status": status} for rel, status in changed]
    return {
        "ok": True,
        "seal_id": seal.get("seal_id"),
        "base_commit": base,
        "base_commit_declared": declared is not None,
        "scope": "changes of this implementer run on top of base_commit (uncommitted worktree bytes; index must be clean)",
        "content_state_sha256": seal.get("content_state_sha256"),
        "changed_paths": change_list,
        "changed_paths_sha256": hashlib.sha256(json.dumps(change_list, sort_keys=True, ensure_ascii=True).encode()).hexdigest(),
        "diff_sha256": full.hexdigest(),
        "withheld_paths": withheld_paths,
        "opaque_paths": opaque_paths,
        "decision_rule": ("any added or modified path in withheld_paths or opaque_paths means REQUEST CHANGES unless the "
                          "task criteria explicitly allow that exact path"),
        "diff": "".join(shown),
        "truncated": bool(omitted),
        "omitted_paths": omitted,
        "hint": "call again with {\"path\": <one omitted path>} to see it" if omitted and only is None else "",
    }
