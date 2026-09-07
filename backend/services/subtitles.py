"""Subtitle orchestration: search+place, and auto-fetch beside transferred videos."""
import os
import json
import subprocess
import time
from backend import config
from backend.clients import opensubtitles as client
from backend.core.paths import safe_remote_path

VIDEO_EXTS = {".mkv", ".mp4", ".avi", ".m4v", ".mov", ".wmv", ".flv", ".webm", ".mpg", ".mpeg"}


def place(video_file, data, sub_name, lang):
    """Write the subtitle next to the video: Movie.mkv -> Movie.en.srt.
    If that language already exists, add a numeric suffix (Movie.en2.srt, .en3, ...)
    so multiple versions per language are kept instead of overwritten."""
    base = os.path.splitext(video_file)[0]
    ext = os.path.splitext(sub_name)[1] or ".srt"
    out = f"{base}.{lang}{ext}"
    if os.path.exists(out):
        n = 2
        while os.path.exists(f"{base}.{lang}{n}{ext}"):
            n += 1
        out = f"{base}.{lang}{n}{ext}"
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


SUB_EXTS = {".srt", ".ass", ".ssa", ".sub", ".vtt"}


def existing_langs(video_rel):
    """Language codes of subtitle files already sitting next to a video
    (named <base>.<lang>.<ext>), so the app can mark what you already have."""
    video = safe_remote_path(video_rel)
    d = os.path.dirname(video)
    base = os.path.splitext(os.path.basename(video))[0]
    langs = set()
    if os.path.isdir(d):
        for f in os.listdir(d):
            stem, ext = os.path.splitext(f)
            if ext.lower() in SUB_EXTS and stem.startswith(base + "."):
                lang = stem[len(base) + 1:]
                if lang:
                    langs.add(lang.lower())
    return sorted(langs)


# common ISO 639-2/T -> our short codes; extend as needed
_LANG3 = {
    "eng": "en", "spa": "es", "fra": "fr", "fre": "fr", "deu": "de", "ger": "de",
    "ita": "it", "rus": "ru", "por": "pt", "nld": "nl", "dut": "nl", "pol": "pl",
    "srp": "sr", "hrv": "hr", "bos": "bs", "slv": "sl", "ces": "cs", "cze": "cs",
    "jpn": "ja", "kor": "ko", "zho": "zh", "chi": "zh", "ara": "ar", "tur": "tr",
}


def _norm_lang(code):
    if not code:
        return "unknown"
    code = code.lower()
    if len(code) == 2:
        return code
    return _LANG3.get(code, code)


def embedded_langs(video_rel):
    """Subtitle-track languages embedded in the video file itself (via ffprobe)."""
    video = safe_remote_path(video_rel)
    if not os.path.isfile(video):
        return []
    try:
        out = subprocess.run(
            ["ffprobe", "-v", "error", "-select_streams", "s",
             "-show_entries", "stream_tags=language", "-of", "json", video],
            capture_output=True, text=True, timeout=30,
        )
        data = json.loads(out.stdout or "{}")
    except Exception:
        return []
    langs = []
    for st in data.get("streams", []):
        lang = (st.get("tags") or {}).get("language")
        langs.append(_norm_lang(lang))
    # de-dupe, preserve order
    seen = set()
    result = []
    for l in langs:
        if l not in seen:
            seen.add(l)
            result.append(l)
    return result