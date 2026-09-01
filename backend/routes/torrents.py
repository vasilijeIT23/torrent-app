from flask import Blueprint, request, jsonify
import requests
from backend import config
from backend.clients import prowlarr, qbittorrent
from backend.core import state as state_mod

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
