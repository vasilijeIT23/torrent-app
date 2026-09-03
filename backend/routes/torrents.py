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

    results = []
    for it in prowlarr.search(query):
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

    infohash = None
    if magnet:
        infohash = torrentid.infohash_from_magnet(magnet)
        add_data["urls"] = magnet
        qbittorrent.add(add_data)
    elif torrent_url:
        tr = requests.get(torrent_url, timeout=30)
        tr.raise_for_status()
        infohash = torrentid.infohash_from_torrent(tr.content)
        qbittorrent.add(add_data, files={"torrents": ("file.torrent", tr.content)})
    else:
        return jsonify(error="provide magnetUrl or downloadUrl"), 400

    if infohash:
        with state_mod.state_lock():
            st = state_mod.load_state()
            rec = st.get(infohash, {})
            rec["meta"] = meta
            rec.setdefault("transfer", "downloading")
            st[infohash] = rec
            state_mod.save_state(st)

    return jsonify(status="added", hash=infohash, dest=tags or "root")