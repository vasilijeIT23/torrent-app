"""TMDB v3 client: multi-search + movie/TV/season detail, with a small TTL cache."""
import time
import requests
from backend import config

BASE = "https://api.themoviedb.org/3"

enabled = bool(config.TMDB_API_KEY)

_cache = {}
_TTL = 3600  # detail lookups rarely change; cache an hour


def _get(path, **params):
    params["api_key"] = config.TMDB_API_KEY
    r = requests.get(f"{BASE}{path}", params=params, timeout=20)
    r.raise_for_status()
    return r.json()


def _img(path):
    return config.TMDB_IMG_BASE + path if path else None


def _img185(path):
    return "https://image.tmdb.org/t/p/w185" + path if path else None


def _cached(key, fn):
    now = time.time()
    hit = _cache.get(key)
    if hit and hit[0] > now:
        return hit[1]
    val = fn()
    _cache[key] = (now + _TTL, val)
    return val


def _summary(it, mt=None):
    mt = mt or it.get("media_type")
    date = it.get("release_date") or it.get("first_air_date") or ""
    return {
        "id": it.get("id"),
        "media_type": mt,
        "title": it.get("title") or it.get("name"),
        "year": (date[:4] or None) if date else None,
        "overview": it.get("overview"),
        "poster": _img(it.get("poster_path")),
        "rating": it.get("vote_average"),
    }


def _people(people, limit=10):
    return [{"name": c.get("name"), "character": c.get("character"),
             "photo": _img185(c.get("profile_path"))}
            for c in (people or [])[:limit]]


def _cast_and_director(credits):
    cast = _people(credits.get("cast"))
    director = next((c.get("name") for c in (credits.get("crew") or [])
                     if c.get("job") == "Director"), None)
    return cast, director


def search(query):
    data = _get("/search/multi", query=query, include_adult="false")
    return [_summary(it) for it in data.get("results", [])
            if it.get("media_type") in ("movie", "tv")]


def movie_detail(movie_id):
    def fetch():
        it = _get(f"/movie/{movie_id}", append_to_response="credits,external_ids")
        cast, director = _cast_and_director(it.get("credits") or {})
        d = _summary(it, "movie")
        d.update({
            "runtime": it.get("runtime"),
            "genres": [g["name"] for g in it.get("genres", [])],
            "tagline": it.get("tagline"),
            "backdrop": _img(it.get("backdrop_path")),
            "imdb_id": it.get("imdb_id") or (it.get("external_ids") or {}).get("imdb_id"),
            "director": director,
            "cast": cast,
        })
        return d
    return _cached(f"movie:{movie_id}", fetch)


def tv_detail(tv_id):
    def fetch():
        it = _get(f"/tv/{tv_id}", append_to_response="credits,external_ids")
        cast, _ = _cast_and_director(it.get("credits") or {})
        d = _summary(it, "tv")
        d.update({
            "genres": [g["name"] for g in it.get("genres", [])],
            "backdrop": _img(it.get("backdrop_path")),
            "imdb_id": (it.get("external_ids") or {}).get("imdb_id"),
            "creators": [c.get("name") for c in it.get("created_by", [])],
            "cast": cast,
            "number_of_seasons": it.get("number_of_seasons"),
            "number_of_episodes": it.get("number_of_episodes"),
            "seasons": [
                {"season_number": s.get("season_number"), "name": s.get("name"),
                 "episode_count": s.get("episode_count"), "air_date": s.get("air_date"),
                 "overview": s.get("overview"), "poster": _img(s.get("poster_path"))}
                for s in it.get("seasons", [])
            ],
        })
        return d
    return _cached(f"tv:{tv_id}", fetch)


def tv_season(tv_id, season_number):
    def fetch():
        it = _get(f"/tv/{tv_id}/season/{season_number}")
        return {
            "season_number": it.get("season_number"), "name": it.get("name"),
            "episodes": [
                {"episode_number": e.get("episode_number"), "name": e.get("name"),
                 "overview": e.get("overview"), "air_date": e.get("air_date"),
                 "runtime": e.get("runtime"), "still": _img(e.get("still_path"))}
                for e in it.get("episodes", [])
            ],
        }
    return _cached(f"tv:{tv_id}:s:{season_number}", fetch)


def tv_episode(tv_id, season_number, episode_number):
    def fetch():
        it = _get(f"/tv/{tv_id}/season/{season_number}/episode/{episode_number}",
                  append_to_response="credits")
        credits = it.get("credits") or {}
        cast, director = _cast_and_director(credits)
        return {
            "id": it.get("id"),
            "show_id": tv_id,
            "season_number": it.get("season_number"),
            "episode_number": it.get("episode_number"),
            "title": it.get("name"),
            "overview": it.get("overview"),
            "air_date": it.get("air_date"),
            "runtime": it.get("runtime"),
            "rating": it.get("vote_average"),
            "still": _img(it.get("still_path")),
            "director": director,
            "cast": cast,
            "guest_stars": _people(credits.get("guest_stars") or it.get("guest_stars")),
        }
    return _cached(f"tv:{tv_id}:s:{season_number}:e:{episode_number}", fetch)


def find_movie(title, year=None):
    params = {"query": title}
    if year:
        params["year"] = year
    data = _get("/search/movie", **params)
    results = data.get("results") or []
    if not results:
        return None
    best = next((r for r in results if (r.get("title") or "").lower() == title.lower()), results[0])
    return _summary(best, "movie")


def find_tv(title, year=None):
    params = {"query": title}
    if year:
        params["first_air_date_year"] = year
    data = _get("/search/tv", **params)
    results = data.get("results") or []
    if not results:
        return None
    best = next((r for r in results if (r.get("name") or "").lower() == title.lower()), results[0])
    return _summary(best, "tv")


def _list(path, media_type, limit=20):
    data = _get(path)
    return [_summary(it, media_type) for it in (data.get("results") or [])[:limit]]


def browse():
    def build():
        return {
            "popular_movies": _list("/movie/popular", "movie"),
            "upcoming_movies": _list("/movie/upcoming", "movie"),
            "popular_tv": _list("/tv/popular", "tv"),
            "returning_tv": _list("/tv/on_the_air", "tv"),
            "airing_tv": _list("/tv/airing_today", "tv"),
        }
    return _cached("browse", build)