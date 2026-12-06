# colab-agent-kit

> **[Baca Dokumentasi Lengkap dalam Bahasa Indonesia (`README.id.md`)](./README.id.md)**

An agent-ready CLI toolkit, guardrail skill, and workflow collection for automating **Google Colab GPUs** via the official [`google-colab-cli`](https://github.com/googlecolab/google-colab-cli)—built for **Antigravity**, **Claude Code**, **Codex**, and terminal power users.

Turn the **200 monthly Colab Compute Units (CU)** bundled with **Google AI Pro** (or Ultra allocations) into an automated GPU pipeline for video super-resolution, headless 3D Blender rendering, self-hosted ComfyUI + MiniMax H3 video generation, viral video keyframe bridging, batch Whisper transcription, and more—without slow, error-prone browser clicking.

---

## Why This Repo Exists

* **Browser automation wastes time and makes misclicks:** Clicking around the Colab UI via screenshots takes ~15 minutes per task. `google-colab-cli` reduces provisioning, upload, execution, download, and teardown to fast deterministic terminal commands.
* **Built-in anti-burn guardrails:** Colab VMs charge Compute Units continuously while running—even when idle. This kit adds isolated per-job state files (`--config`), `--timeout 900` protection against premature disconnects, 2-second/1-frame smoke tests, and a local `nohup` **safety fuse** that terminates all VMs even if your AI Agent crashes or hits quota limits.
* **Fail-fast GPU sniping (`503`/`412`):** `COLAB_CLI_ASSIGN_RETRIES=0` prevents 3-minute retry stalls, handles duplicate GPU rejections (`412`), supports **dual-GPU relay** (`T4` fallback + `L4/A100` snipe), and supports off-peak scheduling.

---

## Quick Start

### 1. Install `google-colab-cli` and Check Your Balance
```bash
uv tool install google-colab-cli
# or: pip install google-colab-cli

git clone https://github.com/ridloabelian/colab-agent-kit.git
cd colab-agent-kit

./scripts/check-env.sh
```
On first run, `colab usage` opens your browser for OAuth2 consent—select the Google account carrying your **Google AI Pro/Ultra** subscription.

### 2. Arm the Local Safety Fuse (Recommended Before Long Runs)
```bash
# Guarantee all Colab runtimes stop after 2 hours even if your AI Agent disconnects
./scripts/safety-fuse.sh --after 2h --detach
```

### 3. Snipe a GPU or Run an Isolated Job
```bash
# Acquire L4 (fallback A100/G4) with fail-fast 30s polling
./scripts/snipe-gpu.sh --session mywork --gpus L4,A100,G4 --interval 30

# Or run a local Python script end-to-end with automatic teardown & notebook export
./scripts/run-isolated.sh --job demo --gpu L4 --export-log ./logs/demo.ipynb --script ./my_job.py
```

---

## All 8 Workflows Included

| # | Workflow | Implementation / Guide | Ideal GPU |
| --- | --- | --- | --- |
| 1 | **Video Super-Resolution & Restoration** | [`workflows/upscale-realesrgan/`](./workflows/upscale-realesrgan/README.md) (`upscale_video.py`, `run.sh`) | `L4` |
| 2 | **Blender 3D OSM City FPV + AI Restyling** | [`workflows/blender-fpv-render/`](./workflows/blender-fpv-render/README.md) (`build_city_scene.py`, `render_headless.py`, `run.sh`) | `L4` (or `--relay-t4`) |
| 3 | **Self-Hosted ComfyUI + MiniMax H3** | [`workflows/comfyui-minimax/`](./workflows/comfyui-minimax/README.md) (`bootstrap_remote.sh`, `models.aria2.txt`, `run_background.py`, `run.sh`) | `L4` |
| 4 | **Viral Video Remake via 3-Keyframe Bridging** | [`workflows/keyframe-bridge/`](./workflows/keyframe-bridge/README.md) (`extract_keyframes.py`, `stitch_segments.sh`) | `A100` / `L4` |
| 5 | **Custom Model Training (RVC Voice / LLM LoRA)** | [`workflows/lora-finetune/`](./workflows/lora-finetune/README.md) (`prepare_dataset.py`, `train_lora.py`, `run.sh`) + [Playbook](./docs/gpu-guide.md#workflow-5-training-custom-voice-rvc-or-lora-fine-tuning) | `L4` |
| 6 | **Batch Whisper Transcription & Asset Tagging** | [`workflows/batch-whisper/`](./workflows/batch-whisper/README.md) (`transcribe_batch.py`, `run.sh`) | `T4` |
| 7 | **Private 96GB LLM API Endpoint on G4** | [`workflows/g4-llm-server/`](./workflows/g4-llm-server/README.md) (`serve_remote.sh`, `run.sh`) + [Playbook](./docs/gpu-guide.md#workflow-7-private-96gb-llm-api-on-g4) | `G4` |
| 8 | **Safe One-Click Notebooks (`Wan2GP` / `camenduru`)** | [`scripts/audit-notebook.py`](./scripts/audit-notebook.py) + [Playbook](./docs/gpu-guide.md#workflow-8-auditing--using-one-click-community-notebooks-safely) | Local audit → Any |

---

## Core Scripts Overview

* [`scripts/check-env.sh`](./scripts/check-env.sh) — Checks `colab`, optional tools (`uv`, `ffmpeg`, `aria2c`), off-peak status, balance (`colab usage`), and open sessions.
* [`scripts/snipe-gpu.sh`](./scripts/snipe-gpu.sh) — Fail-fast GPU polling (`COLAB_CLI_ASSIGN_RETRIES=0`), auto-skips `412` duplicates and quota-restricted GPUs (e.g., H100 on Pro), fails fast on `401` auth errors, supports `--relay-t4` (with `--stop-relay-on-acquire`), `--notify-cmd`, and `--off-peak-only`.
* [`scripts/safety-fuse.sh`](./scripts/safety-fuse.sh) — Independent `nohup` timer (`--after` including compound durations like `1h30m` or `--at HH:MM`, plus `--status`/`--cancel` via `--pid-file`) that calls `colab stop --all` across default config, explicit `--config` flags, and `.colab-sessions/*.sessions.json` discovered at trigger time.
* [`scripts/stop-all.sh`](./scripts/stop-all.sh) — Immediate emergency kill-switch stopping all Colab runtimes across the default config and all isolated `.colab-sessions/*.sessions.json` files (supports `--clean-state` and `--dry-run`).
* [`scripts/run-isolated.sh`](./scripts/run-isolated.sh) — Isolates parallel jobs via `.colab-sessions/<job>.sessions.json`, checks `nvidia-smi`, defaults `--timeout 900`, supports `--upload`/`--download`/`--relay-t4`/`--off-peak-only`, exports `.ipynb` logs, and traps cleanup.
* [`scripts/audit-notebook.py`](./scripts/audit-notebook.py) — Pre-flight `.ipynb` security and GPU-cost scanner (detects `userdata.get`, webhook exfiltration, `curl | bash`, `rm -rf`, metadata GPU requests, and `git+https` installs; `--strict` exits `2` on high-risk patterns).

---

## Install as an AI Agent Skill

Drop [`SKILL.md`](./SKILL.md) into your AI coding agent's skills directory and copy the guardrails from [`docs/agent-rules.md`](./docs/agent-rules.md):

```bash
# Antigravity global skill installation
mkdir -p ~/.gemini/config/skills/colab-agent-kit
cp SKILL.md ~/.gemini/config/skills/colab-agent-kit/SKILL.md
```

---

## Documentation Index

* **English GPU & Playbook Guide:** [`docs/gpu-guide.md`](./docs/gpu-guide.md)
* **Panduan GPU & Playbook (Bahasa Indonesia):** [`docs/gpu-guide.id.md`](./docs/gpu-guide.id.md)
* **Agent Rules & Prompt Templates (EN & ID):** [`docs/agent-rules.md`](./docs/agent-rules.md)
* **Indonesian Overview (`README.id.md`):** [`README.id.md`](./README.id.md)

---

## Verification & Local Tests

Run the self-contained verification suite (tests shell syntax, Python compilation, mocked `snipe-gpu.sh` `412`/`503`/quota flows, mocked `safety-fuse.sh`, mocked `run-isolated.sh`, `audit-notebook.py`, `models.aria2.txt`, and docs integrity):

```bash
python3 -m unittest discover -s tests -v
```

---

## Compliance, Ethics & Credits

* **Terms & Licensing:** Running open-source models on Colab GPUs removes SaaS pre-filters, **not** Google Colab Terms of Service or model licenses. Colab strictly prohibits non-consensual deepfakes; **MiniMax H3** requires prominent "AI-generated" labeling when publishing outputs. Always respect copyright and likeness rights.
* **Inspiration & Attribution:** All code, scripts, and documentation in this repository are original implementations inspired by [@leaf_sanren's X Article](https://x.com/leaf_sanren/status/2126661354790785099) and techniques shared by community creators (`@29meat_ai`, `@noel_ai_lab`, `@miroburn`, `@superalesha`).
* **Upstream Projects:** [`google-colab-cli`](https://github.com/googlecolab/google-colab-cli), [`Real-ESRGAN`](https://github.com/xinntao/Real-ESRGAN), [`GFPGAN`](https://github.com/TencentARC/GFPGAN), [`ComfyUI`](https://github.com/comfyanonymous/ComfyUI), [`Comfy-Org/MiniMax-H3`](https://huggingface.co/Comfy-Org/MiniMax-H3), [`faster-whisper`](https://github.com/SYSTRAN/faster-whisper), [`Wan2GP`](https://github.com/deepbeepmeep/Wan2GP), [`camenduru`](https://github.com/camenduru), and [`awesome-colab-notebooks`](https://github.com/amrzv/awesome-colab-notebooks).

Licensed under the [MIT License](./LICENSE).
