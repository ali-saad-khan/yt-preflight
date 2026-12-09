"""Metadata checks. Pure functions over a dict; no network, no files except the thumbnail."""
from __future__ import annotations

import os
import re
from datetime import datetime, timezone

from . import rules as R
from .model import Result

_HASHTAG = re.compile(r"(?<![\w#])#\w+", re.UNICODE)


def _tags(meta: dict) -> list[str]:
    t = meta.get("tags") or []
    if isinstance(t, str):
        t = [x.strip() for x in t.split(",")]
    return [x for x in t if x]


def _bool(v):
    if isinstance(v, str):
        return {"true": True, "yes": True, "false": False, "no": False}.get(v.strip().lower())
    return v if isinstance(v, bool) else None


def parse_time(s: str) -> datetime | None:
    try:
        d = datetime.fromisoformat(str(s).replace("Z", "+00:00"))
    except ValueError:
        return None
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


def tag_chars(tags: list[str]) -> int:
    """Approximate how YouTube counts the 500-character tag limit: characters, +2 quotes on multi-word tags, +1 per comma."""
    return sum(len(t) + (2 if " " in t else 0) for t in tags) + max(len(tags) - 1, 0)


def image_size(path: str) -> tuple[int, int] | None:
    """Width and height of a PNG or JPEG, read from the file header (no dependencies)."""
    import struct
    try:
        with open(path, "rb") as f:
            head = f.read(26)
            if head[:8] == b"\x89PNG\r\n\x1a\n":
                return struct.unpack(">II", head[16:24])
            if head[:2] == b"\xff\xd8":
                f.seek(2)
                while True:
                    b = f.read(1)
                    while b and b != b"\xff":
                        b = f.read(1)
                    while b == b"\xff":
                        b = f.read(1)
                    if not b:
                        return None
                    marker = b[0]
                    if 0xC0 <= marker <= 0xCF and marker not in (0xC4, 0xC8, 0xCC):
                        f.read(3)
                        h, w = struct.unpack(">HH", f.read(4))
                        return w, h
                    seg = struct.unpack(">H", f.read(2))[0]
                    f.seek(seg - 2, 1)
    except (OSError, struct.error):
        return None
    return None


def check_metadata(meta: dict, now: datetime | None = None, root: str | None = None) -> list[Result]:
    now = now or datetime.now(timezone.utc)
    out: list[Result] = []
    title = (meta.get("title") or "").strip()
    desc = meta.get("description") or ""
    tags = _tags(meta)

    # title
    if not title:
        out.append(Result("meta.title", "title present and within 100 characters", "fail", "no title", "Add a title.", 3))
    elif len(title) > R.TITLE_MAX:
        out.append(Result("meta.title", "title present and within 100 characters", "fail", f"{len(title)} characters (limit {R.TITLE_MAX})", "Shorten it.", 3))
    elif len(title) > R.TITLE_SOFT:
        out.append(Result("meta.title", "title present and within 100 characters", "warn", f"{len(title)} characters; search and mobile cut around {R.TITLE_SOFT}",
                          "Put the important words first.", 3))
    else:
        out.append(Result("meta.title", "title present and within 100 characters", "pass", f"{len(title)} characters", weight=3))
    bad = [c for c in "<>" if c in title]
    out.append(Result("meta.title_chars", "title has no < or >", "fail" if bad else "pass", "YouTube rejects angle brackets in titles" if bad else "", "Remove them.", 2))
    letters = [c for c in title if c.isalpha()]
    shout = len(letters) >= 8 and sum(c.isupper() for c in letters) / len(letters) > 0.7
    out.append(Result("meta.title_caps", "title is not mostly capitals", "warn" if shout else "pass", "mostly capital letters" if shout else "", "Use normal capitalisation."))

    # description
    n = len(desc.encode("utf-8"))
    if n > R.DESC_MAX_BYTES:
        out.append(Result("meta.description", "description within 5,000 bytes", "fail", f"{n} bytes", "Shorten it.", 2))
    elif len(desc.strip()) < R.DESC_MIN:
        out.append(Result("meta.description", "description within 5,000 bytes", "warn", f"only {len(desc.strip())} characters", "Say what the video is and add a credit line."))
    else:
        out.append(Result("meta.description", "description within 5,000 bytes", "pass", f"{n} bytes"))
    out.append(Result("meta.desc_chars", "description has no < or >", "fail" if ("<" in desc or ">" in desc) else "pass",
                      "angle brackets are not allowed" if ("<" in desc or ">" in desc) else "", "Remove them.", 2))
    nh = len(_HASHTAG.findall(title + " " + desc))
    out.append(Result("meta.hashtags", "15 hashtags or fewer", "warn" if nh > R.HASHTAG_LIMIT else "pass",
                      f"{nh} hashtags; above {R.HASHTAG_LIMIT} YouTube ignores all of them" if nh > R.HASHTAG_LIMIT else f"{nh} hashtags", "Keep three to five."))

    # tags
    tc = tag_chars(tags)
    if tc > R.TAGS_MAX_CHARS:
        out.append(Result("meta.tags", "tags within 500 characters", "fail", f"about {tc} characters", "Remove the weakest tags.", 2))
    elif not tags:
        out.append(Result("meta.tags", "tags within 500 characters", "warn", "no tags", "Add a few accurate tags."))
    else:
        out.append(Result("meta.tags", "tags within 500 characters", "pass", f"{len(tags)} tags, about {tc} characters"))
    lower = [t.lower() for t in tags]
    dup = sorted({t for t in lower if lower.count(t) > 1})
    out.append(Result("meta.tag_dupes", "no duplicate tags", "warn" if dup else "pass", ", ".join(dup)))

    # category, audience, synthetic
    cat = str(meta.get("category_id") or "")
    out.append(Result("meta.category", "category id is a standard one", "pass" if cat in R.CATEGORIES else "warn",
                      R.CATEGORIES.get(cat, f"{cat or 'none'} is not a standard category id"), "Use one of: " + ", ".join(f"{k} {v}" for k, v in R.CATEGORIES.items())))
    kids = _bool(meta.get("made_for_kids"))
    out.append(Result("meta.kids", "audience (made for kids) set explicitly", "pass" if kids is not None else "warn",
                      "" if kids is not None else "made_for_kids is not set", "YouTube requires you to say whether it is made for kids; set true or false.", 2))
    syn = _bool(meta.get("synthetic"))
    text = (title + " " + desc + " " + " ".join(tags)).lower()
    claims_ai = any(w in text for w in R.AI_WORDS)
    if syn is None:
        out.append(Result("meta.synthetic", "altered/synthetic content flag set and consistent", "warn", "synthetic is not set",
                          "Decide whether realistic content is altered or synthetic, and set true or false.", 2))
    elif claims_ai and not syn:
        out.append(Result("meta.synthetic", "altered/synthetic content flag set and consistent", "warn", "the text mentions AI but synthetic is false",
                          "Set synthetic true if the content is realistic and AI-made, or reword.", 2))
    else:
        out.append(Result("meta.synthetic", "altered/synthetic content flag set and consistent", "pass", f"synthetic={syn}", weight=2))

    # scheduling
    pa, privacy = meta.get("publish_at"), (meta.get("privacy") or "").lower()
    already = bool(meta.get("video_id")) or str(meta.get("status", "")).lower() == "uploaded"
    if pa:
        t = parse_time(pa)
        if already and t is not None:
            out.append(Result("meta.schedule", "scheduling is valid", "pass", f"already uploaded; publish time {pa}", weight=2))
        elif t is None:
            out.append(Result("meta.schedule", "scheduling is valid", "fail", f"publish_at {pa!r} is not an ISO timestamp", "Use e.g. 2026-12-20T12:00:00+05:00.", 2))
        elif t <= now:
            out.append(Result("meta.schedule", "scheduling is valid", "fail", f"publish_at {pa} is in the past", "Pick a future time.", 2))
        elif privacy and privacy != "private":
            out.append(Result("meta.schedule", "scheduling is valid", "fail", f"privacy is {privacy!r} but a publish time is set",
                              "Scheduled uploads must be private until the publish time.", 2))
        else:
            out.append(Result("meta.schedule", "scheduling is valid", "pass", f"publishes {pa}", weight=2))
    else:
        out.append(Result("meta.schedule", "scheduling is valid", "skip", "no publish_at"))

    # thumbnail
    th = meta.get("thumbnail_path")
    if th and root and not os.path.isabs(th):
        th = os.path.join(root, th)
    if th:
        if not os.path.exists(th):
            out.append(Result("meta.thumbnail", "thumbnail exists and is 2 MB or less", "fail", f"{th} not found", weight=1))
        else:
            sz = os.path.getsize(th)
            out.append(Result("meta.thumbnail", "thumbnail exists and is 2 MB or less", "fail" if sz > R.THUMB_MAX_BYTES else "pass", f"{sz // 1024} KB",
                              "Compress it under 2 MB." if sz > R.THUMB_MAX_BYTES else ""))
            dim = image_size(th)
            if dim:
                w, h = dim
                ok = w >= 1280 and abs(w / h - 16 / 9) < 0.02
                out.append(Result("meta.thumbnail_size", "thumbnail is 16:9 and at least 1280 wide", "pass" if ok else "warn", f"{w}x{h}",
                                  "" if ok else "Use 1280x720 (16:9) so it is not cropped or blurry."))
    return out
