# Workflow 2: Cloud Blender 3D FPV City Render + AI Restyling (`blender-fpv-render`)

> [Bahasa Indonesia](#panduan-bahasa-indonesia)

**“Blender controls the camera motion; AI controls photorealism; Colab supplies the GPU.”**

Instead of hoping a text-to-video model keeps skyscrapers and landmarks geometrically stable across a long drone shot, build a lightweight real-world city block in Blender from **OpenStreetMap** buildings, render dramatic **FPV camera trajectories** headlessly on a Colab **L4**, and restyle the 720p rough render into photorealistic night footage using **Gemini Omni** video-to-video (using Google AI Studio credits—**0 Colab Compute Units**).

## Pipeline Steps

1. **Inspect OSM building data locally (0 CU):**
   ```bash
   python3 workflows/blender-fpv-render/build_city_scene.py \
     --fetch-only \
     --bbox 22.278,114.155,22.295,114.185 \
     --out ./outputs/osm_buildings.json
   ```
   Check the height/levels coverage printed by the script before moving on.
2. **Generate Blender scene + 4 FPV cameras locally (or on Colab):**
   ```bash
   blender --background --python workflows/blender-fpv-render/build_city_scene.py -- \
     --osm-json ./outputs/osm_buildings.json \
     --blend-out ./outputs/city_scene.blend
   ```
   Included camera rigs: 16mm ultra-wide lens, 20–28° banking roll keyframes, street-skimming dives, and Cycles motion blur.
3. **Headless GPU render on Colab (L4 strongly preferred over T4):**
   ```bash
   ./workflows/blender-fpv-render/run.sh \
     --blend ./outputs/city_scene.blend \
     --output-dir ./outputs/blender_renders \
     --camera FPV_StreetNeon \
     --relay-t4 \
     --export-log ./logs/blender.ipynb
   ```
4. **Restyle in Gemini Omni / Google AI Studio:** Feed each 720p rough MP4 into Gemini Omni video-to-video to preserve exact camera trajectories while rendering realistic neon, water reflections, and atmospheric haze.

## Pitfalls & Benchmarks

* **Never render heavy Cycles shots on T4 if L4 is available:** In real benchmarks for a 144-frame city shot, T4 took ~60 min (**1.24 CU**) while L4 took ~10 min (**0.40 CU**)—making L4 **3× cheaper in total CU** despite its higher hourly rate.
* **OSM vs Japan PLATEAU:** OpenStreetMap outside Japan often lacks exact heights on many buildings (e.g. only ~5–10% explicit height, ~50% floor counts). Keep shots medium/wide so AI fills facade details naturally rather than scraping directly against flat untextured box walls.
* **Camera energy matters:** Flat straight-line paths still look like CCTV after AI restyling. Always use ultra-wide lenses (~16mm), banking turns (20–28°), altitude dives, and motion blur.

---

## Panduan Bahasa Indonesia

Konsep utama workflow ini adalah **“Blender mengatur pergerakan kamera, AI mengatur tekstur realistis, Colab menyuplai GPU.”**

### Alur Kerja
1. **Ambil & cek data bangunan OpenStreetMap secara lokal** dengan `--fetch-only` untuk melihat persentase gedung yang punya data tinggi/lantai.
2. **Bangun scene Blender (`.blend`)** berisi gedung ekstrusi, material jendela malam bercahaya, serta 4 jalur kamera drone FPV (lensa ultra-wide 16mm, kemiringan *banking* 20–28°, dan *motion blur*).
3. **Render 720p headless di Colab L4** via `./workflows/blender-fpv-render/run.sh` (otomatis cek 1 frame verifikasi sebelum render penuh).
4. **Ubah menjadi rekaman sinematik nyata** lewat *video-to-video* di Gemini Omni / Google AI Studio (memakai kredit AI Studio, tidak memotong CU Colab).

### Catatan Penting
* **Hindari T4 untuk render Cycles berat:** Untuk 144 frame, T4 memakan ~1 jam (**1.24 CU**), sedangkan L4 hanya ~10 menit (**0.40 CU**) sehingga L4 jauh lebih murah secara total.
* Gunakan `--relay-t4` bila L4 sedang sulit didapat: frame ringan mulai berjalan di T4 sambil skrip mengantre L4 di latar belakang.
