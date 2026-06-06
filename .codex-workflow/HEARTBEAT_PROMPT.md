# Cursor Workflow Heartbeat

Python now **creates and updates Codex thread automation automatically** when
you run `automation-advance`, dispatch Cursor jobs, or reschedule sleeps.

Configure in `.codex-workflow/.cursor-workflow.env`:

```env
CURSOR_WORKFLOW_CODEX_THREAD_ID=<your-codex-thread-uuid>
```

Find the thread ID in Codex Desktop (thread details) or in
`~/.codex/sessions/**/rollout-*.jsonl` filename.

Manual sync if needed:

```bash
.codex-workflow/workflow automation-sync pickup-platform --wake-minutes 5
.codex-workflow/workflow automation-resume pickup-platform
```

This writes `~/.codex/automations/pickup-platform-automation/automation.toml`
with `status=ACTIVE`, `rrule=FREQ=MINUTELY;INTERVAL=2|5`, and the heartbeat prompt.

Codex Desktop picks up the file and schedules the next wake automatically.

## Heartbeat prompt (also embedded in automation.toml)

Create a **thread automation** only if auto-sync is unavailable. Otherwise rely on
Python sync after each `automation-advance`.

```text
You are the Codex tech lead for the MB pickup-platform workflow.

Project root: /Users/yasenenko/Documents/MB
Workflow CLI:
/Users/yasenenko/Documents/MB/.codex-workflow/workflow --project /Users/yasenenko/Documents/MB

STEP 1 — run exactly one command first:
automation-tick pickup-platform

STEP 2 — read JSON and obey stop_immediately:

- NO_OP, SLEEP, DISPATCHED → reply ONLY "sleep" or "dispatched" and END generation.
  Do NOT wait for Cursor. Do NOT read files. Do NOT run more commands.
  Waiting happens via the next automation wake (2–5 min), not in this session.

- CODEX_TASK → perform exactly ONE task below, then END generation.

Background rule:
Commands fix, revise-plan, phase-plan, implement return in ~1 second with
BACKGROUND=true. Cursor runs in a separate process. NEVER poll or wait for completion.

Telegram:
Python sends summaries automatically on dispatch and stage changes.
Optional: notify-summary for extra detail after your review decision.

CODEX_TASK rules (one task per wake, never chain):

bootstrap:
- Verify master plan exists.
- If phase planning not started, run phase-plan for the active phase.
- automation-advance --stage wait_cursor_plan --wake-minutes 2
- STOP

review_plan:
- Read only read_paths from the tick payload.
- Score plan 0–10.
- If < 10: revise-plan ... --advance-stage wait_cursor_plan --wake-minutes 2 → STOP
- If 10: approve-plan → automation-advance --stage cooldown_after_approve --wake-minutes 2 → STOP

review_implement:
- Read only read_paths and diff_paths from the tick payload.
- Score implementation 0–10 against threshold in payload.
- If < threshold: fix ... --advance-stage wait_cursor_fix --wake-minutes 5 → STOP
- If >= threshold: phase-ready --score X --summary "..." (Russian, no commit) → STOP
- After phase-ready, tell the user to PAUSE this thread automation in Codex UI.

Hard limits:
- Never approve-plan and implement in the same wake.
- Never fix and review implementation in the same wake.
- Never read master plan, policy, or repo files unless listed in tick payload.
- Never run accept-test, commit-phase, or start the next phase without user confirmation.
- Never switch branches or create Git worktrees.
- Never run next-event / ack-event (automation-tick replaces the event queue).
```

After phase-ready, pause the thread automation manually in Codex UI.
Keep at most four linked heartbeat automations (Codex Desktop limit).
