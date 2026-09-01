"""OpenSubtitles.com REST API integration for the torrent backend.

Env vars used:
  OS_API_KEY     - API key from opensubtitles.com -> profile -> API Consumers
  OS_USERNAME    - your opensubtitles.com login
  OS_PASSWORD    - your opensubtitles.com password
  OS_USER_AGENT  - required by the API; identifies this app (default below)
  SUBS_LANG      - default language code(s), e.g. "en"
"""
import os
import re
import time
import struct
import threading
import requests

API = "https://api.opensubtitles.com/api/v1"

OS_API_KEY = os.environ.get("OS_API_KEY", "")
OS_USERNAME = os.environ.get("OS_USERNAME", "")
OS_PASSWORD = os.environ.get("OS_PASSWORD", "")
OS_USER_AGENT = os.environ.get("OS_USER_AGENT", "TorrentRemote/1.0")
SUBS_LANG = os.environ.get("SUBS_LANG", "en")

VIDEO_EXTS = {".mkv", ".mp4", ".avi", ".m4v", ".mov", ".wmv", ".flv", ".webm", ".mpg", ".mpeg"}

subtitles_enabled = bool(OS_API_KEY and OS_USERNAME and OS_PASSWORD)

_token = None
_token_lock = threading.Lock()


def _headers(auth=False):
    h = {"Api-Key": OS_API_KEY, "User-Agent": OS_USER_AGENT, "Content-Type": "application/json"}
    if auth and _token:
        h["Authorization"] = f"Bearer {_token}"
    return h


def login():
    """Get a JWT token (cached). Tokens last ~24h; we re-login on demand / 401."""
    global _token
    with _token_lock:
        r = requests.post(f"{API}/login", json={"username": OS_USERNAME, "password": OS_PASSWORD},
                          headers=_headers(), timeout=20)
        r.raise_for_status()
        _token = r.json().get("token")
        return _token


def compute_moviehash(path):
    """OpenSubtitles hash: 64-bit sum of filesize + first 64KB + last 64KB, as 16 hex chars."""
    fmt = "<q"
    n = struct.calcsize(fmt)
    size = os.path.getsize(path)
    chunk = 65536
    if size < chunk * 2:
        raise ValueError("file too small for moviehash")
    h = size
    with open(path, "rb") as f:
        for _ in range(chunk // n):
            (val,) = struct.unpack(fmt, f.read(n))
            h = (h + val) & 0xFFFFFFFFFFFFFFFF
        f.seek(size - chunk)
        for _ in range(chunk // n):
            (val,) = struct.unpack(fmt, f.read(n))
            h = (h + val) & 0xFFFFFFFFFFFFFFFF
    return "%016x" % h


def query_from_filename(name):
    """Turn a release filename into a rough title for a text search."""
    name = os.path.splitext(os.path.basename(name))[0]
    name = name.replace(".", " ").replace("_", " ").replace("-", " ")
    # cut everything from the first common release marker onward
    name = re.split(
        r"\b(19\d\d|20\d\d|s\d{1,2}e\d{1,2}|season|1080p|720p|2160p|4k|bluray|"
        r"web[- ]?dl|webrip|hdrip|x264|x265|hevc|remux|dvdrip)\b",
        name, maxsplit=1, flags=re.IGNORECASE)[0]
    return " ".join(name.split()).strip()


def search(query=None, languages=None, moviehash=None, season=None, episode=None, limit=20):
    params = {"languages": languages or SUBS_LANG}
    if query:
        params["query"] = query
    if moviehash:
        params["moviehash"] = moviehash
    if season is not None:
        params["season_number"] = season
    if episode is not None:
        params["episode_number"] = episode
    r = requests.get(f"{API}/subtitles", params=params, headers=_headers(), timeout=20)
    r.raise_for_status()
    out = []
    for item in r.json().get("data", [])[:limit]:
        a = item.get("attributes", {})
        files = a.get("files") or []
        if not files:
            continue
        fd = a.get("feature_details", {}) or {}
        out.append({
            "file_id": files[0].get("file_id"),
            "language": a.get("language"),
            "release": a.get("release"),
            "title": fd.get("title"),
            "year": fd.get("year"),
            "downloads": a.get("download_count"),
            "from_hash": bool(a.get("moviehash_match")),
        })
    return out


def _download_link(file_id):
    """POST /download -> temporary link + quota info. Re-login once on 401."""
    if not _token:
        login()
    r = requests.post(f"{API}/download", json={"file_id": file_id}, headers=_headers(auth=True), timeout=20)
    if r.status_code == 401:
        login()
        r = requests.post(f"{API}/download", json={"file_id": file_id}, headers=_headers(auth=True), timeout=20)
    r.raise_for_status()
    j = r.json()
    return j.get("link"), j.get("file_name"), j.get("remaining")


def download(file_id):
    """Return (filename, bytes, remaining_quota) for a subtitle file_id."""
    link, fname, remaining = _download_link(file_id)
    data = requests.get(link, headers={"User-Agent": OS_USER_AGENT}, timeout=30).content
    return fname or "subtitle.srt", data, remaining


def _place(video_file, data, sub_name, lang):
    """Write the subtitle next to the video: Movie.mkv -> Movie.en.srt"""
    base = os.path.splitext(video_file)[0]
    ext = os.path.splitext(sub_name)[1] or ".srt"
    out = f"{base}.{lang}{ext}"
    with open(out, "wb") as f:
        f.write(data)
    return out


def fetch_for_video(video_file, languages=None):
    """Search (hash first, then title) and place the best subtitle next to the video."""
    lang = (languages or SUBS_LANG).split(",")[0]
    try:
        h = compute_moviehash(video_file)
        results = search(moviehash=h, languages=lang)
    except Exception:
        results = []
    if not results:
        q = query_from_filename(video_file)
        results = search(query=q, languages=lang) if q else []
    if not results:
        return {"subtitle": "none"}
    fname, data, remaining = download(results[0]["file_id"])
    placed = _place(video_file, data, fname, lang)
    return {"subtitle": "fetched", "path": placed, "remaining": remaining}


def auto_fetch(path, languages=None):
    """Auto path: `path` may be a single video file or a folder (season pack).
    Fetches subtitles for every video found. Respects the 1 req/sec rate limit."""
    if not subtitles_enabled:
        return {"subtitle": "disabled"}
    videos = []
    if os.path.isdir(path):
        for root, _, files in os.walk(path):
            for fn in files:
                if os.path.splitext(fn)[1].lower() in VIDEO_EXTS:
                    videos.append(os.path.join(root, fn))
    elif os.path.splitext(path)[1].lower() in VIDEO_EXTS:
        videos = [path]
    if not videos:
        return {"subtitle": "no-video"}
    last = None
    for i, v in enumerate(videos):
        if i:
            time.sleep(1.1)  # stay under the 1 req/sec limit
        try:
            last = fetch_for_video(v, languages)
        except Exception as e:
            last = {"subtitle": "error", "error": str(e)}
    return last