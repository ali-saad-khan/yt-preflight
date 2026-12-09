"""Live, READ-ONLY audit of what YouTube actually holds for a channel, compared with your queue.

Pure core (`audit_videos`) works on API-shaped dicts; the fetch layer imports the Google libraries lazily
(`pip install "yt-preflight[youtube]"`) and only calls channels.list, playlistItems.list and videos.list."""
from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from datetime import datetime, timezone

from .metadata import check_metadata, parse_time
from .model import BatchReport, ItemReport, Result

SYNTHETIC_NOTE = ("The synthetic / altered-content flag is not returned by the YouTube API when reading, so it cannot be audited here. "
                  "Check it in YouTube Studio (video > Show more > Altered content).")


def video_to_meta(v: dict) -> dict:
    sn, st = v.get("snippet", {}), v.get("status", {})
    return {"title": sn.get("title", ""), "description": sn.get("description", ""), "tags": sn.get("tags", []),
            "category_id": sn.get("categoryId", ""), "made_for_kids": st.get("selfDeclaredMadeForKids"),
            "privacy": st.get("privacyStatus", ""), "publish_at": st.get("publishAt"), "status": "uploaded", "video_id": v.get("id")}


def audit_videos(videos: list[dict], queue_items: list[dict] | None = None, now: datetime | None = None) -> BatchReport:
    now = now or datetime.now(timezone.utc)
    q = {i["video_id"]: i for i in (queue_items or []) if i.get("video_id")}
    titles = Counter((v.get("snippet", {}).get("title") or "").strip().lower() for v in videos)
    batch = BatchReport()
    for v in videos:
        sn, st = v.get("snippet", {}), v.get("status", {})
        meta = video_to_meta(v)
        rep = ItemReport(f"{v.get('id', '')} {sn.get('title', '')}".strip())
        # the 0.1 metadata rules, minus the flag the API cannot show
        rep.results += [r for r in check_metadata(meta, now) if r.id not in ("meta.synthetic", "meta.schedule")]
        up = st.get("uploadStatus")
        rep.results.append(Result("live.processing", "processed by YouTube", "pass" if up == "processed" else "fail", f"uploadStatus={up}",
                                  "Check YouTube Studio; re-upload if it stays stuck or failed.", 3))
        why = st.get("rejectionReason") or st.get("failureReason")
        if why:
            rep.results.append(Result("live.rejected", "not rejected or failed", "fail", str(why), "Fix the cause and upload again.", 3))
        pa, privacy = st.get("publishAt"), st.get("privacyStatus")
        t = parse_time(pa) if pa else None
        if privacy == "private" and not pa:
            rep.results.append(Result("live.schedule", "private videos have a publish time", "fail", "private with no publish time, so it will never go out",
                                      "Schedule it, make it public, or delete it.", 2))
        elif privacy == "private" and t and t <= now:
            rep.results.append(Result("live.schedule", "scheduled time has not passed", "fail", f"publishAt {pa} has passed but it is still private",
                                      "Reschedule it or make it public.", 2))
        else:
            rep.results.append(Result("live.schedule", "private videos have a publish time", "pass", f"{privacy}" + (f", publishes {pa}" if pa else ""), weight=2))
        title = (sn.get("title") or "").strip().lower()
        if title and titles[title] > 1:
            rep.results.append(Result("live.duplicate_title", "title is unique on the channel", "warn", f"{titles[title]} videos share it", "Vary the titles."))
        qi = q.get(v.get("id"))
        if qi is not None:
            drift = []
            if (qi.get("title") or "").strip() != (sn.get("title") or "").strip():
                drift.append("title")
            if qi.get("privacy") and qi.get("privacy") != privacy and privacy != "public":
                drift.append(f"privacy (queue {qi.get('privacy')}, YouTube {privacy})")
            qpa = parse_time(qi["publish_at"]) if qi.get("publish_at") else None
            if qpa and t and qpa != t:
                drift.append(f"publish time (queue {qi['publish_at']}, YouTube {pa})")
            rep.results.append(Result("live.drift", "matches the queue", "warn" if drift else "pass", ", ".join(drift),
                                      "Update the queue or the video so they agree."))
        batch.items.append(rep)
    # queue items recorded as uploaded that this channel does not hold: wrong channel, deleted, or never really uploaded
    have = {v.get("id") for v in videos}
    gone = [i for i in (queue_items or []) if i.get("video_id") and str(i.get("status", "")).lower() == "uploaded" and i["video_id"] not in have]
    if gone:
        first = ", ".join(f"{i['video_id']} ({(i.get('publish_at') or '')[:10]})" for i in sorted(gone, key=lambda i: i.get("publish_at") or "")[:3])
        rep = ItemReport(f"queue vs channel: {len(gone)} uploaded items not on this channel")
        rep.results.append(Result("live.queue_missing", "every queue item marked uploaded is on this channel", "fail",
                                  f"{len(gone)} items are marked uploaded but this channel does not hold them, e.g. {first}",
                                  "They were deleted, or uploaded to a different channel or account (check the channel switcher in YouTube Studio). "
                                  "Run with --probe to tell the two apart. Scheduled videos on another channel will publish THERE.", 3))
        batch.items.append(rep)
    return batch


def probe_exists(video_id: str, opener=None, timeout: float = 15.0) -> str:
    """Public, no-login check: 'exists' (public or private: oEmbed answers 200, 401 or 403), 'gone' (404) or 'unknown'."""
    import urllib.error
    import urllib.request
    url = f"https://www.youtube.com/oembed?url=https://www.youtube.com/watch?v={video_id}&format=json"
    try:
        code = (opener or (lambda u: urllib.request.urlopen(u, timeout=timeout).status))(url)
    except urllib.error.HTTPError as e:
        code = e.code
    except OSError:
        return "unknown"
    return "exists" if code in (200, 401, 403) else "gone" if code == 404 else "unknown"


# ---- fetch layer (read-only) ----------------------------------------------------------------------------------

def build_service(token_path: str):
    try:
        from google.oauth2.credentials import Credentials
        from googleapiclient.discovery import build
    except ImportError as e:
        raise SystemExit('Install the YouTube extra: pip install "yt-preflight[youtube]"') from e
    creds = Credentials.from_authorized_user_file(token_path)      # authorised-user JSON; refreshed in memory only, never written back
    return build("youtube", "v3", credentials=creds, cache_discovery=False)


def fetch_videos(service, extra_ids=()) -> tuple[dict, list[dict]]:
    """Channel summary and every upload (snippet, status, contentDetails, statistics). Only list calls.

    The uploads playlist can return duplicate entries and silently omit videos (seen: 197 entries, 138 distinct), so ids you already
    know about (`extra_ids`, e.g. from your queue) are also looked up directly with videos.list and merged in."""
    ch = service.channels().list(part="contentDetails,statistics,snippet", mine=True).execute()["items"][0]
    uploads = ch["contentDetails"]["relatedPlaylists"]["uploads"]
    raw, token, total = [], None, None
    while True:
        r = service.playlistItems().list(part="contentDetails", playlistId=uploads, maxResults=50, pageToken=token).execute()
        raw += [i["contentDetails"]["videoId"] for i in r.get("items", [])]
        total = r.get("pageInfo", {}).get("totalResults", total)
        token = r.get("nextPageToken")
        if not token:
            break
    from_playlist = list(dict.fromkeys(raw))
    extra = [i for i in dict.fromkeys(extra_ids) if i and i not in set(from_playlist)]
    ids = from_playlist + extra
    vids: list[dict] = []
    for k in range(0, len(ids), 50):
        vids += service.videos().list(part="snippet,status,contentDetails,statistics", id=",".join(ids[k:k + 50])).execute().get("items", [])
    ch["_coverage"] = {"playlist_entries": len(raw), "playlist_distinct": len(from_playlist), "reported_total": total,
                       "found_only_by_direct_lookup": len([v for v in vids if v.get("id") in set(extra)])}
    return ch, vids


def summarise(channel: dict, videos: list[dict], batch: BatchReport) -> dict:
    priv = Counter(v.get("status", {}).get("privacyStatus") for v in videos)
    pub = [v for v in videos if v.get("status", {}).get("privacyStatus") == "public"]
    return {"channel": channel.get("snippet", {}).get("title"), "subscribers": channel.get("statistics", {}).get("subscriberCount"),
            "videos": len(videos), "by_privacy": dict(priv), "public_views": sum(int(v.get("statistics", {}).get("viewCount", 0)) for v in pub),
            "findings": batch.by_check(), "coverage": channel.get("_coverage"), "note": SYNTHETIC_NOTE}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="yt-preflight-audit", description="Read-only audit of what YouTube actually holds for your channel.")
    ap.add_argument("--token", required=True, help="authorised-user token JSON (youtube.readonly is enough)")
    ap.add_argument("--queue", help="queue JSON to compare with (list or {'items': [...]})")
    ap.add_argument("--probe", action="store_true", help="for queue items missing from the channel, check publicly whether the video exists elsewhere or is gone")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--strict", action="store_true", help="exit 1 on warnings too")
    a = ap.parse_args(argv)
    service = build_service(a.token)
    queue = None
    if a.queue:
        data = json.load(open(a.queue, encoding="utf-8"))
        queue = data.get("items", []) if isinstance(data, dict) else data
    channel, videos = fetch_videos(service, [i.get("video_id") for i in (queue or []) if i.get("video_id")])
    batch = audit_videos(videos, queue)
    info = summarise(channel, videos, batch)
    if a.probe and queue:
        have = {v.get("id") for v in videos}
        miss = [i for i in queue if i.get("video_id") and str(i.get("status", "")).lower() == "uploaded" and i["video_id"] not in have]
        info["probe"] = dict(Counter(probe_exists(i["video_id"]) for i in miss))
    if a.json:
        print(json.dumps({"summary": info, **batch.as_dict()}, indent=2, ensure_ascii=False))
    else:
        from .report import batch_text
        print(f"{info['channel']}: {info['videos']} videos {info['by_privacy']}, {info['subscribers']} subscribers, {info['public_views']} public views\n")
        print(batch_text(batch))
        cov = info.get("coverage") or {}
        if cov and (cov.get("playlist_distinct", 0) < (cov.get("reported_total") or 0) or cov.get("found_only_by_direct_lookup")):
            print(f"\nnote: the uploads playlist listed {cov['playlist_distinct']} distinct videos ({cov['playlist_entries']} entries, YouTube reports {cov['reported_total']}); "
                  f"{cov['found_only_by_direct_lookup']} more were found by looking up your queue's ids directly. Videos not in your queue may still be missing from this report.")
        if "probe" in info:
            print(f"\nprobe of queue items missing from the channel: {info['probe']} (exists = on YouTube but not on this channel; gone = deleted)")
        print("\n" + SYNTHETIC_NOTE)
    return batch.exit_code(a.strict)


if __name__ == "__main__":
    sys.exit(main())
