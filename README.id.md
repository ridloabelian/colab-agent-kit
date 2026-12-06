# colab-agent-kit

> **[Read the English Documentation (`README.md`)](./README.md)**

Toolkit CLI, *Agent Skill* anti-boncos, dan kumpulan *workflow* siap pakai untuk mengotomatiskan **GPU Google Colab** lewat [`google-colab-cli`](https://github.com/googlecolab/google-colab-cli)—dirancang khusus untuk **Antigravity**, **Claude Code**, **Codex**, dan pengguna terminal.

Manfaatkan **200 Compute Units (CU) Colab per bulan** yang sudah termasuk dalam langganan **Google AI Pro** (atau Ultra) untuk *upscale* video, render 3D Blender headless, *self-host* ComfyUI + MiniMax H3, *remake* video via keyframe bridging, transkripsi massal Whisper, hingga audit notebook sekali klik—tanpa perlu AI agent mengklik UI browser yang lambat dan rawan salah tekan.

---

## Mengapa Toolkit Ini Dibuat?

* **Automasi browser lambat dan boros token:** Mengklik tombol Colab lewat screenshot memakan ±15 menit per tugas. Dengan `google-colab-cli`, penyewaan GPU, upload, eksekusi, download, dan mematikan VM selesai dalam hitungan detik lewat perintah terminal.
* **Perlindungan saldo Compute Unit:** VM Colab terus memotong CU selama menyala, termasuk saat diam (*idle*). Toolkit ini menyediakan isolasi file sesi per tugas (`--config`), `--timeout 900` agar proses panjang tidak putus di tengah jalan, uji coba singkat (2 detik / 1 frame), serta **sekring lokal (`safety-fuse.sh`)** berbasis `nohup` yang mematikan semua VM walaupun Agent mendadak kehabisan kuota atau crash.
* **Rebutan GPU cepat (`503` / `412`):** Mengatur `COLAB_CLI_ASSIGN_RETRIES=0` agar tidak menunggu 3 menit saat `503`, otomatis melewati GPU yang sudah terpakai (`412`), mendukung **estafet dua GPU** (`T4` sebagai pegangan awal + antre `L4/A100`), serta mendukung jadwal jam sepi (*off-peak*).

---

## Panduan Cepat (*Quick Start*)

### 1. Instal `google-colab-cli` & Cek Saldo CU
```bash
uv tool install google-colab-cli
# atau: pip install google-colab-cli

git clone https://github.com/ridloabelian/colab-agent-kit.git
cd colab-agent-kit

./scripts/check-env.sh
```
Saat pertama kali dijalankan, `colab usage` membuka browser untuk otorisasi OAuth2—pastikan kamu memilih akun Google yang memiliki langganan **Google AI Pro/Ultra**.

### 2. Pasang Sekring Lokal (Sangat Disarankan Sebelum Tugas Panjang)
```bash
# Menjamin seluruh sesi Colab otomatis dimatikan setelah 2 jam meski sesi Agent terputus
./scripts/safety-fuse.sh --after 2h --detach
```

### 3. Rebut GPU atau Jalankan Skrip Terisolasi
```bash
# Polling cepat setiap 30 detik (prioritas L4 -> A100 -> G4)
./scripts/snipe-gpu.sh --session mywork --gpus L4,A100,G4 --interval 30

# Atau jalankan skrip Python lokal dengan state terisolasi, ekspor log, dan auto-stop
./scripts/run-isolated.sh --job demo --gpu L4 --export-log ./logs/demo.ipynb --script ./job_saya.py
```

---

## 8 Workflow yang Tersedia

| # | Workflow | Implementasi / Panduan | GPU Ideal |
| --- | --- | --- | --- |
| 1 | **Upscale & Restorasi Video** | [`workflows/upscale-realesrgan/`](./workflows/upscale-realesrgan/README.md) (`upscale_video.py`, `run.sh`) | `L4` |
| 2 | **Render 3D Blender OSM FPV + AI Restyling** | [`workflows/blender-fpv-render/`](./workflows/blender-fpv-render/README.md) (`build_city_scene.py`, `render_headless.py`, `run.sh`) | `L4` (atau `--relay-t4`) |
| 3 | **Deploy ComfyUI + MiniMax H3** | [`workflows/comfyui-minimax/`](./workflows/comfyui-minimax/README.md) (`bootstrap_remote.sh`, `models.aria2.txt`, `run_background.py`, `run.sh`) | `L4` |
| 4 | **Remake Video Viral via 3-Keyframe Bridging** | [`workflows/keyframe-bridge/`](./workflows/keyframe-bridge/README.md) (`extract_keyframes.py`, `stitch_segments.sh`) | `A100` / `L4` |
| 5 | **Training Model Sendiri (Suara RVC / LoRA)** | [`workflows/lora-finetune/`](./workflows/lora-finetune/README.md) (`prepare_dataset.py`, `train_lora.py`, `run.sh`) + [Playbook](./docs/gpu-guide.id.md#workflow-5-melatih-model-sendiri-suara-rvc--fine-tuning-lora) | `L4` |
| 6 | **Transkripsi Massal Whisper & Tagging Aset** | [`workflows/batch-whisper/`](./workflows/batch-whisper/README.md) (`transcribe_batch.py`, `run.sh`) | `T4` |
| 7 | **Endpoint API LLM Pribadi 96GB di G4** | [`workflows/g4-llm-server/`](./workflows/g4-llm-server/README.md) (`serve_remote.sh`, `run.sh`) + [Playbook](./docs/gpu-guide.id.md#workflow-7-server-api-llm-pribadi-96gb-di-gpu-g4) | `G4` |
| 8 | **Audit Aman Notebook Sekali Klik (`Wan2GP` / `camenduru`)** | [`scripts/audit-notebook.py`](./scripts/audit-notebook.py) + [Playbook](./docs/gpu-guide.id.md#workflow-8-mengaudit-notebook-sekali-klik-dengan-aman) | Audit lokal → GPU apa saja |

---

## Ringkasan Skrip Inti

* [`scripts/check-env.sh`](./scripts/check-env.sh) — Mengecek CLI `colab`, tool pendukung (`uv`, `ffmpeg`, `aria2c`), status jam sepi, saldo (`colab usage`), dan sesi aktif.
* [`scripts/snipe-gpu.sh`](./scripts/snipe-gpu.sh) — Antre GPU otomatis (`COLAB_CLI_ASSIGN_RETRIES=0`), melewati error `412` & GPU tanpa kuota (misal H100 di Pro), langsung berhenti pada error auth `401`, mendukung `--relay-t4` (`--stop-relay-on-acquire`), `--notify-cmd`, dan `--off-peak-only`.
* [`scripts/safety-fuse.sh`](./scripts/safety-fuse.sh) — Timer independen berbasis `nohup` (`--after` termasuk durasi majemuk `1h30m` atau `--at HH:MM`, plus `--status`/`--cancel` lewat `--pid-file`) untuk menjalankan `colab stop --all` pada config default, `--config` eksplisit, maupun seluruh `.colab-sessions/*.sessions.json` yang ditemukan saat timer aktif.
* [`scripts/stop-all.sh`](./scripts/stop-all.sh) — Tombol darurat (*kill-switch*) untuk langsung mematikan seluruh runtime Colab di config default maupun seluruh file terisolasi `.colab-sessions/*.sessions.json` (mendukung `--clean-state` dan `--dry-run`).
* [`scripts/run-isolated.sh`](./scripts/run-isolated.sh) — Mengisolasi tugas paralel lewat `.colab-sessions/<job>.sessions.json`, verifikasi `nvidia-smi`, `--timeout 900`, mendukung `--upload`/`--download`/`--relay-t4`/`--off-peak-only`, ekspor `.ipynb`, dan `trap` auto-stop.
* [`scripts/audit-notebook.py`](./scripts/audit-notebook.py) — Pemindai keamanan dan estimasi biaya GPU untuk file `.ipynb` pihak ketiga sebelum dijalankan di Colab (mendeteksi `userdata.get`, webhook eksternal, `curl | bash`, `rm -rf`, metadata GPU, dan `git+https`).

---

## Memasang sebagai Skill AI Agent

Salin [`SKILL.md`](./SKILL.md) ke folder *skills* agent milikmu serta salin aturan anti-boncos dari [`docs/agent-rules.md`](./docs/agent-rules.md):

```bash
# Pemasangan global untuk Antigravity
mkdir -p ~/.gemini/config/skills/colab-agent-kit
cp SKILL.md ~/.gemini/config/skills/colab-agent-kit/SKILL.md
```

---

## Indeks Dokumentasi

* **Panduan GPU, Kuota & Playbook (Bahasa Indonesia):** [`docs/gpu-guide.id.md`](./docs/gpu-guide.id.md)
* **English GPU & Playbook Guide:** [`docs/gpu-guide.md`](./docs/gpu-guide.md)
* **Template Aturan & Prompt Agent (EN & ID):** [`docs/agent-rules.md`](./docs/agent-rules.md)
* **English Overview (`README.md`):** [`README.md`](./README.md)

---

## Pengujian Lokal (*Tests*)

Jalankan rangkaian tes otomatis (mengecek sintaks bash/python, alur mock `snipe-gpu.sh` `412`/`503`/kuota, mock `safety-fuse.sh`, mock `run-isolated.sh`, `audit-notebook.py`, format `models.aria2.txt`, serta kelengkapan dokumentasi):

```bash
python3 -m unittest discover -s tests -v
```

---

## Kepatuhan, Etika & Kredit

* **Ketentuan Layanan & Lisensi:** Menjalankan model *open-source* di Colab menghapus sensor awal platform SaaS, **bukan** meniadakan aturan Google Colab maupun lisensi model. Google Colab melarang *deepfake* non-konsensual, dan **MiniMax H3** mewajibkan label **"AI-generated"** yang jelas saat hasil dipublikasikan. Hormati hak cipta dan hak atas kemiripan seseorang.
* **Inspirasi & Atribusi:** Seluruh kode, skrip, dan dokumentasi di repositori ini merupakan implementasi orisinal yang terinspirasi dari artikel X karya [@leaf_sanren](https://x.com/leaf_sanren/status/2126661354790785099) serta teknik komunitas (`@29meat_ai`, `@noel_ai_lab`, `@miroburn`, `@superalesha`).
* **Proyek Upstream:** [`google-colab-cli`](https://github.com/googlecolab/google-colab-cli), [`Real-ESRGAN`](https://github.com/xinntao/Real-ESRGAN), [`GFPGAN`](https://github.com/TencentARC/GFPGAN), [`ComfyUI`](https://github.com/comfyanonymous/ComfyUI), [`Comfy-Org/MiniMax-H3`](https://huggingface.co/Comfy-Org/MiniMax-H3), [`faster-whisper`](https://github.com/SYSTRAN/faster-whisper), [`Wan2GP`](https://github.com/deepbeepmeep/Wan2GP), [`camenduru`](https://github.com/camenduru), dan [`awesome-colab-notebooks`](https://github.com/amrzv/awesome-colab-notebooks).

Berlisensi [MIT License](./LICENSE).
