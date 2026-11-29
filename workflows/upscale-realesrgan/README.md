# Workflow 1: Video Super-Resolution & Restoration (`upscale-realesrgan`)

> [Bahasa Indonesia](#panduan-bahasa-indonesia)

Stream-upscale non-Google-Flow videos on a Colab **L4** GPU using **Real-ESRGAN (`realesr-general-x4v3`)** without installing the broken `realesrgan`/`basicsr` pip packages and without writing thousands of intermediate PNG frames to disk.

## When to Use Colab vs Google Flow

| Source Video | Best Tool | Why |
| --- | --- | --- |
| Generated in **Google Flow** (≤ 1080p) | **Google Flow built-in upscale** | Free for ≤10s clips, 1 credit/sec beyond; no GPU sniping needed (`gflow-cli`). |
| CapCut / Kling / Jimeng / phone / old footage | **This Colab workflow** | Flow only upscales its own generations. |
| Flow video needing **4K**, **60fps**, custom denoise, or batch processing | **This Colab workflow** | Pro Flow caps at 1080p; Colab supports full parameter control (~0.1–0.5 CU per 30s clip on L4). |

## Key Design Choices & Pitfalls

1. **Zero `basicsr` dependency:** `upscale_video.py` embeds the compact `SRVGGNetCompact` PyTorch network directly and downloads official `realesr-general-x4v3.pth` (+ `realesr-general-wdn-x4v3.pth` for DNI denoise blending).
2. **Diskless pipe:** `ffmpeg` decodes raw RGB frames → GPU FP16 inference → `h264_nvenc` (or `libx264` fallback) encodes straight back to MP4 while preserving original audio.
3. **Avoid 360p sources when faces are present:** Tiny distant faces lack real detail; super-resolution will hallucinate artifacts and face restoration will flicker. Start from **720p** for human subjects (use 360p only for pure landscapes/objects).
4. **Prevent L4 OOM on 720p 4×:** Intermediate 4× frames reach `5120×2880`. Keep `--batch-size 1` (default) or add `--tile 512` if VRAM fills up.
5. **Always smoke-test 2 seconds first:** Run `--test-seconds 2` before committing Compute Units to the full video.

## Usage

```bash
# End-to-end automated run (allocates L4, runs 2s smoke test + full 1080p upscale, downloads, stops VM)
./workflows/upscale-realesrgan/run.sh \
  --input ./my_clip.mp4 \
  --output ./outputs/my_clip_1080p.mp4 \
  --target-height 1080 \
  --denoise 0.5 \
  --export-log ./logs/upscale.ipynb
```

Remote standalone invocation:

```bash
python3 upscale_video.py \
  --input input.mp4 \
  --output output_1080p.mp4 \
  --target-height 1080 \
  --denoise 0.5 \
  --batch-size 1 \
  --test-seconds 2
```

---

## Panduan Bahasa Indonesia

Workflow ini melakukan *upscale* video di GPU Colab **L4** menggunakan model **Real-ESRGAN (`realesr-general-x4v3`)** secara *streaming* via `ffmpeg` pipe ke encoder `h264_nvenc` tanpa memenuhi disk dengan ribuan file gambar sementara, dan tanpa perlu `pip install realesrgan` / `basicsr`.

### Kapan Pakai Colab vs Google Flow?
* **Video dari Google Flow (target ≤1080p):** Pakai fitur upscale bawaan Google Flow (gratis ≤10 detik). Tidak perlu rebutan GPU Colab.
* **Video di luar Flow** (CapCut, Kling, Jimeng, rekaman HP lama) atau video Flow yang butuh **4K**, **60fps**, pengaturan *denoise* manual, atau proses massal: gunakan workflow Colab ini (~0.1–0.5 CU per video 30 detik di L4).

### Catatan Jebakan Penting
* **Jika ada wajah manusia, minimal mulai dari 720p:** Video 360p membuat wajah terlalu kecil sehingga hasil upscale terlihat aneh atau berkedip saat diperbaiki.
* **Cegah VRAM L4 penuh:** Pembesaran 4× dari 720p menghasilkan frame `5120×2880`. Gunakan `--batch-size 1` (bawaan) atau tambahkan `--tile 512` bila perlu.
* **Selalu uji 2 detik terlebih dahulu:** Jalankan `--test-seconds 2` untuk memastikan pipeline aman sebelum memproses seluruh video.
