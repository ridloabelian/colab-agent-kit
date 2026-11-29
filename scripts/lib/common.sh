#!/usr/bin/env bash
# Shared utilities for colab-agent-kit shell scripts.

COLAB_BIN="${COLAB_BIN:-colab}"
COLAB_CONFIG="${COLAB_CONFIG:-}"

_ts_utc() {
  date -u +"%Y-%m-%dT%H:%M:%SZ"
}

log_info() {
  printf '[%s] [INFO] %s\n' "$(_ts_utc)" "$*" >&2
}

log_warn() {
  printf '[%s] [WARN] %s\n' "$(_ts_utc)" "$*" >&2
}

log_err() {
  printf '[%s] [ERROR] %s\n' "$(_ts_utc)" "$*" >&2
}

# Invoke google-colab-cli ensuring global --config precedes the subcommand.
colab_cmd() {
  if [[ -n "${COLAB_CONFIG:-}" ]]; then
    "$COLAB_BIN" --config "$COLAB_CONFIG" "$@"
  else
    "$COLAB_BIN" "$@"
  fi
}

require_colab() {
  if [[ -x "$COLAB_BIN" ]] || command -v "$COLAB_BIN" >/dev/null 2>&1; then
    return 0
  fi
  log_err "google-colab-cli ('${COLAB_BIN}') not found in PATH."
  cat >&2 <<'EOF'
Install google-colab-cli first:
  uv tool install google-colab-cli
  # or: pip install google-colab-cli

If already installed via uv, add ~/.local/bin to PATH:
  export PATH="$HOME/.local/bin:$PATH"
EOF
  return 127
}

# Return 0 if current UTC+8 hour is inside recommended off-peak windows:
#   06:00-10:59 UTC+8 (05:00-09:59 WIB) and 14:00-19:59 UTC+8 (13:00-18:59 WIB)
# Set OVERRIDE_UTC8_HOUR=0..23 for deterministic testing.
is_offpeak_utc8() {
  local hour_raw hour_int
  if [[ -n "${OVERRIDE_UTC8_HOUR:-}" ]]; then
    hour_raw="$OVERRIDE_UTC8_HOUR"
    hour_int=$((10#$hour_raw))
  else
    hour_raw="$(date -u +%H)"
    hour_int=$(( (10#$hour_raw + 8) % 24 ))
  fi

  if (( hour_int >= 6 && hour_int <= 10 )) || (( hour_int >= 14 && hour_int <= 19 )); then
    return 0
  fi
  return 1
}

repo_root_dir() {
  local src="${BASH_SOURCE[0]}"
  local dir
  dir="$(cd "$(dirname "$src")/../.." && pwd)"
  printf '%s\n' "$dir"
}
