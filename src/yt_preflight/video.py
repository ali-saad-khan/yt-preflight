"""Video file checks via ffprobe and ffmpeg (both optional; checks are skipped with a notice if missing)."""
from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path

from . import rules as R
from .model import Result


def have_ffmpeg() -> bool:
    return bool(shutil.which("ffprobe") and shutil.which("ffmpeg"))


def probe(path: str) -> dict | None:
    r = subprocess.run(["ffprobe", "-v", "error", "-print_format", "json", "-show_format", "-show_streams", path],
                       capture_output=True, text=True, timeout=60)
    if r.returncode != 0:
        return None
    try:
        return json.loads(r.stdout)
    except json.JSONDecodeError:
        return None


_I = re.compile(r"^\s*I:\s*(-?\d+(?:\.\d+)?)\s*LUFS", re.M)
_PK = re.compile(r"^\s*Peak:\s*(-?\d+(?:\.\d+)?)\s*dBFS", re.M)


def loudness(path: str) -> tuple[float, float] | None:
    """Integrated loudness (LUFS) and true peak (dBTP) via ffmpeg's ebur128 filter."""
    r = subprocess.run(["ffmpeg", "-nostats", "-i", path, "-vn", "-af", "ebur128=peak=true", "-f", "null", "-"],
                       capture_output=True, text=True, timeout=300)
    tail = r.stderr[r.stderr.rfind("Summary:"):] if "Summary:" in r.stderr else ""
    i, p = _I.search(tail), _PK.search(tail)
    return (float(i.group(1)), float(p.group(1))) if i and p else None


def check_video(path: str, kind: str = "short") -> list[Result]:
    if not have_ffmpeg():
        return [Result("video.tools", "ffprobe and ffmpeg available", "skip", "video checks skipped: install ffmpeg")]
    p = Path(path).expanduser()
    if not p.exists():
        return [Result("video.readable", "video file readable", "fail", f"{p} not found", weight=3)]
    info = probe(str(p))
    if not info:
        return [Result("video.readable", "video file readable", "fail", "ffprobe could not read it", "Re-export the file.", 3)]
    v = next((s for s in info.get("streams", []) if s.get("codec_type") == "video"), None)
    a = next((s for s in info.get("streams", []) if s.get("codec_type") == "audio"), None)
    if not v:
        return [Result("video.readable", "video file readable", "fail", "no video stream", weight=3)]
    out = [Result("video.readable", "video file readable", "pass", f"{v.get('codec_name')} {v.get('width')}x{v.get('height')}", weight=3)]
    w, h = int(v.get("width", 0)), int(v.get("height", 0))
    rot = 0
    for sd in v.get("side_data_list", []) or []:
        rot = int(sd.get("rotation", rot) or 0)
    rot = int((v.get("tags", {}) or {}).get("rotate", rot) or rot)
    if abs(rot) in (90, 270):
        w, h = h, w
    dur = float(info.get("format", {}).get("duration") or v.get("duration") or 0)
    if kind == "short":
        out.append(Result("video.duration", "length within the Shorts limit", "fail" if dur > R.SHORTS_MAX_SECONDS else "pass",
                          f"{dur:.1f}s (limit {R.SHORTS_MAX_SECONDS}s)", "Trim it or upload it as a normal video.", 3))
        ratio = w / h if h else 0
        if w > h:
            out.append(Result("video.orientation", "vertical or square for Shorts", "fail", f"{w}x{h} is landscape", "Reframe to 9:16.", 3))
        elif abs(ratio - R.SHORTS_RATIO) > 0.02 and abs(ratio - 1) > 0.02:
            out.append(Result("video.orientation", "vertical or square for Shorts", "warn", f"{w}x{h} (ratio {ratio:.2f}), 9:16 is 0.56", "Aim for 1080x1920."))
        else:
            out.append(Result("video.orientation", "vertical or square for Shorts", "pass", f"{w}x{h}", weight=3))
        out.append(Result("video.resolution", "resolution at least 1080 wide", "warn" if min(w, h) < R.SHORTS_MIN_SIDE else "pass", f"{w}x{h}",
                          "Export at 1080x1920."))
    else:
        out.append(Result("video.duration", "has a length", "pass" if dur > 0 else "fail", f"{dur:.1f}s", weight=3))
        out.append(Result("video.resolution", "resolution at least 720p", "warn" if h < R.LONG_MIN_HEIGHT else "pass", f"{w}x{h}", "Export at 1080p."))
    pf = v.get("pix_fmt", "")
    out.append(Result("video.pixfmt", "pixel format yuv420p (widest compatibility)", "pass" if pf == "yuv420p" else "warn", pf, "Re-encode with -pix_fmt yuv420p."))
    if not a:
        out.append(Result("video.audio", "has an audio track", "warn", "no audio stream", "Fine for a silent clip; otherwise add music or sound."))
        return out
    out.append(Result("video.audio", "has an audio track", "pass", a.get("codec_name", "")))
    ld = loudness(str(p))
    if ld is None:
        out.append(Result("video.loudness", "loudness in a sensible range", "skip", "could not measure"))
    else:
        i, pk = ld
        if i > R.LOUD_HIGH_LUFS or pk > R.TRUE_PEAK_MAX:
            out.append(Result("video.loudness", "loudness in a sensible range", "warn", f"{i} LUFS, peak {pk} dBTP", "Too loud or clipping risk: lower the gain towards -14 LUFS with peaks under -1 dBTP."))
        elif i < R.LOUD_LOW_LUFS:
            out.append(Result("video.loudness", "loudness in a sensible range", "warn", f"{i} LUFS", "Very quiet and YouTube does not boost quiet audio: raise towards -14 LUFS."))
        else:
            out.append(Result("video.loudness", "loudness in a sensible range", "pass", f"{i} LUFS, peak {pk} dBTP"))
    return out
