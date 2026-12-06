# Panduan Ekonomi GPU Google Colab, Kuota & Playbook (Workflow 5–8)

> [English Version](./gpu-guide.md)

## 1. Hak Compute Unit (CU) di Langganan Google AI

* **Google AI Pro** otomatis menyertakan **200 Compute Units (CU) Colab per bulan** tanpa biaya tambahan (setara ~\$20 jika beli terpisah seharga \$9.99 per 100 CU, atau cukup untuk ~86 jam GPU L4).
* **Akumulasi & Masa Berlaku:** Sisa unit tidak hangus setiap akhir bulan; setiap jatah bulanan berlaku sekitar **90 hari** sehingga akun Pro bisa menabung hingga ~600 CU sebelum batch terlama kedaluwarsa.
* **Pengecualian Penting:**
  * Tidak diberikan selama masa uji coba gratis (*free trial*).
  * Anggota *Family Group* tidak mendapatkan jatah (hanya akun utama).
  * Beberapa paket regional tertentu (seperti Ultra region Korea) tidak menyertakan CU Colab—cek status akunmu dengan `colab usage` atau di [Google One](https://one.google.com/).

## 2. Perbandingan GPU & Mengapa GPU Cepat Justru Lebih Hemat

| GPU | VRAM | Ketersediaan | Cocok Untuk |
| --- | --- | --- | --- |
| **T4** | 16 GB | Hampir instan | Transkripsi massal `faster-whisper`, auto-tagging gambar, cadangan relay |
| **L4** | 24 GB | Sedang (lancar di jam sepi) | Andalan utama Pro: `MiniMax-H3` int8, Real-ESRGAN, Blender Cycles |
| **A100** | 40 GB | Langka di jam sibuk | Generasi video berat & keyframe bridging (total biaya sering lebih murah) |
| **G4** | 96 GB | Sangat langka | Menjalankan LLM open-source 300B+ parameter (~10 CU/jam) |
| **H100** | 80 GB | Dibatasi paket | Akun Pro biasanya langsung ditolak (no quota/eligibility) |

**Aturan anti-rugi:** Jangan memaksakan T4 untuk pekerjaan berat hanya karena tarif per jamnya lebih murah:
* **Render Blender 144 frame:** T4 butuh ~60 menit (`1.24 CU`) sedangkan L4 hanya ~10 menit (`0.40 CU`) → **L4 3× lebih murah secara total**.
* **Remake Video MiniMax H3:** Proses di L4 memakan ~74 menit (`2.88 CU` via Wan2.2-Animate) sementara A100 ~190 detik/segmen (`1.52 CU` total) → **A100 hampir 2× lebih hemat**.

## 3. Memahami Error Rebutan GPU & Jam Sepi (*Off-Peak*)

* **HTTP `503`:** Stok GPU tersebut sedang kosong di server Google. Pakai `COLAB_CLI_ASSIGN_RETRIES=0` (`scripts/snipe-gpu.sh`) agar langsung gagal cepat dan mencoba lagi tiap 30 detik.
* **HTTP `412`:** Kamu sudah menyewa GPU dengan tipe **yang sama**. Tidak bisa membuka 2× L4 bersamaan, tetapi bisa menjalankan `1× L4 + 1× T4` sekaligus.
* **Error Quota / Eligibility:** Paketmu tidak memiliki akses ke GPU tersebut (misalnya H100 di Pro). Hentikan percobaan pada GPU tersebut.
* **Jam Sepi Rekomendasi (Tengah Malam Waktu AS):**
  * **WITA (UTC+8):** `06.00–11.00` dan `14.00–20.00`
  * **WIB (UTC+7):** `05.00–10.00` dan `13.00–19.00`

---

## 4. Playbook Workflow 5–8

### Workflow 5: Melatih Model Sendiri (Suara RVC & Fine-Tuning LoRA)
* **Workflow Otomatis QLoRA (`workflows/lora-finetune/`):** Validasi & split dataset JSONL secara lokal (`prepare_dataset.py`, **0 CU**), jalankan uji coba 5 langkah (*smoke test*), lalu latih adapter di L4 lewat `./workflows/lora-finetune/run.sh`. Lihat [`workflows/lora-finetune/README.md`](../workflows/lora-finetune/README.md).
* **Model Suara (RVC):** Pindahkan training suara ke L4 Colab memakai jatah CU bulanan daripada menyewa GPU berbayar di luar.
* **Fine-Tuning LoRA LLM Kecil:** Melatih model beberapa miliar parameter selama 3–4 jam di L4 memakan sekitar **5–6 CU**.
* **Catatan Praktis:** Untuk penulisan naratif/fiksi, menjaga kualitas dan hak cipta korpus sering kali merepotkan; memberi beberapa contoh gaya bahasa (*few-shot prompting*) ke Gemini atau Claude biasanya memberi hasil lebih baik.

### Workflow 6: Batch Processing — Transkripsi Audio & Auto-Tagging Aset
* **Audio/Video → SRT (`workflows/batch-whisper/`):** `faster-whisper` di T4 berjalan ~10× kecepatan asli (**~11–12 CU per 100 jam audio**).
* **Pemberian Tag Otomatis Koleksi Gambar:** Gunakan model vision open-source (`Qwen2.5-VL` / `Florence-2`) di T4 untuk menulis deskripsi ribuan screenshot/materi B-roll (~2–3 CU).

### Workflow 7: Server API LLM Pribadi 96GB di GPU G4
Jika berhasil merebut **G4 (96GB VRAM)** (~10 CU/jam, cukup ~20 jam untuk jatah 200 CU Pro), gunakan workflow otomatis di [`workflows/g4-llm-server/README.md`](../workflows/g4-llm-server/README.md):
```bash
./workflows/g4-llm-server/run.sh --model Qwen/Qwen2.5-Coder-32B-Instruct-AWQ --fuse 2h --tunnel
```
Atau langkah manual:
1. Jalankan server kompatibel OpenAI (`vLLM` / `SGLang`) pada `127.0.0.1:8000` di dalam VM Colab (`workflows/g4-llm-server/serve_remote.sh`).
2. Teruskan port ke laptop lokal melalui `colab ssh`:
   ```bash
   colab ssh -s g4-llm -- -N -L 8000:127.0.0.1:8000
   ```
3. Arahkan agent coding lokalmu ke `http://localhost:8000/v1`, lalu **wajib** jalankan `colab stop -s g4-llm` begitu selesai.

### Workflow 8: Mengaudit Notebook Sekali Klik dengan Aman
Proyek siap pakai seperti **Wan2GP**, **camenduru**, dan **awesome-colab-notebooks** sangat praktis, tetapi berisiko jika langsung dijalankan tanpa diperiksa (bisa diam-diam menyewa GPU mahal atau menjalankan skrip berbahaya).

Audit dulu file `.ipynb` secara lokal (**0 CU**) sebelum dieksekusi:
```bash
python3 scripts/audit-notebook.py ./notebook_unduhan.ipynb --strict
```
Periksa GPU yang diminta, perintah `curl | bash`, `rm -rf`, tunnel eksternal, serta mount Google Drive sebelum dijalankan lewat `colab exec`.
