#!/usr/bin/env python3
"""
Online play for the Table: rooms, live state sync, guest limits, and the
Cloudflare quick tunnel that gives a friend a public link.

How it fits together
--------------------
* The host clicks "Host online game" on /table. The browser creates a room
  here (POST /api/room/create) holding the whole table state, and asks this
  module to start `cloudflared tunnel --url http://127.0.0.1:<port>`.
  cloudflared prints a random https://<words>.trycloudflare.com address,
  which is read from its output and handed back to the page as the link.
* The friend opens <link>/table?game=..&room=CODE. Cloudflare relays their
  requests through cloudflared to this server.
* Each browser long-polls GET /api/room/poll?since=<version>: the request is
  held open until the table changes (or 25 s pass), so moves show up on the
  other screen at once. Long polling rather than server-sent events, because
  quick tunnels don't carry SSE.
* A move is POST /api/room/move with the whole new state, the version it was
  based on, and which parts it touched (player 0, player 1, "g" for turn /
  active player / layout). If someone else moved in between, the two moves
  are merged when they touched different parts (the usual case: each player
  handling their own board); otherwise the later one is refused and that
  browser reloads the table.
* Honour system: both browsers get the full state; the opponent's hand is
  only drawn as card backs.

Guests
------
A request counts as a guest when it came through Cloudflare (it carries a
Cf-Connecting-Ip header) or was addressed to anything but localhost. Guests
may load the Table, card data and images, read deck lists, and use the room
API -- nothing that saves, deletes, exports or downloads on the host.
"""
import atexit
import json
import os
import re
import secrets
import shutil
import subprocess
import sys
import threading
import time
import urllib.parse
import urllib.request

POLL_WAIT = 25            # seconds a poll is held open
ROOM_TTL = 12 * 3600      # rooms idle this long are dropped
MAX_STATE = 8 * 1024 * 1024
HISTORY = 200             # touched-sets kept for merging late moves
INSTALL_HINT = "winget install --id Cloudflare.cloudflared"

# ------------------------------------------------------------------ guests
_LOCAL = {"localhost", "127.0.0.1", "::1"}
GUEST_GET = ("/table", "/guide", "/api/games", "/api/cards", "/api/decks", "/api/deck/", "/api/room/",
             "/thumb/", "/logo/", "/favicon.ico")
GUEST_POST = ("/api/room/",)


def is_guest(h):
    if h.headers.get("Cf-Connecting-Ip") or h.headers.get("X-Forwarded-For"):
        return True
    host = (h.headers.get("Host") or "").strip().lower()
    if host.startswith("["):                       # [::1]:8765
        host = host[1:host.find("]")]
    else:
        host = host.rsplit(":", 1)[0]
    return host not in _LOCAL


def blocked(h, method, path):
    """Send a 403 and return True when a guest asks for something host-only."""
    if not is_guest(h):
        return False
    allowed = GUEST_GET if method == "GET" else GUEST_POST
    if any(path == a or (a.endswith("/") and path.startswith(a)) for a in allowed):
        return False
    if method == "GET" and path in ("/", "/viewer", "/maker"):
        # the nav links: send guests back to the table
        q = urllib.parse.urlparse(h.path).query
        h.send_response(302)
        h.send_header("Location", "/table" + ("?" + q if q else ""))
        h.end_headers()
        return True
    h._send(403, json.dumps({"error": "not available to online guests"}))
    return True


# ------------------------------------------------------------------- rooms
class Room:
    def __init__(self, game, state):
        self.code = _new_code()
        self.game = game
        self.state = state
        self.version = 1
        self.seats = {0: secrets.token_urlsafe(16), 1: None}
        self.history = []                          # [(version, set(touched))]
        self.cond = threading.Condition()
        self.touched_at = time.time()
        self.closed = False


ROOMS = {}
CLOSED = set()                                     # codes the host closed
_ROOMS_LOCK = threading.Lock()
_CODE_CHARS = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"   # no 0/O, 1/I


def _new_code():
    while True:
        c = "".join(secrets.choice(_CODE_CHARS) for _ in range(6))
        if c not in ROOMS:
            return c


def _expire():
    now = time.time()
    with _ROOMS_LOCK:
        for c in [c for c, r in ROOMS.items() if now - r.touched_at > ROOM_TTL]:
            del ROOMS[c]


def _seat(room, token):
    for s, t in room.seats.items():
        if t and token and secrets.compare_digest(t, token):
            return s
    return None


def _merge(cur, new, touched, newlog):
    """Apply the parts of `new` named in `touched` onto a copy of `cur`."""
    out = json.loads(json.dumps(cur))
    for k in touched:
        if k == "g":
            for key, v in new.items():
                if key not in ("players", "log"):
                    out[key] = v
        elif isinstance(k, int) and 0 <= k < len(out.get("players", [])):
            out["players"][k] = new["players"][k]
    seen = {e.get("id") for e in out.get("log", [])}
    out["log"] = ([e for e in (newlog or []) if e.get("id") not in seen]
                  + out.get("log", []))[:300]
    return out


def _json(h, code, obj):
    h._send(code, json.dumps(obj))


def _missing(h, code, msg):
    """404 for an unknown room, 410 for one the host closed."""
    if code in CLOSED:
        return _json(h, 410, {"closed": True, "error": "The host closed this game."}) or True
    return _json(h, 404, {"error": msg}) or True


def handle_get(h, path, query):
    if path == "/api/room/whoami":
        return _json(h, 200, {"guest": is_guest(h), "tunnel": TUNNEL["url"]}) or True
    if path == "/api/room/poll":
        q = urllib.parse.parse_qs(query)
        code = (q.get("code") or [""])[0]
        room = ROOMS.get(code)
        if not room:
            return _missing(h, code, "no such room")
        try:
            since = int((q.get("since") or ["0"])[0])
        except ValueError:
            since = 0
        with room.cond:
            if room.version <= since:
                room.cond.wait(POLL_WAIT)
            room.touched_at = time.time()
            if room.closed:
                body = {"closed": True, "error": "The host closed this game."}
            elif room.version > since:
                body = {"version": room.version, "state": room.state,
                        "seated": [s for s, t in room.seats.items() if t]}
            else:
                body = {"version": room.version,
                        "seated": [s for s, t in room.seats.items() if t]}
        return _json(h, 200, body) or True
    if path == "/api/tunnel":
        return _json(h, 200, tunnel_status()) or True
    return False


def handle_post(h, path, p):
    if path == "/api/room/create":
        if is_guest(h):
            return _json(h, 403, {"error": "only the host can create a room"}) or True
        _expire()
        state = p.get("state")
        if not isinstance(state, dict):
            return _json(h, 400, {"error": "no state"}) or True
        room = Room(p.get("game"), state)
        with _ROOMS_LOCK:
            ROOMS[room.code] = room
        return _json(h, 200, {"code": room.code, "seat": 0, "token": room.seats[0],
                              "version": room.version}) or True

    if path == "/api/room/join":
        code = str(p.get("code") or "").upper()
        room = ROOMS.get(code)
        if not room:
            return _missing(h, code, "That room doesn't exist (any more).")
        with room.cond:
            seat = _seat(room, p.get("token"))
            token = p.get("token") if seat is not None else None
            if seat is None and room.seats[1] is None:
                seat, token = 1, secrets.token_urlsafe(16)
                room.seats[1] = token
            if seat is None:
                seat = -1                           # both seats taken: watch
            room.touched_at = time.time()
            room.cond.notify_all()                  # let the host see who joined
            return _json(h, 200, {"code": room.code, "seat": seat, "token": token,
                                  "game": room.game, "version": room.version,
                                  "state": room.state}) or True

    if path == "/api/room/move":
        code = str(p.get("code") or "")
        room = ROOMS.get(code)
        if not room:
            return _missing(h, code, "no such room")
        if _seat(room, p.get("token")) is None:
            return _json(h, 403, {"error": "not a player in this room"}) or True
        state = p.get("state")
        if not isinstance(state, dict) or len(json.dumps(state)) > MAX_STATE:
            return _json(h, 400, {"error": "bad state"}) or True
        touched = set()
        for k in p.get("touched") or []:
            touched.add(k if k == "g" else int(k))
        base = int(p.get("base") or 0)
        with room.cond:
            room.touched_at = time.time()
            if base == room.version:
                room.state = state
                merged = None
            else:
                since = [t for v, t in room.history if v > base]
                covered = room.history and room.history[0][0] <= base + 1
                clash = set().union(*since) & touched if since else set()
                if base > room.version or not covered or clash:
                    return _json(h, 409, {"conflict": True, "version": room.version,
                                          "state": room.state}) or True
                room.state = merged = _merge(room.state, state, touched, p.get("newlog"))
            room.version += 1
            room.history.append((room.version, touched))
            del room.history[:-HISTORY]
            room.cond.notify_all()
            out = {"ok": True, "version": room.version}
            if merged is not None:
                out["state"] = merged
            return _json(h, 200, out) or True

    if path == "/api/room/close":
        # the host leaves: end the room for everyone, and once no room is
        # left, stop the tunnel so the link goes dead
        room = ROOMS.get(str(p.get("code") or ""))
        if is_guest(h) or not room or _seat(room, p.get("token")) != 0:
            return _json(h, 403, {"error": "only the host can close this game"}) or True
        with room.cond:
            room.closed = True
            room.cond.notify_all()                  # wake the guest's poll with the news
        with _ROOMS_LOCK:
            ROOMS.pop(room.code, None)
            CLOSED.add(room.code)
            last = not ROOMS
        if last:
            # a moment's grace so the guest's poll answer gets out first
            threading.Timer(2.0, stop_tunnel).start()
        return _json(h, 200, {"ok": True, "tunnel_stopping": last}) or True

    if path == "/api/tunnel/start":
        if is_guest(h):
            return _json(h, 403, {"error": "host only"}) or True
        return _json(h, 200, start_tunnel(h.server.server_address[1])) or True
    if path == "/api/tunnel/stop":
        if is_guest(h):
            return _json(h, 403, {"error": "host only"}) or True
        stop_tunnel()
        return _json(h, 200, tunnel_status()) or True
    return False


# ------------------------------------------------------------------ tunnel
TUNNEL = {"proc": None, "url": None, "error": None, "log": []}
_TUNNEL_LOCK = threading.Lock()
_URL_RE = re.compile(r"https://[-a-z0-9]+\.trycloudflare\.com")


def find_cloudflared():
    exe = shutil.which("cloudflared")
    if exe:
        return exe
    cands = [os.path.join(os.environ.get(v, ""), *rest) for v, *rest in (
        ("ProgramFiles(x86)", "cloudflared", "cloudflared.exe"),
        ("ProgramFiles", "cloudflared", "cloudflared.exe"),
        ("LOCALAPPDATA", "Microsoft", "WinGet", "Links", "cloudflared.exe"),
    )]
    return next((c for c in cands if c and os.path.isfile(c)), None)


def tunnel_status():
    p = TUNNEL["proc"]
    running = bool(p and p.poll() is None)
    return {"running": running, "url": TUNNEL["url"] if running else None,
            "error": TUNNEL["error"], "installed": bool(find_cloudflared()),
            "install": INSTALL_HINT}


def start_tunnel(port, wait=40):
    """Start cloudflared (once) and return {"url"} or {"error", "install"}."""
    with _TUNNEL_LOCK:
        p = TUNNEL["proc"]
        if p and p.poll() is None and TUNNEL["url"]:
            return tunnel_status()
        exe = find_cloudflared()
        if not exe:
            TUNNEL["error"] = "cloudflared isn't installed."
            return tunnel_status()
        TUNNEL.update(url=None, error=None, log=[])
        found = threading.Event()
        ready = threading.Event()
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if sys.platform == "win32" else 0
        # 127.0.0.1, not localhost: the server listens on IPv4 only
        proc = subprocess.Popen(
            [exe, "tunnel", "--no-autoupdate", "--url", f"http://127.0.0.1:{port}"],
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
            text=True, encoding="utf-8", errors="replace", creationflags=flags)
        TUNNEL["proc"] = proc

        def reader():
            for line in proc.stdout:               # keep draining, or it blocks
                TUNNEL["log"] = (TUNNEL["log"] + [line.rstrip()])[-60:]
                m = _URL_RE.search(line)
                if m and not TUNNEL["url"]:
                    TUNNEL["url"] = m.group(0)
                    found.set()
                if "Registered tunnel connection" in line:
                    ready.set()
            found.set()
            ready.set()
        threading.Thread(target=reader, daemon=True).start()
    if not found.wait(wait) or not TUNNEL["url"]:
        tail = " | ".join(TUNNEL["log"][-4:])
        TUNNEL["error"] = "cloudflared didn't give a link" + (f": {tail}" if tail else ".")
        stop_tunnel()
        return tunnel_status()
    # cloudflared prints the address before it is live. Opening it too early
    # makes the computer remember "no such site" for minutes, so wait until
    # the connection is up and the name exists in DNS.
    ready.wait(20)
    _wait_dns(TUNNEL["url"].split("//", 1)[1])
    return tunnel_status()


def _wait_dns(host, limit=25):
    """Ask Cloudflare's public DNS (DNS over HTTPS, so this computer's own
    cache isn't touched) until `host` has an address."""
    url = "https://1.1.1.1/dns-query?type=A&name=" + urllib.parse.quote(host)
    end = time.time() + limit
    while time.time() < end:
        try:
            req = urllib.request.Request(url, headers={
                "Accept": "application/dns-json", "User-Agent": "proxy-deckbuilder/1.0"})
            with urllib.request.urlopen(req, timeout=5) as r:
                if json.load(r).get("Answer"):
                    return True
        except Exception:
            pass
        time.sleep(1)
    return False


def stop_tunnel():
    p = TUNNEL["proc"]
    if p and p.poll() is None:
        p.terminate()
        try:
            p.wait(5)
        except Exception:
            p.kill()
    TUNNEL.update(proc=None, url=None)


atexit.register(stop_tunnel)
