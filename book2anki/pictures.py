"""Photos for vocab words that name an animal, plant or fungus.

A reader meeting "gorse" or "bracken" often doesn't know the plant in their
own language either, so a translation alone teaches nothing. The model gives
such words a scientific name, and the card gets the lead photo of that taxon's
English Wikipedia article. A scientific name finds the right article where a
common one may land on a disambiguation page ("raven"). Free, no key needed.
Photos are cached on disk, so re-running a book doesn't fetch them again.
"""

import hashlib
import json
import os
import urllib.parse
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Callable

from book2anki.audio import _get
from book2anki.models import Card

_API = "https://en.wikipedia.org/w/api.php"
_CACHE_DIR = Path.home() / ".cache" / "book2anki" / "pictures"
# Wide enough to recognise a plant by its leaves, small enough for a phone.
_WIDTH = 480
_EXTENSIONS = {".jpg", ".jpeg", ".png", ".gif", ".webp"}


def picture_url(taxon: str) -> str | None:
    """The URL of a thumbnail of the taxon's Wikipedia lead image, if it has one.

    The page-image API returns only freely licensed images, follows redirects
    ("Corvus corax" → "Common raven"), and gives no image for a missing page.
    """
    query = urllib.parse.urlencode({
        "action": "query", "prop": "pageimages", "piprop": "thumbnail",
        "pithumbsize": _WIDTH, "redirects": 1, "format": "json", "titles": taxon,
    })
    pages = json.loads(_get(f"{_API}?{query}")).get("query", {}).get("pages", {})
    for page in pages.values():
        source = page.get("thumbnail", {}).get("source")
        if source:
            return str(source)
    return None


def _extension(url: str) -> str:
    suffix = Path(urllib.parse.urlparse(url).path).suffix.lower()
    return suffix if suffix in _EXTENSIONS else ".jpg"


def _cache_stem(taxon: str) -> str:
    """A photo's file name without extension.

    A hash rather than the taxon: a production card shows the photo on its
    front, and a file name like "Ulex.jpg" would give the answer away to
    anyone who looks at the card's source.
    """
    key = f"{_WIDTH}\0{taxon.strip().lower()}"
    return f"book2anki-{hashlib.sha1(key.encode()).hexdigest()[:16]}"


def _cached(cache_dir: Path, stem: str) -> Path | None:
    for path in cache_dir.glob(f"{stem}.*"):
        if path.is_file():
            return path
    return None


def attach_pictures(
    cards: list[Card], log: Callable[[str], None] = print,
    cache_dir: Path = _CACHE_DIR,
) -> list[str]:
    """Give each vocab card with a taxon a photo; return the media file paths.

    Sets `card.picture` to the photo's file name. A taxon Wikipedia has no
    photo of, or a failed request, leaves the card without one.
    """
    # One lookup per taxon, however the model capitalised it on each card.
    taxa: dict[str, str] = {}
    for card in cards:
        taxon = card.taxon.strip()
        if taxon:
            taxa.setdefault(taxon.lower(), taxon)
    if not taxa:
        return []
    cache_dir.mkdir(parents=True, exist_ok=True)

    def fetch(taxon: str) -> tuple[str, str]:
        """(outcome, path) for one taxon; outcome is "cached", "fetched" or "missing"."""
        stem = _cache_stem(taxon)
        hit = _cached(cache_dir, stem)
        if hit:
            return "cached", str(hit)
        try:
            url = picture_url(taxon)
            if not url:
                return "missing", ""
            data = _get(url)
        except (OSError, ValueError, KeyError):
            return "missing", ""
        path = cache_dir / f"{stem}{_extension(url)}"
        path.write_bytes(data)
        return "fetched", str(path)

    with ThreadPoolExecutor(max_workers=4) as pool:
        results = dict(zip(taxa, pool.map(fetch, taxa.values())))

    counts = {"fetched": 0, "cached": 0, "missing": 0}
    for outcome, _ in results.values():
        counts[outcome] += 1
    media: list[str] = []
    for card in cards:
        _, path = results.get(card.taxon.strip().lower(), ("missing", ""))
        if path:
            card.picture = os.path.basename(path)
            if path not in media:
                media.append(path)

    parts = [f"{n} {name}" for name, n in counts.items() if n]
    log(f"Pictures: {', '.join(parts)}")
    return media
