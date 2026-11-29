#!/usr/bin/env bash
set -euo pipefail

# Remote Colab bootstrap script for ComfyUI + MiniMax H3 on ephemeral /content disk.

COMFY_DIR="${COMFY_DIR:-/content/ComfyUI}"
MANIFEST="${MANIFEST:-/content/models.aria2.txt}"
LOG_FILE="${COMFY_LOG:-/content/comfyui.log}"

echo "[bootstrap] Verifying GPU..."
nvidia-smi

echo "[bootstrap] Installing aria2..."
if ! command -v aria2c >/dev/null 2>&1; then
  apt-get update -qq && apt-get install -y -qq aria2
fi

if [[ ! -d "$COMFY_DIR" ]]; then
  echo "[bootstrap] Cloning ComfyUI into ${COMFY_DIR}..."
  git clone --depth 1 https://github.com/comfyanonymous/ComfyUI.git "$COMFY_DIR"
fi

echo "[bootstrap] Installing ComfyUI dependencies..."
python3 -m pip install -q -r "${COMFY_DIR}/requirements.txt"

mkdir -p \
  "${COMFY_DIR}/models/diffusion_models" \
  "${COMFY_DIR}/models/text_encoders" \
  "${COMFY_DIR}/models/vae" \
  "${COMFY_DIR}/models/loras"

if [[ -f "$MANIFEST" ]]; then
  echo "[bootstrap] Downloading MiniMax H3 weights into /content via aria2c..."
  aria2c \
    --continue=true \
    --max-connection-per-server=16 \
    --split=16 \
    --max-concurrent-downloads=4 \
    --min-split-size=8M \
    --summary-interval=15 \
    -i "$MANIFEST"
else
  echo "[bootstrap] Warning: manifest ${MANIFEST} not found; skipping weight download." >&2
fi

if pgrep -f "ComfyUI/main.py" >/dev/null 2>&1; then
  echo "[bootstrap] ComfyUI server is already running."
else
  echo "[bootstrap] Starting ComfyUI server on 127.0.0.1:8188..."
  nohup python3 "${COMFY_DIR}/main.py" --listen 127.0.0.1 --port 8188 >"$LOG_FILE" 2>&1 &
  for _ in $(seq 1 30); do
    if curl -sf http://127.0.0.1:8188/system_stats >/dev/null 2>&1; then
      echo "[bootstrap] ComfyUI server is ready."
      exit 0
    fi
    sleep 2
  done
  echo "[bootstrap] ComfyUI started in background; check ${LOG_FILE} if still warming up."
fi
