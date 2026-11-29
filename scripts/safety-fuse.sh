#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=./lib/common.sh
source "$SCRIPT_DIR/lib/common.sh"

AFTER=""
AT_TIME=""
LOG_FILE="./logs/safety-fuse.log"
DETACH=0
IS_DETACHED_CHILD="${_FUSE_DETACHED:-0}"
declare -a EXTRA_CONFIGS=()

usage() {
  cat <<'EOF'
Usage: safety-fuse.sh (--after DURATION | --at HH:MM) [OPTIONS]

Independent local watchdog that shuts down all Colab sessions when the timer
fires—protecting Compute Units even if an AI Agent crashes or loses quota.

Options:
      --after DURATION     Wait duration before stopping (e.g., 2h, 45m, 90s, 60)
      --at HH:MM           Stop at next local 24h wall-clock time (e.g., 23:30)
      --config PATH        Additional isolated sessions.json to stop (repeatable)
      --log FILE           Log path (default: ./logs/safety-fuse.log)
      --detach             Background via nohup so it survives terminal/Agent exit
  -h, --help               Show this help
EOF
}

parse_duration_secs() {
  local raw="$1"
  if [[ "$raw" =~ ^([0-9]+)([smhSMH]?)$ ]]; then
    local val="${BASH_REMATCH[1]}"
    local unit="${BASH_REMATCH[2],,}"
    case "$unit" in
      ""|s) printf '%s\n' "$val" ;;
      m) printf '%s\n' "$((val * 60))" ;;
      h) printf '%s\n' "$((val * 3600))" ;;
    esac
  else
    log_err "Invalid duration '${raw}'. Use e.g. 90s, 45m, 2h."
    return 2
  fi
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
    --log)
      LOG_FILE="${2:-}"
      shift 2
      ;;
    --detach)
      DETACH=1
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
  SLEEP_SECS="$(parse_duration_secs "$AFTER")"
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
  CHILD_ARGS+=(--log "$LOG_FILE")
  for cfg in "${EXTRA_CONFIGS[@]}"; do
    CHILD_ARGS+=(--config "$cfg")
  done

  _FUSE_DETACHED=1 COLAB_BIN="$COLAB_BIN" nohup "$0" "${CHILD_ARGS[@]}" </dev/null >>"$LOG_FILE" 2>&1 &
  pid=$!
  log_info "Safety fuse armed in background (PID: ${pid}, trigger in ${SLEEP_SECS}s)."
  log_info "Log file: ${LOG_FILE}"
  log_info "Cancel early with: kill ${pid}"
  exit 0
fi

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

fuse_log "Safety fuse armed: stopping Colab sessions after ${SLEEP_SECS}s (extra configs: ${#EXTRA_CONFIGS[@]})."
sleep "$SLEEP_SECS"
fuse_log "Safety fuse triggered! Stopping all Colab sessions..."

COLAB_CONFIG=""
fuse_log "Stopping default Colab config sessions..."
run_and_log stop --all

for cfg in "${EXTRA_CONFIGS[@]}"; do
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
