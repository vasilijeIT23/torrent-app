"""All configuration in one place. Reads .env (from the project root) once."""
import os

try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass

# Prowlarr
PROWLARR_URL = os.environ.get("PROWLARR_URL", "http://prowlarr:9696").rstrip("/")
PROWLARR_API_KEY = os.environ.get("PROWLARR_API_KEY", "")

# qBittorrent
QBIT_URL = os.environ.get("QBIT_URL", "http://qbittorrent:8080").rstrip("/")
QBIT_USER = os.environ.get("QBIT_USER", "admin")
QBIT_PASS = os.environ.get("QBIT_PASS", "")
QBIT_CATEGORY = os.environ.get("QBIT_CATEGORY", "torrent-app")

# search
SEARCH_LIMIT = int(os.environ.get("SEARCH_LIMIT", "50"))

# paths + transfer
QBIT_DOWNLOAD_ROOT = os.environ.get("QBIT_DOWNLOAD_ROOT", "/downloads")
HOST_DOWNLOAD_ROOT = os.environ.get("HOST_DOWNLOAD_ROOT", "/srv/torrents/downloads")
REMOTE_DIR = os.environ.get("REMOTE_DIR", "/srv/torrents/remote")
POLL_INTERVAL = int(os.environ.get("POLL_INTERVAL", "10"))
STATE_FILE = os.environ.get("TRANSFER_STATE_FILE", "transfers.json")
LIBRARY_CACHE_FILE = os.environ.get("LIBRARY_CACHE_FILE", "library.json")
LIBRARY_OVERRIDES_FILE = os.environ.get("LIBRARY_OVERRIDES_FILE", "library_overrides.json")
WATCHLIST_FILE = os.environ.get("WATCHLIST_FILE", "watchlist.json")
PORT = int(os.environ.get("PORT", "5001"))
AUTH_TOKEN = os.environ.get("AUTH_TOKEN", "")  # shared secret; empty = auth off
TMDB_API_KEY = "7b5ac2b3faecb75990f98cf933706153"
TMDB_IMG_BASE = "https://image.tmdb.org/t/p/w500"

# destination tag -> subfolder on the share
DESTINATIONS = {"movies": "movies", "shows": "shows"}

# OpenSubtitles
OS_API_KEY = os.environ.get("OS_API_KEY", "")
OS_USERNAME = os.environ.get("OS_USERNAME", "")
OS_PASSWORD = os.environ.get("OS_PASSWORD", "")
OS_USER_AGENT = os.environ.get("OS_USER_AGENT", "")
SUBS_LANG = os.environ.get("SUBS_LANG", "en")