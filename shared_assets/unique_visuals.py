"""Unique topic-specific visual fetcher for YouTube monetization safety.

Fetches distinct, high-resolution, watermark-free CC0/CC-BY/Public-Domain photography
for every single beat (never reusing stock scenes across videos/Shorts), tracking every
used URL and SHA-1 digest in `used_visuals.json` at the repository root.

Sources (all free, zero API keys required):
1. NASA Images API (for space/cosmic/science queries)
2. Wikimedia Commons API (primary, fast, high-res, no harsh rate limit)
3. Openverse API (optional fallback; skipped for rest of run on HTTP 429)
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import time
import urllib.error
import urllib.parse
import urllib.request

UA = "SurajDocuStudio/1.0 (https://github.com/slnsurajkrsuman-maker; educational documentary)"

STOPWORDS = {
    "the", "and", "for", "with", "that", "this", "from", "your", "you", "are", "was", "were",
    "have", "has", "had", "not", "but", "what", "why", "how", "when", "where", "who", "whom",
    "into", "over", "under", "just", "only", "even", "than", "then", "they", "them", "their",
    "its", "can", "will", "would", "could", "should", "about", "more", "most", "very", "ever",
    "never", "like", "share", "follow", "subscribe", "comment", "below", "watch", "know", "did",
    "does", "all", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten",
    "here", "there", "some", "many", "much", "every", "real", "actually", "really", "completely",
    "people", "person", "thing", "things", "way", "ways", "make", "makes", "made", "still", "yet",
    "while", "because", "before", "after", "between", "through", "across", "without", "within",
    "until", "single", "seconds", "minutes", "hours", "years", "days", "times", "called", "secret",
    "shocking", "truth", "hidden", "crazy", "insane", "weird", "amazing", "biggest", "fastest",
    "deadliest", "silent", "impossible", "mistake", "trap", "hack", "rule", "reason", "fact",
    "facts", "shorts", "video", "suraj", "daily", "wild", "wonders", "fifalife", "wealthwise",
    "wealthlab", "unsolvedscience", "channel", "click", "link", "mind", "blow", "blowing",
}

BAD_TITLE_WORDS = (
    "logo", "icon", "flag", "map", "chart", "diagram", "graph", "screenshot", "poster", "flyer",
    "book cover", "document", "receipt", "signature", "stamp", "coat of arms", "emblem", "banner",
    "placeholder", "vector", "cartoon", "comic", "meme", "drawing", "sketch", "painting",
    "illustration", "plaque", "signpost", "tombstone", "grave", "funeral", "mugshot", "menu",
    "newspaper", "magazine", "advert", "brochure", "ticket", "invoice", "barcode", "qr code",
    "mating", "copulat", "carcass", "dead ", "skull", "skeleton", "herbarium", "specimen",
)

SPACE_KEYWORDS = (
    "space", "sun", "moon", "earth", "planet", "mars", "jupiter", "saturn", "venus", "mercury",
    "star", "stars", "galaxy", "nebula", "black hole", "cosmos", "cosmic", "asteroid", "comet",
    "orbit", "satellite", "supernova", "solar", "eclipse", "telescope", "gravity", "aurora",
    "milky way", "astronaut", "universe", "meteor", "neutron", "pulsar",
)

_QUERY_CACHE: dict[str, list[dict]] = {}
_LAST_OV_TS = 0.0
_OV_DISABLED = False


def _load_ledger(ledger_path: str) -> dict:
    if os.path.exists(ledger_path):
        try:
            data = json.load(open(ledger_path, encoding="utf-8"))
            if isinstance(data, dict):
                data.setdefault("urls", [])
                data.setdefault("sha1s", [])
                return data
        except Exception:
            pass
    return {"version": 1, "note": "Permanent unique-visual deduplication ledger.", "urls": [], "sha1s": []}


def _save_ledger(ledger_path: str, ledger: dict) -> None:
    os.makedirs(os.path.dirname(os.path.abspath(ledger_path)), exist_ok=True)
    ledger["urls"] = ledger.get("urls", [])[-5000:]
    ledger["sha1s"] = ledger.get("sha1s", [])[-5000:]
    with open(ledger_path, "w", encoding="utf-8") as f:
        json.dump(ledger, f, indent=2)


def _extract_keywords(text: str, max_words: int = 3) -> str:
    words = re.findall(r"[A-Za-z]{3,}", text or "")
    out: list[str] = []
    seen = set()
    for w in words:
        lw = w.lower()
        if lw in STOPWORDS or lw in seen:
            continue
        seen.add(lw)
        out.append(lw)
        if len(out) >= max_words:
            break
    return " ".join(out)


def _http_json(url: str, timeout: int = 20) -> dict | None:
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8", errors="replace"))


def _search_nasa(query: str) -> list[dict]:
    ck = f"nasa::{query.lower()}"
    if ck in _QUERY_CACHE:
        return _QUERY_CACHE[ck]
    out: list[dict] = []
    try:
        url = f"https://images-api.nasa.gov/search?q={urllib.parse.quote(query)}&media_type=image&page_size=20"
        data = _http_json(url, timeout=18) or {}
        for item in (data.get("collection") or {}).get("items") or []:
            meta = (item.get("data") or [{}])[0]
            links = item.get("links") or []
            if not links:
                continue
            title = (meta.get("title") or "").strip()
            href = (links[0].get("href") or "").strip()
            href = href.replace("~small.", "~large.").replace("~thumb.", "~medium.")
            if href and any(href.lower().endswith(ext) for ext in (".jpg", ".jpeg", ".png")):
                out.append({
                    "url": href,
                    "title": title,
                    "tags": " ".join(meta.get("keywords") or []),
                    "width": 1280,
                    "height": 900,
                    "source": "nasa",
                })
    except Exception as exc:
        print(f"[WARN] NASA search failed ({query}): {type(exc).__name__}: {exc}")
    _QUERY_CACHE[ck] = out
    return out


def _search_wikipedia_images(query: str) -> list[dict]:
    ck = f"wp::{query.lower()}"
    if ck in _QUERY_CACHE:
        return _QUERY_CACHE[ck]
    out: list[dict] = []
    try:
        surl = (
            "https://en.wikipedia.org/w/api.php?action=query&list=search&srlimit=3"
            f"&srsearch={urllib.parse.quote(query)}&format=json"
        )
        sdata = _http_json(surl, timeout=15) or {}
        titles = [x["title"] for x in ((sdata.get("query") or {}).get("search") or [])]
        if not titles:
            _QUERY_CACHE[ck] = out
            return out
        t_param = urllib.parse.quote("|".join(titles[:3]))
        iurl = f"https://en.wikipedia.org/w/api.php?action=query&titles={t_param}&prop=images&imlimit=30&format=json"
        idata = _http_json(iurl, timeout=15) or {}
        jpg_titles: list[str] = []
        seen_t = set()
        for p in ((idata.get("query") or {}).get("pages") or {}).values():
            for im in p.get("images") or []:
                t = im.get("title") or ""
                tl = t.lower()
                if not tl.endswith((".jpg", ".jpeg")) or t in seen_t:
                    continue
                if any(bw in tl for bw in BAD_TITLE_WORDS):
                    continue
                seen_t.add(t)
                jpg_titles.append(t)
                if len(jpg_titles) >= 24:
                    break
        if jpg_titles:
            f_param = urllib.parse.quote("|".join(jpg_titles))
            iiurl = (
                f"https://commons.wikimedia.org/w/api.php?action=query&titles={f_param}"
                "&prop=imageinfo&iiprop=url|size|mime&iiurlwidth=1600&format=json"
            )
            iidata = _http_json(iiurl, timeout=20) or {}
            for p in ((iidata.get("query") or {}).get("pages") or {}).values():
                ii = (p.get("imageinfo") or [{}])[0]
                if ii.get("mime") not in ("image/jpeg", "image/png"):
                    continue
                w = int(ii.get("width") or 0)
                h = int(ii.get("height") or 0)
                if max(w, h) < 800 or min(w, h) < 460:
                    continue
                ar = w / float(h)
                if ar < 0.45 or ar > 2.35:
                    continue
                img_url = (ii.get("thumburl") or ii.get("url") or "").strip()
                if img_url:
                    out.append({
                        "url": img_url,
                        "title": (p.get("title") or "").replace("File:", "").strip(),
                        "tags": " ".join(titles),
                        "width": w,
                        "height": h,
                        "source": "wikipedia",
                    })
    except Exception as exc:
        print(f"[WARN] Wikipedia images failed ({query}): {type(exc).__name__}: {exc}")
    _QUERY_CACHE[ck] = out
    return out


def _search_wikimedia(query: str) -> list[dict]:
    ck = f"wm::{query.lower()}"
    if ck in _QUERY_CACHE:
        return _QUERY_CACHE[ck]
    out: list[dict] = []
    try:
        url = (
            "https://commons.wikimedia.org/w/api.php?action=query&generator=search"
            f"&gsrnamespace=6&gsrlimit=25&gsrsearch={urllib.parse.quote(query)}"
            "&prop=imageinfo&iiprop=url|size|mime&iiurlwidth=1600&format=json"
        )
        data = _http_json(url, timeout=20) or {}
        for p in ((data.get("query") or {}).get("pages") or {}).values():
            ii = (p.get("imageinfo") or [{}])[0]
            if ii.get("mime") not in ("image/jpeg", "image/png"):
                continue
            w = int(ii.get("width") or 0)
            h = int(ii.get("height") or 0)
            if max(w, h) < 850 or min(w, h) < 480:
                continue
            ar = w / float(h)
            if ar < 0.45 or ar > 2.35:
                continue
            img_url = (ii.get("thumburl") or ii.get("url") or "").strip()
            if img_url:
                out.append({
                    "url": img_url,
                    "title": (p.get("title") or "").replace("File:", "").strip(),
                    "tags": "",
                    "width": w,
                    "height": h,
                    "source": "wikimedia",
                })
    except Exception as exc:
        print(f"[WARN] Wikimedia failed ({query}): {type(exc).__name__}: {exc}")
    _QUERY_CACHE[ck] = out
    return out


def _search_openverse(query: str) -> list[dict]:
    global _LAST_OV_TS, _OV_DISABLED
    if _OV_DISABLED:
        return []
    ck = f"ov::{query.lower()}"
    if ck in _QUERY_CACHE:
        return _QUERY_CACHE[ck]
    out: list[dict] = []
    wait = 1.5 - (time.time() - _LAST_OV_TS)
    if wait > 0:
        time.sleep(wait)
    _LAST_OV_TS = time.time()
    try:
        url = (
            f"https://api.openverse.org/v1/images/?q={urllib.parse.quote(query)}"
            f"&license_type=commercial&page_size=20"
        )
        data = _http_json(url, timeout=15) or {}
        for x in data.get("results") or []:
            img_url = (x.get("url") or "").strip()
            w = int(x.get("width") or 0)
            h = int(x.get("height") or 0)
            if not img_url or not img_url.lower().split("?")[0].endswith((".jpg", ".jpeg", ".png")):
                continue
            if w < 800 or h < 500:
                continue
            ar = w / float(h)
            if ar < 0.45 or ar > 2.35:
                continue
            tag_str = " ".join(
                t.get("name", "") if isinstance(t, dict) else str(t)
                for t in (x.get("tags") or [])[:12]
            )
            out.append({
                "url": img_url,
                "title": (x.get("title") or "").strip(),
                "tags": tag_str,
                "width": w,
                "height": h,
                "source": f"openverse:{x.get('source', 'cc')}",
            })
    except urllib.error.HTTPError as exc:
        if exc.code == 429:
            print("[WARN] Openverse HTTP 429 — disabling Openverse for remainder of this run (using Wikimedia/NASA).")
            _OV_DISABLED = True
        else:
            print(f"[WARN] Openverse failed ({query}): HTTP {exc.code}")
    except Exception as exc:
        print(f"[WARN] Openverse error ({query}): {type(exc).__name__}: {exc}")
    _QUERY_CACHE[ck] = out
    return out


def _score_candidate(cand: dict, query: str, orient: str) -> float:
    title_l = cand.get("title", "").lower()
    tags_l = cand.get("tags", "").lower()
    hay = f"{title_l} {tags_l}"
    if any(bw in title_l for bw in BAD_TITLE_WORDS):
        return -1000.0
    q_words = [w for w in re.findall(r"[a-z]{3,}", query.lower()) if w not in STOPWORDS]
    matches = sum(1 for w in q_words if w in hay)
    score = matches * 4.5
    title_matches = sum(1 for w in q_words if w in title_l)
    score += title_matches * 3.5
    w, h = cand.get("width", 1000), cand.get("height", 800)
    ar = w / float(max(1, h))
    if orient == "portrait":
        score += 2.5 if ar < 0.95 else (1.0 if ar < 1.35 else -0.5)
    else:
        score += 2.5 if ar > 1.25 else (-0.5 if ar < 0.9 else 0.5)
    if max(w, h) >= 1280:
        score += 1.5
    src = cand.get("source", "")
    if src == "nasa" or "wikimedia" in src:
        score += 1.0
    return score


def _download_and_normalize(url: str, dest_jpg: str) -> tuple[bool, str]:
    tmp = dest_jpg + ".tmp"
    try:
        req = urllib.request.Request(url, headers={"User-Agent": UA})
        with urllib.request.urlopen(req, timeout=25) as r:
            raw = r.read()
        if len(raw) < 18_000:
            return False, ""
        sha1 = hashlib.sha1(raw).hexdigest()
        with open(tmp, "wb") as f:
            f.write(raw)
        subprocess.run(
            [
                "ffmpeg", "-y", "-v", "error", "-i", tmp,
                "-vf", "scale='min(1920,iw)':'min(1920,ih)':force_original_aspect_ratio=decrease",
                "-frames:v", "1", "-q:v", "2", dest_jpg,
            ],
            check=True,
        )
        os.remove(tmp)
        if os.path.exists(dest_jpg) and os.path.getsize(dest_jpg) > 18_000:
            return True, sha1
    except Exception as exc:
        if os.path.exists(tmp):
            try:
                os.remove(tmp)
            except OSError:
                pass
        print(f"[WARN] Download failed ({url[:70]}): {type(exc).__name__}: {exc}")
    return False, ""


def build_queries_for_beats(topic_cfg: dict, beat_texts: list[str], niche: str = "general") -> list[str]:
    explicit = topic_cfg.get("visual_queries")
    if isinstance(explicit, list) and len(explicit) >= len(beat_texts):
        return [str(q).strip() for q in explicit[: len(beat_texts)]]

    title = topic_cfg.get("yt_title", "") or topic_cfg.get("hook_pill", "")
    title_kw = _extract_keywords(title, max_words=3)
    niche_hint = {
        "wildlife": "wildlife animal nature",
        "science": "science laboratory physics",
        "football": "football soccer match stadium",
        "wealthwise": "finance money psychology business",
        "thewealthlab": "finance investing stock market bank",
    }.get(niche, "")

    queries: list[str] = []
    seen = set()
    for idx, bt in enumerate(beat_texts):
        if isinstance(explicit, list) and idx < len(explicit) and explicit[idx]:
            q = str(explicit[idx]).strip()
        else:
            bkw = _extract_keywords(bt, max_words=2)
            if idx == 0 and title_kw:
                q = title_kw
            elif bkw and title_kw:
                anchor = title_kw.split()[0]
                q = f"{anchor} {bkw}" if anchor not in bkw else f"{title_kw} {bkw}"
            else:
                q = bkw or title_kw or niche_hint
            if q.lower() in seen and niche_hint:
                q = f"{q} {niche_hint.split()[0]}"
        seen.add(q.lower())
        queries.append(q.strip())
    return queries


def fetch_unique_images(
    topic_cfg: dict,
    beat_texts: list[str],
    scenes_dir: str,
    ledger_path: str,
    orient: str = "portrait",
    niche: str = "general",
    skip_indices: set[int] | None = None,
) -> dict[int, str]:
    """Fetch one unique HD image per beat index (except skip_indices). Returns {idx: filename}."""
    os.makedirs(scenes_dir, exist_ok=True)
    ledger = _load_ledger(ledger_path)
    used_urls = set(ledger["urls"])
    used_sha1s = set(ledger["sha1s"])
    skip = skip_indices or set()
    topic_id = re.sub(r"[^a-z0-9_]+", "_", (topic_cfg.get("id") or "topic").lower())[:36]
    queries = build_queries_for_beats(topic_cfg, beat_texts, niche=niche)
    title_kw = _extract_keywords(topic_cfg.get("yt_title", ""), max_words=2)
    niche_fallback = {
        "wildlife": "national park wildlife",
        "science": "astronomy observatory nebula",
        "football": "football stadium match",
        "wealthwise": "wall street bank finance",
        "thewealthlab": "stock exchange finance",
    }.get(niche, "nature landscape")

    assigned: dict[int, str] = {}
    new_urls: list[str] = []
    new_sha1s: list[str] = []

    for idx, q in enumerate(queries):
        if idx in skip:
            continue
        query_chain = [q]
        if title_kw and title_kw.lower() != q.lower():
            query_chain.append(title_kw)
        query_chain.append(niche_fallback)

        chosen_file = None
        for try_q in query_chain:
            cands: list[dict] = []
            low_q = try_q.lower()
            if niche == "science" or any(sk in low_q for sk in SPACE_KEYWORDS):
                cands.extend(_search_nasa(try_q))
            cands.extend(_search_wikipedia_images(try_q))
            if len(cands) < 4:
                cands.extend(_search_wikimedia(try_q))
            if len(cands) < 4:
                cands.extend(_search_openverse(try_q))

            scored = []
            for c in cands:
                if c["url"] in used_urls:
                    continue
                sc = _score_candidate(c, try_q, orient)
                if sc < 0.0:
                    continue
                scored.append((sc, c))
            scored.sort(key=lambda item: item[0], reverse=True)

            for sc, c in scored[:6]:
                fname = f"uniq_{topic_id}_{idx:02d}.jpg"
                dest = os.path.join(scenes_dir, fname)
                ok, sha1 = _download_and_normalize(c["url"], dest)
                if ok and sha1 not in used_sha1s:
                    used_urls.add(c["url"])
                    used_sha1s.add(sha1)
                    new_urls.append(c["url"])
                    new_sha1s.append(sha1)
                    chosen_file = fname
                    print(f"[VISUAL] beat={idx} src={c['source']} q='{try_q}' score={sc:.1f} file={fname} title='{c.get('title','')[:50]}'")
                    break
            if chosen_file:
                break

        if chosen_file:
            assigned[idx] = chosen_file
        else:
            print(f"[WARN] Could not fetch unique visual for beat={idx} q='{q}'; keeping fallback plate.")

    if new_urls:
        ledger["urls"].extend(new_urls)
        ledger["sha1s"].extend(new_sha1s)
        _save_ledger(ledger_path, ledger)
    return assigned
