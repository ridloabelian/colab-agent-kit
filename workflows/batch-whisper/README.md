# Workflow 6: Batch Audio/Video Transcription (`batch-whisper`)

> [Bahasa Indonesia](#panduan-bahasa-indonesia)

Turn hundreds of unorganized talking-head clips, podcasts, or meeting recordings into searchable **timestamped `.srt` subtitles and `.json` transcripts** over a weekend using a Colab **T4** GPU (~10× real-time speed; ~11–12 CU per 100 hours of audio).

Because T4 runtimes allocate almost instantly with low hourly cost, this is one of the highest-ROI ways to burn Colab Compute Units before their 90-day expiry.

## Usage

```bash
./workflows/batch-whisper/run.sh \
  --input-dir ./my_recordings \
  --output-dir ./outputs/transcripts \
  --model large-v3 \
  --language id \
  --export-log ./logs/whisper.ipynb
```

* **Resumable:** `transcribe_batch.py` skips any file whose `.srt` output already exists in `--output-dir`.
* **Formats supported:** `.mp4`, `.mov`, `.mkv`, `.webm`, `.mp3`, `.wav`, `.m4a`, `.flac`, `.ogg`.
* **Tip for image/screenshot libraries:** Using the same T4 batch pattern, you can swap `transcribe_batch.py` for an open-source Vision-Language model (`Qwen2.5-VL` / `Florence-2`) to auto-caption tens of thousands of screenshots/B-roll assets for ~2–3 CU.

---

## Panduan Bahasa Indonesia

Ubah ratusan rekaman podcast, *voice-over*, atau video mentah menjadi subtitle `.srt` ber-timestamp dan transkrip `.json` di GPU **T4** menggunakan `faster-whisper` (kecepatan ~10× *real-time*, sekitar 11–12 CU per 100 jam audio).

### Contoh Pemakaian
```bash
./workflows/batch-whisper/run.sh \
  --input-dir ./rekaman_saya \
  --output-dir ./outputs/transkrip \
  --model large-v3 \
  --language id
```

* **Aman dilanjut (*resumable*):** File yang sudah memiliki `.srt` otomatis dilewati.
* Pola batch di T4 ini juga cocok dipakai untuk memberi deskripsi otomatis (*auto-tagging*) pada ribuan aset gambar/screenshot agar mudah dicari (~2–3 CU).
