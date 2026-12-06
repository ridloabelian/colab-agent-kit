#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=./lib/common.sh
source "$SCRIPT_DIR/lib/common.sh"

SESSIONS_DIR="${COLAB_SESSIONS_DIR:-$(repo_root_dir)/.colab-sessions}"
STOP_DEFAULT=1
CLEAN_STATE=0
DRY_RUN=0
declare -a EXPLICIT_CONFIGS=()

usage() {
  cat <<'EOF'
Usage: stop-all.sh [OPTIONS]

Emergency kill-switch to stop all active Google Colab runtimes across both the
default colab-cli config and all isolated .colab-sessions/*.sessions.json files.

Options:
      --sessions-dir DIR   Directory containing *.sessions.json (default: .colab-sessions)
      --config PATH        Additional isolated sessions.json to stop (repeatable)
      --no-default         Skip stopping the default ~/.config/colab-cli sessions
      --clean-state        Remove stopped *.sessions.json state files afterwards
      --dry-run            Print actions without calling colab or deleting files
  -h, --help               Show this help
EOF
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
    --sessions-dir)
      SESSIONS_DIR="${2:-}"
      shift 2
      ;;
    --config)
      EXPLICIT_CONFIGS+=("${2:-}")
      shift 2
      ;;
    --no-default)
      STOP_DEFAULT=0
      shift
      ;;
    --clean-state)
      CLEAN_STATE=1
      shift
      ;;
    --dry-run)
      DRY_RUN=1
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

if [[ "$DRY_RUN" -eq 0 ]]; then
  require_colab
fi

declare -A SEEN_CFGS=()
declare -a TARGET_CFGS=()

add_cfg() {
  local cfg="$1"
  [[ -n "$cfg" ]] || return 0
  local canon
  canon="$(canonical_path "$cfg")"
  if [[ -z "${SEEN_CFGS[$canon]:-}" ]]; then
    SEEN_CFGS["$canon"]=1
    TARGET_CFGS+=("$cfg")
  fi
}

for cfg in "${EXPLICIT_CONFIGS[@]}"; do
  add_cfg "$cfg"
done

if [[ -d "$SESSIONS_DIR" ]]; then
  for cfg in "$SESSIONS_DIR"/*.sessions.json; do
    [[ -f "$cfg" ]] || continue
    add_cfg "$cfg"
  done
fi

if [[ "$STOP_DEFAULT" -eq 1 ]]; then
  COLAB_CONFIG=""
  if [[ "$DRY_RUN" -eq 1 ]]; then
    log_info "[dry-run] Would run: colab stop --all (default config)"
  else
    log_info "Stopping default Colab config sessions..."
    colab_cmd stop --all || log_warn "Default config 'colab stop --all' returned non-zero."
  fi
fi

for cfg in "${TARGET_CFGS[@]}"; do
  COLAB_CONFIG="$cfg"
  if [[ "$DRY_RUN" -eq 1 ]]; then
    log_info "[dry-run] Would run: colab --config '${cfg}' stop --all"
  else
    log_info "Stopping isolated config sessions (${cfg})..."
    colab_cmd stop --all || log_warn "Isolated config '${cfg}' 'stop --all' returned non-zero."
  fi

  if [[ "$CLEAN_STATE" -eq 1 && "$cfg" == *.sessions.json && -f "$cfg" ]]; then
    if [[ "$DRY_RUN" -eq 1 ]]; then
      log_info "[dry-run] Would remove state file: ${cfg}"
    else
      rm -f "$cfg"
      log_info "Removed state file: ${cfg}"
    fi
  fi
done

if [[ "$STOP_DEFAULT" -eq 1 && "$DRY_RUN" -eq 0 ]]; then
  COLAB_CONFIG=""
  log_info "Verifying active sessions (colab sessions)..."
  colab_cmd sessions || true
  log_info "Checking Compute Unit balance (colab usage)..."
  colab_cmd usage || true
fi

log_info "stop-all completed (isolated configs processed: ${#TARGET_CFGS[@]})."
