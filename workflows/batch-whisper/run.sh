#!/usr/bin/env bash
set -euo pipefail

WORKFLOW_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "$WORKFLOW_DIR/../.." && pwd)"
# shellcheck source=../../scripts/lib/common.sh
source "$REPO_ROOT/scripts/lib/common.sh"

INPUT_DIR=""
OUTPUT_DIR="./outputs/transcripts"
MODEL="large-v3"
LANGUAGE=""
GPU="T4"
JOB="whisper-$(date +%s)"
TIMEOUT="900"
EXPORT_LOG=""
KEEP=0

usage() {
  cat <<'EOF'
Usage: run.sh --input-dir DIR --output-dir DIR [OPTIONS]

Batch transcribe audio/video folders on a Colab T4 GPU using faster-whisper.

Options:
      --input-dir DIR       Local folder with media files (required)
      --output-dir DIR      Local destination for .srt/.json (default: ./outputs/transcripts)
      --model NAME          Whisper model (default: large-v3)
      --language CODE       Optional ISO language code (e.g. en, id, zh)
      --gpu LIST            GPU priority list (default: T4)
      --job NAME            Colab session name (default: whisper-<timestamp>)
      --timeout SEC         colab exec idle timeout (default: 900)
      --export-log FILE     Export session .ipynb log on exit
      --keep                Keep Colab VM alive after run
  -h, --help                Show this help
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --input-dir) INPUT_DIR="${2:-}"; shift 2 ;;
    --output-dir) OUTPUT_DIR="${2:-}"; shift 2 ;;
    --model) MODEL="${2:-}"; shift 2 ;;
    --language) LANGUAGE="${2:-}"; shift 2 ;;
    --gpu) GPU="${2:-}"; shift 2 ;;
    --job) JOB="${2:-}"; shift 2 ;;
    --timeout) TIMEOUT="${2:-}"; shift 2 ;;
    --export-log) EXPORT_LOG="${2:-}"; shift 2 ;;
    --keep) KEEP=1; shift ;;
    -h|--help) usage; exit 0 ;;
    *) log_err "Unknown option: $1"; usage >&2; exit 2 ;;
  esac
done

if [[ -z "$INPUT_DIR" || ! -d "$INPUT_DIR" ]]; then
  log_err "Valid --input-dir directory is required."
  usage >&2
  exit 2
fi

require_colab
mkdir -p "$OUTPUT_DIR" "${REPO_ROOT}/.colab-sessions"
COLAB_CONFIG="${REPO_ROOT}/.colab-sessions/${JOB}.sessions.json"
TMP_TAR="$(mktemp /tmp/whisper_in_XXXXXX.tar.gz)"
TMP_OUT_TAR="$(mktemp /tmp/whisper_out_XXXXXX.tar.gz)"
SESSION_CREATED=0

cleanup() {
  local rc=$?
  rm -f "$TMP_TAR" "$TMP_OUT_TAR"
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

log_info "Packing media directory '${INPUT_DIR}'..."
tar -czf "$TMP_TAR" -C "$INPUT_DIR" .

"$REPO_ROOT/scripts/snipe-gpu.sh" --config "$COLAB_CONFIG" --session "$JOB" --gpus "$GPU" --max-rounds 10
SESSION_CREATED=1

printf '!nvidia-smi\n' | colab_cmd exec -s "$JOB" --timeout 60

colab_cmd upload -s "$JOB" "$TMP_TAR" "/content/media_in.tar.gz"
colab_cmd upload -s "$JOB" "$WORKFLOW_DIR/transcribe_batch.py" "/content/transcribe_batch.py"

LANG_FLAG=""
if [[ -n "$LANGUAGE" ]]; then
  LANG_FLAG="--language ${LANGUAGE}"
fi

colab_cmd exec -s "$JOB" --timeout "$TIMEOUT" <<EOF
%%bash
set -euo pipefail
mkdir -p /content/media_in /content/transcripts
tar -xzf /content/media_in.tar.gz -C /content/media_in
pip install -q faster-whisper
python3 /content/transcribe_batch.py \
  --input-dir /content/media_in \
  --output-dir /content/transcripts \
  --model "${MODEL}" ${LANG_FLAG}
tar -czf /content/transcripts_out.tar.gz -C /content/transcripts .
EOF

colab_cmd download -s "$JOB" "/content/transcripts_out.tar.gz" "$TMP_OUT_TAR"
tar -xzf "$TMP_OUT_TAR" -C "$OUTPUT_DIR"
log_info "Transcripts saved to ${OUTPUT_DIR}"
