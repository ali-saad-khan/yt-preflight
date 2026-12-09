# yt-preflight 0.2: live audit of the real channel

**Goal:** the queue file is not the channel. yt-preflight 0.1 lints what you are about to upload; 0.2 also audits what YouTube actually holds, read-only, and compares it with your queue. On my own channel the queue said 5 Shorts had no tags and YouTube said they all did; the live audit is the source of truth.

## What it adds
- `yt-preflight-audit --token token.json [--queue queue.json]` (optional extra `pip install "yt-preflight[youtube]"`): lists every upload and checks processing status (stuck or rejected), private videos with no publish time (they never go out), overdue schedules, the kids setting, tags, title length, duplicate titles, and drift between the queue and YouTube (title, privacy, publish time). Public videos get a views summary.
- Reuses the 0.1 metadata rules on each real video, so one rule set covers both before and after upload.
- **Honest gap:** YouTube does not return the synthetic-content flag when reading, so it cannot be audited through the API. The report says so and points at Studio instead of guessing.
- Thumbnail checks: PNG/JPEG dimensions without extra dependencies (1280x720, 16:9 recommended).
- MCP tool `audit_channel` (read-only, open-world), plus the CLI.

## Design
Pure core: `audit_videos(videos, queue_items, now)` works on API-shaped dicts, so tests need no Google libraries. A thin fetch layer (`build_service`, `fetch_videos`) imports `googleapiclient` lazily and is tested with a fake service. Read-only by construction: it only calls `channels.list`, `playlistItems.list` and `videos.list`, and never writes the token or any video.

## Safety
It needs an authorised-user token file; it never prints it and never edits anything on YouTube. Quota cost is about one unit per 50 videos.

## Ship
Tests, README section, version 0.2.0, PyPI, release, case study update, Glama pin bump (Glama signs me out; the pin bump waits for the owner's sign-in).
