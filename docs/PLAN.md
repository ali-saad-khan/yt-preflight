# yt-preflight: plan

**Goal:** lint a video and its YouTube metadata *before* upload, so a Short is not rejected, mis-categorised or flagged for something checkable. One command, one verdict per video, a fix on every finding. Free MIT first; pricing only on demand (channel repo `docs/tools-roadmap.md`, item 3).

**Why:** a channel that is still small cannot afford avoidable problems, and I already check these by hand for every upload: length, 9:16, loudness, title and tag rules, the synthetic-content flag, the "made for kids" setting. This automates that, and it runs over the whole upload queue in one go.

## Checks (heuristics from YouTube's documented limits; not a policy guarantee)
**Video file** (needs `ffprobe`/`ffmpeg`; skipped with a notice if missing): readable, has video, duration within the format limit (Shorts up to 3 min), vertical or square for Shorts and 9:16 preferred, resolution, pixel format yuv420p, audio present, integrated loudness and true peak (EBU R128 via ffmpeg).
**Metadata:** title present, at most 100 characters, no `<` or `>`, not shouting in capitals, truncation warning past about 70; description at most 5,000 bytes, no angle brackets, too short, more than 15 hashtags (YouTube then ignores them all); tags at most 500 characters in total, duplicates; category id valid; `made_for_kids` explicitly set; synthetic/altered-content flag explicitly set, and consistent with "AI generated" wording; scheduling needs `private` plus a future `publish_at`; thumbnail exists, at most 2 MB; batch: duplicate titles.
**What it cannot do:** detect copyrighted audio or footage, or promise monetisation. It says so.

## Interfaces
Dependency-free CLI (`yt-preflight video.mp4 --title ...`, or `--queue queue.json`, or a JSON list), Python API, MCP server (`check_video`, `check_metadata`, `check_queue`) and a Claude skill. Score 0-100, exit code 1 on FAIL, `--strict` also on WARN, text/JSON/Markdown.

## Phases
1. Metadata checks + scoring + CLI + tests. 2. Video checks with ffprobe/ffmpeg + tests using tiny generated clips. 3. MCP server + skill, checked with mcp-ship-check. 4. Run it on the real upload queue (dogfood) and fix the checker where it is wrong. 5. Ship: GitHub, CI, PyPI, Glama, case study; drafts for owner approval.

## Honesty
Limits change; the tool keeps them in one table (`rules.py`) with the date they were last checked, and says "heuristic" in the output. A pass is not a guarantee.
