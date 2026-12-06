# Google Colab GPU Economics, Quotas & Playbooks (Workflows 5–8)

> [Versi Bahasa Indonesia](./gpu-guide.id.md)

## 1. Google AI Subscription Colab Entitlements

* **Google AI Pro** includes **200 Colab Compute Units (CU) per month** automatically (roughly equivalent to ~\$20 in pay-as-you-go bundles at \$9.99 per 100 CU, or ~86 hours of L4 time).
* **Accumulation & Expiry:** Unused units do not disappear at month-end; each monthly grant remains valid for approximately **90 days** (allowing Pro accounts to accumulate up to ~600 CU before the oldest batch expires).
* **Important Exclusions:**
  * Not granted during free trial periods.
  * Family Group members do **not** inherit the perk (primary subscriber only).
  * Certain regional tiers (such as South Korea Ultra plans) may exclude Colab CU—verify your tier on [Google One](https://one.google.com/) or run `colab usage`.

## 2. GPU Comparison & Why Faster GPUs Save Money

| GPU | VRAM | Availability | Best Use Cases |
| --- | --- | --- | --- |
| **T4** | 16 GB | Almost instant | `faster-whisper` batch audio, image auto-tagging, fallback relay |
| **L4** | 24 GB | Moderate (best off-peak) | Default Pro workhorse: `MiniMax-H3` int8, Real-ESRGAN, Blender Cycles |
| **A100** | 40 GB | Scarce at peak hours | Heavy video gen & keyframe bridging (often cheaper total CU due to speed) |
| **G4** | 96 GB | Very scarce | Hosting 300B+ open-weight LLMs (~10 CU/hr) |
| **H100** | 80 GB | Restricted by tier | Pro accounts typically get immediate quota/eligibility refusal |

**Counter-intuitive rule:** A GPU that costs 2×–3× more per hour can be **cheaper overall**:
* **Blender 144-frame shot:** T4 took ~60 min (`1.24 CU`) vs L4 ~10 min (`0.40 CU`) → **L4 cost 3× less**.
* **MiniMax H3 video clip:** L4 took ~74 min (`2.88 CU` on Wan2.2-Animate) vs A100 ~190s/segment (`1.52 CU` total) → **A100 cost nearly 2× less**.

## 3. Decoding Rejection Errors & Off-Peak Windows

* **HTTP `503`:** Backend inventory for that GPU model is temporarily exhausted. Use `COLAB_CLI_ASSIGN_RETRIES=0` (`scripts/snipe-gpu.sh`) to poll every 30s.
* **HTTP `412`:** You already have an active VM of the **same** GPU type. You cannot open two L4s simultaneously, but you *can* run `1× L4 + 1× T4` concurrently.
* **Quota / Eligibility Error:** Your subscription tier is not permitted to allocate that GPU (e.g., H100 on Pro). Stop retrying that GPU.
* **Recommended Off-Peak Windows (US Overnight):**
  * **UTC+8 (WITA / SGT / CST):** `06:00–11:00` and `14:00–20:00`
  * **UTC+7 (WIB):** `05:00–10:00` and `13:00–19:00`
  * **UTC:** `22:00–03:00` and `06:00–12:00`

---

## 4. Playbooks for Workflows 5–8

### Workflow 5: Training Custom Voice (RVC) or LoRA Fine-Tuning
* **Automated QLoRA Workflow (`workflows/lora-finetune/`):** Validate Alpaca/chat JSONL datasets locally (`prepare_dataset.py` at **0 CU**), run a 5-step smoke test, and train adapters on Colab L4 via `./workflows/lora-finetune/run.sh`. See [`workflows/lora-finetune/README.md`](../workflows/lora-finetune/README.md).
* **Voice Conversion (RVC):** Rent an L4 (or T4 for smaller datasets) instead of paying external GPU hourly rentals to train speaker voice weights, then convert vocals locally or on Colab.
* **Small LLM LoRA Fine-Tuning:** Fine-tuning a few-billion-parameter open model with LoRA takes roughly **3–4 hours on an L4 (~5–6 CU)**.
* **Reality Check:** For creative writing or domain style imitation, you need clean, high-volume, copyright-safe datasets—and few-shot prompting frontier models (Gemini/Claude) often outperforms small fine-tuned models.

### Workflow 6: Batch Audio Transcription & Vision Asset Tagging
* **Audio/Video → SRT (`workflows/batch-whisper/`):** `faster-whisper` runs at ~10× real-time on a T4 (**~11–12 CU per 100 hours** of recordings).
* **Screenshot / B-Roll Auto-Tagging:** Point a T4 at folders of untagged screenshots or B-roll using an open-weight vision-language model (`Qwen2.5-VL` or `Florence-2`) to generate searchable `.txt`/`.json` captions (~2–3 CU for tens of thousands of images).

### Workflow 7: Private 96GB LLM API on G4
When you successfully snipe a **G4 (96GB VRAM)** runtime (~10 CU/hr, ~20 hours per 200-CU Pro allowance), use the automated workflow in [`workflows/g4-llm-server/README.md`](../workflows/g4-llm-server/README.md):
```bash
./workflows/g4-llm-server/run.sh --model Qwen/Qwen2.5-Coder-32B-Instruct-AWQ --fuse 2h --tunnel
```
Or manually:
1. Serve a quantized 300B+ MoE model via `vLLM` or `SGLang` on `127.0.0.1:8000` inside the Colab VM (`workflows/g4-llm-server/serve_remote.sh`).
2. Tunnel the port back to your laptop via `colab ssh`:
   ```bash
   colab ssh -s g4-llm -- -N -L 8000:127.0.0.1:8000
   ```
3. Point your local coding agent (`OpenAI-compatible base URL: http://localhost:8000/v1`) at it until finished, then immediately run `colab stop -s g4-llm`.

### Workflow 8: Auditing & Using One-Click Community Notebooks Safely
Popular zero-code ecosystems (**Wan2GP**, **camenduru**, **awesome-colab-notebooks**) provide ready-made `.ipynb` launchers, but blindly clicking "Run all" risks burning expensive GPUs or running unsafe shell scripts.

Always audit a downloaded `.ipynb` locally first (**0 CU**):
```bash
python3 scripts/audit-notebook.py ./downloaded_notebook.ipynb --strict
```
Check the report for requested GPU class, `curl | bash` pipes, `rm -rf`, external tunnels, and Google Drive mounts before running it via `colab exec`.
