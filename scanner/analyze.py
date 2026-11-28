"""Turns raw posts into scored opportunities using an AI model.
Providers, in order of preference:
  1. Gemini (free tier)   -> set GEMINI_API_KEY
  2. Claude (paid, cheap) -> set ANTHROPIC_API_KEY
  3. No key               -> simple keyword scoring, no clustering
"""
import json
import os
import re
import urllib.request

CATEGORIES = [
    "Money", "Productivity", "Work tools", "Property", "Sellers", "Creators",
    "Developers", "Education", "Health", "Local", "Hobbies", "Utilities", "Other",
]


def _post_json(url, body, headers, timeout=120):
    req = urllib.request.Request(
        url, data=json.dumps(body).encode("utf-8"),
        headers={"Content-Type": "application/json", **headers}, method="POST")
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def _get_json(url, timeout=30):
    with urllib.request.urlopen(urllib.request.Request(url), timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def parse_json(text):
    """Read a JSON value even if the model wrapped it in a code fence or a sentence."""
    text = text.strip()
    try:
        return json.loads(text)
    except Exception:
        pass
    m = re.search(r"```(?:json)?\s*(.*?)```", text, re.S)
    if m:
        try:
            return json.loads(m.group(1))
        except Exception:
            pass
    start = min([i for i in (text.find("{"), text.find("[")) if i >= 0], default=-1)
    end = max(text.rfind("}"), text.rfind("]"))
    if start >= 0 and end > start:
        return json.loads(text[start:end + 1])
    raise ValueError("no JSON in model reply")


# ---------- Gemini ----------
_gemini_model = None


def pick_gemini_model(key, log):
    """Use GEMINI_MODEL if set, else find the newest Flash model this key can use."""
    global _gemini_model
    if _gemini_model:
        return _gemini_model
    if os.environ.get("GEMINI_MODEL"):
        _gemini_model = os.environ["GEMINI_MODEL"].removeprefix("models/")
        return _gemini_model
    data = _get_json(f"https://generativelanguage.googleapis.com/v1beta/models?pageSize=200&key={key}")
    names = [m["name"].removeprefix("models/") for m in data.get("models", [])
             if "generateContent" in m.get("supportedGenerationMethods", [])]
    if "gemini-flash-latest" in names:
        _gemini_model = "gemini-flash-latest"
    else:
        pat = re.compile(r"^gemini-(\d+(?:\.\d+)?)-flash(-lite)?(-preview[\w-]*|-latest|-\d+)?$")
        cands = []
        for n in names:
            m = pat.match(n)
            if m:
                ver = float(m.group(1))
                stable = 0 if m.group(3) and "preview" in m.group(3) else 1
                full = 0 if m.group(2) else 1
                cands.append(((ver, stable, full), n))
        if not cands:
            raise RuntimeError("No Gemini Flash model available for this key")
        _gemini_model = sorted(cands)[-1][1]
    log(f"  Using Gemini model: {_gemini_model}")
    return _gemini_model


def ask_gemini(prompt, key, log):
    model = pick_gemini_model(key, log)
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={key}"
    body = {
        "contents": [{"role": "user", "parts": [{"text": prompt}]}],
        "generationConfig": {"temperature": 0.2, "responseMimeType": "application/json"},
    }
    res = _post_json(url, body, {})
    parts = res["candidates"][0]["content"]["parts"]
    return "".join(p.get("text", "") for p in parts)


# ---------- Claude ----------
def ask_claude(prompt, key, log):
    model = os.environ.get("ANTHROPIC_MODEL", "claude-haiku-5-5")
    res = _post_json(
        "https://api.anthropic.com/v1/messages",
        {"model": model, "max_tokens": 6000, "messages": [{"role": "user", "content": prompt}]},
        {"x-api-key": key, "anthropic-version": "2023-06-01"},
    )
    return "".join(b.get("text", "") for b in res.get("content", []))


def provider():
    if os.environ.get("GEMINI_API_KEY"):
        return "gemini"
    if os.environ.get("ANTHROPIC_API_KEY"):
        return "claude"
    return "none"


def ask(prompt, log):
    p = provider()
    if p == "gemini":
        return ask_gemini(prompt, os.environ["GEMINI_API_KEY"], log)
    if p == "claude":
        return ask_claude(prompt, os.environ["ANTHROPIC_API_KEY"], log)
    raise RuntimeError("no AI provider configured")


# ---------- prompt ----------
def build_prompt(posts, existing):
    known = "\n".join(f"- {o['id']}: {o['title']} | {o['pain'][:120]}" for o in existing[:150]) or "(none yet)"
    blocks = []
    for i, p in enumerate(posts):
        blocks.append(f"[{i}] ({p['source']}) {p['title']}\n{p['text'][:900]}")
    return f"""You find software business opportunities in what people write online.

Read the numbered posts. For each post that shows a real unmet need (someone wants a tool, service or app that doesn't exist, is too expensive, or is badly done), output one item. Skip posts that are just general chat, news, or a need already solved well by a famous free product (unless they complain that product is bad). Several posts can describe the same need: output one item per post anyway, and give them the same title.

If a need matches an opportunity we already track, set "match" to its id. Otherwise "match" is null.

Known opportunities:
{known}

Reply with only JSON: {{"items": [ ... ]}}. Each item:
{{"post": post number,
 "match": existing id or null,
 "title": short product-style name, max 6 words,
 "cat": one of {CATEGORIES},
 "pain": one plain sentence describing the problem,
 "quote": a short exact quote copied from the post that shows the need (max 25 words),
 "d": 1-5 how strongly/commonly this need is expressed,
 "p": 1-5 how painful the problem is,
 "pay": 1-5 how likely people would pay,
 "gap": 1-5 how open the market is (5 = few good solutions exist),
 "ease": 1-5 how quickly one developer could build a first version,
 "money": one sentence on how it could make money}}
If nothing qualifies, reply {{"items": []}}.

POSTS:
""" + "\n\n".join(blocks)


def analyze(posts, existing, log, batch=20, max_batches=8):
    """Returns a list of (post, item) pairs."""
    if provider() == "none":
        return heuristic(posts)
    out = []
    for b in range(0, min(len(posts), batch * max_batches), batch):
        chunk = posts[b:b + batch]
        try:
            raw = ask(build_prompt(chunk, existing), log)
            data = parse_json(raw)
            items = data.get("items", []) if isinstance(data, dict) else data
        except Exception as e:
            log(f"  batch {b // batch + 1} failed: {e}")
            continue
        for it in items:
            try:
                idx = int(it.get("post"))
                if 0 <= idx < len(chunk) and it.get("title") and it.get("pain"):
                    out.append((chunk[idx], it))
            except Exception:
                continue
        log(f"  batch {b // batch + 1}: {len(items)} needs found")
    return out


def heuristic(posts):
    """No AI key: every need-looking post becomes its own rough opportunity."""
    out = []
    for p in posts:
        text = (p["title"] + " " + p["text"]).lower()
        pay = 4 if re.search(r"pay|paid|price|subscription|cost", text) else 2
        pain = 4 if re.search(r"frustrat|hate|crazy|hours|nightmare|terrible|painful", text) else 3
        out.append((p, {
            "match": None, "title": (p["title"] or p["text"])[:60], "cat": "Other",
            "pain": (p["text"] or p["title"])[:200], "quote": "",
            "d": 2, "p": pain, "pay": pay, "gap": 3, "ease": 3, "money": "",
        }))
    return out
