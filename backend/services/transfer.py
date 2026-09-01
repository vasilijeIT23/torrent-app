"""Transfer service: poll qBittorrent, push finished torrents to the share, fetch subs."""
import os
import time
import shutil
import subprocess
from backend import config
from backend.core import state as state_mod
from backend.core.paths import to_host_path
from backend.clients import qbittorrent
from backend.clients import opensubtitles
from backend.services import subtitles as subs_service


def dest_dir_for(tags):
    """Pick the target subfolder from a torrent's tags; fall back to the share root."""
    tagset = {x.strip().lower() for x in (tags or "").split(",") if x.strip()}
    for key, sub in config.DESTINATIONS.items():
        if key in tagset:
            return os.path.join(config.REMOTE_DIR, sub)
    return config.REMOTE_DIR


def transfer_files(src, dest_dir):
    if not os.path.exists(src):
        raise FileNotFoundError(src)
    os.makedirs(dest_dir, exist_ok=True)
    try:
        subprocess.run(["rsync", "-a", src, dest_dir + "/"], check=True)
    except FileNotFoundError:
        dest = os.path.join(dest_dir, os.path.basename(src.rstrip("/")))
        if os.path.isdir(src):
            shutil.copytree(src, dest, dirs_exist_ok=True)
        else:
            shutil.copy2(src, dest)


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
                    cur = st.get(h, {}).get("transfer")
                    if not done:
                        if cur != "downloading":
                            st[h] = {"name": t.get("name"), "transfer": "downloading"}
                            changed = True
                        continue
                    if cur in ("done", "transferring"):
                        continue
                    dest_dir = dest_dir_for(t.get("tags"))
                    st[h] = {"name": t.get("name"), "transfer": "transferring",
                             "dest": os.path.basename(dest_dir)}
                    state_mod.save_state(st)
                    try:
                        src_host = to_host_path(t.get("content_path"))
                        transfer_files(src_host, dest_dir)
                        st[h]["transfer"] = "done"
                        if opensubtitles.enabled:
                            placed = os.path.join(dest_dir, os.path.basename(src_host.rstrip("/")))
                            sub = subs_service.auto_fetch(placed)
                            st[h]["subtitle"] = sub.get("subtitle")
                            if sub.get("remaining") is not None:
                                st[h]["subs_remaining"] = sub["remaining"]
                    except Exception as e:
                        st[h]["transfer"] = "error"
                        st[h]["error"] = str(e)
                    changed = True
                if changed:
                    state_mod.save_state(st)
        except Exception as e:
            print("poll error:", e)
        time.sleep(config.POLL_INTERVAL)
