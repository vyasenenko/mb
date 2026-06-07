# Cursor Workflow Heartbeat

**Primary scheduler: LaunchAgent + `codex-wake`** (not Codex Desktop heartbeat).

```bash
.codex-workflow/workflow install-scheduler pickup-platform
.codex-workflow/workflow automation-doctor pickup-platform
```

Configure in `.codex-workflow/.cursor-workflow.env`:

```env
CURSOR_WORKFLOW_CODEX_THREAD_ID=<your-codex-thread-uuid>
```

Find the thread ID in Codex Desktop (thread details) or in
`~/.codex/sessions/**/rollout-*.jsonl` filename.

**NEVER remove `CURSOR_WORKFLOW_CODEX_THREAD_ID` once configured.**

## How it works

1. LaunchAgent every 60s runs `scripts/workflow-job-runner.sh codex-wake WORKFLOW_ID`
2. `codex-wake` calls `codex exec resume THREAD_ID` with a one-shot prompt
3. Codex runs `automation-tick` and obeys JSON `stop_immediately`
4. On dispatch, Cursor jobs run in the **user GUI session** (Keychain access)

Requirements:

- **Codex Desktop must stay open** with *Prevent sleep while running* enabled
- Tracked launcher at `scripts/workflow-job-runner.sh` (not gitignored `.codex-workflow/workflow`)

## Optional: Codex Desktop heartbeat (deprecated)

Symlink heartbeat (`install-codex-automation`) is deprecated. Known macOS bugs
can leave the Desktop scheduler stuck. Use LaunchAgent only unless debugging.

If you still want a manual heartbeat in Codex UI:

1. Pin the workflow thread in Codex Desktop
2. Create a thread automation every 3 minutes with the prompt below

Python no longer writes toml/sqlite by default (`CURSOR_WORKFLOW_LEGACY_CODEX_SYNC=1`
to re-enable).

## Heartbeat prompt

```text
You are the Codex tech lead for the pickup-platform workflow.

STEP 1 — run exactly one command first:
CURSOR_WORKFLOW_HOME=/path/to/.codex-workflow \
CURSOR_WORKFLOW_PROJECT=/path/to/MB \
/path/to/MB/scripts/workflow-job-runner.sh automation-tick pickup-platform

Read JSON and obey stop_immediately:
- NO_OP, SLEEP, DISPATCHED -> reply only sleep or dispatched and END.
- CODEX_TASK -> perform exactly ONE task from payload instructions, then END.

Dispatch rule (mandatory): after fix/revise-plan/implement/phase-plan the CLI
prints {"action":"DISPATCHED","stop_immediately":true}. Reply ONLY dispatched
and END. Do NOT run notify-summary, automation-tick, or status in same wake.
Python sends Telegram automatically.
```

## Troubleshooting

```bash
.codex-workflow/workflow health pickup-platform
.codex-workflow/workflow reconcile pickup-platform
.codex-workflow/workflow migrate-automation pickup-platform
tail -f .codex-workflow/state/*/pickup-platform/codex-wake/launchagent.log
```

If LaunchAgent shows `Operation not permitted`, reinstall with
`install-scheduler` (uses tracked `scripts/workflow-job-runner.sh`).

If Cursor jobs fail with `SecItemCopyMatching -50`, ensure jobs dispatch via
user session (default on macOS). Do not run `fix` via raw Codex sandbox exec.
