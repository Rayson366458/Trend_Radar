from dataclasses import dataclass, field
from typing import Optional


@dataclass
class Candidate:
    """One image found by a source, before download."""
    source: str                 # "google_images", "news", "rss:thedieline.com"
    query: str                  # the query or feed that found it
    image_url: str              # full-size image
    page_url: str = ""          # where it was found (for you to click)
    title: str = ""
    thumb_url: str = ""         # fallback if the full image is blocked
    published: Optional[str] = None   # ISO date if the source gives one
    extra: dict = field(default_factory=dict)


class SourceError(Exception):
    """Raised for problems the user must fix (bad key, quota, etc.)."""
