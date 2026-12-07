"""yt-preflight: pre-upload linter for YouTube videos and Shorts."""
from .core import load_items, preflight, preflight_batch
from .metadata import check_metadata
from .model import BatchReport, ItemReport, Result
from .video import check_video

__version__ = "0.1.0"
__all__ = ["preflight", "preflight_batch", "load_items", "check_metadata", "check_video", "Result", "ItemReport", "BatchReport", "__version__"]
