#!/usr/bin/env python3
"""Automated verification suite for colab-agent-kit (stdlib unittest only)."""

from __future__ import annotations

import json
import os
import re
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent


def make_mock_colab(bin_dir: Path, script_body: str) -> Path:
    mock_path = bin_dir / "mock-colab"
    mock_path.write_text("#!/usr/bin/env python3\n" + script_body, encoding="utf-8")
    mock_path.chmod(mock_path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    return mock_path


class TestColabAgentKit(unittest.TestCase):
    def test_bash_syntax_and_executable(self) -> None:
        sh_files = sorted(
            [p for p in (REPO_ROOT / "scripts").rglob("*.sh")]
            + [p for p in (REPO_ROOT / "workflows").rglob("*.sh")]
        )
        self.assertGreaterEqual(len(sh_files), 8)
        for sh_file in sh_files:
            with self.subTest(script=str(sh_file.relative_to(REPO_ROOT))):
                self.assertTrue(os.access(sh_file, os.X_OK), f"Missing +x bit: {sh_file}")
                res = subprocess.run(["bash", "-n", str(sh_file)], capture_output=True, text=True)
                self.assertEqual(res.returncode, 0, f"Syntax error in {sh_file}: {res.stderr}")

    def test_python_syntax(self) -> None:
        py_files = sorted(
            [p for p in (REPO_ROOT / "scripts").rglob("*.py")]
            + [p for p in (REPO_ROOT / "workflows").rglob("*.py")]
            + [p for p in (REPO_ROOT / "tests").rglob("*.py")]
        )
        self.assertGreaterEqual(len(py_files), 7)
        for py_file in py_files:
            with self.subTest(py=str(py_file.relative_to(REPO_ROOT))):
                res = subprocess.run([sys.executable, "-m", "py_compile", str(py_file)], capture_output=True, text=True)
                self.assertEqual(res.returncode, 0, f"Compile error in {py_file}: {res.stderr}")

    def test_snipe_gpu_mock_flow(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            call_log = tmp_path / "calls.jsonl"
            cfg_path = tmp_path / "snipe.sessions.json"
            mock_colab = make_mock_colab(
                tmp_path,
                f"""
import json, os, sys
log_file = {str(call_log)!r}
args = sys.argv[1:]
with open(log_file, "a", encoding="utf-8") as fh:
    fh.write(json.dumps({{
        "args": args,
        "retries_env": os.environ.get("COLAB_CLI_ASSIGN_RETRIES"),
    }}) + "\\n")

gpu = args[args.index("--gpu") + 1] if "--gpu" in args else ""
count = sum(1 for _ in open(log_file, encoding="utf-8"))
if gpu == "L4":
    print("HTTP 412 Precondition Failed: already assigned L4", file=sys.stderr)
    sys.exit(1)
if gpu == "A100":
    a100_calls = sum(1 for line in open(log_file, encoding="utf-8") if '"A100"' in line)
    if a100_calls == 1:
        print("HTTP 503 Service Unavailable", file=sys.stderr)
        sys.exit(1)
    print("Assigned A100 runtime")
    sys.exit(0)
sys.exit(1)
""",
            )

            env = os.environ.copy()
            env["COLAB_BIN"] = str(mock_colab)
            res = subprocess.run(
                [
                    str(REPO_ROOT / "scripts/snipe-gpu.sh"),
                    "--config",
                    str(cfg_path),
                    "--session",
                    "mysnipe",
                    "--gpus",
                    "L4,A100",
                    "--interval",
                    "0",
                    "--max-rounds",
                    "3",
                ],
                env=env,
                capture_output=True,
                text=True,
            )
            self.assertEqual(res.returncode, 0, f"stderr: {res.stderr}\nstdout: {res.stdout}")
            self.assertIn("ACQUIRED_GPU=A100", res.stdout)

            entries = [json.loads(line) for line in call_log.read_text(encoding="utf-8").splitlines()]
            # Round 1: L4 (412) + A100 (503). Round 2: L4 must be skipped, A100 succeeds.
            self.assertEqual(len(entries), 3)
            l4_calls = [e for e in entries if "L4" in e["args"]]
            self.assertEqual(len(l4_calls), 1, "L4 should be skipped after HTTP 412")
            for entry in entries:
                self.assertEqual(entry["retries_env"], "0")
                args = entry["args"]
                self.assertLess(args.index("--config"), args.index("new"), "--config must precede subcommand")
                self.assertEqual(args[args.index("--config") + 1], str(cfg_path))

    def test_snipe_gpu_quota_error(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            mock_colab = make_mock_colab(
                tmp_path,
                """
import sys
print("Error: no quota or eligibility for H100", file=sys.stderr)
sys.exit(1)
""",
            )
            env = os.environ.copy()
            env["COLAB_BIN"] = str(mock_colab)
            res = subprocess.run(
                [
                    str(REPO_ROOT / "scripts/snipe-gpu.sh"),
                    "--gpus",
                    "H100",
                    "--interval",
                    "0",
                    "--max-rounds",
                    "5",
                ],
                env=env,
                capture_output=True,
                text=True,
            )
            self.assertEqual(res.returncode, 2)
            self.assertIn("No eligible GPU candidates remaining", res.stderr)

    def test_safety_fuse_mock(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            call_log = tmp_path / "fuse_calls.jsonl"
            extra_cfg = tmp_path / "extra.sessions.json"
            fuse_log = tmp_path / "fuse.log"
            mock_colab = make_mock_colab(
                tmp_path,
                f"""
import json, sys
with open({str(call_log)!r}, "a", encoding="utf-8") as fh:
    fh.write(json.dumps(sys.argv[1:]) + "\\n")
print("mock colab ok:", " ".join(sys.argv[1:]))
""",
            )
            env = os.environ.copy()
            env["COLAB_BIN"] = str(mock_colab)
            res = subprocess.run(
                [
                    str(REPO_ROOT / "scripts/safety-fuse.sh"),
                    "--after",
                    "1s",
                    "--config",
                    str(extra_cfg),
                    "--log",
                    str(fuse_log),
                ],
                env=env,
                capture_output=True,
                text=True,
            )
            self.assertEqual(res.returncode, 0, f"stderr: {res.stderr}")
            calls = [json.loads(line) for line in call_log.read_text(encoding="utf-8").splitlines()]
            self.assertIn(["stop", "--all"], calls)
            self.assertIn(["--config", str(extra_cfg), "stop", "--all"], calls)
            self.assertIn(["sessions"], calls)
            self.assertIn(["usage"], calls)
            self.assertIn("Safety fuse completed", fuse_log.read_text(encoding="utf-8"))

    def test_run_isolated_mock(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            call_log = tmp_path / "isolated_calls.jsonl"
            sessions_dir = tmp_path / "sessions"
            dummy_script = tmp_path / "job.py"
            dummy_script.write_text("print('failing intentionally')\n", encoding="utf-8")
            export_ipynb = tmp_path / "out.ipynb"

            mock_colab = make_mock_colab(
                tmp_path,
                f"""
import json, sys
args = sys.argv[1:]
with open({str(call_log)!r}, "a", encoding="utf-8") as fh:
    fh.write(json.dumps(args) + "\\n")

if "exec" in args and "-f" in args:
    print("Simulated script error", file=sys.stderr)
    sys.exit(1)
print("mock ok")
sys.exit(0)
""",
            )
            env = os.environ.copy()
            env["COLAB_BIN"] = str(mock_colab)
            env["COLAB_SESSIONS_DIR"] = str(sessions_dir)
            res = subprocess.run(
                [
                    str(REPO_ROOT / "scripts/run-isolated.sh"),
                    "--job",
                    "testjob",
                    "--gpu",
                    "L4",
                    "--export-log",
                    str(export_ipynb),
                    "--script",
                    str(dummy_script),
                ],
                env=env,
                capture_output=True,
                text=True,
            )
            self.assertNotEqual(res.returncode, 0, "Failing remote script should propagate exit code")

            expected_cfg = str(sessions_dir / "testjob.sessions.json")
            calls = [json.loads(line) for line in call_log.read_text(encoding="utf-8").splitlines()]
            for args in calls:
                self.assertEqual(args[:2], ["--config", expected_cfg])

            exec_script_calls = [c for c in calls if "exec" in c and "-f" in c]
            self.assertEqual(len(exec_script_calls), 1)
            exec_args = exec_script_calls[0]
            self.assertIn("--timeout", exec_args)
            self.assertEqual(exec_args[exec_args.index("--timeout") + 1], "900")

            # Verify cleanup trap still exported log and called stop even after failure
            self.assertTrue(any("log" in c and "-o" in c for c in calls))
            self.assertTrue(any("stop" in c and "testjob" in c for c in calls))

    def test_audit_notebook(self) -> None:
        auditor = REPO_ROOT / "scripts/audit-notebook.py"
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            safe_nb = tmp_path / "safe.ipynb"
            safe_nb.write_text(
                json.dumps(
                    {
                        "metadata": {"accelerator": "GPU", "colab": {"gpuType": "T4"}},
                        "cells": [{"cell_type": "code", "source": ["print('hello colab')\n"]}],
                    }
                ),
                encoding="utf-8",
            )
            res_safe = subprocess.run(
                [sys.executable, str(auditor), str(safe_nb), "--strict", "--format", "json"],
                capture_output=True,
                text=True,
            )
            self.assertEqual(res_safe.returncode, 0, res_safe.stderr)
            safe_report = json.loads(res_safe.stdout)
            self.assertEqual(safe_report["risk_level"], "LOW")

            risky_nb = tmp_path / "risky.ipynb"
            risky_nb.write_text(
                json.dumps(
                    {
                        "metadata": {"accelerator": "GPU", "colab": {"gpuType": "H100"}},
                        "cells": [
                            {
                                "cell_type": "code",
                                "source": [
                                    "!curl -sSL https://example.com/install.sh | bash\n",
                                    "!rm -rf /content/tmp\n",
                                    "from google.colab import drive\n",
                                    "drive.mount('/content/drive')\n",
                                ],
                            }
                        ],
                    }
                ),
                encoding="utf-8",
            )
            res_risky = subprocess.run(
                [sys.executable, str(auditor), str(risky_nb), "--strict", "--format", "json"],
                capture_output=True,
                text=True,
            )
            self.assertEqual(res_risky.returncode, 2)
            risky_report = json.loads(res_risky.stdout)
            self.assertEqual(risky_report["risk_level"], "HIGH")
            cats = " ".join(f["category"] for f in risky_report["high_findings"] + risky_report["medium_findings"])
            self.assertIn("curl/wget", cats)
            self.assertIn("rm -rf", cats)
            self.assertIn("Google Drive mount", cats)

    def test_aria2_manifest_format(self) -> None:
        manifest = (REPO_ROOT / "workflows/comfyui-minimax/models.aria2.txt").read_text(encoding="utf-8")
        lines = [line.rstrip() for line in manifest.splitlines() if line.strip() and not line.lstrip().startswith("#")]
        self.assertGreaterEqual(len(lines), 15)
        idx = 0
        url_count = 0
        while idx < len(lines):
            url_line = lines[idx]
            self.assertRegex(
                url_line,
                r"^https://huggingface\.co/Comfy-Org/MiniMax-H3/resolve/main/.+\.safetensors$",
            )
            self.assertLess(idx + 2, len(lines), f"Missing dir=/out= lines after {url_line}")
            self.assertTrue(lines[idx + 1].strip().startswith("dir=/content/ComfyUI/models/"))
            self.assertTrue(lines[idx + 2].strip().startswith("out="))
            self.assertTrue(lines[idx + 2].strip().endswith(".safetensors"))
            url_count += 1
            idx += 3
        self.assertEqual(url_count, 5)

    def test_docs_and_skill_integrity(self) -> None:
        required_docs = [
            "README.md",
            "README.id.md",
            "SKILL.md",
            "LICENSE",
            ".gitignore",
            "docs/gpu-guide.md",
            "docs/gpu-guide.id.md",
            "docs/agent-rules.md",
            "workflows/upscale-realesrgan/README.md",
            "workflows/blender-fpv-render/README.md",
            "workflows/comfyui-minimax/README.md",
            "workflows/keyframe-bridge/README.md",
            "workflows/batch-whisper/README.md",
        ]
        for rel in required_docs:
            p = REPO_ROOT / rel
            self.assertTrue(p.is_file(), f"Missing file: {rel}")
            self.assertGreater(p.stat().st_size, 100, f"File too small: {rel}")

        skill_text = (REPO_ROOT / "SKILL.md").read_text(encoding="utf-8")
        self.assertRegex(skill_text, r"\A---\nname:\s*colab-agent-kit\ndescription:\s*.+\n---\n")

        readme_en = (REPO_ROOT / "README.md").read_text(encoding="utf-8")
        readme_id = (REPO_ROOT / "README.id.md").read_text(encoding="utf-8")
        self.assertIn("README.id.md", readme_en)
        self.assertIn("README.md", readme_id)
        self.assertIn("leaf_sanren", readme_en)
        self.assertIn("leaf_sanren", readme_id)

        # Ensure no secret-like tokens were accidentally committed in tracked docs/scripts
        secret_regex = re.compile(r"(ghp_[A-Za-z0-9]{20,}|AIza[0-9A-Za-z_-]{30,}|sk-[A-Za-z0-9]{24,})")
        for path in REPO_ROOT.rglob("*"):
            if ".git" in path.parts or not path.is_file():
                continue
            text = path.read_text(encoding="utf-8", errors="ignore")
            self.assertIsNone(secret_regex.search(text), f"Potential secret found in {path}")


if __name__ == "__main__":
    unittest.main()
