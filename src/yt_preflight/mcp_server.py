"""MCP server (stdio). `pip install "yt-preflight[mcp]"`, run `yt-preflight-mcp`."""
# No `from __future__ import annotations` here: pydantic must resolve the Annotated aliases below.
from typing import Annotated

from .core import load_items, preflight, preflight_batch
from .metadata import check_metadata as _meta
from .video import check_video as _video
from .audit import audit_videos, build_service, fetch_videos, summarise


def _hints(read_only: bool, destructive: bool = False, idempotent: bool = True, open_world: bool = False) -> dict:
    """Explicit MCP tool annotations (all four hints)."""
    return {"readOnlyHint": read_only, "destructiveHint": destructive,
            "idempotentHint": idempotent, "openWorldHint": open_world}


def build_server():
    try:                                         # mcp >= 2
        from mcp.server.mcpserver import MCPServer as _Server
    except ImportError:                          # mcp 1.x
        from mcp.server.fastmcp import FastMCP as _Server
    from pydantic import Field

    mcp = _Server("yt-preflight")
    Kind = Annotated[str, Field(description="short for YouTube Shorts, long for normal videos.")]

    @mcp.tool(annotations=_hints(read_only=True))
    def check_video(
        path: Annotated[str, Field(description="Path to the video file on this machine.")],
        kind: Kind = "short",
    ) -> dict:
        """Check a video file before upload: readable, length, vertical 9:16 for Shorts, resolution, pixel format, audio and loudness. Reads the file with ffprobe and ffmpeg; never modifies it."""
        return {"results": [r.as_dict() for r in _video(path, kind)]}

    @mcp.tool(annotations=_hints(read_only=True))
    def check_metadata(
        title: Annotated[str, Field(description="Video title.")],
        description: Annotated[str, Field(description="Video description.")] = "",
        tags: Annotated[list[str] | None, Field(description="List of tags.")] = None,
        category_id: Annotated[str, Field(description="YouTube category id, e.g. 22.")] = "",
        made_for_kids: Annotated[bool | None, Field(description="Whether the video is made for kids. Must be set explicitly.")] = None,
        synthetic: Annotated[bool | None, Field(description="Whether it contains realistic altered or synthetic content. Must be set explicitly.")] = None,
        privacy: Annotated[str, Field(description="private, unlisted or public.")] = "",
        publish_at: Annotated[str, Field(description="ISO timestamp for a scheduled publish, e.g. 2026-12-20T12:00:00+05:00.")] = "",
    ) -> dict:
        """Lint YouTube metadata: title and description limits, angle brackets, hashtags, tag budget, category, kids and synthetic flags, and scheduling. No network, no files."""
        meta = dict(title=title, description=description, tags=tags or [], category_id=category_id, made_for_kids=made_for_kids,
                    synthetic=synthetic, privacy=privacy, publish_at=publish_at)
        return {"results": [r.as_dict() for r in _meta(meta)]}

    @mcp.tool(annotations=_hints(read_only=True))
    def check_queue(
        path: Annotated[str, Field(description="Path to a queue JSON file ({'items': [...]}) or a JSON list of metadata objects.")],
        status: Annotated[str, Field(description="Only check items with these statuses, comma separated (e.g. 'draft,approved'). Empty means all.")] = "",
        check_files: Annotated[bool, Field(description="Also check each video file when it exists on this machine.")] = True,
    ) -> dict:
        """Check every item in an upload queue file and return per-item reports plus the most common findings. Reads files only."""
        items = load_items(path, tuple(s for s in status.split(",") if s) or None)
        return preflight_batch(items, check_files=check_files).as_dict()

    @mcp.tool(annotations=_hints(read_only=True, open_world=True))
    def audit_channel(
        token_path: Annotated[str, Field(description="Path to an authorised-user token JSON for the channel (youtube.readonly is enough). Never returned or printed.")],
        queue_path: Annotated[str, Field(description="Optional queue JSON to compare with the live channel. Empty means no comparison.")] = "",
    ) -> dict:
        """Read-only audit of what YouTube actually holds for the channel: stuck or rejected uploads, private videos with no publish time, overdue schedules, tags, titles, duplicate titles and drift from the queue. Only calls YouTube list endpoints; changes nothing. Needs the optional youtube extra."""
        import json as _json
        queue = None
        if queue_path:
            data = _json.load(open(queue_path, encoding="utf-8"))
            queue = data.get("items", []) if isinstance(data, dict) else data
        channel, videos = fetch_videos(build_service(token_path), [i.get("video_id") for i in (queue or []) if i.get("video_id")])
        batch = audit_videos(videos, queue)
        return {"summary": summarise(channel, videos, batch), **batch.as_dict()}

    return mcp


def main() -> None:
    build_server().run()


if __name__ == "__main__":
    main()
