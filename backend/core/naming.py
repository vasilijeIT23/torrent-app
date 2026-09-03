"""Build Jellyfin-conventional library paths from canonical metadata.

Movies:  movies/Title (Year)/Title (Year).ext
Shows:   shows/Show (Year)/Season 01/Show S01E02.ext

All paths are relative to the share root; the transfer step joins REMOTE_DIR.
"""
import os
import re

_ILLEGAL = re.compile(r'[<>:"/\\|?*\x00-\x1f]')


def sanitize(name):
    """Strip filesystem-illegal characters; never return empty."""
    cleaned = _ILLEGAL.sub("", name or "").strip().rstrip(".")
    return cleaned or "Unknown"


def _titled(title, year):
    base = sanitize(title)
    return f"{base} ({year})" if year else base


def movie_folder(title, year):
    return _titled(title, year)


def movie_path(title, year, ext):
    folder = movie_folder(title, year)
    return os.path.join("movies", folder, folder + ext)


def series_folder(title, year):
    return _titled(title, year)


def season_folder(season):
    return f"Season {int(season):02d}"


def episode_basename(title, season, episode):
    return f"{sanitize(title)} S{int(season):02d}E{int(episode):02d}"


def episode_path(title, year, season, episode, ext):
    return os.path.join("shows", series_folder(title, year),
                        season_folder(season), episode_basename(title, season, episode) + ext)