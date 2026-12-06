#!/usr/bin/env python3
"""Batch audio/video transcription on Colab T4 using faster-whisper, outputting SRT + JSON."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

MEDIA_EXTS = {".mp4", ".mov", ".mkv", ".webm", ".mp3", ".wav", ".m4a", ".flac", ".ogg", ".aac"}


def fmt_srt_ts(seconds: float) -> str:
    ms_total = max(0, int(round(seconds * 1000)))
    hours, rem = divmod(ms_total, 3_600_000)
    minutes, rem = divmod(rem, 60_000)
    secs, ms = divmod(rem, 1000)
    return f"{hours:02d}:{minutes:02d}:{secs:02d},{ms:03d}"


def run_batch(args: argparse.Namespace) -> int:
    try:
        from faster_whisper import WhisperModel
    except ImportError:
        print("Error: faster-whisper is not installed. Run: pip install faster-whisper", file=sys.stderr)
        return 1

    in_dir = Path(args.input_dir)
    out_dir = Path(args.output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    files = sorted(p for p in in_dir.rglob("*") if p.is_file() and p.suffix.lower() in MEDIA_EXTS)
    if not files:
        print(f"[whisper] No media files found in {in_dir}")
        return 0

    print(f"[whisper] Loading model={args.model} device={args.device} compute_type={args.compute_type}...")
    model = WhisperModel(args.model, device=args.device, compute_type=args.compute_type)

    done_count = 0
    skipped = 0
    for media_path in files:
        rel = media_path.relative_to(in_dir)
        stem_out = out_dir / rel.with_suffix("")
        stem_out.parent.mkdir(parents=True, exist_ok=True)
        srt_path = stem_out.with_suffix(".srt")
        json_path = stem_out.with_suffix(".json")

        if srt_path.is_file() and not args.overwrite:
            skipped += 1
            continue

        if args.limit > 0 and done_count >= args.limit:
            break

        print(f"[whisper] Transcribing {rel}...")
        kwargs = {"beam_size": args.beam_size, "vad_filter": True}
        if args.language:
            kwargs["language"] = args.language

        segments_iter, info = model.transcribe(str(media_path), **kwargs)
        srt_lines: list[str] = []
        json_segments: list[dict[str, object]] = []

        for idx, seg in enumerate(segments_iter, start=1):
            text = seg.text.strip()
            srt_lines.append(f"{idx}\n{fmt_srt_ts(seg.start)} --> {fmt_srt_ts(seg.end)}\n{text}\n")
            json_segments.append(
                {"id": idx, "start": round(seg.start, 3), "end": round(seg.end, 3), "text": text}
            )

        srt_path.write_text("\n".join(srt_lines), encoding="utf-8")
        json_path.write_text(
            json.dumps(
                {
                    "source": str(rel),
                    "language": info.language,
                    "language_probability": round(info.language_probability, 4),
                    "duration_sec": round(info.duration, 3),
                    "segments": json_segments,
                },
                indent=2,
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        done_count += 1

    print(f"[whisper] Complete: transcribed={done_count}, skipped={skipped}, total={len(files)}")
    return 0


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Batch transcribe media files into timestamped SRT + JSON.")
    parser.add_argument("--input-dir", required=True, help="Directory containing audio/video files.")
    parser.add_argument("--output-dir", required=True, help="Directory to write .srt and .json files.")
    parser.add_argument("--model", default="large-v3", help="Whisper model size/name (default: large-v3).")
    parser.add_argument("--language", default="", help="Optional ISO language code (e.g. en, id, zh); blank = auto-detect.")
    parser.add_argument("--device", default="cuda", help="Inference device (default: cuda).")
    parser.add_argument("--compute-type", default="float16", help="CTranslate2 compute type (default: float16).")
    parser.add_argument("--beam-size", type=int, default=5, help="Beam size (default: 5).")
    parser.add_argument("--limit", type=int, default=0, help="Transcribe at most N pending files (0 = all).")
    parser.add_argument("--overwrite", action="store_true", help="Re-transcribe even if .srt already exists.")
    return parser.parse_args(argv)


if __name__ == "__main__":
    raise SystemExit(run_batch(parse_args()))
