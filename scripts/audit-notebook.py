#!/usr/bin/env python3
"""Static pre-flight auditor for third-party / one-click Colab notebooks (.ipynb)."""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any

HIGH_RISK_PATTERNS: list[tuple[str, str]] = [
    (r"(curl|wget)[^|\n]*\|\s*(sudo\s+)?(ba)?sh\b", "Remote script piped directly into shell (curl/wget | sh)"),
    (r"\brm\s+-[a-zA-Z]*r[a-zA-Z]*f|\brm\s+-[a-zA-Z]*f[a-zA-Z]*r", "Recursive forced deletion (rm -rf)"),
    (r"\b(ngrok|cloudflared|localtunnel|lt\s+--port|bore\s+local|frpc)\b", "External tunnel / reverse proxy exposure"),
    (r"\b(eval|exec)\s*\(.*(base64|b64decode|zlib|marshal|urllib|requests)", "Dynamic code execution of decoded or remote payload"),
    (r"(base64\s+-d|base64\.b64decode)", "Base64 decoding inside notebook"),
    (r"(HF_TOKEN|GOOGLE_API_KEY|OPENAI_API_KEY|os\.environ)", "Environment variable / API token access"),
    (r"\buserdata\.get\s*\(|\bfrom\s+google\.colab\s+import\s+[^#\n]*userdata\b", "Colab Secrets (userdata) access"),
    (
        r"(discord(?:app)?\.com/api/webhooks|api\.telegram\.org/bot|hooks\.slack\.com|curl[^|\n]*\s(-d|--data(?:-raw|-binary|-urlencode)?|-F|--form|-T|--upload-file)\b)",
        "External webhook or HTTP POST data upload",
    ),
]

MEDIUM_RISK_PATTERNS: list[tuple[str, str]] = [
    (r"drive\.mount\s*\(", "Google Drive mount (verify notebook does not read/exfiltrate personal Drive files)"),
    (r"\b(H100|G4|A100|96GB|80GB|321B|70B|high-ram|high-mem)\b", "High-VRAM or expensive GPU / giant model reference"),
    (r"(huggingface\.co|civitai\.com|aria2c|gdown)", "Large external model download"),
    (r"pip3?\s+install\s+[^\n]*git\+https?://", "Unpinned Git URL pip install"),
    (r"(?i)\b(nsfw|deepfake|nude|undress)\b", "Potential policy/ToS sensitive keyword"),
]

INSTALL_PATTERNS: list[tuple[str, str]] = [
    (r"^[!%]?\s*pip3?\s+install\s+(.+)$", "pip"),
    (r"^[!%]?\s*apt(?:-get)?\s+install\s+(.+)$", "apt"),
    (r"^[!%]?\s*git\s+clone\s+(.+)$", "git"),
]


def _join_source(src: Any) -> str:
    if isinstance(src, list):
        return "".join(str(x) for x in src)
    return str(src or "")


def audit_notebook_data(nb: dict[str, Any], source_name: str = "<notebook>") -> dict[str, Any]:
    meta = nb.get("metadata", {}) or {}
    colab_meta = meta.get("colab", {}) or {}
    gpu_type = str(colab_meta.get("gpuType") or "")
    accelerator = str(meta.get("accelerator") or gpu_type or "unspecified")
    gpu_class = str(colab_meta.get("gpuClass") or "unspecified")
    machine_shape = str(colab_meta.get("machine_shape") or colab_meta.get("machineShape") or "standard")

    high_findings: list[dict[str, Any]] = []
    medium_findings: list[dict[str, Any]] = []
    installs: list[dict[str, Any]] = []

    meta_probe = " ".join(val for val in (accelerator, gpu_type, gpu_class, machine_shape) if val)
    if re.search(r"\b(H100|G4|A100)\b|high[-_]?ram|high[-_]?mem|\bhm\b", meta_probe, re.IGNORECASE):
        medium_findings.append(
            {
                "cell": -1,
                "category": "Notebook metadata requests expensive or restricted GPU/shape",
                "snippet": f"accelerator={accelerator}, gpu_class={gpu_class}, machine_shape={machine_shape}",
            }
        )

    cells = nb.get("cells", []) or []
    for idx, cell in enumerate(cells):
        ctype = cell.get("cell_type", "")
        text = _join_source(cell.get("source", ""))
        if not text.strip():
            continue

        if ctype == "code":
            for pattern, label in HIGH_RISK_PATTERNS:
                for m in re.finditer(pattern, text, re.IGNORECASE):
                    high_findings.append(
                        {"cell": idx, "category": label, "snippet": m.group(0).strip()[:160]}
                    )
            for pattern, label in MEDIUM_RISK_PATTERNS:
                for m in re.finditer(pattern, text, re.IGNORECASE):
                    medium_findings.append(
                        {"cell": idx, "category": label, "snippet": m.group(0).strip()[:160]}
                    )
            for line in text.splitlines():
                stripped = line.strip()
                for pattern, kind in INSTALL_PATTERNS:
                    m = re.match(pattern, stripped)
                    if m:
                        installs.append({"cell": idx, "kind": kind, "command": stripped[:180]})
        elif ctype == "markdown":
            for pattern, label in MEDIUM_RISK_PATTERNS:
                if "High-VRAM" in label:
                    for m in re.finditer(pattern, text, re.IGNORECASE):
                        medium_findings.append(
                            {"cell": idx, "category": label, "snippet": m.group(0).strip()[:160]}
                        )

    drive_used = any("Google Drive mount" in f["category"] for f in medium_findings)
    secret_or_exfil = any(
        any(kw in f["category"] for kw in ("API token", "userdata", "webhook", "External tunnel"))
        for f in high_findings
    )
    if drive_used and secret_or_exfil:
        high_findings.append(
            {
                "cell": -1,
                "category": "Combined Drive mount + secret/exfiltration access detected",
                "snippet": "Review cell network calls carefully before granting Drive access",
            }
        )

    risk_level = "HIGH" if high_findings else ("MEDIUM" if medium_findings else "LOW")
    return {
        "source": source_name,
        "total_cells": len(cells),
        "metadata": {
            "name": colab_meta.get("name", ""),
            "accelerator": accelerator,
            "gpu_class": gpu_class,
            "machine_shape": machine_shape,
        },
        "risk_level": risk_level,
        "high_findings": high_findings,
        "medium_findings": medium_findings,
        "installs": installs,
    }


def format_markdown(report: dict[str, Any]) -> str:
    m = report["metadata"]
    lines = [
        f"# Notebook Pre-Flight Audit: `{report['source']}`",
        "",
        f"- **Risk Level:** `{report['risk_level']}`",
        f"- **Total Cells:** {report['total_cells']}",
        f"- **Requested Accelerator:** `{m['accelerator']}` (GPU class: `{m['gpu_class']}`, shape: `{m['machine_shape']}`)",
        "",
        f"## High-Risk Signals ({len(report['high_findings'])})",
    ]
    if report["high_findings"]:
        for item in report["high_findings"]:
            lines.append(f"- Cell {item['cell']}: **{item['category']}** — `{item['snippet']}`")
    else:
        lines.append("- None detected.")

    lines.append("")
    lines.append(f"## Cost / Storage / Policy Signals ({len(report['medium_findings'])})")
    if report["medium_findings"]:
        for item in report["medium_findings"]:
            lines.append(f"- Cell {item['cell']}: {item['category']} — `{item['snippet']}`")
    else:
        lines.append("- None detected.")

    lines.append("")
    lines.append(f"## Package & Repo Installs ({len(report['installs'])})")
    if report["installs"]:
        for item in report["installs"][:30]:
            lines.append(f"- Cell {item['cell']} (`{item['kind']}`): `{item['command']}`")
        if len(report["installs"]) > 30:
            lines.append(f"- ... and {len(report['installs']) - 30} more")
    else:
        lines.append("- None detected.")
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Pre-flight safety & GPU cost auditor for Colab .ipynb notebooks.")
    parser.add_argument("notebook", help="Path to .ipynb file, or '-' to read JSON from stdin.")
    parser.add_argument("--format", choices=("markdown", "json"), default="markdown", help="Output format.")
    parser.add_argument("--strict", action="store_true", help="Exit with code 2 if any HIGH risk signal is found.")
    args = parser.parse_args(argv)

    if args.notebook == "-":
        raw = sys.stdin.read()
        source_name = "<stdin>"
    else:
        path = Path(args.notebook)
        if not path.is_file():
            print(f"Error: file not found: {path}", file=sys.stderr)
            return 1
        raw = path.read_text(encoding="utf-8")
        source_name = str(path)

    try:
        nb = json.loads(raw)
    except json.JSONDecodeError as exc:
        print(f"Error: invalid notebook JSON ({exc})", file=sys.stderr)
        return 1

    report = audit_notebook_data(nb, source_name=source_name)
    if args.format == "json":
        print(json.dumps(report, indent=2, ensure_ascii=False))
    else:
        print(format_markdown(report), end="")

    if args.strict and report["high_findings"]:
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
