#!/usr/bin/env python3
"""Codex-led, asynchronous development workflow for Cursor Agent."""

from __future__ import annotations

import argparse
import fcntl
import hashlib
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any


VALID_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
QUESTION_PATTERN = re.compile(
    r"<workflow_question>\s*(\{.*?\})\s*</workflow_question>",
    re.DOTALL,
)
PLAN_REVIEW = "plan_pending_review"
PLAN_APPROVED = "plan_approved"
IMPLEMENTATION_REVIEW = "implementation_pending_review"
USER_TEST = "phase_committed_pending_user_test"
PHASE_READY = "phase_ready_for_user"
COMPLETED = "completed"

SCHEMA_VERSION = 4

AUTOMATION_STAGES = frozenset(
    {
        "bootstrap",
        "wait_cursor_plan",
        "review_plan",
        "cooldown_after_approve",
        "start_implement",
        "wait_cursor_implement",
        "review_implement",
        "wait_cursor_fix",
        "phase_done",
    }
)

CURSOR_RUNNING_STATUSES = frozenset(
    {
        "planning",
        "plan_revising",
        "implementing",
        "implementation_fixing",
        "answering_question",
    }
)

# Actionable workflow events get rich summaries from Codex via notify-summary.
EVENTS_WITHOUT_AUTO_NOTIFY = frozenset(
    {
        "phase_plan_ready",
        "implementation_ready_for_review",
        "plan_started",
        "revise-plan_started",
        "implement_started",
        "fix_started",
        "answer_started",
    }
)

CURSOR_ACTION_LABELS = {
    "plan": "планирование фазы",
    "revise-plan": "доработка плана",
    "implement": "реализация",
    "fix": "исправление по review",
    "answer": "ответ на вопрос",
}

# wait stage + poll interval while Cursor runs in background
DISPATCH_AUTOMATION: dict[str, tuple[str, int]] = {
    "plan": ("wait_cursor_plan", 2),
    "revise-plan": ("wait_cursor_plan", 2),
    "implement": ("wait_cursor_implement", 5),
    "fix": ("wait_cursor_fix", 5),
}

# Codex review stage + wake delay after Cursor finishes
COMPLETION_AUTOMATION: dict[str, tuple[str, int]] = {
    "plan": ("review_plan", 2),
    "revise-plan": ("review_plan", 2),
    "implement": ("review_implement", 3),
    "fix": ("review_implement", 3),
}

TICK_REASON_LABELS = {
    "cursor_job_active": "Cursor выполняет задачу в фоне",
    "cursor_planning": "Cursor планирует фазу",
    "cursor_implementing": "Cursor реализует фазу",
    "cursor_fixing": "Cursor исправляет замечания",
    "waiting_for_plan": "ожидание плана от Cursor",
    "waiting_for_implementation": "ожидание реализации от Cursor",
    "waiting_for_fix": "ожидание исправлений от Cursor",
}

DISPATCH_STOP_RULE = (
    "Dispatch rule (mandatory): fix, revise-plan, implement, and phase-plan print JSON "
    'with "action":"DISPATCHED" and "stop_immediately":true. '
    'Reply ONLY with the single word dispatched and END generation immediately. '
    "Do NOT run notify-summary, automation-tick, status, or any other command in the "
    "same wake. Do NOT read files after dispatch. Do NOT wait for Cursor. "
    "Python sends Telegram automatically."
)

CURSOR_DISPATCH_COMMANDS = frozenset({"plan", "revise-plan", "implement", "fix"})

CIRCUIT_BREAKER_THRESHOLD = 3

JOB_FAIL_AUTOMATION_STAGE: dict[str, str] = {
    "fix": "review_implement",
    "implement": "review_implement",
    "revise-plan": "review_plan",
    "plan": "bootstrap",
}

FEEDBACK_FLAG_PATTERN = re.compile(
    r"--(?:advance-stage|wake-minutes)\s+\S+"
)


def now() -> datetime:
    return datetime.now(timezone.utc)


def now_iso() -> str:
    return now().isoformat()


def die(message: str) -> None:
    print(f"cursor_workflow: {message}", file=sys.stderr)
    raise SystemExit(1)


def log_workflow_event(event: str, **fields: Any) -> None:
    payload = {"event": event, **fields}
    print(f"WORKFLOW_EVENT {json.dumps(payload, ensure_ascii=False)}")


def validate_workflow_env(*required: str) -> None:
    missing = [
        key for key in required if not os.environ.get(key, "").strip()
    ]
    if missing:
        die(f"missing required env: {', '.join(missing)}")


def sanitize_codex_feedback(text: str) -> str:
    cleaned = FEEDBACK_FLAG_PATTERN.sub("", text)
    return " ".join(cleaned.split())


def job_fail_automation_stage(action: str) -> str:
    return JOB_FAIL_AUTOMATION_STAGE.get(action, "bootstrap")


def ensure_dispatch_allowed(state: dict[str, Any], *, force: bool = False) -> None:
    if force:
        return
    automation = state.get("automation") or {}
    if automation.get("paused"):
        reason = automation.get("pause_reason") or "paused"
        die(f"automation is paused: {reason}")


def tracked_job_runner_path() -> Path:
    path = ROOT / "scripts" / "workflow-job-runner.sh"
    if not path.is_file():
        die(f"tracked job runner is missing: {path}")
    return path


def codex_wake_lock_path(workflow_id: str) -> Path:
    path = STATE_ROOT / workflow_id / "codex-wake" / "codex-wake.lock"
    path.parent.mkdir(parents=True, exist_ok=True)
    return path


def acquire_codex_wake_lock(workflow_id: str) -> tuple[Any | None, bool]:
    lock_path = codex_wake_lock_path(workflow_id)
    handle = lock_path.open("a+", encoding="utf-8")
    try:
        fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        handle.close()
        return None, False
    handle.seek(0)
    handle.write(str(os.getpid()))
    handle.truncate()
    handle.flush()
    return handle, True


def release_codex_wake_lock(handle: Any | None) -> None:
    if handle is None:
        return
    try:
        fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
        handle.close()
    except OSError:
        pass


def write_feedback_file(
    state: dict[str, Any], phase_id: str, action: str, feedback: str
) -> Path:
    path = artifact_dir(state["workflow_id"], phase_id) / f"feedback-{action}.txt"
    path.write_text(feedback, encoding="utf-8")
    return path


def running_in_restricted_parent() -> bool:
    if os.environ.get("CURSOR_WORKFLOW_IN_SANDBOX", "").strip() == "1":
        return True
    if os.environ.get("CURSOR_AGENT"):
        return True
    if os.environ.get("CODEX_SANDBOX") or os.environ.get("CODEX_IN_SANDBOX"):
        return True
    return False


def job_python_executable() -> str:
    for candidate in (
        shutil.which("python3"),
        "/opt/homebrew/bin/python3",
        "/usr/local/bin/python3",
        "/usr/bin/python3",
    ):
        if candidate and Path(candidate).is_file():
            return candidate
    return sys.executable


def write_job_wrapper_script(
    *,
    log_path: Path,
    pid_file: Path,
    command: list[str],
    env: dict[str, str],
) -> Path:
    exports = "\n".join(
        f"export {key}={shlex.quote(value)}"
        for key, value in sorted(env.items())
        if key.startswith("CURSOR_WORKFLOW_")
        or key in {"PATH", "HOME", "CODEX_HOME", "CODEX_CLI"}
    )
    cmd = " ".join(shlex.quote(part) for part in command)
    wrapper = (
        Path(tempfile.gettempdir())
        / f"cursor-workflow-job-{os.getpid()}-{time.time_ns()}.sh"
    )
    wrapper.write_text(
        "#!/bin/bash\n"
        f"trap 'rm -f {shlex.quote(str(wrapper))}' EXIT\n"
        f"echo $$ > {shlex.quote(str(pid_file))}\n"
        f"exec >> {shlex.quote(str(log_path))} 2>&1\n"
        f"echo \"WORKFLOW_EVENT job_wrapper_start pid=$$ log={log_path}\"\n"
        f"{exports}\n"
        f"cd {shlex.quote(str(ROOT))}\n"
        f"exec {cmd}\n",
        encoding="utf-8",
    )
    wrapper.chmod(0o755)
    return wrapper


def dispatch_job_via_launchctl_asuser(wrapper: Path) -> bool:
    uid = os.getuid()
    shell_cmd = f"nohup {shlex.quote(str(wrapper))} > /dev/null 2>&1 &"
    result = subprocess.run(
        ["launchctl", "asuser", str(uid), "/bin/bash", "-lc", shell_cmd],
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode != 0:
        log_workflow_event(
            "job_launch_asuser_failed",
            detail=result.stderr.strip() or result.stdout.strip(),
        )
        return False
    return True


def dispatch_job_via_osascript(wrapper: Path) -> bool:
    applescript = (
        f'do shell script "nohup {shlex.quote(str(wrapper))} > /dev/null 2>&1 &"'
    )
    result = subprocess.run(
        ["osascript", "-e", applescript],
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode != 0:
        log_workflow_event(
            "job_launch_osascript_failed",
            detail=result.stderr.strip() or result.stdout.strip(),
        )
        return False
    return True


def dispatch_job_in_user_session(
    *,
    workflow_id: str,
    phase_id: str,
    action: str,
    log_path: Path,
    feedback_file: Path | None,
) -> int:
    command = [
        job_python_executable(),
        str(SCRIPT_PATH),
        "_run-job",
        workflow_id,
        phase_id,
        action,
    ]
    if feedback_file is not None:
        command.extend(["--feedback-file", str(feedback_file)])

    env = os.environ.copy()
    env.setdefault("CURSOR_WORKFLOW_HOME", str(WORKFLOW_HOME))
    env.setdefault("CURSOR_WORKFLOW_PROJECT", str(ROOT))
    launcher = env.get("CURSOR_WORKFLOW_JOB_LAUNCHER", "auto").strip().lower()
    pid_file = log_path.with_suffix(".pid")
    if pid_file.exists():
        pid_file.unlink()

    if launcher == "local" or sys.platform != "darwin":
        log_handle = log_path.open("ab")
        process = subprocess.Popen(
            command,
            cwd=ROOT,
            stdin=subprocess.DEVNULL,
            stdout=log_handle,
            stderr=subprocess.STDOUT,
            start_new_session=True,
            env=env,
        )
        log_handle.close()
        return process.pid

    wrapper = write_job_wrapper_script(
        log_path=log_path,
        pid_file=pid_file,
        command=command,
        env=env,
    )
    launched = dispatch_job_via_launchctl_asuser(wrapper)
    if not launched:
        launched = dispatch_job_via_osascript(wrapper)

    if not launched:
        die(
            "failed to dispatch Cursor job into user session "
            "(launchctl asuser and osascript both failed). "
            "Run fix from Terminal: "
            f".codex-workflow/workflow fix {workflow_id} {phase_id} \"...\""
        )

    for _ in range(100):
        if pid_file.is_file():
            try:
                return int(pid_file.read_text(encoding="utf-8").strip())
            except ValueError:
                pass
        time.sleep(0.05)
    die("background job did not publish PID file after user-session dispatch")
    return 0  # unreachable


def automation_after_job_failed(
    state: dict[str, Any], phase_id: str, action: str, error: str
) -> None:
    automation = ensure_automation(state)
    fail_stage = job_fail_automation_stage(action)
    automation["stage"] = fail_stage
    failures = int(automation.get("consecutive_job_failures") or 0) + 1
    automation["consecutive_job_failures"] = failures
    automation["last_failure"] = error
    automation["last_failure_at"] = now_iso()
    save_state(state)
    notify_job_failed(state, phase_id, action, error)
    if failures >= CIRCUIT_BREAKER_THRESHOLD:
        automation["paused"] = True
        automation["pause_reason"] = (
            f"circuit_breaker:{failures}_consecutive_{action}_failures"
        )
        save_state(state)
        notify_telegram(
            format_summary_message(
                state,
                phase_id,
                f"Automation auto-paused after {failures} consecutive "
                f"{action} failures.\nReason: {error}\n"
                "Run: workflow automation-resume after fixing the issue.",
            )
        )
        log_workflow_event(
            "circuit_breaker_tripped",
            workflow_id=state["workflow_id"],
            phase_id=phase_id,
            action=action,
            failures=failures,
        )


def reset_job_failure_counter(state: dict[str, Any]) -> None:
    automation = ensure_automation(state)
    if automation.get("consecutive_job_failures"):
        automation["consecutive_job_failures"] = 0
        automation.pop("last_failure", None)
        automation.pop("last_failure_at", None)
        save_state(state)


def dispatch_cursor_job(
    state: dict[str, Any],
    phase_id: str,
    action: str,
    *,
    feedback: str | None = None,
    force: bool = False,
) -> int:
    ensure_dispatch_allowed(state, force=force)
    phase = get_phase(state, phase_id)
    job_path = artifact_dir(state["workflow_id"], phase_id) / "active-job.json"
    if job_path.exists():
        die(f"phase already has an active job: {job_path}")
    if not phase.get("chat_id"):
        die(f"phase {phase_id} has no chat_id")

    previous_status = phase["status"]
    running_status = {
        "plan": "planning",
        "revise-plan": "plan_revising",
        "implement": "implementing",
        "fix": "implementation_fixing",
        "answer": "answering_question",
    }[action]
    baseline = fingerprint(workspace(state))
    feedback_file: Path | None = None
    if feedback:
        feedback = sanitize_codex_feedback(feedback)
        feedback_file = write_feedback_file(state, phase_id, action, feedback)

    phase["status"] = running_status
    phase["active_job"] = {
        "action": action,
        "phase_id": phase_id,
        "started_at": now_iso(),
        "baseline_fingerprint": baseline,
    }
    save_state(state)

    log_path = artifact_dir(state["workflow_id"], phase_id) / (
        f"{action}-{now().strftime('%Y%m%dT%H%M%SZ')}.log"
    )
    try:
        pid = dispatch_job_in_user_session(
            workflow_id=state["workflow_id"],
            phase_id=phase_id,
            action=action,
            log_path=log_path,
            feedback_file=feedback_file,
        )
    except Exception as exc:
        phase["status"] = previous_status
        phase.pop("active_job", None)
        save_state(state)
        notify_telegram(
            format_summary_message(
                state,
                phase_id,
                f"Failed to dispatch Cursor job ({action}): {exc}",
            )
        )
        die(str(exc))

    job = {
        "pid": pid,
        "action": action,
        "phase_id": phase_id,
        "started_at": now_iso(),
        "log": str(log_path),
        "baseline_fingerprint": baseline,
    }
    if feedback_file is not None:
        job["feedback_file"] = str(feedback_file)
    job_path.write_text(
        json.dumps(job, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    automation_after_job_started(state, phase_id, action)
    emit_event(
        state,
        f"{action}_started",
        phase_id=phase_id,
        details={"pid": pid, "log": str(log_path)},
        actionable=False,
        notify=False,
    )
    wake_minutes = state.get("automation", {}).get("wake_interval_minutes", 2)
    if action in {"implement", "fix"}:
        wake_minutes = 5
    elif action in {"plan", "revise-plan"}:
        wake_minutes = 2
    notify_cursor_dispatch(
        state,
        phase_id,
        action,
        wake_minutes=wake_minutes,
        log_path=str(log_path),
        pid=pid,
    )
    log_workflow_event(
        f"{action}_started",
        workflow_id=state["workflow_id"],
        phase_id=phase_id,
        pid=pid,
        background=True,
    )
    return pid


def emit_cursor_dispatch_response(
    state: dict[str, Any], phase_id: str, command: str
) -> None:
    payload = {
        "action": "DISPATCHED",
        "command": command,
        "workflow_id": state["workflow_id"],
        "phase_id": phase_id,
        "stop_immediately": True,
        "background": True,
        "reply": "dispatched",
    }
    print(json.dumps(payload, ensure_ascii=False))
    print("BACKGROUND=true stop_immediately=true")


def git_root() -> Path:
    project = os.environ.get("CURSOR_WORKFLOW_PROJECT", "").strip()
    cwd = Path(project).expanduser().resolve() if project else Path.cwd()
    result = subprocess.run(
        ["git", "rev-parse", "--show-toplevel"],
        cwd=cwd,
        check=False,
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        die("run this command inside the main git repository")
    return Path(result.stdout.strip()).resolve()


ROOT = git_root()
SCRIPT_PATH = Path(__file__).resolve()
DEFAULT_HOME = SCRIPT_PATH.parent.parent
WORKFLOW_HOME = Path(
    os.environ.get("CURSOR_WORKFLOW_HOME", str(DEFAULT_HOME))
).expanduser().resolve()
PROJECT_KEY = (
    re.sub(r"[^A-Za-z0-9._-]+", "-", ROOT.name).strip("-")
    + "-"
    + hashlib.sha256(str(ROOT).encode()).hexdigest()[:10]
)
STATE_ROOT = WORKFLOW_HOME / "state" / PROJECT_KEY
CODEX_HOME = Path(
    os.environ.get("CURSOR_WORKFLOW_CODEX_HOME", str(Path.home() / ".codex"))
).expanduser().resolve()


def load_local_env() -> None:
    paths = [
        WORKFLOW_HOME / ".cursor-workflow.env",
        WORKFLOW_HOME / "projects" / f"{PROJECT_KEY}.env",
    ]
    for path in paths:
        if not path.is_file():
            continue
        for raw_line in path.read_text(encoding="utf-8").splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            key = key.strip()
            value = value.strip()
            if (
                len(value) >= 2
                and value[0] == value[-1]
                and value[0] in {"'", '"'}
            ):
                value = value[1:-1]
            if key:
                os.environ.setdefault(key, value)


load_local_env()
WORKER = Path(
    os.environ.get("CURSOR_WORKER_PATH", str(SCRIPT_PATH.with_name("cursor_worker.sh")))
).resolve()
POLICY_PATH = Path(
    os.environ.get(
        "CURSOR_WORKFLOW_POLICY_PATH",
        str(WORKFLOW_HOME / "docs" / "CURSOR_WORKFLOW_POLICY.md"),
    )
).resolve()


def validate_id(value: str, label: str) -> str:
    if not VALID_ID.fullmatch(value):
        die(f"{label} must match {VALID_ID.pattern}")
    return value


def run(
    command: list[str],
    *,
    cwd: Path = ROOT,
    check: bool = True,
    env: dict[str, str] | None = None,
) -> subprocess.CompletedProcess[str]:
    result = subprocess.run(
        command,
        cwd=cwd,
        check=False,
        capture_output=True,
        text=True,
        env=env,
    )
    if check and result.returncode != 0:
        detail = result.stderr.strip() or result.stdout.strip()
        die(f"command failed ({result.returncode}): {' '.join(command)}\n{detail}")
    return result


def workflow_dir(workflow_id: str) -> Path:
    return STATE_ROOT / validate_id(workflow_id, "WORKFLOW_ID")


def state_path(workflow_id: str) -> Path:
    return workflow_dir(workflow_id) / "workflow.json"


def load_state(workflow_id: str) -> dict[str, Any]:
    path = state_path(workflow_id)
    if not path.is_file():
        die(f"workflow not found: {workflow_id}")
    return json.loads(path.read_text(encoding="utf-8"))


def save_state(state: dict[str, Any]) -> None:
    directory = workflow_dir(state["workflow_id"])
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / "workflow.json"
    temporary = path.with_suffix(".json.tmp")
    state["updated_at"] = now_iso()
    temporary.write_text(
        json.dumps(state, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    temporary.replace(path)


def workspace(state: dict[str, Any]) -> Path:
    path = Path(state["worktree"]).resolve()
    if path != ROOT:
        die(
            "this workflow was created by the legacy isolated-worktree mode; "
            "create a new workflow in the current-branch mode"
        )
    branch = current_branch()
    if state.get("branch") != branch:
        die(
            f"workflow belongs to branch {state.get('branch')}, "
            f"but current branch is {branch}"
        )
    return path


def current_branch() -> str:
    branch = run(["git", "branch", "--show-current"]).stdout.strip()
    if not branch:
        die("workflow cannot run from a detached HEAD")
    return branch


def relative_to(path: Path, parent: Path) -> str:
    try:
        return str(path.resolve().relative_to(parent.resolve()))
    except ValueError:
        die(f"path {path} must be inside {parent}")


def artifact_dir(workflow_id: str, phase_id: str) -> Path:
    path = workflow_dir(workflow_id) / "phases" / phase_id
    path.mkdir(parents=True, exist_ok=True)
    return path


def events_dir(kind: str) -> Path:
    path = STATE_ROOT / "events" / kind
    path.mkdir(parents=True, exist_ok=True)
    return path


def get_phase(state: dict[str, Any], phase_id: str) -> dict[str, Any]:
    validate_id(phase_id, "PHASE_ID")
    phase = state.get("phases", {}).get(phase_id)
    if not phase:
        die(f"phase not found: {phase_id}")
    return phase


def require_worker() -> None:
    if not WORKER.is_file() or not os.access(WORKER, os.X_OK):
        die(f"Cursor worker is missing or not executable: {WORKER}")


def create_chat() -> str:
    require_worker()
    result = run([str(WORKER), "create-chat"])
    chat_id = result.stdout.strip().splitlines()[-1].strip()
    if not chat_id:
        die("Cursor returned an empty chat ID")
    return chat_id


def fingerprint(worktree: Path) -> str:
    digest = hashlib.sha256()
    head = run(["git", "rev-parse", "HEAD"], cwd=worktree).stdout.strip()
    digest.update(f"HEAD\0{head}\0".encode())
    diff = subprocess.run(
        ["git", "diff", "--binary", "HEAD"],
        cwd=worktree,
        check=False,
        capture_output=True,
    )
    digest.update(diff.stdout)
    untracked = subprocess.run(
        ["git", "ls-files", "--others", "--exclude-standard", "-z"],
        cwd=worktree,
        check=False,
        capture_output=True,
    )
    for raw_path in sorted(item for item in untracked.stdout.split(b"\0") if item):
        digest.update(b"UNTRACKED\0" + raw_path + b"\0")
        path = worktree / os.fsdecode(raw_path)
        if path.is_file():
            digest.update(path.read_bytes())
    return digest.hexdigest()


def git_dirty(worktree: Path) -> bool:
    return bool(run(["git", "status", "--porcelain"], cwd=worktree).stdout.strip())


def telegram_config() -> tuple[str, str] | None:
    token = os.environ.get("CURSOR_WORKFLOW_TELEGRAM_BOT_TOKEN", "").strip()
    chat_id = os.environ.get("CURSOR_WORKFLOW_TELEGRAM_CHAT_ID", "").strip()
    if not token or not chat_id:
        return None
    return token, chat_id


def telegram_api(method: str, data: dict[str, str]) -> dict[str, Any] | None:
    config = telegram_config()
    if not config:
        return None
    token, _ = config
    data = urllib.parse.urlencode(
        data
    ).encode()
    request = urllib.request.Request(
        f"https://api.telegram.org/bot{token}/{method}",
        data=data,
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=15) as response:
            payload = json.loads(response.read().decode("utf-8"))
        if not payload.get("ok"):
            raise RuntimeError(payload.get("description", "Telegram API error"))
        return payload
    except Exception as exc:
        print(f"cursor_workflow: Telegram notification failed: {exc}", file=sys.stderr)
        return None


def notify_telegram(text: str) -> int | None:
    config = telegram_config()
    if not config:
        return None
    _, chat_id = config
    payload = telegram_api(
        "sendMessage",
        {
            "chat_id": chat_id,
            "text": text,
            "disable_web_page_preview": "true",
        },
    )
    if not payload:
        return None
    return int(payload["result"]["message_id"])


def event_message(event: dict[str, Any]) -> str:
    return (
        "Codex / Cursor development workflow\n"
        f"Workflow: {event['workflow_id']}\n"
        f"Phase: {event.get('phase_id', '-')}\n"
        f"Event: {event['type']}\n"
        f"Status: {event.get('status', '-')}"
    )


def question_protocol() -> str:
    return """
If a genuinely blocking ambiguity cannot be resolved from the repository,
master plan, phase plan or existing conventions, stop and return only:

<workflow_question>
{"question":"A single concrete question","options":["Option A","Option B"],"reason":"Why this blocks correct work"}
</workflow_question>

Ask at most one blocking question. Do not use this protocol for choices you can
resolve safely from existing code or plans."""


def workflow_policy() -> str:
    if not POLICY_PATH.is_file():
        die(f"workflow policy is missing: {POLICY_PATH}")
    return POLICY_PATH.read_text(encoding="utf-8")


def parse_workflow_question(result: str) -> dict[str, Any] | None:
    match = QUESTION_PATTERN.search(result)
    if not match:
        return None
    try:
        question = json.loads(match.group(1))
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"invalid workflow question JSON: {exc}") from exc
    text = question.get("question")
    options = question.get("options", [])
    if not isinstance(text, str) or not text.strip():
        raise RuntimeError("workflow question has no question text")
    if not isinstance(options, list) or not all(
        isinstance(option, str) for option in options
    ):
        raise RuntimeError("workflow question options must be strings")
    return {
        "question": text.strip(),
        "options": [option.strip() for option in options if option.strip()],
        "reason": str(question.get("reason", "")).strip(),
    }


def question_message(
    state: dict[str, Any],
    phase_id: str,
    question_id: str,
    question: dict[str, Any],
) -> str:
    lines = [
        "Вопрос по разработке",
        f"Workflow: {state['workflow_id']}",
        f"Phase: {phase_id}",
        f"Question ID: {question_id}",
        "",
        question["question"],
    ]
    if question.get("options"):
        lines.extend(["", "Варианты:"])
        lines.extend(
            f"{index}. {option}"
            for index, option in enumerate(question["options"], start=1)
        )
    if question.get("reason"):
        lines.extend(["", f"Почему нужно решение: {question['reason']}"])
    lines.extend(
        [
            "",
            "Ответьте reply на это сообщение или:",
            f"/answer {question_id} ваш ответ",
        ]
    )
    return "\n".join(lines)


def create_question(
    state: dict[str, Any],
    phase_id: str,
    *,
    target: str,
    question: dict[str, Any],
    resume_action: str | None,
    previous_status: str,
) -> dict[str, Any]:
    phase = get_phase(state, phase_id)
    question_id = (
        f"{state['workflow_id']}-{phase_id}-"
        f"{now().strftime('%Y%m%d%H%M%S%f')}"
    )
    telegram_message_id = notify_telegram(
        question_message(state, phase_id, question_id, question)
    )
    pending = {
        "question_id": question_id,
        "target": target,
        "question": question["question"],
        "options": question.get("options", []),
        "reason": question.get("reason", ""),
        "resume_action": resume_action,
        "previous_status": previous_status,
        "asked_at": now_iso(),
        "telegram_message_id": telegram_message_id,
    }
    phase["pending_question"] = pending
    phase["status"] = "waiting_for_input"
    save_state(state)
    emit_event(
        state,
        "input_required",
        phase_id=phase_id,
        details={
            "question_id": question_id,
            "target": target,
            "question": question["question"],
            "telegram_configured": telegram_message_id is not None,
        },
        actionable=telegram_message_id is None,
        notify=False,
    )
    return pending


def emit_event(
    state: dict[str, Any],
    event_type: str,
    *,
    phase_id: str | None = None,
    details: dict[str, Any] | None = None,
    actionable: bool = True,
    notify: bool = True,
) -> dict[str, Any]:
    stamp = now().strftime("%Y%m%dT%H%M%S%fZ")
    event_id = f"{stamp}-{state['workflow_id']}-{phase_id or 'workflow'}-{event_type}"
    event = {
        "event_id": event_id,
        "type": event_type,
        "workflow_id": state["workflow_id"],
        "phase_id": phase_id,
        "status": (
            state["phases"][phase_id]["status"]
            if phase_id and phase_id in state.get("phases", {})
            else state["status"]
        ),
        "created_at": now_iso(),
        "branch": state["branch"],
        "worktree": state["worktree"],
        "details": details or {},
    }
    target = events_dir("pending" if actionable else "history") / f"{event_id}.json"
    temporary = target.with_suffix(".json.tmp")
    temporary.write_text(
        json.dumps(event, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    temporary.replace(target)
    if notify and event_type not in EVENTS_WITHOUT_AUTO_NOTIFY:
        notify_telegram(event_message(event))
    return event


def plan_path(state: dict[str, Any], phase_id: str) -> Path:
    return workspace(state) / ".cursor" / "plans" / (
        f"{state['workflow_id']}_{phase_id}.plan.md"
    )


def master_path(state: dict[str, Any]) -> Path:
    path = workspace(state) / state["master_plan"]
    if not path.is_file():
        die(f"master plan is missing from the current branch: {path}")
    return path


def phase_plan_prompt(
    state: dict[str, Any], phase_id: str, title: str, instructions: str
) -> str:
    relative_plan = relative_to(plan_path(state, phase_id), workspace(state))
    return f"""You are the implementation engineer working under a Codex tech lead.

Workflow policy:
--- BEGIN WORKFLOW POLICY ---
{workflow_policy()}
--- END WORKFLOW POLICY ---

Read `{state['master_plan']}` and inspect the current repository worktree.
Create the complete implementation plan for phase `{phase_id}`: {title}.

Additional instructions:
{instructions}

Return only the final markdown document. Do not edit files. The orchestrator will
save the response as `{relative_plan}`.

Required quality:
- YAML frontmatter compatible with existing `.cursor/plans/*.plan.md`;
- precise scope and explicit out-of-scope items;
- current-state findings grounded in real files and symbols;
- architecture, data and API contracts;
- ordered steps with exact likely files;
- migrations, compatibility, rollout and rollback where relevant;
- tests, verification commands, risks, edge cases and acceptance criteria;
- todos with stable ids and `pending` status.

Do not claim work is complete and do not return progress narration.
{question_protocol()}"""


def revise_plan_prompt(
    state: dict[str, Any],
    phase_id: str,
    phase: dict[str, Any],
    feedback: str,
) -> str:
    current = (workspace(state) / phase["plan_file"]).read_text(encoding="utf-8")
    return f"""Revise the phase plan using the Codex tech lead review.

Workflow policy:
--- BEGIN WORKFLOW POLICY ---
{workflow_policy()}
--- END WORKFLOW POLICY ---

Master plan: `{state['master_plan']}`
Phase: `{phase_id}` - {phase['title']}

Review:
{feedback}

Current plan:
--- BEGIN PLAN ---
{current}
--- END PLAN ---

Return only the complete replacement markdown plan with YAML frontmatter.
Keep todos pending. Do not edit files or include progress narration.
{question_protocol()}"""


def implementation_prompt(
    state: dict[str, Any], phase_id: str, phase: dict[str, Any]
) -> str:
    return f"""Implement the approved phase plan as the execution engineer.

Workflow policy:
--- BEGIN WORKFLOW POLICY ---
{workflow_policy()}
--- END WORKFLOW POLICY ---

Master plan: `{state['master_plan']}`
Approved phase plan: `{phase['plan_file']}`
Phase: `{phase_id}` - {phase['title']}

Rules:
- inspect the worktree before editing;
- implement only this phase and preserve unrelated changes;
- follow existing repository patterns and ownership boundaries;
- run focused tests and static checks;
- update phase-plan todos only for work actually completed;
- do not edit the master plan unless explicitly required;
- do not commit, push, reset, checkout or delete unrelated files;
- finish with changed files, behavior, tests, failures and remaining risks.

The Codex tech lead will review accepted work and mark the phase ready.
{question_protocol()}"""


def fix_prompt(
    state: dict[str, Any],
    phase_id: str,
    phase: dict[str, Any],
    feedback: str,
) -> str:
    return f"""Address the Codex implementation review for this phase.

Workflow policy:
--- BEGIN WORKFLOW POLICY ---
{workflow_policy()}
--- END WORKFLOW POLICY ---

Master plan: `{state['master_plan']}`
Phase plan: `{phase['plan_file']}`
Phase: `{phase_id}` - {phase['title']}

Findings:
{feedback}

Inspect the current worktree, fix every actionable finding, preserve unrelated
changes, rerun verification, update todos honestly and return a concise report.
Do not commit, push, reset or rewrite unrelated work.
{question_protocol()}"""


def answer_prompt(
    state: dict[str, Any],
    phase_id: str,
    phase: dict[str, Any],
    answer: str,
) -> str:
    pending = phase["pending_question"]
    return f"""Continue the same task after receiving the user's answer.

Workflow policy:
--- BEGIN WORKFLOW POLICY ---
{workflow_policy()}
--- END WORKFLOW POLICY ---

Master plan: `{state['master_plan']}`
Phase: `{phase_id}` - {phase['title']}
Your blocking question: {pending['question']}
User answer: {answer}

Apply this answer to the work already discussed in this Cursor chat. Complete
the original `{pending['resume_action']}` task and return its normal final
deliverable. Do not merely acknowledge the answer.
{question_protocol()}"""


def cursor_command(
    state: dict[str, Any],
    phase: dict[str, Any],
    *,
    read_only: bool,
    prompt: str,
) -> list[str]:
    require_worker()
    return [
        str(WORKER),
        "ask" if read_only else "run",
        "--format",
        "json",
        "--sandbox",
        "disabled",
        "--workspace",
        str(workspace(state)),
        "--chat-id",
        phase["chat_id"],
        prompt,
    ]


def parse_cursor_payload(raw: str) -> dict[str, Any]:
    try:
        payload = json.loads(raw)
    except json.JSONDecodeError as exc:
        die(f"Cursor returned invalid JSON: {exc}")
    if payload.get("is_error"):
        die(f"Cursor reported an error: {payload.get('result', 'unknown error')}")
    result = payload.get("result")
    if not isinstance(result, str) or not result.strip():
        die("Cursor response has no non-empty result")
    return payload


def joined(parts: list[str], label: str) -> str:
    text = sanitize_codex_feedback(" ".join(parts).strip())
    if not text:
        die(f"{label} is required")
    return text


def start_background_job(
    state: dict[str, Any],
    phase_id: str,
    action: str,
    *,
    feedback: str | None = None,
    force: bool = False,
) -> None:
    dispatch_cursor_job(
        state, phase_id, action, feedback=feedback, force=force
    )


def finish_job_file(workflow_id: str, phase_id: str) -> None:
    path = artifact_dir(workflow_id, phase_id) / "active-job.json"
    if path.exists():
        path.unlink()


def execute_job(
    state: dict[str, Any],
    phase_id: str,
    action: str,
    feedback: str | None,
) -> None:
    phase = get_phase(state, phase_id)
    worktree = workspace(state)
    baseline = fingerprint(worktree)
    if action == "plan":
        revision = int(phase["plan_revision"]) + 1
        prompt = phase_plan_prompt(
            state, phase_id, phase["title"], phase["instructions"]
        )
        read_only = True
    elif action == "revise-plan":
        revision = int(phase["plan_revision"]) + 1
        prompt = revise_plan_prompt(
            state, phase_id, phase, feedback or "Improve the plan."
        )
        read_only = True
    elif action == "implement":
        revision = int(phase["implementation_revision"]) + 1
        prompt = implementation_prompt(state, phase_id, phase)
        read_only = False
    elif action == "fix":
        revision = int(phase["implementation_revision"]) + 1
        prompt = fix_prompt(state, phase_id, phase, feedback or "Fix review findings.")
        read_only = False
    elif action == "answer":
        pending = phase.get("pending_question")
        if not pending:
            die("phase has no pending question")
        resume_action = pending.get("resume_action")
        if resume_action in {"plan", "revise-plan"}:
            revision = int(phase["plan_revision"]) + 1
            read_only = True
        elif resume_action in {"implement", "fix"}:
            revision = int(phase["implementation_revision"]) + 1
            read_only = False
        else:
            die(f"unsupported question resume action: {resume_action}")
        prompt = answer_prompt(
            state, phase_id, phase, feedback or "No answer was provided."
        )
    else:
        die(f"unsupported job action: {action}")

    response_path = artifact_dir(state["workflow_id"], phase_id) / (
        f"{action}-r{revision:02d}.json"
    )
    result = run(
        cursor_command(state, phase, read_only=read_only, prompt=prompt),
        cwd=worktree,
        check=False,
    )
    response_path.write_text(result.stdout, encoding="utf-8")
    if result.returncode != 0:
        raise RuntimeError(result.stderr.strip() or result.stdout.strip())
    payload = parse_cursor_payload(result.stdout)
    question = parse_workflow_question(payload["result"])
    logical_action = (
        phase["pending_question"]["resume_action"]
        if action == "answer"
        else action
    )
    if question:
        phase.pop("active_job", None)
        phase["baseline_fingerprint"] = baseline
        phase["result_fingerprint"] = fingerprint(worktree)
        previous_status = {
            "plan": "plan_failed",
            "revise-plan": PLAN_REVIEW,
            "implement": PLAN_APPROVED,
            "fix": IMPLEMENTATION_REVIEW,
        }[logical_action]
        create_question(
            state,
            phase_id,
            target="cursor",
            question=question,
            resume_action=logical_action,
            previous_status=previous_status,
        )
        finish_job_file(state["workflow_id"], phase_id)
        return

    if logical_action in {"plan", "revise-plan"}:
        target = plan_path(state, phase_id)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(payload["result"].strip() + "\n", encoding="utf-8")
        phase["plan_file"] = relative_to(target, worktree)
        phase["plan_revision"] = revision
        phase["status"] = PLAN_REVIEW
        phase["plan_updated_at"] = now_iso()
        if feedback and action != "answer":
            phase["last_plan_review"] = feedback
        event_type = "phase_plan_ready"
    else:
        target = artifact_dir(state["workflow_id"], phase_id) / (
            f"implementation-r{revision:02d}.md"
        )
        target.write_text(payload["result"].strip() + "\n", encoding="utf-8")
        phase["implementation_revision"] = revision
        phase["status"] = IMPLEMENTATION_REVIEW
        phase["implementation_updated_at"] = now_iso()
        phase["last_result"] = str(target)
        if feedback and action != "answer":
            phase["last_implementation_review"] = feedback
        event_type = "implementation_ready_for_review"

    phase.pop("active_job", None)
    phase.pop("pending_question", None)
    phase["baseline_fingerprint"] = baseline
    phase["result_fingerprint"] = fingerprint(worktree)
    save_state(state)
    finish_job_file(state["workflow_id"], phase_id)
    emit_event(
        state,
        event_type,
        phase_id=phase_id,
        details={
            "revision": revision,
            "baseline_fingerprint": baseline,
            "result_fingerprint": phase["result_fingerprint"],
            "changed": baseline != phase["result_fingerprint"],
        },
    )
    automation_after_job_completed(
        state, phase_id, logical_action, revision, event_type
    )


def command_run_job(args: argparse.Namespace) -> None:
    job_path = artifact_dir(args.workflow_id, args.phase_id) / "active-job.json"
    for _ in range(100):
        if job_path.is_file():
            break
        time.sleep(0.05)
    if not job_path.is_file():
        die("background job metadata was not created")

    state = load_state(args.workflow_id)
    phase = get_phase(state, args.phase_id)
    feedback = args.feedback
    if args.feedback_file:
        feedback = Path(args.feedback_file).read_text(encoding="utf-8")
    try:
        execute_job(state, args.phase_id, args.action, feedback)
        reset_job_failure_counter(state)
    except BaseException as exc:
        phase.pop("active_job", None)
        phase["status"] = {
            "plan": "plan_failed",
            "revise-plan": PLAN_REVIEW,
            "implement": PLAN_APPROVED,
            "fix": IMPLEMENTATION_REVIEW,
            "answer": phase.get("pending_question", {}).get(
                "previous_status", "waiting_for_input"
            ),
        }.get(args.action, "failed")
        phase["last_failure"] = str(exc)
        phase["last_failure_at"] = now_iso()
        save_state(state)
        finish_job_file(state["workflow_id"], args.phase_id)
        automation_after_job_failed(
            state, args.phase_id, args.action, str(exc)
        )
        emit_event(
            state,
            f"{args.action}_failed",
            phase_id=args.phase_id,
            details={"error": str(exc)},
        )
        raise


def process_exists(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def reconcile_dead_jobs() -> None:
    if not STATE_ROOT.is_dir():
        return
    running_statuses = {
        "planning",
        "plan_revising",
        "implementing",
        "implementation_fixing",
        "answering_question",
    }
    fallback_status = {
        "plan": "plan_failed",
        "revise-plan": PLAN_REVIEW,
        "implement": PLAN_APPROVED,
        "fix": IMPLEMENTATION_REVIEW,
        "answer": "waiting_for_input",
    }
    for path in STATE_ROOT.glob("*/workflow.json"):
        state = json.loads(path.read_text(encoding="utf-8"))
        changed = False
        for phase_id, phase in state.get("phases", {}).items():
            if phase.get("status") not in running_statuses:
                continue
            job_path = artifact_dir(state["workflow_id"], phase_id) / "active-job.json"
            if not job_path.is_file():
                continue
            job = json.loads(job_path.read_text(encoding="utf-8"))
            if process_exists(int(job["pid"])):
                continue
            action = job["action"]
            phase["status"] = fallback_status.get(action, "failed")
            phase["last_failure"] = "background Cursor process exited without result"
            phase["last_failure_at"] = now_iso()
            phase.pop("active_job", None)
            job_path.unlink()
            changed = True
            automation_after_job_failed(
                state, phase_id, action, phase["last_failure"]
            )
            emit_event(
                state,
                f"{action}_failed",
                phase_id=phase_id,
                details={"error": phase["last_failure"], "log": job.get("log")},
            )
        if changed:
            save_state(state)


def command_init(args: argparse.Namespace) -> None:
    workflow_id = validate_id(args.workflow_id, "WORKFLOW_ID")
    master = (ROOT / args.master_plan).resolve()
    if not master.is_file():
        die(f"master plan does not exist: {master}")
    if state_path(workflow_id).exists():
        die(f"workflow already exists: {workflow_id}")

    relative_master = relative_to(master, ROOT)
    tracked = run(
        ["git", "ls-files", "--error-unmatch", relative_master],
        check=False,
    )
    if tracked.returncode != 0:
        die("master plan must be tracked and committed before workflow init")
    changed = run(
        ["git", "status", "--porcelain", "--", relative_master]
    ).stdout.strip()
    if changed:
        die("master plan must be committed before workflow init")

    dirty = run(
        ["git", "status", "--porcelain", "--untracked-files=all"]
    ).stdout.strip()
    if dirty:
        die("current worktree must be clean before workflow init")

    branch = current_branch()
    state = {
        "schema_version": SCHEMA_VERSION,
        "workflow_id": workflow_id,
        "master_plan": relative_master,
        "branch": branch,
        "base_commit": run(["git", "rev-parse", "HEAD"]).stdout.strip(),
        "worktree": str(ROOT),
        "execution_mode": "current_branch",
        "mode": "gated",
        "status": "active",
        "created_at": now_iso(),
        "updated_at": now_iso(),
        "phases": {},
        "automation": default_automation(None, None),
    }
    save_state(state)
    emit_event(state, "workflow_initialized", actionable=False)
    print(f"WORKFLOW_EVENT initialized workflow={workflow_id}")
    print(f"branch={branch}")
    print(f"worktree={ROOT}")


def command_phase_plan(args: argparse.Namespace) -> None:
    validate_workflow_env()
    state = load_state(args.workflow_id)
    master_path(state)
    phase_id = validate_id(args.phase_id, "PHASE_ID")
    instructions = joined(args.instructions, "phase instructions")
    phase = state.setdefault("phases", {}).get(phase_id)
    if phase and phase["status"] not in {PLAN_REVIEW, "plan_failed"}:
        die(f"cannot plan phase from status {phase['status']}")
    if not phase:
        phase = {
            "phase_id": phase_id,
            "title": args.title,
            "instructions": instructions,
            "chat_id": create_chat(),
            "status": "created",
            "plan_revision": 0,
            "implementation_revision": 0,
            "created_at": now_iso(),
        }
        state["phases"][phase_id] = phase
        save_state(state)
    else:
        phase["title"] = args.title
        phase["instructions"] = instructions
    dispatch_cursor_job(
        state, phase_id, "plan", force=args.force
    )
    emit_cursor_dispatch_response(state, phase_id, "plan")


def advance_automation_after_dispatch(
    state: dict[str, Any], *, stage: str, wake_minutes: int
) -> dict[str, Any] | None:
    if stage not in AUTOMATION_STAGES:
        die(f"unknown automation stage: {stage}")
    automation = ensure_automation(state)
    sync_result = schedule_automation_wake_and_sync(
        state, automation, wake_minutes, stage=stage
    )
    print(
        f"WORKFLOW_EVENT automation_advanced workflow={state['workflow_id']} "
        f"stage={stage} wake_minutes={wake_minutes}"
    )
    if sync_result:
        if sync_result.get("deprecated"):
            log_workflow_event(
                "codex_automation_scheduled",
                scheduler=sync_result.get("scheduler", "launchagent"),
                interval_minutes=sync_result.get("interval_minutes"),
            )
        else:
            print(
                f"WORKFLOW_EVENT codex_automation_scheduled "
                f"status={sync_result.get('status')} "
                f"rrule={sync_result.get('rrule')}"
            )
    return sync_result


def automation_after_job_started(
    state: dict[str, Any],
    phase_id: str,
    action: str,
    *,
    stage: str | None = None,
    wake_minutes: int | None = None,
) -> dict[str, Any] | None:
    default = DISPATCH_AUTOMATION.get(action)
    if not default and not stage:
        return None
    wait_stage = stage or default[0]
    minutes = wake_minutes if wake_minutes is not None else default[1]
    automation = ensure_automation(state)
    automation["active_phase_id"] = phase_id
    save_state(state)
    return advance_automation_after_dispatch(
        state, stage=wait_stage, wake_minutes=minutes
    )


def automation_after_job_completed(
    state: dict[str, Any],
    phase_id: str,
    action: str,
    revision: int,
    event_type: str,
) -> None:
    mapping = COMPLETION_AUTOMATION.get(action)
    if not mapping:
        return
    review_stage, minutes = mapping
    phase = get_phase(state, phase_id)
    label = CURSOR_ACTION_LABELS.get(action, action)
    review_label = (
        "review плана"
        if event_type == "phase_plan_ready"
        else "review реализации"
    )
    body = (
        f"Cursor завершил: {label} (r{revision:02d}).\n"
        f"Статус фазы: {phase['status']}\n"
        f"Следующий шаг: Codex выполнит {review_label} через ~{minutes} мин."
    )
    notify_telegram(format_summary_message(state, phase_id, body))
    automation = ensure_automation(state)
    automation["active_phase_id"] = phase_id
    automation["last_summary"] = body
    automation["last_notified_key"] = (
        f"job_complete|{action}|{phase_id}|{revision}"
    )
    advance_automation_after_dispatch(
        state, stage=review_stage, wake_minutes=minutes
    )
    reset_job_failure_counter(state)


def notify_job_failed(
    state: dict[str, Any], phase_id: str, action: str, error: str
) -> None:
    label = CURSOR_ACTION_LABELS.get(action, action)
    body = (
        f"Cursor не завершил: {label}.\n"
        f"Ошибка: {error}\n"
        f"Codex нужно проверить log и решить, повторить ли dispatch."
    )
    notify_telegram(format_summary_message(state, phase_id, body))


def command_revise_plan(args: argparse.Namespace) -> None:
    validate_workflow_env()
    state = load_state(args.workflow_id)
    phase = get_phase(state, args.phase_id)
    if phase["status"] != PLAN_REVIEW:
        die(f"revise-plan requires {PLAN_REVIEW}, got {phase['status']}")
    dispatch_cursor_job(
        state,
        args.phase_id,
        "revise-plan",
        feedback=joined(args.feedback, "plan feedback"),
        force=args.force,
    )
    emit_cursor_dispatch_response(state, args.phase_id, "revise-plan")


def command_approve_plan(args: argparse.Namespace) -> None:
    state = load_state(args.workflow_id)
    phase = get_phase(state, args.phase_id)
    if phase["status"] != PLAN_REVIEW:
        die(f"approve-plan requires {PLAN_REVIEW}, got {phase['status']}")
    phase["status"] = PLAN_APPROVED
    phase["plan_approved_at"] = now_iso()
    save_state(state)
    emit_event(
        state, "phase_plan_approved", phase_id=args.phase_id, actionable=False
    )
    notify_telegram(
        format_summary_message(
            state,
            args.phase_id,
            f"Стадия: plan approved\n"
            f"План {args.phase_id} одобрен (10/10).\n"
            f"Следующий шаг: implement через ~2 мин (automation).",
        )
    )
    advance_automation_after_dispatch(
        state, stage="cooldown_after_approve", wake_minutes=2
    )
    print(
        f"WORKFLOW_EVENT phase_plan_approved workflow={state['workflow_id']} "
        f"phase={args.phase_id}"
    )


def command_implement(args: argparse.Namespace) -> None:
    validate_workflow_env()
    state = load_state(args.workflow_id)
    phase = get_phase(state, args.phase_id)
    if phase["status"] != PLAN_APPROVED:
        die(f"implement requires {PLAN_APPROVED}, got {phase['status']}")
    if not (workspace(state) / phase["plan_file"]).is_file():
        die(f"phase plan is missing: {phase['plan_file']}")
    dispatch_cursor_job(
        state, args.phase_id, "implement", force=args.force
    )
    emit_cursor_dispatch_response(state, args.phase_id, "implement")


def command_fix(args: argparse.Namespace) -> None:
    validate_workflow_env()
    state = load_state(args.workflow_id)
    phase = get_phase(state, args.phase_id)
    if phase["status"] not in {IMPLEMENTATION_REVIEW, USER_TEST}:
        die(
            f"fix requires {IMPLEMENTATION_REVIEW} or {USER_TEST}, "
            f"got {phase['status']}"
        )
    dispatch_cursor_job(
        state,
        args.phase_id,
        "fix",
        feedback=joined(args.feedback, "implementation feedback"),
        force=args.force,
    )
    emit_cursor_dispatch_response(state, args.phase_id, "fix")


def command_commit_phase(args: argparse.Namespace) -> None:
    state = load_state(args.workflow_id)
    phase = get_phase(state, args.phase_id)
    if phase["status"] != IMPLEMENTATION_REVIEW:
        die(f"commit-phase requires {IMPLEMENTATION_REVIEW}, got {phase['status']}")
    worktree = workspace(state)
    if not git_dirty(worktree):
        die("phase has no changes to commit")
    current = fingerprint(worktree)
    expected = phase.get("result_fingerprint")
    if expected and current != expected:
        die("worktree changed after Cursor finished; review the new diff first")

    run(["git", "add", "-A"], cwd=worktree)
    message = args.message or f"{args.phase_id}: {phase['title']}"
    run(["git", "commit", "-m", message], cwd=worktree)
    commit = run(["git", "rev-parse", "HEAD"], cwd=worktree).stdout.strip()
    phase["status"] = USER_TEST
    phase["commit"] = commit
    phase.setdefault("commits", []).append(commit)
    phase["committed_at"] = now_iso()
    phase["result_fingerprint"] = fingerprint(worktree)
    save_state(state)
    emit_event(
        state,
        "phase_committed_for_user_test",
        phase_id=args.phase_id,
        details={"commit": commit},
        actionable=False,
    )
    print(
        "WORKFLOW_EVENT phase_committed_for_user_test "
        f"workflow={state['workflow_id']} phase={args.phase_id} commit={commit}"
    )


def command_accept_test(args: argparse.Namespace) -> None:
    state = load_state(args.workflow_id)
    phase = get_phase(state, args.phase_id)
    if phase["status"] != USER_TEST:
        die(f"accept-test requires {USER_TEST}, got {phase['status']}")
    phase["status"] = COMPLETED
    phase["completed_at"] = now_iso()
    save_state(state)
    emit_event(state, "phase_completed", phase_id=args.phase_id, actionable=False)
    print(
        f"WORKFLOW_EVENT phase_completed workflow={state['workflow_id']} "
        f"phase={args.phase_id}"
    )


def command_status(args: argparse.Namespace) -> None:
    state = load_state(args.workflow_id)
    if args.json:
        print(json.dumps(build_status_payload(state), ensure_ascii=False, indent=2))
        return
    print(f"workflow: {state['workflow_id']}")
    print(f"master:   {state['master_plan']}")
    print(f"branch:   {state['branch']}")
    print(f"worktree: {state['worktree']}")
    print(f"mode:     {state['mode']}")
    print(f"status:   {state['status']}")
    automation = state.get("automation")
    if automation:
        print(
            f"automation: stage={automation.get('stage')} "
            f"paused={automation.get('paused')} "
            f"wake={automation.get('next_wake_at')}"
        )
        if automation.get("codex_automation_status"):
            print(
                f"codex: id={automation.get('codex_automation_id')} "
                f"status={automation.get('codex_automation_status')} "
                f"rrule={automation.get('codex_automation_rrule')}"
            )
    if not state.get("phases"):
        print("phases:   none")
        return
    print("\nPHASE\tSTATUS\tPLAN\tIMPL\tCOMMIT\tCHAT")
    for phase_id, phase in sorted(state["phases"].items()):
        print(
            f"{phase_id}\t{phase['status']}\t{phase['plan_revision']}\t"
            f"{phase['implementation_revision']}\t"
            f"{phase.get('commit', '-')[:12]}\t{phase['chat_id']}"
        )


def build_status_payload(state: dict[str, Any]) -> dict[str, Any]:
    automation = state.get("automation") or {}
    return {
        "workflow_id": state["workflow_id"],
        "master_plan": state["master_plan"],
        "branch": state["branch"],
        "worktree": state["worktree"],
        "mode": state["mode"],
        "status": state["status"],
        "automation": automation,
        "phases": state.get("phases", {}),
    }


def command_show_plan(args: argparse.Namespace) -> None:
    state = load_state(args.workflow_id)
    phase = get_phase(state, args.phase_id)
    path = workspace(state) / phase["plan_file"]
    if not path.is_file():
        die(f"phase plan is missing: {path}")
    print(path.read_text(encoding="utf-8"), end="")


def command_show_result(args: argparse.Namespace) -> None:
    state = load_state(args.workflow_id)
    phase = get_phase(state, args.phase_id)
    path_value = phase.get("last_result")
    if not path_value:
        die("phase has no implementation result")
    path = Path(path_value)
    if not path.is_file():
        die(f"implementation result is missing: {path}")
    print(path.read_text(encoding="utf-8"), end="")


def find_pending_question(
    *,
    question_id: str | None = None,
    telegram_message_id: int | None = None,
) -> tuple[dict[str, Any], str, dict[str, Any]] | None:
    if not STATE_ROOT.is_dir():
        return None
    for path in STATE_ROOT.glob("*/workflow.json"):
        state = json.loads(path.read_text(encoding="utf-8"))
        for phase_id, phase in state.get("phases", {}).items():
            pending = phase.get("pending_question")
            if not pending:
                continue
            if question_id and pending.get("question_id") == question_id:
                return state, phase_id, phase
            if (
                telegram_message_id is not None
                and pending.get("telegram_message_id") == telegram_message_id
            ):
                return state, phase_id, phase
    return None


def handle_user_answer(
    state: dict[str, Any],
    phase_id: str,
    phase: dict[str, Any],
    answer: str,
    telegram_update_id: int,
) -> None:
    pending = phase["pending_question"]
    pending["answered_at"] = now_iso()
    pending["answer"] = answer
    pending["telegram_update_id"] = telegram_update_id
    phase["last_user_answer"] = {
        "question_id": pending["question_id"],
        "answer": answer,
        "answered_at": pending["answered_at"],
    }
    save_state(state)

    if pending["target"] == "cursor":
        resume_action = pending.get("resume_action")
        if resume_action in DISPATCH_AUTOMATION:
            automation_after_job_started(state, phase_id, resume_action)
        start_background_job(
            state,
            phase_id,
            "answer",
            feedback=answer,
        )
        notify_telegram(
            f"Ответ получен и передан Cursor\n"
            f"Workflow: {state['workflow_id']}\n"
            f"Phase: {phase_id}\n"
            f"Question ID: {pending['question_id']}"
        )
        return

    phase.pop("pending_question", None)
    phase["status"] = pending["previous_status"]
    save_state(state)
    emit_event(
        state,
        "user_answer_received",
        phase_id=phase_id,
        details={
            "question_id": pending["question_id"],
            "question": pending["question"],
            "answer": answer,
            "target": "codex",
        },
    )


def command_telegram_poll(_: argparse.Namespace) -> None:
    config = telegram_config()
    if not config:
        print("TELEGRAM_NOT_CONFIGURED")
        return
    _, configured_chat_id = config
    configured_user_id = os.environ.get(
        "CURSOR_WORKFLOW_TELEGRAM_USER_ID", ""
    ).strip()
    telegram_state_path = STATE_ROOT / "telegram.json"
    telegram_state = (
        json.loads(telegram_state_path.read_text(encoding="utf-8"))
        if telegram_state_path.is_file()
        else {"offset": 0}
    )
    payload = telegram_api(
        "getUpdates",
        {
            "offset": str(int(telegram_state.get("offset", 0))),
            "timeout": "0",
            "allowed_updates": json.dumps(["message"]),
        },
    )
    if not payload:
        print("TELEGRAM_POLL_FAILED")
        return

    handled = 0
    ignored = 0
    for update in payload.get("result", []):
        update_id = int(update["update_id"])
        telegram_state["offset"] = max(
            int(telegram_state.get("offset", 0)), update_id + 1
        )
        message = update.get("message") or {}
        chat_id = str((message.get("chat") or {}).get("id", ""))
        user_id = str((message.get("from") or {}).get("id", ""))
        text = str(message.get("text", "")).strip()
        if (
            chat_id != configured_chat_id
            or (configured_user_id and user_id != configured_user_id)
            or not text
        ):
            ignored += 1
            continue

        match = re.match(r"^/answer\s+(\S+)\s+(.+)$", text, re.DOTALL)
        found = None
        answer = text
        if match:
            found = find_pending_question(question_id=match.group(1))
            answer = match.group(2).strip()
        else:
            reply = message.get("reply_to_message") or {}
            reply_message_id = reply.get("message_id")
            if reply_message_id is not None:
                found = find_pending_question(
                    telegram_message_id=int(reply_message_id)
                )
        if not found:
            ignored += 1
            continue
        state, phase_id, phase = found
        handle_user_answer(state, phase_id, phase, answer, update_id)
        handled += 1

    telegram_state_path.parent.mkdir(parents=True, exist_ok=True)
    telegram_state_path.write_text(
        json.dumps(telegram_state, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    print(f"TELEGRAM_POLLED handled={handled} ignored={ignored}")


def command_ask_user(args: argparse.Namespace) -> None:
    state = load_state(args.workflow_id)
    phase = get_phase(state, args.phase_id)
    if phase.get("pending_question"):
        die(f"phase already has pending question: {phase['pending_question']['question_id']}")
    if phase.get("active_job"):
        die("cannot ask a manual question while Cursor job is active")
    question = {
        "question": joined(args.question, "question"),
        "options": args.option or [],
        "reason": args.reason or "",
    }
    resume_action = args.resume_action if args.target == "cursor" else None
    if args.target == "cursor" and not resume_action:
        die("--resume-action is required for target=cursor")
    pending = create_question(
        state,
        args.phase_id,
        target=args.target,
        question=question,
        resume_action=resume_action,
        previous_status=phase["status"],
    )
    print(
        f"WORKFLOW_EVENT input_required workflow={state['workflow_id']} "
        f"phase={args.phase_id} question_id={pending['question_id']}"
    )


def command_answer_question(args: argparse.Namespace) -> None:
    found = find_pending_question(question_id=args.question_id)
    if not found:
        die(f"pending question not found: {args.question_id}")
    state, phase_id, phase = found
    handle_user_answer(
        state,
        phase_id,
        phase,
        joined(args.answer, "answer"),
        telegram_update_id=-1,
    )
    print(
        f"WORKFLOW_EVENT user_answer_received workflow={state['workflow_id']} "
        f"phase={phase_id} question_id={args.question_id}"
    )


def command_next_event(args: argparse.Namespace) -> None:
    reconcile_dead_jobs()
    pending = events_dir("pending")
    claimed = events_dir("claimed")
    cutoff = now() - timedelta(minutes=args.stale_minutes)
    for path in claimed.glob("*.json"):
        event = json.loads(path.read_text(encoding="utf-8"))
        claimed_at = datetime.fromisoformat(event["claimed_at"])
        if claimed_at < cutoff:
            event.pop("claimed_at", None)
            target = pending / path.name
            target.write_text(
                json.dumps(event, ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8",
            )
            path.unlink()

    candidates = sorted(pending.glob("*.json"))
    if not candidates:
        print("NO_EVENTS")
        return
    path = candidates[0]
    event = json.loads(path.read_text(encoding="utf-8"))
    if args.claim:
        event["claimed_at"] = now_iso()
        target = claimed / path.name
        target.write_text(
            json.dumps(event, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        path.unlink()
    print(json.dumps(event, ensure_ascii=False))


def command_ack_event(args: argparse.Namespace) -> None:
    source = events_dir("claimed") / f"{args.event_id}.json"
    if not source.is_file():
        die(f"claimed event not found: {args.event_id}")
    event = json.loads(source.read_text(encoding="utf-8"))
    event["acked_at"] = now_iso()
    target = events_dir("processed") / source.name
    target.write_text(
        json.dumps(event, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    source.unlink()
    print(f"WORKFLOW_EVENT event_acked event_id={args.event_id}")


def command_list(_: argparse.Namespace) -> None:
    if not STATE_ROOT.is_dir():
        return
    for path in sorted(STATE_ROOT.glob("*/workflow.json")):
        state = json.loads(path.read_text(encoding="utf-8"))
        print(
            f"{state['workflow_id']}\t{state['status']}\t{state['branch']}\t"
            f"{len(state.get('phases', {}))} phases"
        )


def command_project_info(_: argparse.Namespace) -> None:
    print(f"project={ROOT}")
    print(f"project_key={PROJECT_KEY}")
    print(f"workflow_home={WORKFLOW_HOME}")
    print(f"state_root={STATE_ROOT}")
    print(f"execution_mode=current_branch")
    print(f"policy={POLICY_PATH}")


def parse_iso_datetime(value: str) -> datetime:
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def default_automation(
    state: dict[str, Any] | None, phase_id: str | None
) -> dict[str, Any]:
    automation: dict[str, Any] = {
        "enabled": True,
        "paused": False,
        "stage": "bootstrap",
        "active_phase_id": phase_id,
        "next_wake_at": now_iso(),
        "wake_interval_minutes": 2,
        "impl_quality_threshold": 9.5,
        "last_score": None,
        "last_summary": None,
        "last_action_at": None,
        "pause_reason": None,
    }
    if state and phase_id:
        automation["stage"] = infer_automation_stage(state, phase_id)
        if automation["stage"] in {
            "wait_cursor_implement",
            "review_implement",
            "wait_cursor_fix",
        }:
            automation["wake_interval_minutes"] = 5
    return automation


def ensure_automation(state: dict[str, Any]) -> dict[str, Any]:
    automation = state.get("automation")
    if not automation:
        phase_id = resolve_active_phase_id(state)
        automation = default_automation(state, phase_id)
        state["automation"] = automation
        save_state(state)
    else:
        active = resolve_active_phase_id(state)
        if active and automation.get("active_phase_id") != active:
            current = automation.get("active_phase_id")
            if not current or get_phase(state, current)["status"] in {
                COMPLETED,
                PHASE_READY,
            }:
                automation["active_phase_id"] = active
                automation["stage"] = infer_automation_stage(state, active)
                save_state(state)
    return automation


def resolve_active_phase_id(state: dict[str, Any]) -> str | None:
    phases = state.get("phases", {})
    if not phases:
        return None
    for phase_id in sorted(phases, reverse=True):
        status = phases[phase_id]["status"]
        if status not in {COMPLETED, PHASE_READY}:
            return phase_id
    return sorted(phases)[-1]


def infer_automation_stage(state: dict[str, Any], phase_id: str) -> str:
    phase = get_phase(state, phase_id)
    status = phase["status"]
    if status in {"created", "plan_failed"}:
        return "bootstrap"
    if status in {"planning", "plan_revising"}:
        return "wait_cursor_plan"
    if status == PLAN_REVIEW:
        return "review_plan"
    if status == PLAN_APPROVED:
        return "start_implement"
    if status == "implementing":
        return "wait_cursor_implement"
    if status == IMPLEMENTATION_REVIEW:
        return "review_implement"
    if status == "implementation_fixing":
        return "wait_cursor_fix"
    if status in {PHASE_READY, USER_TEST, COMPLETED}:
        return "phase_done"
    return "bootstrap"


def schedule_automation_wake(
    automation: dict[str, Any], minutes: int, *, stage: str | None = None
) -> None:
    if stage:
        automation["stage"] = stage
    automation["wake_interval_minutes"] = minutes
    automation["next_wake_at"] = (now() + timedelta(minutes=minutes)).isoformat()
    automation["last_action_at"] = now_iso()


def codex_automation_id(workflow_id: str) -> str:
    return f"{validate_id(workflow_id, 'WORKFLOW_ID')}-automation"


def codex_automation_prompt(workflow_id: str) -> str:
    runner = tracked_job_runner_path()
    tick_cmd = (
        f"CURSOR_WORKFLOW_HOME={WORKFLOW_HOME} "
        f"CURSOR_WORKFLOW_PROJECT={ROOT} "
        f"{runner} automation-tick {workflow_id}"
    )
    return (
        f"You are the Codex tech lead for the {workflow_id} workflow.\n"
        f"Project root: {ROOT}\n"
        f"Run exactly one command first:\n"
        f"{tick_cmd}\n\n"
        "Read JSON and obey stop_immediately:\n"
        "- NO_OP, SLEEP, DISPATCHED -> reply only sleep or dispatched and END generation.\n"
        "- CODEX_TASK -> perform exactly ONE task from payload instructions, then END.\n\n"
        "Never wait for Cursor. Never poll. Never read files unless CODEX_TASK lists them.\n"
        f"{DISPATCH_STOP_RULE}\n"
        "Automation scheduling is automatic on dispatch and when Cursor finishes."
    )


def codex_automation_project_dir() -> Path:
    return WORKFLOW_HOME / "codex-automation"


def codex_automation_project_path() -> Path:
    return codex_automation_project_dir() / "automation.toml"


def codex_automation_global_dir(automation_id: str) -> Path:
    return CODEX_HOME / "automations" / automation_id


def codex_automation_global_path(automation_id: str) -> Path:
    return codex_automation_global_dir(automation_id) / "automation.toml"


def write_codex_automation_file(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(content, encoding="utf-8")
    temporary.replace(path)


def read_codex_automation_meta(automation_id: str) -> dict[str, Any]:
    for path in (
        codex_automation_project_path(),
        codex_automation_global_path(automation_id),
    ):
        if not path.is_file():
            continue
        text = path.read_text(encoding="utf-8")
        meta: dict[str, Any] = {"path": str(path)}
        for key in ("created_at", "updated_at"):
            match = re.search(rf"^{key} = (\d+)\s*$", text, re.MULTILINE)
            if match:
                meta[key] = int(match.group(1))
        for key in ("status", "rrule", "target_thread_id"):
            match = re.search(rf'^{key} = "([^"]*)"', text, re.MULTILINE)
            if match:
                meta[key] = match.group(1)
        return meta
    return {}


def build_codex_automation_toml(
    *,
    automation_id: str,
    workflow_id: str,
    status: str,
    rrule: str,
    thread_id: str,
    created_at: int,
    updated_at: int,
) -> str:
    prompt = codex_automation_prompt(workflow_id)
    return (
        "version = 1\n"
        f'id = "{automation_id}"\n'
        'kind = "heartbeat"\n'
        f'name = "{workflow_id} workflow"\n'
        'prompt = """\n'
        f"{prompt}\n"
        '"""\n'
        f'status = "{status}"\n'
        f'rrule = "{rrule}"\n'
        f'target_thread_id = "{thread_id}"\n'
        f"created_at = {created_at}\n"
        f"updated_at = {updated_at}\n"
    )


def sync_codex_automation(
    state: dict[str, Any],
    *,
    active: bool,
    interval_minutes: int | None = None,
) -> dict[str, Any] | None:
    """Deprecated: LaunchAgent + codex-wake is the only scheduler."""
    if os.environ.get("CURSOR_WORKFLOW_LEGACY_CODEX_SYNC", "").strip() != "1":
        automation = ensure_automation(state)
        minutes = interval_minutes or automation.get("wake_interval_minutes", 2)
        log_workflow_event(
            "codex_automation_sync_skipped",
            reason="launchagent_only",
            workflow_id=state["workflow_id"],
        )
        return {
            "deprecated": True,
            "scheduler": "launchagent",
            "interval_minutes": minutes,
            "active": active and not automation.get("paused"),
        }

    thread_id = os.environ.get("CURSOR_WORKFLOW_CODEX_THREAD_ID", "").strip()
    automation = ensure_automation(state)
    workflow_id = state["workflow_id"]
    automation_id = codex_automation_id(workflow_id)
    minutes = interval_minutes or automation.get("wake_interval_minutes", 2)
    if minutes <= 0:
        minutes = 2
    if not thread_id:
        automation["codex_sync_error"] = (
            "CURSOR_WORKFLOW_CODEX_THREAD_ID is not configured"
        )
        save_state(state)
        return None

    existing = read_codex_automation_meta(automation_id)
    created_at = existing.get("created_at") or int(time.time() * 1000)
    updated_at = int(time.time() * 1000)
    paused = automation.get("paused") or automation.get("stage") == "phase_done"
    status = "ACTIVE" if active and not paused else "PAUSED"
    rrule = f"FREQ=MINUTELY;INTERVAL={minutes}"
    prompt = codex_automation_prompt(workflow_id)
    toml_content = build_codex_automation_toml(
        automation_id=automation_id,
        workflow_id=workflow_id,
        status=status,
        rrule=rrule,
        thread_id=thread_id,
        created_at=created_at,
        updated_at=updated_at,
    )

    project_path = codex_automation_project_path()
    global_path = codex_automation_global_path(automation_id)
    global_error: str | None = None

    try:
        write_codex_automation_file(project_path, toml_content)
    except OSError as exc:
        automation["codex_sync_error"] = f"project automation write failed: {exc}"
        save_state(state)
        print(
            f"WORKFLOW_EVENT codex_automation_failed error={exc}",
            file=sys.stderr,
        )
        return None

    try:
        write_codex_automation_file(global_path, toml_content)
    except OSError as exc:
        global_error = str(exc)
        print(
            "WORKFLOW_EVENT codex_automation_global_skipped "
            f"error={global_error}",
            file=sys.stderr,
        )

    automation["codex_automation_id"] = automation_id
    automation["codex_automation_status"] = status
    automation["codex_automation_rrule"] = rrule
    automation["codex_automation_path"] = str(project_path)
    automation["codex_automation_global_path"] = str(global_path)
    automation["codex_automation_synced_at"] = now_iso()
    if global_error:
        automation["codex_sync_error"] = (
            f"global ~/.codex sync skipped: {global_error}. "
            f"Run: workflow install-codex-automation {workflow_id}"
        )
    else:
        automation.pop("codex_sync_error", None)
    save_state(state)

    result = {
        "automation_id": automation_id,
        "path": str(project_path),
        "global_path": str(global_path),
        "global_synced": global_error is None,
        "status": status,
        "rrule": rrule,
        "interval_minutes": minutes,
        "target_thread_id": thread_id,
    }
    print(
        "WORKFLOW_EVENT codex_automation_synced "
        f"id={automation_id} status={status} interval={minutes} "
        f"global_synced={result['global_synced']}"
    )
    db_synced = sync_codex_automation_db(
        automation_id=automation_id,
        workflow_id=workflow_id,
        prompt=prompt,
        status=status,
        rrule=rrule,
        minutes=minutes,
    )
    result["db_synced"] = db_synced
    return result


def codex_cli_path() -> Path | None:
    candidates = [
        Path("/Applications/Codex.app/Contents/Resources/codex"),
        Path(os.environ.get("CODEX_CLI", "")).expanduser(),
    ]
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    from shutil import which

    found = which("codex")
    return Path(found) if found else None


def codex_dev_db_path() -> Path:
    return CODEX_HOME / "sqlite" / "codex-dev.db"


def read_codex_global_state() -> dict[str, Any]:
    path = CODEX_HOME / ".codex-global-state.json"
    if not path.is_file():
        return {}
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return {}


def codex_thread_pinned(thread_id: str) -> bool | None:
    state = read_codex_global_state().get("electron-persisted-atom-state", {})
    pinned = state.get("pinned-thread-ids")
    if not isinstance(pinned, list):
        return None
    return thread_id in pinned


def codex_thread_has_heartbeat_permissions(thread_id: str) -> bool:
    state = read_codex_global_state().get("electron-persisted-atom-state", {})
    perms = state.get("heartbeat-thread-permissions-by-id", {})
    return isinstance(perms, dict) and thread_id in perms


def read_codex_db_automation(automation_id: str) -> dict[str, Any] | None:
    db_path = codex_dev_db_path()
    if not db_path.is_file():
        return None
    import sqlite3

    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    try:
        row = conn.execute(
            "SELECT id, status, next_run_at, last_run_at, rrule, cwds, updated_at "
            "FROM automations WHERE id = ?",
            (automation_id,),
        ).fetchone()
    finally:
        conn.close()
    return dict(row) if row else None


def sync_codex_automation_db(
    *,
    automation_id: str,
    workflow_id: str,
    prompt: str,
    status: str,
    rrule: str,
    minutes: int,
) -> bool:
    db_path = codex_dev_db_path()
    if not db_path.is_file():
        print(
            "WORKFLOW_EVENT codex_automation_db_skipped reason=missing_db",
            file=sys.stderr,
        )
        return False

    import sqlite3

    now_ms = int(time.time() * 1000)
    next_run_ms = now_ms + minutes * 60 * 1000
    cwds_json = json.dumps([str(ROOT)])
    name = f"{workflow_id} workflow"
    conn = sqlite3.connect(db_path)
    try:
        existing = conn.execute(
            "SELECT id FROM automations WHERE id = ?", (automation_id,)
        ).fetchone()
        if existing:
            conn.execute(
                """
                UPDATE automations
                SET name = ?, prompt = ?, status = ?, rrule = ?, cwds = ?,
                    next_run_at = ?, updated_at = ?
                WHERE id = ?
                """,
                (
                    name,
                    prompt,
                    status,
                    rrule,
                    cwds_json,
                    next_run_ms,
                    now_ms,
                    automation_id,
                ),
            )
        else:
            conn.execute(
                """
                INSERT INTO automations (
                    id, name, prompt, status, next_run_at, last_run_at,
                    cwds, rrule, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, NULL, ?, ?, ?, ?)
                """,
                (
                    automation_id,
                    name,
                    prompt,
                    status,
                    next_run_ms,
                    cwds_json,
                    rrule,
                    now_ms,
                    now_ms,
                ),
            )
        conn.commit()
    except sqlite3.Error as exc:
        print(
            f"WORKFLOW_EVENT codex_automation_db_failed error={exc}",
            file=sys.stderr,
        )
        return False
    finally:
        conn.close()
    print(
        "WORKFLOW_EVENT codex_automation_db_synced "
        f"id={automation_id} next_run_at={next_run_ms}"
    )
    return True


def codex_wake_prompt(workflow_id: str) -> str:
    runner = tracked_job_runner_path()
    tick_cmd = (
        f"CURSOR_WORKFLOW_HOME={WORKFLOW_HOME} "
        f"CURSOR_WORKFLOW_PROJECT={ROOT} "
        f"{runner} automation-tick {workflow_id}"
    )
    return (
        "Workflow heartbeat wake. Run exactly one shell command first:\n"
        f"{tick_cmd}\n\n"
        "Read the JSON output and obey stop_immediately:\n"
        "- NO_OP, SLEEP, DISPATCHED -> reply only 'sleep' or 'dispatched' and END.\n"
        "- CODEX_TASK -> perform exactly ONE task from payload instructions, then END.\n"
        "- After fix/revise-plan/implement/phase-plan command: DISPATCHED JSON -> "
        "reply only 'dispatched' and END. Never wait for Cursor.\n\n"
        f"{DISPATCH_STOP_RULE}"
    )


def dispatch_codex_thread_wake(
    state: dict[str, Any], workflow_id: str, *, background: bool = True
) -> dict[str, Any]:
    thread_id = os.environ.get("CURSOR_WORKFLOW_CODEX_THREAD_ID", "").strip()
    if not thread_id:
        die("CURSOR_WORKFLOW_CODEX_THREAD_ID is not configured")

    cli = codex_cli_path()
    if not cli:
        die("Codex CLI not found; install Codex Desktop or set CODEX_CLI")

    log_dir = STATE_ROOT / workflow_id / "codex-wake"
    log_dir.mkdir(parents=True, exist_ok=True)
    log_path = log_dir / f"wake-{now().strftime('%Y%m%dT%H%M%SZ')}.log"
    command = [
        str(cli),
        "exec",
        "-C",
        str(ROOT),
        "-s",
        "workspace-write",
        "resume",
        thread_id,
        codex_wake_prompt(workflow_id),
    ]
    env = os.environ.copy()
    env.setdefault("CODEX_HOME", str(CODEX_HOME))

    if background:
        log_handle = log_path.open("ab")
        process = subprocess.Popen(
            command,
            cwd=ROOT,
            stdin=subprocess.DEVNULL,
            stdout=log_handle,
            stderr=subprocess.STDOUT,
            start_new_session=True,
            env=env,
        )
        log_handle.close()
        automation = ensure_automation(state)
        automation["last_codex_wake_at"] = now_iso()
        automation["last_codex_wake_log"] = str(log_path)
        minutes = automation.get("wake_interval_minutes", 2)
        schedule_automation_wake(automation, minutes)
        save_state(state)
        payload = {
            "action": "CODEX_WAKE_DISPATCHED",
            "pid": process.pid,
            "log": str(log_path),
            "thread_id": thread_id,
        }
        print(
            f"WORKFLOW_EVENT codex_wake_dispatched workflow={workflow_id} "
            f"pid={process.pid} log={log_path}"
        )
        return payload

    result = subprocess.run(
        command,
        cwd=ROOT,
        capture_output=True,
        text=True,
        env=env,
        check=False,
    )
    log_path.write_text(result.stdout + result.stderr, encoding="utf-8")
    if result.returncode != 0:
        die(result.stderr.strip() or result.stdout.strip() or "codex exec resume failed")
    return {"action": "CODEX_WAKE_DONE", "log": str(log_path)}


def launchagent_loaded(workflow_id: str) -> bool:
    label = launchagent_label(workflow_id)
    result = subprocess.run(
        ["launchctl", "print", f"gui/{os.getuid()}/{label}"],
        capture_output=True,
        text=True,
        check=False,
    )
    return result.returncode == 0


def launchagent_log_mtime(workflow_id: str) -> datetime | None:
    log_path = STATE_ROOT / workflow_id / "codex-wake" / "launchagent.log"
    if not log_path.is_file():
        return None
    return datetime.fromtimestamp(log_path.stat().st_mtime, tz=timezone.utc)


def cursor_cli_status_ok() -> bool:
    result = subprocess.run(
        ["cursor", "agent", "status"],
        capture_output=True,
        text=True,
        check=False,
    )
    return result.returncode == 0


def build_automation_doctor_report(state: dict[str, Any]) -> dict[str, Any]:
    workflow_id = state["workflow_id"]
    automation = ensure_automation(state)
    thread_id = os.environ.get("CURSOR_WORKFLOW_CODEX_THREAD_ID", "").strip()
    runner = tracked_job_runner_path()

    issues: list[str] = []
    warnings: list[str] = []
    recommendations: list[str] = []

    if not thread_id:
        issues.append("CURSOR_WORKFLOW_CODEX_THREAD_ID is not set in .cursor-workflow.env")
    if not codex_cli_path():
        issues.append("Codex CLI not found at /Applications/Codex.app/Contents/Resources/codex")
    if not runner.is_file():
        issues.append(f"Tracked job runner missing: {runner}")
    if not launchagent_loaded(workflow_id):
        issues.append(
            f"LaunchAgent not loaded. Run: workflow install-scheduler {workflow_id}"
        )

    log_mtime = launchagent_log_mtime(workflow_id)
    if log_mtime is None:
        warnings.append("LaunchAgent log not found yet")
    elif not automation.get("paused"):
        age = now() - log_mtime
        if age > timedelta(minutes=2):
            issues.append(
                f"LaunchAgent log stale ({int(age.total_seconds())}s ago); "
                "scheduler may not be running"
            )

    if not cursor_cli_status_ok():
        issues.append("cursor agent status failed — Cursor CLI unavailable")

    if not telegram_config():
        warnings.append("Telegram not configured (notifications disabled)")

    phase_id = automation.get("active_phase_id")
    if phase_id and phase_id in state.get("phases", {}):
        phase = state["phases"][phase_id]
        expected_stage = infer_automation_stage(state, phase_id)
        if (
            automation.get("stage") != expected_stage
            and not phase.get("active_job")
            and not automation.get("paused")
        ):
            warnings.append(
                f"automation stage {automation.get('stage')} != "
                f"expected {expected_stage} for phase status {phase['status']}"
            )

    recommendations.append(
        f"Primary scheduler: workflow install-scheduler {workflow_id}"
    )
    recommendations.append(
        "Codex Desktop must stay open for codex exec resume; "
        "enable Settings -> Prevent sleep while running."
    )
    recommendations.append(
        "Heartbeat toml/sqlite sync is deprecated; use LaunchAgent only."
    )

    return {
        "workflow_id": workflow_id,
        "thread_id": thread_id or None,
        "stage": automation.get("stage"),
        "paused": automation.get("paused", False),
        "pause_reason": automation.get("pause_reason"),
        "next_wake_at": automation.get("next_wake_at"),
        "launchagent_label": launchagent_label(workflow_id),
        "launchagent_loaded": launchagent_loaded(workflow_id),
        "launchagent_log_mtime": log_mtime.isoformat() if log_mtime else None,
        "job_runner": str(runner),
        "cursor_cli_ok": cursor_cli_status_ok(),
        "consecutive_job_failures": automation.get("consecutive_job_failures", 0),
        "issues": issues,
        "warnings": warnings,
        "recommendations": recommendations,
        "healthy": not issues,
    }


def command_automation_doctor(args: argparse.Namespace) -> None:
    state = load_state(args.workflow_id)
    print(json.dumps(build_automation_doctor_report(state), ensure_ascii=False, indent=2))


def command_codex_wake(args: argparse.Namespace) -> None:
    validate_workflow_env("CURSOR_WORKFLOW_CODEX_THREAD_ID")
    state = load_state(args.workflow_id)
    automation = ensure_automation(state)
    if not automation.get("enabled", True):
        print(json.dumps({"action": "SKIP", "reason": "automation_disabled"}))
        return
    if automation.get("paused") and not args.force:
        print(
            json.dumps(
                {
                    "action": "SKIP",
                    "reason": "automation_paused",
                    "pause_reason": automation.get("pause_reason"),
                }
            )
        )
        return
    if automation_should_sleep(automation) and not args.force:
        print(
            json.dumps(
                {
                    "action": "SKIP",
                    "reason": "not_due",
                    "wake_at": automation.get("next_wake_at"),
                },
                ensure_ascii=False,
            )
        )
        return
    lock_handle, acquired = acquire_codex_wake_lock(args.workflow_id)
    if not acquired:
        print(json.dumps({"action": "SKIP", "reason": "wake_in_progress"}))
        return
    try:
        payload = dispatch_codex_thread_wake(
            state, args.workflow_id, background=not args.foreground
        )
        print(json.dumps(payload, ensure_ascii=False))
    finally:
        release_codex_wake_lock(lock_handle)


def launchagent_label(workflow_id: str) -> str:
    safe = re.sub(r"[^A-Za-z0-9.-]+", "-", workflow_id).strip("-")
    return f"com.mb.{safe}.codex-wake"


def launchagent_plist_path(workflow_id: str) -> Path:
    return Path.home() / "Library" / "LaunchAgents" / f"{launchagent_label(workflow_id)}.plist"


def build_launchagent_plist(workflow_id: str) -> str:
    runner = tracked_job_runner_path()
    label = launchagent_label(workflow_id)
    log_path = STATE_ROOT / workflow_id / "codex-wake" / "launchagent.log"
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key>
  <string>{label}</string>
  <key>ProgramArguments</key>
  <array>
    <string>{runner}</string>
    <string>codex-wake</string>
    <string>{workflow_id}</string>
  </array>
  <key>EnvironmentVariables</key>
  <dict>
    <key>CURSOR_WORKFLOW_HOME</key>
    <string>{WORKFLOW_HOME}</string>
    <key>CURSOR_WORKFLOW_PROJECT</key>
    <string>{ROOT}</string>
  </dict>
  <key>StartInterval</key>
  <integer>60</integer>
  <key>RunAtLoad</key>
  <true/>
  <key>StandardOutPath</key>
  <string>{log_path}</string>
  <key>StandardErrorPath</key>
  <string>{log_path}</string>
</dict>
</plist>
"""


def command_install_codex_wake_launchagent(args: argparse.Namespace) -> None:
    validate_workflow_env("CURSOR_WORKFLOW_CODEX_THREAD_ID")
    load_state(args.workflow_id)
    path = launchagent_plist_path(args.workflow_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    wake_log = STATE_ROOT / args.workflow_id / "codex-wake"
    wake_log.mkdir(parents=True, exist_ok=True)
    path.write_text(build_launchagent_plist(args.workflow_id), encoding="utf-8")
    uid = os.getuid()
    label = launchagent_label(args.workflow_id)
    subprocess.run(["launchctl", "bootout", f"gui/{uid}", str(path)], check=False)
    subprocess.run(["launchctl", "bootstrap", f"gui/{uid}", str(path)], check=True)
    subprocess.run(["launchctl", "enable", f"gui/{uid}/{label}"], check=False)
    log_workflow_event("codex_wake_launchagent_installed", path=str(path))


def command_install_scheduler(args: argparse.Namespace) -> None:
    command_install_codex_wake_launchagent(args)
    state = load_state(args.workflow_id)
    report = build_automation_doctor_report(state)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    if not report["healthy"]:
        die("scheduler installed but automation-doctor reports issues")


def command_migrate_automation(args: argparse.Namespace) -> None:
    reconcile_dead_jobs()
    state = load_state(args.workflow_id)
    automation = ensure_automation(state)
    actions: list[str] = []

    phase_id = automation.get("active_phase_id") or resolve_active_phase_id(state)
    if phase_id:
        expected = infer_automation_stage(state, phase_id)
        if automation.get("stage") != expected and not automation.get("paused"):
            actions.append(
                f"stage {automation.get('stage')} -> {expected}"
            )
            automation["stage"] = expected
            automation["active_phase_id"] = phase_id

    for pid, phase in state.get("phases", {}).items():
        job_path = artifact_dir(state["workflow_id"], pid) / "active-job.json"
        if job_path.is_file() and phase.get("status") not in CURSOR_RUNNING_STATUSES:
            job_path.unlink()
            phase.pop("active_job", None)
            actions.append(f"cleared stale active-job for {pid}")

    automation_id = codex_automation_id(state["workflow_id"])
    global_dir = codex_automation_global_dir(automation_id)
    if global_dir.is_symlink():
        global_dir.unlink()
        actions.append(f"removed deprecated symlink {global_dir}")

    if automation.get("paused") and automation.get("pause_reason", "").startswith(
        "circuit_breaker"
    ):
        actions.append("paused by circuit breaker — run automation-resume after fix")

    save_state(state)
    command_install_codex_wake_launchagent(
        argparse.Namespace(workflow_id=args.workflow_id)
    )
    print(
        json.dumps(
            {"workflow_id": args.workflow_id, "actions": actions},
            ensure_ascii=False,
            indent=2,
        )
    )


def command_reconcile(args: argparse.Namespace) -> None:
    reconcile_dead_jobs()
    state = load_state(args.workflow_id)
    automation = ensure_automation(state)
    actions: list[str] = []
    phase_id = automation.get("active_phase_id")
    if phase_id and phase_id in state.get("phases", {}):
        phase = state["phases"][phase_id]
        expected = infer_automation_stage(state, phase_id)
        if automation.get("stage") != expected and not phase.get("active_job"):
            actions.append(f"stage -> {expected}")
            automation["stage"] = expected
            save_state(state)
    report = build_automation_doctor_report(state)
    print(
        json.dumps(
            {"actions": actions, "doctor": report},
            ensure_ascii=False,
            indent=2,
        )
    )


def command_health(args: argparse.Namespace) -> None:
    state = load_state(args.workflow_id)
    report = build_automation_doctor_report(state)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    if not report["healthy"]:
        raise SystemExit(1)


def command_preflight(args: argparse.Namespace) -> None:
    validate_workflow_env("CURSOR_WORKFLOW_CODEX_THREAD_ID")
    state = load_state(args.workflow_id)
    phase = get_phase(state, args.phase_id)
    ensure_dispatch_allowed(state, force=args.force)
    if not phase.get("chat_id"):
        die(f"phase {args.phase_id} has no chat_id")
    if args.action in {"implement", "fix"} and not cursor_cli_status_ok():
        die("cursor agent status failed")
    print(
        json.dumps(
            {
                "ok": True,
                "workflow_id": args.workflow_id,
                "phase_id": args.phase_id,
                "action": args.action,
                "phase_status": phase["status"],
            },
            ensure_ascii=False,
        )
    )


def command_smoke_test(args: argparse.Namespace) -> None:
    validate_workflow_env("CURSOR_WORKFLOW_CODEX_THREAD_ID")
    state = load_state(args.workflow_id)
    steps: list[dict[str, Any]] = []

    runner = tracked_job_runner_path()
    steps.append({"check": "job_runner", "ok": runner.is_file()})

    loaded = launchagent_loaded(args.workflow_id)
    steps.append({"check": "launchagent", "ok": loaded})
    if not loaded:
        command_install_scheduler(argparse.Namespace(workflow_id=args.workflow_id))
        loaded = launchagent_loaded(args.workflow_id)
        steps.append({"check": "launchagent_after_install", "ok": loaded})

    report = build_automation_doctor_report(state)
    steps.append({"check": "doctor", "ok": report["healthy"], "report": report})

    tick_env = os.environ.copy()
    tick_env.setdefault("CURSOR_WORKFLOW_HOME", str(WORKFLOW_HOME))
    tick_env.setdefault("CURSOR_WORKFLOW_PROJECT", str(ROOT))
    tick = subprocess.run(
        [
            sys.executable,
            str(SCRIPT_PATH),
            "automation-tick",
            args.workflow_id,
        ],
        cwd=ROOT,
        capture_output=True,
        text=True,
        env=tick_env,
        check=False,
    )
    tick_output = tick.stdout.strip()
    tick_json_line = next(
        (line for line in reversed(tick_output.splitlines()) if line.startswith("{")),
        "",
    )
    tick_ok = tick.returncode == 0 and bool(tick_json_line)
    if tick_ok:
        try:
            json.loads(tick_json_line)
        except json.JSONDecodeError:
            tick_ok = False
    steps.append(
        {
            "check": "automation_tick",
            "ok": tick_ok,
            "stderr": tick.stderr.strip() or None,
        }
    )

    all_ok = all(step["ok"] for step in steps)
    print(json.dumps({"ok": all_ok, "steps": steps}, ensure_ascii=False, indent=2))
    if not all_ok:
        raise SystemExit(1)


def command_uninstall_codex_wake_launchagent(args: argparse.Namespace) -> None:
    path = launchagent_plist_path(args.workflow_id)
    uid = os.getuid()
    if path.is_file():
        subprocess.run(["launchctl", "bootout", f"gui/{uid}", str(path)], check=False)
        path.unlink()
    print(f"WORKFLOW_EVENT codex_wake_launchagent_removed path={path}")


def command_install_codex_automation(args: argparse.Namespace) -> None:
    print(
        "WORKFLOW_EVENT codex_automation_deprecated "
        "use install-scheduler instead (LaunchAgent-only)",
        file=sys.stderr,
    )
    state = load_state(args.workflow_id)
    automation_id = codex_automation_id(state["workflow_id"])
    project_dir = codex_automation_project_dir()
    global_dir = codex_automation_global_dir(automation_id)
    project_dir.mkdir(parents=True, exist_ok=True)

    if global_dir.exists() or global_dir.is_symlink():
        if global_dir.is_symlink():
            print(f"WORKFLOW_EVENT codex_automation_link_exists path={global_dir}")
            return
        die(
            f"global automation path already exists and is not a symlink: {global_dir}"
        )

    global_dir.parent.mkdir(parents=True, exist_ok=True)
    global_dir.symlink_to(project_dir, target_is_directory=True)
    sync_codex_automation(
        state,
        active=not state.get("automation", {}).get("paused", False),
        interval_minutes=state.get("automation", {}).get("wake_interval_minutes", 2),
    )
    print(
        f"WORKFLOW_EVENT codex_automation_installed link={global_dir} "
        f"target={project_dir}"
    )


def schedule_automation_wake_and_sync(
    state: dict[str, Any],
    automation: dict[str, Any],
    minutes: int,
    *,
    stage: str | None = None,
) -> dict[str, Any] | None:
    schedule_automation_wake(automation, minutes, stage=stage)
    save_state(state)
    return sync_codex_automation(state, active=True, interval_minutes=minutes)


def automation_should_sleep(automation: dict[str, Any]) -> bool:
    wake_at = automation.get("next_wake_at")
    if not wake_at:
        return False
    return now() < parse_iso_datetime(wake_at)


def cursor_job_active(phase: dict[str, Any]) -> bool:
    return (
        phase.get("status") in CURSOR_RUNNING_STATUSES
        or bool(phase.get("active_job"))
    )


def git_diff_stat(worktree: Path) -> str:
    result = run(["git", "diff", "--stat", "HEAD"], cwd=worktree, check=False)
    stat = result.stdout.strip()
    if stat:
        return stat
    untracked = run(
        ["git", "ls-files", "--others", "--exclude-standard"],
        cwd=worktree,
        check=False,
    ).stdout.strip()
    if untracked:
        return f"{len(untracked.splitlines())} untracked file(s)"
    return "(no changes)"


def git_diff_paths(worktree: Path) -> list[str]:
    changed = run(["git", "diff", "--name-only", "HEAD"], cwd=worktree, check=False)
    paths = [line.strip() for line in changed.stdout.splitlines() if line.strip()]
    untracked = run(
        ["git", "ls-files", "--others", "--exclude-standard"],
        cwd=worktree,
        check=False,
    )
    paths.extend(line.strip() for line in untracked.stdout.splitlines() if line.strip())
    return sorted(set(paths))


def format_summary_message(
    state: dict[str, Any],
    phase_id: str,
    body: str,
    *,
    footer: str = "",
) -> str:
    phase = get_phase(state, phase_id)
    title = state["workflow_id"].replace("-", " ").title()
    lines = [f"{title} · {phase_id}", "", body.strip()]
    if footer:
        lines.extend(["", footer.strip()])
    lines.extend(
        [
            "",
            "---",
            (
                f"workflow: {state['workflow_id']} | "
                f"{phase['status']} | plan r{phase.get('plan_revision', 0)} "
                f"| impl r{phase.get('implementation_revision', 0)}"
            ),
        ]
    )
    return "\n".join(lines)


def tick_response(payload: dict[str, Any]) -> None:
    print(json.dumps(payload, ensure_ascii=False))


def tick_notify_key(payload: dict[str, Any]) -> str:
    parts = [
        payload.get("action", ""),
        payload.get("reason", ""),
        payload.get("task", ""),
        payload.get("command", ""),
        payload.get("phase_id", ""),
        payload.get("phase_status", ""),
        payload.get("stage", ""),
    ]
    return "|".join(str(part) for part in parts)


def build_tick_summary(
    state: dict[str, Any], payload: dict[str, Any]
) -> str | None:
    action = payload.get("action")
    phase_id = payload.get("phase_id") or state.get("automation", {}).get(
        "active_phase_id"
    )
    if not phase_id or phase_id not in state.get("phases", {}):
        if action == "CODEX_TASK" and payload.get("task") == "bootstrap":
            return (
                f"{state['workflow_id'].replace('-', ' ').title()}\n\n"
                "Стадия: bootstrap\n"
                "Codex должен запустить планирование первой фазы.\n"
                "Следующий шаг: phase-plan, затем STOP."
            )
        return None

    phase = get_phase(state, phase_id)
    minutes = state.get("automation", {}).get("wake_interval_minutes", 2)
    stage = payload.get("stage") or state.get("automation", {}).get("stage", "-")

    if action == "CODEX_TASK":
        task = payload.get("task", "")
        task_labels = {
            "review_plan": "review плана",
            "review_implement": "review реализации",
            "bootstrap": "старт workflow",
        }
        return (
            f"Стадия: {stage}\n"
            f"Codex: {task_labels.get(task, task)} для {phase_id}.\n"
            f"Статус фазы: {phase['status']}\n"
            "Codex выполняет одну задачу и сразу останавливается."
        )

    if action == "DISPATCHED":
        command = payload.get("command", "cursor")
        label = CURSOR_ACTION_LABELS.get(command, command)
        return (
            f"Стадия: {stage}\n"
            f"Запущено в фоне: {label} ({phase_id}).\n"
            f"PID/log: см. WORKFLOW_EVENT {command}_started\n"
            f"Codex: НЕ ждите завершения. Следующая проверка через ~{payload.get('next_wake_minutes', minutes)} мин."
        )

    if action == "SLEEP":
        reason = payload.get("reason", "")
        if reason == "waiting_for_schedule":
            return None
        reason_label = TICK_REASON_LABELS.get(reason, reason)
        return (
            f"Стадия: {stage}\n"
            f"{reason_label} ({phase_id}).\n"
            f"Статус: {phase['status']}\n"
            f"Codex: НЕ ждите — generation STOP. Проверка через ~{minutes} мин."
        )

    if action == "NO_OP" and payload.get("reason") == "phase_done":
        return (
            f"Фаза {phase_id} завершена.\n"
            "Automation на паузе или ждёт вашего действия."
        )

    return None


def maybe_notify_tick_state(
    state: dict[str, Any], payload: dict[str, Any]
) -> dict[str, Any]:
    automation = ensure_automation(state)
    if action := payload.get("action"):
        payload["stop_immediately"] = action in {"NO_OP", "SLEEP", "DISPATCHED"}
        payload["background"] = action in {"SLEEP", "DISPATCHED"} or (
            action == "SLEEP" and payload.get("reason") != "waiting_for_schedule"
        )
    message = build_tick_summary(state, payload)
    if message:
        payload["message"] = message
    if not message:
        return payload

    notify_key = tick_notify_key(payload)
    if automation.get("last_notified_key") == notify_key:
        return payload

    phase_id = payload.get("phase_id") or automation.get("active_phase_id")
    if phase_id and phase_id in state.get("phases", {}):
        notify_telegram(format_summary_message(state, phase_id, message))
    else:
        notify_telegram(f"{state['workflow_id']}\n\n{message}")

    automation["last_notified_key"] = notify_key
    automation["last_summary"] = message
    save_state(state)
    payload["telegram_sent"] = True
    return payload


def notify_cursor_dispatch(
    state: dict[str, Any],
    phase_id: str,
    action: str,
    *,
    wake_minutes: int,
    log_path: str,
    pid: int,
) -> None:
    label = CURSOR_ACTION_LABELS.get(action, action)
    stage = state.get("automation", {}).get("stage", "-")
    body = (
        f"Стадия: {stage}\n"
        f"Запущено в фоне: {label}.\n"
        f"PID: {pid}\n"
        f"Log: {log_path}\n"
        f"Codex: команда вернулась сразу — НЕ ждите Cursor здесь.\n"
        f"Следующая проверка automation через ~{wake_minutes} мин."
    )
    notify_telegram(format_summary_message(state, phase_id, body))
    automation = ensure_automation(state)
    automation["last_summary"] = body
    automation["last_notified_key"] = f"dispatch|{action}|{phase_id}|{pid}"
    save_state(state)


def build_codex_task(
    state: dict[str, Any],
    phase_id: str | None,
    task: str,
    *,
    instructions: str,
    extra: dict[str, Any] | None = None,
) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "action": "CODEX_TASK",
        "task": task,
        "workflow_id": state["workflow_id"],
        "phase_id": phase_id,
        "instructions": instructions,
    }
    if phase_id and phase_id in state.get("phases", {}):
        phase = get_phase(state, phase_id)
        payload["phase_status"] = phase["status"]
        payload["phase_title"] = phase["title"]
        payload["plan_revision"] = phase.get("plan_revision", 0)
        payload["impl_revision"] = phase.get("implementation_revision", 0)
    if task in {"review_plan", "review_implement", "bootstrap"}:
        read_paths: list[str] = []
        if phase_id and phase_id in state.get("phases", {}):
            phase = get_phase(state, phase_id)
            if phase.get("plan_file"):
                read_paths.append(phase["plan_file"])
        if task == "bootstrap" or not read_paths:
            read_paths.append(state["master_plan"])
        payload["read_paths"] = read_paths
    if task == "review_implement" and phase_id:
        worktree = workspace(state)
        payload["diff_stat"] = git_diff_stat(worktree)
        payload["diff_paths"] = git_diff_paths(worktree)
        automation = ensure_automation(state)
        payload["threshold"] = automation.get("impl_quality_threshold", 9.5)
    if extra:
        payload.update(extra)
    payload["dispatch_rule"] = DISPATCH_STOP_RULE
    return payload


def dispatch_start_implement(state: dict[str, Any], phase_id: str) -> dict[str, Any]:
    validate_workflow_env()
    phase = get_phase(state, phase_id)
    if phase["status"] != PLAN_APPROVED:
        die(f"implement requires {PLAN_APPROVED}, got {phase['status']}")
    if not (workspace(state) / phase["plan_file"]).is_file():
        die(f"phase plan is missing: {phase['plan_file']}")
    dispatch_cursor_job(state, phase_id, "implement")
    automation = ensure_automation(state)
    return {
        "action": "DISPATCHED",
        "command": "implement",
        "workflow_id": state["workflow_id"],
        "phase_id": phase_id,
        "next_wake_minutes": 5,
        "stage": automation["stage"],
        "background": True,
        "stop_immediately": True,
    }


def handle_automation_tick(state: dict[str, Any]) -> dict[str, Any]:
    automation = ensure_automation(state)
    if not automation.get("enabled", True):
        return {"action": "NO_OP", "reason": "automation_disabled"}
    if automation.get("paused"):
        return {
            "action": "NO_OP",
            "reason": "paused",
            "pause_reason": automation.get("pause_reason"),
        }

    stage = automation.get("stage", "bootstrap")
    if stage == "phase_done":
        return {"action": "NO_OP", "reason": "phase_done"}

    if automation_should_sleep(automation):
        return {
            "action": "SLEEP",
            "reason": "waiting_for_schedule",
            "wake_at": automation.get("next_wake_at"),
            "stage": stage,
        }

    phase_id = automation.get("active_phase_id")
    if not phase_id:
        if not state.get("phases"):
            return build_codex_task(
                state,
                None,
                "bootstrap",
                instructions=(
                    "Verify the master plan exists in the checkout. Start the first "
                    "phase with phase-plan if needed. "
                    f"{DISPATCH_STOP_RULE}"
                ),
            )
        phase_id = sorted(state["phases"])[0]
        automation["active_phase_id"] = phase_id
        save_state(state)

    phase = get_phase(state, phase_id)
    if phase["status"] == USER_TEST:
        return {
            "action": "NO_OP",
            "reason": "awaiting_user_test",
            "phase_id": phase_id,
            "phase_status": phase["status"],
            "stop_immediately": True,
        }
    if cursor_job_active(phase):
        minutes = automation.get("wake_interval_minutes", 2)
        schedule_automation_wake(automation, minutes)
        save_state(state)
        return {
            "action": "SLEEP",
            "reason": "cursor_job_active",
            "phase_id": phase_id,
            "phase_status": phase["status"],
            "stage": automation.get("stage"),
            "wake_at": automation["next_wake_at"],
            "background": True,
            "stop_immediately": True,
        }

    if stage == "review_plan":
        if phase["status"] in {"planning", "plan_revising"}:
            automation["stage"] = "wait_cursor_plan"
            schedule_automation_wake(automation, 2)
            save_state(state)
            return {
                "action": "SLEEP",
                "reason": "cursor_planning",
                "phase_id": phase_id,
                "phase_status": phase["status"],
                "stage": automation["stage"],
                "wake_at": automation["next_wake_at"],
                "background": True,
                "stop_immediately": True,
            }
        if phase["status"] == PLAN_REVIEW:
            return build_codex_task(
                state,
                phase_id,
                "review_plan",
                instructions=(
                    "Read only read_paths. Score the plan 0-10. If < 10, run revise-plan "
                    "with concrete feedback only, then obey dispatch rule. "
                    "If 10, run approve-plan only, then STOP."
                ),
            )
        if phase["status"] == PLAN_APPROVED:
            automation["stage"] = "cooldown_after_approve"
            save_state(state)
            stage = "cooldown_after_approve"
        else:
            automation["stage"] = "wait_cursor_plan"
            schedule_automation_wake(automation, 2)
            save_state(state)
            return {
                "action": "SLEEP",
                "reason": "waiting_for_plan",
                "phase_id": phase_id,
                "phase_status": phase["status"],
                "stage": automation["stage"],
                "wake_at": automation["next_wake_at"],
                "background": True,
                "stop_immediately": True,
            }

    if stage == "bootstrap":
        return build_codex_task(
            state,
            phase_id,
            "bootstrap",
            instructions=(
                "Verify the master plan exists. If phase planning has not started, "
                f"run phase-plan only. {DISPATCH_STOP_RULE}"
            ),
        )

    if stage == "wait_cursor_plan":
        if phase["status"] in {"planning", "plan_revising"}:
            schedule_automation_wake(automation, 2)
            save_state(state)
            return {
                "action": "SLEEP",
                "reason": "cursor_planning",
                "phase_id": phase_id,
                "phase_status": phase["status"],
                "stage": automation.get("stage"),
                "wake_at": automation["next_wake_at"],
                "background": True,
                "stop_immediately": True,
            }
        if phase["status"] == PLAN_REVIEW:
            automation["stage"] = "review_plan"
            save_state(state)
            return build_codex_task(
                state,
                phase_id,
                "review_plan",
                instructions=(
                    "Read only read_paths. Score the plan 0-10. If < 10, run revise-plan "
                    "with concrete feedback only, then obey dispatch rule. "
                    "If 10, run approve-plan only, then STOP."
                ),
            )
        schedule_automation_wake(automation, 2)
        save_state(state)
        return {
            "action": "SLEEP",
            "reason": "waiting_for_plan",
            "phase_id": phase_id,
            "phase_status": phase["status"],
            "stage": automation.get("stage"),
            "wake_at": automation["next_wake_at"],
            "background": True,
            "stop_immediately": True,
        }

    if stage == "cooldown_after_approve":
        return dispatch_start_implement(state, phase_id)

    if stage == "start_implement":
        return dispatch_start_implement(state, phase_id)

    if stage == "wait_cursor_implement":
        if phase["status"] == "implementing":
            schedule_automation_wake(automation, 5)
            save_state(state)
            return {
                "action": "SLEEP",
                "reason": "cursor_implementing",
                "phase_id": phase_id,
                "phase_status": phase["status"],
                "stage": automation.get("stage"),
                "wake_at": automation["next_wake_at"],
                "background": True,
                "stop_immediately": True,
            }
        if phase["status"] == IMPLEMENTATION_REVIEW:
            automation["stage"] = "review_implement"
            save_state(state)
            return build_codex_task(
                state,
                phase_id,
                "review_implement",
                instructions=(
                    "Read only read_paths and diff_paths. Score implementation 0-10. "
                    "If score < threshold, run fix with concrete feedback only, "
                    f"then obey dispatch rule. If score >= threshold, run phase-ready "
                    "with --score and --summary (Russian), then STOP."
                ),
            )
        schedule_automation_wake(automation, 5)
        save_state(state)
        return {
            "action": "SLEEP",
            "reason": "waiting_for_implementation",
            "phase_id": phase_id,
            "phase_status": phase["status"],
            "stage": automation.get("stage"),
            "wake_at": automation["next_wake_at"],
            "background": True,
            "stop_immediately": True,
        }

    if stage == "review_implement":
        if phase["status"] == IMPLEMENTATION_REVIEW:
            return build_codex_task(
                state,
                phase_id,
                "review_implement",
                instructions=(
                    "Read only read_paths and diff_paths. Score implementation 0-10. "
                    "If score < threshold, run fix with concrete feedback only, "
                    f"then obey dispatch rule. If score >= threshold, run phase-ready "
                    "with --score and --summary (Russian), then STOP."
                ),
            )
        automation["stage"] = "wait_cursor_implement"
        schedule_automation_wake(automation, 5)
        save_state(state)
        return {
            "action": "SLEEP",
            "reason": "implementation_not_ready",
            "phase_id": phase_id,
            "phase_status": phase["status"],
            "stage": automation.get("stage"),
            "wake_at": automation["next_wake_at"],
            "background": True,
            "stop_immediately": True,
        }

    if stage == "wait_cursor_fix":
        if phase["status"] == "implementation_fixing":
            schedule_automation_wake(automation, 5)
            save_state(state)
            return {
                "action": "SLEEP",
                "reason": "cursor_fixing",
                "phase_id": phase_id,
                "phase_status": phase["status"],
                "stage": automation.get("stage"),
                "wake_at": automation["next_wake_at"],
                "background": True,
                "stop_immediately": True,
            }
        if phase["status"] == IMPLEMENTATION_REVIEW:
            automation["stage"] = "review_implement"
            save_state(state)
            return build_codex_task(
                state,
                phase_id,
                "review_implement",
                instructions=(
                    "Read only read_paths and diff_paths. Score implementation 0-10. "
                    "If score < threshold, run fix with concrete feedback only, "
                    f"then obey dispatch rule. If score >= threshold, run phase-ready "
                    "with --score and --summary (Russian), then STOP."
                ),
            )
        schedule_automation_wake(automation, 5)
        save_state(state)
        return {
            "action": "SLEEP",
            "reason": "waiting_for_fix",
            "phase_id": phase_id,
            "phase_status": phase["status"],
            "stage": automation.get("stage"),
            "wake_at": automation["next_wake_at"],
            "background": True,
            "stop_immediately": True,
        }

    return {"action": "NO_OP", "reason": f"unknown_stage:{stage}"}


def command_migrate_to_current_branch(args: argparse.Namespace) -> None:
    state = load_state(args.workflow_id)
    branch = current_branch()
    state["schema_version"] = SCHEMA_VERSION
    state["worktree"] = str(ROOT)
    state["execution_mode"] = "current_branch"
    state["branch"] = branch
    state.pop("base", None)
    if "base_commit" not in state:
        state["base_commit"] = run(["git", "rev-parse", "HEAD"]).stdout.strip()

    phase_ids = sorted(state.get("phases", {}))
    active_phase = phase_ids[0] if phase_ids else None
    if active_phase:
        state["automation"] = default_automation(state, active_phase)
        automation = state["automation"]
        automation["next_wake_at"] = now_iso()
        if automation["stage"] in {
            "wait_cursor_implement",
            "review_implement",
            "wait_cursor_fix",
        }:
            automation["wake_interval_minutes"] = 5

    save_state(state)
    print(
        f"WORKFLOW_EVENT migrated workflow={args.workflow_id} "
        f"branch={branch} worktree={ROOT}"
    )
    if active_phase:
        print(f"automation_stage={state['automation']['stage']}")


def command_events_purge_stale(args: argparse.Namespace) -> None:
    pending = events_dir("pending")
    archived = events_dir("history")
    removed = 0
    for path in sorted(pending.glob("*.json")):
        event = json.loads(path.read_text(encoding="utf-8"))
        if args.workflow_id and event.get("workflow_id") != args.workflow_id:
            continue
        target = archived / path.name
        if target.exists():
            target.unlink()
        path.replace(target)
        removed += 1
    print(f"WORKFLOW_EVENT events_purged count={removed}")


def command_automation_tick(args: argparse.Namespace) -> None:
    validate_workflow_env("CURSOR_WORKFLOW_CODEX_THREAD_ID")
    reconcile_dead_jobs()
    command_telegram_poll(argparse.Namespace())
    state = load_state(args.workflow_id)
    payload = maybe_notify_tick_state(state, handle_automation_tick(state))
    tick_response(payload)


def command_automation_advance(args: argparse.Namespace) -> None:
    state = load_state(args.workflow_id)
    automation = ensure_automation(state)
    stage = validate_id(args.stage, "STAGE")
    if stage not in AUTOMATION_STAGES:
        die(f"unknown automation stage: {stage}")
    minutes = args.wake_minutes
    if minutes <= 0:
        die("wake-minutes must be positive")
    sync_result = schedule_automation_wake_and_sync(
        state, automation, minutes, stage=stage
    )
    if args.summary:
        automation["last_summary"] = args.summary.strip()
        save_state(state)
    print(
        f"WORKFLOW_EVENT automation_advanced workflow={args.workflow_id} "
        f"stage={stage} wake_minutes={minutes}"
    )
    if sync_result:
        print(json.dumps({"codex_automation": sync_result}, ensure_ascii=False))


def command_automation_pause(args: argparse.Namespace) -> None:
    state = load_state(args.workflow_id)
    automation = ensure_automation(state)
    automation["paused"] = True
    automation["pause_reason"] = (args.reason or "manual_pause").strip()
    save_state(state)
    sync_codex_automation(state, active=False)
    reason = automation["pause_reason"]
    phase_id = automation.get("active_phase_id")
    if phase_id and phase_id in state.get("phases", {}):
        body = f"Automation paused.\nReason: {reason}"
        notify_telegram(format_summary_message(state, phase_id, body))
    else:
        notify_telegram(
            f"{state['workflow_id']}\nAutomation paused.\nReason: {reason}"
        )
    print(f"WORKFLOW_EVENT automation_paused workflow={args.workflow_id}")


def command_automation_resume(args: argparse.Namespace) -> None:
    state = load_state(args.workflow_id)
    automation = ensure_automation(state)
    phase_id = automation.get("active_phase_id")
    if not phase_id and state.get("phases"):
        phase_id = sorted(state["phases"])[0]
        automation["active_phase_id"] = phase_id
    automation["paused"] = False
    automation["pause_reason"] = None
    if phase_id:
        automation["stage"] = infer_automation_stage(state, phase_id)
    automation["next_wake_at"] = now_iso()
    minutes = automation.get("wake_interval_minutes", 2)
    sync_result = schedule_automation_wake_and_sync(state, automation, minutes)
    print(
        f"WORKFLOW_EVENT automation_resumed workflow={args.workflow_id} "
        f"stage={automation.get('stage')}"
    )
    if sync_result:
        print(json.dumps({"codex_automation": sync_result}, ensure_ascii=False))


def command_notify_summary(args: argparse.Namespace) -> None:
    state = load_state(args.workflow_id)
    phase_id = validate_id(args.phase_id, "PHASE_ID")
    summary = joined(args.summary, "summary")
    message = format_summary_message(state, phase_id, summary)
    notify_telegram(message)
    automation = ensure_automation(state)
    automation["last_summary"] = summary
    automation["last_action_at"] = now_iso()
    save_state(state)
    print(f"WORKFLOW_EVENT summary_sent workflow={args.workflow_id} phase={phase_id}")


def command_automation_sync(args: argparse.Namespace) -> None:
    state = load_state(args.workflow_id)
    automation = ensure_automation(state)
    active = not automation.get("paused") and automation.get("stage") != "phase_done"
    minutes = args.wake_minutes or automation.get("wake_interval_minutes", 2)
    result = sync_codex_automation(state, active=active, interval_minutes=minutes)
    if not result:
        die("failed to sync Codex automation; set CURSOR_WORKFLOW_CODEX_THREAD_ID")
    print(json.dumps(result, ensure_ascii=False))


def command_phase_ready(args: argparse.Namespace) -> None:
    state = load_state(args.workflow_id)
    phase = get_phase(state, args.phase_id)
    if phase["status"] not in {IMPLEMENTATION_REVIEW, "implementation_fixing"}:
        die(
            f"phase-ready requires {IMPLEMENTATION_REVIEW} or implementation_fixing, "
            f"got {phase['status']}"
        )
    score = args.score
    if score is not None and (score < 0 or score > 10):
        die("score must be between 0 and 10")
    phase["status"] = PHASE_READY
    phase["ready_at"] = now_iso()
    if score is not None:
        phase["ready_score"] = score
    automation = ensure_automation(state)
    if score is not None:
        automation["last_score"] = score
    automation["paused"] = True
    automation["pause_reason"] = "phase_ready"
    automation["stage"] = "phase_done"
    if args.summary:
        automation["last_summary"] = args.summary.strip()
    save_state(state)
    sync_codex_automation(state, active=False)
    summary = args.summary or (
        f"Phase {args.phase_id} is ready for your review and commit."
    )
    if score is not None:
        summary = f"Оценка реализации: {score}/10\n\n{summary}"
    notify_telegram(format_summary_message(state, args.phase_id, summary))
    emit_event(
        state,
        "phase_ready_for_user",
        phase_id=args.phase_id,
        details={"score": score},
        actionable=False,
        notify=False,
    )
    print(
        f"WORKFLOW_EVENT phase_ready workflow={state['workflow_id']} "
        f"phase={args.phase_id} score={score}"
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Asynchronous Codex-led workflow for Cursor Agent"
    )
    sub = parser.add_subparsers(dest="command", required=True)

    init = sub.add_parser("init")
    init.add_argument("workflow_id")
    init.add_argument("master_plan")
    init.set_defaults(func=command_init)

    plan = sub.add_parser("phase-plan")
    plan.add_argument("workflow_id")
    plan.add_argument("phase_id")
    plan.add_argument("title")
    plan.add_argument("instructions", nargs=argparse.REMAINDER)
    plan.add_argument("--force", action="store_true")
    plan.set_defaults(func=command_phase_plan)

    revise = sub.add_parser("revise-plan")
    revise.add_argument("workflow_id")
    revise.add_argument("phase_id")
    revise.add_argument("feedback", nargs=argparse.REMAINDER)
    revise.add_argument("--force", action="store_true")
    revise.set_defaults(func=command_revise_plan)

    approve = sub.add_parser("approve-plan")
    approve.add_argument("workflow_id")
    approve.add_argument("phase_id")
    approve.set_defaults(func=command_approve_plan)

    implement = sub.add_parser("implement")
    implement.add_argument("workflow_id")
    implement.add_argument("phase_id")
    implement.add_argument("--force", action="store_true")
    implement.set_defaults(func=command_implement)

    fix = sub.add_parser("fix")
    fix.add_argument("workflow_id")
    fix.add_argument("phase_id")
    fix.add_argument("feedback", nargs=argparse.REMAINDER)
    fix.add_argument("--force", action="store_true")
    fix.set_defaults(func=command_fix)

    commit = sub.add_parser("commit-phase")
    commit.add_argument("workflow_id")
    commit.add_argument("phase_id")
    commit.add_argument("--message")
    commit.set_defaults(func=command_commit_phase)

    accept = sub.add_parser("accept-test")
    accept.add_argument("workflow_id")
    accept.add_argument("phase_id")
    accept.set_defaults(func=command_accept_test)

    status = sub.add_parser("status")
    status.add_argument("workflow_id")
    status.add_argument("--json", action="store_true")
    status.set_defaults(func=command_status)

    show_plan = sub.add_parser("show-plan")
    show_plan.add_argument("workflow_id")
    show_plan.add_argument("phase_id")
    show_plan.set_defaults(func=command_show_plan)

    show_result = sub.add_parser("show-result")
    show_result.add_argument("workflow_id")
    show_result.add_argument("phase_id")
    show_result.set_defaults(func=command_show_result)

    ask_user = sub.add_parser("ask-user")
    ask_user.add_argument("workflow_id")
    ask_user.add_argument("phase_id")
    ask_user.add_argument("question", nargs=argparse.REMAINDER)
    ask_user.add_argument("--target", choices=("codex", "cursor"), default="codex")
    ask_user.add_argument("--option", action="append")
    ask_user.add_argument("--reason")
    ask_user.add_argument(
        "--resume-action",
        choices=("plan", "revise-plan", "implement", "fix"),
    )
    ask_user.set_defaults(func=command_ask_user)

    telegram_poll = sub.add_parser("telegram-poll")
    telegram_poll.set_defaults(func=command_telegram_poll)

    answer_question = sub.add_parser("answer-question")
    answer_question.add_argument("question_id")
    answer_question.add_argument("answer", nargs=argparse.REMAINDER)
    answer_question.set_defaults(func=command_answer_question)

    next_event = sub.add_parser("next-event")
    next_event.add_argument("--claim", action="store_true")
    next_event.add_argument("--stale-minutes", type=int, default=60)
    next_event.set_defaults(func=command_next_event)

    ack = sub.add_parser("ack-event")
    ack.add_argument("event_id")
    ack.set_defaults(func=command_ack_event)

    list_command = sub.add_parser("list")
    list_command.set_defaults(func=command_list)

    project_info = sub.add_parser("project-info")
    project_info.set_defaults(func=command_project_info)

    migrate = sub.add_parser("migrate-to-current-branch")
    migrate.add_argument("workflow_id")
    migrate.set_defaults(func=command_migrate_to_current_branch)

    purge = sub.add_parser("events-purge-stale")
    purge.add_argument("workflow_id", nargs="?")
    purge.set_defaults(func=command_events_purge_stale)

    tick = sub.add_parser("automation-tick")
    tick.add_argument("workflow_id")
    tick.set_defaults(func=command_automation_tick)

    advance = sub.add_parser("automation-advance")
    advance.add_argument("workflow_id")
    advance.add_argument("--stage", required=True)
    advance.add_argument("--wake-minutes", type=int, required=True)
    advance.add_argument("--summary")
    advance.set_defaults(func=command_automation_advance)

    pause = sub.add_parser("automation-pause")
    pause.add_argument("workflow_id")
    pause.add_argument("--reason")
    pause.set_defaults(func=command_automation_pause)

    resume = sub.add_parser("automation-resume")
    resume.add_argument("workflow_id")
    resume.set_defaults(func=command_automation_resume)

    sync = sub.add_parser("automation-sync")
    sync.add_argument("workflow_id")
    sync.add_argument("--wake-minutes", type=int)
    sync.set_defaults(func=command_automation_sync)

    install = sub.add_parser("install-codex-automation")
    install.add_argument("workflow_id")
    install.set_defaults(func=command_install_codex_automation)

    doctor = sub.add_parser("automation-doctor")
    doctor.add_argument("workflow_id")
    doctor.set_defaults(func=command_automation_doctor)

    codex_wake = sub.add_parser("codex-wake")
    codex_wake.add_argument("workflow_id")
    codex_wake.add_argument(
        "--force",
        action="store_true",
        help="Wake Codex even if workflow next_wake_at has not elapsed",
    )
    codex_wake.add_argument(
        "--foreground",
        action="store_true",
        help="Run codex exec resume in foreground (default: background)",
    )
    codex_wake.set_defaults(func=command_codex_wake)

    install_wake = sub.add_parser("install-codex-wake-launchagent")
    install_wake.add_argument("workflow_id")
    install_wake.set_defaults(func=command_install_codex_wake_launchagent)

    install_scheduler = sub.add_parser("install-scheduler")
    install_scheduler.add_argument("workflow_id")
    install_scheduler.set_defaults(func=command_install_scheduler)

    migrate_auto = sub.add_parser("migrate-automation")
    migrate_auto.add_argument("workflow_id")
    migrate_auto.set_defaults(func=command_migrate_automation)

    reconcile_cmd = sub.add_parser("reconcile")
    reconcile_cmd.add_argument("workflow_id")
    reconcile_cmd.set_defaults(func=command_reconcile)

    health = sub.add_parser("health")
    health.add_argument("workflow_id")
    health.set_defaults(func=command_health)

    preflight = sub.add_parser("preflight")
    preflight.add_argument("workflow_id")
    preflight.add_argument("phase_id")
    preflight.add_argument(
        "action", choices=("plan", "revise-plan", "implement", "fix")
    )
    preflight.add_argument("--force", action="store_true")
    preflight.set_defaults(func=command_preflight)

    smoke = sub.add_parser("smoke-test")
    smoke.add_argument("workflow_id")
    smoke.set_defaults(func=command_smoke_test)

    uninstall_wake = sub.add_parser("uninstall-codex-wake-launchagent")
    uninstall_wake.add_argument("workflow_id")
    uninstall_wake.set_defaults(func=command_uninstall_codex_wake_launchagent)

    notify = sub.add_parser("notify-summary")
    notify.add_argument("workflow_id")
    notify.add_argument("phase_id")
    notify.add_argument("summary", nargs=argparse.REMAINDER)
    notify.set_defaults(func=command_notify_summary)

    ready = sub.add_parser("phase-ready")
    ready.add_argument("workflow_id")
    ready.add_argument("phase_id")
    ready.add_argument("--score", type=float)
    ready.add_argument("--summary")
    ready.set_defaults(func=command_phase_ready)

    internal = sub.add_parser("_run-job")
    internal.add_argument("workflow_id")
    internal.add_argument("phase_id")
    internal.add_argument(
        "action", choices=("plan", "revise-plan", "implement", "fix", "answer")
    )
    internal.add_argument("--feedback")
    internal.add_argument("--feedback-file")
    internal.set_defaults(func=command_run_job)
    return parser


def main() -> None:
    args = build_parser().parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
