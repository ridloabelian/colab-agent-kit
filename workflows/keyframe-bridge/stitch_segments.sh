#!/usr/bin/env bash
set -euo pipefail

OUTPUT=""
FPS="24"
CRF="17"
NO_AUDIO=0
SEGMENTS=()

usage() {
  cat <<'EOF'
Usage: stitch_segments.sh --output FINAL.mp4 SEG1.mp4 SEG2.mp4 [SEG3.mp4 ...]

Concatenate bridged video segments (preserving video + audio) into one MP4.

Options:
  -o, --output FILE    Destination MP4 path (required)
      --fps N          Output frame rate (default: 24)
      --crf N          libx264 CRF quality (default: 17)
      --no-audio       Drop audio track (-an) instead of re-encoding AAC
  -h, --help           Show this help
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --output|-o) OUTPUT="${2:-}"; shift 2 ;;
    --fps) FPS="${2:-}"; shift 2 ;;
    --crf) CRF="${2:-}"; shift 2 ;;
    --no-audio) NO_AUDIO=1; shift ;;
    -h|--help) usage; exit 0 ;;
    *) SEGMENTS+=("$1"); shift ;;
  esac
done

if [[ -z "$OUTPUT" || "${#SEGMENTS[@]}" -lt 2 ]]; then
  echo "Error: --output and at least 2 segment files are required." >&2
  usage >&2
  exit 2
fi

for seg in "${SEGMENTS[@]}"; do
  if [[ ! -f "$seg" ]]; then
    echo "Error: segment not found: $seg" >&2
    exit 2
  fi
done

if ! command -v ffmpeg >/dev/null 2>&1; then
  echo "Error: ffmpeg is required." >&2
  exit 1
fi

mkdir -p "$(dirname "$OUTPUT")"
TMP_LIST="$(mktemp)"
trap 'rm -f "$TMP_LIST"' EXIT

sq="'"
rep="'\\''"
for seg in "${SEGMENTS[@]}"; do
  abs_seg="$(cd "$(dirname "$seg")" && pwd)/$(basename "$seg")"
  escaped_seg="${abs_seg//$sq/$rep}"
  printf "file '%s'\n" "$escaped_seg" >>"$TMP_LIST"
done

audio_args=(-c:a aac -b:a 192k)
if [[ "$NO_AUDIO" -eq 1 ]]; then
  audio_args=(-an)
fi

echo "[stitch] Joining ${#SEGMENTS[@]} segments -> ${OUTPUT}"
ffmpeg -y -v error -f concat -safe 0 -i "$TMP_LIST" \
  -r "$FPS" \
  -c:v libx264 -preset medium -crf "$CRF" -pix_fmt yuv420p \
  "${audio_args[@]}" -movflags +faststart \
  "$OUTPUT"

echo "[stitch] Done: ${OUTPUT}"
