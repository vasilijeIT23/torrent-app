"""Subtitle orchestration: search+place, and auto-fetch beside transferred videos."""
import os
import re
import json
import subprocess
import time
from backend import config
from backend.clients import opensubtitles as client
from backend.core.paths import safe_remote_path

VIDEO_EXTS = {".mkv", ".mp4", ".avi", ".m4v", ".mov", ".wmv", ".flv", ".webm", ".mpg", ".mpeg"}
SUB_EXTS = {".srt", ".ass", ".ssa", ".sub", ".vtt"}
# Jellyfin sidecar flags that can follow the language (Movie.en.forced.srt)
_SUB_FLAGS = {"forced", "foreign", "default", "sdh", "hi", "cc"}
# old duplicate naming from place(): Movie.en2.srt / Movie.pt-BR3.srt
_LEGACY_NUMBERED = re.compile(r"^([A-Za-z]{2}(?:-[A-Za-z]{2})?)(\d+)$")


def place(video_file, data, sub_name, lang):
    """Write the subtitle next to the video: Movie.mkv -> Movie.en.srt.
    If that language already exists, number the extra copy *before* the language
    (Movie.2.en.srt, Movie.3.en.srt, ...): Jellyfin takes the language from the last
    dot-part, so it still reads these as English (with "2", "3" as the track title)."""
    upgrade_numbered(os.path.dirname(video_file))
    base = os.path.splitext(video_file)[0]
    ext = os.path.splitext(sub_name)[1] or ".srt"
    out = f"{base}.{lang}{ext}"
    if os.path.exists(out):
        n = 2
        while os.path.exists(f"{base}.{n}.{lang}{ext}"):
            n += 1
        out = f"{base}.{n}.{lang}{ext}"
    with open(out, "wb") as f:
        f.write(data)
    return out


def upgrade_numbered(folder, dry_run=False, failed=None):
    """Rename subs from the old duplicate naming (Movie.en2.srt) to the Jellyfin-readable
    one (Movie.2.en.srt). Only renames when the un-numbered sibling (Movie.en.srt) is
    there too or the code is a language we know, i.e. files place() numbered -- never
    unrelated names like Movie.cd2.srt. Returns [(old, new)]; paths it could not
    list/rename go into `failed` (if given)."""
    try:
        names = os.listdir(folder)
    except OSError:
        if failed is not None and os.path.exists(folder):
            failed.append(folder)
        return []
    bases = [os.path.splitext(f)[0] for f in names if os.path.splitext(f)[1].lower() in VIDEO_EXTS]
    done = []
    for f in names:
        stem, ext = os.path.splitext(f)
        if ext.lower() not in SUB_EXTS:
            continue
        for base in bases:
            m = stem.startswith(base + ".") and _LEGACY_NUMBERED.match(stem[len(base) + 1:])
            if not m or int(m.group(2)) < 2:
                continue
            lang, n = m.group(1), int(m.group(2))
            src = os.path.join(folder, f)
            dst = os.path.join(folder, f"{base}.{n}.{lang}{ext}")
            known = lang.lower() in _LANG3.values() or os.path.exists(os.path.join(folder, f"{base}.{lang}{ext}"))
            if known and not os.path.exists(dst):
                if not dry_run:
                    try:
                        os.rename(src, dst)
                    except OSError as e:
                        print("subtitle rename failed:", e)
                        if failed is not None:
                            failed.append(src)
                        break
                done.append((src, dst))
            break
    return done


def upgrade_numbered_tree(root):
    """upgrade_numbered() for every folder under root (one-off library migration).
    True only if root was there and every folder was listed and renamed cleanly,
    so an unmounted share or a locked file means "try again next scan"."""
    if not os.path.isdir(root):
        return False
    failed = []
    for d, _, _ in os.walk(root, onerror=failed.append):
        upgrade_numbered(d, failed=failed)
    return not failed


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


def search(query=None, languages=None, tmdb_id=None, parent_tmdb_id=None,
           season=None, episode=None, video_path=None):
    """Hash matches for the actual file first (when we have it), then the id/title
    search, de-duplicated by file_id."""
    results = []
    if video_path:
        try:
            moviehash = client.compute_moviehash(safe_remote_path(video_path))
            # only true hash matches: the rest of a hash-only search isn't filtered by show/episode
            results = [r for r in client.search(moviehash=moviehash, languages=languages) if r["from_hash"]]
        except Exception:
            results = []
    if query or tmdb_id or parent_tmdb_id:
        seen = {r["file_id"] for r in results}
        results += [r for r in client.search(query=query, languages=languages, tmdb_id=tmdb_id,
                                             parent_tmdb_id=parent_tmdb_id, season=season,
                                             episode=episode)
                    if r["file_id"] not in seen]
    return results


def _sidecar_lang(suffix):
    """Language of a sidecar from what follows the video name: 'en', '2.en',
    'en.forced' and legacy 'en2' -> 'en'; None when there is no language part."""
    for part in reversed(suffix.lower().split(".")):
        if not part or part.isdigit() or part in _SUB_FLAGS:
            continue
        m = _LEGACY_NUMBERED.match(part)
        return m.group(1) if m else part
    return None


def existing_langs(video_rel):
    """Language codes of subtitle files already sitting next to a video
    (named <base>[.<n>].<lang>.<ext>), so the app can mark what you already have."""
    video = safe_remote_path(video_rel)
    d = os.path.dirname(video)
    base = os.path.splitext(os.path.basename(video))[0]
    langs = set()
    if os.path.isdir(d):
        for f in os.listdir(d):
            stem, ext = os.path.splitext(f)
            if ext.lower() in SUB_EXTS and stem.startswith(base + "."):
                lang = _sidecar_lang(stem[len(base) + 1:])
                if lang:
                    langs.add(lang)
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