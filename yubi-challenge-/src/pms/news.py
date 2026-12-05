"""Optional live sector headlines (off by default). Display only: never feeds a decision."""
import time
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET

FEED = "https://news.google.com/rss/search?"
LIMIT = 1_000_000
_cache = {}


def parse(payload, limit=5):
    if len(payload) > LIMIT or b"<!DOCTYPE" in payload or b"<!ENTITY" in payload:
        raise ValueError("refusing suspicious or oversized feed")
    items = []
    for item in ET.fromstring(payload).iter("item"):
        link = item.findtext("link", "")
        if link.startswith("https://"):
            items.append(dict(title=item.findtext("title", ""), link=link,
                              date=item.findtext("pubDate", "")))
    return items[:limit]


def sector_headlines(sector, ttl=900):
    cached = _cache.get(sector)
    if cached and time.time() - cached[0] < ttl:
        return cached[1]
    query = urllib.parse.urlencode(
        {"q": f"India {sector} sector stocks", "hl": "en-IN", "gl": "IN", "ceid": "IN:en"})
    with urllib.request.urlopen(FEED + query, timeout=5) as response:
        items = parse(response.read(LIMIT + 1))
    _cache[sector] = (time.time(), items)
    return items
