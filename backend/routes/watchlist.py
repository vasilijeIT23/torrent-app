from flask import Blueprint, request, jsonify
from backend.services import watchlist

bp = Blueprint("watchlist", __name__)


@bp.get("/watchlist")
def watchlist_get():
    return jsonify(watchlist.get())


@bp.post("/watchlist/add")
def watchlist_add():
    data = request.get_json(silent=True) or {}
    tmdb_id = data.get("tmdb_id")
    if not tmdb_id:
        return jsonify(error="tmdb_id required"), 400
    media_type = data.get("media_type", "movie")
    return jsonify(watchlist.add(tmdb_id, media_type))


@bp.post("/watchlist/remove")
def watchlist_remove():
    data = request.get_json(silent=True) or {}
    tmdb_id = data.get("tmdb_id")
    if not tmdb_id:
        return jsonify(error="tmdb_id required"), 400
    return jsonify(watchlist.remove(tmdb_id))


@bp.post("/watchlist/import")
def watchlist_import():
    data = request.get_json(silent=True) or {}
    username = (data.get("username") or "").strip()
    if not username:
        return jsonify(error="username required"), 400
    started = watchlist.import_letterboxd(username)
    return jsonify(started=started, **watchlist.import_status())


@bp.get("/watchlist/import/status")
def watchlist_import_status():
    return jsonify(watchlist.import_status())