"""Library service: a cached, TMDB-enriched view of the movies/shows on the share.

Listing reads a JSON cache file (fast). Refresh re-scans the share and rewrites it,
re-using already-matched entries so repeat scans make few TMDB calls."""
import os
import re
import json
import time
import shutil
import threading
from backend import config
from backend.core.paths import safe_remote_path
from backend.clients import tmdb
from backend.core import naming
from backend.services import subtitles

_FOLDER_RE = re.compile(r"^(.*?)\((\d{4})\)")
_EP_RE = re.compile(r"[Ss](\d{1,2})[Ee](\d{1,3})(?!\d)")
_JUNK_RE = re.compile(
    r"\b(19\d\d|20\d\d|1080p|720p|2160p|4k|bluray|web[- ]?dl|webrip|hdrip|"
    r"brrip|x264|x265|hevc|remux|dvdrip|unrated|extended|proper|repack)\b", re.IGNORECASE)
SUB_EXTS = {".srt", ".ass", ".ssa", ".sub", ".vtt"}
VIDEO_EXTS = {".mkv", ".mp4", ".avi", ".m4v", ".mov", ".wmv", ".flv", ".webm", ".mpg", ".mpeg"}


def _parse_folder(name):
    m = _FOLDER_RE.match(name)
    if m:
        return m.group(1).strip(), m.group(2)
    # no (year): drop any [..]/(..) junk groups and use what's left
    cleaned = re.sub(r"[\[(][^\])]*[\])]", "", name).strip()
    return (cleaned or name), None


def _clean_title(title):
    t = (title or "").replace(".", " ").replace("_", " ").replace("-", " ")
    t = _JUNK_RE.split(t, maxsplit=1)[0]
    return " ".join(t.split()).strip()


def _find(kind, title, year):
    """TMDB match with fallbacks: year -> no-year -> cleaned-title."""
    if not tmdb.enabled:
        return None
    finder = tmdb.find_movie if kind == "movie" else tmdb.find_tv
    meta = finder(title, year)
    if not meta and year:
        meta = finder(title, None)
    if not meta:
        ct = _clean_title(title)
        if ct and ct.lower() != (title or "").lower():
            meta = finder(ct, None)
    return meta


def _enrich(folder, kind):
    title, year = _parse_folder(folder)
    ov = _overrides().get(folder)
    meta = None
    if ov and tmdb.enabled:
        try:
            meta = tmdb.movie_detail(ov) if kind == "movie" else tmdb.tv_detail(ov)
        except Exception:
            meta = None
    if meta is None:
        meta = _find(kind, title, year)
    sub = "movies" if kind == "movie" else "shows"
    return {
        "folder": folder,
        "path": os.path.join(sub, folder),
        "title": (meta or {}).get("title") or title,
        "year": (meta or {}).get("year") or year,
        "poster": (meta or {}).get("poster"),
        "tmdb_id": (meta or {}).get("id"),
    }


def _subdirs(sub):
    base = os.path.join(config.REMOTE_DIR, sub)
    if not os.path.isdir(base):
        return []
    return sorted(d for d in os.listdir(base) if os.path.isdir(os.path.join(base, d)))


def _load_cache():
    try:
        with open(config.LIBRARY_CACHE_FILE) as f:
            return json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        return {"movies": [], "shows": [], "updated": None}


def _save_cache(c):
    tmp = config.LIBRARY_CACHE_FILE + ".tmp"
    with open(tmp, "w") as f:
        json.dump(c, f, indent=2)
    os.replace(tmp, config.LIBRARY_CACHE_FILE)


_scan_lock = threading.Lock()
_scan_state = {"active": False, "updated": None}


def refresh_async(force=False):
    """Kick off a scan in the background; returns False if one is already running."""
    with _scan_lock:
        if _scan_state["active"]:
            return False
        _scan_state["active"] = True

    def _run():
        try:
            c = scan_and_cache(force)
            _scan_state["updated"] = c["updated"]
        except Exception as e:
            print("library scan error:", e)
        finally:
            _scan_state["active"] = False

    threading.Thread(target=_run, daemon=True).start()
    return True


def scan_status():
    return {"scanning": _scan_state["active"], "updated": _scan_state["updated"]}


def _scan_kind(sub, kind, prev_by_folder, force=False):
    out = []
    for folder in _subdirs(sub):
        prev = prev_by_folder.get(folder)
        if not force and prev and prev.get("tmdb_id"):
            out.append(prev)               # already matched -> keep, no TMDB call
        else:
            out.append(_enrich(folder, kind))  # new/unmatched/forced -> (re)try TMDB
    return out


def _fold_loose_files(sub):
    """Move any loose video file in movies/ or shows/ root into its own folder
    (named after the file), taking same-stem sidecars (e.g. .en.srt) with it,
    so the library always sees it as an item."""
    base = os.path.join(config.REMOTE_DIR, sub)
    if not os.path.isdir(base):
        return
    for name in sorted(os.listdir(base)):
        full = os.path.join(base, name)
        if os.path.isfile(full) and os.path.splitext(name)[1].lower() in VIDEO_EXTS:
            stem = os.path.splitext(name)[0]
            folder = os.path.join(base, stem)
            os.makedirs(folder, exist_ok=True)
            for f in list(os.listdir(base)):
                fp = os.path.join(base, f)
                if os.path.isfile(fp) and (f == name or f.startswith(stem + ".")):
                    shutil.move(fp, os.path.join(folder, f))


def _overrides():
    try:
        with open(config.LIBRARY_OVERRIDES_FILE) as f:
            return json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        return {}


def _save_overrides(d):
    tmp = config.LIBRARY_OVERRIDES_FILE + ".tmp"
    with open(tmp, "w") as f:
        json.dump(d, f, indent=2)
    os.replace(tmp, config.LIBRARY_OVERRIDES_FILE)


def set_override(folder, tmdb_id):
    """Pin a folder to a specific TMDB id and drop it from the cache so the next
    scan re-enriches it via the override."""
    d = _overrides()
    d[folder] = int(tmdb_id)
    _save_overrides(d)
    cache = _load_cache()
    cache["movies"] = [e for e in cache.get("movies", []) if e.get("folder") != folder]
    cache["shows"] = [e for e in cache.get("shows", []) if e.get("folder") != folder]
    _save_cache(cache)


def clear_override(folder):
    d = _overrides()
    if folder in d:
        d.pop(folder)
        _save_overrides(d)


def _canonical_name(kind, title, year):
    return naming.movie_folder(title, year) if kind == "movie" else naming.series_folder(title, year)


def _rename_inside(folder_path, new_base):
    """Rename the largest video + its sidecar subs to <new_base>.<ext> (movies)."""
    video, best = None, -1
    for root, _, files in os.walk(folder_path):
        for fn in files:
            if os.path.splitext(fn)[1].lower() in VIDEO_EXTS:
                fp = os.path.join(root, fn)
                sz = os.path.getsize(fp)
                if sz > best:
                    best, video = sz, fp
    if not video:
        return
    d = os.path.dirname(video)
    old_base = os.path.splitext(os.path.basename(video))[0]
    if old_base == new_base:
        return
    ext = os.path.splitext(video)[1]
    new_video = os.path.join(d, new_base + ext)
    if not os.path.exists(new_video):
        os.rename(video, new_video)
    for f in list(os.listdir(d)):
        if f.startswith(old_base + ".") and os.path.splitext(f)[1].lower() in SUB_EXTS:
            suffix = f[len(old_base):]          # e.g. ".en.srt"
            tgt = os.path.join(d, new_base + suffix)
            if not os.path.exists(tgt):
                os.rename(os.path.join(d, f), tgt)


def _normalize(sub, kind, entry):
    """Rename a matched folder (and, for movies, its inner files) to canonical
    'Title (Year)'. No-op for unmatched entries, already-canonical names, or collisions."""
    if not entry.get("tmdb_id"):
        return entry
    canon = _canonical_name(kind, entry.get("title"), entry.get("year"))
    cur = entry.get("folder")
    if not canon or canon == cur:
        return entry
    base = os.path.join(config.REMOTE_DIR, sub)
    old_path = os.path.join(base, cur)
    new_path = os.path.join(base, canon)
    if not os.path.isdir(old_path) or os.path.exists(new_path):
        return entry
    try:
        os.rename(old_path, new_path)   # folder only; keep inner files' original names
    except OSError as e:
        print("normalize rename failed:", e)
        return entry
    ov = _overrides()
    if cur in ov:
        ov[canon] = ov.pop(cur)
        _save_overrides(ov)
    return {**entry, "folder": canon, "path": os.path.join(sub, canon)}


def scan_and_cache(force=False, migrate_subs=True):
    """migrate_subs=False skips the one-off subtitle rename (a full-share walk) so
    request-path scans like delete() stay fast; background refreshes do it."""
    _fold_loose_files("movies")
    _fold_loose_files("shows")
    cache = _load_cache()
    subs_renamed = cache.get("subs_renamed", False)
    if not subs_renamed and migrate_subs:
        # one-off: Movie.en2.srt -> Movie.2.en.srt so Jellyfin sees the language;
        # only marked done after a clean run on a visible share
        subs_renamed = all([subtitles.upgrade_numbered_tree(os.path.join(config.REMOTE_DIR, sub))
                            for sub in ("movies", "shows")])
    prev_m = {e["folder"]: e for e in cache.get("movies", [])}
    prev_s = {e["folder"]: e for e in cache.get("shows", [])}
    movies = [_normalize("movies", "movie", e) for e in _scan_kind("movies", "movie", prev_m, force)]
    shows = [_normalize("shows", "tv", e) for e in _scan_kind("shows", "tv", prev_s, force)]
    cache = {"movies": movies, "shows": shows, "updated": time.time(), "subs_renamed": subs_renamed}
    _save_cache(cache)
    return cache


def get_cached():
    return _load_cache()   # fast; returns empty if never scanned -- refresh populates it


def present_episodes(show_folder):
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


def find_episode_video(show_folder, season, episode):
    """Largest video under the show folder tagged SxxEyy for this episode
    (largest so a stray sample file never wins)."""
    base = safe_remote_path(os.path.join("shows", show_folder))
    best, best_size = None, -1
    if os.path.isdir(base):
        for root, _, files in os.walk(base):
            for fn in files:
                if os.path.splitext(fn)[1].lower() not in VIDEO_EXTS:
                    continue
                m = _EP_RE.search(fn)
                if m and int(m.group(1)) == season and int(m.group(2)) == episode:
                    fp = os.path.join(root, fn)
                    sz = os.path.getsize(fp)
                    if sz > best_size:
                        best, best_size = fp, sz
    return os.path.relpath(best, config.REMOTE_DIR) if best else None


def find_movie_video(movie_folder):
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
    scan_and_cache(migrate_subs=False)   # keep the cache in sync after a delete