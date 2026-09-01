"""Path helpers: keep everything inside the share, translate container<->host paths."""
import os
from backend import config


def safe_remote_path(rel):
    """Resolve an app-supplied path (relative to the share root) and refuse escapes."""
    root = os.path.realpath(config.REMOTE_DIR)
    full = os.path.realpath(os.path.join(root, (rel or "").lstrip("/")))
    if full != root and not full.startswith(root + os.sep):
        raise ValueError("path escapes the share root")
    return full


def to_host_path(qbit_path):
    """Translate a path qBittorrent reports (container view) to the host filesystem."""
    if qbit_path and qbit_path.startswith(config.QBIT_DOWNLOAD_ROOT):
        return config.HOST_DOWNLOAD_ROOT + qbit_path[len(config.QBIT_DOWNLOAD_ROOT):]
    return qbit_path
