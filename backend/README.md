# Torrent backend

Run from the **project root** (the folder that contains `backend/` and `.env`):

    source venv/bin/activate
    python -m backend.app

`.env` stays at the project root and is loaded automatically.
State (`transfers.json`) is written to the project root.

## Layout
- `config.py`   – all env vars in one place
- `clients/`    – thin API wrappers (qbittorrent, prowlarr, opensubtitles)
- `services/`   – logic (transfer + poller, subtitles)
- `core/`       – shared plumbing (paths, state)
- `routes/`     – HTTP endpoints as blueprints (system, torrents, subtitles)
- `app.py`      – Flask app factory + poller startup
