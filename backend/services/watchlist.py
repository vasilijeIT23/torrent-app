"""App-owned watchlist: a local JSON list of TMDB movies. Seeded from Letterboxd
(import) and from Discover (add). Each entry is TMDB-enriched for display."""
import os
import json
import time
import threading
from backend import config
from backend.clients import tmdb
from backend.clients import letterboxd


def _load():
    try:
        with open(config.WATCHLIST_FILE) as f:
            return json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        return []


def _save(items):
    tmp = config.WATCHLIST_FILE + ".tmp"
    with open(tmp, "w") as f:
        json.dump(items, f, indent=2)
    os.replace(tmp, config.WATCHLIST_FILE)


def _entry(tmdb_id, media_type="movie"):
    meta = None
    if tmdb.enabled:
        meta = tmdb.tv_detail(tmdb_id) if media_type == "tv" else tmdb.movie_detail(tmdb_id)
    return {
        "tmdb_id": int(tmdb_id),
        "media_type": media_type,
        "title": (meta or {}).get("title"),
        "year": (meta or {}).get("year"),
        "poster": (meta or {}).get("poster"),
    }


def get():
    items = _load()
    from backend.services import library
    lib = library.get_cached()
    on_disc = {e.get("tmdb_id") for e in (lib.get("movies", []) + lib.get("shows", [])) if e.get("tmdb_id")}
    for it in items:
        it["on_disc"] = it.get("tmdb_id") in on_disc
    return items


def add(tmdb_id, media_type="movie"):
    tmdb_id = int(tmdb_id)
    items = _load()
    if any(i.get("tmdb_id") == tmdb_id for i in items):
        return items
    items.append(_entry(tmdb_id, media_type))
    _save(items)
    return items


def remove(tmdb_id):
    tmdb_id = int(tmdb_id)
    items = [i for i in _load() if i.get("tmdb_id") != tmdb_id]
    _save(items)
    return items


_import_lock = threading.Lock()
_import_state = {"active": False, "added": 0, "total": 0, "error": None}


def import_status():
    return dict(_import_state)


def import_letterboxd(username):
    with _import_lock:
        if _import_state["active"]:
            return False
        _import_state.update(active=True, added=0, total=0, error=None)

    def _run():
        try:
            slugs = letterboxd.watchlist_slugs(username)
            _import_state["total"] = len(slugs)
            have = {i.get("tmdb_id") for i in _load()}
            for slug in slugs:
                try:
                    tid = letterboxd.tmdb_id_for_slug(slug)
                    if tid and tid not in have:
                        add(tid)          # enriches + saves
                        have.add(tid)
                        _import_state["added"] += 1
                except Exception:
                    pass
                time.sleep(0.4)           # be gentle on Letterboxd
        except Exception as e:
            _import_state["error"] = str(e)
        finally:
            _import_state["active"] = False

    threading.Thread(target=_run, daemon=True).start()
    return True