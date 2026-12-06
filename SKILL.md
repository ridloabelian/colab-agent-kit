---
name: colab-agent-kit
description: Safe, cost-controlled Google Colab GPU automation skill using google-colab-cli. Use when provisioning Colab GPUs (T4/L4/A100/G4), sniping scarce GPUs, upscaling videos, rendering Blender scenes, running ComfyUI/MiniMax H3, batch-transcribing with Whisper, or auditing third-party Colab notebooks.
---

# `colab-agent-kit` Agent Skill

Operate Google Colab GPUs directly from the terminal via `google-colab-cli` (`colab`) without browser clicking, while enforcing strict Compute Unit (CU) spending guardrails.

---

## 1. Seven Ironclad Spending & Safety Guardrails

Follow these rules on **every** Colab task without exception:

1. **Always inspect balance first:** Run `colab usage` and `colab sessions` (or `./scripts/check-env.sh`) before allocating a GPU.
2. **Isolate parallel tasks via `--config`:** Never let two concurrent tasks share the default `~/.config/colab-cli/sessions.json`. Always place `--config <path>` **before** the subcommand (`colab --config .colab-sessions/<job>.sessions.json new ...`), or use `./scripts/run-isolated.sh`.
3. **Never run `colab exec` with the default 30s timeout:** Silent steps (compiling, downloading weights, rendering) abort after 30s of no output—tricking agents into spawning duplicate VMs. Always pass `--timeout 900` (or `--timeout 0` for unlimited, or submit long ComfyUI jobs via `run_background.py`).
4. **Smoke-test before full runs:** Run `nvidia-smi` first, then run a 2-second video clip (`--test-seconds 2`) or 1-frame render (`--verify-only`) before spending Compute Units on the full job.
5. **Always clean up, verify, and re-check:** On completion or failure, export logs (`colab log -s <name> -o <file>.ipynb`), run `colab stop -s <name>` (or `colab stop --all`), verify with `colab sessions`, and re-check `colab usage` 10 minutes later (billing telemetry lags briefly).
6. **Arm an independent safety fuse for long jobs:** Run `./scripts/safety-fuse.sh --after 2h --detach --config ...` so an external `nohup` process stops all VMs even if your agent session loses quota or crashes.
7. **Never buy extra Compute Units:** Do not execute `colab pay` or purchase top-ups unless explicitly instructed by the human user.

---

## 2. Verified `google-colab-cli` Quick Reference

> Global flags (`--config`, `--auth`, `--public-api`) **must come before the subcommand**.

| Command | Purpose |
| --- | --- |
| `colab usage` | View Compute Unit balance, burn rate, and active runtimes |
| `colab sessions` | List active sessions on backend |
| `colab new -s <name> --gpu L4` | Allocate GPU (`T4`, `L4`, `A100`, `G4`, `H100`) |
| `colab exec -s <name> --timeout 900 -f script.py` | Execute local Python/notebook on VM |
| `colab ssh -s <name> -- bash -lc 'CMD'` | Run one-shot shell command or interactive SSH |
| `colab upload -s <name> local remote` | Upload file to Colab VM (`/content/...`) |
| `colab download -s <name> remote local` | Download artifact from Colab VM |
| `colab log -s <name> -o archive.ipynb` | Export executed session history before VM teardown |
| `colab stop -s <name>` / `colab stop --all` | Terminate VM immediately (idle VMs still bill CU) |

When piping multi-line shell commands into `colab exec`, start with `%%bash` so IPython treats the whole cell as a single bash script rather than line-by-line `!` commands.

---

## 3. GPU Selection & Fast-GPU Economics

* **L4 (24GB VRAM):** Default workhorse for Google AI Pro. Runs quantized video models (`MiniMax-H3`), Real-ESRGAN, and Blender Cycles efficiently.
* **T4 (16GB VRAM):** Almost instant allocation; best for light batch jobs (`faster-whisper`, vision captioning) or as a relay fallback (`--relay-t4`).
* **A100 (40GB VRAM):** Scarce during peak hours, higher hourly rate, but often **cheaper total CU** than L4/T4 on heavy jobs because it finishes 3–6× faster.
* **G4 (96GB VRAM):** Very scarce; used to host giant 300B+ open-weight LLMs (~10 CU/hr).
* **H100:** Usually unavailable on Pro tier (returns quota/eligibility error).

**Rule of thumb:** Never pick T4 over L4 for heavy rendering or diffusion just because its hourly CU rate is lower. On a 144-frame Blender benchmark, T4 took 60 min (1.24 CU) while L4 took 10 min (0.40 CU)—L4 was **3× cheaper in total CU**.

---

## 4. Workflow Routing Table

| User Goal | Use Script / Workflow | Recommended GPU |
| --- | --- | --- |
| Check CLI, auth, and CU balance | `./scripts/check-env.sh` | None |
| Snipe scarce GPU (`503`/`412` handling) | `./scripts/snipe-gpu.sh` | `L4,A100,G4` |
| Arm/check/cancel crash-proof auto-stop timer | `./scripts/safety-fuse.sh --after 2h --detach` | Local |
| Emergency stop across all isolated sessions | `./scripts/stop-all.sh --clean-state` | None |
| Run isolated ad-hoc script safely | `./scripts/run-isolated.sh --job ...` | Any |
| Upscale non-Flow video (1080p/4K/60fps) | `./workflows/upscale-realesrgan/run.sh` | `L4` |
| 3D OSM city + FPV Blender render | `./workflows/blender-fpv-render/` | `L4` (or `--relay-t4`) |
| Self-host ComfyUI + MiniMax H3 | `./workflows/comfyui-minimax/run.sh` | `L4` |
| Remake viral clip via 3 keyframes | `./workflows/keyframe-bridge/` | `A100` / `L4` |
| QLoRA LLM fine-tuning (3B–7B) | `./workflows/lora-finetune/run.sh` | `L4` / `A100` |
| Batch transcribe audio/video to SRT | `./workflows/batch-whisper/run.sh` | `T4` |
| Private 96GB vLLM API endpoint via SSH tunnel | `./workflows/g4-llm-server/run.sh` | `G4` |
| Inspect 3rd-party one-click `.ipynb` | `python3 ./scripts/audit-notebook.py file.ipynb --strict` | Local |

---

## 5. GPU Sniping & Dual-GPU Relay Playbook

1. Set `COLAB_CLI_ASSIGN_RETRIES=0` so HTTP `503` fails immediately instead of waiting ~3 minutes per retry.
2. You **cannot** open two VMs of the **same** GPU model simultaneously (returns `412`), but you **can** hold `1× T4 + 1× L4` at the same time.
3. Use `./scripts/snipe-gpu.sh --relay-t4 -g L4,A100` to start light work on a T4 while polling for L4/A100 in parallel.
4. Best off-peak hours (US overnight): **06:00–11:00** and **14:00–20:00 UTC+8 (WITA)** / **05:00–10:00** and **13:00–19:00 WIB**.
5. VMs reclaim after ~30–90 minutes of complete inactivity and cap at ~12 hours per session. Keep VMs warm across back-to-back clips to avoid re-downloading 42 GB weights, then `colab stop` immediately once finished.
