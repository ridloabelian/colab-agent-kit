#!/usr/bin/env python3
"""Extract evenly spaced or timestamp-pinned keyframes from a video and optionally build a contact sheet."""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
from pathlib import Path


def probe_duration_sec(video_path: Path) -> float:
    cmd = [
        "ffprobe",
        "-v",
        "error",
        "-show_entries",
        "format=duration",
        "-of",
        "json",
        str(video_path),
    ]
    data = json.loads(subprocess.check_output(cmd, text=True))
    return float(data["format"]["duration"])


def compute_timestamps(duration: float, count: int) -> list[float]:
    if count == 1:
        return [round(duration * 0.5, 3)]
    # Avoid black first/last frame by sampling within [8%, 92%] of total duration
    start = duration * 0.08
    end = duration * 0.92
    step = (end - start) / (count - 1)
    return [round(start + i * step, 3) for i in range(count)]


def extract_frames(args: argparse.Namespace) -> int:
    if shutil.which("ffmpeg") is None or shutil.which("ffprobe") is None:
        print("Error: ffmpeg and ffprobe must be installed.", file=sys.stderr)
        return 1

    input_path = Path(args.input)
    if not input_path.is_file():
        print(f"Error: input video not found: {input_path}", file=sys.stderr)
        return 2

    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    if args.timestamps:
        timestamps = [float(t.strip()) for t in args.timestamps.split(",") if t.strip()]
    else:
        duration = probe_duration_sec(input_path)
        timestamps = compute_timestamps(duration, args.count)

    extracted: list[Path] = []
    for idx, ts in enumerate(timestamps, start=1):
        out_img = out_dir / f"keyframe_{idx:02d}.png"
        subprocess.check_call(
            [
                "ffmpeg",
                "-y",
                "-v",
                "error",
                "-ss",
                f"{ts:.3f}",
                "-i",
                str(input_path),
                "-frames:v",
                "1",
                "-q:v",
                "2",
                str(out_img),
            ]
        )
        extracted.append(out_img)
        print(f"[keyframes] Saved t={ts:.3f}s -> {out_img}")

    if args.contact_sheet and len(extracted) > 1:
        sheet_path = out_dir / "contact_sheet.png"
        subprocess.check_call(
            [
                "ffmpeg",
                "-y",
                "-v",
                "error",
                "-pattern_type",
                "glob",
                "-i",
                str(out_dir / "keyframe_*.png"),
                "-filter_complex",
                f"scale=640:-1,tile={len(extracted)}x1",
                str(sheet_path),
            ]
        )
        print(f"[keyframes] Built contact sheet -> {sheet_path}")

    return 0


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Extract keyframes from a reference video for keyframe bridging.")
    parser.add_argument("--input", required=True, help="Input video path.")
    parser.add_argument("--out-dir", default="./outputs/keyframes", help="Directory to save keyframe PNGs.")
    parser.add_argument("--count", type=int, default=3, help="Number of evenly spaced keyframes (default: 3).")
    parser.add_argument("--timestamps", default="", help="Optional comma-separated seconds (e.g. 0.5,3.2,6.0).")
    parser.add_argument("--contact-sheet", action="store_true", help="Also write a horizontal contact_sheet.png.")
    return parser.parse_args(argv)


if __name__ == "__main__":
    raise SystemExit(extract_frames(parse_args()))
