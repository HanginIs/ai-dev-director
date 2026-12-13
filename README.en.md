# AI Dev Director · HanginIs edition

[한국어](README.md) · [English](README.en.md)

**macOS 1.6.1 · build 8** · [Install and run](#install-and-run) · [Read a mission result](#reading-a-mission-result) · [Configuration](#configuration) · [Test results](#tests)

AI Dev Director uses your existing Claude Code and OpenAI Codex CLI sign-ins to plan, implement and independently review changes. It runs configured checks in a separate Git worktree and shows what would change in your project. Google Antigravity is optional and off by default. Build this fork from source. There is no installer ZIP.

### From a goal to reviewed changes

1. Choose **프로젝트 폴더 열기…** (⌘O), enter a goal and select **사전 점검** to check roles, call limits, the starting worktree and verification tools.
2. Select **보내기** to start. **진행 내역** shows the last passed milestone and each provider’s calls, failures, average duration and token usage.
3. Open **반영 전 검토** to review cumulative changes and conflicts. By default, **원본에 반영** applies the changes. Choose **충돌 제외 후 반영** to leave conflicting files untouched.

**New in 1.6.1** · During startup and reconnection, a dark connection screen covers WebKit’s initial white page while the console renders. If the connection fails, the message stays visible. Choose **보기 → 콘솔 다시 연결** (⌘R) to retry.

**Call limits in 1.6** · Metered missions reserve each call before launching the provider. Failed and in-flight calls count. A failed reservation blocks the call. The initial conversation before mission creation is outside this limit. The console does not query subscription balances. The console and mission messages are in Korean.

## What it does

```
goal ─▶ HEAD (writes an ORDER) ─▶ BUILDER (proposes file changes as JSON)
              ▲                              │
              │                              ▼
       HEAD decision ◀── REVIEWER ◀── verification (build and tests in an isolated worktree)
```

- **Roles:** by default HEAD and BUILDER are Codex and REVIEWER is Claude Code, so the reviewer is a different AI from the one that planned and built. With Antigravity off, two CLIs share the three roles; only BUILDER and REVIEWER must differ. Depending on the failure, the mission may try a different CLI or pause.
- **Missions:** one chat line becomes a mission. HEAD plans one milestone at a time and plans the next one from the test and review results of the last.
- **TRIAD research:** In Workshop → TRIAD Research, enter a topic, select at least two AIs, and choose **Start research**. The selected CLIs propose and critique independently. Codex synthesizes the hypothesis when selected, otherwise Claude Code does. The session runs in a temporary workspace and ends after synthesis. **Stop work** cancels it.
- **Isolation:** every change is made in a git worktree under `.director_worktrees/` inside the project. The project itself changes only in the apply step after the mission ends.
- **Apply** · Manual review is the default. The `on_pass` and `on_done` policies allow automatic delivery under specific conditions. Director repeats configured checks after applying and attempts rollback on failure. It creates no Git commit.

## Requirements

- macOS 13 or later
- Python 3.9 or later, Git
- Xcode (Swift 5.9 or later) to build the app
- At least two logged-in CLIs: `claude` (Claude Code 2.1.259 or later), `codex`, `agy`. Their subscription login sessions are used as they are. No API key is needed, and any key in the environment is removed before a CLI is called. **A CLI that was itself logged in with an API key still bills that key.**
- **Antigravity (`agy`) caveat:** Google's Antigravity FAQ says wrapping `agy` inside another application is not supported on consumer plans, and account suspensions have been reported. So, like upstream v3.2.0, **it is off by default.** To use it at your own risk, press **Antigravity 꺼짐 · 켜기** (Antigravity off · turn on) in the workshop view (it asks once to confirm) or put `antigravity: {enabled: true}` in `config.local.yaml`. The console switch (`data/antigravity.json`) wins over the config files. Turning it on gives Antigravity the BUILDER role of the AI that held two roles; turning it off hands its role back to Claude or Codex, keeping BUILDER and REVIEWER different. Then roles can go to Antigravity and three-AI TRIAD research works. A saved role choice that names Antigravity while it is off is ignored in favour of the roles in `config.yaml`.

## Install and run

```bash
python3 -m venv .venv
./.venv/bin/python -m pip install -r requirements.txt
./script/build_and_run.sh              # builds dist/AI-Dev-Director.app and opens it
./script/build_and_run.sh --build-only # build only
```

The app starts the server and shows the console in its window. The build records the absolute path of the repository, so rebuild after moving the repository. The app itself can be copied to the Applications folder.

- **Choose a project:** 보기 (View) → 프로젝트 폴더 열기… (⌘O). The standard macOS folder dialog opens.
- **Quit:** on quit you choose between "백그라운드 계속 실행" (close the window, keep the server and the work running) and "작업 중지 후 종료" (stop the work, then quit).
- **Lost connection:** 보기 (View) → 콘솔 다시 연결 (⌘R).
- **Screen:** a dark-only stage (the HanginIs family `stage` surface). It opens dark even when macOS is set to light. The 34px status bar at the bottom shows the status, the version, `설정 초기화…` and `정보`.
- **작업 비우기 (Clear workspace, ⇧⌘⌫, 편집 (Edit) menu or the `작업 비우기` button at the top):** returns the instruction you are typing and the screen selections (expanded chat history, role menu, replay, usage tab, error notice) to their starting state. It asks first only when an unsent instruction is present. It is unavailable while a mission or TRIAD research is running, and it does not delete files, records or worktrees.
- **설정 초기화… (Reset settings…):** choose it from the app menu or the status bar. It restores only the role assignment, the Antigravity switch, the workshop view mode and the window size and position. Mission records, worktrees, `config*.yaml`, the connection token and each AI's login are kept.

Without the app, start the server and open it in a browser.

```bash
./start-companion.sh    # prints the login link (http://127.0.0.1:8081/?token=...); open it once per browser
./stop-companion.sh
```

A mission can also be run from the terminal.

```bash
./.venv/bin/python director.py do "fix the login bug" -p /path/to/project --profile quick
./.venv/bin/python director.py status
./.venv/bin/python director.py clean-worktrees -p /path/to/project --dry-run
```

`do` starts the mission through the server when one is running, so it shows in the console, and runs it in the terminal only when no server can be reached. With `--no-apply` the result stays in the worktree and is not applied to the project, either way.

The server accepts only projects under the folders listed in `solomon.allowed_roots`. The default in `config.yaml` is the original's Windows path, so list the parent folder of your projects in `config.local.yaml` (see the configuration example below). When the server refuses a request (outside the allowed folders, another mission in progress, and so on), `do` prints the reason and stops; it does not run the mission in the terminal instead.

## Reading a mission result

When a mission ends, one message gives the outcome and whether it was applied.

| Status | Meaning |
| --- | --- |
| 미션 완료 (DONE) | HEAD judged the goal met, and at least one milestone passed. |
| 미션 중단 (INCOMPLETE) | The step or call budget ran out, the usage ledger was unavailable, planning failed or no milestone passed. |
| 미션 실패 (FAILED) | The consecutive-failure limit was reached, or the verification command itself failed twice in a row for the same reason. |
| 미션 보류 (BLOCKED) | Something a person must decide came up: payment, live-account orders, real credentials, or an irreversible external action. |
| 정지 (STOPPED) | You stopped it. It does not resume by itself after a restart. |

The last line reports the apply step.

- **결과물을 프로젝트에 적용했습니다** means files were applied. Check the verification record for test execution. A manual apply with no post-copy checks records `NOT_RUN`.
- **"적용할 변경이 없습니다"** (nothing to apply): the mission only checked and found nothing to fix, or the project already has the same content. This is not an error.
- **"자동 적용하지 않았습니다 (reason)"** (not applied automatically): applying was held back because of a conflict, verification that did not run, a worktree changed after review, and so on. The worktree is kept, and you can apply or discard it from the console.

The mission summary counts changed files and lines added and removed across milestones. Exceeding a single milestone’s limit in this summary is advisory. Set cumulative delivery limits in [Configuration](#configuration).

## Rules it enforces

**Usage-limit pauses:** an explicit recorded CLI quota failure is distinguished
from code failures, login errors and approval gates. It pauses the mission without
automatic resume or apply. After the limit resets, **Continue** runs the same ORDER
at the same milestone index in a fresh run, from the last passed baseline. Old run
IDs and unreviewed worktrees remain available; unreviewed work does not become a
trusted baseline. Verification, independent review and security gates still apply.
Existing errors are not retrospectively classified. The work ledger adds only a
failure category, never raw error text or credentials.

The fresh-run resume approach was inspired by
[eunsebi's fix](https://github.com/eunsebi/ai-dev-director/commit/4f5d3d1395e091dcd59d5d64cac331cbc7a18da3).
This adaptation also prioritizes security gates, uses run-specific error evidence,
preserves unreviewed worktrees and blocks auto-apply during quota waits.

| Rule | Behavior |
| --- | --- |
| No metered APIs (environment only) | Every `*_API_KEY`, auth token and endpoint or cloud-billing switch (`ANTHROPIC_BASE_URL`, `CLAUDE_CODE_USE_BEDROCK`, ...) is removed before a CLI or verification command runs. A CLI logged in with an API key is not covered. |
| Project isolation | Building and editing happen only in worktrees under `.director_worktrees/`. |
| Read-only roles | HEAD and the reviewer cannot write files or run commands. Codex runs in its read-only sandbox; Claude Code is started with the read tools only (Read, Grep, Glob), without the tools of connected apps and without the settings files of the project being worked on. |
| Scope limits | The Director checks the allowed paths, protected paths, file count and changed-line count written in the ORDER. The BUILDER cannot relax them. |
| Size and configuration caps hold | Exceeding the file-count or changed-line cap stops the step and the mission re-plans a smaller one; a dependency, build or permission configuration change waits for you. HEAD proxy waives them only with `autonomy.waive_scope_caps: true`. |
| Documents outside the project | An absolute document path in an ORDER reaches the BUILDER only inside the project or a folder under `safety.reference_roots`. |
| Console needs a session | Every state-changing request needs the local-origin check plus the session from the login link or the bridge token; the token is not handed to unauthenticated callers. The macOS app connects on its own. |
| A failed review is a failure | A missing or broken review reply counts as a failure, not a pass. |
| Only what was reviewed is applied | The file contents at the moment of the pass are recorded and compared with the worktree right before applying. A worktree changed after review is not applied. |
| Your edits win | If the AI and you changed the same file, apply is blocked as a conflict. A file you deleted is not brought back, and deletions are never applied. |
| Unverified results need a person | A result for which no build or test ran is never applied automatically. A person can apply it from the console. |
| Money and credentials need a person | The mission stops at payments, live-account order code, account creation and irreversible external actions. |
| Stop means stop | "중단", "멈춰" or "stop" in chat, or the stop button in the console, ends the CLIs that mission started at once. A stopped mission starts no further CLI call, is not marked done and its result is not applied. Other missions keep running. |
| No repository inside a repository | If the chosen project folder is already inside another git repository, no new repository is created; you are told to choose the repository root. |
| Folders that are not projects are refused | The Downloads, Desktop and Documents folders themselves, the Applications and Library folders and everything below them, and any folder holding an app bundle (.app) are not accepted as a project. No git repository and no worktree is created; you are told to move the files to a folder of their own. A folder you made a git repository yourself is accepted as it is. |

## Verification command

The command used to verify each project is chosen in this order.

1. A command registered under `projects` in `config.yaml` or `config.local.yaml`
2. pytest, if a `tests/` folder has Python test files (when the project has no pytest settings, a `pytest.ini` in a parent folder is not used)
3. `swift test`, if `Package.swift` has a test target
4. `npm test`, if `package.json` has a test script
5. `Tests/run.sh`, `tests/run.sh` or `test/run.sh`, if one exists
6. `make test`, if the `Makefile` has a `test` target

Folder names are matched with exact case. The default macOS disk ignores case, but a Swift `Tests/` folder is not treated as a Python `tests/` folder.

When nothing is found, nothing is run and the result is recorded as **not run (NOT_RUN)**. Such a result is not applied automatically. If the verification command fails on two milestones in a row with "no tests" (exit code 4 or 5) or "command not found" (126 or 127), the BUILDER cannot fix it, so the mission ends and asks you to register a command.

When a milestone that was not verified fails, you are told once, right then ("검증 안 함: …", asking you to register a `test_command` and run again), and the same note is added to the final message when the mission does not complete. A project whose tests live only in sub-folders (no `tests/` in the root) is not detected, so its command has to be registered.

Verification commands live in the Director's settings and not inside the project, so that the BUILDER cannot weaken them.

Since 2026-11-23, each verification command receives a private temporary Python
bytecode cache, inherited by child Python processes. This prevents a same-second,
same-size source edit from being tested through an older `.pyc`. Existing project
and user caches are not deleted; only Director's temporary cache is removed after
the command finishes. Cold imports may cost more time, but verification commands,
failure criteria and login settings are unchanged.

Compiler and lint failures now reach HEAD, the independent reviewer and the next
correction round alongside test failures. Each command includes its execution
status, exit code and a diagnostic-first excerpt of up to 4,000 characters
(12,000 across build/test/lint). Long logs retain beginning/end and selected error
contexts, with truncation marked. Output produced before a timeout is retained
in the full verification artifact too. Excerpts are not exhaustive; the original
artifact remains authoritative. Logs are evidence, not instructions. No review,
safety gate or correction-budget check is bypassed by this feedback improvement.

## Configuration

- **`config.yaml`:** CLI per role, timeouts, safety caps (`max_files_changed`, `max_diff_lines`), default verification commands, the change history file (`project_history`), autonomy mode and profiles.
- **`config.local.yaml`:** settings that fit one computer only. It is not tracked by git and is merged over `config.yaml`.
- **`companion.json`:** console port (8081 by default) and the list of allowed projects.

```yaml
# config.local.yaml example
verification:
  timeout: 300        # seconds for one verification command; a first `swift test` has to compile
projects:
  "/path/to/my-app":
    verification:
      test_command: ["sh", "-c", "swift run MyAppChecks"]
solomon:
  allowed_roots:      # parent folders of the projects `director.py do` may start through the server
    - "/path/to"
```

| Profile | Milestones | Automatic repairs | Builder attempts |
| --- | --- | --- | --- |
| `quick` | 2 | 1 | 2 |
| `standard` (default) | 6 | 3 | 3 |
| `deep` | 12 | 3 | 3 |

The default `autonomy.auto_apply` is `off` for manual review. The `on_done` option requires a completed goal. The `on_pass` option attempts delivery when a passed milestone exists. Missing or unknown settings fall back to manual review. Unverified changes cannot be applied automatically.

**사전 점검** shows the selected project, starting tree, profile, roles, verification tools and limits. The request omits prompt text. Default call limits are 12 for quick, 36 for standard and 72 for deep. Local overrides take precedence.

**진행 내역** reports the last passed step, unsuccessful worktree names and per-provider failures, mean duration and token usage. Confirm quota recovery before resuming. For an `INCOMPLETE` mission exactly at its call cap, add `--extra-ai-calls 3` to the usual `director.py mission` resume command with the same project and mission ID. This records a three-call increase, disables automatic delivery and resumes the mission.

**반영 전 검토** shows cumulative changes, conflicts and excluded deletions. Choosing to skip conflicts applies only the remaining eligible files. Binary files show zero lines. Add optional per-project limits alongside `verification` in the Director's `config.local.yaml`.

```yaml
projects:
  "/path/to/my-app":
    delivery:
      manual_only: true
      require_tests: true
      protected_paths: ["originals/", "src/login.py", "*.wav"]
      max_files: 15
      max_lines: 1500
```

Paths are project-relative and case-insensitive. A wildcard can span directories. Limits cover the delivery manifest and sum added and removed lines. A line cap blocks unmeasurable changes. With `require_tests`, the test command must run successfully in the worktree and again after copying. A failed post-copy check triggers rollback.

The console listens on `127.0.0.1` only. Requests that change state require a local-origin check and a token (`data/solomon-bridge.token`, readable only by you).

## The project's past decisions

HEAD and the reviewer do not remember earlier missions. So when the project has a change history file, its beginning (4,000 characters by default; the newest entries are assumed to be at the top) is shown to HEAD (in chat, for the first ORDER and when it plans later milestones) and to the reviewer. HEAD is told not to plan a step that reverses a recorded decision unless the goal asks for it, and the reviewer is told to report such a change.

- **Files looked for:** `CHANGELOG.md`, `docs/CHANGELOG.md`, `CHANGES.md`, `HISTORY.md`, `RELEASE_NOTES.md`, `DECISIONS.md`, `docs/DECISIONS.md`, in this order, in the project root. If none is there, sub-folders one level down are checked, and a file is used only when exactly one sub-folder has one.
- **Where it is read:** always from the project itself. The copy in the worktree the BUILDER has just edited is not used.
- **Changing it:** set `project_history.files` and `max_chars` in `config.yaml`. `max_chars: 0` turns it off.

## Where a follow-up mission starts

A new mission starts from the current state of the project by default. It continues from the previous mission's worktree only when all three conditions hold: that worktree passed review, it has not been applied to the project yet, and the project has no new commit since that mission started. If the project changed in the meantime, the mission starts from the project again, so that work on an old worktree cannot undo newer changes.

## Data and logs

**Deterministic DB cleanup (2026-11-23):** console, mission and usage-query connections
close at the end of each `with` block, after commit or rollback, including a failed
commit. Existing WAL concurrency and the default 30-second lock wait are preserved.
Login, automatic resume and role assignment are unchanged. Inspired by
[eunsebi's connection-lifecycle fix](https://github.com/eunsebi/ai-dev-director/commit/cecace30795d3a180e0344fc463f215bc315b0cf),
adapted to retain this fork's connection settings.

| Location | Contents |
| --- | --- |
| `data/director.db` | Runs, states and usage (SQLite, WAL mode) |
| `data/missions/` | Plan and milestone results per mission |
| `runs/<run id>/` | ORDER, verification result, review, decision, review record and apply backup per milestone |
| `<project>/.director_worktrees/` | Worktrees per milestone. Clean them with `director.py clean-worktrees`. |
| `data/desktop-server.log` | Log of the server started by the app. Above 5 MB it is moved to `.1` when the app starts, and a new file begins. Successful read requests are not logged. |

When the console window is hidden or minimized it stops polling for status, and it catches up as soon as it is visible again. Runs left "in progress" because the app or server was shut down are closed the next time the server starts.

## Layout

```
director.py            CLI entry point (run / mission / do / status / resume / clean-worktrees)
companion_server.py    console server (8081)
dashboard_server.py    workshop view, chat, mission stop, status summary
agents/                HEAD / BUILDER / REVIEWER adapters
core/                  missions, verification, applying results, scope checks, process control, provider failover, TRIAD research
schemas/               formats for ORDER, builder result, review and decision
console/               stage and workshop views (static files)
macos/                 macOS app source (Swift package)
script/                app build script
tests/                 tests
docs/                  design records
```

## Tests

### macOS verification on December 13, 2026

| Version | Evidence |
| --- | --- |
| [1.6.1](https://github.com/HanginIs/ai-dev-director/commit/0902d817a528a6e0bd311c7d92b4b7c6fc81e982) | macOS build and local signature verified. All 43 targeted UI and console checks passed. In three isolated launches, the native cover hid the white WebKit page until the console appeared. A simulated server error kept the message visible. |
| 1.6 | Default suite recorded 917 passes, one skip and two opt-in exclusions. A temporary database admitted three of twelve simultaneous reservations under a three-call limit. |

Only the targeted checks were rerun for 1.6.1. This verification excluded the live three-CLI TRIAD flow, the separate port 8080 integration and Windows or Linux execution.

```bash
./.venv/bin/python -m pytest -q
```

Unit tests do not run the real CLIs and do not touch the working database. Integration tests that use the real CLIs run only with `-m integration_cli`.

### Earlier checks

On 2026-11-23, all 11 DB-lifecycle tests passed. Three retry-test failures also
reproduced with the pre-change DB module; modified test sources were being read
through older Python bytecode. After isolating verification caches, all nine new
tests, the 85-case related group and the full default suite passed: **807 passed,
one Windows-only skip**. Both new stale-cache reproductions fail with the previous
verifier by reading the old source value. The two opt-in real-AI/live-dashboard
cases were excluded according to the normal test configuration.

Quota-pause follow-up: all 25 new tests and the 64-case related stop/usage group
passed; the full default suite then passed **832 cases with one skip**. Sixteen
concurrent accesses to an old ledger schema also preserved existing error rows
without inventing retrospective failure categories.

Compiler/lint feedback follow-up: **27 new tests passed**, followed by **859 passed,
one skip and two opt-in exclusions** in the full default suite. Real compiler and
lint subprocess failures reached correction rounds, followed by verification,
independent review and final judgment again. A zero correction budget still ends
in failure without another build. A before/after prompt comparison reproduced
the omitted build diagnostic and confirmed its delivery after the fix. No real
paid AI calls were made.

## What changed from the original

- **macOS app:** a native Swift, AppKit and WKWebView app, the standard folder dialog, quit handling and an app icon.
- **Verification command detection:** runs the tests the project actually supports. The original ran `python -m pytest tests/` on every project, so Swift and JS projects failed at every milestone.
- **"Not run" as its own state:** pass, fail and not-run are told apart, and a result that was not verified is not applied automatically.
- **Apply protection:** only reviewed files are applied, a file you deleted is a conflict, and the state of a result that was already applied is not overwritten.
- **Mission verdicts:** a mission with no passed milestone is not shown as done, repeated verification failures that cannot be fixed end the mission, a "nothing has to change" answer is accepted, and follow-up missions prefer the current project state.
- **Stop and recovery:** only the processes of the named mission are ended, and leftover runs are closed when the server starts. A stop no longer lets the retry, review, decision and apply go on (the defect was found with real CLI runs by edge0303 in PR #1 of the original repository, and the fix follows that PR's approach).
- **Claude started read-only:** the original started Claude Code without restrictions, so a Claude HEAD or reviewer could run commands in the worktree or reach the operator's connected apps. The arguments can be changed with `claude_cli.read_only_args` in `config.yaml`.
- **Switching after a timeout:** when the BUILDER ends in a timeout, the next attempt goes to another CLI at once. The original called the same CLI once more before switching.
- **Past decisions and change size:** the project's change history is shown to HEAD and the reviewer, and the total change of a mission is written in its final message.
- **Repositories and database:** no repository is created inside another one, nor in a folder that is not a project (Downloads, Applications and the like); SQLite runs in WAL mode with a wait time.
- **macOS paths:** executable names and document paths are read correctly in macOS form as well.
- **Console:** the Solomon link and the broadcast mode were removed, and the workshop view has a link back to the stage view.

## Known limits

- **Not a sandbox.** AI-written tests and build commands run with your own user rights; a git worktree only keeps file changes apart from the original.
- **"Subscription only" is declared, not measured.** `api_key_used: false` means the Director removed the keys from the environment, not that it saw how the CLI billed.
- **Other programs of the same user are not stopped.** They can read `data/solomon-bridge.token`; the session and token stop processes that can only reach the port, and other web pages.
- Even large changes are submitted by the BUILDER as file contents in JSON, so they can hit a CLI's output limit.
- If the mission pauses on a provider quota, resume it manually once the quota resets.
- When the reviewer and HEAD end up on the same CLI, the run continues with a `REDUCED_INDEPENDENCE` mark.
- To limit cumulative delivery in addition to per-milestone checks, set the project’s `delivery.max_files` and `delivery.max_lines`.
- The only past decisions HEAD and the reviewer see are the beginning of the change history file. When there is no such file, or a decision is not written there, a plan that reverses an existing rule can still pass, so read the changes yourself before applying a result.
- A CLI that timed out is avoided within one milestone only. The next milestone starts with the default BUILDER again.
- Runs that finished before these changes have no review record, so applying them is refused. They have to be reviewed again.

## Credits and license

This fork started from v3.1.8 and incorporates selected v3.2.0 safety fixes and the v3.2.2 mission call budget and polish limit. [Upstream's license notice](https://github.com/digilogd-cmd/ai-dev-director/blob/v3.3.1/LICENSE) specifies PolyForm Noncommercial from v3.3.0 onward. This fork retains the MIT base through v3.2.2. The budget checks were developed independently without importing v3.3.x code.

The original is [ai-dev-director](https://github.com/digilogd-cmd/ai-dev-director) v3.1.8 by DAVZD. The stop handling, the separate folder for test run records and a few TRIAD fixes reimplement, for this fork's code, defects and approaches from [PR #1](https://github.com/digilogd-cmd/ai-dev-director/pull/1) of the original repository (edge0303). The changes in this fork were made by HanginIs. What to fix was decided by combining separate code reviews from three AIs: Codex (OpenAI), Antigravity (Google) and Claude (Anthropic). The code changes and tests were done with Claude. The app icon is AI-assisted artwork made for this fork (`macos/Assets/AppIcon.png`).

MIT License. See the `LICENSE` file. The original copyright notice and license text are kept as they are.

## Earlier document

[The README from before this revision](REFERENCE.md) is kept unchanged. It has the Windows instructions and the description written for the original. Where the two differ, this README takes precedence. Design records are in `docs/`.
