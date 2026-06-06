# Cursor Workflow Heartbeat

Create a heartbeat attached to this Codex thread with a five-minute interval and
the following prompt:

```text
Process the Cursor workflow in /Users/yasenenko/Documents/issist.

Use only:
`/Users/yasenenko/Documents/issist/.codex-workflow/workflow --project /Users/yasenenko/Documents/issist`

First run `telegram-poll`, then `next-event --claim`.

If the result is `NO_EVENTS`, finish without notifying the user and without
reading project files.

For `phase_plan_ready`, inspect workflow status, policy, master plan and phase
plan in the current checkout. Review strictly. If material gaps exist, run
`revise-plan`; otherwise run `approve-plan`, then `implement`.

For `implementation_ready_for_review`, inspect the approved plan, Git diff and
relevant tests. If findings exist, run `fix`; otherwise run `commit-phase` and
notify the user that the commit is ready for acceptance testing.

For `user_answer_received`, continue from the recorded answer.
For `input_required` without Telegram, notify the user with the exact question.
For `*_failed`, inspect details/logs and report the cause.

After successful handling, always run `ack-event EVENT_ID`.

Never run `accept-test`, never start another phase without user confirmation,
and never switch branches or create a Git worktree.
```
