#!/usr/bin/env python3
"""
Proxy deck builder.

Pick cards from ./data and export a print-ready PDF whose geometry is an exact
match for the reference proxy-cards.pdf layout (measured from its content
stream, not guessed):

    page      612 x 792 pt      (US Letter)
    card      180 x 249.4488 pt (63.5 x 88 mm -- standard TCG size)
    grid      3 x 3, row-major, 9 cards per page
    gutters   1.4173 pt (0.5 mm) both directions
    margins   centred: 34.5827 pt left/right, 20.4094 pt top/bottom

The one deliberate departure from the reference: it anchors the grid top-left
(14.17 pt left but 54.99 pt right), which clips the left column when printing
at "actual size". We centre the same grid instead -- card size and gutters are
identical, only the origin moves.

Images are stretched to the card rect exactly as the reference does
(keep_proportion=False), so a source image of any aspect lands identically.

Usage
    python deckbuilder.py                      # start the web UI
    python deckbuilder.py --port 8800
    python deckbuilder.py --export decks/x.json out.pdf   # headless export
"""
import argparse
import gzip
import json
import math
import mimetypes
import os
import posixpath
import re
import sys
import threading
import urllib.parse
import webbrowser
import ui_common
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import cv2
try:                      # PyMuPDF >= 1.24 renamed the module;
    import pymupdf as fitz    # importing "fitz" prints a deprecation warning
except ImportError:
    import fitz
import numpy as np

# ---------------------------------------------------------------- layout
PAGE_W, PAGE_H = 612.0, 792.0
CARD_W, CARD_H = 180.0000000000000284, 249.4488188976378069
GAP_X = 1.4173228346456604
GAP_Y = 1.4173228346456604
COLS, ROWS = 3, 3
PER_PAGE = COLS * ROWS

# The reference PDF anchors its grid top-left (left margin 14.17 pt but right
# margin 54.99 pt). Printing "actual size" therefore clips the left column on
# printers whose hardware margin exceeds 14 pt, so we centre the block instead.
# Card size and gutters are untouched -- only the origin moves.
GRID_W = COLS * CARD_W + (COLS - 1) * GAP_X
GRID_H = ROWS * CARD_H + (ROWS - 1) * GAP_Y
MARGIN_L = (PAGE_W - GRID_W) / 2.0
MARGIN_T = (PAGE_H - GRID_H) / 2.0
MARK_W = 0.567  # pt, matches the reference stream's line width

HERE = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.path.join(HERE, "data")
DECK_DIR = os.path.join(HERE, "decks")
EXPORT_DIR = os.path.join(HERE, "export")
EXTS = {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".tif", ".tiff"}

# optional SAMPLE-watermark remover, if it sits next to this file
try:
    import remove_sample_watermark as rsw
    HAS_CLEANER = True
except Exception:
    HAS_CLEANER = False

# optional custom-card maker (needs psd-tools + the template PSDs)
try:
    import maker_ui
    HAS_MAKER = True
except Exception as _e:
    maker_ui = None
    HAS_MAKER = False
    _MAKER_ERR = _e

# optional read-only card viewer
try:
    import viewer_ui
    HAS_VIEWER = True
except Exception:
    viewer_ui = None
    HAS_VIEWER = False

# optional play table
try:
    import tabletop_ui
    HAS_TABLE = True
except Exception:
    tabletop_ui = None
    HAS_TABLE = False

# online play: rooms, sync, guest limits, Cloudflare tunnel
try:
    import online
    HAS_ONLINE = True
except Exception:
    online = None
    HAS_ONLINE = False

# card games (registry of scrapers, card schemas and deck rules)
try:
    import games
    HAS_LIBRARY = bool(games.codes())
    CUSTOM_SET = games.CUSTOM_SET
except Exception as _ge:
    games = None
    HAS_LIBRARY = False
    CUSTOM_SET = "custom"
    _GAMES_ERR = _ge


def game_for(q):
    """Resolve the ?game= query parameter to a Game (falls back to default)."""
    if not HAS_LIBRARY:
        return None
    code = (q.get("game") or [None])[0] if isinstance(q, dict) else q
    return games.get(code)


def rect_for_slot(slot):
    """Card rect for slot 0..8, in PyMuPDF top-left origin coordinates."""
    r, c = divmod(slot, COLS)
    x = MARGIN_L + c * (CARD_W + GAP_X)
    y = MARGIN_T + r * (CARD_H + GAP_Y)
    return fitz.Rect(x, y, x + CARD_W, y + CARD_H)


# ---------------------------------------------------------------- cards
LOOSE_SET = "(loose)"   # images sitting directly in data/<game>/


def game_root(game):
    return game.data_dir() if game else DATA_DIR


def scan_cards(game=None):
    """Every image under data/<game>/, recursively. id is relative to it.

    The first path component is the set (OP17, welcometonightcityretail,
    custom, ...). Images sitting directly in the game folder have no set and
    are grouped under LOOSE_SET.
    """
    root = game_root(game)
    out = []
    for cur, _dirs, files in os.walk(root):
        for fn in sorted(files):
            if os.path.splitext(fn)[1].lower() not in EXTS:
                continue
            rel = os.path.relpath(os.path.join(cur, fn), root).replace(os.sep, "/")
            parts = rel.split("/")
            out.append({"id": rel,
                        "set": parts[0] if len(parts) > 1 else LOOSE_SET,
                        "name": os.path.splitext(os.path.basename(fn))[0]})
    out.sort(key=lambda c: (c["set"].lower(), c["id"].lower()))
    return out


_meta_cache = {}


def card_meta(game):
    """Scraped card details for one game, reloaded when the file changes."""
    if not (HAS_LIBRARY and game):
        return {}
    try:
        mt = os.path.getmtime(game.meta_path())
    except OSError:
        return {}
    ent = _meta_cache.get(game.code)
    if not ent or ent[0] != mt:
        _meta_cache[game.code] = (mt, games.load_meta(game))
    return _meta_cache[game.code][1]


def _public(m):
    """Detail fields the browser gets. Keys starting "_" (image URLs, back
    faces) stay server-side, which keeps a 30k-card payload smaller."""
    out = {k: v for k, v in m.items() if not k.startswith("_")}
    if m.get("_back"):                  # the table flips double-faced cards
        out["back"] = m["_back"]
    return out


def cards_with_meta(game):
    """scan_cards() plus the normalised detail fields, matched on file stem.

    Lazy-image games list every card from metadata, whether or not its image
    is on disk yet; images found on disk that metadata does not know (custom
    cards) are added as for any other game.
    """
    meta = card_meta(game)
    out = []
    known = set()
    if game is not None and game.lazy_images:
        for stem, m in meta.items():
            out.append(_public(m))
            known.add(m["id"])
        out.sort(key=lambda c: (str(c.get("name") or "").lower(), c["id"]))
    for c in scan_cards(game):
        if c["id"] in known:
            continue
        stem = os.path.splitext(os.path.basename(c["id"]))[0]
        m = meta.get(stem)
        if game is not None and game.lazy_images and stem.endswith("_b"):
            continue                       # a back face, printed with its front
        d = dict(c)
        if m:
            d.update({k: v for k, v in _public(m).items() if k not in ("id", "set")})
            if m.get("name"):
                d["name"] = m["name"]
        out.append(d)
    return out


def ensure_image(card_id, game):
    """Download a lazy game's image on first use. Returns the local path."""
    p = card_path(card_id, game)
    if game is not None and game.lazy_images and not os.path.exists(p):
        game.ensure_image(card_id, card_meta(game))
    return p


def print_faces(card_id, game):
    """The images one copy of a card prints as: the card, plus the back face
    of a double-faced card (its metadata lists it under "_back")."""
    m = card_meta(game).get(os.path.splitext(os.path.basename(card_id))[0]) or {}
    return [card_id] + ([m["_back"]] if m.get("_back") else [])


def facets(cards):
    """Distinct values for the filter dropdowns."""
    def uniq(key, flat=False):
        vals = set()
        for c in cards:
            v = c.get(key)
            if v is None or v == "":
                continue
            if flat and isinstance(v, list):
                vals.update(x for x in v if x)
            elif not isinstance(v, list):
                vals.add(v)
        return sorted(vals, key=lambda x: str(x).lower())

    def nums(key):
        return sorted({c[key] for c in cards if c.get(key) is not None})

    return {
        "sets": sorted({c["set"] for c in cards},
                       key=lambda x: (x == LOOSE_SET, x.lower())),
        "colors": uniq("colors", True),
        "cats": uniq("cat"),
        "attrs": uniq("attrs", True),
        "rarities": uniq("rarity"),
        "types": uniq("types", True),
        "costs": nums("cost"),
        "rams": nums("ram"),
        "counters": nums("counter"),
        "powers": nums("power"),
    }


def card_path(card_id, game=None):
    """Resolve a card id to a real path, refusing anything outside the game."""
    root = game_root(game)
    p = os.path.normpath(os.path.join(root, card_id.replace("/", os.sep)))
    if not os.path.abspath(p).startswith(os.path.abspath(root)):
        raise ValueError("path escapes data directory")
    return p


_thumbs = {}


def thumbnail(card_id, width=220, game=None):
    key = (game.code if game else "", card_id, width)
    if key in _thumbs:
        return _thumbs[key]
    try:
        p = ensure_image(card_id, game)
    except ValueError:
        raise
    except Exception:
        return None                       # download failed: 404 for now
    img = cv2.imread(p, cv2.IMREAD_COLOR)
    if img is None:
        return None
    h, w = img.shape[:2]
    small = cv2.resize(img, (width, max(1, round(h * width / w))),
                       interpolation=cv2.INTER_AREA)
    ok, buf = cv2.imencode(".jpg", small, [cv2.IMWRITE_JPEG_QUALITY, 82])
    data = buf.tobytes() if ok else None
    _thumbs[key] = data
    return data


# ---------------------------------------------------------------- export
def prepare_image(path):
    """Bytes to embed. Art is cleaned when imported, so this is a plain read."""
    with open(path, "rb") as f:
        return f.read()


def draw_cut_marks(page, n_on_page):
    """Thin marks in the gutters at each card corner, for cutting."""
    length = 8.0
    xs, ys = set(), set()
    for slot in range(n_on_page):
        r = rect_for_slot(slot)
        xs.update((r.x0, r.x1))
        ys.update((r.y0, r.y1))
    for x in sorted(xs):
        for y0, y1 in ((0, MARGIN_T - 2), (PAGE_H - MARGIN_T + 2, PAGE_H)):
            page.draw_line((x, max(0, y0)), (x, min(PAGE_H, y1)),
                           color=(0, 0, 0), width=MARK_W)
    for y in sorted(ys):
        for x0, x1 in ((0, MARGIN_L - 2), (PAGE_W - MARGIN_L + 2, PAGE_W)):
            page.draw_line((max(0, x0), y), (min(PAGE_W, x1), y),
                           color=(0, 0, 0), width=MARK_W)
    for x in sorted(xs):
        for y in sorted(ys):
            page.draw_line((x - length, y), (x - length / 2, y),
                           color=(0, 0, 0), width=MARK_W)


def export_pdf(entries, out_path, cut_marks=False, game=None):
    """entries: [(card_id, qty), ...] in layout order."""
    seq = []
    for cid, qty in entries:
        seq.extend(print_faces(cid, game) * max(0, int(qty)))
    if not seq:
        raise ValueError("deck is empty")

    doc = fitz.open()
    xref_cache = {}
    n_pages = math.ceil(len(seq) / PER_PAGE)

    for p in range(n_pages):
        page = doc.new_page(width=PAGE_W, height=PAGE_H)
        chunk = seq[p * PER_PAGE:(p + 1) * PER_PAGE]
        for slot, cid in enumerate(chunk):
            rect = rect_for_slot(slot)
            if cid in xref_cache:
                # reuse the already-embedded image, exactly as the reference
                # PDF reuses /I0 /I1 /I2 across all its pages
                page.insert_image(rect, xref=xref_cache[cid],
                                  keep_proportion=False)
            else:
                data = prepare_image(ensure_image(cid, game))
                xr = page.insert_image(rect, stream=data, keep_proportion=False)
                if isinstance(xr, int) and xr > 0:
                    xref_cache[cid] = xr
        if cut_marks:
            draw_cut_marks(page, len(chunk))

    doc.save(out_path, garbage=4, deflate=True)
    doc.close()
    return {"pages": n_pages, "cards": len(seq),
            "unique": len(set(seq)), "path": out_path}


# ---------------------------------------------------------------- server
class Server(ThreadingHTTPServer):
    daemon_threads = True

    def handle_error(self, request, client_address):
        exc = sys.exc_info()[1]
        if isinstance(exc, Handler.DISCONNECTS):
            return          # client went away mid-response; nothing to report
        super().handle_error(request, client_address)


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    # A browser routinely cancels in-flight requests -- lazy images scrolled
    # out of view, or the gallery re-rendering during a filter change. The
    # socket is then already closed and every write raised, printing a full
    # traceback per cancelled thumbnail. Treat it as normal and move on.
    DISCONNECTS = (ConnectionAbortedError, ConnectionResetError, BrokenPipeError)

    def _send(self, code, body, ctype="application/json", extra=None):
        if isinstance(body, str):
            body = body.encode("utf-8")
        try:
            self._send_inner(code, body, ctype, extra)
        except self.DISCONNECTS:
            pass

    def _send_inner(self, code, body, ctype, extra):
        # /api/cards for a 30k-card game is ~20 MB of JSON; gzip makes it ~3
        gz = (len(body) > 8192 and ctype.startswith(("application/json", "text/"))
              and "gzip" in (self.headers.get("Accept-Encoding") or ""))
        if gz:
            body = gzip.compress(body, 5)
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        if gz:
            self.send_header("Content-Encoding", "gzip")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        u = urllib.parse.urlparse(self.path)
        path = urllib.parse.unquote(u.path)

        if HAS_ONLINE:
            if online.blocked(self, "GET", path):
                return
            if (path.startswith("/api/room/") or path == "/api/tunnel") \
                    and online.handle_get(self, path, u.query):
                return

        if HAS_MAKER and (path == "/maker" or path.startswith("/api/maker/")):
            if maker_ui.handle_get(self, path):
                return

        if HAS_VIEWER and path == "/viewer":
            if viewer_ui.handle_get(self, path):
                return

        if HAS_TABLE and path == "/table":
            if tabletop_ui.handle_get(self, path):
                return

        if path == "/":
            return self._send(200, HTML, "text/html; charset=utf-8")

        if path == "/guide":
            # the Help tab: restart the guided tour (ui_common.py) from the
            # Deck Builder, keeping the game
            q = urllib.parse.parse_qs(u.query)
            dest = "/?tour=1" + ("&game=" + urllib.parse.quote(q["game"][0]) if q.get("game") else "")
            self.send_response(302)
            self.send_header("Location", dest)
            self.end_headers()
            return

        if path == "/api/games":
            # just the game list, for pages that don't need the cards
            game = game_for(urllib.parse.parse_qs(u.query))
            return self._send(200, json.dumps({
                "current": game.code if game else None,
                "games": ([{"code": g.code, "name": g.name, "short": g.short,
                            "accent": g.accent, "hasLogo": bool(g.logo_path())}
                           for g in (games.GAMES[c] for c in games.codes())]
                          if HAS_LIBRARY else [])}))

        if path == "/api/cards":
            q = urllib.parse.parse_qs(u.query)
            game = game_for(q)
            cards = cards_with_meta(game)
            f = facets(cards)
            return self._send(200, json.dumps({
                "cards": cards,
                "facets": f,
                "sets": f["sets"],
                "withMeta": sum(1 for c in cards if c.get("cat")),
                "game": game.code if game else None,
                "rules": game.spec() if game else None,
                "games": ([{"code": g.code, "name": g.name, "short": g.short,
                            "accent": g.accent, "hasLogo": bool(g.logo_path())}
                           for g in (games.GAMES[c] for c in games.codes())]
                          if HAS_LIBRARY else []),
                # only offer the SAMPLE remover for games whose art carries one
                "hasCleaner": HAS_CLEANER and bool(game and game.watermarked),
                "hasLibrary": HAS_LIBRARY,
                "hasMaker": HAS_MAKER and (game is None or game.code == "onepiece"),
                "customSet": CUSTOM_SET,
                "dataDir": game_root(game),
                "perPage": PER_PAGE,
            }))

        if HAS_LIBRARY and path == "/api/library/overview":
            return self._send(200, json.dumps(
                games.overview(game_for(urllib.parse.parse_qs(u.query)))))

        if HAS_LIBRARY and path == "/api/library/status":
            return self._send(200, json.dumps(games.job_status()))

        if path == "/api/decks":
            # only this game's decks; files saved before decks recorded their
            # game belong to the default one
            g = game_for(urllib.parse.parse_qs(u.query))
            default = games.DEFAULT if HAS_LIBRARY else None
            names = []
            for f in sorted(os.listdir(DECK_DIR)):
                if not f.endswith(".json"):
                    continue
                try:
                    with open(os.path.join(DECK_DIR, f), encoding="utf-8") as fh:
                        dg = json.load(fh).get("game") or default
                except Exception:
                    continue
                if g is None or dg == g.code:
                    names.append(f[:-5])
            return self._send(200, json.dumps({"decks": names}))

        if path.startswith("/api/deck/"):
            name = safe_name(path[len("/api/deck/"):])
            fp = os.path.join(DECK_DIR, name + ".json")
            if not os.path.exists(fp):
                return self._send(404, json.dumps({"error": "no such deck"}))
            with open(fp, "r", encoding="utf-8") as f:
                return self._send(200, f.read())

        if path.startswith("/thumb/"):
            # ?w= lets the hover preview ask for a bigger render of the same
            # card; thumbnail() caches per (id, width)
            try:
                w = int(urllib.parse.parse_qs(u.query).get("w", ["220"])[0])
            except ValueError:
                w = 220
            w = max(80, min(900, w))
            try:
                data = thumbnail(path[len("/thumb/"):], w,
                                 game_for(urllib.parse.parse_qs(u.query)))
            except ValueError:
                return self._send(403, b"forbidden", "text/plain")
            if data is None:
                return self._send(404, b"not found", "text/plain")
            return self._send(200, data, "image/jpeg")

        if HAS_LIBRARY and path.startswith("/logo/"):
            g = games.GAMES.get(path[len("/logo/"):])
            lp = g.logo_path() if g else None
            if not lp:
                return self._send(404, b"no logo", "text/plain")
            with open(lp, "rb") as f:
                data = f.read()
            ctype = mimetypes.guess_type(lp)[0] or "image/png"
            return self._send(200, data, ctype)

        if path.startswith("/download/"):
            name = safe_name(path[len("/download/"):], keep_ext=True)
            fp = os.path.join(EXPORT_DIR, name)
            if not os.path.exists(fp):
                return self._send(404, b"not found", "text/plain")
            with open(fp, "rb") as f:
                data = f.read()
            return self._send(200, data, "application/pdf",
                              {"Content-Disposition":
                               f'attachment; filename="{name}"'})

        return self._send(404, json.dumps({"error": "not found"}))

    def do_POST(self):
        u = urllib.parse.urlparse(self.path)
        path = urllib.parse.unquote(u.path)
        n = int(self.headers.get("Content-Length", 0))
        raw = self.rfile.read(n) if n else b""

        if HAS_ONLINE and online.blocked(self, "POST", path):
            return

        # delegated before JSON parsing: artwork upload posts raw image bytes
        if HAS_MAKER and path.startswith("/api/maker/"):
            if maker_ui.handle_post(self, path, raw):
                return

        try:
            payload = json.loads(raw or b"{}")
        except Exception:
            return self._send(400, json.dumps({"error": "bad json"}))

        if HAS_ONLINE and (path.startswith("/api/room/") or path.startswith("/api/tunnel/")):
            if online.handle_post(self, path, payload):
                return

        if HAS_LIBRARY and path == "/api/library/refresh":
            ids = payload.get("ids") or None
            started = games.start_fetch(
                game_for(payload.get("game")), bool(payload.get("force")),
                sets=ids, images=payload.get("images", True) is not False)
            return self._send(200, json.dumps(
                {"started": started,
                 "error": None if started else "a refresh is already running"}))

        if HAS_LIBRARY and path == "/api/library/clean":
            started = games.start_clean(game_for(payload.get("game")),
                                        bool(payload.get("force")))
            return self._send(200, json.dumps(
                {"started": started,
                 "error": None if started else "busy, or nothing to clean"}))

        if HAS_LIBRARY and path == "/api/library/cancel":
            games.cancel()
            return self._send(200, json.dumps({"ok": True}))

        if path == "/api/save":
            name = safe_name(payload.get("name") or "deck")
            with open(os.path.join(DECK_DIR, name + ".json"), "w",
                      encoding="utf-8") as f:
                g = game_for(payload.get("game"))
                # entries is the full print order (what --export reads); the
                # rest is the builder's own state, zone by zone
                json.dump({"name": name,
                           "game": g.code if g else None,
                           "identity": payload.get("identity") or [],
                           "zones": payload.get("zones") or {},
                           "deck": payload.get("deck"),
                           "entries": payload.get("entries", [])},
                          f, indent=2)
            return self._send(200, json.dumps({"ok": True, "name": name}))

        if path == "/api/export":
            entries = [(e["id"], e["qty"]) for e in payload.get("entries", [])]
            name = safe_name(payload.get("name") or "deck")
            out = os.path.join(EXPORT_DIR, name + ".pdf")
            try:
                info = export_pdf(entries, out,
                                  cut_marks=bool(payload.get("cutMarks")),
                                  game=game_for(payload.get("game")))
            except Exception as exc:
                return self._send(400, json.dumps({"error": str(exc)}))
            info["file"] = name + ".pdf"
            return self._send(200, json.dumps(info))

        return self._send(404, json.dumps({"error": "not found"}))


def safe_name(s, keep_ext=False):
    s = os.path.basename(s.strip()) or "deck"
    if not keep_ext:
        s = os.path.splitext(s)[0]
    s = re.sub(r"[^A-Za-z0-9._ \-]+", "_", s)
    return s or "deck"


# ---------------------------------------------------------------- UI
HTML = r"""<!doctype html>
<html><head><meta charset="utf-8"><title>Proxy Deck Builder</title>
<style>
*{box-sizing:border-box}
body{margin:0;font:14px/1.45 system-ui,Segoe UI,sans-serif;background:#14161a;color:#e6e8ec}
header{display:flex;gap:10px;align-items:center;padding:10px 14px;background:#1b1e24;
  border-bottom:1px solid #2a2f38;flex-wrap:wrap;position:sticky;top:0;z-index:5}
h1{font-size:15px;margin:0 12px 0 0;font-weight:600;letter-spacing:.2px}
input,select,button{font:inherit;color:inherit;background:#232833;border:1px solid #333a47;
  border-radius:6px;padding:6px 10px}
button{cursor:pointer}button:hover{background:#2c3342}
button.primary{background:#2f6feb;border-color:#2f6feb;font-weight:600}
button.primary:hover{background:#3b7bf5}
label.chk{display:flex;align-items:center;gap:6px;user-select:none;cursor:pointer}
a.nav{color:#aab2c0;text-decoration:none;padding:5px 10px;border-radius:6px;border:1px solid transparent}
a.nav:hover{background:#232833}a.nav.on{background:#2f6feb;color:#fff;font-weight:600}
main{display:grid;grid-template-columns:1fr 330px;gap:0;align-items:start}
#gallery{padding:14px;display:grid;gap:12px;
  grid-template-columns:repeat(auto-fill,minmax(140px,1fr))}
.card{position:relative;border-radius:8px;overflow:hidden;background:#1b1e24;
  border:1px solid #2a2f38;cursor:pointer;transition:.12s}
.card:hover{border-color:#2f6feb;transform:translateY(-2px)}
.card img{width:100%;display:block;aspect-ratio:63.5/88;object-fit:cover}
.card .nm{padding:6px 8px;font-size:12px;color:#aab2c0;white-space:nowrap;
  overflow:hidden;text-overflow:ellipsis}
.badge{position:absolute;top:6px;right:6px;background:#2f6feb;color:#fff;
  min-width:24px;height:24px;border-radius:12px;display:flex;align-items:center;
  justify-content:center;font-weight:700;font-size:12px;box-shadow:0 2px 6px #0008}
aside{position:sticky;top:53px;height:calc(100vh - 53px);overflow:auto;
  background:#1b1e24;border-left:1px solid #2a2f38;padding:14px}
.stat{display:flex;justify-content:space-between;padding:3px 0;color:#aab2c0}
.stat b{color:#e6e8ec}
.row{display:flex;align-items:center;gap:8px;padding:6px 0;border-bottom:1px solid #232833}
.row .t{flex:1;font-size:12px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.row button{padding:2px 8px;line-height:1.2}
.hint{color:#7c8698;font-size:12px;margin:8px 0}
#pages{padding:0 14px 20px}
#pagerTop{padding-bottom:0}
/* Preview is scaled 320/612 from the real PDF geometry, so every margin,
   gutter and card size below is the true layout times 0.522876. */
.pg{margin:14px 0;background:#fff;display:grid;box-sizing:border-box;
  width:320px;height:414.12px;
  grid-template-columns:repeat(3,94.12px);grid-auto-rows:130.43px;
  column-gap:0.741px;row-gap:0.741px;
  padding:10.67px 18.08px 0 18.08px;
  box-shadow:0 3px 14px #0006;align-content:start}
.pg img,.pg .empty{width:94.12px;height:130.43px;display:block}
.pg img{object-fit:fill}
.pg .empty{background:#eceff3}
.tag{color:#7c8698;font-size:12px;margin-top:14px}
#leaderSlot{margin:0 0 10px}
#leaderSlot .ld{display:flex;gap:9px;align-items:center;background:#202634;
  border:1px solid #33507e;border-radius:8px;padding:7px 9px}
#leaderSlot .ld img{width:38px;border-radius:3px;display:block}
#leaderSlot .ld .n{flex:1;font-size:12px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
#leaderSlot .none{background:#2a2213;border:1px solid #6b5416;color:#f0d79a;
  border-radius:8px;padding:8px 10px;font-size:12px}
#zones .zh{display:flex;justify-content:space-between;color:#aab2c0;font-size:12px;
  margin:10px 0 5px;text-transform:uppercase;letter-spacing:.4px}
#zones .ld{display:flex;gap:9px;align-items:center;background:#202634;
  border:1px solid #2f3a4d;border-radius:8px;padding:5px 8px;margin-bottom:5px}
#zones .ld img{width:30px;border-radius:3px;display:block}
#zones .ld .n{flex:1;font-size:12px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
#zones .none{background:#1f2430;border:1px dashed #3a4456;color:#9aa4b5;
  border-radius:8px;padding:7px 9px;font-size:12px}
.runes{background:#202634;border:1px solid #2f3a4d;border-radius:8px;padding:8px 9px}
.runes .rr{display:flex;align-items:center;gap:6px;margin:3px 0;font-size:12px}
.runes .rr .cn{flex:1}
.runes .rr b{min-width:18px;text-align:center}
.runes .rr button{padding:1px 8px;line-height:1.2}
.runes .rr select{font-size:11px;padding:2px 4px;max-width:118px}
.runes input[type=range]{width:100%;margin:6px 0 2px;accent-color:#2f6feb}
.runes .ends{display:flex;justify-content:space-between;font-size:11px;color:#7c8698}
#checks{margin:8px 0 10px;font-size:12px}
#checks .ck{display:flex;justify-content:space-between;padding:1px 0;color:#aab2c0}
#checks .ck.ok b{color:#5fbf7f}
#checks .ck.bad b{color:#ff8080}
.swatch{display:inline-block;width:10px;height:10px;border-radius:50%;
  margin-right:4px;vertical-align:-1px;box-shadow:0 0 0 1px #0006}
.overlimit{color:#ff8080;font-weight:600}
#filters{display:none;gap:8px;padding:9px 14px;background:#181b21;
  border-bottom:1px solid #2a2f38;flex-wrap:wrap;align-items:flex-end;
  position:sticky;top:53px;z-index:4}
#filters.on{display:flex}
#filters .f{display:flex;flex-direction:column;gap:3px}
#filters label{font-size:11px;color:#7c8698}
#filters select,#filters input{padding:4px 7px;font-size:13px}
#fltBtn.active{background:#2f6feb;border-color:#2f6feb;font-weight:600}
#fltCount{margin-left:6px;font-size:11px;opacity:.85}
/* hover preview: follows the cursor, flips side near the viewport edge */
#hoverPrev{position:fixed;z-index:60;pointer-events:none;opacity:0;
  transition:opacity .09s;display:none}
#hoverPrev.on{display:block;opacity:1}
/* Battlefields are stored portrait; the preview turns them back sideways */
#hoverPrev.side{width:457px;height:330px}
#hoverPrev.side img{position:absolute;left:63.5px;top:-63.5px;transform:rotate(-90deg)}
#hoverPrev img{display:block;width:330px;border-radius:12px;
  box-shadow:0 10px 34px #000c,0 0 0 1px #ffffff22;background:#0d0f12}
.row{cursor:default}
.row:hover,.card:hover{background:#232833}
#libWrap{display:none;position:fixed;inset:0;background:#000a;z-index:20;
  align-items:center;justify-content:center}
#libWrap.on{display:flex}
#lib{background:#1b1e24;border:1px solid #2a2f38;border-radius:10px;width:min(760px,94vw);
  max-height:88vh;display:flex;flex-direction:column;box-shadow:0 10px 40px #000b}
#lib h2{margin:0;padding:12px 14px;font-size:14px;border-bottom:1px solid #2a2f38}
#libList{overflow:auto;padding:10px 14px;flex:1}
#libList .r{display:flex;align-items:center;gap:9px;padding:5px 0;
  border-bottom:1px solid #232833;font-size:13px}
#libList .r .lb{flex:1;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
#libList .r .st{color:#7c8698;font-size:12px;white-space:nowrap}
#libList .r .st.ok{color:#5fbf7f}
#libFoot{padding:11px 14px;border-top:1px solid #2a2f38;display:flex;gap:8px;align-items:center;
  flex-wrap:wrap}
#libProg{flex:1;min-width:180px;font-size:12px;color:#aab2c0}
.pbar{height:6px;background:#232833;border-radius:3px;overflow:hidden;margin-top:5px}
.pbar>div{height:100%;background:#2f6feb;width:0}
__PICKER_CSS__
</style></head><body>
<div id="hoverPrev"><img alt=""></div>
<div id="libWrap"><div id="lib">
  <h2 id="libTitle">Card libraries</h2>
  <div id="libList"></div>
  <div id="libFoot">
    <label class="chk"><input type="checkbox" id="libAll"> select all</label>
    <button id="libFetchNew" class="primary">Fetch missing sets</button>
    <button id="libForce">Force re-fetch selected</button>
    <button id="libMeta">Update card data only</button>
    <button id="libClean">Remove SAMPLE from library</button>
    <button id="libCancel">Cancel</button>
    <button id="libClose" style="margin-left:auto">Close</button>
    <div id="libProg" style="flex-basis:100%">Idle.<div class="pbar"><div></div></div></div>
  </div>
</div></div>
<header>
  __PICKER_HTML__
  <a class="nav on" id="navDeck" href="/">Deck Builder</a><a class="nav" id="navMaker" href="/maker">Card Maker</a><a class="nav" id="navViewer" href="/viewer">Viewer</a><a class="nav" id="navTable" href="/table">Table</a><a class="nav" id="navGuide" href="/guide">Help</a>
  <input id="q" placeholder="Search cards..." style="width:150px">
  <select id="setSel" style="width:130px"><option value="">All sets</option></select>
  <label class="chk"><input type="checkbox" id="showCustom" checked> custom</label>
  <button id="fltBtn">Filters</button>
  <button id="clearDeck">Clear deck</button>
  <button id="libBtn">Refresh libraries</button>
  <input id="deckName" placeholder="deck name" value="deck" style="width:130px">
  <select id="deckSel"><option value="">load deck...</option></select>
  <button id="save">Save</button>
  <label class="chk"><input type="checkbox" id="marks"> cut marks</label>
  <button class="primary" id="export">Export PDF</button>
</header>
<div id="filters">
  <div class="f"><label>Colour</label><select id="fColor"></select></div>
  <div class="f"><label>Category</label><select id="fCat"></select></div>
  <div class="f"><label>Attribute</label><select id="fAttr"></select></div>
  <div class="f"><label>Rarity</label><select id="fRar"></select></div>
  <div class="f"><label>Cost</label><select id="fCost"></select></div>
  <div class="f"><label>Counter</label><select id="fCtr"></select></div>
  <div class="f"><label>RAM</label><select id="fRam"></select></div>
  <div class="f"><label>Type</label><select id="fType" style="max-width:170px"></select></div>
  <div class="f"><label>Power min</label><input id="fPmin" type="number" step="1000" style="width:92px"></div>
  <div class="f"><label>Power max</label><input id="fPmax" type="number" step="1000" style="width:92px"></div>
  <div class="f"><label>&nbsp;</label><button id="fClear">Clear</button></div>
  <div class="f"><label>&nbsp;</label><span class="tag" id="fStat" style="margin:0"></span></div>
</div>
<main>
  <div>
    <div id="pagerTop" class="pager"></div>
    <div id="gallery"></div>
    <div id="more" class="pager"></div>
    <div id="pages"></div>
  </div>
  <aside>
    <div class="stat"><span>Unique</span><b id="sUniq">0</b></div>
    <div class="stat"><span>Total cards</span><b id="sTot">0</b></div>
    <div class="stat"><span>Pages</span><b id="sPg">0</b></div>
    <div id="checks"></div>
    <div id="leaderSlot"></div>
    <div id="zones"></div>
    <div class="hint" id="deckHint">Click a card to add, right-click to remove.</div>
    <div id="deck"></div>
    <div class="tag" id="dataTag"></div>
  </aside>
</main>
<script>
let CARDS=[], DECK=[], PER=9, HASCLEAN=false, CUSTOM_SET='custom', HASLIB=false, libTimer=null;
const $=s=>document.querySelector(s);
// which game this page is showing; every card URL and API call carries it
let libWasRunning=false;
let GAME=new URLSearchParams(location.search).get('game')||'';
let GQ='';                                   // "&game=<code>" for thumb URLs
const gq=()=>GAME?('game='+encodeURIComponent(GAME)):'';
const api=p=>p+(GAME?((p.includes('?')?'&':'?')+gq()):'');
const thumb=(id,w)=>'/thumb/'+encodeURI(id)+'?w='+(w||220)+GQ;

// ---- deck rules, driven entirely by the game's spec ----
// RULES.identity is the Leader / Legends zone: picked first, restricts the
// deck. RULES.restriction says how: "color" (share a colour) or "ram" (per
// colour, a deck card's RAM must fit the RAM the identity provides).
let RULES=null;
let IDENT=[];                 // [{id,qty}] chosen Leader / Legends
let IDENT_MODE=true;          // gallery is showing identity cards
const COLOR_HEX={Red:'#d94141',Green:'#2f9e50',Blue:'#3a76d8',
                 Purple:'#9b55c9',Black:'#4a4a52',Yellow:'#d9b53a'};

let byId={};
function indexCards(){ byId={}; CARDS.forEach(c=>byId[c.id]=c); }
function card(id){ return byId[id]||{id,colors:[],cat:null}; }

function iz(){ return (RULES&&RULES.identity)||{label:'Leader',min:1,max:1,copies:1}; }
function dz(){ return (RULES&&RULES.deck)||{label:'Deck',min:null,max:null,copies:null}; }
function isIdentity(c){
  const z=iz();
  if(z.card_flag) return !!c[z.card_flag];          // MTG: c.commander
  const t=z.card_type;
  return t?String(c.cat||'').toUpperCase()===String(t).toUpperCase():false;
}
// identity cards that may also go in the main deck (legendary creatures)
const identAlsoDeck=()=>!!iz().also_in_deck;
// a further identity card is only allowed when it and every card already
// chosen carry the zone's pair flag (MTG Partner / Background)
function pairOk(c){
  const f=iz().pair_flag;
  if(!f||!IDENT.length) return true;
  return !!c[f] && IDENT.every(d=>!!card(d.id)[f]);
}
function identCount(){ return IDENT.reduce((a,d)=>a+d.qty,0); }
function deckCount(){ return DECK.reduce((a,d)=>a+d.qty,0); }
function identityFull(){ return identCount()>=(iz().min||0); }
function identColors(){
  const out=new Set();
  IDENT.forEach(d=>(card(d.id).colors||[]).forEach(x=>out.add(x)));
  return [...out];
}
function ramProvided(){                 // sum of identity RAM per colour
  const out={};
  IDENT.forEach(d=>{const c=card(d.id);
    (c.colors||[]).forEach(col=>{ if(c.ram!=null) out[col]=(out[col]||0)+c.ram*d.qty; });});
  return out;
}
function restrictionOk(c){
  const kind=RULES&&RULES.restriction;
  if(!kind||!IDENT.length) return true;
  const cc=c.colors||[];
  if(!cc.length) return true;           // no colour data: never block
  if(kind==='color'){
    const ic=identColors();
    return ic.length?cc.some(x=>ic.includes(x)):true;
  }
  if(kind==='ram'){
    if(c.ram==null) return true;
    const prov=ramProvided();
    return cc.some(col=>(prov[col]||0)>=c.ram);
  }
  if(kind==='domain'){                  // every domain must be the identity's
    const ic=identColors(), neu=(RULES.neutralColors||[]);
    return cc.filter(x=>!neu.includes(x)).every(x=>ic.includes(x));
  }
  return true;
}

// ---- optional zones (Riftbound): Chosen Champion, battlefields, runes ----
// SIDE holds every zone that is neither the identity nor the main deck, keyed
// by the zone's code, each a [{id,qty}] list like DECK.
let SIDE={};
const champZ=()=>(RULES&&RULES.champion)||null;
const sideZs=()=>(RULES&&RULES.side)||[];
const runeZ=()=>(RULES&&RULES.runes)||null;
function zoneArr(code){ return SIDE[code]||(SIDE[code]=[]); }
function zcount(code){ return (SIDE[code]||[]).reduce((a,d)=>a+d.qty,0); }
function zoneByCode(code){
  return [champZ(),runeZ()].concat(sideZs()).find(z=>z&&z.code===code)||null; }
function catIs(c,t){ return !!t && String(c.cat||'').toUpperCase()===String(t).toUpperCase(); }
function legendChampion(){
  for(const d of IDENT){ const c=card(d.id); if(c.champion) return c.champion; }
  return null;
}
// signature cards may only be for the identity's champion
function signatureOk(c){
  return !c.signature || !c.champion || !legendChampion()
      || c.champion===legendChampion();
}
function fitsDeck(c){ return restrictionOk(c) && signatureOk(c); }
// Riftbound builds in steps: Legend, then its Chosen Champion, then the
// battlefields, then the main deck. The gallery shows one step's cards at a
// time; removing a pick from the panel steps back to it.
function buildStep(){
  if(IDENT_MODE) return 'identity';
  const cz=champZ(), lc=legendChampion();
  if(cz && lc && zcount(cz.code)<(cz.min||1)) return cz.code;
  for(const z of sideZs()) if(zcount(z.code)<(z.min||0)) return z.code;
  return 'deck';
}
// copy limits count by card name where printings share one (showcase arts)
function ckey(c){ return (RULES&&RULES.copiesBy==='name')
  ? String(c.name||c.id).toLowerCase() : c.id; }
function copiesUsed(c){
  const k=ckey(c), cz=champZ();
  // an identity that counts toward the deck shares its copy limit too
  // (a Commander deck may not also run its commander)
  const pool=DECK.concat(cz?(SIDE[cz.code]||[]):[],
                         iz().counts_toward_total?IDENT:[]);
  return pool.reduce((a,d)=>a+(ckey(card(d.id))===k?d.qty:0),0);
}
// over the per-card copy limit? cards marked unlimited (basic lands,
// "a deck can have any number of cards named ...") never are
function overCopies(c,n,limit){
  return limit!=null && !c.unlimited && copiesUsed(c)+n>limit;
}
function signatureCount(){
  return DECK.reduce((a,d)=>a+(card(d.id).signature?d.qty:0),0);
}
// main deck size, including a champion zone that counts toward it
function deckTotal(){
  const cz=champZ();
  return deckCount()+((cz&&cz.counts_toward_total)?zcount(cz.code):0)
    +(iz().counts_toward_total?identCount():0);   // Commander: 100 incl. commander
}
// which zone a click on this card should fill
function targetZone(c){
  if(isIdentity(c) && !identAlsoDeck()) return 'identity';
  for(const z of sideZs()) if(catIs(c,z.card_type)) return z.code;
  const rz=runeZ(); if(rz && catIs(c,rz.card_type)) return rz.code;
  const cz=champZ();
  if(cz && catIs(c,cz.card_type) && c.champion && c.champion===legendChampion()
     && zcount(cz.code)<(cz.max||1)) return cz.code;
  return 'deck';
}
function addZone(code,id,n){
  const z=zoneByCode(code), arr=zoneArr(code), c=card(id);
  if(n>0){
    if(c.legal===false){ say(`${c.name||'That card'} is not legal in this format.`); return; }
    if(!identityFull()){ say(`Pick ${iz().min} ${iz().label} first.`); return; }
    if(!restrictionOk(c)){ say(RULES.restrictionNote||'That card does not fit your '+iz().label+'.'); return; }
    if(z.max!=null && zcount(code)+n>z.max){ say(`${z.label}: at most ${z.max}.`); return; }
    if(z.copies!=null && copiesLeft(arr,z.copies,id)<n){
      say(`${z.label}: only ${z.copies} of each card.`); return; }
    if(z.unique_by){
      const key=String(c[z.unique_by]||'').toLowerCase();
      if(arr.some(d=>d.id!==id && String(card(d.id)[z.unique_by]||'').toLowerCase()===key)){
        say(`${z.label} must all be different — "${esc(String(c[z.unique_by]))}" is already in.`);
        return; }
    }
    // the champion shares the main deck's per-name copy limit
    const cz=champZ();
    if(cz && code===cz.code && overCopies(c,n,dz().copies)){
      say(`At most ${dz().copies} copies of ${c.name}.`); return; }
  }
  const e=arr.find(d=>d.id===id);
  if(e){ e.qty+=n; if(e.qty<=0) SIDE[code]=arr.filter(d=>d.id!==id); }
  else if(n>0) arr.push({id,qty:n});
  render();
}
// drop whatever no longer fits after the identity changes; returns how many
function pruneToIdentity(){
  let dropped=0;
  const keep=(arr,ok)=>arr.filter(d=>{ if(ok(card(d.id))) return true; dropped+=d.qty; return false; });
  DECK=keep(DECK,fitsDeck);
  const cz=champZ(), lc=legendChampion();
  Object.keys(SIDE).forEach(code=>{
    SIDE[code]=keep(SIDE[code],c=>restrictionOk(c)
      && !(cz && code===cz.code && c.champion!==lc));
  });
  return dropped;
}

// ---- runes: built as a ratio across the identity's colours ----
function runeCards(col){
  const rz=runeZ(); if(!rz) return [];
  return CARDS.filter(c=>catIs(c,rz.card_type)&&(c.colors||[]).includes(col));
}
function runeCount(col){
  const rz=runeZ(); if(!rz) return 0;
  return (SIDE[rz.code]||[]).reduce((a,d)=>a+((card(d.id).colors||[]).includes(col)?d.qty:0),0);
}
// the printing new runes of a colour use: whichever you already picked,
// else the plain (Common) one
function runeDefault(col){
  const rz=runeZ();
  const have=(SIDE[rz.code]||[]).find(d=>(card(d.id).colors||[]).includes(col));
  if(have) return have.id;
  const list=runeCards(col);
  return (list.find(c=>/common/i.test(c.rarity||''))||list[0]||{}).id;
}
function setRuneCount(col,n,artId){
  const rz=runeZ(); if(!rz) return;
  const id=artId||runeDefault(col); if(!id) return;
  SIDE[rz.code]=zoneArr(rz.code).filter(d=>!(card(d.id).colors||[]).includes(col));
  if(n>0) SIDE[rz.code].push({id,qty:n});
}
function runeAdjust(col,delta){
  const rz=runeZ(); if(!rz) return;
  if(delta>0){
    if(rz.max!=null && zcount(rz.code)>=rz.max){ say(`${rz.label}: exactly ${rz.max}. Lower another colour first.`); return; }
    setRuneCount(col,runeCount(col)+1);
  } else if(runeCount(col)>0) setRuneCount(col,runeCount(col)-1);
  render();
}
// split the rune deck evenly across the identity's colours
function runeAutoSplit(){
  const rz=runeZ(), cols=identColors(); if(!rz||!cols.length) return;
  const total=rz.max||rz.min||0, base=Math.floor(total/cols.length);
  cols.forEach((col,i)=>setRuneCount(col,base+(i<total%cols.length?1:0)));
}
function copiesLeft(zoneArr,limit,id){
  if(limit==null) return Infinity;
  const e=zoneArr.find(d=>d.id===id);
  return limit-(e?e.qty:0);
}
function say(msg){
  const h=$('#deckHint'); if(!h) return;
  h.textContent=msg; h.classList.add('overlimit');
  clearTimeout(window._sayT);
  window._sayT=setTimeout(()=>{h.classList.remove('overlimit');updateHint();},3000);
}
function updateHint(){
  const h=$('#deckHint'); if(!h||h.classList.contains('overlimit')) return;
  const st=buildStep(), z=st!=='identity'&&st!=='deck'?zoneByCode(st):null;
  h.textContent = IDENT_MODE
    ? `Showing ${iz().label} cards only \u2014 pick ${iz().min} to start.`
    : z ? (z===champZ()
        ? `Showing ${legendChampion()} champion units \u2014 pick your ${z.label}.`
        : `Showing ${z.label} \u2014 pick ${z.min} (${zcount(z.code)}/${z.min}).`)
    : 'Click a card to add, right-click to remove.';
}
function qty(id){                       // copies of this exact card, any zone
  let n=0; DECK.concat(...Object.values(SIDE)).forEach(d=>{ if(d.id===id) n+=d.qty; });
  return n;
}
function identQty(id){const e=IDENT.find(d=>d.id===id);return e?e.qty:0}

function addIdentity(id,n){
  const z=iz(), c=card(id);
  if(n>0 && c.legal===false){ say(`${c.name||'That card'} is not legal in this format.`); return; }
  if(n<0){
    const e=IDENT.find(d=>d.id===id);
    if(e){ e.qty+=n; if(e.qty<=0) IDENT=IDENT.filter(d=>d.id!==id); }
    IDENT_MODE=true; render(); return;
  }
  if(identCount()+n>(z.max||1)){ say(`At most ${z.max} ${z.label}.`); return; }
  if(copiesLeft(IDENT,z.copies,id)<n){
    say(`Only ${z.copies} copy of a ${z.label} card.`); return; }
  if(!pairOk(c)){
    say(`A second ${z.label} needs both cards to have Partner (or Background).`); return; }
  // it may already sit in the main deck; it moves rather than duplicates
  if(z.counts_toward_total && DECK.some(d=>ckey(card(d.id))===ckey(c))){
    DECK=DECK.filter(d=>ckey(card(d.id))!==ckey(c)); }
  if(z.unique_by){
    const key=(c[z.unique_by]||'').toLowerCase();
    if(IDENT.some(d=>d.id!==id && String(card(d.id)[z.unique_by]||'').toLowerCase()===key)){
      say(`${z.label} must all be different cards — "${esc(c[z.unique_by])}" is already chosen.`);
      return; }
  }
  const e=IDENT.find(d=>d.id===id);
  if(e) e.qty+=n; else IDENT.push({id,qty:n});
  // dropping now-illegal cards keeps the deck valid after an identity change
  const dropped=pruneToIdentity();
  if(identityFull()){
    IDENT_MODE=false;
    const rz=runeZ();
    if(rz && !zcount(rz.code)) runeAutoSplit();   // start from an even split
  }
  render();
  if(dropped) say(`${dropped} card(s) removed: they no longer fit your ${iz().label}.`);
}

function add(id,n,toDeck){            // toDeck: "+" on a deck row never reroutes
  const c=card(id);
  if(n>0 && c.legal===false){ say(`${c.name||'That card'} is not legal in this format.`); return; }
  // identity cards go to the identity zone -- except where they may also be
  // played in the deck (Commander), and the identity is already chosen
  if(isIdentity(c)){
    const toIdent = n>0 ? (!toDeck && (IDENT_MODE || !identAlsoDeck()))
                        : (IDENT.some(d=>d.id===id) && !DECK.some(d=>d.id===id));
    if(toIdent) return addIdentity(id,n);
  }
  if(n<0){
    // take it out of whichever zone holds it, main deck first
    if(!DECK.some(d=>d.id===id)){
      const code=Object.keys(SIDE).find(k=>(SIDE[k]||[]).some(d=>d.id===id));
      if(code) addZone(code,id,n);
      return;
    }
  } else {
    const zc=toDeck?'deck':targetZone(c);
    if(zc!=='deck') return addZone(zc,id,n);
  }
  if(n>0){
    if(!identityFull()){ say(`Pick ${iz().min} ${iz().label} before adding cards.`); return; }
    if(!restrictionOk(c)){ say(RULES.restrictionNote||'That card does not fit your '+iz().label+'.'); return; }
    if(!signatureOk(c)){ say(`Signature cards must be for ${legendChampion()||'your champion'}.`); return; }
    const z=dz();
    if(z.max!=null && deckTotal()+n>z.max){ say(`${z.label} is limited to ${z.max} cards.`); return; }
    if(overCopies(c,n,z.copies)){
      say(z.copies===1?`Singleton: only one ${c.name||'copy'} per deck.`
                      :`At most ${z.copies} copies of a card.`); return; }
    if(c.signature && RULES.signatureMax!=null && signatureCount()+n>RULES.signatureMax){
      say(`At most ${RULES.signatureMax} Signature cards in total.`); return; }
  }
  const e=DECK.find(d=>d.id===id);
  if(e){e.qty+=n; if(e.qty<=0) DECK=DECK.filter(d=>d.id!==id);}
  else if(n>0) DECK.push({id,qty:n});
  render();
}

function clearDeck(){ IDENT=[]; DECK=[]; SIDE={}; IDENT_MODE=true; render(); }

// print order: identity, champion, side zones (battlefields), main deck, runes
function deckEntries(){
  const z=c=>c?(SIDE[c.code]||[]):[];
  return IDENT.concat(z(champZ()), ...sideZs().map(z), DECK, z(runeZ()));
}

function fv(id){const e=$(id);return e?e.value:'';}
function activeFilterCount(){
  return ['#fColor','#fCat','#fAttr','#fRar','#fCost','#fCtr','#fRam','#fType',
          '#fPmin','#fPmax'].filter(id=>fv(id)!=='').length;
}
function visibleCards(){
  const f=$('#q').value.trim().toLowerCase();
  const set=$('#setSel').value, showCustom=$('#showCustom').checked;
  const col=fv('#fColor'), cat=fv('#fCat'), att=fv('#fAttr'), rar=fv('#fRar');
  const cost=fv('#fCost'), ctr=fv('#fCtr'), typ=fv('#fType'), ram=fv('#fRam');
  const pmin=fv('#fPmin')===''?null:+fv('#fPmin');
  const pmax=fv('#fPmax')===''?null:+fv('#fPmax');
  const step=buildStep();
  return CARDS.filter(c=>{
    // while the identity zone is being filled the gallery offers only those
    // cards; once it is full they drop out and the rest is restricted by the
    // game's rule. "Change" on the panel goes back to the identity list.
    if(IDENT_MODE){ if(!isIdentity(c) || !pairOk(c)) return false; }
    else if(isIdentity(c) && !identAlsoDeck()) return false;
    else if(!fitsDeck(c)) return false;
    else if(step!=='deck'){
      const z=zoneByCode(step);
      if(!catIs(c,z.card_type)) return false;
      if(z===champZ() && c.champion!==legendChampion()) return false;
    }
    // once a side zone (battlefields) is done its cards leave the gallery,
    // and so do tokens and runes (the rune panel builds those)
    else if(sideZs().some(z=>catIs(c,z.card_type))) return false;
    else if(champZ() && (c.legal===false || (runeZ()&&catIs(c,runeZ().card_type)))) return false;
    if(set){ if(c.set!==set) return false; }
    else if(!showCustom && c.set===CUSTOM_SET) return false;
    if(col && !(c.colors||[]).includes(col)) return false;
    if(cat && c.cat!==cat) return false;
    if(att && !(c.attrs||[]).includes(att)) return false;
    if(rar && c.rarity!==rar) return false;
    if(typ && !(c.types||[]).includes(typ)) return false;
    if(cost!==''){ if(cost==='none'){ if(c.cost!=null) return false; }
                   else if(c.cost!==+cost) return false; }
    if(ctr!==''){ if(ctr==='none'){ if(c.counter!=null) return false; }
                  else if(c.counter!==+ctr) return false; }
    if(ram!=='' && c.ram!==+ram) return false;
    if(pmin!=null && !(c.power!=null && c.power>=pmin)) return false;
    if(pmax!=null && !(c.power!=null && c.power<=pmax)) return false;
    if(!f) return true;
    return (c.name||'').toLowerCase().includes(f)
        || c.id.toLowerCase().includes(f)
        || (c.code||'').toLowerCase().includes(f)
        || (c.types||[]).some(t=>t.toLowerCase().includes(f))
        || (c.effect||'').toLowerCase().includes(f);
  });
}
function buildFilters(fc){
  const opt=(v,l)=>`<option value="${esc(String(v))}">${esc(String(l??v))}</option>`;
  // A control with no values is noise -- One Piece has no RAM, Cyberpunk has
  // no Counter or Attribute -- so hide it rather than show an empty dropdown.
  const fill=(id,items,anyLabel,extra)=>{
    const el=$(id); if(!el) return;
    const box=el.closest('.f');
    const has=(items&&items.length)||!!extra;
    if(box) box.style.display=has?'':'none';
    if(!has){ el.value=''; return; }
    const keep=el.value;
    el.innerHTML=opt('',anyLabel)+(extra||'')+items.map(x=>opt(x)).join('');
    el.value=keep;
  };
  fill('#fColor',fc.colors||[],'Any');
  fill('#fCat',fc.cats||[],'Any');
  fill('#fAttr',fc.attrs||[],'Any');
  fill('#fRar',fc.rarities||[],'Any');
  fill('#fCost',fc.costs||[],'Any','<option value="none">none</option>');
  fill('#fCtr',fc.counters||[],'Any',
       (fc.counters&&fc.counters.length)?'<option value="none">none</option>':'');
  fill('#fRam',fc.rams||[],'Any');
  fill('#fType',fc.types||[],'Any');
  // Power scales differ per game -- One Piece counts in thousands, Cyberpunk
  // in ones -- so take the step from the data (gcd of the values present)
  // rather than assuming either.
  const ps=(fc.powers||[]).filter(x=>x!=null);
  const gcd=(a,b)=>{ while(b){ const t=b; b=a%b; a=t; } return a; };
  const step=ps.filter(x=>x>0).reduce(gcd,0)||1;
  const lo=ps.length?Math.min.apply(null,ps):0;
  const hi=ps.length?Math.max.apply(null,ps):0;
  ['#fPmin','#fPmax'].forEach(id=>{
    const el=$(id); if(!el) return;
    const box=el.closest('.f'); if(box) box.style.display=ps.length?'':'none';
    el.step=step; el.min=lo; el.max=hi;
    el.placeholder=ps.length?(lo+'-'+hi):'';
  });
}

// ---- gallery paging ----
// The gallery shows one page of PAGE_SIZE cards. It goes back to page 1 only
// when what it shows changes (search, filters, identity), not when a card is
// added -- so building a deck never throws you off the page you are on.
const PAGE_SIZE=120;
let VIS=[], PAGE_NO=0, VIS_KEY='';
function galleryKey(){
  return JSON.stringify([$('#q').value,$('#setSel').value,$('#showCustom').checked,
    ['#fColor','#fCat','#fAttr','#fRar','#fCost','#fCtr','#fRam','#fType','#fPmin','#fPmax'].map(fv),
    IDENT_MODE, IDENT.map(d=>d.id), buildStep()]);
}
function cardHtml(c){
  const q=qty(c.id);
  return `<div class="card" data-id="${esc(c.id)}">
    <img loading="lazy" src="${thumb(c.id,220)}">
    <div class="nm" title="${esc(c.id)}">${esc(c.name||name(c.id))}</div>
    ${q?`<div class="badge">${q}</div>`:''}</div>`;
}
function renderGallery(){
  const n=Math.max(1,Math.ceil(VIS.length/PAGE_SIZE));
  PAGE_NO=Math.min(Math.max(0,PAGE_NO),n-1);
  $('#gallery').innerHTML = VIS.slice(PAGE_NO*PAGE_SIZE,(PAGE_NO+1)*PAGE_SIZE).map(cardHtml).join('')
    || `<div class="hint">No cards match.</div>`;
  const ph=pagerHtml(PAGE_NO,VIS.length,PAGE_SIZE);
  ['#pagerTop','#more'].forEach(s=>{ $(s).innerHTML=ph; });
}
function goPage(p){
  PAGE_NO=p; renderGallery();
  window.scrollTo(0,0);             // the gallery starts right under the header
}
function render(){
  const vis=visibleCards();
  const key=galleryKey();
  if(key!==VIS_KEY){ VIS_KEY=key; PAGE_NO=0; }
  VIS=vis;
  const n=activeFilterCount();
  $('#fltBtn').classList.toggle('active',n>0);
  $('#fltBtn').innerHTML='Filters'+(n?`<span id="fltCount">(${n})</span>`:'');
  const fs=$('#fStat'); if(fs) fs.textContent=`${vis.length} of ${CARDS.length} cards`;
  renderGallery();

  $('#deck').innerHTML = DECK.map(d=>`<div class="row" data-id="${esc(d.id)}">
      <span class="t" title="${esc(d.id)}">${esc(card(d.id).name||name(d.id))}</span>
      <button data-m="${esc(d.id)}">-</button><b>${d.qty}</b>
      <button data-p="${esc(d.id)}">+</button></div>`).join('');

  const z=iz(), zd=dz();
  const prov=ramProvided(), ic=identColors();
  const dots=ic.map(x=>`<span class="swatch" style="background:${COLOR_HEX[x]||'#888'}"></span>${esc(x)}`
    +((RULES&&RULES.restriction==='ram')?` ${prov[x]||0} RAM`:'')).join(' &nbsp;');
  const slots=IDENT.map(d=>`<div class="ld" data-id="${esc(d.id)}"><img src="${thumb(d.id,90)}">
      <span class="n"><b>${esc(card(d.id).name||name(d.id))}</b>${d.qty>1?' x'+d.qty:''}<br>
        <span class="tag" style="margin:0">${esc(z.label)}</span></span>
      <button data-identdrop="${esc(d.id)}">Remove</button></div>`).join('');
  $('#leaderSlot').innerHTML = IDENT.length
    ? slots+`<div class="tag" style="margin-top:6px">${esc(z.label)} ${identCount()}/${z.max!=null&&z.max!==z.min?z.min+'-'+z.max:z.min}
         ${dots?'&middot; '+dots:''}
         ${identityFull()?'<button data-identedit="1" style="margin-left:6px">Change</button>':''}</div>`
    : `<div class="none">Pick ${z.min} ${esc(z.label)} card(s) to start.
         ${esc((RULES&&RULES.restrictionNote)||'')}</div>`;
  updateHint();
  renderZones();

  const tot=deckTotal();
  const over=(zd.max!=null && tot>zd.max);
  const short=(zd.min!=null && tot<zd.min);
  $('#sUniq').textContent=DECK.length;
  $('#sTot').innerHTML=`<span class="${over||short?'overlimit':''}">${tot}</span>`
    +(zd.max!=null?` / ${zd.max}`:'')
    +(zd.min!=null&&zd.min!==zd.max?` <span class="tag">(min ${zd.min})</span>`:'');
  renderChecks();

  const seq=[]; deckEntries().forEach(d=>{for(let i=0;i<d.qty;i++)seq.push(d.id)});
  $('#sPg').textContent=Math.ceil(seq.length/PER)||0;
  let html='';
  for(let p=0;p<Math.ceil(seq.length/PER);p++){
    const ch=seq.slice(p*PER,(p+1)*PER);
    html+=`<div class="tag">Page ${p+1}</div><div class="pg">`;
    for(let i=0;i<PER;i++) html += ch[i]
      ? `<img src="${thumb(ch[i],220)}">` : `<div class="empty"></div>`;
    html+='</div>';
  }
  $('#pages').innerHTML=html;
}

const L=(k,dflt)=>(RULES&&RULES.labels&&RULES.labels[k])||dflt;
function zslot(code,d){
  const c=card(d.id);
  return `<div class="ld" data-id="${esc(d.id)}"><img src="${thumb(d.id,90)}">
    <span class="n"><b>${esc(c.name||name(d.id))}</b>${d.qty>1?' x'+d.qty:''}</span>
    <button data-zdrop="${esc(code)}" data-zid="${esc(d.id)}">Remove</button></div>`;
}
// Champion / battlefield / rune panels; empty for games without those zones
function renderZones(){
  const box=$('#zones'); if(!box) return;
  if(!RULES || !IDENT.length){ box.innerHTML=''; return; }
  const head=(z,n)=>{
    const bad=n<(z.min||0)||(z.max!=null&&n>z.max);
    return `<div class="zh"><span>${esc(z.label)}</span>
      <span class="${bad?'overlimit':''}">${n}/${z.max!=null?z.max:z.min}</span></div>`;
  };
  let h='';
  const cz=champZ();
  if(cz){
    const arr=SIDE[cz.code]||[], lc=legendChampion();
    h+=head(cz,zcount(cz.code));
    h+=arr.length?arr.map(d=>zslot(cz.code,d)).join('')
      :`<div class="none">${lc?`Click a ${esc(lc)} champion unit to make it your ${esc(cz.label)}.`
                               :'Pick a '+esc(iz().label)+' first.'}</div>`;
  }
  sideZs().forEach(z=>{
    const arr=SIDE[z.code]||[];
    h+=head(z,zcount(z.code));
    h+=arr.length?arr.map(d=>zslot(z.code,d)).join('')
      :`<div class="none">Click ${esc(z.label)} cards in the gallery to add them
         (${esc(L('cat','Category'))} filter: ${esc(z.card_type)}).</div>`;
  });
  const rz=runeZ();
  if(rz){
    const cols=identColors();
    h+=head(rz,zcount(rz.code))+'<div class="runes">'+cols.map(col=>{
      const list=runeCards(col), cur=runeDefault(col);
      return `<div class="rr"><span class="swatch" style="background:${COLOR_HEX[col]||'#888'}"></span>
        <span class="cn">${esc(col)}</span>
        <button data-rune="${esc(col)}" data-d="-1">-</button>
        <b data-runen="${esc(col)}">${runeCount(col)}</b>
        <button data-rune="${esc(col)}" data-d="1">+</button>
        <select data-runeart="${esc(col)}" title="Printing used for these runes">${list.map(c=>
          `<option value="${esc(c.id)}"${c.id===cur?' selected':''}>${esc(c.code||name(c.id))} ${esc(c.rarity||'')}</option>`).join('')}</select></div>`;
    }).join('')
    +(cols.length===2
      ? `<input type="range" id="runeRatio" min="0" max="${rz.max||rz.min}" value="${runeCount(cols[1])}">
         <div class="ends"><span>&larr; more ${esc(cols[0])}</span>
           <button data-runesplit="1" style="padding:0 7px;font-size:11px">even split</button>
           <span>more ${esc(cols[1])} &rarr;</span></div>`:'')
    +'</div>';
  }
  box.innerHTML=h;
}
// one line per rule with a tick or cross, so the deck's state reads at a glance
function renderChecks(){
  const el=$('#checks'); if(!el) return;
  if(!RULES){ el.innerHTML=''; return; }
  const rows=[];
  const line=(label,n,min,max)=>{
    const ok=(min==null||n>=min)&&(max==null||n<=max);
    const lim=max!=null?(min!=null&&min!==max?` (${min}-${max})`:` / ${max}`):(min!=null?` / ${min}+`:'');
    rows.push(`<div class="ck ${ok?'ok':'bad'}"><span>${esc(label)}</span><b>${n}${lim} ${ok?'&#10003;':'&#10007;'}</b></div>`);
  };
  const z=iz(); line(z.label,identCount(),z.min,z.max);
  const cz=champZ(); if(cz) line(cz.label,zcount(cz.code),cz.min,cz.max);
  const d=dz(); line(d.label,deckTotal(),d.min,d.max);
  if(RULES.signatureMax!=null) line('Signature cards',signatureCount(),null,RULES.signatureMax);
  sideZs().concat(runeZ()?[runeZ()]:[]).forEach(s=>line(s.label,zcount(s.code),s.min,s.max));
  el.innerHTML=rows.join('');
}
$('#zones').addEventListener('click',e=>{
  const t=e.target.closest('button'); if(!t) return;
  if(t.dataset.zdrop) addZone(t.dataset.zdrop,t.dataset.zid,-1);
  if(t.dataset.rune) runeAdjust(t.dataset.rune,+t.dataset.d);
  if(t.dataset.runesplit){ runeAutoSplit(); render(); }
});
$('#zones').addEventListener('change',e=>{
  const t=e.target;
  if(t.dataset.runeart){
    setRuneCount(t.dataset.runeart,runeCount(t.dataset.runeart),t.value); render(); }
  if(t.id==='runeRatio') render();       // drag finished: redraw everything
});
// while dragging only the numbers update -- re-rendering would drop the drag
$('#zones').addEventListener('input',e=>{
  if(e.target.id!=='runeRatio') return;
  const cols=identColors(), rz=runeZ(), v=+e.target.value;
  // value is the right-hand colour's share, so dragging right gives it more
  setRuneCount(cols[1],v); setRuneCount(cols[0],(rz.max||rz.min||0)-v);
  document.querySelectorAll('#zones [data-runen]').forEach(b=>b.textContent=runeCount(b.dataset.runen));
});
const esc=s=>s.replace(/[&<>"]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));
const name=id=>id.split('/').pop().replace(/\.[^.]+$/,'');

wirePager([$('#pagerTop'),$('#more')],goPage);
$('#gallery').addEventListener('click',e=>{
  const c=e.target.closest('.card'); if(c) add(c.dataset.id,1);});
$('#gallery').addEventListener('contextmenu',e=>{
  const c=e.target.closest('.card'); if(c){e.preventDefault(); add(c.dataset.id,-1);}});
$('#deck').addEventListener('click',e=>{
  if(e.target.dataset.p) add(e.target.dataset.p,1,true);
  if(e.target.dataset.m) add(e.target.dataset.m,-1);});
$('#leaderSlot').addEventListener('click',e=>{
  if(e.target.dataset.identedit){ IDENT_MODE=true; render(); }
  if(e.target.dataset.identdrop){ addIdentity(e.target.dataset.identdrop,-1); }});
$('#clearDeck').onclick=()=>{
  if(!IDENT.length && !DECK.length) return;
  if(confirm('Clear the leader and all '+deckCount()+' card(s)?')) clearDeck();
};
let qTimer=null;
$('#q').addEventListener('input',()=>{
  clearTimeout(qTimer); qTimer=setTimeout(render,140);
});
$('#setSel').addEventListener('change',render);

$('#showCustom').addEventListener('change',render);
['#fColor','#fCat','#fAttr','#fRar','#fCost','#fCtr','#fRam','#fType','#fPmin','#fPmax']
  .forEach(id=>$(id) && $(id).addEventListener('change',render));
['#fPmin','#fPmax'].forEach(id=>$(id).addEventListener('input',()=>{
  clearTimeout(qTimer); qTimer=setTimeout(render,220);
}));
$('#fltBtn').onclick=()=>{ $('#filters').classList.toggle('on'); hpHide(); };
$('#fClear').onclick=()=>{
  ['#fColor','#fCat','#fAttr','#fRar','#fCost','#fCtr','#fRam','#fType','#fPmin','#fPmax']
    .forEach(id=>{ if($(id)) $(id).value=''; });
  render();
};

$('#save').onclick=async()=>{
  const name=$('#deckName').value||'deck';
  await fetch('/api/save',{method:'POST',headers:{'Content-Type':'application/json'},
    body:JSON.stringify({name,game:GAME,identity:IDENT,zones:SIDE,deck:DECK,
                         entries:deckEntries()})});
  await loadDeckList(); alert('Saved deck "'+name+'"');
};
$('#deckSel').onchange=async e=>{
  if(!e.target.value)return;
  const r=await fetch('/api/deck/'+encodeURIComponent(e.target.value));
  const d=await r.json();
  const all=d.entries||[];
  // identity cards are stored separately; older decks are recovered by type
  IDENT=(d.identity&&d.identity.length)?d.identity.slice()
       :(d.leader?[{id:d.leader,qty:1}]:all.filter(e=>isIdentity(card(e.id))));
  SIDE={};
  if(Array.isArray(d.deck)){              // saved zone by zone
    DECK=d.deck.map(e=>({id:e.id,qty:e.qty}));
    Object.entries(d.zones||{}).forEach(([k,v])=>{
      SIDE[k]=(v||[]).map(e=>({id:e.id,qty:e.qty})); });
  } else {
    const idset=new Set(IDENT.map(e=>e.id));
    DECK=all.filter(e=>!idset.has(e.id));
  }
  IDENT_MODE=!identityFull();
  $('#deckName').value=d.name||'deck'; render();
};
$('#export').onclick=async()=>{
  if(!IDENT.length && !DECK.length){alert('Deck is empty.');return}
  const btn=$('#export'); btn.disabled=true; btn.textContent='Exporting...';
  try{
    const r=await fetch(api('/api/export'),{method:'POST',
      headers:{'Content-Type':'application/json'},
      body:JSON.stringify({name:$('#deckName').value||'deck',entries:deckEntries(),
        cutMarks:$('#marks').checked,game:GAME})});
    const d=await r.json();
    if(d.error) alert('Export failed: '+d.error);
    else { window.location='/download/'+encodeURIComponent(d.file);
           btn.textContent=`${d.pages} page(s)`; setTimeout(()=>btn.textContent='Export PDF',2500); }
  } finally { btn.disabled=false; }
};

// ---- hover preview ----
// One floating element serves both the gallery and the deck list, so the
// deck rows (which are just filenames) become identifiable at a glance.
const HP=$('#hoverPrev'), HPI=HP.querySelector('img');
let hpId=null, hpSide=false;
const PREV_W=330, PREV_H=Math.round(PREV_W*88/63.5);   // card aspect, so no
                                                       // layout read is needed

function hpPlace(x,y){
  const pad=14;
  const vw=innerWidth||document.documentElement.clientWidth||1200;
  const vh=innerHeight||document.documentElement.clientHeight||800;
  const W=hpSide?PREV_H:PREV_W, H=hpSide?PREV_W:PREV_H;
  let px=x+pad, py=y-H/2;
  if(px+W>vw-6) px=x-W-pad;             // flip to the cursor's left near the edge
  if(px<6) px=6;
  if(py<6) py=6;
  if(py+H>vh-6) py=vh-H-6;
  HP.style.left=Math.round(px)+'px';
  HP.style.top=Math.round(py)+'px';
}
function hpHide(){ HP.classList.remove('on'); hpId=null; }

document.addEventListener('mousemove',e=>{
  const el=e.target.closest && e.target.closest('#gallery .card, #deck .row, #leaderSlot .ld, #zones .ld');
  if(el && el.dataset.id){
    if(el.dataset.id!==hpId){
      hpId=el.dataset.id;
      hpSide=/battlefield/i.test(card(hpId).cat||'');
      HP.classList.toggle('side',hpSide);
      HPI.src=thumb(hpId,PREV_W);
      HP.classList.add('on');
    }
    hpPlace(e.clientX,e.clientY);        // positioned synchronously: rAF is
                                         // throttled in background tabs
  } else if(hpId) hpHide();
},{passive:true});
document.addEventListener('mouseleave',hpHide);
window.addEventListener('scroll',hpHide,{passive:true});
$('#libBtn').addEventListener('click',hpHide);

// ---- card library refresh ----
const LW=$('#libWrap');
function selectedIds(){return [...document.querySelectorAll('#libList input[data-sid]:checked')].map(i=>i.dataset.sid);}
async function libRefreshList(){
  try{
    const d=await (await fetch(api('/api/library/overview'))).json();
    $('#libList').innerHTML=d.series.map(s=>{
      const have=s.fetched?`<span class="st ok">${s.cards} cards</span>`
        :(s.meta?`<span class="st">${s.meta} details, no images</span>`
               :'<span class="st">not fetched</span>');
      return `<div class="r"><input type="checkbox" data-sid="${esc(s.id)}">
        <span class="lb" title="${esc(s.label)}">${esc(s.label)}</span>${have}</div>`;
    }).join('');
  }catch(e){ $('#libList').innerHTML='<div class="tag">Failed to load: '+esc(e)+'</div>'; }
}
async function libOpen(){
  LW.classList.add('on');
  $('#libList').innerHTML='<div class="tag">Loading set list...</div>';
  await libRefreshList();
  libPoll();
}
function libClose(){ LW.classList.remove('on'); if(libTimer){clearInterval(libTimer);libTimer=null;} }
async function libPoll(){
  if(libTimer) clearInterval(libTimer);
  libTimer=setInterval(async()=>{
    let j; try{ j=await (await fetch('/api/library/status')).json(); }catch(e){ return; }
    const pct=j.total?Math.round(100*j.done/j.total):0;
    $('#libProg').innerHTML=(j.running
        ? `${esc(j.current||'Working')} &mdash; ${j.done}/${j.total} (${pct}%)`
        : (libWasRunning?'Finished.':'Idle.'))
      +`<div class="pbar"><div style="width:${pct}%"></div></div>`
      +(j.log&&j.log.length?`<div class="tag" style="margin-top:6px">`
        +j.log.slice(-6).map(esc).join('<br>')+`</div>`:'');
    if(j.running){ libWasRunning=true; return; }
    // Nothing running: stop polling. Only react to a finish we actually
    // watched happen -- the server's "finished" stamp persists, so reacting
    // to it every tick reopened this dialog forever and made it flicker.
    clearInterval(libTimer); libTimer=null;
    if(libWasRunning){
      libWasRunning=false;
      await refreshCards();
      if(LW.classList.contains('on')) await libRefreshList();
    }
  },900);
}
async function libStart(ids,force,images){
  if(images===undefined) images=true;
  const r=await fetch('/api/library/refresh',{method:'POST',
    headers:{'Content-Type':'application/json'},body:JSON.stringify({ids,force,images,game:GAME})});
  const d=await r.json();
  if(d.error) alert(d.error); else libPoll();
}
$('#libBtn').onclick=libOpen;
$('#libClose').onclick=libClose;
LW.onclick=e=>{ if(e.target===LW) libClose(); };
$('#libAll').onchange=e=>document.querySelectorAll('#libList input[data-sid]').forEach(i=>i.checked=e.target.checked);
$('#libFetchNew').onclick=()=>libStart(null,false);
$('#libClean').onclick=async()=>{
  if(!confirm('Remove the SAMPLE overlay from every imported card? This rewrites the image files once; new downloads are cleaned automatically.')) return;
  const r=await fetch('/api/library/clean',{method:'POST',
    headers:{'Content-Type':'application/json'},body:JSON.stringify({game:GAME})});
  const d=await r.json();
  if(d.error) alert(d.error); else libPoll();
};
$('#libMeta').onclick=()=>{
  const ids=selectedIds();
  libStart(ids.length?ids:null,false,false);   // details only
};
$('#libForce').onclick=()=>{ const ids=selectedIds();
  if(!ids.length){alert('Tick the sets you want re-fetched.');return;} libStart(ids,true); };
$('#libCancel').onclick=()=>fetch('/api/library/cancel',{method:'POST',
  headers:{'Content-Type':'application/json'},body:'{}'});

async function refreshCards(){
  const d=await (await fetch(api('/api/cards'))).json();
  CARDS=d.cards; CUSTOM_SET=d.customSet||CUSTOM_SET; indexCards();
  buildFilters(d.facets||{});
  const keep=$('#setSel').value;
  $('#setSel').innerHTML='<option value="">All sets</option>'
    +(d.sets||[]).map(x=>`<option${x===keep?' selected':''}>${esc(x)}</option>`).join('');
  render();
}

async function loadDeckList(){
  const d=await (await fetch(api('/api/decks'))).json();
  $('#deckSel').innerHTML='<option value="">load deck...</option>'+
    d.decks.map(n=>`<option>${esc(n)}</option>`).join('');
}
__PICKER_JS__
(async()=>{
  const d=await (await fetch(api('/api/cards'))).json();
  CARDS=d.cards; PER=d.perPage; HASCLEAN=d.hasCleaner; indexCards();
  CUSTOM_SET=d.customSet||'custom'; HASLIB=!!d.hasLibrary;
  GAME=d.game||GAME; GQ=GAME?('&game='+encodeURIComponent(GAME)):'';
  RULES=d.rules||RULES;
  if(RULES){ IDENT_MODE=!identityFull();
             Object.assign(COLOR_HEX,RULES.colorHex||{});
             applyFilterLabels(RULES.labels);
             $('#libTitle').textContent='Card libraries — '+RULES.name; }
  buildGamePicker(d.games, GAME, c=>'/?game='+encodeURIComponent(c));
  if(!d.hasCleaner && $('#libClean')) $('#libClean').style.display='none';
  // every tab keeps the current game, including the one you are already on --
  // otherwise clicking it drops ?game= and silently falls back to the default
  const q=GAME?('?game='+encodeURIComponent(GAME)):'';
  $('#navDeck').href='/'+q;
  // the Card Maker is One Piece only, so never hand it another game
  $('#navMaker').href='/maker'+(d.hasMaker?q:'');
  $('#navViewer').href='/viewer'+q;
  $('#navTable').href='/table'+q; $('#navGuide').href='/guide'+q;
  if(!d.hasMaker) $('#navMaker').style.display='none';
  buildFilters(d.facets||{});
  const keep=$('#setSel').value;
  $('#setSel').innerHTML='<option value="">All sets</option>'
    +(d.sets||[]).map(x=>`<option${x===keep?' selected':''}>${esc(x)}</option>`).join('');
  if(!HASLIB){ $('#libBtn').disabled=true; $('#libBtn').title='library.py not available'; }
  $('#dataTag').textContent='data: '+d.dataDir;

  await loadDeckList(); render();
})();
</script></body></html>
"""


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--no-browser", action="store_true")
    ap.add_argument("--export", nargs=2, metavar=("DECK_JSON", "OUT_PDF"),
                    help="headless export, skips the UI")
    ap.add_argument("--cut-marks", action="store_true")
    ap.add_argument("--clean-library", metavar="GAME", default=None,
                    help="one-off: strip the SAMPLE overlay from art imported "
                         "before cleaning-on-import existed")
    args = ap.parse_args()

    for d in (DATA_DIR, DECK_DIR, EXPORT_DIR):
        os.makedirs(d, exist_ok=True)

    if args.clean_library:
        g = game_for(args.clean_library)
        if not (g and g.watermarked):
            print(f"{args.clean_library}: nothing to clean (art has no watermark)")
            return
        import time
        games.start_clean(g)
        last = -1
        while True:
            j = games.job_status()
            if j["total"] and j["done"] != last:
                last = j["done"]
                print(chr(13) + f"  {j['done']}/{j['total']}",
                      end="", flush=True)
            if not j["running"] and j["finished"]:
                break
            time.sleep(0.3)
        print()
        for line in games.job_status()["log"][-3:]:
            print(" ", line)
        return

    if args.export:
        with open(args.export[0], "r", encoding="utf-8") as f:
            deck = json.load(f)
        entries = [(e["id"], e["qty"]) for e in deck.get("entries", [])]
        # deck files record which game they belong to; ids are relative to it
        info = export_pdf(entries, args.export[1], args.cut_marks,
                          game=game_for(deck.get("game")))
        print(f"{info['pages']} page(s), {info['cards']} cards "
              f"({info['unique']} unique) -> {info['path']}")
        return

    srv = Server(("127.0.0.1", args.port), Handler)
    url = f"http://127.0.0.1:{args.port}/"
    print(f"Proxy Deck Builder  ->  {url}")
    print(f"  data folder : {DATA_DIR}")
    print(f"  watermark removal: {'available' if HAS_CLEANER else 'not found'}")
    if HAS_MAKER:
        import cardmaker
        tpl = ", ".join(sorted(cardmaker.TEMPLATES)) or "no PSDs found"
        print(f"  card maker  : {url}maker  (templates: {tpl})")
    else:
        print(f"  card maker  : unavailable ({_MAKER_ERR})")
    if HAS_VIEWER:
        print(f"  viewer      : {url}viewer")
    if HAS_LIBRARY:
        print(f"  games       : {len(games.codes())} registered")
        for code in games.codes():
            g = games.get(code)
            cards = scan_cards(g)
            sets = {c["set"] for c in cards} - {LOOSE_SET}
            meta = len(games.load_meta(g))
            star = "*" if code == games.DEFAULT else " "
            print(f"   {star}{g.name:<18} {len(cards):>5} images  "
                  f"{len(sets):>3} sets  {meta:>5} with details   {url}?game={code}")
    else:
        print(f"  games       : unavailable ({_GAMES_ERR})")
    print("Ctrl-C to stop.")
    if not args.no_browser:
        threading.Timer(0.6, lambda: webbrowser.open(url)).start()
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print("\nstopped.")


# the shared game picker replaces the old page title
HTML = (HTML.replace("__PICKER_CSS__", ui_common.PICKER_CSS)
        .replace("__PICKER_HTML__", ui_common.PICKER_HTML)
        .replace("__PICKER_JS__", ui_common.PICKER_JS))


if __name__ == "__main__":
    main()

