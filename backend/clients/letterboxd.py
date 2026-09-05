"""Scrape a public Letterboxd watchlist: slugs from the grid, then the TMDB id
from each film page (grid pages don't carry TMDB ids)."""
import re
import time
import requests

_UA = {"User-Agent": "Mozilla/5.0 (compatible; TorrentRemote/1.0)"}
_SLUG_RE = re.compile(r'data-item-slug="([^"]+)"')
_TMDB_RE = re.compile(r'themoviedb\.org/movie/(\d+)')


def _get(url, retries=3):
    """GET with backoff. Returns response or None. 404 -> returns the 404 (caller stops)."""
    r = None
    for attempt in range(retries):
        try:
            r = requests.get(url, headers=_UA, timeout=20)
        except Exception:
            r = None
        if r is not None and (r.status_code == 200 or r.status_code == 404):
            return r
        time.sleep(1.0 * (attempt + 1))   # transient / rate-limit backoff
    return r


def watchlist_slugs(username, max_pages=100):
    slugs, seen = [], set()
    for page in range(1, max_pages + 1):
        r = _get(f"https://letterboxd.com/{username}/watchlist/page/{page}/")
        if r is None or r.status_code == 404:
            break                          # gave up, or past the last page
        if r.status_code != 200:
            break
        found = _SLUG_RE.findall(r.text)
        if not found:
            break                          # empty page = end of list
        added = 0
        for s in found:
            if s not in seen:
                seen.add(s)
                slugs.append(s)
                added += 1
        if added == 0:
            break                          # same page repeating
        time.sleep(0.3)                    # gentle between pages
    return slugs


def tmdb_id_for_slug(slug):
    r = _get(f"https://letterboxd.com/film/{slug}/")
    if r is None or r.status_code != 200:
        return None
    m = _TMDB_RE.search(r.text)
    return int(m.group(1)) if m else None