"""Opportunity Radar: daily scan.
Collects fresh posts, finds unmet needs with AI, merges them into docs/data.json
(the file the dashboard reads), and optionally sends a Telegram digest.

Run locally:  python scanner/scan.py
Env vars:     GEMINI_API_KEY or ANTHROPIC_API_KEY (optional, recommended)
              TELEGRAM_BOT_TOKEN + TELEGRAM_CHAT_ID (optional digest)
              LOOKBACK_DAYS (first run only, default 7)
"""
import json
import math
import os
import re
import sys
import time
import urllib.parse
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import analyze  # noqa: E402
import sources  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "docs" / "data.json"
SEEN = ROOT / "scanner" / "seen.json"
SEEDS = ROOT / "scanner" / "seeds.json"
W = {"d": .25, "p": .2, "pay": .25, "gap": .2, "ease": .1}
DAY = 86400


def log(msg):
    print(msg, flush=True)


def slug(s):
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")[:48] or "item"


def clamp5(v, default=3):
    try:
        return max(1, min(5, round(float(v))))
    except Exception:
        return default


def score(o):
    # Repeated mentions push demand up: 1 mention adds nothing, 4 add +1, 16 add +2.
    d = min(5.0, o["d"] + math.log2(max(1, o.get("mentions", 1))) * 0.5)
    return round((d * W["d"] + o["p"] * W["p"] + o["pay"] * W["pay"] + o["gap"] * W["gap"] + o["ease"] * W["ease"]) * 20)


def load(path, default):
    try:
        return json.loads(path.read_text("utf-8"))
    except Exception:
        return default


def init_data(now):
    seeds = load(SEEDS, [])
    for s in seeds:
        s.update({"mentions": 1, "first_seen": now - 30 * DAY, "last_seen": now - 30 * DAY,
                  "evidence": [], "origin": "roundup"})
    return {"updated": 0, "provider": "", "opportunities": seeds, "runs": []}


def merge(data, pairs, now):
    opps = {o["id"]: o for o in data["opportunities"]}
    by_slug = {slug(o["title"]): o["id"] for o in data["opportunities"]}
    new_ids, hit_ids = [], set()
    for post, it in pairs:
        title = str(it.get("title", "")).strip()[:80]
        target = None
        m = it.get("match")
        if m and m in opps:
            target = opps[m]
        elif slug(title) in by_slug:
            target = opps[by_slug[slug(title)]]
        ev = {"quote": str(it.get("quote", ""))[:240], "url": post["url"], "source": post["source"],
              "title": post["title"][:160], "date": post["created"]}
        if target:
            if any(e["url"] == ev["url"] for e in target["evidence"]):
                continue
            n = target.get("mentions", 1)
            for k in ("d", "p", "pay", "gap", "ease"):
                target[k] = round((target[k] * n + clamp5(it.get(k))) / (n + 1), 2)
            target["mentions"] = n + 1
            target["last_seen"] = now
            target["evidence"] = ([ev] + target["evidence"])[:12]
            if not target.get("quote") and ev["quote"]:
                target["quote"] = ev["quote"]
            if not target.get("money") and it.get("money"):
                target["money"] = str(it["money"])[:240]
            hit_ids.add(target["id"])
        else:
            oid = slug(title)
            while oid in opps:
                oid += "-x"
            cat = it.get("cat") if it.get("cat") in analyze.CATEGORIES else "Other"
            o = {"id": oid, "title": title, "cat": cat, "pain": str(it.get("pain", ""))[:300],
                 "quote": ev["quote"], "money": str(it.get("money", ""))[:240],
                 "where": post["source"], "d": clamp5(it.get("d")), "p": clamp5(it.get("p")),
                 "pay": clamp5(it.get("pay")), "gap": clamp5(it.get("gap")), "ease": clamp5(it.get("ease")),
                 "mentions": 1, "first_seen": now, "last_seen": now, "evidence": [ev], "origin": "scan"}
            opps[oid] = o
            by_slug[slug(title)] = oid
            new_ids.append(oid)
            hit_ids.add(oid)
    data["opportunities"] = list(opps.values())
    return new_ids, hit_ids


def finalize(data, now):
    for o in data["opportunities"]:
        o["score"] = score(o)
        o["trend"] = sum(1 for e in o.get("evidence", []) if e["date"] > now - 7 * DAY)
        srcs = sorted({e["source"] for e in o.get("evidence", [])})
        if srcs:
            o["where"] = ", ".join(srcs)
    # Keep the file small: drop weak, stale scan results.
    keep = [o for o in data["opportunities"]
            if o.get("origin") == "roundup" or o["score"] >= 55 or o["last_seen"] > now - 45 * DAY]
    keep.sort(key=lambda o: -o["score"])
    data["opportunities"] = keep[:400]


def telegram(data, new_ids, run):
    token, chat = os.environ.get("TELEGRAM_BOT_TOKEN"), os.environ.get("TELEGRAM_CHAT_ID")
    if not (token and chat):
        return
    opps = {o["id"]: o for o in data["opportunities"]}
    fresh = sorted((opps[i] for i in new_ids if i in opps), key=lambda o: -o["score"])[:5]
    top = data["opportunities"][:3]
    lines = [f"📡 Opportunity Radar — {time.strftime('%d %b %Y')}",
             f"Scanned {run['posts']} posts, found {run['needs']} needs, {len(new_ids)} new opportunities.", ""]
    if fresh:
        lines.append("🆕 New today:")
        lines += [f"• {o['score']} — {o['title']}: {o['pain']}" for o in fresh]
        lines.append("")
    lines.append("🏆 Top overall:")
    lines += [f"• {o['score']} — {o['title']} ({o['mentions']} mentions)" for o in top]
    site = os.environ.get("DASHBOARD_URL")
    if site:
        lines += ["", site]
    body = urllib.parse.urlencode({"chat_id": chat, "text": "\n".join(lines)[:4000],
                                   "disable_web_page_preview": "true"}).encode()
    try:
        urllib.request.urlopen(f"https://api.telegram.org/bot{token}/sendMessage", data=body, timeout=30)
        log("Telegram digest sent")
    except Exception as e:
        log(f"Telegram failed: {e}")


def main():
    now = int(time.time())
    data = load(DATA, None) or init_data(now)
    seen = set(load(SEEN, []))
    lookback = int(os.environ.get("LOOKBACK_DAYS", "7"))
    since = max(data.get("updated") or 0, now - lookback * DAY) - 3600  # 1h overlap

    log(f"Collecting posts since {time.strftime('%Y-%m-%d %H:%M', time.gmtime(since))} UTC")
    posts = [p for p in sources.collect(since, log) if p["id"] not in seen]
    needs = [p for p in posts if sources.looks_like_need(p)]
    needs.sort(key=lambda p: -p["score"])
    needs = needs[:160]
    log(f"{len(posts)} new posts, {len(needs)} look like needs")

    log(f"Analysing with: {analyze.provider()}")
    pairs = analyze.analyze(needs, sorted(data["opportunities"], key=lambda o: -o.get("score", 0)), log)
    new_ids, hit_ids = merge(data, pairs, now)
    finalize(data, now)

    seen_list = load(SEEN, []) + [p["id"] for p in posts]
    run = {"at": now, "posts": len(posts), "needs": len(pairs), "new": len(new_ids), "updated": len(hit_ids)}
    data["runs"] = ([run] + data.get("runs", []))[:60]
    data["updated"] = now
    data["provider"] = analyze.provider()
    data["new_ids"] = new_ids

    DATA.parent.mkdir(parents=True, exist_ok=True)
    DATA.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")), "utf-8")
    SEEN.write_text(json.dumps(seen_list[-8000:]), "utf-8")
    log(f"Done: {len(new_ids)} new, {len(hit_ids)} updated, {len(data['opportunities'])} total")
    telegram(data, new_ids, run)


if __name__ == "__main__":
    main()
