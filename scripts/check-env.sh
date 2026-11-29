#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=./lib/common.sh
source "$SCRIPT_DIR/lib/common.sh"

usage() {
  cat <<'EOF'
Usage: check-env.sh [--config PATH]

Verify google-colab-cli installation, optional local helpers, active Colab
Compute Unit balance, and active runtime sessions.
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --config)
      COLAB_CONFIG="${2:-}"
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

log_info "Checking google-colab-cli..."
require_colab
log_info "Found colab CLI: $(command -v "$COLAB_BIN" || printf '%s' "$COLAB_BIN")"

log_info "Checking optional local dependencies..."
for tool in uv python3 ffmpeg aria2c git gh; do
  if command -v "$tool" >/dev/null 2>&1; then
    printf '  [ok]   %s -> %s\n' "$tool" "$(command -v "$tool")"
  else
    printf '  [miss] %s (optional for some workflows)\n' "$tool"
  fi
done

if is_offpeak_utc8; then
  log_info "Current UTC+8 time is inside an off-peak GPU window (06:00-11:00 / 14:00-20:00 UTC+8)."
else
  log_warn "Current UTC+8 time is outside off-peak windows; L4/A100/G4 may return HTTP 503 more often."
fi

log_info "Fetching Compute Unit balance (colab usage)..."
if ! colab_cmd usage; then
  log_err "Failed to run 'colab usage'."
  cat >&2 <<'EOF'
Troubleshooting:
  1. Run 'colab usage' interactively to complete browser OAuth2 login.
  2. Be sure to select the Google account that holds your Google AI Pro/Ultra subscription.
  3. On headless Linux with locked keyring, try: colab --auth adc usage
EOF
  exit 1
fi

log_info "Checking active sessions (colab sessions)..."
colab_cmd sessions || true
