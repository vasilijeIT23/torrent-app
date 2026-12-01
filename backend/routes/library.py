from flask import Blueprint, request, jsonify
from backend.services import library

bp = Blueprint("library", __name__)


@bp.get("/library/movies")
def library_movies():
    return jsonify(library.get_cached().get("movies", []))


@bp.get("/library/shows")
def library_shows():
    return jsonify(library.get_cached().get("shows", []))


@bp.post("/library/refresh")
def library_refresh():
    force = request.args.get("force") in ("1", "true", "yes")
    started = library.refresh_async(force)
    return jsonify(started=started, **library.scan_status())


@bp.get("/library/status")
def library_status():
    return jsonify(library.scan_status())


@bp.get("/library/show/episodes")
def library_show_episodes():
    folder = request.args.get("folder", "")
    if not folder:
        return jsonify(error="missing folder"), 400
    return jsonify(library.present_episodes(folder))


@bp.get("/library/show/episode/video")
def library_episode_video():
    folder = request.args.get("folder", "")
    season = request.args.get("season", type=int)
    episode = request.args.get("episode", type=int)
    if not folder or season is None or episode is None:
        return jsonify(error="folder, season and episode required"), 400
    return jsonify(path=library.find_episode_video(folder, season, episode))


@bp.get("/library/movie/video")
def library_movie_video():
    folder = request.args.get("folder", "")
    if not folder:
        return jsonify(error="missing folder"), 400
    return jsonify(path=library.find_movie_video(folder))


@bp.post("/library/delete")
def library_delete():
    data = request.get_json(silent=True) or {}
    rel = data.get("path")
    if not rel:
        return jsonify(error="missing path"), 400
    try:
        library.delete(rel)
    except FileNotFoundError:
        return jsonify(error="not found"), 404
    except ValueError:
        return jsonify(error="invalid path"), 400
    return jsonify(status="deleted", path=rel)


@bp.post("/library/override")
def library_set_override():
    data = request.get_json(silent=True) or {}
    folder = data.get("folder")
    tmdb_id = data.get("tmdb_id")
    if not folder or not tmdb_id:
        return jsonify(error="folder and tmdb_id required"), 400
    library.set_override(folder, tmdb_id)
    library.refresh_async()
    return jsonify(status="ok", **library.scan_status())


@bp.post("/library/override/clear")
def library_clear_override():
    data = request.get_json(silent=True) or {}
    folder = data.get("folder")
    if not folder:
        return jsonify(error="folder required"), 400
    library.clear_override(folder)
    library.refresh_async()
    return jsonify(status="ok")