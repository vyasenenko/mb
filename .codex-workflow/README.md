# Local Codex / Cursor Workflow

This ignored folder contains all workflow infrastructure for this project.

## Contents

```text
workflow                    launcher
bin/                        Cursor wrapper and orchestrator
docs/CURSOR_WORKFLOW_POLICY.md
HEARTBEAT_PROMPT.md
.cursor-workflow.env        Telegram secrets
state/                      events, logs and Cursor responses
```

The project itself contains only master plans, `.cursor/plans/`, application
code and reviewed phase commits.

## Commands

Run from the project root:

```bash
.codex-workflow/workflow project-info
.codex-workflow/workflow telegram-poll

.codex-workflow/workflow init feature-x FEATURE_X_MASTER_PLAN.md

.codex-workflow/workflow phase-plan \
  feature-x phase-01 "Foundation" \
  "Implement the first phase of the master plan"

.codex-workflow/workflow status feature-x
```

The master plan must be tracked and committed before `init`.
The entire Git worktree must also be clean. Workflow execution stays in the
current branch and current checkout; it does not create branches or worktrees.

## Telegram

Configure `.codex-workflow/.cursor-workflow.env`:

```env
CURSOR_WORKFLOW_TELEGRAM_BOT_TOKEN=
CURSOR_WORKFLOW_TELEGRAM_CHAT_ID=
CURSOR_WORKFLOW_TELEGRAM_USER_ID=
```

Use a dedicated bot without a webhook.

## Lifecycle

```text
clean current branch -> master plan -> phase plan -> Codex review
-> implementation -> Codex review
-> phase commit -> user testing -> acceptance -> next phase
```

Cursor never approves or commits its own work. Codex never accepts user testing.
