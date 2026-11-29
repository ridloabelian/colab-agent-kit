#!/usr/bin/env bash
set -euo pipefail

OUTPUT=""
FPS="24"
SEGMENTS=()

usage() {
  cat <<'EOF'
Usage: stitch_segments.sh --output FINAL.mp4 SEG1.mp4 SEG2.mp4 [SEG3.mp4 ...]

Concatenate bridged video segments (preserving video + audio) into one MP4.
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --output|-o) OUTPUT="${2:-}"; shift 2 ;;
    --fps) FPS="${2:-}"; shift 2 ;;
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

for seg in "${SEGMENTS[@]}"; do
  abs_seg="$(cd "$(dirname "$seg")" && pwd)/$(basename "$seg")"
  printf "file '%s'\n" "$abs_seg" >>"$TMP_LIST"
done

echo "[stitch] Joining ${#SEGMENTS[@]} segments -> ${OUTPUT}"
ffmpeg -y -v error -f concat -safe 0 -i "$TMP_LIST" \
  -r "$FPS" \
  -c:v libx264 -preset medium -crf 17 -pix_fmt yuv420p \
  -c:a aac -b:a 192k -movflags +faststart \
  "$OUTPUT"

echo "[stitch] Done: ${OUTPUT}"
