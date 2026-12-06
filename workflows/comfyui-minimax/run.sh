#!/usr/bin/env bash
set -euo pipefail

WORKFLOW_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "$WORKFLOW_DIR/../.." && pwd)"
# shellcheck source=../../scripts/lib/common.sh
source "$REPO_ROOT/scripts/lib/common.sh"

WORKFLOW_JSON=""
OUTPUT_DIR="./outputs/comfyui"
GPU="L4,A100"
JOB="comfyui-$(date +%s)"
CUSTOM_CONFIG=""
REUSE_SESSION=0
POLL_INTERVAL="30"
MAX_WAIT="3600"
SKIP_BOOTSTRAP=0
BOOTSTRAP_ONLY=0
SNIPE_ROUNDS="10"
SNIPE_INTERVAL="30"
TIMEOUT="900"
EXPORT_LOG=""
KEEP=0
declare -a INPUT_IMAGES=()

usage() {
  cat <<'EOF'
Usage: run.sh (--workflow API_WORKFLOW.json | --bootstrap-only) [OPTIONS]

Deploy ComfyUI + MiniMax H3 onto /content on an isolated Colab GPU session,
submit an API workflow asynchronously, poll with short status checks, and
download generated outputs.

Options:
      --workflow FILE        ComfyUI API-format JSON workflow (required unless --bootstrap-only)
      --output-dir DIR       Local folder to download outputs (default: ./outputs/comfyui)
      --input-image FILE     Upload input image to /content/ComfyUI/input/ (repeatable)
      --gpu LIST             GPU priority list (default: L4,A100)
      --job NAME             Colab session name (default: comfyui-<timestamp>)
      --config PATH          Override isolated sessions.json path
      --reuse-session        Reuse existing session in --config without sniping a new VM
      --poll-interval SEC    Seconds between async status checks (default: 30)
      --max-wait SEC         Maximum total wait seconds for generation (default: 3600)
      --skip-bootstrap       Skip bootstrap_remote.sh (ComfyUI + weights already ready)
      --bootstrap-only       Bootstrap ComfyUI + weights only (implies keeping if --keep)
      --snipe-rounds N       Max GPU snipe rounds (default: 10)
      --snipe-interval SEC   Seconds between snipe rounds (default: 30)
      --timeout SEC          colab exec idle timeout for bootstrap step (default: 900)
      --export-log FILE      Export session .ipynb log on exit
      --keep                 Keep Colab VM alive after completion
  -h, --help                 Show this help
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --workflow) WORKFLOW_JSON="${2:-}"; shift 2 ;;
    --output-dir) OUTPUT_DIR="${2:-}"; shift 2 ;;
    --input-image) INPUT_IMAGES+=("${2:-}"); shift 2 ;;
    --gpu) GPU="${2:-}"; shift 2 ;;
    --job) JOB="${2:-}"; shift 2 ;;
    --config) CUSTOM_CONFIG="${2:-}"; shift 2 ;;
    --reuse-session) REUSE_SESSION=1; shift ;;
    --poll-interval) POLL_INTERVAL="${2:-}"; shift 2 ;;
    --max-wait) MAX_WAIT="${2:-}"; shift 2 ;;
    --skip-bootstrap) SKIP_BOOTSTRAP=1; shift ;;
    --bootstrap-only) BOOTSTRAP_ONLY=1; shift ;;
    --snipe-rounds) SNIPE_ROUNDS="${2:-}"; shift 2 ;;
    --snipe-interval) SNIPE_INTERVAL="${2:-}"; shift 2 ;;
    --timeout) TIMEOUT="${2:-}"; shift 2 ;;
    --export-log) EXPORT_LOG="${2:-}"; shift 2 ;;
    --keep) KEEP=1; shift ;;
    -h|--help) usage; exit 0 ;;
    *) log_err "Unknown option: $1"; usage >&2; exit 2 ;;
  esac
done

if [[ "$BOOTSTRAP_ONLY" -eq 1 && "$SKIP_BOOTSTRAP" -eq 1 ]]; then
  log_err "Cannot combine --bootstrap-only and --skip-bootstrap."
  exit 2
fi

if [[ "$BOOTSTRAP_ONLY" -eq 0 ]]; then
  if [[ -z "$WORKFLOW_JSON" || ! -f "$WORKFLOW_JSON" ]]; then
    log_err "Valid --workflow JSON file is required (or pass --bootstrap-only)."
    usage >&2
    exit 2
  fi
fi

for img in "${INPUT_IMAGES[@]}"; do
  if [[ ! -f "$img" ]]; then
    log_err "Input image not found: ${img}"
    exit 2
  fi
done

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
      colab_cmd stop -s "$JOB" || true
      colab_cmd sessions || true
      colab_cmd usage || true
    else
      log_warn "--keep set; leaving '${JOB}' running. Stop manually with:"
      log_warn "  colab --config '${COLAB_CONFIG}' stop -s '${JOB}'"
    fi
  fi
  return "$rc"
}
trap cleanup EXIT

if [[ "$REUSE_SESSION" -eq 0 ]]; then
  "$REPO_ROOT/scripts/snipe-gpu.sh" \
    --config "$COLAB_CONFIG" \
    --session "$JOB" \
    --gpus "$GPU" \
    --max-rounds "$SNIPE_ROUNDS" \
    --interval "$SNIPE_INTERVAL"
fi
SESSION_CREATED=1

printf '!nvidia-smi\n' | colab_cmd exec -s "$JOB" --timeout 60

if [[ "$SKIP_BOOTSTRAP" -eq 0 ]]; then
  log_info "Uploading bootstrap files & downloading MiniMax H3 weights into /content..."
  colab_cmd upload -s "$JOB" "$WORKFLOW_DIR/models.aria2.txt" "/content/models.aria2.txt"
  colab_cmd upload -s "$JOB" "$WORKFLOW_DIR/bootstrap_remote.sh" "/content/bootstrap_remote.sh"
  colab_cmd upload -s "$JOB" "$WORKFLOW_DIR/run_background.py" "/content/run_background.py"
  colab_cmd exec -s "$JOB" --timeout "$TIMEOUT" <<'EOF'
%%bash
set -euo pipefail
bash /content/bootstrap_remote.sh
EOF
else
  colab_cmd upload -s "$JOB" "$WORKFLOW_DIR/run_background.py" "/content/run_background.py"
fi

if [[ "$BOOTSTRAP_ONLY" -eq 1 ]]; then
  log_info "ComfyUI + MiniMax H3 bootstrap completed on session '${JOB}'."
  exit 0
fi

for img in "${INPUT_IMAGES[@]}"; do
  base_img="$(basename "$img")"
  log_info "Uploading input image '${img}' -> /content/ComfyUI/input/${base_img}..."
  colab_cmd upload -s "$JOB" "$img" "/content/ComfyUI/input/${base_img}"
done

log_info "Uploading workflow '${WORKFLOW_JSON}' and submitting async prompt..."
colab_cmd upload -s "$JOB" "$WORKFLOW_JSON" "/content/workflow_api.json"
colab_cmd exec -s "$JOB" --timeout 120 <<'EOF'
%%bash
set -euo pipefail
python3 /content/run_background.py submit --workflow /content/workflow_api.json
EOF

start_epoch="$(date +%s)"
final_json=""

while true; do
  set +e
  status_raw="$(colab_cmd exec -s "$JOB" --timeout 60 2>&1 <<'EOF'
%%bash
set -euo pipefail
python3 /content/run_background.py status
EOF
)"
  status_rc=$?
  set -e

  parsed_line="$(python3 - "$status_raw" <<'PY' || true
import json, sys
text = sys.argv[1]
dec = json.JSONDecoder()
last_obj = None
for idx, ch in enumerate(text):
    if ch == "{":
        try:
            obj, _ = dec.raw_decode(text[idx:])
            if isinstance(obj, dict) and "state" in obj:
                last_obj = obj
        except json.JSONDecodeError:
            pass
if last_obj is not None:
    print(last_obj.get("state", ""))
    print(json.dumps(last_obj))
PY
)"
  state="$(printf '%s\n' "$parsed_line" | sed -n '1p')"
  payload="$(printf '%s\n' "$parsed_line" | sed -n '2p')"

  if [[ "$state" == "completed" ]]; then
    final_json="$payload"
    log_info "ComfyUI job completed."
    break
  elif [[ "$state" == "error" ]]; then
    log_err "ComfyUI job failed: ${payload}"
    exit 1
  elif [[ "$status_rc" -ne 0 && -z "$state" ]]; then
    log_warn "Status check failed (exit ${status_rc}); retrying..."
  else
    log_info "ComfyUI job state: ${state:-pending}..."
  fi

  now_epoch="$(date +%s)"
  elapsed=$((now_epoch - start_epoch))
  if (( elapsed >= MAX_WAIT )); then
    log_err "Timed out after ${elapsed}s waiting for ComfyUI job."
    exit 1
  fi

  if (( POLL_INTERVAL > 0 )); then
    sleep "$POLL_INTERVAL"
  fi
done

downloaded=0
while IFS=$'\t' read -r remote_path local_name; do
  [[ -n "$remote_path" && -n "$local_name" ]] || continue
  log_info "Downloading '${remote_path}' -> '${OUTPUT_DIR}/${local_name}'..."
  colab_cmd download -s "$JOB" "$remote_path" "${OUTPUT_DIR}/${local_name}"
  downloaded=$((downloaded + 1))
done < <(python3 - "$final_json" <<'PY'
import json, sys
data = json.loads(sys.argv[1])
for item in data.get("files", []):
    fname = item.get("filename", "")
    if not fname:
        continue
    ftype = item.get("type", "output") or "output"
    sub = (item.get("subfolder", "") or "").strip("/")
    parts = ["/content/ComfyUI", ftype]
    if sub:
        parts.append(sub)
    parts.append(fname)
    print("/".join(parts) + "\t" + fname)
PY
)

log_info "Downloaded ${downloaded} output file(s) to ${OUTPUT_DIR}."
