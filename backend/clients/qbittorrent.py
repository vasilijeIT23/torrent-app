"""Thin wrapper over the qBittorrent Web API. Keeps the auth cookie in a session."""
import requests
from backend import config

_session = requests.Session()
_session.headers.update({"Referer": config.QBIT_URL})


def login():
    r = _session.post(f"{config.QBIT_URL}/api/v2/auth/login",
                      data={"username": config.QBIT_USER, "password": config.QBIT_PASS}, timeout=10)
    # 200 "Ok." on success; 204/empty when localhost auth is bypassed. Only "Fails." / error is real.
    if r.status_code >= 400 or r.text.strip() == "Fails.":
        raise RuntimeError("qBittorrent login failed - check QBIT_USER / QBIT_PASS")


def request(method, path, **kwargs):
    """Call qBittorrent, logging in and retrying once if the session expired (403)."""
    url = f"{config.QBIT_URL}{path}"
    r = _session.request(method, url, timeout=30, **kwargs)
    if r.status_code == 403:
        login()
        r = _session.request(method, url, timeout=30, **kwargs)
    r.raise_for_status()
    return r


def add(add_data, files=None):
    """Add a torrent. A 409 means it is already present -- treat that as success."""
    url = f"{config.QBIT_URL}/api/v2/torrents/add"
    r = _session.request("POST", url, timeout=30, data=add_data, files=files)
    if r.status_code == 403:
        login()
        r = _session.request("POST", url, timeout=30, data=add_data, files=files)
    if r.status_code == 409:
        return r  # already in qBittorrent -- fine, we'll read its files by hash
    r.raise_for_status()
    return r


def info(category):
    return request("GET", "/api/v2/torrents/info", params={"category": category}).json()


def get(hashval):
    """The torrent's info dict, or None if qBittorrent doesn't have it."""
    found = request("GET", "/api/v2/torrents/info", params={"hashes": hashval}).json()
    return found[0] if found else None


def files(hashval):
    return request("GET", "/api/v2/torrents/files", params={"hash": hashval}).json()


def set_priority(hashval, ids, priority):
    if not ids:
        return None
    id_str = "|".join(str(i) for i in ids)
    return request("POST", "/api/v2/torrents/filePrio",
                   data={"hash": hashval, "id": id_str, "priority": priority})


def resume(hashval):
    # 4.x uses /resume, 5.x uses /start -- try both
    last = None
    for path in ("/api/v2/torrents/resume", "/api/v2/torrents/start"):
        try:
            return request("POST", path, data={"hashes": hashval})
        except Exception as e:
            last = e
    raise RuntimeError(f"could not resume torrent: {last}")


def delete(hashval, delete_files=True):
    return request("POST", "/api/v2/torrents/delete",
                   data={"hashes": hashval, "deleteFiles": "true" if delete_files else "false"})