#!/usr/bin/env python3
"""
Cyberpunk TCG (cyberpunktcg.com).

Card data comes from the public JSON API the site itself uses:

    https://api.netdeck.gg/api/cards/cyberpunk?limit=100&offset=N
    https://api.netdeck.gg/api/cards/cyberpunk/filters
    https://api.netdeck.gg/api/cards/games

No key is needed for those, and robots.txt allows crawling. Images come from
their CloudFront CDN as 733x1024 WebP (aspect 0.7158, the same card shape as
the rest of the tool) and are converted to PNG on download so the PDF export
path stays uniform.

netdeck.gg hosts several games behind the same endpoints, so a future game on
that platform is largely a copy of this module with a different code.
"""
import io
import json
import os
import time
import urllib.request

from .base import Game, Zone, safe, blank_card, CACHE_DIR

API = "https://api.netdeck.gg/api"
GAME_KEY = "cyberpunk"
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
      "proxy-deckbuilder/1.0 (personal proxy printing)")
PAGE = 100          # the API caps limit at 100
DELAY = 0.25
RETRIES = 3


def _get(url, binary=False):
    last = None
    for attempt in range(RETRIES):
        try:
            req = urllib.request.Request(url, headers={
                "User-Agent": UA,
                "Accept": "*/*" if binary else "application/json"})
            with urllib.request.urlopen(req, timeout=45) as r:
                data = r.read()
            return data if binary else json.loads(data)
        except Exception as e:                       # noqa: BLE001
            last = e
            if getattr(e, "code", None) in (403, 404):
                raise
            time.sleep(1.5 * (attempt + 1))
    raise last


def fetch_all_cards():
    """Every card, following the API's own paging."""
    out, offset = [], 0
    while True:
        d = _get(f"{API}/cards/{GAME_KEY}?limit={PAGE}&offset={offset}")
        out.extend(d.get("items") or [])
        total = d.get("total") or len(out)
        offset += PAGE
        if offset >= total or not d.get("items"):
            return out, total
        time.sleep(DELAY)


def list_sets():
    """Sets, as the site's own filter list reports them."""
    try:
        f = _get(f"{API}/cards/{GAME_KEY}/filters")
    except Exception:
        return []
    for flt in f.get("filters", []):
        if flt.get("key") == "set":
            out = []
            for o in flt.get("options") or []:
                if isinstance(o, dict):
                    out.append({"id": o.get("value") or o.get("code"),
                                "label": o.get("name") or o.get("label")
                                or o.get("value")})
            return out
    return []


def _png_bytes(raw):
    """CDN serves WebP; store PNG so every downstream step behaves."""
    from PIL import Image
    im = Image.open(io.BytesIO(raw)).convert("RGB")
    buf = io.BytesIO()
    im.save(buf, "PNG")
    return buf.getvalue()


def normalise(c):
    """API record -> the tool's common card shape."""
    setc = (c.get("set") or {}).get("code") or "misc"
    code = c.get("print_number") or c.get("external_id")
    name = c.get("display_name") or c.get("name") or c.get("external_id")
    card_id = f"{safe(setc)}/{safe(c.get('external_id') or code)}.png"
    rec = blank_card(card_id, safe(setc), name)
    rec.update({
        # Legends are deduplicated on the BASE name: "V: Streetkid" and
        # "V: Nomad" are both "V", and their validator allows only one.
        "base_name": c.get("canonical_base_name") or c.get("name") or name,
        "code": code,
        "cat": c.get("card_type"),
        "rarity": c.get("rarity"),
        "cost": c.get("cost"),
        "power": c.get("power"),
        "ram": c.get("ram"),
        "colors": [c["color"]] if c.get("color") else [],
        "types": list(c.get("classifications") or []),
        "attrs": list(c.get("keywords") or []),
        "effect": (c.get("official_rules_text_en") or c.get("rules_text")
                   or c.get("printed_rules_text") or ""),
        "legal": (c.get("legality") or "legal") == "legal",
    })
    return rec, c.get("image_url")


def fetch(ctx, force=False, sets=None):
    """Download images and metadata. ctx gives log()/tick()/cancelled."""
    game = GAME
    root = game.data_dir()
    os.makedirs(root, exist_ok=True)

    ctx.log("querying the card API...")
    cards, total = fetch_all_cards()
    ctx.log(f"{len(cards)} cards reported (API says {total})")

    meta, new, skip, fail = {}, 0, 0, 0
    wanted = set(sets or [])
    todo = []
    for c in cards:
        if (c.get("language") or "en") != "en":
            continue                      # skip localised printings
        rec, url = normalise(c)
        meta[os.path.splitext(os.path.basename(rec["id"]))[0]] = rec
        if wanted and rec["set"] not in wanted:
            continue
        todo.append((rec, url))

    ctx.total(len(todo))
    for rec, url in todo:
        if ctx.cancelled():
            ctx.log("cancelled")
            break
        dest = os.path.join(root, rec["id"].replace("/", os.sep))
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        try:
            if os.path.exists(dest) and os.path.getsize(dest) > 0 and not force:
                skip += 1
            elif not url:
                fail += 1
                ctx.log(f"  ! {rec['id']}: no image url")
            else:
                data = _png_bytes(_get(url, binary=True))
                tmp = dest + ".part"
                with open(tmp, "wb") as f:
                    f.write(data)
                os.replace(tmp, dest)
                new += 1
                time.sleep(DELAY)
        except Exception as e:            # noqa: BLE001
            fail += 1
            ctx.log(f"  ! {rec['id']}: {e}")
        ctx.tick()

    ctx.log(f"done -- {new} downloaded, {skip} already had, {fail} failed")
    return {"meta": meta, "new": new, "skipped": skip, "failed": fail}


GAME = Game(
    code="cyberpunk",
    name="Cyberpunk TCG",
    # Standard format, taken from the site's own deck validator:
    identity=Zone(code="legends", label="Legends", min=3, max=3, copies=1,
                  unique_by="base_name", card_type="Legend",
                  counts_toward_total=False),
    deck=Zone(code="deck", label="Deck", min=40, max=50, copies=3),
    restriction="ram",
    restriction_note=(
        "For each colour, the highest RAM among your deck cards of that colour "
        "must not exceed the total RAM your Legends provide in it."),
    fetch=fetch,
    list_sets=list_sets,
    short="CP",
    accent="#d9b53a",
    notes="Standard format. Cards marked not-legal or banned are rejected.",
)
