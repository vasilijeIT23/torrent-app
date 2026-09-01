"""Subtitle orchestration: search+place, and auto-fetch beside transferred videos."""
import os
import time
from backend import config
from backend.clients import opensubtitles as client

VIDEO_EXTS = {".mkv", ".mp4", ".avi", ".m4v", ".mov", ".wmv", ".flv", ".webm", ".mpg", ".mpeg"}


def place(video_file, data, sub_name, lang):
    """Write the subtitle next to the video: Movie.mkv -> Movie.en.srt"""
    base = os.path.splitext(video_file)[0]
    ext = os.path.splitext(sub_name)[1] or ".srt"
    out = f"{base}.{lang}{ext}"
    with open(out, "wb") as f:
        f.write(data)
    return out


def fetch_for_video(video_file, languages=None):
    """Search (hash first, then title) and place the best subtitle next to the video."""
    lang = (languages or config.SUBS_LANG).split(",")[0]
    try:
        results = client.search(moviehash=client.compute_moviehash(video_file), languages=lang)
    except Exception:
        results = []
    if not results:
        q = client.query_from_filename(video_file)
        results = client.search(query=q, languages=lang) if q else []
    if not results:
        return {"subtitle": "none"}
    fname, data, remaining = client.download(results[0]["file_id"])
    placed = place(video_file, data, fname, lang)
    return {"subtitle": "fetched", "path": placed, "remaining": remaining}


def auto_fetch(path, languages=None):
    """`path` may be a single video or a folder (season pack). Respects 1 req/sec."""
    if not client.enabled:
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
            time.sleep(1.1)
        try:
            last = fetch_for_video(v, languages)
        except Exception as e:
            last = {"subtitle": "error", "error": str(e)}
    return last
