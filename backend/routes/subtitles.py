import os
from flask import Blueprint, request, jsonify
from backend.clients import opensubtitles
from backend.services import subtitles as subs
from backend.core.paths import safe_remote_path

bp = Blueprint("subtitles", __name__)


@bp.get("/subtitles/search")
def subtitles_search():
    if not opensubtitles.enabled:
        return jsonify(error="subtitles not configured"), 400
    q = request.args.get("q")
    lang = request.args.get("lang", opensubtitles.config.SUBS_LANG)
    season = request.args.get("season", type=int)
    episode = request.args.get("episode", type=int)
    video_path = request.args.get("video_path")
    moviehash = None
    if video_path:
        try:
            moviehash = opensubtitles.compute_moviehash(safe_remote_path(video_path))
        except Exception:
            moviehash = None
    return jsonify(opensubtitles.search(query=q, languages=lang, moviehash=moviehash,
                                        season=season, episode=episode))


@bp.post("/subtitles/download")
def subtitles_download():
    if not opensubtitles.enabled:
        return jsonify(error="subtitles not configured"), 400
    data = request.get_json(silent=True) or {}
    file_id = data.get("file_id")
    if not file_id:
        return jsonify(error="missing file_id"), 400
    lang = (data.get("lang") or opensubtitles.config.SUBS_LANG).split(",")[0]
    fname, content, remaining = opensubtitles.download(file_id)

    video_path = data.get("video_path")
    target_dir = data.get("target_dir")
    if video_path:
        placed = subs.place(safe_remote_path(video_path), content, fname, lang)
    else:
        d = safe_remote_path(target_dir or "")
        os.makedirs(d, exist_ok=True)
        placed = os.path.join(d, fname)
        with open(placed, "wb") as f:
            f.write(content)
    return jsonify(status="downloaded", path=placed, remaining=remaining)


@bp.get("/subtitles/existing")
def subtitles_existing():
    vp = request.args.get("video_path")
    if not vp:
        return jsonify(error="missing video_path"), 400
    sidecar = subs.existing_langs(vp)
    embedded = subs.embedded_langs(vp)
    combined = sorted(set(sidecar) | set(embedded))
    return jsonify(languages=combined, sidecar=sidecar, embedded=embedded)