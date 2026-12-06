#!/usr/bin/env bash
set -euo pipefail

WORKFLOW_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "$WORKFLOW_DIR/../.." && pwd)"
# shellcheck source=../../scripts/lib/common.sh
source "$REPO_ROOT/scripts/lib/common.sh"

MODEL=""
GPU="G4"
PORT="8000"
LOCAL_PORT=""
TENSOR_PARALLEL="1"
MAX_MODEL_LEN="8192"
GPU_MEM_UTIL="0.90"
SERVED_NAME=""
EXTRA_ARGS=""
WAIT_SECS="300"
OFF_PEAK_ONLY=0
SNIPE_ROUNDS="20"
SNIPE_INTERVAL="30"
FUSE_DURATION=""
TUNNEL=0
JOB="g4-llm-$(date +%s)"
TIMEOUT="1200"
CUSTOM_CONFIG=""
EXPORT_LOG=""
KEEP=0

usage() {
  cat <<'EOF'
Usage: run.sh --model MODEL_ID [OPTIONS]

Provision a Colab G4 (96GB VRAM) or A100 runtime, start a loopback-only
OpenAI-compatible vLLM server (127.0.0.1), optionally arm a safety fuse,
and tunnel the port over colab ssh.

Options:
      --model ID             Hugging Face model ID (required)
      --gpu LIST             GPU priority list (default: G4)
      --port N               Remote loopback vLLM port (default: 8000)
      --local-port N         Local tunnel port (default: same as --port)
      --tensor-parallel N    Tensor parallel GPUs (default: 1)
      --max-model-len N      Max context length (default: 8192)
      --gpu-mem-util FLOAT   GPU memory utilization (default: 0.90)
      --served-name NAME     Optional served model alias
      --extra-args STR       Extra flags passed to serve_remote.sh
      --wait-secs N          Max remote startup wait seconds (default: 300)
      --off-peak-only        Wait for UTC+8 off-peak window while sniping GPU
      --snipe-rounds N       Max GPU snipe rounds (default: 20)
      --snipe-interval SEC   Seconds between snipe rounds (default: 30)
      --fuse DURATION        Arm detached safety-fuse.sh timer (e.g., 2h, 90m)
      --tunnel               Open foreground SSH tunnel (-N -L) after startup
      --job NAME             Colab session name (default: g4-llm-<timestamp>)
      --config PATH          Override isolated sessions.json path
      --timeout SEC          colab exec idle timeout (default: 1200)
      --export-log FILE      Export session .ipynb log on exit
      --keep                 Keep Colab VM alive after run
  -h, --help                 Show this help
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --model) MODEL="${2:-}"; shift 2 ;;
    --gpu) GPU="${2:-}"; shift 2 ;;
    --port) PORT="${2:-}"; shift 2 ;;
    --local-port) LOCAL_PORT="${2:-}"; shift 2 ;;
    --tensor-parallel) TENSOR_PARALLEL="${2:-}"; shift 2 ;;
    --max-model-len) MAX_MODEL_LEN="${2:-}"; shift 2 ;;
    --gpu-mem-util) GPU_MEM_UTIL="${2:-}"; shift 2 ;;
    --served-name) SERVED_NAME="${2:-}"; shift 2 ;;
    --extra-args) EXTRA_ARGS="${2:-}"; shift 2 ;;
    --wait-secs) WAIT_SECS="${2:-}"; shift 2 ;;
    --off-peak-only) OFF_PEAK_ONLY=1; shift ;;
    --snipe-rounds) SNIPE_ROUNDS="${2:-}"; shift 2 ;;
    --snipe-interval) SNIPE_INTERVAL="${2:-}"; shift 2 ;;
    --fuse) FUSE_DURATION="${2:-}"; shift 2 ;;
    --tunnel) TUNNEL=1; shift ;;
    --job) JOB="${2:-}"; shift 2 ;;
    --config) CUSTOM_CONFIG="${2:-}"; shift 2 ;;
    --timeout) TIMEOUT="${2:-}"; shift 2 ;;
    --export-log) EXPORT_LOG="${2:-}"; shift 2 ;;
    --keep) KEEP=1; shift ;;
    -h|--help) usage; exit 0 ;;
    *) log_err "Unknown option: $1"; usage >&2; exit 2 ;;
  esac
done

if [[ -z "$MODEL" ]]; then
  log_err "--model is required."
  usage >&2
  exit 2
fi

if [[ -z "$LOCAL_PORT" ]]; then
  LOCAL_PORT="$PORT"
fi

require_colab

if [[ -n "$CUSTOM_CONFIG" ]]; then
  COLAB_CONFIG="$CUSTOM_CONFIG"
else
  SESSIONS_DIR="${COLAB_SESSIONS_DIR:-${REPO_ROOT}/.colab-sessions}"
  mkdir -p "$SESSIONS_DIR"
  COLAB_CONFIG="${SESSIONS_DIR}/${JOB}.sessions.json"
fi
mkdir -p "$(dirname "$COLAB_CONFIG")"

SESSION_CREATED=0
FUSE_PID_FILE="$(dirname "$COLAB_CONFIG")/${JOB}.fuse.pid"
FUSE_LOG_FILE="$(dirname "$COLAB_CONFIG")/${JOB}.fuse.log"
FUSE_ARMED=0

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
      if [[ "$FUSE_ARMED" -eq 1 ]]; then
        "$REPO_ROOT/scripts/safety-fuse.sh" --cancel --pid-file "$FUSE_PID_FILE" || true
      fi
    else
      log_warn "--keep set; leaving '${JOB}' running (~10 CU/hr on G4). Stop when done:"
      log_warn "  colab --config '${COLAB_CONFIG}' stop -s '${JOB}'"
    fi
  elif [[ "$KEEP" -eq 0 && "$FUSE_ARMED" -eq 1 ]]; then
    "$REPO_ROOT/scripts/safety-fuse.sh" --cancel --pid-file "$FUSE_PID_FILE" || true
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
if [[ "$OFF_PEAK_ONLY" -eq 1 ]]; then
  snipe_args+=(--off-peak-only)
fi

"$REPO_ROOT/scripts/snipe-gpu.sh" "${snipe_args[@]}"
SESSION_CREATED=1

if [[ -n "$FUSE_DURATION" ]]; then
  log_info "Arming safety fuse for '${FUSE_DURATION}' (config: ${COLAB_CONFIG})..."
  COLAB_BIN="$COLAB_BIN" "$REPO_ROOT/scripts/safety-fuse.sh" \
    --after "$FUSE_DURATION" \
    --config "$COLAB_CONFIG" \
    --log "$FUSE_LOG_FILE" \
    --pid-file "$FUSE_PID_FILE" \
    --detach
  FUSE_ARMED=1
fi

printf '!nvidia-smi\n' | colab_cmd exec -s "$JOB" --timeout 60

colab_cmd upload -s "$JOB" "$WORKFLOW_DIR/serve_remote.sh" "/content/serve_remote.sh"

printf -v q_model '%q' "$MODEL"
printf -v q_port '%q' "$PORT"
printf -v q_tp '%q' "$TENSOR_PARALLEL"
printf -v q_maxlen '%q' "$MAX_MODEL_LEN"
printf -v q_util '%q' "$GPU_MEM_UTIL"
printf -v q_wait '%q' "$WAIT_SECS"

OPT_ARGS=""
if [[ -n "$SERVED_NAME" ]]; then
  printf -v q_served '%q' "$SERVED_NAME"
  OPT_ARGS+=" --served-name ${q_served}"
fi
if [[ -n "$EXTRA_ARGS" ]]; then
  printf -v q_extra '%q' "$EXTRA_ARGS"
  OPT_ARGS+=" --extra-args ${q_extra}"
fi

log_info "Starting remote vLLM server for '${MODEL}' on 127.0.0.1:${PORT}..."
colab_cmd exec -s "$JOB" --timeout "$TIMEOUT" <<EOF
%%bash
set -euo pipefail
bash /content/serve_remote.sh \
  --model ${q_model} \
  --port ${q_port} \
  --tensor-parallel ${q_tp} \
  --max-model-len ${q_maxlen} \
  --gpu-mem-util ${q_util} \
  --wait-secs ${q_wait}${OPT_ARGS}
EOF

log_info "vLLM endpoint verified! OpenAI-compatible base URL (via tunnel): http://127.0.0.1:${LOCAL_PORT}/v1"
log_info "Tunnel command: colab --config '${COLAB_CONFIG}' ssh -s '${JOB}' -- -N -L ${LOCAL_PORT}:127.0.0.1:${PORT}"

if [[ "$TUNNEL" -eq 1 ]]; then
  log_info "Opening foreground SSH port-forward localhost:${LOCAL_PORT} -> 127.0.0.1:${PORT} (Ctrl+C to close)..."
  colab_cmd ssh -s "$JOB" -- -N -L "${LOCAL_PORT}:127.0.0.1:${PORT}"
elif [[ "$KEEP" -eq 0 ]]; then
  log_info "Startup healthcheck passed. Stopping VM (pass --tunnel or --keep to keep the LLM server running)."
fi
