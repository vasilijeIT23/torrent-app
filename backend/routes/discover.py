from flask import Blueprint, request, jsonify
from backend.clients import tmdb

bp = Blueprint("discover", __name__)


def _guard():
    if not tmdb.enabled:
        return jsonify(error="TMDB not configured"), 400
    return None


@bp.get("/discover/browse")
def discover_browse():
    if (g := _guard()):
        return g
    return jsonify(tmdb.browse())


@bp.get("/discover/search")
def discover_search():
    if (g := _guard()):
        return g
    q = request.args.get("q", "").strip()
    if not q:
        return jsonify(error="missing ?q="), 400
    return jsonify(tmdb.search(q))


@bp.get("/discover/movie/<int:movie_id>")
def discover_movie(movie_id):
    if (g := _guard()):
        return g
    return jsonify(tmdb.movie_detail(movie_id))


@bp.get("/discover/tv/<int:tv_id>")
def discover_tv(tv_id):
    if (g := _guard()):
        return g
    return jsonify(tmdb.tv_detail(tv_id))


@bp.get("/discover/tv/<int:tv_id>/season/<int:season_number>")
def discover_tv_season(tv_id, season_number):
    if (g := _guard()):
        return g
    return jsonify(tmdb.tv_season(tv_id, season_number))


@bp.get("/discover/tv/<int:tv_id>/season/<int:season_number>/episode/<int:episode_number>")
def discover_tv_episode(tv_id, season_number, episode_number):
    if (g := _guard()):
        return g
    return jsonify(tmdb.tv_episode(tv_id, season_number, episode_number))