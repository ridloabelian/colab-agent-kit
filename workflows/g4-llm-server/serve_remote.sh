#!/usr/bin/env bash
set -euo pipefail

MODEL=""
PORT="8000"
TENSOR_PARALLEL="1"
MAX_MODEL_LEN="8192"
GPU_MEM_UTIL="0.90"
SERVED_NAME=""
EXTRA_ARGS=""
WAIT_SECS="300"
LOG_FILE="/content/vllm_server.log"
PID_FILE="/content/vllm_server.pid"

usage() {
  cat <<'EOF'
Usage: serve_remote.sh --model MODEL_ID [OPTIONS]

Launch a local-only OpenAI-compatible vLLM server (127.0.0.1) inside a Colab VM
and wait until /v1/models responds.

Options:
      --model ID             Hugging Face model ID or local path (required)
      --port N               Loopback bind port (default: 8000)
      --tensor-parallel N    Tensor parallel GPUs (default: 1)
      --max-model-len N      Max context length (default: 8192)
      --gpu-mem-util FLOAT   GPU memory utilization 0.1-0.98 (default: 0.90)
      --served-name NAME     Optional served model alias
      --extra-args STR       Optional additional flags for vLLM api_server
      --wait-secs N          Max seconds to wait for /v1/models (default: 300)
  -h, --help                 Show this help
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --model) MODEL="${2:-}"; shift 2 ;;
    --port) PORT="${2:-}"; shift 2 ;;
    --tensor-parallel) TENSOR_PARALLEL="${2:-}"; shift 2 ;;
    --max-model-len) MAX_MODEL_LEN="${2:-}"; shift 2 ;;
    --gpu-mem-util) GPU_MEM_UTIL="${2:-}"; shift 2 ;;
    --served-name) SERVED_NAME="${2:-}"; shift 2 ;;
    --extra-args) EXTRA_ARGS="${2:-}"; shift 2 ;;
    --wait-secs) WAIT_SECS="${2:-}"; shift 2 ;;
    -h|--help) usage; exit 0 ;;
    *) echo "[vllm] Unknown option: $1" >&2; usage >&2; exit 2 ;;
  esac
done

if [[ -z "$MODEL" ]]; then
  echo "[vllm] --model is required." >&2
  exit 2
fi

echo "[vllm] Checking GPU..."
nvidia-smi

if ! python3 -c "import vllm" >/dev/null 2>&1; then
  echo "[vllm] Installing vllm..."
  python3 -m pip install -q vllm
fi

if [[ -f "$PID_FILE" ]]; then
  old_pid="$(tr -d '[:space:]' < "$PID_FILE" || true)"
  if [[ "$old_pid" =~ ^[0-9]+$ ]] && kill -0 "$old_pid" 2>/dev/null; then
    echo "[vllm] Stopping previous vLLM process (PID: ${old_pid})..."
    kill "$old_pid" 2>/dev/null || true
    sleep 2
  fi
fi

cmd=(
  python3 -m vllm.entrypoints.openai.api_server
  --host 127.0.0.1
  --port "$PORT"
  --model "$MODEL"
  --tensor-parallel-size "$TENSOR_PARALLEL"
  --max-model-len "$MAX_MODEL_LEN"
  --gpu-memory-utilization "$GPU_MEM_UTIL"
)

if [[ -n "$SERVED_NAME" ]]; then
  cmd+=(--served-model-name "$SERVED_NAME")
fi

if [[ -n "$EXTRA_ARGS" ]]; then
  read -r -a extra_arr <<< "$EXTRA_ARGS"
  cmd+=("${extra_arr[@]}")
fi

echo "[vllm] Starting OpenAI-compatible server on 127.0.0.1:${PORT} for '${MODEL}'..."
nohup "${cmd[@]}" >"$LOG_FILE" 2>&1 &
vllm_pid=$!
printf '%s\n' "$vllm_pid" >"$PID_FILE"

elapsed=0
while (( elapsed < WAIT_SECS )); do
  if ! kill -0 "$vllm_pid" 2>/dev/null; then
    echo "[vllm] Server process exited unexpectedly. Log tail:" >&2
    tail -n 40 "$LOG_FILE" >&2 || true
    exit 1
  fi
  if curl -sf "http://127.0.0.1:${PORT}/v1/models" >/dev/null 2>&1; then
    echo "[vllm] Server ready on http://127.0.0.1:${PORT}/v1 (PID: ${vllm_pid})"
    curl -sf "http://127.0.0.1:${PORT}/v1/models"
    echo
    exit 0
  fi
  sleep 2
  elapsed=$((elapsed + 2))
done

echo "[vllm] Timed out after ${WAIT_SECS}s waiting for /v1/models. Log tail:" >&2
tail -n 40 "$LOG_FILE" >&2 || true
exit 1
