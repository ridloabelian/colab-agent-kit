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
    if count < 1:
        raise ValueError(f"count must be >= 1 (got {count})")
    if count == 1:
        return [round(duration * 0.5, 3)]
    # Avoid black first/last frame by sampling within [8%, 92%] of total duration
    start = duration * 0.08
    end = duration * 0.92
    step = (end - start) / (count - 1)
    return [round(start + i * step, 3) for i in range(count)]


def parse_timestamps_csv(raw: str) -> list[float]:
    values = [float(t.strip()) for t in raw.split(",") if t.strip()]
    if not values:
        raise ValueError("--timestamps cannot be empty")
    for ts in values:
        if ts < 0.0:
            raise ValueError(f"Timestamps must be >= 0 (got {ts})")
    return values


def extract_frames(args: argparse.Namespace) -> int:
    if args.count < 1:
        print(f"Error: --count must be >= 1 (got {args.count}).", file=sys.stderr)
        return 2

    timestamps: list[float] = []
    if args.timestamps:
        try:
            timestamps = parse_timestamps_csv(args.timestamps)
        except ValueError as exc:
            print(f"Error: invalid --timestamps ({exc}).", file=sys.stderr)
            return 2

    if shutil.which("ffmpeg") is None or shutil.which("ffprobe") is None:
        print("Error: ffmpeg and ffprobe must be installed.", file=sys.stderr)
        return 1

    input_path = Path(args.input)
    if not input_path.is_file():
        print(f"Error: input video not found: {input_path}", file=sys.stderr)
        return 2

    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    if not timestamps:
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
        ffmpeg_cmd = ["ffmpeg", "-y", "-v", "error"]
        filter_parts: list[str] = []
        concat_inputs: list[str] = []
        for idx, img_path in enumerate(extracted):
            ffmpeg_cmd += ["-i", str(img_path)]
            filter_parts.append(f"[{idx}:v]scale=640:-1[v{idx}]")
            concat_inputs.append(f"[v{idx}]")
        filter_complex = ";".join(filter_parts) + ";" + "".join(concat_inputs) + f"hstack=inputs={len(extracted)}[out]"
        ffmpeg_cmd += ["-filter_complex", filter_complex, "-map", "[out]", str(sheet_path)]
        subprocess.check_call(ffmpeg_cmd)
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
