#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=./lib/common.sh
source "$SCRIPT_DIR/lib/common.sh"

JOB=""
GPU="L4"
TIMEOUT="900"
KEEP=0
EXPORT_LOG=""
LOCAL_SCRIPT=""
REMOTE_CMD=""
SNIPE_ROUNDS="1"
SNIPE_INTERVAL="30"
CUSTOM_CONFIG=""
OFF_PEAK_ONLY=0
RELAY_T4=0
declare -a UPLOADS=()
declare -a DOWNLOADS=()

usage() {
  cat <<'EOF'
Usage: run-isolated.sh --job NAME (--script FILE | --cmd CMD) [OPTIONS]

Run a Colab workload in an isolated session state file with automatic cleanup.

Options:
      --job NAME              Unique job / session name (required)
      --gpu LIST              GPU or comma-separated priority (default: L4)
      --timeout SEC           colab exec idle timeout seconds (default: 900)
      --keep                  Keep VM alive after completion
      --export-log FILE.ipynb Export notebook archive via colab log on exit
      --snipe-rounds N        Max snipe rounds for acquisition (default: 1)
      --snipe-interval SEC    Seconds between snipe rounds (default: 30)
      --off-peak-only         Wait for UTC+8 off-peak GPU window before sniping
      --relay-t4              Acquire fallback T4 while polling and stop it upon primary acquire
      --upload LOCAL:REMOTE   Upload local file to Colab path before running (repeatable)
      --download REMOTE:LOCAL Download Colab file to local path after running (repeatable)
      --config PATH           Override isolated sessions.json path
      --script LOCAL.py       Local Python/notebook file to run via colab exec
      --cmd REMOTE_CMD        One-shot shell command to run via colab ssh
  -h, --help                  Show this help
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --job)
      JOB="${2:-}"
      shift 2
      ;;
    --gpu)
      GPU="${2:-}"
      shift 2
      ;;
    --timeout)
      TIMEOUT="${2:-}"
      shift 2
      ;;
    --keep)
      KEEP=1
      shift
      ;;
    --export-log)
      EXPORT_LOG="${2:-}"
      shift 2
      ;;
    --snipe-rounds)
      SNIPE_ROUNDS="${2:-}"
      shift 2
      ;;
    --snipe-interval)
      SNIPE_INTERVAL="${2:-}"
      shift 2
      ;;
    --off-peak-only)
      OFF_PEAK_ONLY=1
      shift
      ;;
    --relay-t4)
      RELAY_T4=1
      shift
      ;;
    --upload)
      UPLOADS+=("${2:-}")
      shift 2
      ;;
    --download)
      DOWNLOADS+=("${2:-}")
      shift 2
      ;;
    --config)
      CUSTOM_CONFIG="${2:-}"
      shift 2
      ;;
    --script)
      LOCAL_SCRIPT="${2:-}"
      shift 2
      ;;
    --cmd)
      REMOTE_CMD="${2:-}"
      shift 2
      ;;
    -h|--help)
      usage
      exit 0
      ;;
    *)
      log_err "Unknown option: $1"
      usage >&2
      exit 2
      ;;
  esac
done

if [[ -z "$JOB" ]]; then
  log_err "--job NAME is required."
  usage >&2
  exit 2
fi

if [[ -n "$LOCAL_SCRIPT" && -n "$REMOTE_CMD" ]] || [[ -z "$LOCAL_SCRIPT" && -z "$REMOTE_CMD" ]]; then
  log_err "Specify exactly one of --script or --cmd."
  usage >&2
  exit 2
fi

if [[ -n "$LOCAL_SCRIPT" && ! -f "$LOCAL_SCRIPT" ]]; then
  log_err "Script file not found: $LOCAL_SCRIPT"
  exit 2
fi

for spec in "${UPLOADS[@]}"; do
  if [[ "$spec" != *:* ]]; then
    log_err "Invalid --upload spec '${spec}'. Expected LOCAL:REMOTE."
    exit 2
  fi
  local_p="${spec%%:*}"
  remote_p="${spec#*:}"
  if [[ -z "$local_p" || -z "$remote_p" ]]; then
    log_err "Invalid --upload spec '${spec}'. Expected LOCAL:REMOTE."
    exit 2
  fi
  if [[ ! -e "$local_p" ]]; then
    log_err "Upload path not found: ${local_p}"
    exit 2
  fi
done

for spec in "${DOWNLOADS[@]}"; do
  if [[ "$spec" != *:* ]]; then
    log_err "Invalid --download spec '${spec}'. Expected REMOTE:LOCAL."
    exit 2
  fi
  remote_p="${spec%%:*}"
  local_p="${spec#*:}"
  if [[ -z "$remote_p" || -z "$local_p" ]]; then
    log_err "Invalid --download spec '${spec}'. Expected REMOTE:LOCAL."
    exit 2
  fi
done

require_colab

if [[ -n "$CUSTOM_CONFIG" ]]; then
  COLAB_CONFIG="$CUSTOM_CONFIG"
else
  SESSIONS_DIR="${COLAB_SESSIONS_DIR:-$(repo_root_dir)/.colab-sessions}"
  mkdir -p "$SESSIONS_DIR"
  COLAB_CONFIG="${SESSIONS_DIR}/${JOB}.sessions.json"
fi
mkdir -p "$(dirname "$COLAB_CONFIG")"

SESSION_CREATED=0

cleanup() {
  local exit_code=$?
  if [[ "$SESSION_CREATED" -eq 1 ]]; then
    if [[ -n "$EXPORT_LOG" ]]; then
      mkdir -p "$(dirname "$EXPORT_LOG")"
      log_info "Exporting session notebook log to ${EXPORT_LOG}..."
      colab_cmd log -s "$JOB" -o "$EXPORT_LOG" || true
    fi
    if [[ "$KEEP" -eq 0 ]]; then
      log_info "Stopping session '${JOB}' (config: ${COLAB_CONFIG})..."
      colab_cmd stop -s "$JOB" || true
      if [[ "$RELAY_T4" -eq 1 ]]; then
        colab_cmd stop -s "${JOB}-t4" || true
      fi
      colab_cmd sessions || true
      colab_cmd usage || true
    else
      log_warn "--keep set; leaving '${JOB}' running. Stop manually with:"
      log_warn "  colab --config '${COLAB_CONFIG}' stop -s '${JOB}'"
    fi
  elif [[ "$KEEP" -eq 0 && "$RELAY_T4" -eq 1 && -f "$COLAB_CONFIG" ]]; then
    log_info "Cleaning up aborted relay session in '${COLAB_CONFIG}'..."
    colab_cmd stop --all || true
  fi
  return "$exit_code"
}
trap cleanup EXIT

log_info "Starting isolated job '${JOB}' with state file '${COLAB_CONFIG}'..."
snipe_args=(
  --config "$COLAB_CONFIG"
  --session "$JOB"
  --gpus "$GPU"
  --max-rounds "$SNIPE_ROUNDS"
  --interval "$SNIPE_INTERVAL"
)
if [[ "$OFF_PEAK_ONLY" -eq 1 ]]; then
  snipe_args+=(--off-peak-only)
fi
if [[ "$RELAY_T4" -eq 1 ]]; then
  snipe_args+=(--relay-t4 --stop-relay-on-acquire)
fi

"$SCRIPT_DIR/snipe-gpu.sh" "${snipe_args[@]}"

SESSION_CREATED=1

log_info "Verifying allocated GPU via nvidia-smi..."
printf '!nvidia-smi\n' | colab_cmd exec -s "$JOB" --timeout 60

for spec in "${UPLOADS[@]}"; do
  local_p="${spec%%:*}"
  remote_p="${spec#*:}"
  log_info "Uploading '${local_p}' -> '${remote_p}'..."
  colab_cmd upload -s "$JOB" "$local_p" "$remote_p"
done

if [[ -n "$LOCAL_SCRIPT" ]]; then
  log_info "Executing script '${LOCAL_SCRIPT}' (idle timeout ${TIMEOUT}s)..."
  colab_cmd exec -s "$JOB" --timeout "$TIMEOUT" -f "$LOCAL_SCRIPT"
else
  log_info "Executing remote SSH command..."
  colab_cmd ssh -s "$JOB" -- bash -lc "$REMOTE_CMD"
fi

for spec in "${DOWNLOADS[@]}"; do
  remote_p="${spec%%:*}"
  local_p="${spec#*:}"
  mkdir -p "$(dirname "$local_p")"
  log_info "Downloading '${remote_p}' -> '${local_p}'..."
  colab_cmd download -s "$JOB" "$remote_p" "$local_p"
done

log_info "Job '${JOB}' finished."
