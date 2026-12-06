# Workflow 7: Private 96GB LLM API Endpoint on G4 (`g4-llm-server`)

> [Bahasa Indonesia](#panduan-bahasa-indonesia)

Provision a scarce **Colab G4 (96GB VRAM)** runtime (or A100/L4 for smaller weights), launch a loopback-only (`127.0.0.1`) OpenAI-compatible **vLLM** server, protect Compute Units with an optional `--fuse` watchdog, and expose the API to your local machine strictly through an encrypted **`colab ssh` tunnel** (zero public ngrok/cloudflared exposure).

## Quick Start

```bash
# Snipe G4 off-peak, arm a 2-hour safety fuse, start vLLM, and open localhost:8000 tunnel
./workflows/g4-llm-server/run.sh \
  --model Qwen/Qwen2.5-Coder-32B-Instruct-AWQ \
  --gpu G4,A100 \
  --off-peak-only \
  --fuse 2h \
  --tunnel \
  --export-log ./logs/g4-llm.ipynb
```

Once connected, point your coding agent or SDK to:
* `OPENAI_BASE_URL=http://127.0.0.1:8000/v1`
* `OPENAI_API_KEY=colab-local`

## Cost & Security Practices

1. **Watch G4 burn rate (~10 CU/hr):** A 200-CU monthly Google AI Pro allocation covers ~20 hours of G4 time. Always pass `--fuse 2h` (or run `./scripts/safety-fuse.sh`) before long coding sessions.
2. **Loopback-only binding:** `serve_remote.sh` binds exclusively to `127.0.0.1` inside the VM—never `0.0.0.0` or external reverse tunnels—so only your authenticated `colab ssh` tunnel can reach `/v1/chat/completions`.
3. **Anti-burn default:** Without `--tunnel` or `--keep`, `run.sh` tears down the VM immediately after verifying `/v1/models`. With `--tunnel`, pressing `Ctrl+C` closes the tunnel and automatically stops the VM unless `--keep` is explicitly passed.

---

## Panduan Bahasa Indonesia

Workflow ini menyewa **Colab G4 (96GB VRAM)** (atau A100/L4 untuk model lebih kecil), menjalankan server **vLLM** kompatibel OpenAI khusus pada loopback (`127.0.0.1`), memasang sekring `--fuse`, lalu meneruskan port secara aman ke laptop lokal lewat **`colab ssh`** tanpa mengekspos endpoint ke internet publik.

### Contoh Pemakaian
```bash
./workflows/g4-llm-server/run.sh \
  --model Qwen/Qwen2.5-Coder-32B-Instruct-AWQ \
  --gpu G4,A100 \
  --off-peak-only \
  --fuse 2h \
  --tunnel \
  --export-log ./logs/g4-llm.ipynb
```
Arahkan agent coding lokal ke `http://127.0.0.1:8000/v1`. Saat kamu menekan `Ctrl+C`, VM otomatis dimatikan agar tidak menyedot ~10 CU/jam secara diam-diam.
