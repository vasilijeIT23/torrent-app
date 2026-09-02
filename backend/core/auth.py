"""Shared-secret auth. Enabled only when AUTH_TOKEN is set; /health stays open."""
import hmac
from flask import request, jsonify
from backend import config

OPEN_PATHS = {"/health"}


def _supplied_token():
    tok = request.headers.get("X-Auth-Token")
    if not tok:
        auth = request.headers.get("Authorization", "")
        if auth.startswith("Bearer "):
            tok = auth[7:]
    return tok


def check_auth():
    """before_request hook: return None to allow, or a 401 response to reject."""
    if not config.AUTH_TOKEN:          # no token configured -> auth disabled (dev)
        return None
    if request.path in OPEN_PATHS:
        return None
    supplied = _supplied_token()
    if not supplied or not hmac.compare_digest(supplied, config.AUTH_TOKEN):
        return jsonify(error="unauthorized"), 401
    return None


def auth_status():
    return ("auth: ENABLED (token required)" if config.AUTH_TOKEN
            else "auth: DISABLED (set AUTH_TOKEN in .env to require a token)")