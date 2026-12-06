# Workflow 3: Open-Source Video Generation with ComfyUI + MiniMax H3 (`comfyui-minimax`)

> [Bahasa Indonesia](#panduan-bahasa-indonesia)

Self-host **ComfyUI** + **MiniMax H3** (quantized `int8_convrot` + 8-step Turbo LoRA) on a Colab **L4 (24GB VRAM)** runtime so you generate native-audio video clips using your monthly Colab Compute Units instead of burning paid platform credits.

## Key Practices

1. **Always download into `/content` (ephemeral VM disk), NEVER Google Drive:**
   5 model files (~42 GB) pull down in ~2.5 minutes via multi-connection `aria2c`. Keeping scripts local lets you rebuild any fresh Colab VM in ~3 minutes.
2. **Explicit `dir=` and `out=` in `models.aria2.txt`:**
   Hugging Face CDN redirects can cause `aria2c` to save random hashed filenames. The manifest hardcodes every directory and filename.
3. **Keep the VM warm across consecutive clips:**
   Once ComfyUI and the 42 GB weights are loaded on an L4, run multiple generations back-to-back with zero redeployment cost (~1.6 CU per 12s clip, ~2.24 CU for full setup + 15s clip). Remember: Colab reclaims completely idle VMs after ~30–90 minutes and caps sessions at ~12 hours.
4. **Never hold a 50-minute foreground connection:**
   Submit workflows via `run_background.py submit` and poll status every ~60 seconds via `status` (or `wait`, `cancel`, or the automated `./workflows/comfyui-minimax/run.sh` launcher) so local disconnects never lose or duplicate work.
5. **First frame + shot density + audio cues:**
   Use a sharp frontal poster/keyframe as the start image, script dense shot cuts (e.g. 8–10 camera/subject transitions across 15s), and include explicit audio cues (e.g. `"132 BPM electronic drums, laser sweep, abrupt stop"`).

## Compliance & Terms Reminder

* Running open-source weights on a Colab GPU removes third-party platform pre-filters, **not legal or ToS rules**.
* Google Colab policy prohibits non-consensual deepfakes and impersonation.
* **MiniMax H3 Community License** requires prominent **"AI-generated"** disclosure when publishing outputs and prohibits fraud, impersonation, or restricted-region misuse.

## Quick Start

### Option A: Automated Launcher (`run.sh`)
```bash
./workflows/comfyui-minimax/run.sh \
  --workflow my_workflow_api.json \
  --input-image ./keyframe_01.png \
  --output-dir ./outputs/comfyui \
  --gpu L4,A100 \
  --export-log ./logs/minimax.ipynb
```
Pass `--keep` if you plan to run additional workflows against the warm VM (then re-run with `--reuse-session --skip-bootstrap`).

### Option B: Manual Step-by-Step Control
```bash
# 1. Acquire L4 in an isolated session
./scripts/snipe-gpu.sh --config .colab-sessions/minimax.sessions.json -s minimax -g L4

# 2. Upload manifest & bootstrap script, then install ComfyUI + pull weights (~2.5-3 min)
colab --config .colab-sessions/minimax.sessions.json upload -s minimax workflows/comfyui-minimax/models.aria2.txt /content/models.aria2.txt
colab --config .colab-sessions/minimax.sessions.json upload -s minimax workflows/comfyui-minimax/bootstrap_remote.sh /content/bootstrap_remote.sh
colab --config .colab-sessions/minimax.sessions.json upload -s minimax workflows/comfyui-minimax/run_background.py /content/run_background.py
colab --config .colab-sessions/minimax.sessions.json ssh -s minimax -- bash /content/bootstrap_remote.sh

# 3. Upload your ComfyUI API workflow JSON & input images, then submit asynchronously
colab --config .colab-sessions/minimax.sessions.json upload -s minimax my_workflow_api.json /content/workflow_api.json
colab --config .colab-sessions/minimax.sessions.json exec -s minimax --timeout 120 <<< '!python3 /content/run_background.py submit --workflow /content/workflow_api.json'

# 4. Poll every 60s without risking timeout
colab --config .colab-sessions/minimax.sessions.json exec -s minimax --timeout 60 <<< '!python3 /content/run_background.py status'

# 5. Download from /content/ComfyUI/output, export log, and ALWAYS stop when finished
colab --config .colab-sessions/minimax.sessions.json log -s minimax -o ./logs/minimax.ipynb
colab --config .colab-sessions/minimax.sessions.json stop -s minimax
```

---

## Panduan Bahasa Indonesia

Workflow ini men-deploy **ComfyUI + MiniMax H3** (model kuantisasi `int8_convrot` + 8-step Turbo LoRA) di GPU Colab **L4 (24GB VRAM)** memakai Compute Units bawaan langganan Google AI, tanpa memotong kredit platform eksternal.

### Praktik Penting
1. **Simpan model di disk sementara (`/content`), jangan di Google Drive:** 5 file (~42 GB) selesai diunduh dalam ±2.5 menit memakai `aria2c`. Karena VM Colab bersifat sementara, simpan skrip di lokal agar lingkungan bisa dibangun ulang kapan saja.
2. **Tulis nama file secara eksplisit di `models.aria2.txt`:** Redirect Hugging Face membuat nama file acak jika tidak dipaksa dengan `out=...`.
3. **Biarkan VM tetap hidup selama produksi beruntun:** Jika ingin membuat beberapa video berturut-turut, jangan matikan L4 dulu agar tidak mengulang setup 42 GB (~1.6 CU per klip 12 detik). Tetap matikan dengan `colab stop` setelah selesai (Colab memutus VM jika idle 30–90 menit; batas sesi ±12 jam).
4. **Jalankan di latar belakang (`run_background.py`):** Jangan menunggu 30–50 menit di satu koneksi langsung; submit job lalu pantau statusnya setiap 1 menit.
5. **Kepatuhan Aturan:** Meski tidak ada sensor awal seperti platform SaaS, kebijakan Colab melarang *deepfake* dan lisensi MiniMax H3 mewajibkan label **"AI-generated"** saat dipublikasikan.
