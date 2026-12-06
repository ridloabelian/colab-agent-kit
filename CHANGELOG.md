# Changelog

All notable changes to `colab-agent-kit` are documented in this file.

## [0.2.0] - 2026-12-06

### Added
- **Emergency Kill-Switch (`scripts/stop-all.sh`):** Stops all Colab runtimes across the default config and all `.colab-sessions/*.sessions.json` state files, with `--clean-state` and `--dry-run`.
- **Workflow 3 End-to-End Launcher (`workflows/comfyui-minimax/run.sh`):** Full isolated deployment, input image upload, async submit + short-timeout polling, output download, and cleanup, plus `wait` and `cancel` subcommands in `run_background.py`.
- **Workflow 5 Implementation (`workflows/lora-finetune/`):** Zero-CU JSONL validator/splitter (`prepare_dataset.py`), QLoRA trainer (`train_lora.py`), isolated launcher (`run.sh`), and bilingual `README.md`.
- **Workflow 7 Implementation (`workflows/g4-llm-server/`):** Loopback-only vLLM server script (`serve_remote.sh`), `--fuse` + SSH tunnel launcher (`run.sh`), and bilingual `README.md`.
- **GitHub Actions CI (`.github/workflows/ci.yml`):** Automated `shellcheck` linting and `unittest` suite on push/PR.

### Changed & Fixed
- **`scripts/safety-fuse.sh`:** Auto-discovers `.colab-sessions/*.sessions.json` at trigger time, supports compound durations (`1h30m`, `2h15m30s`), and adds `--pid-file`, `--status`, and `--cancel`.
- **`scripts/snipe-gpu.sh`:** Fails fast on HTTP `401` / auth errors (exit `3`), adds `--stop-relay-on-acquire` to terminate fallback T4 upon primary GPU acquisition, and adds `--notify-cmd`.
- **`scripts/run-isolated.sh`:** Adds `--off-peak-only`, `--relay-t4`, repeatable `--upload` / `--download` specs, and relay cleanup on aborted runs.
- **`scripts/audit-notebook.py`:** Detects `userdata.get` Colab Secrets access, Discord/Telegram/Slack/curl POST exfiltration, unpinned `git+https` pip installs, and notebook metadata GPU/RAM requests (`H100`, `G4`, `A100`, `high-ram`).
- **`workflows/upscale-realesrgan/`:** Implemented GFPGAN face restoration in `upscale_video.py`, argument/FPS probing validation, safe multi-dot filename extension extraction, and shell-quoted remote args in `run.sh`.
- **`workflows/blender-fpv-render/`:** Added `--out` alias & testable `parse_overpass_elements()` in `build_city_scene.py`, camera existence validation + `--fps`/`--blender-dir` in `render_headless.py`, and `--relay-t4` cleanup hardening in `run.sh`.
- **`workflows/keyframe-bridge/`:** Replaced glob-based contact sheet building with explicit file inputs in `extract_keyframes.py`, added single-quote escaping + `--crf`/`--no-audio` in `stitch_segments.sh`.
- **`workflows/batch-whisper/`:** Added `--limit`, portable `mktemp -d`, and zero-CU pre-flight resumability skip when all `.srt` files already exist locally.

## [0.1.0] - Initial Release
- Core scripts (`check-env.sh`, `snipe-gpu.sh`, `safety-fuse.sh`, `run-isolated.sh`, `audit-notebook.py`), AI agent `SKILL.md`, workflows 1/2/3/4/6, bilingual EN/ID docs, and stdlib verification test suite.
