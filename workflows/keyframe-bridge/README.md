# Workflow 4: Viral Video Remake via 3-Keyframe Bridging (`keyframe-bridge`)

> [Bahasa Indonesia](#panduan-bahasa-indonesia)

Recreate the pacing, camera framing, and vibe of a reference video while replacing its main subject with your own character, IP, or product—without blurry per-frame face-swapping artifacts.

## Why Keyframe Bridging Beats Per-Frame Replacement

| Approach | Typical Result & Cost |
| --- | --- |
| **Per-frame swap** (`SAM2` + `Wan2.2-Animate`) | Slow (~74 min / ~2.88 CU on L4), blurry `128×128` face restoration, edge artifacts where props/animals overlap the subject, and carries over the original mismatched voice. |
| **3-Keyframe Bridging** (This workflow) | Fast (~1.52 CU on A100), crisp identity & styling, clean scene interactions, and generates fresh matching stereo audio. |

## Step-by-Step Pipeline

1. **Extract 3 decisive keyframes locally (0 CU):**
   ```bash
   python3 workflows/keyframe-bridge/extract_keyframes.py \
     --input reference_clip.mp4 \
     --out-dir ./outputs/keyframes \
     --timestamps 0.5,3.2,6.0 \
     --contact-sheet
   ```
   (Omit `--timestamps` to sample 3 evenly spaced frames automatically.)
2. **Swap the subject in those 3 keyframes:**
   Use your preferred image editing/generation model (e.g. Gemini Image, Grok, Flux Kontext) to replace only the human/subject while preserving the surrounding scene, lighting, props, and animals consistently across all 3 frames.
3. **Bridge adjacent keyframes using MiniMax H3 Start-End Frame mode (A100 or L4):**
   Deploy [`workflows/comfyui-minimax/`](../comfyui-minimax/README.md) and generate Segment 1 (`keyframe_01 -> keyframe_02`) and Segment 2 (`keyframe_02 -> keyframe_03`), prompting both motion and matching sound effects.
4. **Stitch the bridged segments cleanly into one final video:**
   ```bash
   ./workflows/keyframe-bridge/stitch_segments.sh \
     --output ./outputs/remake_final.mp4 \
     ./outputs/seg1.mp4 ./outputs/seg2.mp4
   ```

## Copyright & Likeness Notice

Always respect copyright, platform policies, and personal likeness rights before publishing remakes. Blur or replace identifiable third-party people and disclose AI-generated content where required.

---

## Panduan Bahasa Indonesia

Workflow ini membuat ulang (*remake*) video referensi—mempertahankan komposisi, pencahayaan, dan ritme—sambil mengganti tokoh utamanya menggunakan **3 keyframe + mode Start-End Frame** di **MiniMax H3**.

### Mengapa Tidak Ganti Per-Frame?
Uji coba ganti per-frame (SAM2 + Wan2.2-Animate) memakan ~74 menit (2.88 CU di L4), wajah menjadi buram (resolusi restorasi 128×128), sering bocor di batas objek, dan suara asli terbawa. Dengan **Keyframe Bridging**, cukup ganti tokoh pada 3 gambar kunci lalu biarkan MiniMax H3 menjembatani gerakan beserta audio barunya (hanya ~1.52 CU di A100).

### Langkah Singkat
1. Ekstrak 3 *keyframe* dengan `extract_keyframes.py`.
2. Ganti subjek di 3 gambar tersebut lewat model gambar pilihanmu sambil menjaga latar/properti tetap sama.
3. Sambungkan `frame 1 → frame 2` dan `frame 2 → frame 3` memakai mode *start-end frame* di [`comfyui-minimax`](../comfyui-minimax/README.md).
4. Gabungkan segmen menjadi satu video utuh dengan `stitch_segments.sh`.
