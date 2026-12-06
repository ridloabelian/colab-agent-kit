#!/usr/bin/env python3
"""Submit, poll, wait for, and cancel ComfyUI API prompts asynchronously."""

from __future__ import annotations

import argparse
import json
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

DEFAULT_SERVER = "http://127.0.0.1:8188"
DEFAULT_STATE = Path("/content/comfy_job.json")


def http_json(url: str, payload: dict[str, Any] | None = None, timeout: int = 20, method: str | None = None) -> dict[str, Any]:
    data = None
    headers = {}
    if payload is not None:
        data = json.dumps(payload).encode("utf-8")
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        raw = resp.read().decode("utf-8")
        return json.loads(raw) if raw.strip() else {}


def resolve_prompt_and_server(args: argparse.Namespace) -> tuple[str, str]:
    prompt_id = getattr(args, "prompt_id", "") or ""
    server = args.server
    if not prompt_id:
        sp = Path(args.state_file)
        if not sp.is_file():
            raise FileNotFoundError(f"state file not found: {sp}")
        saved = json.loads(sp.read_text(encoding="utf-8"))
        prompt_id = saved["prompt_id"]
        server = saved.get("server", server)
    return prompt_id, server


def fetch_job_status(server: str, prompt_id: str) -> dict[str, Any]:
    queue = http_json(f"{server}/queue")
    running = [item[1] for item in queue.get("queue_running", []) if len(item) > 1]
    pending = [item[1] for item in queue.get("queue_pending", []) if len(item) > 1]

    if prompt_id in running:
        return {"prompt_id": prompt_id, "state": "running"}
    if prompt_id in pending:
        pos = pending.index(prompt_id) + 1
        return {"prompt_id": prompt_id, "state": "pending", "position": pos}

    history = http_json(f"{server}/history/{prompt_id}")
    entry = history.get(prompt_id)
    if entry:
        status_info = entry.get("status", {}) or {}
        status_str = str(status_info.get("status_str", ""))
        outputs = entry.get("outputs", {}) or {}
        files: list[dict[str, str]] = []
        for node_out in outputs.values():
            for kind in ("gifs", "videos", "images"):
                for item in node_out.get(kind, []) or []:
                    files.append(
                        {
                            "kind": kind,
                            "filename": item.get("filename", ""),
                            "subfolder": item.get("subfolder", ""),
                            "type": item.get("type", "output"),
                        }
                    )
        if status_str == "error" or ("completed" in status_info and not status_info.get("completed")):
            state = "error"
        else:
            state = "completed"
        result: dict[str, Any] = {
            "prompt_id": prompt_id,
            "state": state,
            "files": files,
        }
        if status_str:
            result["status_str"] = status_str
        return result

    return {"prompt_id": prompt_id, "state": "unknown"}


def cmd_submit(args: argparse.Namespace) -> int:
    wf_path = Path(args.workflow)
    if not wf_path.is_file():
        print(f"Error: workflow file not found: {wf_path}", file=sys.stderr)
        return 2
    prompt_graph = json.loads(wf_path.read_text(encoding="utf-8"))
    if isinstance(prompt_graph, dict) and "prompt" in prompt_graph and isinstance(prompt_graph["prompt"], dict):
        body = prompt_graph
    else:
        body = {"prompt": prompt_graph, "client_id": args.client_id}

    res = http_json(f"{args.server}/prompt", payload=body)
    prompt_id = res.get("prompt_id")
    if not prompt_id:
        print(f"Error: unexpected ComfyUI response: {res}", file=sys.stderr)
        return 1

    state = {
        "prompt_id": prompt_id,
        "server": args.server,
        "workflow": str(wf_path),
        "submitted_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    }
    state_path = Path(args.state_file)
    state_path.parent.mkdir(parents=True, exist_ok=True)
    state_path.write_text(json.dumps(state, indent=2), encoding="utf-8")
    print(json.dumps(state, indent=2))
    return 0


def cmd_status(args: argparse.Namespace) -> int:
    try:
        prompt_id, server = resolve_prompt_and_server(args)
    except FileNotFoundError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 2

    res = fetch_job_status(server, prompt_id)
    print(json.dumps(res, indent=2))
    return 1 if res["state"] in ("unknown", "error") else 0


def cmd_wait(args: argparse.Namespace) -> int:
    try:
        prompt_id, server = resolve_prompt_and_server(args)
    except FileNotFoundError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 2

    deadline = time.monotonic() + max(0.0, args.timeout)
    while True:
        res = fetch_job_status(server, prompt_id)
        state = res["state"]
        if state == "completed":
            print(json.dumps(res, indent=2))
            return 0
        if state == "error":
            print(json.dumps(res, indent=2))
            return 1
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            print(json.dumps({"prompt_id": prompt_id, "state": "timeout", "last_status": res}, indent=2))
            return 1
        time.sleep(min(max(0.0, args.interval), remaining))


def cmd_cancel(args: argparse.Namespace) -> int:
    try:
        prompt_id, server = resolve_prompt_and_server(args)
    except FileNotFoundError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 2

    http_json(f"{server}/interrupt", payload={})
    http_json(f"{server}/queue", payload={"delete": [prompt_id]})
    print(json.dumps({"prompt_id": prompt_id, "cancelled": True, "server": server}, indent=2))
    return 0


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Async ComfyUI API job submitter, poller, waiter & canceller.")
    parser.add_argument("--server", default=DEFAULT_SERVER, help="ComfyUI API base URL.")
    parser.add_argument("--state-file", default=str(DEFAULT_STATE), help="JSON state file storing last prompt_id.")
    sub = parser.add_subparsers(dest="command", required=True)

    p_sub = sub.add_parser("submit", help="Submit an exported ComfyUI API workflow JSON.")
    p_sub.add_argument("--workflow", required=True, help="Path to ComfyUI API-format JSON.")
    p_sub.add_argument("--client-id", default="colab-agent-kit", help="Client identifier.")

    p_stat = sub.add_parser("status", help="Check status of submitted job.")
    p_stat.add_argument("--prompt-id", default="", help="Override prompt_id instead of reading state file.")

    p_wait = sub.add_parser("wait", help="Poll until job completes, errors, or times out.")
    p_wait.add_argument("--prompt-id", default="", help="Override prompt_id instead of reading state file.")
    p_wait.add_argument("--interval", type=float, default=30.0, help="Seconds between polls (default: 30).")
    p_wait.add_argument("--timeout", type=float, default=3600.0, help="Max wait seconds (default: 3600).")

    p_cancel = sub.add_parser("cancel", help="Interrupt running prompt and remove queued prompt_id.")
    p_cancel.add_argument("--prompt-id", default="", help="Override prompt_id instead of reading state file.")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    try:
        if args.command == "submit":
            return cmd_submit(args)
        if args.command == "status":
            return cmd_status(args)
        if args.command == "wait":
            return cmd_wait(args)
        return cmd_cancel(args)
    except urllib.error.URLError as exc:
        print(f"Error connecting to ComfyUI server {args.server}: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
