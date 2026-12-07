---
name: yt-preflight
description: Check a YouTube video or Short and its metadata before upload, so it is not rejected or mis-flagged. Runs the yt-preflight CLI or MCP tools: length, vertical 9:16, resolution, loudness and true peak, title/description/tag limits, made-for-kids and synthetic-content flags, scheduling and thumbnails, plus a whole upload queue at once. Use for "is this ready to upload", "check my Shorts before I post", "why was my upload rejected", "check the queue", and before approving or scheduling any video.
---

# yt-preflight

Run this before every upload and before asking the owner to approve a batch. Results are heuristics from YouTube's published limits, not a policy guarantee, and it cannot detect copyrighted audio or footage.

## 0. Install
```bash
pip install "yt-preflight[mcp]"      # CLI, plus the optional MCP server (yt-preflight-mcp). Video checks need ffmpeg and ffprobe.
```

## 1. Check
```bash
yt-preflight video.mp4 --title "..." --description "..." --tags a,b --category 22 --kids no --synthetic no
yt-preflight --queue data/youtube_queue.json --status draft,approved --root .     # many at once
```
MCP: `check_video`, `check_metadata`, `check_queue` (all read-only).

## 2. Fix, then re-run
- **FAIL** blocks the upload: over-long or empty title, angle brackets, a landscape Short, a video over the Shorts limit, a past or invalid publish time, `public` with a publish time.
- **WARN** is worth fixing: missing description or tags, `made_for_kids` or `synthetic` not set, titles past ~70 characters, loudness outside the range or true peak above -1 dBTP, more than 15 hashtags, duplicate titles in the batch.
- Audio too hot: add a final limiter (`-af alimiter=limit=0.84:level=disabled`) or `loudnorm=I=-16:TP=-1.5`.
- The flags `made_for_kids` and `synthetic` are decisions for the owner. Never set them just to silence a warning; ask.

## 3. Report
Say how many items are clean, list every FAIL and the most common WARNs, and what you fixed. Do not upload or approve anything on the strength of a pass: the owner approves.
