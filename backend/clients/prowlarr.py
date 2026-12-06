"""Thin wrapper over the Prowlarr API."""
import requests
from backend import config


def _get(path, params=None):
    r = requests.get(f"{config.PROWLARR_URL}{path}", params=params,
                     headers={"X-Api-Key": config.PROWLARR_API_KEY}, timeout=30)
    r.raise_for_status()
    return r.json()


def search(query, limit=None, indexer_ids=None):
    """indexer_ids limits the search to those indexers; None searches all of them."""
    params = {"query": query, "type": "search", "limit": limit or config.SEARCH_LIMIT}
    if indexer_ids is not None:
        params["indexerIds"] = list(indexer_ids)
    return _get("/api/v1/search", params)


def indexers():
    """Torrent indexers switched on in Prowlarr: [{id, name}]."""
    return [{"id": i["id"], "name": i.get("name")} for i in _get("/api/v1/indexer")
            if i.get("enable") and i.get("protocol") == "torrent"]
