#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
BOOTSTRAP="${ROOT_DIR}/hermes/bootstrap_profiles.sh"
RUNTIME_BOOTSTRAP="${ROOT_DIR}/hermes/bootstrap_runtime_controller.sh"
ANALYST_BOOTSTRAP="${ROOT_DIR}/hermes/bootstrap_repository_analyst_isolation.sh"
ANALYST_VERIFY="${ROOT_DIR}/hermes/verify_repository_analyst_isolation.sh"
PLUGIN_INSTALLER="${ROOT_DIR}/hermes/install_factory_plugins.sh"
CONFIG_KEY_REMOVER="${ROOT_DIR}/hermes/remove_profile_config_keys.py"
RUNTIME_WRAPPER="${ROOT_DIR}/hermes/kanban_runtime_cli.sh"
REVIEW_DISPATCHER="${ROOT_DIR}/hermes/kanban_review_dispatch.py"
HANDOFF="${ROOT_DIR}/hermes/plugins/factory-execution-guards/handoff.py"
SUPERVISOR="${ROOT_DIR}/hermes/plugins/factory-execution-guards/supervisor.py"
REVIEW_TRANSACTION="${ROOT_DIR}/hermes/plugins/factory-execution-guards/review_transaction.py"
REVIEW_REGISTRATION="${ROOT_DIR}/hermes/plugins/factory-execution-guards/review_registration.py"
REVIEW_INTENT="${ROOT_DIR}/hermes/plugins/factory-execution-guards/review_intent.py"
REVIEWER_CAPABILITY_VERIFY="${ROOT_DIR}/hermes/verify_reviewer_capabilities.py"
RELEASE_CAPABILITY_VERIFY="${ROOT_DIR}/hermes/verify_release_manager_capabilities.py"
PROFILE_CAPABILITY_VERIFY="${ROOT_DIR}/hermes/verify_profile_capabilities.py"
CAPABILITY_PROBE="${ROOT_DIR}/hermes/capability_surface_probe.py"
RELEASE_START="${ROOT_DIR}/hermes/release_manager_start.py"
STANDARD="${ROOT_DIR}/standards/SOFTWARE_DEVELOPMENT_STANDARD.md"
MODEL_POLICY="${ROOT_DIR}/workflows/MODEL_ROUTING_POLICY.md"
MODEL_ROUTING="${ROOT_DIR}/hermes/model_routing_policy.py"
MODEL_PINS="${ROOT_DIR}/hermes/model_pins.json"
PINS_VERIFY="${ROOT_DIR}/hermes/verify_model_pins.py"
GUARD="${ROOT_DIR}/hermes/plugins/factory-execution-guards/guard.py"
GUARD_ENTRY="${ROOT_DIR}/hermes/plugins/factory-execution-guards/__init__.py"
GUARD_MANIFEST="${ROOT_DIR}/hermes/plugins/factory-execution-guards/plugin.yaml"
PLUGIN_MANIFEST="${ROOT_DIR}/hermes/plugins/manifest.json"
GUARD_TESTS="${ROOT_DIR}/hermes/test_factory_execution_guards.py"
GUARD_PROFILE_TESTS="${ROOT_DIR}/hermes/test_factory_execution_guard_profile_resolution.py"
GUARD_TERMINAL_ARGS_TESTS="${ROOT_DIR}/hermes/test_factory_execution_guard_terminal_args.py"
GUARD_VERSION_VERIFY="${ROOT_DIR}/hermes/verify_execution_guard_version.py"
GUARD_VERSION_TESTS="${ROOT_DIR}/hermes/test_execution_guard_version_consistency.py"
TARGETED_GUARD_TEST="${ROOT_DIR}/hermes/test_targeted_review_dispatch_guard.py"
REVIEW_DISPATCH_TEST="${ROOT_DIR}/hermes/test_kanban_review_dispatch.py"
ORCHESTRATOR_SOUL="${ROOT_DIR}/hermes/profiles/orchestrator/SOUL.md"
RUNTIME_CONTROLLER_SOUL="${ROOT_DIR}/hermes/profiles/runtime-controller/SOUL.md"
CODER_CLAUDE_SOUL="${ROOT_DIR}/hermes/profiles/coder-claude/SOUL.md"
REVIEWER_CLAUDE_SOUL="${ROOT_DIR}/hermes/profiles/reviewer-claude/SOUL.md"
ARCHITECT_CLAUDE_SOUL="${ROOT_DIR}/hermes/profiles/architect-claude-opus/SOUL.md"
REVIEWER_GPT_SOUL="${ROOT_DIR}/hermes/profiles/reviewer-gpt/SOUL.md"

printf '[check] syntax and required sources\n'
bash -n "${BOOTSTRAP}" "${RUNTIME_BOOTSTRAP}" "${PLUGIN_INSTALLER}" "${ANALYST_BOOTSTRAP}" "${ANALYST_VERIFY}" "${RUNTIME_WRAPPER}"
PYTHONDONTWRITEBYTECODE=1 python3 - "${CONFIG_KEY_REMOVER}" "${REVIEW_DISPATCHER}" "${HANDOFF}" "${SUPERVISOR}" "${REVIEWER_CAPABILITY_VERIFY}" "${RELEASE_CAPABILITY_VERIFY}" "${PROFILE_CAPABILITY_VERIFY}" "${CAPABILITY_PROBE}" "${RELEASE_START}" "${REVIEW_DISPATCH_TEST}" "${TARGETED_GUARD_TEST}" "${GUARD_TERMINAL_ARGS_TESTS}" "${GUARD_VERSION_VERIFY}" "${GUARD_VERSION_TESTS}" "${PINS_VERIFY}" <<'PY'
from pathlib import Path
import sys
for raw in sys.argv[1:]:
    path = Path(raw)
    compile(path.read_text(encoding='utf-8'), str(path), 'exec')
PY
for path in "${STANDARD}" "${MODEL_POLICY}" "${MODEL_ROUTING}" "${MODEL_PINS}" "${PINS_VERIFY}" "${GUARD}" "${GUARD_ENTRY}" "${HANDOFF}" "${SUPERVISOR}" "${REVIEWER_CAPABILITY_VERIFY}" "${RELEASE_CAPABILITY_VERIFY}" "${PROFILE_CAPABILITY_VERIFY}" "${CAPABILITY_PROBE}" "${RELEASE_START}" "${GUARD_MANIFEST}" "${PLUGIN_MANIFEST}" "${GUARD_TESTS}" "${GUARD_PROFILE_TESTS}" "${GUARD_TERMINAL_ARGS_TESTS}" "${GUARD_VERSION_VERIFY}" "${GUARD_VERSION_TESTS}" "${TARGETED_GUARD_TEST}" "${REVIEW_DISPATCH_TEST}" "${PLUGIN_INSTALLER}" "${RUNTIME_WRAPPER}" "${REVIEW_DISPATCHER}" "${REVIEWER_GPT_SOUL}"; do test -f "${path}"; done

printf '[check] pinned Claude policy and clean invocation mode\n'
grep -Fq 'CLAUDE_SKILL="claude-code"' "${BOOTSTRAP}"
grep -Fq 'CLAUDE_NORMAL_MODEL="sonnet"' "${BOOTSTRAP}"
grep -Fq 'CLAUDE_DEEP_MODEL="opus"' "${BOOTSTRAP}"
if grep -Eq 'CLAUDE_(SKILL|NORMAL_MODEL|DEEP_MODEL)="\$\{' "${BOOTSTRAP}"; then echo 'ERROR: Claude backend/model policy must not be environment-overridable' >&2; exit 1; fi
for profile in coder-claude reviewer-claude architect-claude-opus; do grep -Fq "install_execution_guard \"\${profile}\"" "${BOOTSTRAP}"; done
grep -Fq 'install_execution_guard reviewer-gpt' "${BOOTSTRAP}"
grep -Fq 'install_isolated_release_plugin "${EXECUTION_GUARD}" --allow-tool-override' "${BOOTSTRAP}"
grep -Fq 'RELEASE_PROFILE_DIR="${HOME}/.hermes/factory-profiles/release-manager"' "${BOOTSTRAP}"
grep -Fq 'if profile_exists release-manager' "${BOOTSTRAP}"
if grep -F 'profiles=(' "${BOOTSTRAP}" | grep -Fq 'release-manager'; then echo 'ERROR: release-manager must not be generic-dispatch assignable' >&2; exit 1; fi
grep -Fq 'verify_release_manager_capabilities.py' "${BOOTSTRAP}"
grep -Fq 'launch_release_manager' "${RELEASE_START}"
grep -Fq 'FACTORY_RELEASE_TASK' "${RELEASE_START}"
for soul in "${CODER_CLAUDE_SOUL}" "${REVIEWER_CLAUDE_SOUL}" "${ARCHITECT_CLAUDE_SOUL}"; do grep -Fq -- '--safe-mode' "${soul}"; grep -Fq 'TASK_ID:' "${soul}"; grep -Fq 'RUN_ID:' "${soul}"; grep -Fq 'WORKSPACE:' "${soul}"; grep -Fq 'workdir=<exact resolved HERMES_KANBAN_WORKSPACE>' "${soul}"; done
grep -Fq -- '--permission-mode dontAsk' "${CODER_CLAUDE_SOUL}"
grep -Fq 'Edit(//<exact-resolved-worktree>/**)' "${CODER_CLAUDE_SOUL}"
for soul in "${REVIEWER_CLAUDE_SOUL}" "${ARCHITECT_CLAUDE_SOUL}"; do grep -Fq -- '--permission-mode plan' "${soul}"; grep -Fq -- "--allowedTools 'Read,Glob,Grep'" "${soul}"; done
if grep -Fq 'Bash(' "${CODER_CLAUDE_SOUL}"; then echo 'ERROR: coder-claude must not receive Bash after hardening' >&2; exit 1; fi

printf '[check] pinned OpenAI security reviewer and legacy fallback removal\n'
grep -Fq 'SECURITY_REVIEW_PROVIDER="$(pin security_review.provider)"' "${BOOTSTRAP}"
grep -Fq 'SECURITY_REVIEW_MODEL="$(pin security_review.model)"' "${BOOTSTRAP}"
grep -Fq 'GROK_MODEL="$(pin grok.model)"' "${BOOTSTRAP}"
grep -Fq 'GEMINI_MODEL="$(pin gemini.model)"' "${BOOTSTRAP}"
grep -Fq 'set the primary profile to the pinned model first' "${BOOTSTRAP}"
grep -Fq 'model pins Claude classes differ from the execution guard policy' "${BOOTSTRAP}"
if grep -Eq '(SECURITY_REVIEW|GROK|GEMINI|PINNED_PRIMARY)_(PROVIDER|MODEL)="\$\{' "${BOOTSTRAP}"; then echo 'ERROR: pinned models must not be environment-overridable' >&2; exit 1; fi
PYTHONDONTWRITEBYTECODE=1 python3 -I -B "${PINS_VERIFY}" "${MODEL_PINS}" >/dev/null
PYTHONDONTWRITEBYTECODE=1 python3 -I -B "${PINS_VERIFY}" --docs "${ROOT_DIR}" "${MODEL_PINS}" >/dev/null
[[ "$(PYTHONDONTWRITEBYTECODE=1 python3 -I -B "${PINS_VERIFY}" --get security_review.provider "${MODEL_PINS}")" == "openai-codex" ]] || { echo 'ERROR: security reviewer must be native OpenAI' >&2; exit 1; }
grep -Fq 'remove_profile_keys "${profile}" fallback_model model.fallback_model' "${BOOTSTRAP}"
grep -Fq 'expect_profile_keys_absent reviewer-gpt fallback_model model.fallback_model' "${BOOTSTRAP}"
grep -Fq 'expect_config reviewer-gpt fallback_providers' "${BOOTSTRAP}"
grep -Fq "hermes -p reviewer-gpt config set --force mcp_servers '{}'" "${BOOTSTRAP}"
grep -Fq "release_config set --force mcp_servers '{}'" "${BOOTSTRAP}"
if grep -Fq "hermes -p reviewer-gpt config set mcp_servers '{}'" "${BOOTSTRAP}"; then echo 'ERROR: reviewer-gpt MCP section reset must use --force on Hermes 0.20.4' >&2; exit 1; fi
if grep -Fq "release_config set mcp_servers '{}'" "${BOOTSTRAP}"; then echo 'ERROR: release-manager MCP section reset must use --force on Hermes 0.20.4' >&2; exit 1; fi
grep -Fq 'CONFIG_KEY_REMOVER=' "${RUNTIME_BOOTSTRAP}"
grep -Fq 'fallback_model model.fallback_model' "${RUNTIME_BOOTSTRAP}"

printf '[check] atomic same-card review dispatch bootstrap\n'
grep -Fq 'config set kanban.review_dispatch false' "${BOOTSTRAP}"
grep -Fq 'expect_config "${DISPATCHER_PROFILE}" kanban.review_dispatch false' "${BOOTSTRAP}"
grep -Fq 'REVIEW_DISPATCH_SRC=' "${RUNTIME_BOOTSTRAP}"
grep -Fq 'kanban_review_dispatch.py' "${RUNTIME_BOOTSTRAP}"
grep -Fq 'config set kanban.review_dispatch false' "${RUNTIME_BOOTSTRAP}"
grep -Fq "expect kanban.review_dispatch 'false'" "${RUNTIME_BOOTSTRAP}"
grep -Fq 'dispatch-review --board <slug> --task-id <task-id>' "${RUNTIME_WRAPPER}"
grep -Fq 'dispatch-review --board <canonical-slug> --task-id <task-id>' "${RUNTIME_CONTROLLER_SOUL}"
grep -Fq 'dispatch-review --board <canonical-slug> --task-id <task-id>' "${ORCHESTRATOR_SOUL}"
grep -Fq '_EXPECTED_HERMES_VERSION = "0.20.4"' "${REVIEW_DISPATCHER}"
grep -Fq 'if kb.review_dispatch_enabled()' "${REVIEW_DISPATCHER}"
grep -Fq 'with kb.write_txn(conn)' "${REVIEW_DISPATCHER}"
grep -Fq 'kb.claim_review_task(_SavepointConnection(conn), task_id)' "${REVIEW_DISPATCHER}"
grep -Fq 'def _locked_provenance_drift' "${REVIEW_DISPATCHER}"
grep -Fq 'def _claimed_task_drift' "${REVIEW_DISPATCHER}"
grep -Fq 'claimed_review_assignee_mismatch' "${REVIEW_DISPATCHER}"
grep -Fq 'active_run_appeared_after_validation' "${REVIEW_DISPATCHER}"
grep -Fq '"write_txn",' "${REVIEW_DISPATCHER}"

printf '[check] sanitized targeted helper Python execution\n'
grep -Fq 'unset PYTHONPATH PYTHONHOME PYTHONSTARTUP PYTHONINSPECT' "${RUNTIME_WRAPPER}"
grep -Fq -- "-B -I -c 'import hermes_cli'" "${RUNTIME_WRAPPER}"
grep -Fq 'exec "${hermes_python}" -B -E -s "${script}" "$@"' "${RUNTIME_WRAPPER}"
grep -Fq 'run_hermes_python_script "${VALIDATOR}" routing-live "$@"' "${RUNTIME_WRAPPER}"

printf '[check] transactional reviewed plugin upgrade\n'
grep -Fq 'verify_reviewed_provenance' "${PLUGIN_INSTALLER}"
grep -Fq 'replace_from' "${PLUGIN_INSTALLER}"
grep -Fq 'assert_safe_dest_path' "${PLUGIN_INSTALLER}"
grep -Fq 'exec 9<"$DEST"' "${PLUGIN_INSTALLER}"
if grep -Fq '.factory-plugin.lock.' "${PLUGIN_INSTALLER}"; then echo 'ERROR: symlinkable lock pathname must not be used' >&2; exit 1; fi
grep -Fq 'trap rollback EXIT' "${PLUGIN_INSTALLER}"
grep -Fq 'rollback failed to restore reviewed target' "${PLUGIN_INSTALLER}"
grep -Fq 'old backup cleanup failed' "${PLUGIN_INSTALLER}"
count="$(grep -c '"$MANIFEST"' "${PLUGIN_INSTALLER}")"
[[ "$count" -eq 1 ]] || { echo "ERROR: installer reopens mutable manifest after snapshot (count=$count)" >&2; exit 1; }
grep -Fq '"replace_from"' "${PLUGIN_MANIFEST}"
PYTHONDONTWRITEBYTECODE=1 python3 - "${PLUGIN_MANIFEST}" <<'PY'
import json, pathlib, sys
path=pathlib.Path(sys.argv[1]); data=json.loads(path.read_text())
plugin=data["plugins"]["factory-execution-guards"]
expected={
    "__init__.py": "5ff57ae4d778c4cdf8a781c0fa406cd96a700045",
    "guard.py": "362fbfbbe59d08b595fab321f4d7e188c943118a",
    "handoff.py": "648c2d3da157eedab9c4e67f4ec40889252881b3",
    "plugin.yaml": "d566c6894709539dd16af1ae8ceb95a14f0340bf",
    "review_diff.py": "c58dc31c458a8d828bd1f46fef8376eb5e7aad83",
    "review_intent.py": "da2c4ed23d2188eccd1f1745a436ed098129888e",
    "review_registration.py": "be50e29c963c48376a9c43f0f55ec15bfe829ab1",
    "review_transaction.py": "a17b2805304efdb1aaae06aa8b9b039891622f2f",
    "supervisor.py": "b479e4c10ff38fc62764326bbfb49ff2426babca"
}
predecessor={
    "__init__.py": "0dcf3ad1cdcb15e7c6e9559c136d0ad3ed9d8135",
    "guard.py": "81a27f0e176e6d26779ee2452561e4b6ada10fca",
    "handoff.py": "0d209311d7c432fa261649614d97db924ddfd12c",
    "plugin.yaml": "3c7ae8393a21bca6fc8065152af290b1a1115fa8",
    "review_intent.py": "da2c4ed23d2188eccd1f1745a436ed098129888e",
    "review_registration.py": "be50e29c963c48376a9c43f0f55ec15bfe829ab1",
    "review_transaction.py": "a17b2805304efdb1aaae06aa8b9b039891622f2f",
    "supervisor.py": "b479e4c10ff38fc62764326bbfb49ff2426babca"
}
if plugin.get("files") != expected: raise SystemExit("ERROR: v0.14.0 current execution-guard pins mismatch")
if plugin.get("installable") is not True or plugin.get("activation_status") != "reviewed-ready" or plugin.get("install_scope") != "factory-home-only": raise SystemExit("ERROR: execution guard must be reviewed-ready with factory-home-only scope")
replace=plugin.get("replace_from") or []
if not replace or replace[0] != predecessor: raise SystemExit("ERROR: s7 v0.13.0 bytes are not the immediate reviewed predecessor of v0.14.0")
PY

printf '[check] legacy Ox inference kill switch and inherited config cleanup\n'
grep -Fq 'remove_profile_keys auditor-ox fallback_model model.fallback_model mcp_servers API_SERVER_ENABLED API_SERVER_KEY' "${BOOTSTRAP}"
grep -Fq 'expect_profile_keys_absent auditor-ox fallback_model model.fallback_model mcp_servers API_SERVER_ENABLED API_SERVER_KEY' "${BOOTSTRAP}"
grep -Fq 'auditor-ox config set model.provider disabled-legacy' "${BOOTSTRAP}"
grep -Fq 'auditor-ox config set model.default disabled-legacy' "${BOOTSTRAP}"
grep -Fq "auditor-ox config set fallback_providers '[]'" "${BOOTSTRAP}"
grep -Fq "auditor-ox config set toolsets '[]'" "${BOOTSTRAP}"
if grep -Eqi 'stealth/ox-alpha|OX_MODEL|OX_PROVIDER' "${BOOTSTRAP}" "${MODEL_POLICY}" "${ORCHESTRATOR_SOUL}"; then echo 'ERROR: active Ox routing remains' >&2; exit 1; fi

printf '[check] runtime-controller quote-aware mechanical boundary\n'
grep -Fq "config set toolsets '[\"terminal\"]'" "${RUNTIME_BOOTSTRAP}"
grep -Fq 'plugins enable "${EXECUTION_GUARD}" --no-allow-tool-override' "${RUNTIME_BOOTSTRAP}"
grep -Fq 'config set tools.tool_search.enabled off' "${RUNTIME_BOOTSTRAP}"
grep -Fq 'Software Factory execution guard refused unquoted terminal line break' "${GUARD_ENTRY}"
grep -Fq 'def _has_unquoted_linebreak' "${GUARD_ENTRY}"
grep -Fq '_guard._runtime_terminal_allowed = _runtime_terminal_allowed' "${GUARD_ENTRY}"
grep -Fq '"--actual-json" in args' "${GUARD_ENTRY}"
grep -Fq 'validate-routing-body' "${GUARD_ENTRY}"
grep -Fq 'validate-routing-live' "${GUARD_ENTRY}"
grep -Fq '"dispatch-review"' "${GUARD_ENTRY}"
if grep -Fq '"validate-handoff"' "${GUARD_ENTRY}"; then echo 'ERROR: legacy handoff remains in effective runtime allowlist' >&2; exit 1; fi

printf '[check] sealed Claude execution/evidence boundary v0.14.0\n'
grep -Fq 'version: 0.14.0' "${GUARD_MANIFEST}"
grep -Fq '_CODER_READ_TOOLS = "Read,Glob,Grep"' "${GUARD_ENTRY}"
grep -Fq '_SAFE_WORKSPACE_RE' "${GUARD_ENTRY}"
grep -Fq 'workspace contains characters unsafe for Claude permission grammar' "${GUARD_ENTRY}"
grep -Fq 'return f"Edit(/{workspace}/**)"' "${GUARD_ENTRY}"
grep -Fq 'expected_mode = "dontAsk" if profile == "coder-claude" else "plan"' "${GUARD_ENTRY}"
grep -Fq '_READONLY_TOOLS = "Read,Glob,Grep"' "${GUARD_ENTRY}"
grep -Fq '_REQUIRED_BOOL_FLAGS = frozenset({"--safe-mode"})' "${GUARD_ENTRY}"
grep -Fq '_exact_marker(prompt, "TASK_ID", task_id)' "${GUARD_ENTRY}"
grep -Fq '_exact_marker(prompt, "RUN_ID", run_id)' "${GUARD_ENTRY}"
grep -Fq '_exact_marker(prompt, "WORKSPACE", workspace)' "${GUARD_ENTRY}"
grep -Fq '["ls-files", "-c", "-o", "-z"]' "${HANDOFF}"
if grep -Fq 'ls-files", "-c", "-o", "--exclude-standard"' "${HANDOFF}"; then echo 'ERROR: ignored untracked paths are excluded from attestation' >&2; exit 1; fi
grep -Fq 'software-factory-content-state-v2' "${HANDOFF}"
grep -Fq 'def _frame' "${HANDOFF}"
grep -Fq '_frame(digest, b"entry-sha256", item)' "${HANDOFF}"
# Sprawdzaj jedyny wykonywany serializer, nie usuniętą martwą kopię entrypointu.
grep -Fq 'env={"PATH": os.defpath, "HOME": "/nonexistent", "LANG": "C", "LC_ALL": "C",' "${HANDOFF}"
grep -Fq '"XDG_CONFIG_HOME": "/nonexistent", "GIT_CONFIG_NOSYSTEM": "1",' "${HANDOFF}"
grep -Fq '"GIT_CONFIG_GLOBAL": os.devnull, "GIT_TERMINAL_PROMPT": "0",' "${HANDOFF}"
grep -Fq '_workspace_content_state = _handoff.workspace_content_state' "${GUARD}"
if grep -Eq '^def _workspace_content_state\(' "${GUARD}" || grep -Eq '^def _hardened_workspace_content_state\(' "${GUARD_ENTRY}"; then
  echo 'ERROR: duplicate/fallback workspace serializer reintroduced' >&2; exit 1
fi
grep -Fq '_guard._workspace_content_state = _handoff.workspace_content_state' "${GUARD_ENTRY}"
grep -Fq 'shutil.which("git", path=os.defpath)' "${HANDOFF}"
grep -Fq 'getattr(os, "O_NOFOLLOW", 0)' "${HANDOFF}"
grep -Fq '_guard._parse_claude_argv = _hardened_parse_claude_argv' "${GUARD_ENTRY}"
grep -Fq '_PENDING_ATTESTATIONS' "${GUARD}"
grep -Fq '_COMPLETED_ATTESTATIONS' "${GUARD}"
grep -Fq 'EVIDENCE_SCHEMA = 6' "${GUARD}"
grep -Fq 'HANDOFF_SCHEMA = 3' "${HANDOFF}"
grep -Fq 'EXECUTION_EVIDENCE_SCHEMA = 6' "${HANDOFF}"
grep -Fq 'factory_review_approve' "${GUARD_ENTRY}"
grep -Fq 'def guarded_reviewer_complete' "${HANDOFF}"
grep -Fq 'def verify_downstream_approval' "${HANDOFF}"
grep -Fq '_PTRACE_O_EXITKILL' "${SUPERVISOR}"
grep -Fq '_PTRACE_O_TRACEFORK' "${SUPERVISOR}"
grep -Fq 'pidfd_send_signal' "${SUPERVISOR}"
grep -Fq '_CLONE_UNTRACED' "${SUPERVISOR}"
grep -Fq '_PR_SET_SECCOMP' "${SUPERVISOR}"
grep -Fq '_SECCOMP_RET_ERRNO | errno.ENOSYS' "${SUPERVISOR}"
grep -Fq 'preexec_fn=_trace_me_before_exec' "${SUPERVISOR}"
if grep -Fq 'start_new_session=True' "${SUPERVISOR}"; then echo 'ERROR: Claude must remain in outer Hermes process group' >&2; exit 1; fi
grep -Fq 'HERMES_KANBAN_STOP_NUDGE' "${REVIEW_TRANSACTION}"
grep -Fq 'BEGIN IMMEDIATE' "${REVIEW_TRANSACTION}"
grep -Fq 'review_operation' "${REVIEW_TRANSACTION}"
grep -Fq 'commit_review' "${REVIEW_TRANSACTION}"
grep -Fq 'append_handoff_receipt' "${REVIEW_TRANSACTION}"
grep -Fq 'factory_handoff_committed' "${HANDOFF}"
grep -Fq 'def verify_handoff_receipt' "${HANDOFF}"
grep -Fq 'verify_handoff_receipt(value)' "${HANDOFF}"
grep -Fq '_review_transaction.register(ctx, _guard)' "${GUARD_ENTRY}"
grep -Fq 'kanban_request_review' "${REVIEW_REGISTRATION}"
grep -Fq 'def take(' "${REVIEW_INTENT}"
grep -Fq 'factory_handoff_seal.py' "${RUNTIME_BOOTSTRAP}"
grep -Fq 'TERMINAL_ARGS_DOMAIN = "software-factory-claude-terminal-args-v1"' "${GUARD}"
grep -Fq 'CLAUDE_TERMINAL_ARG_KEYS = frozenset({"command", "workdir", "timeout"})' "${GUARD}"
grep -Fq 'terminal_args_sha256' "${GUARD}"
grep -Fq 'execution_cwd' "${GUARD}"
printf '[check] semantic execution-guard version consistency\n'
PYTHONDONTWRITEBYTECODE=1 python3 "${GUARD_VERSION_VERIFY}" --root "${ROOT_DIR}"

printf '[check] fresh bootstrap enforces exact repository-analyst plugin isolation\n'
grep -Fq 'bash "${ANALYST_BOOTSTRAP}"' "${BOOTSTRAP}"
grep -Fq 'bash "${ANALYST_VERIFY}" --live' "${BOOTSTRAP}"
grep -Fq 'plugins.enabled plugins.disabled plugins.entries' "${ANALYST_BOOTSTRAP}"
grep -Fq 'expect_list_exact plugins.enabled "${PLUGIN}"' "${ANALYST_BOOTSTRAP}"
grep -Fq 'expect_list_exact plugins.disabled' "${ANALYST_BOOTSTRAP}"
PYTHONDONTWRITEBYTECODE=1 bash "${ANALYST_VERIFY}"

printf '[check] routing policy shape\n'
grep -Fq 'security_sensitive_openai_implementer_forbidden' "${MODEL_ROUTING}"
grep -Fq 'reviewer_set_mismatch:' "${MODEL_ROUTING}"
grep -Fq 'strict_json_loads' "${MODEL_ROUTING}"

printf '[check] coder worktree forced off\n'
for profile in coder coder-claude; do
  grep -Fq "hermes -p ${profile} config set worktree false" "${BOOTSTRAP}"
  grep -Fq "hermes -p ${profile} config set worktree_sync false" "${BOOTSTRAP}"
done

printf '[check] orchestration restrictions\n'
grep -Fq "orchestrator config set toolsets '[\"hermes-cli\",\"kanban\"]'" "${BOOTSTRAP}"
grep -Fq 'Nie masz terminala' "${ORCHESTRATOR_SOUL}"
grep -Fq 'SECURITY_SENSITIVE: yes' "${ORCHESTRATOR_SOUL}"

printf '[check] targeted review dispatcher unit tests\n'
(cd "${ROOT_DIR}/hermes" && PYTHONDONTWRITEBYTECODE=1 python3 -m unittest -q test_kanban_review_dispatch.py test_targeted_review_dispatch_guard.py)
printf '[check] guard adversarial unit tests\n'
(cd "${ROOT_DIR}" && PYTHONDONTWRITEBYTECODE=1 python3 -m unittest -q hermes.test_nudge01_handoff hermes.test_factory_execution_guards hermes.test_factory_execution_guard_profile_resolution hermes.test_factory_execution_guard_terminal_args hermes.test_execution_guard_version_consistency hermes.test_targeted_review_dispatch_guard)

if command -v shellcheck >/dev/null 2>&1; then shellcheck --severity=warning "${BOOTSTRAP}" "${RUNTIME_BOOTSTRAP}" "${PLUGIN_INSTALLER}" "${ANALYST_BOOTSTRAP}" "${ANALYST_VERIFY}" "${RUNTIME_WRAPPER}" "$0"; else echo '[info] shellcheck nie jest zainstalowany; pomijam'; fi
printf 'OK: statyczna weryfikacja bootstrapu, exact profile confinement i sealed execution guards v0.14.0 zakończona\n'
