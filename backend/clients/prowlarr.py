"""Thin wrapper over the Prowlarr search API."""
import requests
from backend import config


def search(query, limit=None):
    r = requests.get(f"{config.PROWLARR_URL}/api/v1/search",
                     params={"query": query, "type": "search", "limit": limit or config.SEARCH_LIMIT},
                     headers={"X-Api-Key": config.PROWLARR_API_KEY}, timeout=30)
    r.raise_for_status()
    return r.json()
