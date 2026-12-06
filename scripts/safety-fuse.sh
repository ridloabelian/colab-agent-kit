#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=./lib/common.sh
source "$SCRIPT_DIR/lib/common.sh"

AFTER=""
AT_TIME=""
LOG_FILE="./logs/safety-fuse.log"
PID_FILE="./logs/safety-fuse.pid"
PID_FILE_EXPLICIT=0
SESSIONS_DIR="${COLAB_SESSIONS_DIR:-$(repo_root_dir)/.colab-sessions}"
SCAN_SESSIONS=1
DETACH=0
ACTION="arm"
IS_DETACHED_CHILD="${_FUSE_DETACHED:-0}"
declare -a EXTRA_CONFIGS=()

usage() {
  cat <<'EOF'
Usage: safety-fuse.sh (--after DURATION | --at HH:MM | --status | --cancel) [OPTIONS]

Independent local watchdog that shuts down all Colab sessions when the timer
fires—protecting Compute Units even if an AI Agent crashes or loses quota.

Options:
      --after DURATION     Wait duration (e.g., 2h, 45m, 90s, 1h30m, 2h15m30s, 60)
      --at HH:MM           Stop at next local 24h wall-clock time (e.g., 23:30)
      --config PATH        Additional isolated sessions.json to stop (repeatable)
      --sessions-dir DIR   Auto-scan *.sessions.json on trigger (default: .colab-sessions)
      --no-scan-sessions   Disable automatic scan of --sessions-dir on trigger
      --log FILE           Log path (default: ./logs/safety-fuse.log)
      --pid-file FILE      PID file path for --detach/--status/--cancel (default: ./logs/safety-fuse.pid)
      --detach             Background via nohup so it survives terminal/Agent exit
      --status             Check whether detached safety fuse in --pid-file is running
      --cancel             Stop running detached safety fuse in --pid-file and remove PID file
  -h, --help               Show this help
EOF
}

parse_duration_secs() {
  local raw="$1"
  local total=0
  if [[ "$raw" =~ ^[0-9]+$ ]]; then
    total=$((10#$raw))
  elif [[ -n "$raw" && "$raw" =~ ^([0-9]+[hH])?([0-9]+[mM])?([0-9]+[sS])?$ ]]; then
    local h_part="${BASH_REMATCH[1]}"
    local m_part="${BASH_REMATCH[2]}"
    local s_part="${BASH_REMATCH[3]}"
    if [[ -n "$h_part" ]]; then
      total=$((total + 10#${h_part%[hH]} * 3600))
    fi
    if [[ -n "$m_part" ]]; then
      total=$((total + 10#${m_part%[mM]} * 60))
    fi
    if [[ -n "$s_part" ]]; then
      total=$((total + 10#${s_part%[sS]}))
    fi
  else
    log_err "Invalid duration '${raw}'. Use e.g. 90s, 45m, 2h, or 1h30m."
    return 2
  fi

  if (( total <= 0 )); then
    log_err "Duration must be greater than 0s (got '${raw}')."
    return 2
  fi
  printf '%s\n' "$total"
}

seconds_until_hhmm() {
  python3 - "$1" <<'PY'
import datetime, sys
hhmm = sys.argv[1]
parts = hhmm.split(":")
if len(parts) != 2:
    raise SystemExit(2)
h, m = int(parts[0]), int(parts[1])
if not (0 <= h <= 23 and 0 <= m <= 59):
    raise SystemExit(2)
now = datetime.datetime.now()
target = now.replace(hour=h, minute=m, second=0, microsecond=0)
if target <= now:
    target += datetime.timedelta(days=1)
print(max(1, int((target - now).total_seconds())))
PY
}

canonical_path() {
  local p="$1"
  if [[ -d "$(dirname "$p")" ]]; then
    printf '%s/%s\n' "$(cd "$(dirname "$p")" && pwd)" "$(basename "$p")"
  else
    printf '%s\n' "$p"
  fi
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --after)
      AFTER="${2:-}"
      shift 2
      ;;
    --at)
      AT_TIME="${2:-}"
      shift 2
      ;;
    --config)
      EXTRA_CONFIGS+=("${2:-}")
      shift 2
      ;;
    --sessions-dir)
      SESSIONS_DIR="${2:-}"
      shift 2
      ;;
    --no-scan-sessions)
      SCAN_SESSIONS=0
      shift
      ;;
    --log)
      LOG_FILE="${2:-}"
      shift 2
      ;;
    --pid-file)
      PID_FILE="${2:-}"
      PID_FILE_EXPLICIT=1
      shift 2
      ;;
    --detach)
      DETACH=1
      shift
      ;;
    --status)
      ACTION="status"
      shift
      ;;
    --cancel)
      ACTION="cancel"
      shift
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

if [[ "$ACTION" == "status" ]]; then
  if [[ ! -f "$PID_FILE" ]]; then
    log_info "Safety fuse is not running (no PID file: ${PID_FILE})."
    exit 1
  fi
  pid="$(tr -d '[:space:]' < "$PID_FILE")"
  if [[ "$pid" =~ ^[0-9]+$ ]] && kill -0 "$pid" 2>/dev/null; then
    log_info "Safety fuse is running (PID: ${pid}, pid-file: ${PID_FILE})."
    exit 0
  fi
  log_warn "Safety fuse is not running (stale PID file: ${PID_FILE})."
  exit 1
fi

if [[ "$ACTION" == "cancel" ]]; then
  if [[ ! -f "$PID_FILE" ]]; then
    log_info "No active safety fuse PID file at ${PID_FILE}."
    exit 0
  fi
  pid="$(tr -d '[:space:]' < "$PID_FILE")"
  if [[ "$pid" =~ ^[0-9]+$ ]] && kill -0 "$pid" 2>/dev/null; then
    kill "$pid" 2>/dev/null || true
    log_info "Cancelled safety fuse (PID: ${pid})."
  else
    log_info "Removed stale safety fuse PID file (${PID_FILE})."
  fi
  rm -f "$PID_FILE"
  exit 0
fi

if [[ -n "$AFTER" && -n "$AT_TIME" ]]; then
  log_err "Specify either --after or --at, not both."
  exit 2
fi
if [[ -z "$AFTER" && -z "$AT_TIME" ]]; then
  log_err "One of --after or --at is required."
  usage >&2
  exit 2
fi

require_colab
mkdir -p "$(dirname "$LOG_FILE")"

if [[ -n "$AFTER" ]]; then
  if ! SLEEP_SECS="$(parse_duration_secs "$AFTER")"; then
    exit 2
  fi
else
  if ! SLEEP_SECS="$(seconds_until_hhmm "$AT_TIME")"; then
    log_err "Invalid --at time '${AT_TIME}'. Expected HH:MM (24-hour)."
    exit 2
  fi
fi

if [[ "$DETACH" -eq 1 ]]; then
  declare -a CHILD_ARGS=()
  if [[ -n "$AFTER" ]]; then
    CHILD_ARGS+=(--after "$AFTER")
  else
    CHILD_ARGS+=(--at "$AT_TIME")
  fi
  CHILD_ARGS+=(--log "$LOG_FILE" --pid-file "$PID_FILE" --sessions-dir "$SESSIONS_DIR")
  if [[ "$SCAN_SESSIONS" -eq 0 ]]; then
    CHILD_ARGS+=(--no-scan-sessions)
  fi
  for cfg in "${EXTRA_CONFIGS[@]}"; do
    CHILD_ARGS+=(--config "$cfg")
  done

  mkdir -p "$(dirname "$PID_FILE")"
  _FUSE_DETACHED=1 COLAB_BIN="$COLAB_BIN" COLAB_SESSIONS_DIR="$SESSIONS_DIR" \
    nohup "$0" "${CHILD_ARGS[@]}" </dev/null >>"$LOG_FILE" 2>&1 &
  pid=$!
  printf '%s\n' "$pid" >"$PID_FILE"
  log_info "Safety fuse armed in background (PID: ${pid}, trigger in ${SLEEP_SECS}s)."
  log_info "Log file: ${LOG_FILE}"
  log_info "PID file: ${PID_FILE}"
  log_info "Cancel early with: $0 --cancel --pid-file '${PID_FILE}'"
  exit 0
fi

cleanup_pid_file() {
  if [[ "$IS_DETACHED_CHILD" == "1" || "$PID_FILE_EXPLICIT" -eq 1 ]]; then
    if [[ -f "$PID_FILE" ]]; then
      local recorded
      recorded="$(tr -d '[:space:]' < "$PID_FILE" || true)"
      if [[ "$recorded" == "$$" ]]; then
        rm -f "$PID_FILE"
      fi
    fi
  fi
}
trap cleanup_pid_file EXIT

fuse_log() {
  local line
  line="[$(_ts_utc)] $*"
  printf '%s\n' "$line" >&2
  if [[ "$IS_DETACHED_CHILD" != "1" ]]; then
    printf '%s\n' "$line" >>"$LOG_FILE"
  fi
}

run_and_log() {
  local out rc
  set +e
  out="$(colab_cmd "$@" 2>&1)"
  rc=$?
  set -e
  if [[ -n "$out" ]]; then
    while IFS= read -r line; do
      fuse_log "  $line"
    done <<<"$out"
  fi
  fuse_log "  (command 'colab $*' exited with ${rc})"
  return 0
}

fuse_log "Safety fuse armed: stopping Colab sessions after ${SLEEP_SECS}s (extra configs: ${#EXTRA_CONFIGS[@]}, scan-dir: ${SESSIONS_DIR})."
sleep "$SLEEP_SECS"
fuse_log "Safety fuse triggered! Stopping all Colab sessions..."

COLAB_CONFIG=""
fuse_log "Stopping default Colab config sessions..."
run_and_log stop --all

declare -A SEEN_CFGS=()
declare -a ALL_CFGS=()

add_cfg() {
  local cfg="$1"
  [[ -n "$cfg" ]] || return 0
  local canon
  canon="$(canonical_path "$cfg")"
  if [[ -z "${SEEN_CFGS[$canon]:-}" ]]; then
    SEEN_CFGS["$canon"]=1
    ALL_CFGS+=("$cfg")
  fi
}

for cfg in "${EXTRA_CONFIGS[@]}"; do
  add_cfg "$cfg"
done

if [[ "$SCAN_SESSIONS" -eq 1 && -d "$SESSIONS_DIR" ]]; then
  for cfg in "$SESSIONS_DIR"/*.sessions.json; do
    [[ -f "$cfg" ]] || continue
    add_cfg "$cfg"
  done
fi

for cfg in "${ALL_CFGS[@]}"; do
  COLAB_CONFIG="$cfg"
  fuse_log "Stopping isolated config sessions (${cfg})..."
  run_and_log stop --all
done

COLAB_CONFIG=""
fuse_log "Post-stop check: colab sessions"
run_and_log sessions
fuse_log "Post-stop check: colab usage"
run_and_log usage
fuse_log "Safety fuse completed."
