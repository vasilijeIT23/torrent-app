import time
from flask import Blueprint, request, jsonify
import requests
from backend import config
from backend.clients import prowlarr, qbittorrent
from backend.core import state as state_mod
from backend.core import torrentid

bp = Blueprint("torrents", __name__)


@bp.get("/search")
def search():
    q = request.args.get("q", "").strip()
    if not q:
        return jsonify(error="missing ?q="), 400
    results = []
    for it in prowlarr.search(q):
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


_SUB_HINT = ("multi", "msub", "subbed", "subs", "vostfr", "esub", "hardsub", "softsub")


def _subs_hint(name):
    low = (name or "").lower()
    return any(k in low for k in _SUB_HINT)


def _indexer_ids():
    """?exclude_indexers=2,4 (the providers the app has switched off) -> ids of the
    remaining Prowlarr indexers to search; None = search all of them."""
    raw = request.args.get("exclude_indexers", "")
    excluded = {int(x) for x in raw.split(",") if x.strip().isdigit()}
    if not excluded:
        return None
    return [i["id"] for i in prowlarr.indexers() if i["id"] not in excluded]


@bp.get("/torrents/indexers")
def torrents_indexers():
    return jsonify(sorted(prowlarr.indexers(), key=lambda i: (i["name"] or "").lower()))


@bp.get("/torrents/search")
def torrents_search():
    """Targeted search driven by TMDB metadata (title/year, or show + season/episode)."""
    title = request.args.get("title", "").strip()
    if not title:
        return jsonify(error="missing title"), 400
    year = request.args.get("year")
    mtype = request.args.get("type", "movie")
    season = request.args.get("season", type=int)
    episode = request.args.get("episode", type=int)

    if mtype == "tv" and season is not None and episode is not None:
        query = f"{title} S{season:02d}E{episode:02d}"
    elif mtype == "tv" and season is not None:
        query = f"{title} S{season:02d}"
    elif year:
        query = f"{title} {year}"
    else:
        query = title

    indexer_ids = _indexer_ids()
    if indexer_ids == []:
        return jsonify(query=query, results=[])

    results = []
    for it in prowlarr.search(query, indexer_ids=indexer_ids):
        if it.get("protocol") and it["protocol"] != "torrent":
            continue
        name = it.get("title") or ""
        results.append({
            "title": name, "size": it.get("size"),
            "seeders": it.get("seeders"), "leechers": it.get("leechers"),
            "indexer": it.get("indexer"),
            "magnetUrl": it.get("magnetUrl"), "downloadUrl": it.get("downloadUrl"),
            "infoUrl": it.get("infoUrl"),
            "hasSubs": _subs_hint(name),
        })
    results.sort(key=lambda x: (x["seeders"] or 0), reverse=True)
    return jsonify(query=query, results=results)


@bp.post("/download")
def download():
    data = request.get_json(silent=True) or {}
    magnet = data.get("magnetUrl")
    torrent_url = data.get("downloadUrl")
    dest = (data.get("dest") or "").strip().lower()
    tags = dest if dest in config.DESTINATIONS else ""

    add_data = {"category": config.QBIT_CATEGORY}
    if tags:
        add_data["tags"] = tags

    if magnet:
        add_data["urls"] = magnet
        qbittorrent.add(add_data)
        return jsonify(status="added", via="magnet", dest=tags or "root")
    if torrent_url:
        tr = requests.get(torrent_url, timeout=30)
        tr.raise_for_status()
        qbittorrent.add(add_data, files={"torrents": ("file.torrent", tr.content)})
        return jsonify(status="added", via="file", dest=tags or "root")
    return jsonify(error="provide magnetUrl or downloadUrl"), 400


@bp.get("/status")
def status():
    data = qbittorrent.info(config.QBIT_CATEGORY)
    st = state_mod.load_state()
    out = []
    for t in data:
        h = t.get("hash")
        rec = st.get(h, {})
        out.append({
            "name": t.get("name"), "hash": h, "state": t.get("state"),
            "progress": round((t.get("progress") or 0) * 100, 1),
            "dlspeed": t.get("dlspeed"), "eta": t.get("eta"), "size": t.get("size"),
            "tags": t.get("tags"),
            "transfer": rec.get("transfer", "pending"),
            "subtitle": rec.get("subtitle"),
        })
    return jsonify(out)


@bp.post("/torrents/start")
def torrents_start():
    """Add a chosen torrent and remember its canonical metadata for Jellyfin naming."""
    data = request.get_json(silent=True) or {}
    magnet = data.get("magnetUrl")
    torrent_url = data.get("downloadUrl")
    meta = {
        "type": data.get("type"),
        "title": data.get("title"),
        "year": data.get("year"),
        "season": data.get("season"),
        "episode": data.get("episode"),
    }
    dest = (data.get("dest") or "").strip().lower()
    if not dest:
        dest = {"movie": "movies", "tv": "shows"}.get(meta.get("type"), "")
    tags = dest if dest in config.DESTINATIONS else ""
    add_data = {"category": config.QBIT_CATEGORY}
    if tags:
        add_data["tags"] = tags

    if not magnet and not torrent_url:
        return jsonify(error="provide magnetUrl or downloadUrl"), 400
    infohash, _ = _add_and_hash(add_data, magnet, torrent_url)

    if infohash:
        try:
            qbittorrent.resume(infohash)   # in case it was added paused by a prior inspect
        except Exception:
            pass
        with state_mod.state_lock():
            st = state_mod.load_state()
            rec = st.get(infohash, {})
            rec["meta"] = meta
            rec.setdefault("transfer", "downloading")
            rec.pop("picker_added", None)   # started for real: /torrents/discard must leave it alone
            st[infohash] = rec
            state_mod.save_state(st)

    return jsonify(status="added", hash=infohash, dest=tags or "root")


_INSPECT_WAIT = 10  # seconds inspect waits for a magnet's file list; the app then polls /torrents/files


def _meta_from(data):
    return {
        "type": data.get("type"), "title": data.get("title"), "year": data.get("year"),
        "season": data.get("season"), "episode": data.get("episode"),
    }


def _dest_tag(meta, data):
    dest = (data.get("dest") or "").strip().lower()
    if not dest:
        dest = {"movie": "movies", "tv": "shows"}.get(meta.get("type"), "")
    return dest if dest in config.DESTINATIONS else ""


def _resolve(magnet, torrent_url):
    """What to hand qBittorrent: ("magnet", link), ("file", torrent bytes) or (None, None).

    Prowlarr wraps most indexers' downloads in a proxy http URL that may either
    return .torrent bytes OR redirect to a real magnet: (The Pirate Bay always does).
    And its magnetUrl field is usually that same proxy, not a raw magnet. So: use a
    real magnet if we already have one; otherwise fetch the proxy WITHOUT following
    redirects and branch on what comes back."""
    if magnet and magnet.startswith("magnet:"):
        return "magnet", magnet
    url = torrent_url or magnet
    if not url:
        return None, None
    r = requests.get(url, timeout=30, allow_redirects=False)
    if r.is_redirect or r.status_code in (301, 302, 303, 307, 308):
        location = r.headers.get("Location", "")
        if location.startswith("magnet:"):
            return "magnet", location
        # redirect to another http(s) location -> follow it once for the torrent
        r = requests.get(location, timeout=30)
    r.raise_for_status()
    return "file", r.content


def _drop_without_metadata(infohash, only_stopped):
    """Remove an earlier add of this magnet that never got its file list, so it can be
    added again with the right start mode (e.g. one a previous inspect left stopped,
    which would never fetch it). Nothing is lost: no metadata means no data yet."""
    t = qbittorrent.get(infohash)
    if not t or t.get("has_metadata", True):
        return
    if only_stopped and not (t.get("state") or "").startswith(("stopped", "paused")):
        return
    qbittorrent.delete(infohash, False)
    for _ in range(20):   # deleting is async; re-adding too early would just 409
        if not qbittorrent.get(infohash):
            return
        time.sleep(0.25)


def _add_and_hash(add_data, magnet, torrent_url, inspect=False):
    """Add a torrent to qBittorrent; returns (infohash, new) -- new = it wasn't
    in qBittorrent before (one dropped for lacking metadata counts as new).

    inspect=True adds it without downloading anything, so the file list can be
    picked first: a .torrent is added stopped (its file list is already in it), a
    magnet runs until its metadata arrives and then stops -- a stopped magnet never
    talks to peers, so it would never get a file list."""
    kind, src = _resolve(magnet, torrent_url)
    if kind == "magnet":
        infohash = torrentid.infohash_from_magnet(src)
        if infohash:
            # inspect leaves a magnet that is still fetching alone; a real start needs a
            # fresh add, or the stop-at-metadata condition would halt it again
            _drop_without_metadata(infohash, only_stopped=inspect)
        new = not (infohash and qbittorrent.get(infohash))
        data = dict(add_data, urls=src)
        if inspect:
            data["stopCondition"] = "MetadataReceived"
        qbittorrent.add(data)
        return infohash, new
    if kind == "file":
        infohash = torrentid.infohash_from_torrent(src)
        new = not qbittorrent.get(infohash)
        data = dict(add_data, paused="true", stopped="true") if inspect else add_data
        qbittorrent.add(data, files={"torrents": ("file.torrent", src)})
        return infohash, new
    return None, False


def _files_payload(infohash, files):
    return {"hash": infohash, "ready": bool(files),
            "files": [{"id": i, "name": f.get("name"), "size": f.get("size")}
                      for i, f in enumerate(files)]}


@bp.post("/torrents/inspect")
def torrents_inspect():
    """Add the torrent without downloading, wait briefly for its file list, and return
    it (nothing pre-selected). ready=False: keep polling /torrents/files."""
    data = request.get_json(silent=True) or {}
    magnet = data.get("magnetUrl")
    torrent_url = data.get("downloadUrl")
    meta = _meta_from(data)
    tag = _dest_tag(meta, data)

    add_data = {"category": config.QBIT_CATEGORY}
    if tag:
        add_data["tags"] = tag

    if not magnet and not torrent_url:
        return jsonify(error="provide magnetUrl or downloadUrl"), 400
    infohash, new = _add_and_hash(add_data, magnet, torrent_url, inspect=True)
    if not infohash:
        return jsonify(error="could not determine torrent infohash"), 400

    with state_mod.state_lock():
        st = state_mod.load_state()
        rec = st.get(infohash, {})
        rec["meta"] = meta
        if new:
            # only the picker has it so far: Cancel may remove it again (/torrents/discard).
            # A torrent that was already there keeps its state (e.g. done stays done).
            rec["transfer"] = "inspecting"
            rec["picker_added"] = True
        st[infohash] = rec
        state_mod.save_state(st)

    # magnets need peers before they have a file list
    files = []
    for _ in range(_INSPECT_WAIT):
        try:
            files = qbittorrent.files(infohash)
        except Exception:
            files = []
        if files:
            break
        time.sleep(1)
    return jsonify(_files_payload(infohash, files))


@bp.get("/torrents/files")
def torrents_files():
    """The file list of an inspected torrent, once its metadata has arrived."""
    h = request.args.get("hash", "").strip().lower()
    if not h:
        return jsonify(error="missing hash"), 400
    if not qbittorrent.get(h):
        return jsonify(error="torrent is no longer in qBittorrent"), 404
    return jsonify(_files_payload(h, qbittorrent.files(h)))


@bp.post("/torrents/commit")
def torrents_commit():
    """Keep only the ticked files, skip the rest, and start the download."""
    data = request.get_json(silent=True) or {}
    h = data.get("hash")
    selected = data.get("selected") or []
    if not h:
        return jsonify(error="missing hash"), 400
    if not selected:
        return jsonify(error="select at least one file"), 400

    files = qbittorrent.files(h)
    all_ids = list(range(len(files)))
    keep = set(selected)
    unwanted = [i for i in all_ids if i not in keep]

    qbittorrent.set_priority(h, unwanted, 0)   # 0 = do not download
    qbittorrent.set_priority(h, list(keep), 1)  # 1 = normal
    qbittorrent.resume(h)

    with state_mod.state_lock():
        st = state_mod.load_state()
        rec = st.get(h, {})
        rec["transfer"] = "downloading"
        rec.pop("picker_added", None)
        st[h] = rec
        state_mod.save_state(st)

    return jsonify(status="started", hash=h, downloading=len(keep), skipped=len(unwanted))


@bp.post("/torrents/discard")
def torrents_discard():
    """File picker cancelled: remove the torrent again, but only if the picker added it
    and nothing has been downloaded -- one that was already in qBittorrent, or has been
    started since, is kept."""
    data = request.get_json(silent=True) or {}
    h = (data.get("hash") or "").strip().lower()
    if not h:
        return jsonify(error="hash required"), 400
    with state_mod.state_lock():
        if not state_mod.load_state().get(h, {}).get("picker_added"):
            return jsonify(status="kept")
    t = qbittorrent.get(h)
    if t and (t.get("downloaded") or 0) > 0:
        return jsonify(status="kept")
    if t:
        qbittorrent.delete(h, True)
    with state_mod.state_lock():
        st = state_mod.load_state()
        if st.pop(h, None) is not None:
            state_mod.save_state(st)
    return jsonify(status="removed")


@bp.post("/torrents/remove")
def torrents_remove():
    data = request.get_json(silent=True) or {}
    h = data.get("hash")
    if not h:
        return jsonify(error="hash required"), 400
    try:
        qbittorrent.delete(h, True)   # stop seeding + delete the LOCAL copy (share copy stays)
    except Exception as e:
        return jsonify(error=str(e)), 500
    with state_mod.state_lock():
        st = state_mod.load_state()
        if h in st:
            st.pop(h)
            state_mod.save_state(st)
    return jsonify(status="removed")