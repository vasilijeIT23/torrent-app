"""Transfer state persisted to a small JSON file, keyed by torrent hash."""
import os
import json
import threading
from backend import config

_lock = threading.Lock()


def state_lock():
    return _lock


def load_state():
    try:
        with open(config.STATE_FILE) as f:
            return json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        return {}


def save_state(state):
    tmp = config.STATE_FILE + ".tmp"
    with open(tmp, "w") as f:
        json.dump(state, f, indent=2)
    os.replace(tmp, config.STATE_FILE)
