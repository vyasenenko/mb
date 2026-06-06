# Cursor Workflow Policy

## Roles

- The user owns product decisions and acceptance testing.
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
- Do not commit or push. Codex creates reviewed phase commits.
- Keep implementation inside the approved phase scope.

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

## Implementation Standard

- Inspect the current checkout before editing.
- Follow existing module ownership and local patterns.
- Add tests proportional to behavioral risk.
- Run focused verification and report failures honestly.
- Update phase-plan todos only for completed work.
- Finish with changed files, behavior, tests and remaining risks.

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
phase plan -> Codex review -> approval -> implementation -> Codex review
-> phase commit -> user testing -> acceptance
```

If Codex or the user reports findings, Cursor fixes them in the same phase chat.
The next phase does not begin until user acceptance.
