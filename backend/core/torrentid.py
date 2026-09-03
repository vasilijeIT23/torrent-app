"""Compute a torrent's v1 infohash so we can key metadata to it at add-time."""
import re
import base64
import hashlib


def infohash_from_magnet(magnet):
    m = re.search(r"xt=urn:btih:([0-9a-zA-Z]+)", magnet or "")
    if not m:
        return None
    h = m.group(1)
    if len(h) == 40:
        return h.lower()
    if len(h) == 32:  # base32-encoded
        try:
            return base64.b32decode(h.upper()).hex()
        except Exception:
            return None
    return h.lower()


def _decode(data, i):
    """Minimal bencode decoder -> (value, next_index)."""
    t = data[i:i + 1]
    if t == b"i":
        e = data.index(b"e", i)
        return int(data[i + 1:e]), e + 1
    if t == b"l":
        i += 1
        out = []
        while data[i:i + 1] != b"e":
            v, i = _decode(data, i)
            out.append(v)
        return out, i + 1
    if t == b"d":
        i += 1
        out = {}
        while data[i:i + 1] != b"e":
            k, i = _decode(data, i)
            v, i = _decode(data, i)
            out[k] = v
        return out, i + 1
    colon = data.index(b":", i)
    n = int(data[i:colon])
    start = colon + 1
    return data[start:start + n], start + n


def infohash_from_torrent(data):
    """SHA-1 of the raw bytes of the top-level 'info' value."""
    if data[0:1] != b"d":
        raise ValueError("not a bencoded dict")
    i = 1
    while data[i:i + 1] != b"e":
        key, i = _decode(data, i)
        v_start = i
        _, i = _decode(data, i)
        if key == b"info":
            return hashlib.sha1(data[v_start:i]).hexdigest()
    raise ValueError("no info dict in torrent")