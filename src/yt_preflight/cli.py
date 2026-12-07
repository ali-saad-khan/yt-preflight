"""Command line interface."""
from __future__ import annotations

import argparse
import sys

from . import __version__
from .core import load_items, preflight, preflight_batch
from .model import BatchReport
from .report import batch_json, batch_markdown, batch_text


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="yt-preflight", description="Pre-upload linter for YouTube videos and Shorts. Heuristics, not a policy guarantee.")
    ap.add_argument("video", nargs="?", help="video file to check")
    ap.add_argument("--title", default="")
    ap.add_argument("--description", default="")
    ap.add_argument("--tags", default="", help="comma separated")
    ap.add_argument("--category", dest="category_id", default="")
    ap.add_argument("--kids", choices=["yes", "no"], dest="made_for_kids", help="made for kids?")
    ap.add_argument("--synthetic", choices=["yes", "no"], help="realistic altered or synthetic content?")
    ap.add_argument("--privacy", default="")
    ap.add_argument("--publish-at", dest="publish_at", default="")
    ap.add_argument("--thumbnail", dest="thumbnail_path", default="")
    ap.add_argument("--kind", default="short", choices=["short", "long"])
    ap.add_argument("--queue", help="queue or list JSON file (or - for stdin) to check in bulk")
    ap.add_argument("--status", default="", help="with --queue: only items with these statuses, comma separated (e.g. draft,approved)")
    ap.add_argument("--root", help="resolve relative video and thumbnail paths against this folder")
    ap.add_argument("--no-files", action="store_true", help="skip video file checks (metadata only)")
    ap.add_argument("--show-pass", action="store_true")
    g = ap.add_mutually_exclusive_group()
    g.add_argument("--json", action="store_true")
    g.add_argument("--markdown", action="store_true")
    ap.add_argument("--strict", action="store_true", help="exit 1 on warnings too")
    ap.add_argument("--version", action="version", version=__version__)
    a = ap.parse_args(argv)
    if not (a.video or a.queue or a.title):
        ap.error("give a video file, --title, or --queue")
    batch = BatchReport()
    if a.queue:
        statuses = tuple(s for s in a.status.split(",") if s) or None
        items = load_items(a.queue, statuses)
        batch = preflight_batch(items, check_files=not a.no_files, root=a.root)
    if a.video or a.title:
        meta = {k: v for k, v in dict(title=a.title, description=a.description, tags=a.tags, category_id=a.category_id,
                                      made_for_kids=a.made_for_kids and a.made_for_kids == "yes",
                                      synthetic=a.synthetic and a.synthetic == "yes", privacy=a.privacy, publish_at=a.publish_at,
                                      thumbnail_path=a.thumbnail_path, kind=a.kind).items() if v not in ("", None)}
        if a.made_for_kids is None:
            meta.pop("made_for_kids", None)
        if a.synthetic is None:
            meta.pop("synthetic", None)
        batch.items.append(preflight(meta, a.video, check_files=not a.no_files, label=a.title or a.video or "", root=a.root))
    print(batch_json(batch) if a.json else batch_markdown(batch) if a.markdown else batch_text(batch, sys.stdout.isatty(), a.show_pass))
    return batch.exit_code(a.strict)


if __name__ == "__main__":
    sys.exit(main())
