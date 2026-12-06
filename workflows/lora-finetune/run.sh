#!/usr/bin/env bash
set -euo pipefail

WORKFLOW_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "$WORKFLOW_DIR/../.." && pwd)"
# shellcheck source=../../scripts/lib/common.sh
source "$REPO_ROOT/scripts/lib/common.sh"

DATASET=""
OUTPUT_DIR="./outputs/lora_adapter"
BASE_MODEL="Qwen/Qwen2.5-3B-Instruct"
EPOCHS="2"
LORA_R="16"
LORA_ALPHA="32"
LR="2e-4"
MAX_SEQ_LEN="1024"
BATCH_SIZE="2"
GRAD_ACCUM="8"
SMOKE_STEPS="5"
SKIP_SMOKE=0
GPU="L4,A100"
JOB="lora-$(date +%s)"
TIMEOUT="1800"
SNIPE_ROUNDS="10"
SNIPE_INTERVAL="30"
CUSTOM_CONFIG=""
EXPORT_LOG=""
KEEP=0

usage() {
  cat <<'EOF'
Usage: run.sh --dataset DATA.jsonl [OPTIONS]

Validate a JSONL dataset locally (0 CU), run a short QLoRA smoke test, train
the LoRA adapter on an isolated Colab L4/A100 GPU, and download the adapter.

Options:
      --dataset FILE         Local Alpaca or chat JSONL dataset (required)
      --output-dir DIR       Local folder to extract LoRA adapter (default: ./outputs/lora_adapter)
      --base-model ID        Hugging Face model ID (default: Qwen/Qwen2.5-3B-Instruct)
      --epochs N             Training epochs (default: 2)
      --lora-r N             LoRA rank (default: 16)
      --lora-alpha N         LoRA alpha (default: 32)
      --lr FLOAT             Learning rate (default: 2e-4)
      --max-seq-len N        Max token sequence length (default: 1024)
      --batch-size N         Per-device batch size (default: 2)
      --grad-accum N         Gradient accumulation steps (default: 8)
      --smoke-steps N        Steps for pre-flight smoke check (default: 5)
      --skip-smoke           Skip smoke-steps test and start full training directly
      --gpu LIST             GPU priority list (default: L4,A100)
      --job NAME             Colab session name (default: lora-<timestamp>)
      --config PATH          Override isolated sessions.json path
      --snipe-rounds N       Max GPU snipe rounds (default: 10)
      --snipe-interval SEC   Seconds between snipe rounds (default: 30)
      --timeout SEC          colab exec idle timeout (default: 1800)
      --export-log FILE      Export session .ipynb log on exit
      --keep                 Keep Colab VM alive after run
  -h, --help                 Show this help
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --dataset) DATASET="${2:-}"; shift 2 ;;
    --output-dir) OUTPUT_DIR="${2:-}"; shift 2 ;;
    --base-model) BASE_MODEL="${2:-}"; shift 2 ;;
    --epochs) EPOCHS="${2:-}"; shift 2 ;;
    --lora-r) LORA_R="${2:-}"; shift 2 ;;
    --lora-alpha) LORA_ALPHA="${2:-}"; shift 2 ;;
    --lr) LR="${2:-}"; shift 2 ;;
    --max-seq-len) MAX_SEQ_LEN="${2:-}"; shift 2 ;;
    --batch-size) BATCH_SIZE="${2:-}"; shift 2 ;;
    --grad-accum) GRAD_ACCUM="${2:-}"; shift 2 ;;
    --smoke-steps) SMOKE_STEPS="${2:-}"; shift 2 ;;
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

if [[ -z "$DATASET" || ! -f "$DATASET" ]]; then
  log_err "Valid --dataset JSONL file is required."
  usage >&2
  exit 2
fi

require_colab

TMP_DIR="$(mktemp -d)"
PREP_DIR="${TMP_DIR}/prepared"
OUT_TAR="${TMP_DIR}/lora_adapter.tar.gz"
SESSION_CREATED=0

if [[ -n "$CUSTOM_CONFIG" ]]; then
  COLAB_CONFIG="$CUSTOM_CONFIG"
else
  SESSIONS_DIR="${COLAB_SESSIONS_DIR:-${REPO_ROOT}/.colab-sessions}"
  mkdir -p "$SESSIONS_DIR"
  COLAB_CONFIG="${SESSIONS_DIR}/${JOB}.sessions.json"
fi
mkdir -p "$(dirname "$COLAB_CONFIG")" "$OUTPUT_DIR"

cleanup() {
  local rc=$?
  rm -rf "$TMP_DIR"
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

log_info "Validating & splitting dataset locally (0 CU)..."
python3 "$WORKFLOW_DIR/prepare_dataset.py" \
  --input "$DATASET" \
  --output-dir "$PREP_DIR"

"$REPO_ROOT/scripts/snipe-gpu.sh" \
  --config "$COLAB_CONFIG" \
  --session "$JOB" \
  --gpus "$GPU" \
  --max-rounds "$SNIPE_ROUNDS" \
  --interval "$SNIPE_INTERVAL"
SESSION_CREATED=1

printf '!nvidia-smi\n' | colab_cmd exec -s "$JOB" --timeout 60

colab_cmd upload -s "$JOB" "${PREP_DIR}/train.jsonl" "/content/train.jsonl"
EVAL_FLAG=""
if [[ -s "${PREP_DIR}/eval.jsonl" ]]; then
  colab_cmd upload -s "$JOB" "${PREP_DIR}/eval.jsonl" "/content/eval.jsonl"
  EVAL_FLAG="--eval-jsonl /content/eval.jsonl"
fi
colab_cmd upload -s "$JOB" "$WORKFLOW_DIR/train_lora.py" "/content/train_lora.py"

log_info "Installing QLoRA dependencies on Colab runtime..."
colab_cmd exec -s "$JOB" --timeout "$TIMEOUT" <<'EOF'
%%bash
set -euo pipefail
pip install -q transformers datasets peft bitsandbytes accelerate
EOF

printf -v q_model '%q' "$BASE_MODEL"
printf -v q_epochs '%q' "$EPOCHS"
printf -v q_r '%q' "$LORA_R"
printf -v q_alpha '%q' "$LORA_ALPHA"
printf -v q_lr '%q' "$LR"
printf -v q_seq '%q' "$MAX_SEQ_LEN"
printf -v q_bs '%q' "$BATCH_SIZE"
printf -v q_ga '%q' "$GRAD_ACCUM"
printf -v q_smoke '%q' "$SMOKE_STEPS"

if [[ "$SKIP_SMOKE" -eq 0 && "$SMOKE_STEPS" -gt 0 ]]; then
  log_info "Running ${SMOKE_STEPS}-step QLoRA smoke test..."
  colab_cmd exec -s "$JOB" --timeout "$TIMEOUT" <<EOF
%%bash
set -euo pipefail
python3 /content/train_lora.py \
  --train-jsonl /content/train.jsonl \
  --base-model ${q_model} \
  --output-dir /content/lora_smoke \
  --lora-r ${q_r} \
  --lora-alpha ${q_alpha} \
  --max-seq-len ${q_seq} \
  --batch-size ${q_bs} \
  --grad-accum ${q_ga} \
  --smoke-steps ${q_smoke}
EOF
fi

log_info "Running full QLoRA training..."
colab_cmd exec -s "$JOB" --timeout "$TIMEOUT" <<EOF
%%bash
set -euo pipefail
python3 /content/train_lora.py \
  --train-jsonl /content/train.jsonl \
  ${EVAL_FLAG} \
  --base-model ${q_model} \
  --output-dir /content/lora_out \
  --epochs ${q_epochs} \
  --lr ${q_lr} \
  --lora-r ${q_r} \
  --lora-alpha ${q_alpha} \
  --max-seq-len ${q_seq} \
  --batch-size ${q_bs} \
  --grad-accum ${q_ga}
tar -czf /content/lora_adapter.tar.gz -C /content/lora_out .
EOF

colab_cmd download -s "$JOB" "/content/lora_adapter.tar.gz" "$OUT_TAR"
tar -xzf "$OUT_TAR" -C "$OUTPUT_DIR"
log_info "Saved LoRA adapter to ${OUTPUT_DIR}"
