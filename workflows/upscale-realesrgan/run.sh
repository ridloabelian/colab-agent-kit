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
FACE_ENHANCE=0
FP32=0
GPU="L4"
JOB="upscale-$(date +%s)"
TIMEOUT="900"
SNIPE_ROUNDS="10"
SNIPE_INTERVAL="30"
CUSTOM_CONFIG=""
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
      --face-enhance         Enable GFPGAN face restoration (installs gfpgan if needed)
      --fp32                 Disable FP16 inference on CUDA
      --test-seconds SEC     Smoke-test duration before full run (default: 2)
      --skip-smoke           Skip 2s smoke test and run full video immediately
      --gpu LIST             GPU priority list (default: L4)
      --job NAME             Colab session name (default: upscale-<timestamp>)
      --config PATH          Override isolated sessions.json path
      --snipe-rounds N       Max GPU snipe rounds (default: 10)
      --snipe-interval SEC   Seconds between snipe rounds (default: 30)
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
    --face-enhance) FACE_ENHANCE=1; shift ;;
    --fp32) FP32=1; shift ;;
    --test-seconds) TEST_SECONDS="${2:-}"; shift 2 ;;
    --skip-smoke) SKIP_SMOKE=1; shift ;;
    --gpu) GPU="${2:-}"; shift 2 ;;
    --job) JOB="${2:-}"; shift 2 ;;
    --config) CUSTOM_CONFIG="${2:-}"; shift 2 ;;
    --snipe-rounds) SNIPE_ROUNDS="${2:-}"; shift 2 ;;
    --snipe-interval) SNIPE_INTERVAL="${2:-}"; shift 2 ;;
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
mkdir -p "$(dirname "$OUTPUT")"
if [[ -n "$CUSTOM_CONFIG" ]]; then
  COLAB_CONFIG="$CUSTOM_CONFIG"
else
  SESSIONS_DIR="${COLAB_SESSIONS_DIR:-${REPO_ROOT}/.colab-sessions}"
  mkdir -p "$SESSIONS_DIR"
  COLAB_CONFIG="${SESSIONS_DIR}/${JOB}.sessions.json"
fi
mkdir -p "$(dirname "$COLAB_CONFIG")"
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

"$REPO_ROOT/scripts/snipe-gpu.sh" \
  --config "$COLAB_CONFIG" \
  --session "$JOB" \
  --gpus "$GPU" \
  --max-rounds "$SNIPE_ROUNDS" \
  --interval "$SNIPE_INTERVAL"
SESSION_CREATED=1

printf '!nvidia-smi\n' | colab_cmd exec -s "$JOB" --timeout 60

base_in="$(basename "$INPUT")"
base_no_lead="${base_in#.}"
if [[ "$base_no_lead" == *.* ]]; then
  ext="${base_no_lead##*.}"
  REMOTE_IN="/content/input_video.${ext}"
else
  REMOTE_IN="/content/input_video.mp4"
fi
REMOTE_OUT="/content/output_upscaled.mp4"

log_info "Uploading video (${REMOTE_IN}) and upscale_video.py..."
colab_cmd upload -s "$JOB" "$INPUT" "$REMOTE_IN"
colab_cmd upload -s "$JOB" "$WORKFLOW_DIR/upscale_video.py" "/content/upscale_video.py"

EXTRA_FLAGS=""
if [[ "$FACE_ENHANCE" -eq 1 ]]; then
  EXTRA_FLAGS+=" --face-enhance"
fi
if [[ "$FP32" -eq 1 ]]; then
  EXTRA_FLAGS+=" --fp32"
fi

printf -v q_in '%q' "$REMOTE_IN"
printf -v q_out '%q' "$REMOTE_OUT"
printf -v q_height '%q' "$TARGET_HEIGHT"
printf -v q_denoise '%q' "$DENOISE"
printf -v q_batch '%q' "$BATCH_SIZE"
printf -v q_tile '%q' "$TILE"
printf -v q_fps '%q' "$FPS"
printf -v q_test_sec '%q' "$TEST_SECONDS"

if [[ "$FACE_ENHANCE" -eq 1 ]]; then
  log_info "Ensuring gfpgan is installed for --face-enhance..."
  colab_cmd exec -s "$JOB" --timeout "$TIMEOUT" <<'EOF'
%%bash
set -euo pipefail
python3 -c "import gfpgan" 2>/dev/null || pip install -q gfpgan
EOF
fi

if [[ "$SKIP_SMOKE" -eq 0 ]]; then
  log_info "Running ${TEST_SECONDS}s smoke test before full upscale..."
  colab_cmd exec -s "$JOB" --timeout "$TIMEOUT" <<EOF
%%bash
set -euo pipefail
python3 /content/upscale_video.py \
  --input ${q_in} \
  --output /content/smoke_test.mp4 \
  --target-height ${q_height} \
  --denoise ${q_denoise} \
  --batch-size ${q_batch} \
  --tile ${q_tile} \
  --test-seconds ${q_test_sec}${EXTRA_FLAGS}
EOF
fi

log_info "Running full upscale..."
colab_cmd exec -s "$JOB" --timeout "$TIMEOUT" <<EOF
%%bash
set -euo pipefail
python3 /content/upscale_video.py \
  --input ${q_in} \
  --output ${q_out} \
  --target-height ${q_height} \
  --denoise ${q_denoise} \
  --batch-size ${q_batch} \
  --tile ${q_tile} \
  --fps ${q_fps}${EXTRA_FLAGS}
EOF

log_info "Downloading result to ${OUTPUT}..."
colab_cmd download -s "$JOB" "$REMOTE_OUT" "$OUTPUT"
log_info "Upscale completed: ${OUTPUT}"
