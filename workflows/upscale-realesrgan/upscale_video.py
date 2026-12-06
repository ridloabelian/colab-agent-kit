#!/usr/bin/env python3
"""Streaming Real-ESRGAN (realesr-general-x4v3) video upscaler without basicsr/realesrgan pip deps."""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
import urllib.request
from pathlib import Path
from typing import Any

MODEL_URLS = {
    "normal": "https://github.com/xinntao/Real-ESRGAN/releases/download/v0.2.5.0/realesr-general-x4v3.pth",
    "wdn": "https://github.com/xinntao/Real-ESRGAN/releases/download/v0.2.5.0/realesr-general-wdn-x4v3.pth",
    "gfpgan": "https://github.com/TencentARC/GFPGAN/releases/download/v1.3.0/GFPGANv1.4.pth",
}


def build_srvgg_net(num_in_ch: int = 3, num_out_ch: int = 3, num_feat: int = 64, num_conv: int = 32, upscale: int = 4):
    """Build SRVGGNetCompact matching xinntao/Real-ESRGAN realesr-general-x4v3."""
    import torch.nn as nn
    import torch.nn.functional as F

    class SRVGGNetCompact(nn.Module):
        def __init__(self) -> None:
            super().__init__()
            self.upscale = upscale
            self.body = nn.ModuleList()
            self.body.append(nn.Conv2d(num_in_ch, num_feat, 3, 1, 1))
            self.body.append(nn.PReLU(num_parameters=num_feat))
            for _ in range(num_conv):
                self.body.append(nn.Conv2d(num_feat, num_feat, 3, 1, 1))
                self.body.append(nn.PReLU(num_parameters=num_feat))
            self.body.append(nn.Conv2d(num_feat, num_out_ch * upscale * upscale, 3, 1, 1))
            self.upsampler = nn.PixelShuffle(upscale)

        def forward(self, x):
            out = x
            for layer in self.body:
                out = layer(out)
            out = self.upsampler(out)
            base = F.interpolate(x, scale_factor=self.upscale, mode="nearest")
            return out + base

    return SRVGGNetCompact()


def download_file(url: str, dest: Path) -> Path:
    dest.parent.mkdir(parents=True, exist_ok=True)
    if dest.is_file() and dest.stat().st_size > 100_000:
        return dest
    print(f"[upscale] Downloading weights: {url} -> {dest}", file=sys.stderr)
    urllib.request.urlretrieve(url, dest)
    return dest


def extract_state_dict(ckpt: dict[str, Any]) -> dict[str, Any]:
    for key in ("params_ema", "params"):
        if key in ckpt and isinstance(ckpt[key], dict):
            return ckpt[key]
    return ckpt


def load_model(weights_dir: Path, denoise: float, device: str, fp16: bool):
    import torch

    normal_path = download_file(MODEL_URLS["normal"], weights_dir / "realesr-general-x4v3.pth")
    normal_sd = extract_state_dict(torch.load(normal_path, map_location="cpu", weights_only=True))

    if denoise < 1.0:
        wdn_path = download_file(MODEL_URLS["wdn"], weights_dir / "realesr-general-wdn-x4v3.pth")
        wdn_sd = extract_state_dict(torch.load(wdn_path, map_location="cpu", weights_only=True))
        blended = {}
        w_n = float(denoise)
        w_w = 1.0 - w_n
        for k, v in normal_sd.items():
            blended[k] = w_n * v.float() + w_w * wdn_sd[k].float()
        state_dict = blended
    else:
        state_dict = normal_sd

    net = build_srvgg_net()
    net.load_state_dict(state_dict, strict=True)
    net.eval().to(device)
    if fp16 and device.startswith("cuda"):
        net = net.half()
    return net


def load_face_enhancer(weights_dir: Path, device: str):
    """Initialize GFPGAN face restorer when --face-enhance is enabled."""
    from gfpgan import GFPGANer

    gfpgan_path = download_file(MODEL_URLS["gfpgan"], weights_dir / "GFPGANv1.4.pth")
    return GFPGANer(
        model_path=str(gfpgan_path),
        upscale=1,
        arch="clean",
        channel_multiplier=2,
        bg_upsampler=None,
        device=device,
    )


def pick_frame_rate(r_frame_rate: str, avg_frame_rate: str = "") -> str:
    for candidate in (r_frame_rate, avg_frame_rate):
        val = (candidate or "").strip()
        if not val or val in ("0/0", "0"):
            continue
        if "/" in val:
            num_s, den_s = val.split("/", 1)
            if den_s != "0" and num_s != "0":
                return val
        else:
            return val
    return "24"


def probe_video(input_path: Path) -> tuple[int, int, str]:
    cmd = [
        "ffprobe",
        "-v",
        "error",
        "-select_streams",
        "v:0",
        "-show_entries",
        "stream=width,height,r_frame_rate,avg_frame_rate",
        "-of",
        "json",
        str(input_path),
    ]
    out = subprocess.check_output(cmd, text=True)
    info = json.loads(out)["streams"][0]
    fps = pick_frame_rate(str(info.get("r_frame_rate", "")), str(info.get("avg_frame_rate", "")))
    return int(info["width"]), int(info["height"]), fps


def has_nvenc() -> bool:
    try:
        out = subprocess.check_output(["ffmpeg", "-hide_banner", "-encoders"], text=True, stderr=subprocess.DEVNULL)
        return "h264_nvenc" in out
    except Exception:
        return False


def infer_tiled(net, tensor, scale: int, tile: int, tile_pad: int = 16):
    import math

    if tile <= 0:
        return net(tensor)

    b, c, h, w = tensor.shape
    out = tensor.new_zeros((b, c, h * scale, w * scale))
    tiles_x = math.ceil(w / tile)
    tiles_y = math.ceil(h / tile)

    for y in range(tiles_y):
        for x in range(tiles_x):
            ofs_x = x * tile
            ofs_y = y * tile
            in_start_x = max(ofs_x - tile_pad, 0)
            in_end_x = min(ofs_x + tile + tile_pad, w)
            in_start_y = max(ofs_y - tile_pad, 0)
            in_end_y = min(ofs_y + tile + tile_pad, h)

            patch = tensor[:, :, in_start_y:in_end_y, in_start_x:in_end_x]
            pred = net(patch)

            out_start_x = ofs_x * scale
            out_end_x = min((ofs_x + tile) * scale, w * scale)
            out_start_y = ofs_y * scale
            out_end_y = min((ofs_y + tile) * scale, h * scale)

            crop_start_x = (ofs_x - in_start_x) * scale
            crop_end_x = crop_start_x + (out_end_x - out_start_x)
            crop_start_y = (ofs_y - in_start_y) * scale
            crop_end_y = crop_start_y + (out_end_y - out_start_y)

            out[:, :, out_start_y:out_end_y, out_start_x:out_end_x] = pred[
                :, :, crop_start_y:crop_end_y, crop_start_x:crop_end_x
            ]
    return out


def validate_args(args: argparse.Namespace) -> str | None:
    if not (0.0 <= args.denoise <= 1.0):
        return f"--denoise must be between 0.0 and 1.0 (got {args.denoise})"
    if args.batch_size < 1:
        return f"--batch-size must be >= 1 (got {args.batch_size})"
    if args.tile < 0:
        return f"--tile must be >= 0 (got {args.tile})"
    if args.test_seconds < 0:
        return f"--test-seconds must be >= 0 (got {args.test_seconds})"
    if args.target_height < 0:
        return f"--target-height must be >= 0 (got {args.target_height})"
    return None


def upscale_video(args: argparse.Namespace) -> int:
    err = validate_args(args)
    if err:
        print(f"Error: {err}", file=sys.stderr)
        return 2

    if args.face_enhance:
        try:
            import gfpgan  # noqa: F401
        except ImportError:
            print(
                "Error: --face-enhance requested, but 'gfpgan' is not installed on this runtime. "
                "Install it first or omit --face-enhance.",
                file=sys.stderr,
            )
            return 2

    if shutil.which("ffmpeg") is None or shutil.which("ffprobe") is None:
        print("Error: ffmpeg and ffprobe must be installed.", file=sys.stderr)
        return 1

    import numpy as np
    import torch
    import torch.nn.functional as F

    input_path = Path(args.input)
    output_path = Path(args.output)
    output_path.parent.mkdir(parents=True, exist_ok=True)

    device = "cuda" if torch.cuda.is_available() else "cpu"
    fp16 = device == "cuda" and not args.fp32
    print(f"[upscale] Device={device}, fp16={fp16}, denoise={args.denoise}, batch_size={args.batch_size}", file=sys.stderr)

    weights_dir = Path(args.weights_dir)
    net = load_model(weights_dir, args.denoise, device=device, fp16=fp16)
    face_enhancer = load_face_enhancer(weights_dir, device=device) if args.face_enhance else None

    in_w, in_h, r_fps = probe_video(input_path)
    raw_out_w, raw_out_h = in_w * 4, in_h * 4
    if args.target_height > 0:
        out_h = args.target_height + (args.target_height % 2)
        out_w = int(round(raw_out_w * (out_h / raw_out_h)))
        out_w += out_w % 2
    else:
        out_w, out_h = raw_out_w, raw_out_h

    print(f"[upscale] {in_w}x{in_h} @ {r_fps} fps -> {out_w}x{out_h}", file=sys.stderr)

    dec_cmd = ["ffmpeg", "-v", "error"]
    if args.test_seconds > 0:
        dec_cmd += ["-t", str(args.test_seconds)]
    dec_cmd += ["-i", str(input_path), "-f", "rawvideo", "-pix_fmt", "rgb24", "-"]

    enc_codec = "h264_nvenc" if (device == "cuda" and has_nvenc()) else "libx264"
    enc_cmd = [
        "ffmpeg",
        "-y",
        "-v",
        "error",
        "-f",
        "rawvideo",
        "-pix_fmt",
        "rgb24",
        "-s",
        f"{out_w}x{out_h}",
        "-r",
        r_fps,
        "-i",
        "-",
    ]
    if args.test_seconds > 0:
        enc_cmd += ["-t", str(args.test_seconds)]
    enc_cmd += ["-i", str(input_path), "-map", "0:v:0", "-map", "1:a?"]

    if args.fps > 0:
        enc_cmd += ["-vf", f"minterpolate=fps={args.fps}:mi_mode=mci:mc_mode=aobmc:me_mode=bidir:vsbmc=1"]

    if enc_codec == "h264_nvenc":
        enc_cmd += ["-c:v", "h264_nvenc", "-preset", "p5", "-cq", "18", "-pix_fmt", "yuv420p"]
    else:
        enc_cmd += ["-c:v", "libx264", "-preset", "medium", "-crf", "18", "-pix_fmt", "yuv420p"]

    enc_cmd += ["-c:a", "copy", "-shortest", str(output_path)]

    frame_bytes = in_w * in_h * 3
    dec = subprocess.Popen(dec_cmd, stdout=subprocess.PIPE)
    enc = subprocess.Popen(enc_cmd, stdin=subprocess.PIPE)

    assert dec.stdout is not None and enc.stdin is not None
    processed = 0
    try:
        with torch.inference_mode():
            while True:
                batch_arrays = []
                for _ in range(args.batch_size):
                    raw = dec.stdout.read(frame_bytes)
                    if len(raw) < frame_bytes:
                        break
                    arr = np.frombuffer(raw, dtype=np.uint8).reshape(in_h, in_w, 3)
                    batch_arrays.append(arr)

                if not batch_arrays:
                    break

                batch_np = np.stack(batch_arrays, axis=0)
                tensor = torch.from_numpy(batch_np).permute(0, 3, 1, 2).to(device=device)
                tensor = tensor.half() if fp16 else tensor.float()
                tensor = tensor / 255.0

                sr = infer_tiled(net, tensor, scale=4, tile=args.tile)
                if (out_h, out_w) != (raw_out_h, raw_out_w):
                    sr = F.interpolate(sr.float(), size=(out_h, out_w), mode="bicubic", align_corners=False)

                sr = (sr.clamp(0.0, 1.0) * 255.0).round().to(torch.uint8)
                out_np = sr.permute(0, 2, 3, 1).cpu().numpy()
                for i in range(out_np.shape[0]):
                    frame_rgb = out_np[i]
                    if face_enhancer is not None:
                        frame_bgr = frame_rgb[:, :, ::-1].copy()
                        _, _, restored_bgr = face_enhancer.enhance(
                            frame_bgr, has_aligned=False, only_center_face=False, paste_back=True
                        )
                        if restored_bgr is not None:
                            frame_rgb = restored_bgr[:, :, ::-1]
                    enc.stdin.write(frame_rgb.tobytes())
                    processed += 1

                if processed % 60 == 0:
                    print(f"[upscale] Processed {processed} frames...", file=sys.stderr)
    finally:
        try:
            dec.stdout.close()
        except OSError:
            pass
        try:
            enc.stdin.close()
        except OSError:
            pass
        dec_rc = dec.wait()
        enc_rc = enc.wait()

    if dec_rc != 0 or enc_rc != 0:
        print(f"Error: ffmpeg exited with decode={dec_rc}, encode={enc_rc}", file=sys.stderr)
        return 1

    print(f"[upscale] Completed {processed} frames -> {output_path}", file=sys.stderr)
    return 0


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Diskless ffmpeg-piped Real-ESRGAN video upscaler.")
    parser.add_argument("--input", required=True, help="Input video file path.")
    parser.add_argument("--output", required=True, help="Output MP4 file path.")
    parser.add_argument("--target-height", type=int, default=1080, help="Target output height (1080, 2160, or 0 for native 4x).")
    parser.add_argument("--denoise", type=float, default=0.5, help="DNI denoise strength in [0.0, 1.0] (default: 0.5).")
    parser.add_argument("--batch-size", type=int, default=1, help="Frames per GPU batch (keep 1 for 720p on L4).")
    parser.add_argument("--tile", type=int, default=0, help="Optional tile size (e.g. 512) to reduce VRAM usage.")
    parser.add_argument("--test-seconds", type=float, default=0.0, help="Process only first N seconds as a smoke test.")
    parser.add_argument("--fps", type=int, default=0, help="Optional output FPS interpolation via ffmpeg minterpolate (e.g. 60).")
    parser.add_argument("--face-enhance", action="store_true", help="Enable GFPGAN face restoration on upscaled frames.")
    parser.add_argument("--fp32", action="store_true", help="Disable FP16 inference on CUDA.")
    parser.add_argument("--weights-dir", default="/content/weights", help="Cache directory for .pth model weights.")
    return parser.parse_args(argv)


if __name__ == "__main__":
    raise SystemExit(upscale_video(parse_args()))
