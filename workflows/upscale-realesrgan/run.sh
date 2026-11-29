#!/usr/bin/env bash
set -euo pipefail

WORKFLOW_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "$WORKFLOW_DIR/../.." && pwd)"
# shellcheck source=../../scripts/lib/common.sh
source "$REPO_ROOT/scripts/lib/common.sh"

INPUT=""
OUTPUT=""
TARGET_HEIGHT="1080"
DENOISE="0.5"
BATCH_SIZE="1"
TILE="0"
FPS="0"
TEST_SECONDS="2"
SKIP_SMOKE=0
GPU="L4"
JOB="upscale-$(date +%s)"
TIMEOUT="900"
EXPORT_LOG=""
KEEP=0

usage() {
  cat <<'EOF'
Usage: run.sh --input VIDEO --output VIDEO_OUT [OPTIONS]

Run Real-ESRGAN streaming video upscaling on an isolated Colab GPU session.

Options:
      --input FILE           Local input video (required)
      --output FILE          Local output video path (required)
      --target-height PX     Target height: 1080, 2160, or 0 for native 4x (default: 1080)
      --denoise FLOAT        DNI denoise strength 0.0-1.0 (default: 0.5)
      --batch-size N         Inference batch size (default: 1)
      --tile PX              Tile size to lower VRAM usage (default: 0)
      --fps N                Optional output FPS interpolation (default: 0 = keep source)
      --test-seconds SEC     Smoke-test duration before full run (default: 2)
      --skip-smoke           Skip 2s smoke test and run full video immediately
      --gpu LIST             GPU priority list (default: L4)
      --job NAME             Colab session name (default: upscale-<timestamp>)
      --timeout SEC          colab exec idle timeout (default: 900)
      --export-log FILE      Export session .ipynb log on exit
      --keep                 Keep Colab VM alive after run
  -h, --help                 Show this help
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --input) INPUT="${2:-}"; shift 2 ;;
    --output) OUTPUT="${2:-}"; shift 2 ;;
    --target-height) TARGET_HEIGHT="${2:-}"; shift 2 ;;
    --denoise) DENOISE="${2:-}"; shift 2 ;;
    --batch-size) BATCH_SIZE="${2:-}"; shift 2 ;;
    --tile) TILE="${2:-}"; shift 2 ;;
    --fps) FPS="${2:-}"; shift 2 ;;
    --test-seconds) TEST_SECONDS="${2:-}"; shift 2 ;;
    --skip-smoke) SKIP_SMOKE=1; shift ;;
    --gpu) GPU="${2:-}"; shift 2 ;;
    --job) JOB="${2:-}"; shift 2 ;;
    --timeout) TIMEOUT="${2:-}"; shift 2 ;;
    --export-log) EXPORT_LOG="${2:-}"; shift 2 ;;
    --keep) KEEP=1; shift ;;
    -h|--help) usage; exit 0 ;;
    *) log_err "Unknown option: $1"; usage >&2; exit 2 ;;
  esac
done

if [[ -z "$INPUT" || -z "$OUTPUT" ]]; then
  log_err "--input and --output are required."
  usage >&2
  exit 2
fi
if [[ ! -f "$INPUT" ]]; then
  log_err "Input file not found: $INPUT"
  exit 2
fi

require_colab
mkdir -p "$(dirname "$OUTPUT")" "${REPO_ROOT}/.colab-sessions"
COLAB_CONFIG="${REPO_ROOT}/.colab-sessions/${JOB}.sessions.json"
SESSION_CREATED=0

cleanup() {
  local rc=$?
  if [[ "$SESSION_CREATED" -eq 1 ]]; then
    if [[ -n "$EXPORT_LOG" ]]; then
      mkdir -p "$(dirname "$EXPORT_LOG")"
      colab_cmd log -s "$JOB" -o "$EXPORT_LOG" || true
    fi
    if [[ "$KEEP" -eq 0 ]]; then
      colab_cmd stop -s "$JOB" || true
      colab_cmd sessions || true
      colab_cmd usage || true
    fi
  fi
  return "$rc"
}
trap cleanup EXIT

"$REPO_ROOT/scripts/snipe-gpu.sh" --config "$COLAB_CONFIG" --session "$JOB" --gpus "$GPU" --max-rounds 10
SESSION_CREATED=1

printf '!nvidia-smi\n' | colab_cmd exec -s "$JOB" --timeout 60

REMOTE_IN="/content/input_video$(basename "$INPUT" | sed -E 's/^[^.]*(\.[^.]+)$/\1/')"
REMOTE_OUT="/content/output_upscaled.mp4"

log_info "Uploading video and upscale_video.py..."
colab_cmd upload -s "$JOB" "$INPUT" "$REMOTE_IN"
colab_cmd upload -s "$JOB" "$WORKFLOW_DIR/upscale_video.py" "/content/upscale_video.py"

if [[ "$SKIP_SMOKE" -eq 0 ]]; then
  log_info "Running ${TEST_SECONDS}s smoke test before full upscale..."
  colab_cmd exec -s "$JOB" --timeout "$TIMEOUT" <<EOF
%%bash
set -euo pipefail
python3 /content/upscale_video.py \
  --input "${REMOTE_IN}" \
  --output "/content/smoke_test.mp4" \
  --target-height "${TARGET_HEIGHT}" \
  --denoise "${DENOISE}" \
  --batch-size "${BATCH_SIZE}" \
  --tile "${TILE}" \
  --test-seconds "${TEST_SECONDS}"
EOF
fi

log_info "Running full upscale..."
colab_cmd exec -s "$JOB" --timeout "$TIMEOUT" <<EOF
%%bash
set -euo pipefail
python3 /content/upscale_video.py \
  --input "${REMOTE_IN}" \
  --output "${REMOTE_OUT}" \
  --target-height "${TARGET_HEIGHT}" \
  --denoise "${DENOISE}" \
  --batch-size "${BATCH_SIZE}" \
  --tile "${TILE}" \
  --fps "${FPS}"
EOF

log_info "Downloading result to ${OUTPUT}..."
colab_cmd download -s "$JOB" "$REMOTE_OUT" "$OUTPUT"
log_info "Upscale completed: ${OUTPUT}"
