# Local Codex / Cursor Workflow

This ignored folder contains all workflow infrastructure for this project.

## Contents

```text
workflow                    launcher (dev/terminal)
scripts/workflow-job-runner.sh   tracked launcher (LaunchAgent + user session jobs)
bin/                        Cursor wrapper and orchestrator
docs/CURSOR_WORKFLOW_POLICY.md
HEARTBEAT_PROMPT.md         optional manual Codex heartbeat
.cursor-workflow.env        secrets + CURSOR_WORKFLOW_CODEX_THREAD_ID
state/                      workflow state, logs and Cursor responses
```

The project itself contains only master plans, `.cursor/plans/`, application
code and user commits.

## Quick start

Run from the project root:

```bash
.codex-workflow/workflow project-info
.codex-workflow/workflow init pickup-platform MASTER_PLAN.md

.codex-workflow/workflow phase-plan \
  pickup-platform phase-01 "Foundation" \
  "Plan the first phase from the master plan"

.codex-workflow/workflow status pickup-platform
```

Copy `.cursor-workflow.env.example` to `.cursor-workflow.env` and set
`CURSOR_WORKFLOW_CODEX_THREAD_ID` (never remove once configured).

## Scheduler (LaunchAgent only)

Primary scheduler — no Codex Desktop heartbeat symlink required:

```bash
.codex-workflow/workflow install-scheduler pickup-platform
.codex-workflow/workflow automation-doctor pickup-platform
.codex-workflow/workflow automation-resume pickup-platform
```

LaunchAgent runs `scripts/workflow-job-runner.sh` every 60s (tracked path,
outside gitignored `.codex-workflow/` for macOS TCC).

## Token-efficient automation

Each wake runs one orchestrator tick:

```bash
scripts/workflow-job-runner.sh automation-tick pickup-platform
```

The tick returns JSON:

| action | Meaning |
|--------|---------|
| `NO_OP` | Paused or done — Codex stops immediately |
| `SLEEP` | Waiting for Cursor or schedule — Codex stops immediately |
| `DISPATCHED` | Python started Cursor — Codex stops immediately |
| `CODEX_TASK` | Codex performs one review/dispatch task, then stops |

After dispatching `fix`, `implement`, `phase-plan`, or `revise-plan`, Codex
must reply only `dispatched` and END. Do **not** run `notify-summary` in the
same wake — Python sends Telegram automatically.

### Automation commands

```bash
.codex-workflow/workflow automation-tick pickup-platform
.codex-workflow/workflow automation-pause pickup-platform --reason "manual"
.codex-workflow/workflow automation-resume pickup-platform
.codex-workflow/workflow reconcile pickup-platform
.codex-workflow/workflow migrate-automation pickup-platform
.codex-workflow/workflow smoke-test pickup-platform

.codex-workflow/workflow phase-ready pickup-platform phase-01 \
  --score 9.6 --summary "Реализация готова к вашему review и commit."
```

### Lifecycle (automation stages)

```text
bootstrap -> wait_cursor_plan -> review_plan -> cooldown_after_approve
-> start_implement -> wait_cursor_implement -> review_implement
-> wait_cursor_fix (loop until score >= 9.5) -> phase_done (automation paused)
```

### Cursor jobs in user session

`fix` / `implement` from Codex wake dispatch Cursor via **launchctl asuser**
(or osascript fallback) into the user GUI session — never via in-process Popen
on macOS (that causes Keychain `-50` from Codex/Cursor sandbox).

Set `CURSOR_WORKFLOW_JOB_LAUNCHER=local` to use plain `Popen` (dev/CI only).

### Failure recovery

- Job failure rolls automation stage back to `review_*` automatically.
- After 3 consecutive failures → auto-pause + Telegram alert.
- Dispatch while paused is rejected (use `--force` from terminal for manual override).

## Release checklist (manual E2E, ~15 min)

1. `workflow install-scheduler pickup-platform`
2. `workflow automation-doctor pickup-platform` → `healthy: true`
3. `workflow codex-wake pickup-platform --force` → tick JSON
4. Codex wake dispatches `fix` → `DISPATCHED` → Cursor log OK (no Keychain -50)
5. Job complete → Telegram → next wake → review
6. `tail -f .codex-workflow/state/*/pickup-platform/codex-wake/launchagent.log`

## Daily ops

```bash
make workflow-doctor
```

Troubleshooting logs:

```bash
tail -f .codex-workflow/state/*/pickup-platform/codex-wake/launchagent.log
tail -f .codex-workflow/state/*/pickup-platform/phases/phase-*/fix-*.log
```

## Deprecated

- `install-codex-automation` symlink + Codex Desktop heartbeat (optional manual only)
- `sync_codex_automation` toml/sqlite (set `CURSOR_WORKFLOW_LEGACY_CODEX_SYNC=1` to re-enable)
- Running `fix` directly inside Codex sandbox without user-session dispatch
