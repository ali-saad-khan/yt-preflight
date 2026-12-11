# yt-preflight

[![yt-preflight MCP server](https://glama.ai/mcp/servers/ali-saad-khan/yt-preflight/badges/score.svg)](https://glama.ai/mcp/servers/ali-saad-khan/yt-preflight)

**A pre-upload linter for YouTube videos and Shorts.** It checks the video file (length, vertical 9:16, resolution, loudness) and the metadata (title, description, tags, the *made for kids* and *synthetic content* flags, scheduling) and tells you what to fix before YouTube rejects it or a small problem costs you views. Run it on one video or on your whole upload queue.

I built it for my own Shorts channel, where the same checks were done by hand for every upload. It is a CLI with no dependencies, an MCP server and a Claude Code skill.

```console
$ pip install yt-preflight
$ yt-preflight video.mp4 --title "Quiet Pages | Art Journal #shorts" --tags "art journal,quotes" --category 22 --kids no --synthetic no

Quiet Pages | Art Journal #shorts  [94/100 A]
  WARN  description within 5,000 bytes: only 1 characters
        fix: Say what the video is and add a credit line.
  WARN  loudness in a sensible range: -14.4 LUFS, peak 0.1 dBTP
        fix: Too loud or clipping risk: lower the gain towards -14 LUFS with peaks under -1 dBTP.
```

## What it checks
| Area | Checks |
|---|---|
| **Video file** (needs `ffprobe` and `ffmpeg`) | readable; length within the Shorts limit (3 minutes); vertical or square for Shorts, 9:16 preferred; resolution; pixel format `yuv420p`; audio present; integrated loudness and true peak (EBU R128) |
| **Metadata** | title present, 100 characters or fewer, no `<` or `>`, not shouting, warns past about 70; description 5,000 bytes or fewer, no angle brackets, not empty; more than 15 hashtags (YouTube then ignores all of them); tag budget of 500 characters, duplicates; standard category id; *made for kids* set explicitly; *synthetic* flag set explicitly and consistent with "AI generated" wording; scheduled uploads must be private with a future publish time; thumbnail exists and is 2 MB or less |
| **Batch** | duplicate titles; items marked deleted are skipped; already-uploaded items may have past publish times; the most common findings across the batch |

Every finding carries a fix. Score 0 to 100 per item. Exit code `1` on any FAIL (`--strict`: also on WARN), so it works in CI or a pre-upload script.

## What it found on a real queue
I ran it over my own upload queue, and it caught things I would not have spotted by eye: a whole batch of voice-over Shorts whose audio peaked at 0 dBFS because a loudness step had been switched off in the builder (fixed with a final limiter), Shorts with no tags at all, and many titles longer than the 70 characters search results show. It also caught its own mistakes: it first reported dozens of already-published videos as having a publish time "in the past", which is correct for them, so the checker now knows about uploaded and deleted items.

## Use it
```bash
yt-preflight video.mp4 --title "..." [--description ...] [--tags a,b] [--category 22] [--kids yes|no] [--synthetic yes|no] [--privacy private --publish-at 2026-12-20T12:00:00+05:00] [--thumbnail t.png] [--kind short|long]
yt-preflight --queue queue.json [--status draft,approved] [--root /path/to/project]     # a {"items": [...]} file or a plain JSON list
yt-preflight ... --no-files        # metadata only        --json / --markdown        --strict
```
A queue item is a dict with the same field names: `title`, `description`, `tags`, `category_id`, `made_for_kids`, `synthetic`, `privacy`, `publish_at`, `thumbnail_path`, `video_path`, `kind`, `status`.

### Python
```python
from yt_preflight import preflight
report = preflight({"title": "...", "made_for_kids": False, "synthetic": False}, "video.mp4")
report.score, [r for r in report.results if r.status != "pass"]
```

## Live audit: what YouTube actually holds (0.2)
`yt-preflight` checks what you are *about to* upload. `yt-preflight-audit` checks what is *really on the channel* now, read-only, and compares it with your queue:

```bash
pip install "yt-preflight[youtube]"
yt-preflight-audit --token token.json --queue queue.json --probe
```
It lists every upload and reports videos stuck in processing or rejected, private videos with no publish time (they never go out), schedules that have passed, tags, titles, the kids setting, duplicate titles, drift between the queue and YouTube (title, privacy, publish time), and a **queue-versus-channel check**: items your queue says were uploaded that the channel really does not hold (checked by direct id lookup, not only the playlist). With `--probe` it asks YouTube's public oEmbed endpoint whether each missing video exists (private) or is gone (404), which tells "uploaded to another channel" from "deleted". It only calls list endpoints, never writes anything, and never prints the token. Thumbnail checks now include dimensions (16:9, at least 1280 wide).

Why a live audit: a queue file records what you meant to happen, not what did. And the YouTube API has its own trap: the uploads playlist can return duplicate entries and silently leave videos out (on my channel it returned 197 entries but only 138 distinct videos). So the audit also looks up every id from your queue directly with `videos.list`, and tells you when the playlist listing was incomplete. A first version trusted the playlist alone and raised a false "47 uploaded videos are missing" alarm; that is exactly the regression the test now covers.

**What it cannot see:** YouTube does not return the altered/synthetic-content flag when reading, so it cannot be audited through the API; the report says so and points to Studio. MCP: the new read-only `audit_channel` tool.

## As an MCP server
```bash
pip install "yt-preflight[mcp]"
```
```json
{ "mcpServers": { "yt-preflight": { "command": "yt-preflight-mcp" } } }
```
Tools: `check_video`, `check_metadata`, `check_queue`, `audit_channel`. All are read-only; none uploads or changes anything.

## As a Claude Code skill
Copy `skill/yt-preflight/` to `~/.claude/skills/yt-preflight/`. It makes the assistant run the checks before any upload and fix findings before asking for approval.

## Limits (please read)
- The limits are **heuristics from YouTube's published rules** and they change. They live in one file, `rules.py`, with the month they were last checked. A pass is not a guarantee.
- It **cannot detect copyrighted audio or footage**, reused-content problems or monetisation eligibility.
- It does not upload anything and does not talk to YouTube.
- Loudness uses ffmpeg's `ebur128` filter and decodes the whole file, so long videos take a while.

## Develop
```bash
git clone https://github.com/ali-saad-khan/yt-preflight && cd yt-preflight
uv venv && uv pip install -e ".[dev,mcp]" && pytest
```
Video tests generate tiny clips with ffmpeg and are skipped when it is not installed.

## Author
Built by Saad Ali Khan, a full stack and AI engineer. Portfolio: [saadconsulting.tech](https://saadconsulting.tech). Available for freelance work on AI tooling, MCP servers and automation.

## Licence
MIT
