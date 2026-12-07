"""Summary table generator for agent run logs."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from .runlog import load_logs

FIXED_STATUSES = {"fixed"}


def _fmt(v: Any, spec: str = "+.3f") -> str:
    return "-" if v is None else format(v, spec)


def rows(logs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    out = []
    for lg in logs:
        f = lg.get("final", {})
        base = lg["rounds"][0] if lg.get("rounds") else {}
        out.append({
            "design": lg["design"],
            "target_ns": lg["target_period"],
            "baseline_wns": f.get("baseline_wns", base.get("wns")),
            "baseline_tns": f.get("baseline_tns", base.get("tns")),
            "final_wns": f.get("wns"),
            "final_tns": f.get("tns"),
            "area_delta_pct": f.get("area_delta_pct"),
            "rounds": f.get("rounds_used", 0),
            "accepted": f.get("accepted", 0),
            "rejected": f.get("rejected", 0),
            "status": f.get("status", "unknown"),
            "changes": f.get("changes_from_baseline", {}),
        })
    return out


def markdown_table(logs: list[dict[str, Any]], show_changes: bool = True) -> str:
    rs = rows(logs)
    head = ["Design", "Target (ns)", "Baseline WNS", "Baseline TNS", "Final WNS", "Final TNS",
            "Area Δ", "Rounds (acc/rej)", "Result"]
    if show_changes:
        head.append("Accepted changes vs. baseline")
    lines = ["| " + " | ".join(head) + " |", "|" + "---|" * len(head)]
    for r in rs:
        cells = [
            r["design"], f"{r['target_ns']:g}", _fmt(r["baseline_wns"]), _fmt(r["baseline_tns"]),
            _fmt(r["final_wns"]), _fmt(r["final_tns"]),
            "-" if r["area_delta_pct"] is None else f"{r['area_delta_pct']:+.1f}%",
            f"{r['rounds']} ({r['accepted']}/{r['rejected']})", r["status"],
        ]
        if show_changes:
            cells.append(", ".join(f"{k}={v}" for k, v in r["changes"].items()) or "-")
        lines.append("| " + " | ".join(cells) + " |")
    fixed = sum(1 for r in rs if r["status"] in FIXED_STATUSES)
    failing = sum(1 for r in rs if r["status"] not in ("already_passing", "baseline_failed"))
    lines.append("")
    lines.append(f"**Fixed: {fixed} of {failing}** designs that failed timing with baseline settings "
                 f"({len(rs)} designs run).")
    return "\n".join(lines)


def csv_table(logs: list[dict[str, Any]]) -> str:
    keys = ["design", "target_ns", "baseline_wns", "baseline_tns", "final_wns", "final_tns",
            "area_delta_pct", "rounds", "accepted", "rejected", "status"]
    out = [",".join(keys)]
    for r in rows(logs):
        out.append(",".join("" if r[k] is None else str(r[k]) for k in keys))
    return "\n".join(out)


def summarize_dir(directory: str | Path, fmt: str = "md") -> str:
    logs = load_logs(directory)
    return csv_table(logs) if fmt == "csv" else markdown_table(logs)
