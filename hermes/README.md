# Hermes Software Factory

> **Wersja 0.13.0 — status produkcyjny `reviewed-ready`, zakres `factory-home-only`.** Manifest guards: `activation_status=reviewed-ready`, `install_scope=factory-home-only` — instalacja wyłącznie do oznaczonego, prywatnego `FACTORY_HOME` (nigdy do `~/.hermes` konta logowania); instalator wymusza ten zakres niezależnie od statusu. Podstawa statusu: niezależne recenzje dokładnych bajtów 4–7, hosted CI, live G9–G11 (handoff coder-claude -> reviewer-gpt, przypięte modele, `fj_live_scope`) i mechaniczne sondy negatywne G10b w prawdziwym `FACTORY_HOME`.

Plik `hermes/native_integration/native_overlay.json` ma stałe wartości `source_only: true` oraz `installable: false`, ponieważ opisuje źródła overlay stosowane do dedykowanego natywnego runtime. Wartości te są wymagane przez `hermes/ci/verify_native_overlay.py` i `hermes/install_native_runtime.py`. Nie są one statusem wdrożenia i nie przeczą `activation_status=reviewed-ready` z manifestu guards (`hermes/plugins/manifest.json`), który dotyczy pluginów fabryki.

Ta sekcja opisuje konfigurację profili Hermesa dla Software Factory. Kanoniczne zasady pozostają w `standards/SOFTWARE_DEVELOPMENT_STANDARD.md`, `workflows/KANBAN_CONTRACT.md` i `workflows/MODEL_ROUTING_POLICY.md`.

## Polityka modeli

| Profil | Rola | Backend/model |
|---|---|---|
| `orchestrator` | koordynacja Kanban | primary GPT |
| `runtime-controller` | mechaniczny create/readback/runtime/model/handoff gate + targeted review dispatch | primary GPT + guarded terminal only |
| `architect` | wymagania/architektura | primary GPT |
| `architect-claude-opus` | trudna architektura/hard reasoning | `claude-code` / pinned `opus` |
| `repository-analyst` | analiza repo | primary GPT + mandatory isolated readonly tools |
| `task-decomposer` | dekompozycja | Gemini Flash-Lite |
| `coder` | non-security implementation | primary GPT / native-openai |
| `coder-claude` | Claude implementation; wymagany dla security-sensitive | `claude-code` / pinned `sonnet` |
| `reviewer-gpt` | cross-vendor review pracy Claude; jedyny security reviewer | **pinned `openai-codex/gpt-6.2-astra`** (`hermes/model_pins.json`) |
| `reviewer-claude` | read-only cross-vendor review non-security pracy `coder` | `claude-code` / pinned `sonnet` |
| `quick-reviewer` | tani pre-pass/CI triage | Gemini Flash-Lite |
| `critic` | deep review/audit | Grok (`model_pins.json`: `grok`) |
| `auditor-gpt` | audyt GPT | primary GPT |
| `auditor-grok` | audyt Grok | Grok (`model_pins.json`: `grok`) |
| `docs` | dokumentacja | Gemini Flash-Lite |
| `release-manager` | read-only release decision; no merge authority | primary GPT + confined read-only tools |
| `routing-sink` | fail-closed fallback | primary GPT bez uprawnień implementacyjnych |

Przypięte modele (wersje) są w jednym pliku: `hermes/model_pins.json`. Zasady, których plik nie może zmienić (recenzent bezpieczeństwa wyłącznie natywny OpenAI, jawne wersje bez ruchomych aliasów, klasy Claude `sonnet`/`opus`), egzekwuje `hermes/verify_model_pins.py`; ten sam walidator sprawdza, że dokumenty cytują aktualne przypięcie recenzenta.

Ox Alpha nie jest aktywnym backendem Software Factory.

## Exact routing

```text
SECURITY_SENSITIVE=no:
  coder        -> reviewer-claude
  coder-claude -> reviewer-gpt

SECURITY_SENSITIVE=yes:
  coder        -> forbidden
  coder-claude -> reviewer-gpt
```

Reviewer set musi być dokładny. Security reviewer jest przypięty do OpenAI, `fallback_providers=[]`, a canonical bootstrap usuwa legacy `fallback_model`, więc reviewer nie dziedziczy fallbacku z `PRIMARY_PROFILE`.

## Claude Code

Profile Claude nie udają natywnego Anthropica w Hermesie. Outer Hermes koordynuje, ale właściwa praca musi przejść przez `claude-code`.

`factory-execution-guards` v0.14.0 zachowuje v0.11.0 schema-6 terminal/cwd attestation i handoff schema v3, a dodatkowo wprowadza ptrace/pidfd containment, dokładne profile tool surfaces, fail-closed startup oraz jawną ludzką granicę finalnego merge z handoff schema v3:

- blokuje direct outer-GPT write/patch/code execution,
- terminal `coder-claude` pozwala wyłącznie na przypięty supervisor z dokładnym board/task/run/workspace i literalnym wewnętrznym `claude`; żaden `find`, Git, Python, grep ani inny helper binary nie jest dopuszczony,
- każda delegacja wymaga `--safe-mode`, który wyłącza project/user `CLAUDE.md`, hooks, plugins, skills i MCP bez wyłączania OAuth,
- coder wymaga `--permission-mode dontAsk` i dokładnych permission rules `Read,Glob,Grep,Edit(//<exact-resolved-worktree>/**)`; szerokie `Write`/`Edit`, Bash/Python/Git są zabronione,
- resolved workspace musi należeć do małego przenośnego alfabetu bez przecinków, nawiasów, globów ani innych separatorów składni Claude permissions; niebezpieczna ścieżka jest odrzucana przed zbudowaniem `allowedTools`,
- workspace-scoped `Edit(...)` jest mechanicznie wyliczany przez guard z resolved Kanban workspace; write poza worktree nie powinien przejść ani poprosić o rozszerzenie uprawnień,
- reviewer-claude i architect-claude-opus wymagają `--permission-mode plan` i dokładnych `Read,Glob,Grep`,
- odrzuca `./claude`, `/tmp/claude`, duplicate/unknown flags, permission bypass, settings/MCP/plugin/resume/worktree/debug/fallback,
- prompt musi zawierać dokładnie po jednej osobnej linii `TASK_ID: ...`, `RUN_ID: ...`, `WORKSPACE: ...`,
- modelowy terminal call musi jawnie ustawić `workdir=<exact resolved HERMES_KANBAN_WORKSPACE>`; brak pola, alias leksykalny/symlink, inny katalog, background, PTY, notification/session/task override albo dowolny nieznany argument jest blokowany przed attestation,
- pełny zaakceptowany obiekt terminal args jest kanonicznie serializowany i hashowany; opcjonalny `timeout` musi być prawdziwym integerem 1..600 i jest częścią digestu,
- quoted multiline prompt jest dozwolony; newline/CR poza shell quotes jest blokowany przed wykonaniem jako separator poleceń,
- przed Claude runem guard tworzy losowy in-process attestation i zapisuje Git HEAD + content-state digest,
- Git dla attestation jest wybierany z platformowego domyślnego PATH i uruchamiany z minimalnym, oczyszczonym środowiskiem; odziedziczone `GIT_DIR`, `GIT_WORK_TREE`, `GIT_INDEX_FILE`, config injection i worker PATH nie mogą przekierować pomiaru do innego repo,
- content-state digest używa domenowo rozdzielonych, długościowo ramkowanych pól i osobnych hashy rekordów; obejmuje staged diff oraz bytes digest/mode/symlink target wszystkich tracked i untracked paths, **także Git-ignored untracked**,
- regular files są otwierane bez podążania za symlinkiem, a stat przed/po odczycie wykrywa zmianę pliku podczas pomiaru,
- evidence schema v6 wiąże task/run/profile, resolved workspace, `execution_cwd`, `terminal_args_sha256`, Claude session, command hash, Claude binary path+SHA-256, Git HEAD/content-state before/after oraz attestation ID,
- `post_tool_call` wymaga udanego `exit_code=0`; w Hermes 0.20.4 brak pola wyniku `cwd` oznacza brak zmiany względem zwalidowanego `command_cwd`, więc efektywnym cwd pozostaje jawny canonical workdir, a obecne pole `cwd` musi być stringiem identycznym z kanonicznym workspace; malformed, alias albo inny cwd nie może utworzyć evidence,
- sam plik evidence nie odblokowuje lifecycle: wymagany jest też completed attestation nadal obecny w pamięci tego samego worker process,
- przed każdą mutation-capable operacją `coder-claude` guard czyta aktywną bazę i wymaga dokładnego task/run/board/workspace, stanu `running`, assignee/current-run oraz aktywnego runu bez outcome/end; niepewność blokuje przed attestation i procesem,
- Claude pozostaje w zewnętrznej grupie procesu Hermesa i od pierwszego exec jest objęty Linux ptrace fork/vfork/clone + `PTRACE_O_EXITKILL`; dziedziczony seccomp blokuje `CLONE_UNTRACED` i zwraca `ENOSYS` dla `clone3`, pidfds chronią przed PID reuse, a lease jest zwalniana dopiero po śmierci i reap wszystkich traced tasks; brak wymaganego backendu blokuje start,
- adapter `kanban_request_review` wykonuje natywny SQL we wspólnej transakcji, publikuje no-follow pieczęć schema v3 z `transaction_id` i zapisuje `factory_handoff_committed`; dopiero COMMIT oraz zgodny receipt odczytany z osobnego połączenia autoryzują jej użycie; sam wynik lub post-hook nie publikują pieczęci,
- skuteczny handoff zapisuje in-process seal, usuwa wcześniejszą autoryzację i ustawia `HERMES_KANBAN_STOP_NUDGE=0` wyłącznie jako defense in depth; aktywna bramka nadal mechanicznie blokuje drugi Claude call i inne mutacje,
- routed validation oraz targeted dispatch wymagają niezmienionych sealed bytes i potwierdzonego wyjścia dokładnego implementer process; dispatch powtarza pomiar pod writer lockiem, po claimie i przed spawnem oraz wiąże reviewer run metadata z pieczęcią,
- przed pierwszym turnem `reviewer-gpt` isolated Hermes 0.20.4 definition assembly musi zwrócić dokładnie siedem tools: trzy board-bound repository reads, `factory_repo_diff` (zapieczętowany diff baza→worktree, tylko reviewer-gpt), `kanban_show`, `kanban_request_changes` i `factory_review_approve`; brak/tamper/import/registration failure pluginu lub ekstra tool blokuje start,
- `factory_review_approve` rewaliduje board/seal/evidence/process/HEAD/content pod tą samą lease i `BEGIN IMMEDIATE`, wykonuje natywną completion przez savepoint i po niej ponownie hashuje bajty przed commit,
- zmiana zawartości workspace, HEAD, resolved workspace, process identity, evidence albo Claude binary po evidence unieważnia handoff/completion; rozpoczęcie kolejnego Claude command również unieważnia poprzedni attestation.

Brak Claude CLI/OAuth/evidence oznacza blocked; nie ma hidden fallbacku.

## Runtime controller

`runtime-controller` ma tylko toolset `terminal`; `pre_tool_call` przepuszcza wyłącznie pojedyncze wywołanie wrappera:

```text
~/.hermes/profiles/runtime-controller/kanban_runtime_cli.sh <allowlisted-op> ...
```

Operacje: `create`, `show`, `block`, `complete`, `validate-runtime`, `validate-routed-handoff`, `validate-routing-body`, `validate-routing-live`, `dispatch-review`, `verify-approval`.

Unquoted literal newline/CR i shell separators są blokowane. Quoted multiline argument pozostaje pojedynczym argv i nadal podlega walidacji konkretnej operacji. Body-independent `validate-handoff` został usunięty.

Pre-create routing może sprawdzić przekazany body przez `validate-routing-body`. Po create wszystkie security-relevant live walidacje przyjmują **task ID**, nie JSON snapshot:

```text
validate-routing-live --board <slug> --task-id <task-id>
validate-routed-handoff --board <slug> --task-id <task-id>
dispatch-review --board <slug> --task-id <task-id>
verify-approval --board <slug> --task-id <task-id>
validate-runtime --board <slug> --task-id <task-id> ...
```

Validator odrzuca nieistniejący jawny board, następnie wykonuje `hermes kanban --board <slug> show <task-id> --json` i strict-decodes wynik. Model/runtime-controller nie może sfabrykować `--actual-json` jako live evidence.

Software Factory wymusza `kanban.review_dispatch=false`. Każda operacja live wymaga jawnego kanonicznego boardu; ambient `kanban/current` nie wybiera bazy. Po native `review_requested` karta pozostaje w `review`, dopóki runtime-controller nie uzyska `MODEL_ROUTING_OK` i `RUNTIME_CONTRACT_OK`. Dopiero wtedy `dispatch-review --board <slug> --task-id <id>` ponownie weryfikuje live handoff i wymaga wyłączonego globalnego review auto-dispatchu.

W v0.13.0 przed claimem exact capability verifier uruchamia rzeczywiste Hermes 0.20.4 `model_tools.get_tool_definitions`; finalny odczyt task/event/run oraz natywny `claim_review_task` nadal wykonują się pod jednym `BEGIN IMMEDIATE`, z ponowną walidacją board-bound handoff schema v3, content-state i implementer-process exit.

## Finalna granica merge

`release-manager` ma dokładnie `factory_repo_map`, `factory_repo_read`, `factory_repo_search` i żadnego Kanban tool. Jego home `~/.hermes/factory-profiles/release-manager` nie znajduje się w assignable registry; legacy `~/.hermes/profiles/release-manager` blokuje bootstrap do czasu właścicielskiej migracji. Canonical `hermes/release_manager_start.py` uruchamia exact actual-surface verifier bezpośrednio przed modelem oraz usuwa wszystkie `HERMES_KANBAN_*`, aby generic dispatcher i worker-tool auto-addition nie miały ścieżki. Profil nie ma terminala, process, file/code execution, delegation, MCP, authenticated browser/computer-use, Git/GitHub write ani publikacji. Zwraca tylko decyzję `RELEASE_APPROVED`/`RELEASE_BLOCKED`; nie jest merge authority. Właściciel uruchamia `kanban_runtime_cli.sh verify-approval --board <slug> --task-id <id>` na dokładnych bieżących bajtach i PR HEAD bezpośrednio przed ręcznym merge. Nie deklarujemy ochrony przed złośliwym owner/root ani innym procesem posiadającym credentials.

Wrapper wyprowadza dokładny Hermes-managed Python ze zweryfikowanego launchera, a przed uruchomieniem helpera czyści `PYTHONPATH`, `PYTHONHOME`, `PYTHONSTARTUP` i `PYTHONINSPECT` oraz używa `-B -E -s`. Probe interpretera używa `-B -I`; jawne `-B` zapobiega zapisowi bytecode także wtedy, gdy `-E` lub `-I` ignoruje `PYTHONDONTWRITEBYTECODE`. Nie istnieje chroniona operacja board-globalnego review dispatchu.

Targeted helper jest jawnie przypięty do Hermesa 0.20.4; brak oczekiwanych private primitives albo inna wersja kończy się fail-closed. Review worker zachowuje dokładnie ten sam worktree i otrzymuje `sdlc-review` tak jak natywny review lane Hermesa.

Routed handoff wiąże jawny board oraz live body z assignee/event/run/worktree i handoff schema v3. `WORKSPACE: worktree:<base-repo>` z body musi odpowiadać istniejącemu, kanonicznemu i niesymlinkowanemu live `<base-repo>/.worktrees/<task-id>`, run IDs muszą być prawdziwymi integerami (nie JSON bool), implementer-run metadata musi zawierać exact `task_id` i exact resolved workspace, sealed content/evidence musi nadal pasować, a exact PID/process-start implementera musi już nie być aktywny.

## Repository analyst

Canonical `bootstrap_profiles.sh` na końcu obowiązkowo wykonuje:

```text
bootstrap_repository_analyst_isolation.sh
verify_repository_analyst_isolation.sh --live
```

Fresh deployment nie może pozostawić `repository-analyst` z szerokim surface odziedziczonym z primary profile. Bootstrap usuwa odziedziczone `plugins.enabled`, `plugins.disabled` i `plugins.entries`, po czym ustawia dokładny allowlist jednego pluginu `factory-repository-readonly`, pusty disabled set i dokładnie jeden fail-closed entry z `allow_tool_override=false`. Zarówno effective config, jak i fizyczny YAML są sprawdzane dokładnie.

Re-run bootstrapu może zastąpić tylko exact current lub jawnie zatwierdzone reviewed predecessor bytes; runtime `__pycache__/*.pyc` jest jedynym tolerowanym noise.

## Integrity skills

Nowe profile `coder-claude`, `reviewer-gpt`, `reviewer-claude` i `architect-claude-opus` są jawnie zadeklarowane w `skills/profiles.yaml`. SHA/workspace/evidence contracts są więc dostępne dla model-routing roles zamiast kończyć się `unknown profile`.

## Plugin supply chain

Reviewed plugin installer zamraża current source+pin set oraz jawnie zatwierdzone `replace_from` predecessor pin sets w jednym immutable transaction snapshot. Transakcja później nie czyta ponownie mutable manifestu.

`--replace-reviewed` nie oznacza „nadpisz cokolwiek”: istniejący target musi odpowiadać current/reviewed predecessor pins (plus opcjonalny runtime `__pycache__/*.pyc`). Unknown/drifted target jest odrzucany.

Destination i jego istniejące komponenty parent nie mogą być symlinkami. Publikacja używa `flock` bezpośrednio na zweryfikowanym katalogu destination, więc nie istnieje osobny symlinkowalny lock file. Stage jest rehashowany, rollback przywraca poprzedni reviewed target po post-publish verification failure, a cleanup failure po udanym commit nie usuwa poprawnego nowego targetu.

## Legacy Ox

Existing `auditor-ox` jest inference-disabled:

```text
model.provider=disabled-legacy
model.default=disabled-legacy
factory.execution_backend=disabled-legacy
fallback_providers=[]
toolsets=[]
tool_search=off
```

Bootstrap dodatkowo fizycznie usuwa legacy `fallback_model`, odziedziczone `mcp_servers` i stare API-server override keys.

## Instalacja / ponowny bootstrap

Po merge i synchronizacji `main`:

```bash
cd ~/projects/software-factory
git switch main
git pull --ff-only
bash hermes/verify_bootstrap.sh
PYTHONDONTWRITEBYTECODE=1 bash hermes/verify_kanban.sh
PRIMARY_PROFILE=default DISPATCHER_PROFILE=default bash hermes/bootstrap_profiles.sh
PRIMARY_PROFILE=default bash hermes/bootstrap_runtime_controller.sh
DISPATCHER_PROFILE=default bash hermes/configure_kanban.sh
```

`bootstrap_profiles.sh` zawiera live repository-analyst isolation gate i już podczas bootstrapu wyłącza globalny review auto-dispatch na dispatcher profile. `bootstrap_runtime_controller.sh` instaluje targetowany review dispatcher i również wymaga `review_dispatch=false` w runtime-controller profile. Po bootstrapie nadal wymagane są live negative/positive probes execution guarda i provenance-bound routed handoffu przed VERIFIED.

### Środowisko dispatchera i targetowanego review (ustalone w pierwszym live handoffie G10)

Wymagane przez istniejące kontrole startu — ich brak kończy się odmową PRZED wywołaniem modelu:

- gateway (dispatcher) i każde `dispatch-review` dostają własny, pusty, prywatny (0700) katalog `PYTHONPYCACHEPREFIX`
  (wraz z `PYTHONDONTWRITEBYTECODE=1`); start coder-claude i reviewer-gpt odmawia bez niego
  (`private bytecode cache prefix required`);
- `FACTORY_HERMES_PYTHON` wskazuje Pythona runtime'u, gdy runtime nie leży w `~/.hermes/hermes-agent/venv`
  (inaczej weryfikator narzędzi reviewera odmawia przed claimem);
- trwały wybór boardu (`hermes kanban boards switch <slug>`, plik `kanban/current`) musi być boardem karty kodowej —
  supervisor coder-claude odmawia przy innym (`supervisor ambient board changed`);
- gateway nie może przetrwać zakończenia implementera bez nadzoru: martwy proces reviewera po targetowanym dispatchu
  zostawia run `running`; taką kartę zamyka się `block`, nie ponownym review (routed handoff wymaga ostatniego runu implementera).

## Zmiana modelu lub kandydata

Obowiązkowa kolejność, bez pomijania i przestawiania kroków:

1. kandydat następcy (nowe dokładne źródła i manifest);
2. niezależna recenzja dokładnych bajtów kandydata;
3. hosted CI na tych samych bajtach;
4. bootstrap staging `FACTORY_HOME` (`.factory-local/factory-home-staging`);
5. live handoff G10 na staging;
6. bootstrap produkcyjnego `FACTORY_HOME` z tego samego zaakceptowanego manifestu;
7. opcjonalnie G10 na produkcji.

Zasady dla każdego home:

- poświadczenia providerów nigdy nie są kopiowane między home; każdy home ma własne logowania dodawane przez `hermes auth add`;
- nigdy nie używaj `hermes model`, bo przepisuje `config.yaml`;
- Claude Code uruchamiany z innym `HOME` startuje wyłącznie z `DISABLE_AUTOUPDATER=1`;
- zmiana przypiętej pary provider/model profilu jest sama zmianą kandydata i przechodzi cały powyższy proces; nigdy nie edytuj jej bezpośrednio w żadnym factory home.

## Założenia procesu

- `PRIMARY_PROFILE` może sterować zwykłymi primary-GPT rolami, ale nie security reviewerem;
- task kodowy używa `workspace=worktree:<repo>`;
- jedna logiczna zmiana = jedna branch/worktree/card lifecycle;
- implementer nie zatwierdza własnej pracy;
- exact-SHA review i wymagane evidence poprzedzają merge/release;
- HIGH/CRITICAL blokuje merge.

## Obowiązkowa transakcja i lifetime kandydata 0.13.0

Pre-hook zapisuje tylko jednorazowy zamiar. Sam post-hook ani poprawnie wyglądający wynik nie tworzą pieczęci. Adapter `kanban_request_review` wymaga dopuszczonej operacji natywnego agenta; pod `BEGIN IMMEDIATE` ponownie sprawdza właściciela, wykonuje natywny SQL, wiąże schema 3 z `transaction_id` i zapisuje `factory_handoff_committed`. Każdy odczyt pieczęci wymaga zgodnego, zatwierdzonego receipt z osobnego połączenia. Schema 2 nie jest akceptowana.

Timeout, przerwanie i close trwale odwołują konkretnego workera. Krótka wspólna blokada porządkuje odwołanie z dopuszczeniem handlera i końcowym COMMIT. Odwołanie wygrywające przed COMMIT wymaga rollbacku; COMMIT wygrywający wcześniej może pozostawić trwałe dane. Rozpoczęty handler lub żądanie nie jest ogólnie anulowane, a wynik niepewny nie uprawnia do automatycznego ponowienia. Blokada nie obejmuje całego executora ani sieci.

Dokładne źródła natywne i pluginu stanowią jeden kandydat. Zgodne sumy kontrolne nie oznaczają niezależnej recenzji, zgody na instalację ani kompletnego dowodu ścieżek transportu, CLI czy cache-safe importu.
