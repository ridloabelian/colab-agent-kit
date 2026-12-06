# Workflow 5: Custom LLM LoRA Fine-Tuning (`lora-finetune`)

> [Bahasa Indonesia](#panduan-bahasa-indonesia)

Validate and split an Alpaca or chat-format JSONL dataset locally (**0 CU**), smoke-test a few training steps, run 4-bit **QLoRA** fine-tuning on a Colab **L4 / A100** runtime, and download the resulting PEFT adapter weights automatically.

## Pipeline Steps

1. **Validate & split dataset locally first (0 CU):**
   ```bash
   python3 workflows/lora-finetune/prepare_dataset.py \
     --input ./my_corpus.jsonl \
     --output-dir ./outputs/lora_dataset \
     --eval-ratio 0.1
   ```
   Supports both Alpaca (`{"instruction": ..., "input": ..., "output": ...}`) and OpenAI chat (`{"messages": [{"role": "user", ...}, {"role": "assistant", ...}]}`) rows, drops malformed or overly short rows, removes duplicates, and estimates L4 Compute Unit consumption.
2. **Run end-to-end training on Colab L4:**
   ```bash
   ./workflows/lora-finetune/run.sh \
     --dataset ./my_corpus.jsonl \
     --base-model Qwen/Qwen2.5-3B-Instruct \
     --output-dir ./outputs/my_lora_adapter \
     --epochs 2 \
     --export-log ./logs/lora.ipynb
   ```

## Cost & Practical Guidance

* **Typical budget:** Fine-tuning a 3B–7B model with QLoRA on an **L4** for 3–4 hours consumes roughly **5–6 CU**.
* **Smoke test first:** Keep `--smoke-steps 5` enabled (default) to catch OOM or tokenizer mismatches in seconds before running full epochs.
* **Reality check:** LoRA is strongest for consistent output formatting, structured extraction, or domain terminology. For general creative writing, few-shot prompting frontier models (Gemini/Claude) often outperforms small fine-tuned models without requiring a clean, copyright-safe corpus.

---

## Panduan Bahasa Indonesia

Workflow ini memvalidasi dataset JSONL secara lokal (**0 CU**), menjalankan uji coba singkat beberapa langkah (*smoke test*), melatih model menggunakan **QLoRA 4-bit** di GPU Colab **L4 / A100**, lalu mengunduh file adapter PEFT secara otomatis.

### Langkah Pemakaian
1. **Validasi dataset secara lokal (0 CU):** `prepare_dataset.py` mendukung format Alpaca (`instruction`/`input`/`output`) maupun chat (`messages`), membuang baris rusak/duplikat, dan membagi `train.jsonl` + `eval.jsonl`.
2. **Jalankan training otomatis di Colab:**
   ```bash
   ./workflows/lora-finetune/run.sh \
     --dataset ./dataset_saya.jsonl \
     --base-model Qwen/Qwen2.5-3B-Instruct \
     --output-dir ./outputs/lora_adapter_saya \
     --epochs 2 \
     --export-log ./logs/lora.ipynb
   ```
* **Estimasi biaya:** Fine-tuning model 3B–7B selama 3–4 jam di GPU **L4** membutuhkan sekitar **5–6 CU**.
