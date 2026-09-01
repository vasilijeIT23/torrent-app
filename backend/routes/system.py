from flask import Blueprint, jsonify
from backend import config
from backend.clients import opensubtitles

bp = Blueprint("system", __name__)


@bp.get("/health")
def health():
    return jsonify(status="ok", subtitles=opensubtitles.enabled)


@bp.get("/destinations")
def destinations():
    return jsonify(list(config.DESTINATIONS.keys()))
