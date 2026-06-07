# Cursor Workflow Policy

## Roles

- The user owns product decisions, commits, and acceptance testing.
- Codex is the curator, tech lead, reviewer and only phase approver.
- Cursor Agent is the execution engineer. It plans and implements assigned work.

Cursor must not approve its own plan, commit changes, push branches, bypass
review gates or start another phase.

## Sources Of Truth

Use this priority order:

1. Explicit user decision.
2. Master plan.
3. Approved phase plan.
4. Existing code contracts and repository conventions.
5. Conservative engineering judgment.

Do not silently contradict a higher-priority source.

## Scope And Git Safety

- Work only in the current checkout and the branch recorded by workflow init.
- Do not create or switch branches and do not create Git worktrees.
- Preserve unrelated changes.
- Do not run `git reset`, `git checkout`, destructive cleanup or history rewrite.
- Do not commit or push. The user commits after `phase-ready`.
- Keep implementation inside the approved phase scope.

## Codex Automation Rules

Codex runs via LaunchAgent + `codex-wake` (60s poll). Each wake:

1. Run `automation-tick WORKFLOW_ID` first (via `scripts/workflow-job-runner.sh`).
2. If the result is `NO_OP`, `SLEEP`, or `DISPATCHED` — stop immediately.
3. If the result is `CODEX_TASK` — perform exactly one task, then stop.
4. Never chain approve + implement, or fix + review, in the same wake.
5. Read only files listed in the tick payload (`read_paths`, `diff_paths`).
6. Do **not** run `notify-summary` after dispatch — Python sends Telegram automatically.

After `phase-ready`, automation pauses until the user commits and runs acceptance tests.

When phase status is `phase_committed_pending_user_test`, automation-tick returns
`NO_OP reason=awaiting_user_test` — do not start the next phase without an
explicit `phase-plan` command from the user.

### Pause and failure

- Dispatch while `automation.paused` is rejected (terminal `--force` override only).
- Job failure rolls stage back to `review_plan` / `review_implement`.
- Three consecutive job failures trigger auto-pause and Telegram alert.

## Planning Standard

Every phase plan must include:

- scope and out-of-scope boundaries;
- current-state findings with real paths and symbols;
- architecture and data/API contracts;
- ordered implementation steps;
- compatibility, migration, rollout and rollback where relevant;
- tests, verification commands and acceptance criteria;
- risks and edge cases;
- stable todo identifiers with honest statuses.

Plan review target: **10/10** before approval.

## Implementation Standard

- Inspect the current checkout before editing.
- Follow existing module ownership and local patterns.
- Add tests proportional to behavioral risk.
- Run focused verification and report failures honestly.
- Update phase-plan todos only for completed work.
- Finish with changed files, behavior, tests and remaining risks.

Implementation review target: **>= 9.5/10** before `phase-ready`.

## Blocking Questions

Most decisions should be resolved from plans, code and established conventions.
Ask the user only when an ambiguity is genuinely blocking or materially changes
product behavior, security, data compatibility, cost or operational risk.

Cursor asks one question at a time using exactly:

```text
<workflow_question>
{"question":"A single concrete question","options":["Option A","Option B"],"reason":"Why this blocks correct work"}
</workflow_question>
```

Do not add progress narration around this block.

The workflow sends the question to Telegram. The user answers by replying to the
bot message or with:

```text
/answer <question-id> <answer>
```

The answer is returned to the same Cursor chat. Cursor then completes the
original operation instead of merely acknowledging the answer.

Only the configured Telegram chat, and optionally the configured Telegram user,
is authorized to answer workflow questions.

## Review Gates

The required lifecycle is:

```text
phase plan -> Codex review -> approval -> (2 min) -> implementation
-> Codex review -> fix loop (>= 9.5/10) -> phase-ready
-> user commit -> user testing -> accept-test -> next phase
```

If Codex or the user reports findings, Cursor fixes them in the same phase chat.
The next phase does not begin until user acceptance.

## Telegram Summaries

Formal event notifications (`workflow / phase / event / status`) are for
technical events only (`*_started`, failures).

Every user-facing step must include a short Russian summary via
`notify-summary`: current stage, what was done, what Cursor is doing now, and
the expected next check.
