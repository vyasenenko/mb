# Local Codex / Cursor Workflow

This ignored folder contains all workflow infrastructure for this project.

## Contents

```text
workflow                    launcher
bin/                        Cursor wrapper and orchestrator
docs/CURSOR_WORKFLOW_POLICY.md
HEARTBEAT_PROMPT.md         Codex thread automation prompt
.cursor-workflow.env        Telegram secrets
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

The master plan must be tracked and committed before `init`.
The entire Git worktree must also be clean. Workflow execution stays in the
current branch and current checkout; it does not create branches or worktrees.

## Token-efficient automation

Codex runs as a **thread automation** (2-minute interval). See
[`HEARTBEAT_PROMPT.md`](HEARTBEAT_PROMPT.md).

Each wake runs one orchestrator tick:

```bash
.codex-workflow/workflow automation-tick pickup-platform
```

The tick returns JSON:

| action | Meaning |
|--------|---------|
| `NO_OP` | Paused or done — Codex stops immediately |
| `SLEEP` | Waiting for Cursor or schedule — Codex stops immediately |
| `DISPATCHED` | Python started Cursor — Codex stops immediately |
| `CODEX_TASK` | Codex performs one review/dispatch task, then stops |

### Automation commands

```bash
.codex-workflow/workflow automation-tick pickup-platform
.codex-workflow/workflow automation-advance pickup-platform \
  --stage wait_cursor_plan --wake-minutes 2
.codex-workflow/workflow automation-pause pickup-platform --reason "manual"
.codex-workflow/workflow automation-resume pickup-platform

.codex-workflow/workflow notify-summary pickup-platform phase-01 \
  "Стадия: review. Cursor планирует фазу 01."

.codex-workflow/workflow phase-ready pickup-platform phase-01 \
  --score 9.6 --summary "Реализация готова к вашему review и commit."
```

### Lifecycle (automation stages)

```text
bootstrap -> wait_cursor_plan -> review_plan -> cooldown_after_approve
-> start_implement -> wait_cursor_implement -> review_implement
-> wait_cursor_fix (loop until score >= 9.5) -> phase_done (automation paused)
```

- Plan review loop: wake every **2 minutes**
- Implementation/fix loop: wake every **5 minutes**
- `phase-ready` marks the phase complete **without auto-commit**
- User commits and runs `accept-test` manually

### Legacy migration

If a workflow was created with isolated worktrees:

```bash
.codex-workflow/workflow migrate-to-current-branch pickup-platform
.codex-workflow/workflow events-purge-stale pickup-platform
```

## Telegram

Configure `.codex-workflow/.cursor-workflow.env`:

```env
CURSOR_WORKFLOW_TELEGRAM_BOT_TOKEN=
CURSOR_WORKFLOW_TELEGRAM_CHAT_ID=
CURSOR_WORKFLOW_TELEGRAM_USER_ID=
```

Use a dedicated bot without a webhook. User-facing updates use
`notify-summary` (Russian summary from Codex). Technical `*_started` events
stay minimal.

## Roles

Cursor never approves or commits its own work. Codex never accepts user testing.
Codex does one task per automation wake, then stops generation.
