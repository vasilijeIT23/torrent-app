"""Library service: list movies/shows on the share, enrich via TMDB, detect
present episodes, locate a movie's video file, and delete items."""
import os
import re
import shutil
from backend import config
from backend.core.paths import safe_remote_path
from backend.clients import tmdb

_FOLDER_RE = re.compile(r"^(.*?)\s*\((\d{4})\)\s*$")
_EP_RE = re.compile(r"[Ss](\d{1,2})[Ee](\d{1,2})")
VIDEO_EXTS = {".mkv", ".mp4", ".avi", ".m4v", ".mov", ".wmv", ".flv", ".webm", ".mpg", ".mpeg"}


def _parse_folder(name):
    m = _FOLDER_RE.match(name)
    if m:
        return m.group(1).strip(), m.group(2)
    return name, None


def _subdirs(sub):
    base = os.path.join(config.REMOTE_DIR, sub)
    if not os.path.isdir(base):
        return []
    return sorted(d for d in os.listdir(base) if os.path.isdir(os.path.join(base, d)))


def list_movies():
    out = []
    for folder in _subdirs("movies"):
        title, year = _parse_folder(folder)
        meta = tmdb.find_movie(title, year) if tmdb.enabled else None
        out.append({
            "folder": folder,
            "path": os.path.join("movies", folder),
            "title": (meta or {}).get("title") or title,
            "year": (meta or {}).get("year") or year,
            "poster": (meta or {}).get("poster"),
            "tmdb_id": (meta or {}).get("id"),
        })
    return out


def list_shows():
    out = []
    for folder in _subdirs("shows"):
        title, year = _parse_folder(folder)
        meta = tmdb.find_tv(title, year) if tmdb.enabled else None
        out.append({
            "folder": folder,
            "path": os.path.join("shows", folder),
            "title": (meta or {}).get("title") or title,
            "year": (meta or {}).get("year") or year,
            "poster": (meta or {}).get("poster"),
            "tmdb_id": (meta or {}).get("id"),
        })
    return out


def present_episodes(show_folder):
    """Which (season, episode) pairs exist on disk for a show."""
    base = safe_remote_path(os.path.join("shows", show_folder))
    present = []
    if os.path.isdir(base):
        for root, _, files in os.walk(base):
            for fn in files:
                if os.path.splitext(fn)[1].lower() in VIDEO_EXTS:
                    m = _EP_RE.search(fn)
                    if m:
                        present.append({"season": int(m.group(1)), "episode": int(m.group(2))})
    return present


def find_movie_video(movie_folder):
    """Relative path to a movie's video file (for subtitle operations)."""
    base = safe_remote_path(os.path.join("movies", movie_folder))
    if os.path.isdir(base):
        for root, _, files in os.walk(base):
            for fn in sorted(files):
                if os.path.splitext(fn)[1].lower() in VIDEO_EXTS:
                    return os.path.relpath(os.path.join(root, fn), config.REMOTE_DIR)
    return None


def delete(rel_path):
    full = safe_remote_path(rel_path)
    if not os.path.exists(full):
        raise FileNotFoundError(rel_path)
    if os.path.isdir(full):
        shutil.rmtree(full)
    else:
        os.remove(full)