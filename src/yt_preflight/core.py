"""Run the checks on one item or a batch."""
from __future__ import annotations

import json
import os
import sys
from collections import Counter
from datetime import datetime

from .metadata import check_metadata
from .model import BatchReport, ItemReport, Result
from .video import check_video


def kind_of(meta: dict) -> str:
    return "short" if str(meta.get("kind", "short")).lower() in ("short", "shorts") else "long"


def preflight(meta: dict, video_path: str | None = None, *, check_files: bool = True, now: datetime | None = None, label: str = "", root: str | None = None) -> ItemReport:
    rep = ItemReport(label or meta.get("title") or video_path or "(untitled)")
    rep.results += check_metadata(meta, now, root)
    vp = video_path or meta.get("video_path")
    if vp and root and not os.path.isabs(vp):
        vp = os.path.join(root, vp)
    if vp and check_files:
        if os.path.exists(os.path.expanduser(vp)):
            rep.results += check_video(vp, kind_of(meta))
        else:
            rep.results.append(Result("video.readable", "video file readable", "skip", f"{vp} not on this machine"))
    return rep


def load_items(path: str, statuses: tuple[str, ...] | None = None) -> list[dict]:
    """A queue file ({"items": [...]}) or a plain JSON list of metadata dicts; '-' reads stdin."""
    data = json.load(sys.stdin if path == "-" else open(path, encoding="utf-8"))
    items = data.get("items", []) if isinstance(data, dict) else list(data)
    if statuses:
        items = [i for i in items if i.get("status") in statuses]
    return items


def preflight_batch(items: list[dict], *, check_files: bool = True, now: datetime | None = None, root: str | None = None) -> BatchReport:
    batch = BatchReport()
    items = [i for i in items if str(i.get("status", "")).lower() != "deleted"]      # deleted items are not uploads
    titles = Counter((i.get("title") or "").strip().lower() for i in items)
    for it in items:
        r = preflight(it, check_files=check_files, now=now, label=f"{it.get('id', '')} {it.get('title', '')}".strip(), root=root)
        t = (it.get("title") or "").strip().lower()
        if t and titles[t] > 1:
            r.results.append(Result("batch.duplicate_title", "title is unique in this batch", "warn", f"{titles[t]} items share this title",
                                    "Vary titles; identical titles look repetitive and hurt search."))
        batch.items.append(r)
    return batch
