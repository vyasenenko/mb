# Cursor Workflow Heartbeat

Python **creates and updates Codex thread automation automatically** when
you dispatch Cursor jobs (`fix`, `implement`, `phase-plan`, `revise-plan`) or
when Cursor finishes a background job.

Configure in `.codex-workflow/.cursor-workflow.env`:

```env
CURSOR_WORKFLOW_CODEX_THREAD_ID=<your-codex-thread-uuid>
```

Find the thread ID in Codex Desktop (thread details) or in
`~/.codex/sessions/**/rollout-*.jsonl` filename.

Manual one-time setup (required once per machine):

```bash
.codex-workflow/workflow install-codex-automation pickup-platform
.codex-workflow/workflow automation-doctor pickup-platform
.codex-workflow/workflow install-codex-wake-launchagent pickup-platform
```

1. **Pin the Codex workflow thread** in Codex Desktop (Pin chat). Heartbeat
   automations often do not run on unpinned threads — this is a known Codex bug.
2. **Codex Desktop must stay open** with *Prevent sleep while running* enabled
   (Settings → Desktop).
3. **Symlink** `~/.codex/automations/pickup-platform-automation` → project copy.
4. **LaunchAgent fallback** (recommended): `install-codex-wake-launchagent` runs
   `codex exec resume` every 60s when the workflow is due. This works even when
   Codex Desktop heartbeat scheduler is stuck.

### Create heartbeat in Codex UI (most reliable first setup)

Open the workflow thread in Codex Desktop, pin it, then ask:

```text
Create a thread heartbeat automation every 3 minutes attached to this thread.
Prompt: run automation-tick pickup-platform first, obey stop_immediately in JSON.
Use workspace /Users/yasenenko/Documents/MB.
```

Or paste the heartbeat block below when Codex drafts the automation.

Python still syncs `automation.toml` and `codex-dev.db` on each dispatch, but
Codex Desktop owns the scheduler — file writes alone are not enough.

## Heartbeat prompt (also embedded in automation.toml)

Create a **thread automation** only if auto-sync is unavailable. Otherwise rely on
Python sync after each dispatch and job completion.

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

Automation (automatic — do NOT pass --advance-stage or automation-advance):
- fix / implement / plan / revise-plan → Python sets wait stage + Codex wake (5 or 2 min)
- When Cursor finishes → Python sends Telegram "Cursor завершил…" and schedules review

Telegram:
Python sends summaries automatically on dispatch, job completion, and stage changes.
Optional: notify-summary for extra detail after your review decision.

CODEX_TASK rules (one task per wake, never chain):

bootstrap:
- Verify master plan exists.
- If phase planning not started, run phase-plan for the active phase.
- STOP

review_plan:
- Read only read_paths from the tick payload.
- Score plan 0–10.
- If < 10: revise-plan with concrete feedback → STOP
- If 10: approve-plan → STOP

review_implement:
- Read only read_paths and diff_paths from the tick payload.
- Score implementation 0–10 against threshold in payload.
- If < threshold: fix with concrete feedback → STOP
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
