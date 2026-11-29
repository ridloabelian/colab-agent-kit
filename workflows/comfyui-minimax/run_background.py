#!/usr/bin/env python3
"""Submit and poll ComfyUI API prompts asynchronously without holding long Colab exec connections."""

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


def http_json(url: str, payload: dict[str, Any] | None = None, timeout: int = 20) -> dict[str, Any]:
    data = None
    headers = {}
    if payload is not None:
        data = json.dumps(payload).encode("utf-8")
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=headers)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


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
    prompt_id = args.prompt_id
    server = args.server
    if not prompt_id:
        sp = Path(args.state_file)
        if not sp.is_file():
            print(f"Error: state file not found: {sp}", file=sys.stderr)
            return 2
        saved = json.loads(sp.read_text(encoding="utf-8"))
        prompt_id = saved["prompt_id"]
        server = saved.get("server", server)

    queue = http_json(f"{server}/queue")
    running = [item[1] for item in queue.get("queue_running", []) if len(item) > 1]
    pending = [item[1] for item in queue.get("queue_pending", []) if len(item) > 1]

    if prompt_id in running:
        print(json.dumps({"prompt_id": prompt_id, "state": "running"}))
        return 0
    if prompt_id in pending:
        pos = pending.index(prompt_id) + 1
        print(json.dumps({"prompt_id": prompt_id, "state": "pending", "position": pos}))
        return 0

    history = http_json(f"{server}/history/{prompt_id}")
    entry = history.get(prompt_id)
    if entry:
        status_info = entry.get("status", {})
        outputs = entry.get("outputs", {})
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
        print(
            json.dumps(
                {
                    "prompt_id": prompt_id,
                    "state": "completed" if status_info.get("completed", True) else status_info.get("status_str", "done"),
                    "files": files,
                },
                indent=2,
            )
        )
        return 0

    print(json.dumps({"prompt_id": prompt_id, "state": "unknown"}))
    return 1


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Async ComfyUI API job submitter & status poller.")
    parser.add_argument("--server", default=DEFAULT_SERVER, help="ComfyUI API base URL.")
    parser.add_argument("--state-file", default=str(DEFAULT_STATE), help="JSON state file storing last prompt_id.")
    sub = parser.add_subparsers(dest="command", required=True)

    p_sub = sub.add_parser("submit", help="Submit an exported ComfyUI API workflow JSON.")
    p_sub.add_argument("--workflow", required=True, help="Path to ComfyUI API-format JSON.")
    p_sub.add_argument("--client-id", default="colab-agent-kit", help="Client identifier.")

    p_stat = sub.add_parser("status", help="Check status of submitted job.")
    p_stat.add_argument("--prompt-id", default="", help="Override prompt_id instead of reading state file.")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    try:
        if args.command == "submit":
            return cmd_submit(args)
        return cmd_status(args)
    except urllib.error.URLError as exc:
        print(f"Error connecting to ComfyUI server {args.server}: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
