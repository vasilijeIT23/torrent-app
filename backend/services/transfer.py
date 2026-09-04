"""Transfer service: poll qBittorrent, restructure finished torrents into the
Jellyfin library on the share, fetch subs. Every download is placed inside a folder."""
import os
import time
import shutil
import subprocess
from backend import config
from backend.core import state as state_mod
from backend.core import naming
from backend.core.paths import to_host_path
from backend.clients import qbittorrent
from backend.clients import opensubtitles
from backend.services import subtitles as subs_service
from backend.services import library

VIDEO_EXTS = {".mkv", ".mp4", ".avi", ".m4v", ".mov", ".wmv", ".flv", ".webm", ".mpg", ".mpeg"}


def dest_dir_for(tags):
    tagset = {x.strip().lower() for x in (tags or "").split(",") if x.strip()}
    for key, sub in config.DESTINATIONS.items():
        if key in tagset:
            return os.path.join(config.REMOTE_DIR, sub)
    return config.REMOTE_DIR


def _largest_video(path):
    if os.path.isfile(path):
        return path if os.path.splitext(path)[1].lower() in VIDEO_EXTS else None
    best, best_size = None, -1
    for root, _, files in os.walk(path):
        for fn in files:
            if os.path.splitext(fn)[1].lower() in VIDEO_EXTS:
                fp = os.path.join(root, fn)
                sz = os.path.getsize(fp)
                if sz > best_size:
                    best, best_size = fp, sz
    return best


def _copy_file(src, dest_path):
    os.makedirs(os.path.dirname(dest_path), exist_ok=True)
    try:
        subprocess.run(["rsync", "-a", src, dest_path], check=True)
    except FileNotFoundError:
        shutil.copy2(src, dest_path)


def _copy_tree(src, dest_dir):
    os.makedirs(os.path.dirname(dest_dir), exist_ok=True)
    try:
        subprocess.run(["rsync", "-a", src.rstrip("/") + "/", dest_dir + "/"], check=True)
    except FileNotFoundError:
        shutil.copytree(src, dest_dir, dirs_exist_ok=True)


def place(src_host, meta, fallback_dir):
    """Place the finished content on the share. ALWAYS returns a path inside a folder.

    - With metadata: Jellyfin-named single video (movies/Title (Year)/... or shows/.../S..E..).
    - Fallback (no usable metadata): a folder torrent is copied as its folder; a LOOSE
      file is wrapped in a folder named after the file so the library always sees it."""
    video = _largest_video(src_host)

    if meta and video:
        ext = os.path.splitext(video)[1]
        mtype = meta.get("type")
        rel = None
        if mtype == "movie":
            rel = naming.movie_path(meta.get("title"), meta.get("year"), ext)
        elif mtype == "tv" and meta.get("season") is not None and meta.get("episode") is not None:
            rel = naming.episode_path(meta.get("title"), meta.get("year"),
                                      meta["season"], meta["episode"], ext)
        if rel:
            dest = os.path.join(config.REMOTE_DIR, rel)
            _copy_file(video, dest)
            return dest

    # ---- fallback: guarantee a folder ----
    if os.path.isdir(src_host):
        dest_dir = os.path.join(fallback_dir, os.path.basename(src_host.rstrip("/")))
        _copy_tree(src_host, dest_dir)
        return _largest_video(dest_dir) or dest_dir

    # loose single file -> wrap in a folder named after its stem
    fname = os.path.basename(src_host)
    stem = os.path.splitext(fname)[0]
    dest = os.path.join(fallback_dir, stem, fname)
    _copy_file(src_host, dest)
    return dest


def poll_and_transfer():
    while True:
        try:
            data = qbittorrent.info(config.QBIT_CATEGORY)
            with state_mod.state_lock():
                st = state_mod.load_state()
                changed = False
                for t in data:
                    h = t.get("hash")
                    done = (t.get("progress") or 0) >= 1.0
                    rec = st.get(h, {})
                    cur = rec.get("transfer")
                    if not done:
                        if cur != "downloading":
                            rec["name"] = t.get("name")
                            rec["transfer"] = "downloading"
                            st[h] = rec
                            changed = True
                        continue
                    if cur in ("done", "transferring"):
                        continue
                    rec["name"] = t.get("name")
                    rec["transfer"] = "transferring"
                    st[h] = rec
                    state_mod.save_state(st)
                    try:
                        src_host = to_host_path(t.get("content_path"))
                        placed = place(src_host, rec.get("meta"), dest_dir_for(t.get("tags")))
                        rec["transfer"] = "done"
                        rec["path"] = placed
                        if opensubtitles.enabled:
                            sub = subs_service.auto_fetch(placed)
                            rec["subtitle"] = sub.get("subtitle")
                            if sub.get("remaining") is not None:
                                rec["subs_remaining"] = sub["remaining"]
                        try:
                            library.refresh_async()
                        except Exception as le:
                            print("library refresh error:", le)
                    except Exception as e:
                        rec["transfer"] = "error"
                        rec["error"] = str(e)
                    st[h] = rec
                    changed = True
                if changed:
                    state_mod.save_state(st)
        except Exception as e:
            print("poll error:", e)
        time.sleep(config.POLL_INTERVAL)