#!/usr/bin/env python3
"""Remote Colab L4/A100 QLoRA fine-tuning script for Hugging Face causal LLMs."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any


def format_messages_fallback(messages: list[dict[str, str]]) -> str:
    parts = []
    for msg in messages:
        parts.append(f"<|{msg['role']}|>\n{msg['content']}")
    return "\n".join(parts) + "\n"


def render_sample(messages: list[dict[str, str]], tokenizer: Any) -> str:
    if hasattr(tokenizer, "apply_chat_template") and getattr(tokenizer, "chat_template", None):
        try:
            return str(tokenizer.apply_chat_template(messages, tokenize=False, add_generation_prompt=False))
        except Exception:
            pass
    return format_messages_fallback(messages)


def train(args: argparse.Namespace) -> int:
    import torch
    from datasets import Dataset
    from peft import LoraConfig, get_peft_model, prepare_model_for_kbit_training
    from transformers import (
        AutoModelForCausalLM,
        AutoTokenizer,
        BitsAndBytesConfig,
        DataCollatorForLanguageModeling,
        Trainer,
        TrainingArguments,
    )

    train_path = Path(args.train_jsonl)
    if not train_path.is_file():
        print(f"Error: train JSONL not found: {train_path}", file=sys.stderr)
        return 2

    def load_jsonl_rows(p: Path) -> list[dict[str, Any]]:
        rows = []
        for line in p.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line:
                rows.append(json.loads(line))
        return rows

    train_raw = load_jsonl_rows(train_path)
    if not train_raw:
        print("Error: train JSONL has 0 rows.", file=sys.stderr)
        return 2

    eval_raw: list[dict[str, Any]] = []
    if args.eval_jsonl:
        eval_path = Path(args.eval_jsonl)
        if eval_path.is_file() and eval_path.stat().st_size > 0:
            eval_raw = load_jsonl_rows(eval_path)

    print(f"[lora] Loading tokenizer & model: {args.base_model}", file=sys.stderr)
    tokenizer = AutoTokenizer.from_pretrained(args.base_model, trust_remote_code=False)
    if tokenizer.pad_token is None:
        tokenizer.pad_token = tokenizer.eos_token

    use_cuda = torch.cuda.is_available()
    use_4bit = use_cuda and not args.no_4bit
    use_bf16 = use_cuda and torch.cuda.is_bf16_supported()

    model_kwargs: dict[str, Any] = {"device_map": "auto" if use_cuda else None}
    if use_4bit:
        model_kwargs["quantization_config"] = BitsAndBytesConfig(
            load_in_4bit=True,
            bnb_4bit_quant_type="nf4",
            bnb_4bit_compute_dtype=torch.bfloat16 if use_bf16 else torch.float16,
            bnb_4bit_use_double_quant=True,
        )
    elif use_cuda:
        model_kwargs["torch_dtype"] = torch.bfloat16 if use_bf16 else torch.float16

    model = AutoModelForCausalLM.from_pretrained(args.base_model, **model_kwargs)
    if use_4bit:
        model = prepare_model_for_kbit_training(model)

    lora_cfg = LoraConfig(
        r=args.lora_r,
        lora_alpha=args.lora_alpha,
        lora_dropout=0.05,
        bias="none",
        task_type="CAUSAL_LM",
        target_modules=["q_proj", "k_proj", "v_proj", "o_proj", "gate_proj", "up_proj", "down_proj"],
    )
    model = get_peft_model(model, lora_cfg)
    model.print_trainable_parameters()

    def tokenize_rows(rows: list[dict[str, Any]]) -> Dataset:
        texts = [render_sample(r["messages"], tokenizer) for r in rows]
        ds = Dataset.from_dict({"text": texts})

        def _tok(batch: dict[str, list[str]]) -> dict[str, Any]:
            return tokenizer(
                batch["text"],
                truncation=True,
                max_length=args.max_seq_len,
                padding=False,
            )

        return ds.map(_tok, batched=True, remove_columns=["text"])

    train_ds = tokenize_rows(train_raw)
    eval_ds = tokenize_rows(eval_raw) if eval_raw else None

    is_smoke = args.smoke_steps > 0
    out_dir = Path(args.output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    train_args = TrainingArguments(
        output_dir=str(out_dir),
        num_train_epochs=args.epochs,
        max_steps=args.smoke_steps if is_smoke else -1,
        per_device_train_batch_size=args.batch_size,
        per_device_eval_batch_size=args.batch_size,
        gradient_accumulation_steps=args.grad_accum,
        learning_rate=args.lr,
        bf16=use_bf16,
        fp16=use_cuda and not use_bf16,
        logging_steps=1 if is_smoke else 10,
        save_strategy="no" if is_smoke else "epoch",
        eval_strategy="epoch" if (eval_ds is not None and not is_smoke) else "no",
        warmup_ratio=0.05,
        lr_scheduler_type="cosine",
        report_to="none",
    )

    trainer = Trainer(
        model=model,
        args=train_args,
        train_dataset=train_ds,
        eval_dataset=eval_ds,
        data_collator=DataCollatorForLanguageModeling(tokenizer=tokenizer, mlm=False),
    )

    print(
        f"[lora] Starting {'smoke test' if is_smoke else 'training'}: "
        f"train={len(train_ds)}, eval={len(eval_ds) if eval_ds else 0}, "
        f"lora_r={args.lora_r}, max_seq_len={args.max_seq_len}",
        file=sys.stderr,
    )
    trainer.train()

    if is_smoke:
        print(f"[lora] Smoke test ({args.smoke_steps} steps) passed.", file=sys.stderr)
    else:
        model.save_pretrained(str(out_dir))
        tokenizer.save_pretrained(str(out_dir))
        print(f"[lora] Saved LoRA adapter + tokenizer -> {out_dir}", file=sys.stderr)
    return 0


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="QLoRA fine-tuning runner for Colab L4/A100 GPUs.")
    parser.add_argument("--train-jsonl", required=True, help="Prepared train.jsonl path.")
    parser.add_argument("--eval-jsonl", default="", help="Optional prepared eval.jsonl path.")
    parser.add_argument("--base-model", default="Qwen/Qwen2.5-3B-Instruct", help="Hugging Face base model ID.")
    parser.add_argument("--output-dir", default="/content/lora_out", help="Adapter output directory.")
    parser.add_argument("--epochs", type=int, default=2, help="Training epochs (default: 2).")
    parser.add_argument("--lr", type=float, default=2e-4, help="Learning rate (default: 2e-4).")
    parser.add_argument("--lora-r", type=int, default=16, help="LoRA rank (default: 16).")
    parser.add_argument("--lora-alpha", type=int, default=32, help="LoRA alpha (default: 32).")
    parser.add_argument("--max-seq-len", type=int, default=1024, help="Max token length (default: 1024).")
    parser.add_argument("--batch-size", type=int, default=2, help="Per-device batch size (default: 2).")
    parser.add_argument("--grad-accum", type=int, default=8, help="Gradient accumulation steps (default: 8).")
    parser.add_argument("--smoke-steps", type=int, default=0, help="Run only N steps as smoke test without saving full weights.")
    parser.add_argument("--no-4bit", action="store_true", help="Disable 4-bit bitsandbytes quantization.")
    return parser.parse_args(argv)


if __name__ == "__main__":
    raise SystemExit(train(parse_args()))
