#!/usr/bin/env python3
"""Validate, normalize, deduplicate, and split JSONL datasets for LoRA fine-tuning (0 CU)."""

from __future__ import annotations

import argparse
import json
import random
import sys
from pathlib import Path
from typing import Any

SYSTEM_DEFAULT = "You are a helpful assistant."


def normalize_record(raw: dict[str, Any]) -> list[dict[str, str]] | None:
    if "messages" in raw and isinstance(raw["messages"], list):
        cleaned: list[dict[str, str]] = []
        has_user = False
        has_assistant = False
        for item in raw["messages"]:
            if not isinstance(item, dict):
                return None
            role = str(item.get("role", "")).strip().lower()
            content = str(item.get("content", "")).strip()
            if role not in {"system", "user", "assistant"} or not content:
                return None
            if role == "user":
                has_user = True
            elif role == "assistant":
                has_assistant = True
            cleaned.append({"role": role, "content": content})
        if has_user and has_assistant:
            return cleaned
        return None

    instruction = str(raw.get("instruction", "")).strip()
    output = str(raw.get("output", "")).strip()
    extra_input = str(raw.get("input", "")).strip()
    if instruction and output:
        user_msg = f"{instruction}\n\n{extra_input}" if extra_input else instruction
        msgs: list[dict[str, str]] = []
        system_msg = str(raw.get("system", "")).strip()
        if system_msg:
            msgs.append({"role": "system", "content": system_msg})
        msgs.append({"role": "user", "content": user_msg})
        msgs.append({"role": "assistant", "content": output})
        return msgs

    return None


def prepare_dataset(
    input_path: Path,
    output_dir: Path,
    eval_ratio: float = 0.1,
    min_chars: int = 20,
    max_samples: int = 0,
    seed: int = 42,
) -> dict[str, Any]:
    if not input_path.is_file():
        raise FileNotFoundError(f"Input dataset not found: {input_path}")
    if not (0.0 <= eval_ratio < 1.0):
        raise ValueError(f"--eval-ratio must be in [0.0, 1.0), got {eval_ratio}")
    if min_chars < 1:
        raise ValueError(f"--min-chars must be >= 1, got {min_chars}")
    if max_samples < 0:
        raise ValueError(f"--max-samples must be >= 0, got {max_samples}")

    total_lines = 0
    invalid_json = 0
    malformed = 0
    too_short = 0
    duplicates = 0
    seen_keys: set[str] = set()
    records: list[dict[str, Any]] = []

    with input_path.open("r", encoding="utf-8") as fh:
        for line in fh:
            stripped = line.strip()
            if not stripped:
                continue
            total_lines += 1
            try:
                raw = json.loads(stripped)
            except json.JSONDecodeError:
                invalid_json += 1
                continue
            if not isinstance(raw, dict):
                malformed += 1
                continue

            messages = normalize_record(raw)
            if not messages:
                malformed += 1
                continue

            total_chars = sum(len(m["content"]) for m in messages)
            if total_chars < min_chars:
                too_short += 1
                continue

            dedup_key = "\n".join(f"{m['role']}:{' '.join(m['content'].split())}" for m in messages)
            if dedup_key in seen_keys:
                duplicates += 1
                continue
            seen_keys.add(dedup_key)
            records.append({"messages": messages})

    if not records:
        raise ValueError(
            f"No valid training samples remained (lines={total_lines}, invalid_json={invalid_json}, "
            f"malformed={malformed}, too_short={too_short}, duplicates={duplicates})."
        )

    rng = random.Random(seed)
    rng.shuffle(records)
    if max_samples > 0:
        records = records[:max_samples]

    if eval_ratio > 0.0 and len(records) >= 2:
        eval_count = min(len(records) - 1, max(1, int(round(len(records) * eval_ratio))))
    else:
        eval_count = 0

    eval_rows = records[:eval_count]
    train_rows = records[eval_count:]

    output_dir.mkdir(parents=True, exist_ok=True)
    train_path = output_dir / "train.jsonl"
    eval_path = output_dir / "eval.jsonl"

    train_path.write_text(
        "\n".join(json.dumps(r, ensure_ascii=False) for r in train_rows) + "\n",
        encoding="utf-8",
    )
    eval_content = "\n".join(json.dumps(r, ensure_ascii=False) for r in eval_rows) + ("\n" if eval_rows else "")
    eval_path.write_text(eval_content, encoding="utf-8")

    avg_chars = round(sum(sum(len(m["content"]) for m in r["messages"]) for r in records) / len(records), 1)
    est_hours_l4 = round(max(0.1, (len(train_rows) * 2.0) / 3600.0 + 0.15), 2)
    est_cu_l4 = round(est_hours_l4 * 2.0, 2)

    return {
        "input": str(input_path),
        "train_path": str(train_path),
        "eval_path": str(eval_path),
        "total_lines": total_lines,
        "invalid_json": invalid_json,
        "malformed": malformed,
        "too_short": too_short,
        "duplicates": duplicates,
        "kept_samples": len(records),
        "train_samples": len(train_rows),
        "eval_samples": len(eval_rows),
        "avg_chars_per_sample": avg_chars,
        "estimated_l4_cu_approx": est_cu_l4,
        "note": "Typical 3B-7B QLoRA runs on L4 take ~3-4 hours (~5-6 CU) for multi-thousand-row corpora.",
    }


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Prepare and validate JSONL datasets for LoRA fine-tuning (0 CU).")
    parser.add_argument("--input", required=True, help="Input Alpaca or chat-messages JSONL file.")
    parser.add_argument("--output-dir", default="./outputs/lora_dataset", help="Output directory for train.jsonl and eval.jsonl.")
    parser.add_argument("--eval-ratio", type=float, default=0.1, help="Validation split ratio in [0.0, 1.0) (default: 0.1).")
    parser.add_argument("--min-chars", type=int, default=20, help="Minimum total characters per sample (default: 20).")
    parser.add_argument("--max-samples", type=int, default=0, help="Optional cap on kept samples (0 = all).")
    parser.add_argument("--seed", type=int, default=42, help="Shuffle seed (default: 42).")
    parser.add_argument("--stats-json", default="", help="Optional path to write summary statistics JSON.")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    try:
        stats = prepare_dataset(
            input_path=Path(args.input),
            output_dir=Path(args.output_dir),
            eval_ratio=args.eval_ratio,
            min_chars=args.min_chars,
            max_samples=args.max_samples,
            seed=args.seed,
        )
    except (FileNotFoundError, ValueError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 2

    if args.stats_json:
        sp = Path(args.stats_json)
        sp.parent.mkdir(parents=True, exist_ok=True)
        sp.write_text(json.dumps(stats, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    print(json.dumps(stats, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
