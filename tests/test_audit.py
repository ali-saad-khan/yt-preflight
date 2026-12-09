import json
import struct
import zlib
from datetime import datetime, timezone

import pytest

from yt_preflight.audit import SYNTHETIC_NOTE, audit_videos, fetch_videos, main, summarise, video_to_meta
from yt_preflight.metadata import check_metadata, image_size

NOW = datetime(2026, 12, 9, tzinfo=timezone.utc)


def vid(id="v1", title="A quiet title", privacy="private", publish_at="2027-01-01T07:00:00Z", upload="processed", tags=("a", "b"), kids=False, views=0, **status):
    return {"id": id, "snippet": {"title": title, "description": "A description that is comfortably long enough to be fine.", "tags": list(tags), "categoryId": "22"},
            "status": {"uploadStatus": upload, "privacyStatus": privacy, "publishAt": publish_at, "selfDeclaredMadeForKids": kids, **status},
            "statistics": {"viewCount": str(views)}}


def results(batch, i=0):
    return {r.id: r for r in batch.items[i].results}


def test_healthy_scheduled_video_is_clean():
    r = results(audit_videos([vid()], now=NOW))
    assert r["live.processing"].status == "pass" and r["live.schedule"].status == "pass"
    assert all(x.status in ("pass", "skip") for x in r.values()), {k: v.detail for k, v in r.items() if v.status not in ("pass", "skip")}


def test_stuck_and_rejected_uploads_fail():
    r = results(audit_videos([vid(upload="failed", failureReason="uploadFailed", rejectionReason="duplicate")], now=NOW))
    assert r["live.processing"].status == "fail" and r["live.rejected"].status == "fail"


def test_private_without_schedule_and_overdue_fail():
    assert results(audit_videos([vid(publish_at=None)], now=NOW))["live.schedule"].status == "fail"
    assert "never go out" in results(audit_videos([vid(publish_at=None)], now=NOW))["live.schedule"].detail
    assert results(audit_videos([vid(publish_at="2026-11-01T00:00:00Z")], now=NOW))["live.schedule"].status == "fail"
    assert results(audit_videos([vid(privacy="public", publish_at=None)], now=NOW))["live.schedule"].status == "pass"


def test_kids_tags_titles_and_duplicates():
    r = results(audit_videos([vid(kids=None, tags=(), title="x" * 80), vid(id="v2", title="x" * 80)], now=NOW))
    assert r["meta.kids"].status == "warn" and r["meta.tags"].status == "warn" and r["meta.title"].status == "warn"
    assert r["live.duplicate_title"].status == "warn"


def test_synthetic_flag_is_not_judged_from_the_api():
    r = results(audit_videos([vid()], now=NOW))
    assert "meta.synthetic" not in r                       # the API cannot show it, so no false warning
    assert "Studio" in SYNTHETIC_NOTE


def test_queue_drift_detected():
    q = [{"video_id": "v1", "title": "A different queued title", "privacy": "private", "publish_at": "2027-02-01T07:00:00Z"}]
    r = results(audit_videos([vid()], q, now=NOW))
    assert r["live.drift"].status == "warn" and "title" in r["live.drift"].detail and "publish time" in r["live.drift"].detail
    same = [{"video_id": "v1", "title": "A quiet title", "privacy": "private", "publish_at": "2027-01-01T12:00:00+05:00"}]   # same instant, other offset
    assert results(audit_videos([vid()], same, now=NOW))["live.drift"].status == "pass"


def test_summary_counts_public_views():
    vids = [vid("a", privacy="public", publish_at=None, views=10), vid("b", privacy="public", publish_at=None, views=5, title="Other"), vid("c")]
    b = audit_videos(vids, now=NOW)
    s = summarise({"snippet": {"title": "Chan"}, "statistics": {"subscriberCount": "3"}}, vids, b)
    assert s["public_views"] == 15 and s["by_privacy"] == {"public": 2, "private": 1} and s["subscribers"] == "3"


# --- fetch layer with a fake YouTube service: proves it only reads and paginates ---------------------------------

class Call:
    def __init__(self, log, name, result):
        self.log, self.name, self.result = log, name, result

    def execute(self):
        return self.result


class Fake:
    def __init__(self):
        self.log = []
        self.pages = {None: {"items": [{"contentDetails": {"videoId": f"v{i}"}} for i in range(50)], "nextPageToken": "p2"},
                      "p2": {"items": [{"contentDetails": {"videoId": f"v{i}"}} for i in range(50, 60)] + [{"contentDetails": {"videoId": "v0"}}]}}

    def channels(self):
        outer = self

        class C:
            def list(self, **kw):
                outer.log.append(("channels.list", kw["part"]))
                return Call(outer.log, "c", {"items": [{"contentDetails": {"relatedPlaylists": {"uploads": "UU1"}}, "snippet": {"title": "Chan"}, "statistics": {}}]})
        return C()

    def playlistItems(self):
        outer = self

        class P:
            def list(self, **kw):
                outer.log.append(("playlistItems.list", kw.get("pageToken")))
                return Call(outer.log, "p", outer.pages[kw.get("pageToken")])
        return P()

    def videos(self):
        outer = self

        class V:
            def list(self, **kw):
                ids = kw["id"].split(",")
                assert len(ids) <= 50
                outer.log.append(("videos.list", len(ids)))
                return Call(outer.log, "v", {"items": [{"id": i} for i in ids]})
        return V()


def test_fetch_paginates_dedupes_and_only_calls_list_methods():
    f = Fake()
    ch, vids = fetch_videos(f)
    assert len(vids) == 60 and ch["snippet"]["title"] == "Chan"           # 61 playlist entries, one duplicate id
    assert {c[0] for c in f.log} == {"channels.list", "playlistItems.list", "videos.list"}       # read-only
    assert [c[1] for c in f.log if c[0] == "videos.list"] == [50, 10]       # batches of 50


def test_cli_without_google_libraries_explains_the_extra(tmp_path, monkeypatch, capsys):
    import builtins
    real = builtins.__import__

    def deny(name, *a, **k):
        if name.startswith("googleapiclient") or name.startswith("google.oauth2"):
            raise ImportError(name)
        return real(name, *a, **k)
    monkeypatch.setattr(builtins, "__import__", deny)
    with pytest.raises(SystemExit) as e:
        main(["--token", str(tmp_path / "t.json")])
    assert "yt-preflight[youtube]" in str(e.value)


# --- thumbnails ------------------------------------------------------------------------------------------------

def png(w, h):
    def chunk(t, d):
        c = struct.pack(">I", len(d)) + t + d
        return c + struct.pack(">I", zlib.crc32(t + d) & 0xffffffff)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)) + chunk(b"IEND", b"")


def jpeg(w, h):
    sof = b"\xff\xc0" + struct.pack(">HBHHB", 11, 8, h, w, 1) + b"\x01\x11\x00"
    return b"\xff\xd8" + b"\xff\xe0" + struct.pack(">H", 16) + b"JFIF\x00" + b"\x01\x01\x00\x00\x01\x00\x01\x00\x00" + sof + b"\xff\xd9"


def test_image_size_png_and_jpeg(tmp_path):
    (tmp_path / "a.png").write_bytes(png(1280, 720))
    (tmp_path / "b.jpg").write_bytes(jpeg(640, 480))
    assert image_size(str(tmp_path / "a.png")) == (1280, 720)
    assert image_size(str(tmp_path / "b.jpg")) == (640, 480)
    (tmp_path / "c.txt").write_bytes(b"nope")
    assert image_size(str(tmp_path / "c.txt")) is None and image_size(str(tmp_path / "missing.png")) is None


def test_thumbnail_dimensions_check(tmp_path):
    base = {"title": "T", "description": "d" * 60, "tags": ["a"], "category_id": "22", "made_for_kids": False, "synthetic": False}
    (tmp_path / "good.png").write_bytes(png(1280, 720))
    (tmp_path / "bad.png").write_bytes(png(640, 640))
    ok = {r.id: r for r in check_metadata({**base, "thumbnail_path": str(tmp_path / "good.png")}, NOW)}
    bad = {r.id: r for r in check_metadata({**base, "thumbnail_path": str(tmp_path / "bad.png")}, NOW)}
    assert ok["meta.thumbnail_size"].status == "pass" and bad["meta.thumbnail_size"].status == "warn"


# --- queue items that the channel does not hold ---------------------------------------------------------------------

def test_queue_items_missing_from_the_channel_are_a_failure():
    q = [{"video_id": "v1", "status": "uploaded", "title": "A quiet title", "publish_at": "2027-01-01T07:00:00Z"},
         {"video_id": "zz1", "status": "uploaded", "publish_at": "2027-01-05T07:00:00Z"},
         {"video_id": "zz2", "status": "uploaded", "publish_at": "2027-01-04T07:00:00Z"},
         {"video_id": "zz3", "status": "deleted", "publish_at": "2027-01-06T07:00:00Z"},        # deleted on purpose: not reported
         {"video_id": None, "status": "approved"}]
    b = audit_videos([vid()], q, now=NOW)
    last = b.items[-1]
    assert last.label.startswith("queue vs channel: 2")
    r = last.results[0]
    assert r.id == "live.queue_missing" and r.status == "fail" and "zz2" in r.detail and "zz3" not in r.detail
    assert b.exit_code() == 1
    assert not any(i.label.startswith("queue vs channel") for i in audit_videos([vid()], q[:1], now=NOW).items)


def test_probe_exists_distinguishes_private_from_gone():
    from yt_preflight.audit import probe_exists
    import urllib.error

    def opener(code):
        def f(url):
            if code == 200:
                return 200
            raise urllib.error.HTTPError(url, code, "x", {}, None)
        return f
    assert probe_exists("x", opener(200)) == "exists"
    assert probe_exists("x", opener(403)) == "exists" and probe_exists("x", opener(401)) == "exists"      # private videos
    assert probe_exists("x", opener(404)) == "gone"
    assert probe_exists("x", opener(500)) == "unknown"


def test_playlist_listing_gaps_are_filled_by_direct_lookup_so_no_false_missing():
    """Regression: the uploads playlist returned 197 entries but only 138 distinct videos; ids known from the queue must be looked up directly."""
    class Gappy(Fake):
        def __init__(self):
            super().__init__()
            self.pages = {None: {"items": [{"contentDetails": {"videoId": "a"}}, {"contentDetails": {"videoId": "a"}}], "pageInfo": {"totalResults": 3}}}

        def videos(self):
            outer = self

            class V:
                def list(self, **kw):
                    outer.log.append(("videos.list", kw["id"]))
                    return Call(outer.log, "v", {"items": [{"id": i} for i in kw["id"].split(",")]})
            return V()
    f = Gappy()
    ch, vids = fetch_videos(f, extra_ids=["b", "a", None])
    assert [v["id"] for v in vids] == ["a", "b"]                       # b exists but the playlist never listed it
    assert ch["_coverage"] == {"playlist_entries": 2, "playlist_distinct": 1, "reported_total": 3, "found_only_by_direct_lookup": 1}
    q = [{"video_id": "a", "status": "uploaded"}, {"video_id": "b", "status": "uploaded"}]
    b = audit_videos(vids, q, now=NOW)
    assert not any(i.label.startswith("queue vs channel") for i in b.items)      # no false alarm
    assert {c[0] for c in f.log} <= {"channels.list", "playlistItems.list", "videos.list"}
