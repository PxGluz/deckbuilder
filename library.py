#!/usr/bin/env python3
"""
Card library scraper for en.onepiece-cardgame.com/cardlist/.

Downloads the official card images into per-set folders so the deck builder can
filter by set:

    data/OP17/OP17-001.png
    data/ST01/ST01-001.png
    data/custom/my-card.png      <- made by the Card Maker, never touched here

Cards are grouped by the prefix of their card ID, not by the product page they
appeared on, so an SP reprint of an OP12 card that ships in the OP17 product
still lands in data/OP12/ where you would look for it.

Incremental by design: a series that has already been fetched is skipped, and
individual images are skipped if the file exists. Pass force to re-fetch a
specific series. State lives in cache/library.json.

Politeness: one modest connection pool, a delay between requests, retries with
backoff, and an honest User-Agent. The site publishes no robots.txt.

The card images are Bandai's copyright -- this just automates fetching them for
personal proxy printing, the same thing you'd do by right-clicking each card.
"""
import html as _html
import json
import os
import re
import threading
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.path.join(HERE, "data")
CACHE_DIR = os.path.join(HERE, "cache")
STATE = os.path.join(CACHE_DIR, "library.json")
CUSTOM_DIR = "custom"          # data/custom -- never scraped into

BASE = "https://en.onepiece-cardgame.com"
LIST_URL = BASE + "/cardlist/"
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
      "proxy-deckbuilder/1.0 (personal proxy printing)")

WORKERS = 3          # concurrent image downloads
DELAY = 0.25         # seconds between requests, per worker
RETRIES = 3

_CARD_RE = re.compile(
    r'<a class="modalOpen"[^>]*data-src="#([^"]+)"'
    r'><img[^>]*data-src="([^"]+)"[^>]*alt="([^"]*)"')
_OPT_RE = re.compile(r'<option[^>]*value="(\d+)"[^>]*>(.*?)</option>', re.S)

# The detail panel you get by clicking a card is already embedded in the series
# page as <dl class="modalCol">, so metadata costs no extra requests.
_BLOCK_RE = re.compile(r'<dl class="modalCol" id="([^"]+)">(.*?)</dl>', re.S)
META = os.path.join(CACHE_DIR, "cardmeta.json")


def _txt(s):
    s = re.sub(r"<br\s*/?>", "\n", s)
    s = re.sub(r"<[^>]+>", "", s)
    return re.sub(r"[ \t]+", " ", _html.unescape(s)).strip()


def _field(block, cls):
    """Value of one <div class="cls"><h3>Label</h3>value</div> box."""
    m = re.search(r'<div class="%s">(.*?)</div>' % cls, block, re.S)
    if not m:
        return None, None
    inner = m.group(1)
    h = re.search(r"<h3>(.*?)</h3>", inner, re.S)
    label = _txt(h.group(1)) if h else None
    return label, _txt(re.sub(r"<h3>.*?</h3>", "", inner, flags=re.S)) or None


def _num(v):
    if not v:
        return None
    m = re.search(r"-?\d+", v.replace(",", ""))
    return int(m.group()) if m else None


def parse_meta(page):
    """Card details keyed by card id, straight out of the embedded modals."""
    out = {}
    for cid, block in _BLOCK_RE.findall(page):
        info = re.search(r'<div class="infoCol">(.*?)</div>', block, re.S)
        parts = ([_txt(x) for x in re.findall(r"<span>(.*?)</span>", info.group(1), re.S)]
                 if info else [])
        nm = re.search(r'<div class="cardName">(.*?)</div>', block, re.S)
        cost_label, cost_val = _field(block, "cost")
        attr = re.search(r'<div class="attribute">.*?<i>(.*?)</i>', block, re.S)
        txt_m = (re.search(r'<div class="text">(.*?)</div>\s*<div class="getInfo">',
                           block, re.S)
                 or re.search(r'<div class="text">(.*?)</div>', block, re.S))
        colour = _field(block, "color")[1]
        feature = _field(block, "feature")[1]
        out[cid] = {
            "name": _txt(nm.group(1)) if nm else None,
            "code": parts[0] if parts else None,
            "rarity": parts[1] if len(parts) > 1 else None,
            "category": parts[2] if len(parts) > 2 else None,
            # leaders show Life here, everything else Cost
            "cost": _num(cost_val) if (cost_label or "").lower() == "cost" else None,
            "life": _num(cost_val) if (cost_label or "").lower() == "life" else None,
            "power": _num(_field(block, "power")[1]),
            "counter": _num(_field(block, "counter")[1]),
            "colors": [c.strip() for c in (colour or "").split("/") if c.strip()],
            "block": _num(_field(block, "block")[1]),
            "attribute": _txt(attr.group(1)) if attr else None,
            "types": [t.strip() for t in (feature or "").split("/") if t.strip()],
            "effect": _txt(txt_m.group(1)) if txt_m else None,
            "sets": _field(block, "getInfo")[1],
        }
    return out


def load_meta():
    try:
        with open(META, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def save_meta(meta):
    tmp = META + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(meta, f, ensure_ascii=False, separators=(",", ":"))
    os.replace(tmp, META)

os.makedirs(CACHE_DIR, exist_ok=True)
os.makedirs(DATA_DIR, exist_ok=True)


# --------------------------------------------------------------- state
_lock = threading.Lock()


def load_state():
    try:
        with open(STATE, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {"series": {}, "series_list": [], "series_list_fetched": None}


def save_state(st):
    tmp = STATE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(st, f, indent=1, ensure_ascii=False)
    os.replace(tmp, STATE)


def _now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


# --------------------------------------------------------------- fetch
def _get(url, binary=False):
    last = None
    for attempt in range(RETRIES):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=40) as r:
                data = r.read()
            return data if binary else data.decode("utf-8", "replace")
        except Exception as e:                       # noqa: BLE001
            last = e
            code = getattr(e, "code", None)
            if code in (403, 404):                   # not worth retrying
                raise
            time.sleep(1.5 * (attempt + 1))
    raise last


def _clean(t):
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", _html.unescape(t))).strip()


SERIES_TTL = 6 * 3600       # re-read the set list from the site this often
_SERIES_SELECT = re.compile(r'<select[^>]*name="series"[^>]*>(.*?)</select>', re.S)


def _stale(stamp):
    try:
        t = datetime.fromisoformat(stamp)
    except (TypeError, ValueError):
        return True
    return (datetime.now(timezone.utc) - t).total_seconds() > SERIES_TTL


def list_series(force=False):
    """All sets the site offers, newest first.

    Cached in the state file, but only for SERIES_TTL: new sets (OP18, a new
    starter deck...) appear on the site without notice, and a list cached
    forever never showed them. If the site can't be reached, the cached list
    is used.
    """
    st = load_state()
    if st.get("series_list") and not force and not _stale(st.get("series_list_fetched")):
        return st["series_list"]
    try:
        page = _get(LIST_URL)
    except Exception:
        if st.get("series_list"):
            return st["series_list"]
        raise
    # only the set picker: the page's cost/power range dropdowns are <option>s
    # with numeric values too, and would otherwise show up as sets "0", "1000"
    m = _SERIES_SELECT.search(page)
    out = []
    seen = set()
    for sid, label in _OPT_RE.findall(m.group(1) if m else page):
        if sid in seen:
            continue
        seen.add(sid)
        out.append({"id": sid, "label": _clean(label)})
    st["series_list"] = out
    st["series_list_fetched"] = _now()
    save_state(st)
    return out


def parse_series(series_id):
    """Cards in one series (id, image url, name) plus their detail metadata."""
    page = _get(f"{LIST_URL}?series={series_id}")
    cards = []
    seen = set()
    for cid, src, alt in _CARD_RE.findall(page):
        if cid in seen:
            continue
        seen.add(cid)
        url = src.split("?")[0].lstrip(".")
        if not url.startswith("/"):
            url = "/" + url
        cards.append({"id": cid, "url": BASE + url, "name": _html.unescape(alt)})
    return cards, parse_meta(page)


def set_of(card_id):
    """Folder name for a card: the prefix of its ID (OP17-001_p1 -> OP17)."""
    return card_id.split("-")[0] or "misc"


def _safe(s):
    return re.sub(r"[^A-Za-z0-9._\-]+", "_", s)


# --------------------------------------------------------------- scrape
JOB = {"running": False, "done": 0, "total": 0, "current": "",
       "log": [], "started": None, "finished": None, "cancel": False}


def _log(msg):
    with _lock:
        JOB["log"].append(msg)
        del JOB["log"][:-400]


def job_status():
    with _lock:
        j = dict(JOB)
        j["log"] = JOB["log"][-40:]
    return j


def scrape(series_ids=None, force=False, images=True):
    """Fetch the given series (default: every series not yet fetched).

    images=False parses and stores card metadata only -- useful to backfill
    details for sets whose images were already downloaded, without re-pulling
    thousands of files.
    """
    st = load_state()
    meta = load_meta()
    series = list_series()
    by_id = {s["id"]: s for s in series}
    if series_ids:
        targets = [by_id[i] for i in series_ids if i in by_id]
    elif not images:
        targets = list(series)          # metadata for everything we can see
    else:
        targets = [s for s in series if s["id"] not in st["series"]]

    with _lock:
        JOB.update(running=True, done=0, total=0, current="", log=[],
                   started=_now(), finished=None, cancel=False)
    _log(f"{len(targets)} series to process" + (" (forced)" if force else ""))

    grand_new = grand_skip = grand_fail = 0
    try:
        for s in targets:
            if JOB["cancel"]:
                _log("cancelled")
                break
            sid, label = s["id"], s["label"]
            if images and sid in st["series"] and not force:
                _log(f"skip {label} (already fetched)")
                continue
            with _lock:
                JOB["current"] = label
            try:
                cards, cmeta = parse_series(sid)
            except Exception as e:                   # noqa: BLE001
                _log(f"FAILED to list {label}: {e}")
                continue
            time.sleep(DELAY)

            # metadata comes free with the page we just fetched
            meta.update(cmeta)
            save_meta(meta)
            st["series"].setdefault(sid, {})["meta"] = len(cmeta)
            st["series"][sid]["label"] = label

            if not images:
                with _lock:
                    JOB["total"] += 1
                    JOB["done"] += 1
                _log(f"{label}: {len(cmeta)} cards' details")
                save_state(st)
                continue

            with _lock:
                JOB["total"] += len(cards)
            new = skip = fail = 0

            def one(c):
                nonlocal new, skip, fail
                if JOB["cancel"]:
                    return
                folder = os.path.join(DATA_DIR, _safe(set_of(c["id"])))
                os.makedirs(folder, exist_ok=True)
                dest = os.path.join(folder, _safe(c["id"]) + ".png")
                try:
                    if os.path.exists(dest) and os.path.getsize(dest) > 0 and not force:
                        skip += 1
                        return
                    data = _get(c["url"], binary=True)
                    if not data:
                        raise ValueError("empty response")
                    tmp = dest + ".part"
                    with open(tmp, "wb") as f:
                        f.write(data)
                    os.replace(tmp, dest)
                    new += 1
                    time.sleep(DELAY)
                except Exception as e:               # noqa: BLE001
                    fail += 1
                    _log(f"  ! {c['id']}: {e}")
                finally:
                    with _lock:
                        JOB["done"] += 1

            with ThreadPoolExecutor(max_workers=WORKERS) as ex:
                list(ex.map(one, cards))

            sets = sorted({set_of(c["id"]) for c in cards})
            # update, don't replace: keeps the "meta" count written above
            st["series"].setdefault(sid, {}).update(
                {"label": label, "fetched": _now(), "cards": len(cards),
                 "new": new, "failed": fail, "sets": sets})
            save_state(st)
            grand_new += new; grand_skip += skip; grand_fail += fail
            _log(f"{label}: {new} new, {skip} already had, {fail} failed")
    finally:
        with _lock:
            JOB.update(running=False, current="", finished=_now())
        _log(f"done -- {grand_new} downloaded, {grand_skip} skipped, "
             f"{grand_fail} failed")
    return {"new": grand_new, "skipped": grand_skip, "failed": grand_fail}


def start_refresh(series_ids=None, force=False, images=True):
    if JOB["running"]:
        return False
    threading.Thread(target=scrape, args=(series_ids, force, images),
                     daemon=True).start()
    return True


def cancel():
    with _lock:
        JOB["cancel"] = True


def overview():
    """Series list annotated with what we already have on disk."""
    st = load_state()
    try:
        series = list_series()
    except Exception:
        series = st.get("series_list", [])
    counts = {}
    if os.path.isdir(DATA_DIR):
        for d in sorted(os.listdir(DATA_DIR)):
            p = os.path.join(DATA_DIR, d)
            if os.path.isdir(p):
                counts[d] = len([f for f in os.listdir(p)
                                 if f.lower().endswith((".png", ".jpg", ".jpeg", ".webp"))])
    out = []
    for s in series:
        got = st["series"].get(s["id"]) or {}
        out.append({"id": s["id"], "label": s["label"],
                    "fetched": got.get("fetched"),
                    "cards": got.get("cards"),
                    "meta": got.get("meta"),
                    "sets": got.get("sets")})
    return {"series": out, "folders": counts, "customDir": CUSTOM_DIR,
            "metaCount": len(load_meta())}


# ------------------------------------------------------------------ CLI
if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("series")
    p = sub.add_parser("fetch")
    p.add_argument("ids", nargs="*", help="series ids (default: all not yet fetched)")
    p.add_argument("--force", action="store_true")
    p.add_argument("--meta-only", action="store_true",
                   help="store card details only, download no images")
    sub.add_parser("status")
    a = ap.parse_args()

    if a.cmd == "series":
        st = load_state()
        for s in list_series():
            got = st["series"].get(s["id"])
            mark = f"have {got['cards']:>4} cards" if got else "  not fetched"
            print(f"  {s['id']}  {mark}  {s['label']}")
    elif a.cmd == "fetch":
        r = scrape(a.ids or None, a.force, images=not a.meta_only)
        print(r)
    elif a.cmd == "status":
        ov = overview()
        for k, v in sorted(ov["folders"].items()):
            print(f"  {k:10s} {v:>5} images")
        print(f"  card details stored: {ov['metaCount']}")
