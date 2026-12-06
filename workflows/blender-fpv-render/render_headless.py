#!/usr/bin/env python3
"""Headless GPU Cycles render runner for Colab VMs (1-frame verify + full MP4 encode)."""

from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
import urllib.request
from pathlib import Path

DEFAULT_BLENDER_URL = "https://download.blender.org/release/Blender4.2/blender-4.2.3-linux-x64.tar.xz"


def ensure_blender(install_dir: Path, url: str = DEFAULT_BLENDER_URL) -> str:
    found = shutil.which("blender")
    if found:
        return found

    local_bin = install_dir / "blender"
    if local_bin.is_file():
        return str(local_bin)

    install_dir.parent.mkdir(parents=True, exist_ok=True)
    archive = install_dir.parent / "blender.tar.xz"
    print(f"[render] Downloading headless Blender from {url}...", file=sys.stderr)
    urllib.request.urlretrieve(url, archive)
    subprocess.check_call(["tar", "-xf", str(archive), "-C", str(install_dir.parent)])
    extracted = sorted(install_dir.parent.glob("blender-*-linux-x64"))
    if not extracted:
        raise RuntimeError("Failed to unpack Blender tarball.")
    if install_dir.exists():
        shutil.rmtree(install_dir)
    extracted[0].rename(install_dir)
    archive.unlink(missing_ok=True)
    return str(install_dir / "blender")


BLENDER_GPU_CONFIGURE_SNIPPET = r"""
import sys, bpy
cam_name = sys.argv[-4]
mode = sys.argv[-3]
out_path = sys.argv[-2]
samples = int(sys.argv[-1])

scene = bpy.context.scene
scene.render.engine = 'CYCLES'
scene.cycles.samples = samples
scene.cycles.use_denoising = True

prefs = bpy.context.preferences.addons['cycles'].preferences
configured = False
for backend in ('OPTIX', 'CUDA'):
    try:
        prefs.compute_device_type = backend
        prefs.get_devices()
        gpus = [d for d in prefs.devices if d.type == backend]
        if gpus:
            for d in prefs.devices:
                d.use = (d.type in (backend, 'CPU'))
            scene.cycles.device = 'GPU'
            print(f"[cycles] Enabled GPU backend={backend}, devices={[d.name for d in gpus]}")
            configured = True
            break
    except Exception:
        pass
if not configured:
    scene.cycles.device = 'CPU'
    print("[cycles] Warning: No CUDA/OPTIX device found; falling back to CPU.")

if cam_name not in bpy.data.objects:
    available = [o.name for o in bpy.data.objects if o.type == 'CAMERA']
    print(f"[cycles] Error: camera '{cam_name}' not found. Available cameras: {available}", file=sys.stderr)
    sys.exit(1)

scene.camera = bpy.data.objects[cam_name]

if mode == 'verify':
    scene.render.image_settings.file_format = 'PNG'
    scene.render.filepath = out_path
    scene.frame_set(scene.frame_start)
    bpy.ops.render.render(write_still=True)
else:
    scene.render.image_settings.file_format = 'PNG'
    scene.render.filepath = out_path + "/frame_"
    bpy.ops.render.render(animation=True)
"""


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Render a .blend scene headlessly on Colab GPU.")
    parser.add_argument("--blend", required=True, help="Path to input .blend file.")
    parser.add_argument("--camera", default="FPV_StreetNeon", help="Camera name inside .blend.")
    parser.add_argument("--out-dir", default="/content/renders", help="Output directory for frames and MP4.")
    parser.add_argument("--samples", type=int, default=32, help="Cycles samples per frame (default: 32).")
    parser.add_argument("--fps", type=int, default=24, help="Output MP4 framerate (default: 24).")
    parser.add_argument("--blender-dir", default="/content/blender-bin", help="Install directory for headless Blender.")
    parser.add_argument("--verify-only", action="store_true", help="Render only frame 1 as PNG verification.")
    parser.add_argument("--blender-url", default=DEFAULT_BLENDER_URL, help="Blender Linux tarball URL if missing.")
    args = parser.parse_args(argv)

    blender_bin = ensure_blender(Path(args.blender_dir), url=args.blender_url)
    out_dir = Path(args.out_dir) / args.camera
    frames_dir = out_dir / "frames"
    frames_dir.mkdir(parents=True, exist_ok=True)

    helper_py = out_dir / "_cycles_render_helper.py"
    helper_py.write_text(BLENDER_GPU_CONFIGURE_SNIPPET, encoding="utf-8")

    mode = "verify" if args.verify_only else "anim"
    target = str(out_dir / "verify_frame1.png") if args.verify_only else str(frames_dir)
    cmd = [
        blender_bin,
        "--background",
        args.blend,
        "--python",
        str(helper_py),
        "--",
        args.camera,
        mode,
        target,
        str(args.samples),
    ]
    print(f"[render] Launching: {' '.join(cmd)}", file=sys.stderr)
    subprocess.check_call(cmd)

    if not args.verify_only:
        mp4_out = out_dir / f"{args.camera}.mp4"
        subprocess.check_call(
            [
                "ffmpeg",
                "-y",
                "-framerate",
                str(args.fps),
                "-pattern_type",
                "glob",
                "-i",
                str(frames_dir / "frame_*.png"),
                "-c:v",
                "libx264",
                "-pix_fmt",
                "yuv420p",
                "-crf",
                "16",
                str(mp4_out),
            ]
        )
        print(f"[render] Encoded MP4 -> {mp4_out}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
