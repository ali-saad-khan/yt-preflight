"""Render reports."""
from __future__ import annotations

import json

from .model import BatchReport, ItemReport

_ICON = {"pass": "PASS", "warn": "WARN", "fail": "FAIL", "info": "INFO", "skip": "SKIP"}
_COLOR = {"pass": "32", "warn": "33", "fail": "31", "info": "36", "skip": "90"}
NOTE = "Heuristics from YouTube's published limits (checked 2026-12). A pass is not a guarantee, and this cannot detect copyrighted audio or footage."


def item_text(rep: ItemReport, color: bool = False, show_pass: bool = False) -> str:
    def c(s: str, code: str) -> str:
        return f"\033[{code}m{s}\033[0m" if color else s
    lines = [f"{rep.label}  [{rep.score}/100 {rep.grade}]"]
    for r in rep.results:
        if r.status == "pass" and not show_pass:
            continue
        lines.append(f"  {c(_ICON[r.status], _COLOR[r.status])}  {r.title}" + (f": {r.detail}" if r.detail else ""))
        if r.fix and r.status in ("warn", "fail"):
            lines.append(f"        fix: {r.fix}")
    return "\n".join(lines)


def batch_text(b: BatchReport, color: bool = False, show_pass: bool = False, limit: int = 40) -> str:
    out, shown = [], 0
    for i in b.items:
        if i.count("fail") or i.count("warn") or show_pass:
            if shown < limit:
                out.append(item_text(i, color, show_pass))
            shown += 1
    if shown > limit:
        out.append(f"... {shown - limit} more items with findings (use --json for all)")
    t = b.as_dict()["totals"]
    clean = sum(1 for i in b.items if not i.count("fail") and not i.count("warn"))
    out.append(f"\n{len(b.items)} items: {clean} clean, {t['fail']} fail and {t['warn']} warn findings in total")
    agg = b.by_check()
    if agg:
        out.append("most common findings:")
        for k, v in sorted(agg.items(), key=lambda kv: -(kv[1]['fail'] * 1000 + kv[1]['warn']))[:8]:
            out.append(f"  {k}: {v['fail']} fail, {v['warn']} warn")
    out.append(NOTE)
    return "\n".join(out)


def batch_markdown(b: BatchReport) -> str:
    lines = ["## yt-preflight", "", "| Item | Score | Findings |", "|---|---|---|"]
    for i in b.items:
        f = "; ".join(f"{r.status.upper()} {r.title}" + (f" ({r.detail})" if r.detail else "") for r in i.results if r.status in ("warn", "fail"))
        lines.append(f"| {i.label.replace('|', '/')} | {i.score} {i.grade} | {f.replace('|', '/') or 'clean'} |")
    return "\n".join(lines + ["", NOTE])


def batch_json(b: BatchReport) -> str:
    return json.dumps(b.as_dict(), indent=2, ensure_ascii=False)
