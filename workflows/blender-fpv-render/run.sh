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
GPU="L4,A100"
RELAY_T4=0
JOB="blender-$(date +%s)"
TIMEOUT="900"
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
      --gpu LIST            GPU priority list (default: L4,A100)
      --relay-t4            Grab fallback T4 first while sniping L4
      --job NAME            Colab session name (default: blender-<timestamp>)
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
    --gpu) GPU="${2:-}"; shift 2 ;;
    --relay-t4) RELAY_T4=1; shift ;;
    --job) JOB="${2:-}"; shift 2 ;;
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
mkdir -p "$OUTPUT_DIR" "${REPO_ROOT}/.colab-sessions"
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
      colab_cmd stop --all || true
      colab_cmd sessions || true
      colab_cmd usage || true
    fi
  fi
  return "$rc"
}
trap cleanup EXIT

snipe_args=(--config "$COLAB_CONFIG" --session "$JOB" --gpus "$GPU" --max-rounds 10)
if [[ "$RELAY_T4" -eq 1 ]]; then
  snipe_args+=(--relay-t4)
fi
"$REPO_ROOT/scripts/snipe-gpu.sh" "${snipe_args[@]}"
SESSION_CREATED=1

printf '!nvidia-smi\n' | colab_cmd exec -s "$JOB" --timeout 60

colab_cmd upload -s "$JOB" "$BLEND" "/content/scene.blend"
colab_cmd upload -s "$JOB" "$WORKFLOW_DIR/render_headless.py" "/content/render_headless.py"

log_info "Rendering 1-frame verification image for '${CAMERA}'..."
colab_cmd exec -s "$JOB" --timeout "$TIMEOUT" <<EOF
%%bash
set -euo pipefail
python3 /content/render_headless.py \
  --blend /content/scene.blend \
  --camera "${CAMERA}" \
  --samples "${SAMPLES}" \
  --verify-only
EOF
colab_cmd download -s "$JOB" "/content/renders/${CAMERA}/verify_frame1.png" "${OUTPUT_DIR}/${CAMERA}_verify_frame1.png"

log_info "Rendering full sequence for '${CAMERA}'..."
colab_cmd exec -s "$JOB" --timeout "$TIMEOUT" <<EOF
%%bash
set -euo pipefail
python3 /content/render_headless.py \
  --blend /content/scene.blend \
  --camera "${CAMERA}" \
  --samples "${SAMPLES}"
EOF

colab_cmd download -s "$JOB" "/content/renders/${CAMERA}/${CAMERA}.mp4" "${OUTPUT_DIR}/${CAMERA}.mp4"
log_info "Saved render to ${OUTPUT_DIR}/${CAMERA}.mp4"
