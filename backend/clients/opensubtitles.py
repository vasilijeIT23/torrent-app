"""OpenSubtitles.com REST API client: login, search, download, moviehash."""
import os
import re
import struct
import threading
import requests
from backend import config

API = "https://api.opensubtitles.com/api/v1"

enabled = bool(config.OS_API_KEY and config.OS_USERNAME and config.OS_PASSWORD)

_token = None
_token_lock = threading.Lock()


def _headers(auth=False):
    h = {"Api-Key": config.OS_API_KEY, "User-Agent": config.OS_USER_AGENT,
         "Content-Type": "application/json"}
    if auth and _token:
        h["Authorization"] = f"Bearer {_token}"
    return h


def login():
    global _token
    with _token_lock:
        r = requests.post(f"{API}/login",
                          json={"username": config.OS_USERNAME, "password": config.OS_PASSWORD},
                          headers=_headers(), timeout=20)
        r.raise_for_status()
        _token = r.json().get("token")
        return _token


def compute_moviehash(path):
    """OS hash: 64-bit sum of filesize + first 64KB + last 64KB, as 16 hex chars."""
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
    name = os.path.splitext(os.path.basename(name))[0]
    name = name.replace(".", " ").replace("_", " ").replace("-", " ")
    name = re.split(
        r"\b(19\d\d|20\d\d|s\d{1,2}e\d{1,2}|season|1080p|720p|2160p|4k|bluray|"
        r"web[- ]?dl|webrip|hdrip|x264|x265|hevc|remux|dvdrip)\b",
        name, maxsplit=1, flags=re.IGNORECASE)[0]
    return " ".join(name.split()).strip()


def search(query=None, languages=None, moviehash=None, season=None, episode=None, tmdb_id=None, imdb_id=None,
           parent_tmdb_id=None, limit=20):
    """tmdb_id is a movie's or a single episode's id; for a show's episodes pass the
    show's id as parent_tmdb_id together with season/episode."""
    params = {"languages": languages or config.SUBS_LANG}
    if query:
        params["query"] = query
    if moviehash:
        params["moviehash"] = moviehash
    if tmdb_id:
        params["tmdb_id"] = tmdb_id
    if parent_tmdb_id:
        params["parent_tmdb_id"] = parent_tmdb_id
    if imdb_id:
        params["imdb_id"] = imdb_id
    if season is not None:
        params["season_number"] = season
    if episode is not None:
        params["episode_number"] = episode
    # OpenSubtitles 301-redirects if query params aren't alphabetical, and the
    # redirect drops the Api-Key header -> empty results. Pre-sort to avoid it.
    ordered = dict(sorted((k, v) for k, v in params.items() if v is not None))
    r = requests.get(f"{API}/subtitles", params=ordered, headers=_headers(), timeout=20)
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
    if not _token:
        login()
    r = requests.post(f"{API}/download", json={"file_id": file_id},
                      headers=_headers(auth=True), timeout=20)
    if r.status_code == 401:
        login()
        r = requests.post(f"{API}/download", json={"file_id": file_id},
                          headers=_headers(auth=True), timeout=20)
    r.raise_for_status()
    j = r.json()
    return j.get("link"), j.get("file_name"), j.get("remaining")


def download(file_id):
    """Return (filename, bytes, remaining_quota) for a subtitle file_id."""
    link, fname, remaining = _download_link(file_id)
    data = requests.get(link, headers={"User-Agent": config.OS_USER_AGENT}, timeout=30).content
    return fname or "subtitle.srt", data, remaining