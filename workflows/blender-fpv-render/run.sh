#!/usr/bin/env bash
set -euo pipefail

WORKFLOW_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "$WORKFLOW_DIR/../.." && pwd)"
# shellcheck source=../../scripts/lib/common.sh
source "$REPO_ROOT/scripts/lib/common.sh"

BLEND=""
OUTPUT_DIR="./outputs/blender_renders"
CAMERA="FPV_StreetNeon"
SAMPLES="32"
FPS="24"
GPU="L4,A100"
RELAY_T4=0
SKIP_VERIFY=0
JOB="blender-$(date +%s)"
TIMEOUT="900"
SNIPE_ROUNDS="10"
SNIPE_INTERVAL="30"
CUSTOM_CONFIG=""
EXPORT_LOG=""
KEEP=0

usage() {
  cat <<'EOF'
Usage: run.sh --blend SCENE.blend [OPTIONS]

Render a Blender FPV scene headlessly on Colab GPU with 1-frame pre-check.

Options:
      --blend FILE          Input .blend scene file (required)
      --output-dir DIR      Local download folder (default: ./outputs/blender_renders)
      --camera NAME         Blender camera name (default: FPV_StreetNeon)
      --samples N           Cycles render samples (default: 32)
      --fps N               Output MP4 framerate (default: 24)
      --gpu LIST            GPU priority list (default: L4,A100)
      --relay-t4            Grab fallback T4 first while sniping L4 (auto-stops T4 on L4 acquire)
      --skip-verify         Skip 1-frame PNG verification render
      --job NAME            Colab session name (default: blender-<timestamp>)
      --config PATH         Override isolated sessions.json path
      --snipe-rounds N      Max GPU snipe rounds (default: 10)
      --snipe-interval SEC  Seconds between snipe rounds (default: 30)
      --timeout SEC         colab exec idle timeout (default: 900)
      --export-log FILE     Export session .ipynb log on exit
      --keep                Keep Colab VM alive after run
  -h, --help                Show this help
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --blend) BLEND="${2:-}"; shift 2 ;;
    --output-dir) OUTPUT_DIR="${2:-}"; shift 2 ;;
    --camera) CAMERA="${2:-}"; shift 2 ;;
    --samples) SAMPLES="${2:-}"; shift 2 ;;
    --fps) FPS="${2:-}"; shift 2 ;;
    --gpu) GPU="${2:-}"; shift 2 ;;
    --relay-t4) RELAY_T4=1; shift ;;
    --skip-verify) SKIP_VERIFY=1; shift ;;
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

if [[ -z "$BLEND" || ! -f "$BLEND" ]]; then
  log_err "Valid --blend file is required."
  usage >&2
  exit 2
fi

require_colab
mkdir -p "$OUTPUT_DIR"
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
      colab_cmd stop --all || true
      colab_cmd sessions || true
      colab_cmd usage || true
    fi
  elif [[ "$KEEP" -eq 0 && -f "$COLAB_CONFIG" ]]; then
    colab_cmd stop --all || true
  fi
  return "$rc"
}
trap cleanup EXIT

snipe_args=(
  --config "$COLAB_CONFIG"
  --session "$JOB"
  --gpus "$GPU"
  --max-rounds "$SNIPE_ROUNDS"
  --interval "$SNIPE_INTERVAL"
)
if [[ "$RELAY_T4" -eq 1 ]]; then
  snipe_args+=(--relay-t4 --stop-relay-on-acquire)
fi
"$REPO_ROOT/scripts/snipe-gpu.sh" "${snipe_args[@]}"
SESSION_CREATED=1

printf '!nvidia-smi\n' | colab_cmd exec -s "$JOB" --timeout 60

colab_cmd upload -s "$JOB" "$BLEND" "/content/scene.blend"
colab_cmd upload -s "$JOB" "$WORKFLOW_DIR/render_headless.py" "/content/render_headless.py"

printf -v q_camera '%q' "$CAMERA"
printf -v q_samples '%q' "$SAMPLES"
printf -v q_fps '%q' "$FPS"

if [[ "$SKIP_VERIFY" -eq 0 ]]; then
  log_info "Rendering 1-frame verification image for '${CAMERA}'..."
  colab_cmd exec -s "$JOB" --timeout "$TIMEOUT" <<EOF
%%bash
set -euo pipefail
python3 /content/render_headless.py \
  --blend /content/scene.blend \
  --camera ${q_camera} \
  --samples ${q_samples} \
  --fps ${q_fps} \
  --verify-only
EOF
  colab_cmd download -s "$JOB" "/content/renders/${CAMERA}/verify_frame1.png" "${OUTPUT_DIR}/${CAMERA}_verify_frame1.png"
fi

log_info "Rendering full sequence for '${CAMERA}'..."
colab_cmd exec -s "$JOB" --timeout "$TIMEOUT" <<EOF
%%bash
set -euo pipefail
python3 /content/render_headless.py \
  --blend /content/scene.blend \
  --camera ${q_camera} \
  --samples ${q_samples} \
  --fps ${q_fps}
EOF

colab_cmd download -s "$JOB" "/content/renders/${CAMERA}/${CAMERA}.mp4" "${OUTPUT_DIR}/${CAMERA}.mp4"
log_info "Saved render to ${OUTPUT_DIR}/${CAMERA}.mp4"
