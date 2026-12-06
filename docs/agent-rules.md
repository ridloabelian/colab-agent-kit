# Ready-to-Paste Agent Rules & Prompt Templates

Copy these rules into your agent instructions (`CLAUDE.md`, `GEMINI.md`, `.cursorrules`, or system rules) and use the prompt templates below for Antigravity, Claude Code, or Codex.

---

## A. System Rules / Spending Guardrails (English)

```markdown
## Google Colab CLI Rules
1. Run `colab usage` and `colab sessions` before allocating any GPU.
2. Never share `~/.config/colab-cli/sessions.json` across parallel tasks. Pass `--config .colab-sessions/<job>.sessions.json` BEFORE the subcommand, or run `./scripts/run-isolated.sh`.
3. Never rely on `colab exec` default 30s idle timeout: always pass `--timeout 900` (or `--timeout 0` / background polling).
4. Set `COLAB_CLI_ASSIGN_RETRIES=0` when polling scarce GPUs (use `./scripts/snipe-gpu.sh`).
5. Always verify GPU allocation with `nvidia-smi` and run a short smoke test (2 seconds / 1 frame) before running full jobs.
6. Always run `colab log -s <name> -o logs/<name>.ipynb` and `colab stop -s <name>` on success OR failure, verify `colab sessions` is empty, and re-check `colab usage` 10 minutes later.
7. Never purchase extra Compute Units (`colab pay`) without explicit user confirmation.
```

## B. Aturan Sistem / Anti-Boncos untuk Agent (Bahasa Indonesia)

```markdown
## Aturan Wajib Google Colab CLI
1. Selalu jalankan `colab usage` dan `colab sessions` sebelum menyewa GPU.
2. Untuk tugas paralel, wajib isolasi state lewat `--config .colab-sessions/<job>.sessions.json` SEBELUM subcommand, atau gunakan `./scripts/run-isolated.sh`.
3. Jangan pakai timeout bawaan `colab exec` (30 detik): wajib tambahkan `--timeout 900` (atau jalankan proses panjang di background lalu polling).
4. Gunakan `COLAB_CLI_ASSIGN_RETRIES=0` saat mengantre GPU (`./scripts/snipe-gpu.sh`).
5. Selalu cek `nvidia-smi` dan uji coba singkat (2 detik / 1 frame) sebelum memproses pekerjaan penuh.
6. Baik berhasil maupun gagal, wajib ekspor `colab log`, jalankan `colab stop`, pastikan `colab sessions` kosong, dan cek ulang `colab usage` 10 menit kemudian.
7. Dilarang membeli Compute Unit tambahan tanpa izin eksplisit pengguna.
```

---

## C. Prompt Templates per Workflow

### 1. Environment Check & Safety Fuse
* **EN:** "Use `./scripts/check-env.sh` to verify `google-colab-cli` and check my Colab Compute Unit balance. Then arm `./scripts/safety-fuse.sh --after 2h --detach` so all VMs automatically stop in 2 hours even if our session disconnects."
* **ID:** "Jalankan `./scripts/check-env.sh` untuk mengecek `google-colab-cli` dan sisa saldo CU Colab saya. Setelah itu pasang sekring lokal `./scripts/safety-fuse.sh --after 2h --detach` agar semua VM otomatis mati dalam 2 jam jika sesi terputus."

### 2. Video Super-Resolution (Real-ESRGAN)
* **EN:** "Run `./workflows/upscale-realesrgan/run.sh --input ./clip.mp4 --output ./outputs/clip_1080p.mp4 --target-height 1080 --denoise 0.5 --export-log ./logs/upscale.ipynb`. Keep the 2-second smoke test enabled, verify `nvidia-smi`, download the result, and confirm `colab stop`."
* **ID:** "Jalankan `./workflows/upscale-realesrgan/run.sh --input ./clip.mp4 --output ./outputs/clip_1080p.mp4 --target-height 1080 --denoise 0.5 --export-log ./logs/upscale.ipynb`. Pastikan tes 2 detik jalan dulu, cek `nvidia-smi`, unduh hasilnya, dan pastikan mesin dimatikan."

### 3. Blender 3D FPV City Render
* **EN:** "First run `python3 workflows/blender-fpv-render/build_city_scene.py --fetch-only --bbox <lat1,lon1,lat2,lon2> --out ./outputs/osm.json` and tell me the building height coverage. If sufficient, build `city_scene.blend` locally and render camera `FPV_StreetNeon` on Colab L4 (`--relay-t4` if L4 is busy) using `./workflows/blender-fpv-render/run.sh`."
* **ID:** "Ambil data OSM dulu pakai `build_city_scene.py --fetch-only` untuk area `<bbox...>` dan laporkan persentase data tingginya. Jika cukup, buat `.blend` secara lokal lalu render kamera `FPV_StreetNeon` di Colab L4 lewat `./workflows/blender-fpv-render/run.sh`."

### 4. ComfyUI + MiniMax H3 Deployment
* **EN:** "Use `./scripts/snipe-gpu.sh --config .colab-sessions/minimax.sessions.json -s minimax -g L4` to acquire an L4. Bootstrap ComfyUI + MiniMax H3 onto `/content` using `workflows/comfyui-minimax/bootstrap_remote.sh` and `models.aria2.txt`. Submit `workflow_api.json` with `run_background.py submit`, poll every 60s with `status`, and ask me before stopping the VM in case I want to generate another clip."
* **ID:** "Sewa L4 terisolasi dengan `snipe-gpu.sh`, install ComfyUI + model MiniMax H3 ke `/content` lewat `bootstrap_remote.sh` dan `models.aria2.txt`. Jalankan `run_background.py submit`, pantau tiap 60 detik, dan tanyakan dulu sebelum mematikan mesin jika saya masih mau generate klip berikutnya."

### 5. Viral Video Remake (3-Keyframe Bridging)
* **EN:** "Extract 3 keyframes from `./ref.mp4` using `workflows/keyframe-bridge/extract_keyframes.py --contact-sheet`. After I swap the subject in those 3 PNGs, bridge them sequentially using MiniMax H3 start-end frame mode on A100/L4 and stitch the clips with `workflows/keyframe-bridge/stitch_segments.sh`."
* **ID:** "Ekstrak 3 keyframe dari `./ref.mp4` memakai `extract_keyframes.py --contact-sheet`. Setelah tokohnya diganti, sambungkan berurutan memakai mode start-end frame MiniMax H3 di A100/L4 lalu gabungkan dengan `stitch_segments.sh`."

### 6. Batch Audio/Video Transcription (T4)
* **EN:** "Run `./workflows/batch-whisper/run.sh --input-dir ./recordings --output-dir ./outputs/srt --model large-v3 --export-log ./logs/whisper.ipynb` on a T4 GPU and confirm the VM shuts down afterward."
* **ID:** "Jalankan `./workflows/batch-whisper/run.sh --input-dir ./recordings --output-dir ./outputs/srt --model large-v3 --export-log ./logs/whisper.ipynb` di T4 lalu pastikan sesi Colab ditutup setelah selesai."

### 7. GPU Sniping (Off-Peak)
* **EN:** "Start `./scripts/snipe-gpu.sh --off-peak-only -g L4,A100,G4 -i 30 -s mygpu` and alert me as soon as a GPU is allocated."
* **ID:** "Jalankan `./scripts/snipe-gpu.sh --off-peak-only -g L4,A100,G4 -i 30 -s mygpu` dan kabari saya begitu GPU berhasil didapat."

### 8. One-Click Notebook Pre-Flight Audit
* **EN:** "Audit `./candidate.ipynb` locally with `python3 ./scripts/audit-notebook.py ./candidate.ipynb --strict` before running it on Colab, and summarize what GPU, packages, and risks it contains."
* **ID:** "Audit dulu `./candidate.ipynb` secara lokal dengan `python3 ./scripts/audit-notebook.py ./candidate.ipynb --strict`, lalu rangkumkan GPU yang dipakai, paket yang diinstal, serta potensi risikonya sebelum dijalankan."

### 9. Custom LLM LoRA Fine-Tuning
* **EN:** "Validate `./corpus.jsonl` locally first with `python3 workflows/lora-finetune/prepare_dataset.py --input ./corpus.jsonl`. If row counts look good, run `./workflows/lora-finetune/run.sh --dataset ./corpus.jsonl --base-model Qwen/Qwen2.5-3B-Instruct --output-dir ./outputs/my_lora --export-log ./logs/lora.ipynb` with the 5-step smoke test enabled."
* **ID:** "Validasi `./corpus.jsonl` secara lokal dulu memakai `python3 workflows/lora-finetune/prepare_dataset.py --input ./corpus.jsonl`. Jika datanya valid, jalankan `./workflows/lora-finetune/run.sh --dataset ./corpus.jsonl --base-model Qwen/Qwen2.5-3B-Instruct --output-dir ./outputs/my_lora --export-log ./logs/lora.ipynb` dengan smoke test 5 langkah tetap aktif."

### 10. Private 96GB G4 vLLM API Endpoint
* **EN:** "Snipe a G4 runtime off-peak, arm a 2-hour safety fuse, launch vLLM loopback-only, and tunnel localhost:8000 via `./workflows/g4-llm-server/run.sh --model Qwen/Qwen2.5-Coder-32B-Instruct-AWQ --off-peak-only --fuse 2h --tunnel --export-log ./logs/g4-llm.ipynb`."
* **ID:** "Cari GPU G4 di jam sepi, pasang sekring 2 jam, jalankan vLLM khusus loopback, lalu buka tunnel ke localhost:8000 lewat `./workflows/g4-llm-server/run.sh --model Qwen/Qwen2.5-Coder-32B-Instruct-AWQ --off-peak-only --fuse 2h --tunnel --export-log ./logs/g4-llm.ipynb`."

### 11. Emergency Stop Across All Sessions
* **EN:** "Run `./scripts/stop-all.sh --clean-state` to terminate every active Colab VM across both the default config and `.colab-sessions/*.sessions.json`, and verify `colab sessions` is empty."
* **ID:** "Jalankan `./scripts/stop-all.sh --clean-state` untuk menghentikan seluruh VM Colab yang masih menyala baik di config bawaan maupun `.colab-sessions/*.sessions.json`, lalu pastikan `colab sessions` kosong."
