import os
import threading

bind = f"0.0.0.0:{os.environ.get('PORT', '5000')}"
workers = 1        # MUST be 1: the transfer poller has to run exactly one instance
threads = 8        # endpoints are I/O-bound (qBit/TMDB/OpenSubtitles) -> threads for concurrency
timeout = 180      # inspect waits ~20s for metadata; give plenty of headroom


def post_worker_init(worker):
    # start the background transfer poller inside the (single) worker
    from backend.services.transfer import poll_and_transfer
    threading.Thread(target=poll_and_transfer, daemon=True).start()