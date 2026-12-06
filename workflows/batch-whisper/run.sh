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
BEAM_SIZE="5"
COMPUTE_TYPE="float16"
LIMIT="0"
OVERWRITE=0
GPU="T4"
JOB="whisper-$(date +%s)"
TIMEOUT="900"
SNIPE_ROUNDS="10"
SNIPE_INTERVAL="30"
CUSTOM_CONFIG=""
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
      --beam-size N         Whisper beam size (default: 5)
      --compute-type TYPE   CTranslate2 compute type (default: float16)
      --limit N             Transcribe at most N pending files (0 = all)
      --overwrite           Re-transcribe files even if .srt already exists locally
      --gpu LIST            GPU priority list (default: T4)
      --job NAME            Colab session name (default: whisper-<timestamp>)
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
    --input-dir) INPUT_DIR="${2:-}"; shift 2 ;;
    --output-dir) OUTPUT_DIR="${2:-}"; shift 2 ;;
    --model) MODEL="${2:-}"; shift 2 ;;
    --language) LANGUAGE="${2:-}"; shift 2 ;;
    --beam-size) BEAM_SIZE="${2:-}"; shift 2 ;;
    --compute-type) COMPUTE_TYPE="${2:-}"; shift 2 ;;
    --limit) LIMIT="${2:-}"; shift 2 ;;
    --overwrite) OVERWRITE=1; shift ;;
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

if [[ -z "$INPUT_DIR" || ! -d "$INPUT_DIR" ]]; then
  log_err "Valid --input-dir directory is required."
  usage >&2
  exit 2
fi

require_colab
mkdir -p "$OUTPUT_DIR"
TMP_DIR="$(mktemp -d)"
TMP_TAR="${TMP_DIR}/media_in.tar.gz"
TMP_OUT_TAR="${TMP_DIR}/transcripts_out.tar.gz"
SESSION_CREATED=0

if [[ -n "$CUSTOM_CONFIG" ]]; then
  COLAB_CONFIG="$CUSTOM_CONFIG"
else
  SESSIONS_DIR="${COLAB_SESSIONS_DIR:-${REPO_ROOT}/.colab-sessions}"
  mkdir -p "$SESSIONS_DIR"
  COLAB_CONFIG="${SESSIONS_DIR}/${JOB}.sessions.json"
fi
mkdir -p "$(dirname "$COLAB_CONFIG")"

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

pending_count="$(python3 - "$INPUT_DIR" "$OUTPUT_DIR" "$TMP_TAR" "$OVERWRITE" "$LIMIT" <<'PY'
import sys, tarfile
from pathlib import Path

MEDIA_EXTS = {".mp4", ".mov", ".mkv", ".webm", ".mp3", ".wav", ".m4a", ".flac", ".ogg", ".aac"}
in_dir = Path(sys.argv[1])
out_dir = Path(sys.argv[2])
tar_path = Path(sys.argv[3])
overwrite = sys.argv[4] == "1"
limit = int(sys.argv[5])

all_files = sorted(p for p in in_dir.rglob("*") if p.is_file() and p.suffix.lower() in MEDIA_EXTS)
pending = []
for p in all_files:
    rel = p.relative_to(in_dir)
    srt = (out_dir / rel.with_suffix("")).with_suffix(".srt")
    if overwrite or not srt.is_file():
        pending.append((p, rel))

if limit > 0:
    pending = pending[:limit]

if pending:
    with tarfile.open(tar_path, "w:gz") as tf:
        for p, rel in pending:
            tf.add(p, arcname=str(rel))

print(len(pending))
PY
)"

if [[ "$pending_count" -eq 0 ]]; then
  log_info "All media files already transcribed; skipping GPU allocation (0 CU)."
  exit 0
fi

log_info "Packed ${pending_count} pending media file(s) -> ${TMP_TAR}"

"$REPO_ROOT/scripts/snipe-gpu.sh" \
  --config "$COLAB_CONFIG" \
  --session "$JOB" \
  --gpus "$GPU" \
  --max-rounds "$SNIPE_ROUNDS" \
  --interval "$SNIPE_INTERVAL"
SESSION_CREATED=1

printf '!nvidia-smi\n' | colab_cmd exec -s "$JOB" --timeout 60

colab_cmd upload -s "$JOB" "$TMP_TAR" "/content/media_in.tar.gz"
colab_cmd upload -s "$JOB" "$WORKFLOW_DIR/transcribe_batch.py" "/content/transcribe_batch.py"

printf -v q_model '%q' "$MODEL"
printf -v q_compute '%q' "$COMPUTE_TYPE"
printf -v q_beam '%q' "$BEAM_SIZE"
printf -v q_limit '%q' "$LIMIT"

EXTRA_ARGS=""
if [[ -n "$LANGUAGE" ]]; then
  printf -v q_lang '%q' "$LANGUAGE"
  EXTRA_ARGS+=" --language ${q_lang}"
fi
if [[ "$OVERWRITE" -eq 1 ]]; then
  EXTRA_ARGS+=" --overwrite"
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
  --model ${q_model} \
  --compute-type ${q_compute} \
  --beam-size ${q_beam} \
  --limit ${q_limit}${EXTRA_ARGS}
tar -czf /content/transcripts_out.tar.gz -C /content/transcripts .
EOF

colab_cmd download -s "$JOB" "/content/transcripts_out.tar.gz" "$TMP_OUT_TAR"
tar -xzf "$TMP_OUT_TAR" -C "$OUTPUT_DIR"
log_info "Transcripts saved to ${OUTPUT_DIR}"
