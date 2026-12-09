import json
import shutil
import subprocess
from datetime import datetime, timezone

import pytest

from yt_preflight import check_metadata, check_video, load_items, preflight, preflight_batch
from yt_preflight.cli import main
from yt_preflight.metadata import tag_chars

NOW = datetime(2026, 12, 7, tzinfo=timezone.utc)
HAVE = shutil.which("ffmpeg") and shutil.which("ffprobe")
GOOD = dict(title="Quiet Pages | Art Journal #shorts", description="Calm art journal pages with a short quote. Credit: public domain.",
            tags=["art journal", "quotes", "calm"], category_id="22", made_for_kids=False, synthetic=False,
            privacy="private", publish_at="2026-12-20T12:00:00+05:00")


def by(rs):
    return {r.id: r for r in rs}


def test_good_metadata_passes():
    r = by(check_metadata(GOOD, NOW))
    assert all(x.status in ("pass", "skip") for x in r.values()), {k: (v.status, v.detail) for k, v in r.items() if v.status not in ("pass", "skip")}


def test_title_limits():
    assert by(check_metadata({**GOOD, "title": "x" * 101}, NOW))["meta.title"].status == "fail"
    assert by(check_metadata({**GOOD, "title": "x" * 80}, NOW))["meta.title"].status == "warn"
    assert by(check_metadata({**GOOD, "title": ""}, NOW))["meta.title"].status == "fail"
    assert by(check_metadata({**GOOD, "title": "A <b> title"}, NOW))["meta.title_chars"].status == "fail"
    assert by(check_metadata({**GOOD, "title": "THIS IS ALL CAPITALS TITLE"}, NOW))["meta.title_caps"].status == "warn"


def test_description_and_hashtags():
    assert by(check_metadata({**GOOD, "description": "é" * 3000}, NOW))["meta.description"].status == "fail"     # 6000 bytes
    assert by(check_metadata({**GOOD, "description": "short"}, NOW))["meta.description"].status == "warn"
    assert by(check_metadata({**GOOD, "description": "a<b " * 20}, NOW))["meta.desc_chars"].status == "fail"
    many = " ".join(f"#t{i}" for i in range(16))
    assert by(check_metadata({**GOOD, "description": GOOD["description"] + " " + many}, NOW))["meta.hashtags"].status == "warn"


def test_tags_budget_and_dupes():
    assert tag_chars(["a b", "cd"]) == 3 + 2 + 2 + 1
    assert by(check_metadata({**GOOD, "tags": [f"tag-number-{i}-xxxxxxxxxx" for i in range(30)]}, NOW))["meta.tags"].status == "fail"
    assert by(check_metadata({**GOOD, "tags": []}, NOW))["meta.tags"].status == "warn"
    assert by(check_metadata({**GOOD, "tags": ["Calm", "calm"]}, NOW))["meta.tag_dupes"].status == "warn"
    assert by(check_metadata({**GOOD, "tags": "a, b, c"}, NOW))["meta.tags"].status == "pass"


def test_flags_must_be_explicit_and_consistent():
    r = by(check_metadata({k: v for k, v in GOOD.items() if k not in ("made_for_kids", "synthetic")}, NOW))
    assert r["meta.kids"].status == "warn" and r["meta.synthetic"].status == "warn"
    r = by(check_metadata({**GOOD, "title": "AI generated rain #shorts"}, NOW))
    assert r["meta.synthetic"].status == "warn" and "mentions AI" in r["meta.synthetic"].detail
    assert by(check_metadata({**GOOD, "title": "AI generated rain #shorts", "synthetic": True}, NOW))["meta.synthetic"].status == "pass"
    assert by(check_metadata({**GOOD, "category_id": "999"}, NOW))["meta.category"].status == "warn"


def test_scheduling_rules():
    assert by(check_metadata({**GOOD, "publish_at": "2026-01-01T00:00:00Z"}, NOW))["meta.schedule"].status == "fail"
    assert by(check_metadata({**GOOD, "publish_at": "not a date"}, NOW))["meta.schedule"].status == "fail"
    assert by(check_metadata({**GOOD, "privacy": "public"}, NOW))["meta.schedule"].status == "fail"
    # an item that is already uploaded may have a past publish time
    assert by(check_metadata({**GOOD, "publish_at": "2026-01-01T00:00:00Z", "status": "uploaded"}, NOW))["meta.schedule"].status == "pass"


def test_thumbnail(tmp_path):
    big = tmp_path / "t.png"
    big.write_bytes(b"x" * (3 * 1024 * 1024))
    assert by(check_metadata({**GOOD, "thumbnail_path": str(big)}, NOW))["meta.thumbnail"].status == "fail"
    assert by(check_metadata({**GOOD, "thumbnail_path": "nope.png"}, NOW))["meta.thumbnail"].status == "fail"
    (tmp_path / "ok.png").write_bytes(b"x" * 1000)
    assert by(check_metadata({**GOOD, "thumbnail_path": "ok.png"}, NOW, root=str(tmp_path)))["meta.thumbnail"].status == "pass"


def test_batch_duplicates_and_deleted_items():
    items = [{**GOOD, "id": "a"}, {**GOOD, "id": "b"}, {**GOOD, "id": "c", "title": "Other title", "status": "deleted"}]
    b = preflight_batch(items, check_files=False, now=NOW)
    assert len(b.items) == 2                                           # deleted items are skipped
    assert all(any(r.id == "batch.duplicate_title" for r in i.results) for i in b.items)
    assert b.by_check()["batch.duplicate_title"]["warn"] == 2


def test_load_items_formats_and_status_filter(tmp_path):
    f = tmp_path / "q.json"
    f.write_text(json.dumps({"items": [{"title": "a", "status": "draft"}, {"title": "b", "status": "uploaded"}]}))
    assert len(load_items(str(f))) == 2 and [i["title"] for i in load_items(str(f), ("draft",))] == ["a"]
    f.write_text(json.dumps([{"title": "a"}]))
    assert len(load_items(str(f))) == 1


def test_cli_metadata_only_and_exit_codes(tmp_path, capsys):
    assert main(["--title", "Fine title", "--description", "A description that is comfortably long enough to pass the check.", "--tags", "a,b",
                 "--category", "22", "--kids", "no", "--synthetic", "no", "--no-files"]) == 0
    assert main(["--title", "x" * 150, "--no-files"]) == 1
    assert main(["--title", "Fine title", "--no-files", "--strict"]) == 1                      # warnings fail under --strict
    capsys.readouterr()
    assert main(["--title", "Fine", "--no-files", "--json"]) in (0, 1)
    assert "items" in json.loads(capsys.readouterr().out)


# --- video (needs ffmpeg) --------------------------------------------------------------------------

def clip(path, w, h, seconds=2, audio="sine", amp=0.3):
    cmd = ["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", f"color=c=blue:s={w}x{h}:d={seconds}:r=10"]
    if audio:
        cmd += ["-f", "lavfi", "-i", f"aevalsrc={amp}*sin(440*2*PI*t):d={seconds}:s=48000", "-c:a", "aac"]
    cmd += ["-c:v", "libx264", "-pix_fmt", "yuv420p", "-shortest", str(path)]
    subprocess.run(cmd, check=True)
    return str(path)


@pytest.mark.skipif(not HAVE, reason="ffmpeg not installed")
def test_good_short_passes(tmp_path):
    r = by(check_video(clip(tmp_path / "ok.mp4", 1080, 1920, amp=0.1)))
    assert r["video.duration"].status == "pass" and r["video.orientation"].status == "pass"
    assert r["video.resolution"].status == "pass" and r["video.audio"].status == "pass"


@pytest.mark.skipif(not HAVE, reason="ffmpeg not installed")
def test_landscape_short_fails_and_long_is_fine(tmp_path):
    p = clip(tmp_path / "land.mp4", 1280, 720)
    assert by(check_video(p, "short"))["video.orientation"].status == "fail"
    assert by(check_video(p, "long"))["video.resolution"].status == "pass"


@pytest.mark.skipif(not HAVE, reason="ffmpeg not installed")
def test_too_long_silent_small_clip(tmp_path):
    p = clip(tmp_path / "long.mp4", 360, 640, seconds=185, audio=None)
    r = by(check_video(p))
    assert r["video.duration"].status == "fail"
    assert r["video.resolution"].status == "warn"
    assert r["video.audio"].status == "warn"


@pytest.mark.skipif(not HAVE, reason="ffmpeg not installed")
def test_loudness_flags_hot_audio(tmp_path):
    r = by(check_video(clip(tmp_path / "hot.mp4", 1080, 1920, amp=0.999)))
    assert r["video.loudness"].status == "warn"


@pytest.mark.skipif(not HAVE, reason="ffmpeg not installed")
def test_unreadable_and_missing_files(tmp_path):
    bad = tmp_path / "bad.mp4"
    bad.write_bytes(b"not a video")
    assert by(check_video(str(bad)))["video.readable"].status == "fail"
    assert by(check_video(str(tmp_path / "missing.mp4")))["video.readable"].status == "fail"


@pytest.mark.skipif(not HAVE, reason="ffmpeg not installed")
def test_preflight_combines_metadata_and_video(tmp_path):
    rep = preflight(GOOD, clip(tmp_path / "ok.mp4", 1080, 1920, amp=0.1), now=NOW)
    ids = {r.id for r in rep.results}
    assert "meta.title" in ids and "video.loudness" in ids and rep.count("fail") == 0


def test_missing_video_on_this_machine_is_skipped_not_failed():
    rep = preflight({**GOOD, "video_path": "/nonexistent/x.mp4"}, now=NOW)
    assert rep.count("fail") == 0 and any(r.status == "skip" for r in rep.results)


# --- MCP server (names the tools on purpose: check_video, check_metadata, check_queue, audit_channel) ---------------------

def test_mcp_tools_registered_and_callable(tmp_path):
    pytest.importorskip("mcp")
    import asyncio
    from yt_preflight.mcp_server import build_server
    srv = build_server()
    lister = getattr(srv, "list_tools", None) or srv._tool_manager.list_tools
    tools = lister()
    tools = asyncio.run(tools) if asyncio.iscoroutine(tools) else tools
    assert {t.name for t in tools} == {"check_video", "check_metadata", "check_queue", "audit_channel"}

    def call(name, args):
        r = srv.call_tool(name, args)
        return asyncio.run(r) if asyncio.iscoroutine(r) else r
    q = tmp_path / "q.json"
    q.write_text(json.dumps([{"title": "a title"}]))
    assert call("check_metadata", {"title": "A title"}) is not None
    assert call("check_queue", {"path": str(q), "check_files": False}) is not None
    assert call("check_video", {"path": str(tmp_path / "none.mp4")}) is not None
