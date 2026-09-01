import os
import json
import time
import shutil
import subprocess
import threading
import requests
from flask import Flask, request, jsonify

try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass

# --- Config (override via environment / .env) ---
PROWLARR_URL = os.environ.get("PROWLARR_URL", "http://prowlarr:9696").rstrip("/")
PROWLARR_API_KEY = os.environ.get("PROWLARR_API_KEY", "")
QBIT_URL = os.environ.get("QBIT_URL", "http://qbittorrent:8080").rstrip("/")
QBIT_USER = os.environ.get("QBIT_USER", "admin")
QBIT_PASS = os.environ.get("QBIT_PASS", "")
QBIT_CATEGORY = os.environ.get("QBIT_CATEGORY", "torrent-app")
SEARCH_LIMIT = int(os.environ.get("SEARCH_LIMIT", "50"))

QBIT_DOWNLOAD_ROOT = os.environ.get("QBIT_DOWNLOAD_ROOT", "/downloads")
HOST_DOWNLOAD_ROOT = os.environ.get("HOST_DOWNLOAD_ROOT", "/srv/torrents/downloads")
REMOTE_DIR = os.environ.get("REMOTE_DIR", "/srv/torrents/remote")
POLL_INTERVAL = int(os.environ.get("POLL_INTERVAL", "10"))
STATE_FILE = os.environ.get("TRANSFER_STATE_FILE", "transfers.json")
PORT = int(os.environ.get("PORT", "5001"))

# destination key (app sends this / qBittorrent tag) -> subfolder on the share
DESTINATIONS = {
    "movies": "movies",
    "shows": "shows",
}

app = Flask(__name__)

_qbit = requests.Session()
_qbit.headers.update({"Referer": QBIT_URL})


def qbit_login():
    r = _qbit.post(f"{QBIT_URL}/api/v2/auth/login",
                   data={"username": QBIT_USER, "password": QBIT_PASS}, timeout=10)
    if r.status_code >= 400 or r.text.strip() == "Fails.":
        raise RuntimeError("qBittorrent login failed - check QBIT_USER / QBIT_PASS")


def qbit_request(method, path, **kwargs):
    url = f"{QBIT_URL}{path}"
    r = _qbit.request(method, url, timeout=30, **kwargs)
    if r.status_code == 403:
        qbit_login()
        r = _qbit.request(method, url, timeout=30, **kwargs)
    r.raise_for_status()
    return r


_state_lock = threading.Lock()


def load_state():
    try:
        with open(STATE_FILE) as f:
            return json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        return {}


def save_state(state):
    tmp = STATE_FILE + ".tmp"
    with open(tmp, "w") as f:
        json.dump(state, f, indent=2)
    os.replace(tmp, STATE_FILE)


def to_host_path(qbit_path):
    if qbit_path and qbit_path.startswith(QBIT_DOWNLOAD_ROOT):
        return HOST_DOWNLOAD_ROOT + qbit_path[len(QBIT_DOWNLOAD_ROOT):]
    return qbit_path


def dest_dir_for(tags):
    """Pick the target subfolder from a torrent's tags; fall back to the share root."""
    tagset = {x.strip().lower() for x in (tags or "").split(",") if x.strip()}
    for key, sub in DESTINATIONS.items():
        if key in tagset:
            return os.path.join(REMOTE_DIR, sub)
    return REMOTE_DIR


def transfer_files(src, dest_dir):
    if not os.path.exists(src):
        raise FileNotFoundError(src)
    os.makedirs(dest_dir, exist_ok=True)   # creates movies/ or shows/ on the share if needed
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
            r = qbit_request("GET", "/api/v2/torrents/info", params={"category": QBIT_CATEGORY})
            with _state_lock:
                state = load_state()
                changed = False
                for t in r.json():
                    h = t.get("hash")
                    done = (t.get("progress") or 0) >= 1.0
                    cur = state.get(h, {}).get("transfer")
                    if not done:
                        if cur != "downloading":
                            state[h] = {"name": t.get("name"), "transfer": "downloading"}
                            changed = True
                        continue
                    if cur in ("done", "transferring"):
                        continue
                    dest_dir = dest_dir_for(t.get("tags"))
                    state[h] = {"name": t.get("name"), "transfer": "transferring",
                                "dest": os.path.basename(dest_dir)}
                    save_state(state)
                    try:
                        transfer_files(to_host_path(t.get("content_path")), dest_dir)
                        state[h]["transfer"] = "done"
                    except Exception as e:
                        state[h]["transfer"] = "error"
                        state[h]["error"] = str(e)
                    changed = True
                if changed:
                    save_state(state)
        except Exception as e:
            print("poll error:", e)
        time.sleep(POLL_INTERVAL)


@app.get("/health")
def health():
    return jsonify(status="ok")


@app.get("/destinations")
def destinations():
    return jsonify(list(DESTINATIONS.keys()))


@app.get("/search")
def search():
    q = request.args.get("q", "").strip()
    if not q:
        return jsonify(error="missing ?q="), 400
    r = requests.get(f"{PROWLARR_URL}/api/v1/search",
                     params={"query": q, "type": "search", "limit": SEARCH_LIMIT},
                     headers={"X-Api-Key": PROWLARR_API_KEY}, timeout=30)
    r.raise_for_status()
    results = []
    for it in r.json():
        if it.get("protocol") and it["protocol"] != "torrent":
            continue
        results.append({
            "title": it.get("title"), "size": it.get("size"),
            "seeders": it.get("seeders"), "leechers": it.get("leechers"),
            "indexer": it.get("indexer"), "magnetUrl": it.get("magnetUrl"),
            "downloadUrl": it.get("downloadUrl"), "infoUrl": it.get("infoUrl"),
        })
    results.sort(key=lambda x: (x["seeders"] or 0), reverse=True)
    return jsonify(results)


@app.post("/download")
def download():
    data = request.get_json(silent=True) or {}
    magnet = data.get("magnetUrl")
    torrent_url = data.get("downloadUrl")
    dest = (data.get("dest") or "").strip().lower()
    tags = dest if dest in DESTINATIONS else ""

    add_data = {"category": QBIT_CATEGORY}
    if tags:
        add_data["tags"] = tags

    if magnet:
        add_data["urls"] = magnet
        qbit_request("POST", "/api/v2/torrents/add", data=add_data)
        return jsonify(status="added", via="magnet", dest=tags or "root")
    if torrent_url:
        tr = requests.get(torrent_url, timeout=30)
        tr.raise_for_status()
        qbit_request("POST", "/api/v2/torrents/add",
                     files={"torrents": ("file.torrent", tr.content)}, data=add_data)
        return jsonify(status="added", via="file", dest=tags or "root")
    return jsonify(error="provide magnetUrl or downloadUrl"), 400


@app.get("/status")
def status():
    r = qbit_request("GET", "/api/v2/torrents/info", params={"category": QBIT_CATEGORY})
    state = load_state()
    out = []
    for t in r.json():
        h = t.get("hash")
        out.append({
            "name": t.get("name"), "hash": h, "state": t.get("state"),
            "progress": round((t.get("progress") or 0) * 100, 1),
            "dlspeed": t.get("dlspeed"), "eta": t.get("eta"), "size": t.get("size"),
            "tags": t.get("tags"),
            "transfer": state.get(h, {}).get("transfer", "pending"),
        })
    return jsonify(out)


if __name__ == "__main__":
    threading.Thread(target=poll_and_transfer, daemon=True).start()
    app.run(host="0.0.0.0", port=PORT)
