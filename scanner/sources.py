"""Where the radar listens. Every source returns a list of Post dicts:
{"id": str, "source": str, "url": str, "title": str, "text": str, "created": int (unix), "score": int}
All sources are free and need no API key.
"""
import html
import json
import re
import time
import urllib.parse
import urllib.request

UA = "OpportunityRadar/1.0 (+https://github.com)"

# Phrases people use when they want something that doesn't exist yet.
NEED_PHRASES = [
    "i would pay for",
    "i'd pay for",
    "is there an app",
    "is there a tool",
    "i wish there was",
    "i wish there were",
    "someone should build",
    "someone should make",
    "why is there no",
    "does anyone know a tool",
    "looking for a tool",
    "there has to be a better way",
]

NEED_RE = re.compile(
    r"(would pay|i'?d pay|is there (an|a) (app|tool|service|website|way)|i wish there (was|were)|"
    r"someone should (build|make)|why is there no|looking for (an|a) (app|tool|service)|"
    r"better way to|so frustrat|drives me crazy|hate (using|that)|nothing (exists|out there)|"
    r"spreadsheet|manually|takes (me )?hours)",
    re.I,
)


def _get(url, timeout=30):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        raw = r.read()
        if r.headers.get("Content-Encoding") == "gzip":
            import gzip
            raw = gzip.decompress(raw)
        return json.loads(raw.decode("utf-8"))


def _clean(s, limit=1500):
    s = html.unescape(re.sub(r"<[^>]+>", " ", s or ""))
    s = re.sub(r"\s+", " ", s).strip()
    return s[:limit]


def hacker_news(since, log):
    """Stories and comments on Hacker News that contain a need phrase."""
    posts = {}
    for phrase in NEED_PHRASES:
        q = urllib.parse.urlencode({
            "query": f'"{phrase}"',
            "tags": "(story,comment)",
            "numericFilters": f"created_at_i>{since}",
            "hitsPerPage": 40,
        })
        try:
            data = _get(f"https://hn.algolia.com/api/v1/search_by_date?{q}")
        except Exception as e:  # keep going if one query fails
            log(f"  HN '{phrase}' failed: {e}")
            continue
        for h in data.get("hits", []):
            oid = h.get("objectID")
            if not oid or oid in posts:
                continue
            title = h.get("title") or h.get("story_title") or ""
            text = _clean(h.get("comment_text") or h.get("story_text") or "")
            if not (title or text):
                continue
            posts[oid] = {
                "id": f"hn:{oid}",
                "source": "Hacker News",
                "url": f"https://news.ycombinator.com/item?id={oid}",
                "title": _clean(title, 200),
                "text": text,
                "created": int(h.get("created_at_i") or time.time()),
                "score": int(h.get("points") or 0),
            }
        time.sleep(0.5)
    log(f"  Hacker News: {len(posts)} posts")
    return list(posts.values())


# Stack Exchange sites where every question is someone asking for software.
SE_SITES = {
    "softwarerecs": "Software Recommendations",
    "webapps": "Web Applications",
}


def stack_exchange(since, log):
    out = []
    for site, label in SE_SITES.items():
        q = urllib.parse.urlencode({
            "order": "desc", "sort": "creation", "site": site,
            "fromdate": since, "pagesize": 60, "filter": "withbody",
        })
        try:
            data = _get(f"https://api.stackexchange.com/2.3/questions?{q}")
        except Exception as e:
            log(f"  Stack Exchange {site} failed: {e}")
            continue
        for item in data.get("items", []):
            out.append({
                "id": f"se:{site}:{item['question_id']}",
                "source": label,
                "url": item.get("link", ""),
                "title": _clean(item.get("title", ""), 200),
                "text": _clean(item.get("body", "")),
                "created": int(item.get("creation_date") or time.time()),
                "score": int(item.get("score") or 0) + int(item.get("view_count") or 0) // 100,
            })
        time.sleep(0.5)
    log(f"  Stack Exchange: {len(out)} posts")
    return out


SOURCES = [hacker_news, stack_exchange]


def collect(since, log):
    posts = []
    for fn in SOURCES:
        try:
            posts.extend(fn(since, log))
        except Exception as e:
            log(f"  source {fn.__name__} crashed: {e}")
    return posts


def looks_like_need(post):
    if post["source"] != "Hacker News":
        return True  # recommendation sites are needs by definition
    return bool(NEED_RE.search(post["title"] + " " + post["text"]))
