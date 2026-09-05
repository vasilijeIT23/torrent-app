"""Flask app factory. Run from the project root:  python -m backend.app"""
import threading
from flask import Flask
from backend import config
from backend.core.auth import check_auth, auth_status
from backend.routes.system import bp as system_bp
from backend.routes.torrents import bp as torrents_bp
from backend.routes.subtitles import bp as subtitles_bp
from backend.routes.discover import bp as discover_bp
from backend.routes.library import bp as library_bp
from backend.routes.watchlist import bp as watchlist_bp
from backend.services.transfer import poll_and_transfer


def create_app():
    app = Flask(__name__)
    app.before_request(check_auth)          # shared-secret gate on every request
    app.register_blueprint(system_bp)
    app.register_blueprint(torrents_bp)
    app.register_blueprint(subtitles_bp)
    app.register_blueprint(discover_bp)
    app.register_blueprint(library_bp)
    app.register_blueprint(watchlist_bp)
    return app


def start_poller():
    threading.Thread(target=poll_and_transfer, daemon=True).start()


app = create_app()

if __name__ == "__main__":
    print(auth_status())
    start_poller()
    app.run(host="0.0.0.0", port=config.PORT)