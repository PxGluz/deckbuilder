#!/usr/bin/env python3
"""
Game registry and the shared fetch runner.

To add a game: write a module here exposing GAME (a games.base.Game) and list
it in _MODULES below. Everything else -- gallery, filters, previews, deck
rules, PDF export, viewer -- picks it up without further changes.
"""
import inspect
import json
import os
import threading
from datetime import datetime, timezone

from .base import CACHE_DIR, CUSTOM_SET, DATA_DIR, LOOSE_SET, Game, Zone, safe  # noqa: F401

_MODULES = ["onepiece", "cyberpunk", "riftbound", "mtg"]

GAMES = {}
for _name in _MODULES:
    try:
        _mod = __import__(f"games.{_name}", fromlist=["GAME"])
        GAMES[_mod.GAME.code] = _mod.GAME
    except Exception as _e:                       # noqa: BLE001
        print(f"  [games] {_name} unavailable: {_e}")

DEFAULT = "onepiece" if "onepiece" in GAMES else (next(iter(GAMES), None))


def get(code):
    return GAMES.get(code) or GAMES.get(DEFAULT)


def codes():
    return list(GAMES)


# ------------------------------------------------------------ metadata
def load_meta(game):
    try:
        with open(game.meta_path(), encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def save_meta(game, meta):
    os.makedirs(CACHE_DIR, exist_ok=True)
    tmp = game.meta_path() + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(meta, f, ensure_ascii=False, separators=(",", ":"))
    os.replace(tmp, game.meta_path())


def load_state(game):
    try:
        with open(game.state_path(), encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {"series": {}}


def save_state(game, st):
    os.makedirs(CACHE_DIR, exist_ok=True)
    tmp = game.state_path() + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(st, f, indent=1, ensure_ascii=False)
    os.replace(tmp, game.state_path())


# ------------------------------------------------------------- runner
_lock = threading.Lock()
JOB = {"running": False, "game": None, "done": 0, "total": 0, "current": "",
       "log": [], "started": None, "finished": None, "cancel": False}


class Ctx:
    """What a game's fetch() reports progress through."""

    def __init__(self, game):
        self.game = game
        self._state = load_state(game)

    def log(self, msg):
        with _lock:
            JOB["log"].append(msg)
            del JOB["log"][:-400]

    def tick(self, n=1):
        with _lock:
            JOB["done"] += n

    def total(self, n):
        with _lock:
            JOB["total"] = n

    def total_so_far(self):
        return JOB["total"]

    def current(self, label):
        with _lock:
            JOB["current"] = label

    def cancelled(self):
        return JOB["cancel"]

    def state(self):
        return self._state

    def now(self):
        return datetime.now(timezone.utc).isoformat(timespec="seconds")


def job_status():
    with _lock:
        j = dict(JOB)
        j["log"] = JOB["log"][-40:]
    return j


def cancel():
    with _lock:
        JOB["cancel"] = True


def _run(game, force, sets, images):
    ctx = Ctx(game)
    with _lock:
        JOB.update(running=True, game=game.code, done=0, total=0, current="",
                   log=[], started=ctx.now(), finished=None, cancel=False)
    try:
        kw = {"force": force, "sets": sets}
        # only pass "details only" to scrapers that support it
        if "images" in inspect.signature(game.fetch).parameters:
            kw["images"] = images
        res = game.fetch(ctx, **kw) or {}
        meta = load_meta(game)
        meta.update(res.get("meta") or {})
        save_meta(game, meta)
        save_state(game, ctx.state())
    except Exception as e:                        # noqa: BLE001
        ctx.log(f"FAILED: {type(e).__name__}: {e}")
    finally:
        with _lock:
            JOB.update(running=False, current="", finished=ctx.now())


def _run_clean(game, force):
    ctx = Ctx(game)
    with _lock:
        JOB.update(running=True, game=game.code, done=0, total=0,
                   current=f"cleaning {game.name} art", log=[],
                   started=ctx.now(), finished=None, cancel=False)
    try:
        mod = __import__(f"games.{game.code}", fromlist=["clean_library"])
        mod.clean_library(ctx, force=force)
    except Exception as e:                        # noqa: BLE001
        ctx.log(f"FAILED: {type(e).__name__}: {e}")
    finally:
        with _lock:
            JOB.update(running=False, current="", finished=ctx.now())


def start_clean(game, force=False):
    """Strip the watermark from art imported before cleaning-on-import."""
    if JOB["running"] or not game or not game.watermarked:
        return False
    threading.Thread(target=_run_clean, args=(game, force), daemon=True).start()
    return True


def start_fetch(game, force=False, sets=None, images=True):
    if JOB["running"]:
        return False
    threading.Thread(target=_run, args=(game, force, sets, images),
                     daemon=True).start()
    return True


def overview(game):
    """Sets the game offers, annotated with what is already on disk."""
    st = load_state(game)
    counts = {}
    root = game.data_dir()
    if os.path.isdir(root):
        for d in sorted(os.listdir(root)):
            p = os.path.join(root, d)
            if os.path.isdir(p):
                counts[d] = len([f for f in os.listdir(p)
                                 if f.lower().endswith((".png", ".jpg", ".jpeg", ".webp"))])
    sets = game.list_sets() if game.list_sets else []
    out = []
    for s in sets:
        got = st.get("series", {}).get(s["id"]) or {}
        out.append({"id": s["id"], "label": s["label"],
                    "fetched": got.get("fetched"), "cards": got.get("cards"),
                    "meta": got.get("meta")})
    return {"game": game.code, "series": out, "folders": counts,
            "customDir": CUSTOM_SET, "metaCount": len(load_meta(game))}
