#!/usr/bin/env bash
set -euo pipefail

usage() {
  cat <<'EOF'
Usage:
  scripts/cursor_worker.sh status
  scripts/cursor_worker.sh models
  scripts/cursor_worker.sh create-chat
  scripts/cursor_worker.sh ask [options] "question"
  scripts/cursor_worker.sh plan [options] "task"
  scripts/cursor_worker.sh run [options] "task"
  scripts/cursor_worker.sh continue [options] ["follow-up"]
  scripts/cursor_worker.sh worktree [options] "task"

Commands:
  status      Show Cursor Agent auth status.
  models      List available Cursor models.
  create-chat Create a persistent Cursor chat and print its ID.
  ask         Read-only Q&A mode.
  plan        Read-only planning mode.
  run         Headless agent with write/shell tools available.
  continue    Continue the previous Cursor Agent session.
  worktree    Run in an isolated Cursor git worktree.

Options:
  --workspace PATH       Workspace directory. Default: current directory.
  --model MODEL          Cursor model. Default: auto.
  --chat-id ID           Continue a specific persistent Cursor chat.
  --format FORMAT        text, json, or stream-json. Default: text.
  --stream               Stream partial output. Requires --format stream-json.
  --force                Force allow commands unless explicitly denied.
  --sandbox MODE         enabled or disabled.
  --worktree-name NAME   Name for Cursor worktree mode.
  --worktree-base REF    Base branch/ref for Cursor worktree mode.
  --no-trust             Do not pass --trust.
  -h, --help             Show this help.

Examples:
  scripts/cursor_worker.sh ask "Какие риски в текущем плане?"
  scripts/cursor_worker.sh plan "Спланируй рефакторинг поиска"
  scripts/cursor_worker.sh run --format json "Исправь flaky test и запусти проверку"
  scripts/cursor_worker.sh worktree --worktree-name search-fix "Сделай черновой фикс"
EOF
}

die() {
  printf 'cursor_worker: %s\n' "$*" >&2
  exit 1
}

need_cursor() {
  command -v cursor >/dev/null 2>&1 || die "cursor CLI is not installed or not in PATH"
}

join_prompt() {
  if [[ $# -eq 0 ]]; then
    die "prompt is required"
  fi
  printf '%s' "$*"
}

cmd="${1:-}"
if [[ -z "$cmd" || "$cmd" == "-h" || "$cmd" == "--help" ]]; then
  usage
  exit 0
fi
shift || true

need_cursor

workspace="$(pwd)"
model="auto"
format="text"
trust=1
force=0
stream=0
sandbox=""
worktree_name=""
worktree_base=""
chat_id=""

agent_args=(agent --print)

while [[ $# -gt 0 ]]; do
  case "$1" in
    --workspace)
      [[ $# -ge 2 ]] || die "--workspace requires a path"
      workspace="$2"
      shift 2
      ;;
    --model)
      [[ $# -ge 2 ]] || die "--model requires a model name"
      model="$2"
      shift 2
      ;;
    --chat-id)
      [[ $# -ge 2 ]] || die "--chat-id requires a Cursor chat ID"
      chat_id="$2"
      shift 2
      ;;
    --format)
      [[ $# -ge 2 ]] || die "--format requires text, json, or stream-json"
      format="$2"
      shift 2
      ;;
    --stream)
      stream=1
      shift
      ;;
    --force|--yolo)
      force=1
      shift
      ;;
    --sandbox)
      [[ $# -ge 2 ]] || die "--sandbox requires enabled or disabled"
      sandbox="$2"
      shift 2
      ;;
    --worktree-name)
      [[ $# -ge 2 ]] || die "--worktree-name requires a name"
      worktree_name="$2"
      shift 2
      ;;
    --worktree-base)
      [[ $# -ge 2 ]] || die "--worktree-base requires a ref"
      worktree_base="$2"
      shift 2
      ;;
    --no-trust)
      trust=0
      shift
      ;;
    -h|--help)
      usage
      exit 0
      ;;
    --)
      shift
      break
      ;;
    -*)
      die "unknown option: $1"
      ;;
    *)
      break
      ;;
  esac
done

case "$cmd" in
  status)
    exec cursor agent status
    ;;
  models)
    exec cursor agent models
    ;;
  create-chat)
    exec cursor agent create-chat
    ;;
  about)
    exec cursor agent about
    ;;
  ask)
    agent_args+=(--mode ask)
    ;;
  plan)
    agent_args+=(--mode plan)
    ;;
  run)
    ;;
  continue)
    agent_args+=(--continue)
    ;;
  worktree)
    if [[ -n "$worktree_name" ]]; then
      agent_args+=(--worktree "$worktree_name")
    else
      agent_args+=(--worktree)
    fi
    [[ -n "$worktree_base" ]] && agent_args+=(--worktree-base "$worktree_base")
    ;;
  *)
    die "unknown command: $cmd"
    ;;
esac

[[ "$format" =~ ^(text|json|stream-json)$ ]] || die "--format must be text, json, or stream-json"
[[ "$sandbox" =~ ^$|^(enabled|disabled)$ ]] || die "--sandbox must be enabled or disabled"
[[ "$stream" -eq 0 || "$format" == "stream-json" ]] || die "--stream requires --format stream-json"
[[ -d "$workspace" ]] || die "workspace does not exist: $workspace"

agent_args+=(--output-format "$format")
agent_args+=(--workspace "$workspace")
[[ -n "$chat_id" ]] && agent_args+=(--resume "$chat_id")
[[ "$trust" -eq 1 ]] && agent_args+=(--trust)
[[ -n "$model" ]] && agent_args+=(--model "$model")
[[ "$force" -eq 1 ]] && agent_args+=(--force)
[[ "$stream" -eq 1 ]] && agent_args+=(--stream-partial-output)
[[ -n "$sandbox" ]] && agent_args+=(--sandbox "$sandbox")

if [[ "$cmd" == "continue" && $# -eq 0 ]]; then
  exec cursor "${agent_args[@]}"
fi

prompt="$(join_prompt "$@")"
exec cursor "${agent_args[@]}" "$prompt"
