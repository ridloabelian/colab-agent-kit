#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=./lib/common.sh
source "$SCRIPT_DIR/lib/common.sh"

SESSION="gpu-work"
GPUS_CSV="L4,A100,G4"
INTERVAL="30"
MAX_ROUNDS="0"
OFF_PEAK_ONLY=0
RELAY_T4=0
STOP_RELAY_ON_ACQUIRE=0
HIGH_MEM=0
NOTIFY_CMD=""

usage() {
  cat <<'EOF'
Usage: snipe-gpu.sh [OPTIONS]

Fail-fast GPU acquisition loop using COLAB_CLI_ASSIGN_RETRIES=0.

Options:
  -s, --session NAME       Colab session name (default: gpu-work)
  -g, --gpus LIST          Comma-separated GPU priority (default: L4,A100,G4)
  -i, --interval SEC       Seconds between polling rounds (default: 30)
  -m, --max-rounds N       Max rounds before giving up; 0 = unlimited (default: 0)
      --config PATH        Isolated sessions.json path (passed before subcommand)
      --off-peak-only      Wait until off-peak UTC+8 window (06-11 / 14-20)
      --relay-t4           Grab a fallback T4 (<session>-t4) first and skip T4 in polling
      --stop-relay-on-acquire
                           Automatically stop <session>-t4 once a primary GPU is acquired
      --notify-cmd CMD     Shell command to run upon acquisition (ACQUIRED_GPU & SESSION exported)
      --high-mem           Pass --high-mem for accelerators that support it (not L4)
  -h, --help               Show this help
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    -s|--session)
      SESSION="${2:-}"
      shift 2
      ;;
    -g|--gpus)
      GPUS_CSV="${2:-}"
      shift 2
      ;;
    -i|--interval)
      INTERVAL="${2:-}"
      shift 2
      ;;
    -m|--max-rounds)
      MAX_ROUNDS="${2:-}"
      shift 2
      ;;
    --config)
      COLAB_CONFIG="${2:-}"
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
    --stop-relay-on-acquire)
      STOP_RELAY_ON_ACQUIRE=1
      shift
      ;;
    --notify-cmd)
      NOTIFY_CMD="${2:-}"
      shift 2
      ;;
    --high-mem)
      HIGH_MEM=1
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

require_colab

IFS=',' read -r -a RAW_GPUS <<< "$GPUS_CSV"
declare -a CANDIDATES=()
for g in "${RAW_GPUS[@]}"; do
  g_trimmed="${g//[[:space:]]/}"
  [[ -n "$g_trimmed" ]] || continue
  if [[ "$RELAY_T4" -eq 1 && "${g_trimmed^^}" == "T4" ]]; then
    continue
  fi
  CANDIDATES+=("${g_trimmed^^}")
done

T4_ACQUIRED=0
if [[ "$RELAY_T4" -eq 1 ]]; then
  t4_session="${SESSION}-t4"
  log_info "Relay mode: attempting immediate fallback T4 on session '${t4_session}'..."
  set +e
  t4_out="$(COLAB_CLI_ASSIGN_RETRIES=0 colab_cmd new -s "$t4_session" --gpu T4 2>&1)"
  t4_rc=$?
  set -e
  if [[ "$t4_rc" -eq 0 ]]; then
    T4_ACQUIRED=1
    log_info "Fallback T4 acquired on '${t4_session}'. You can start light work while polling faster GPUs."
  elif grep -qiE '412|already' <<<"$t4_out"; then
    log_warn "A T4 runtime is already active on this account (HTTP 412); continuing primary GPU snipe."
  else
    log_warn "Fallback T4 unavailable ($t4_out); continuing primary GPU snipe."
  fi
fi

if [[ "${#CANDIDATES[@]}" -eq 0 ]]; then
  log_err "No GPU candidates to poll."
  exit 2
fi

declare -A SKIP_GPU=()
round=0

while true; do
  if [[ "$OFF_PEAK_ONLY" -eq 1 ]] && ! is_offpeak_utc8; then
    log_info "Outside UTC+8 off-peak window (06:00-11:00 / 14:00-20:00). Sleeping ${INTERVAL}s..."
    sleep "$INTERVAL"
    continue
  fi

  for gpu in "${CANDIDATES[@]}"; do
    if [[ -n "${SKIP_GPU[$gpu]:-}" ]]; then
      continue
    fi

    args=(new -s "$SESSION" --gpu "$gpu")
    if [[ "$HIGH_MEM" -eq 1 && "$gpu" != "L4" ]]; then
      args+=(--high-mem)
    fi

    log_info "Round $((round + 1)): requesting ${gpu} for session '${SESSION}'..."
    set +e
    out="$(COLAB_CLI_ASSIGN_RETRIES=0 colab_cmd "${args[@]}" 2>&1)"
    rc=$?
    set -e

    if [[ "$rc" -eq 0 ]]; then
      log_info "Acquired ${gpu} on session '${SESSION}'!"
      if [[ "$STOP_RELAY_ON_ACQUIRE" -eq 1 && "$T4_ACQUIRED" -eq 1 ]]; then
        log_info "Stopping fallback T4 relay session '${SESSION}-t4'..."
        colab_cmd stop -s "${SESSION}-t4" >&2 || log_warn "Failed to stop relay session '${SESSION}-t4' cleanly."
      fi
      if [[ -n "$NOTIFY_CMD" ]]; then
        ACQUIRED_GPU="$gpu" SESSION="$SESSION" bash -lc "$NOTIFY_CMD" >&2 || log_warn "Notify command exited with non-zero status."
      fi
      printf 'ACQUIRED_GPU=%s\nSESSION=%s\n' "$gpu" "$SESSION"
      exit 0
    fi

    if grep -qE '(^|[^0-9])412([^0-9]|$)' <<<"$out" || grep -qiE 'already.*(assigned|session|occupied)|duplicate' <<<"$out"; then
      log_warn "HTTP 412 for ${gpu}: account already holds a ${gpu} runtime. Skipping ${gpu} in remaining rounds."
      SKIP_GPU["$gpu"]="412"
    elif grep -qiE 'quota|eligib|entitle|not authorized|permission|insufficient.*plan' <<<"$out"; then
      log_err "No quota/eligibility for ${gpu} (${out}). Removing ${gpu} permanently."
      SKIP_GPU["$gpu"]="quota"
    elif grep -qE '(^|[^0-9])401([^0-9]|$)' <<<"$out" || grep -qiE 'unauthori[sz]ed|unauthenticated|invalid_grant|login required|token expired|auth(entication)? (failed|error|required)' <<<"$out"; then
      log_err "Authentication error for Colab CLI (${out}). Re-authenticate with 'colab usage' or 'colab --auth adc usage'."
      exit 3
    else
      log_warn "${gpu} unavailable (exit ${rc}): ${out}"
    fi
  done

  remaining=0
  for gpu in "${CANDIDATES[@]}"; do
    if [[ -z "${SKIP_GPU[$gpu]:-}" ]]; then
      remaining=1
      break
    fi
  done

  if [[ "$remaining" -eq 0 ]]; then
    log_err "No eligible GPU candidates remaining."
    exit 2
  fi

  round=$((round + 1))
  if [[ "$MAX_ROUNDS" -gt 0 && "$round" -ge "$MAX_ROUNDS" ]]; then
    log_err "Exhausted ${MAX_ROUNDS} round(s) without acquiring a GPU."
    exit 1
  fi

  log_info "Waiting ${INTERVAL}s before next snipe round..."
  sleep "$INTERVAL"
done
