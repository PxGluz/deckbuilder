#!/usr/bin/env python3
"""
Magic: The Gathering, Commander format, from Scryfall (scryfall.com).

Card data is Scryfall's "Oracle Cards" bulk file: one record per card (per
Oracle id), on the most recent recognisable printing -- so no reprint
duplicates. It is a ~25 MB gzipped JSONL file regenerated daily, streamed
line by line:

    https://api.scryfall.com/bulk-data/oracle-cards  -> jsonl_download_uri

Scryfall asks every API request to send an accurate User-Agent and an Accept
header, and for heavy lookups to use bulk files rather than the API -- which
is exactly what this does. Card images come from their CDN (cards.scryfall.io)
and are NOT fetched in bulk: 30k images would be several GB. The library is
listed from metadata alone (Game.lazy_images) and each card's "large" JPEG
(672x936) is downloaded the first time a thumbnail, preview or PDF needs it.

Scryfall image guidelines: never crop, watermark, recolour or distort the
images. We store them as served; the PDF fits them to 63.5x88 mm, within 0.5%
of the image's own aspect.

Double-faced cards keep their back face as a second image ("<id>_b.jpg"),
printed right after the front.

Field mapping into the common record (see GAME.labels):

    colors  <- color_identity  (what Commander restricts on)
    cat     <- card types      (Creature, Artifact Creature, Instant...)
    types   <- supertypes + subtypes (Legendary, Elf, Equipment...)
    cost    <- mana value
    power   <- power (numeric only)
    attrs   <- keywords
    commander / partner / unlimited <- Commander rules flags
"""
import gzip
import io
import json
import os
import re
import threading
import time
import urllib.request

from .base import Game, Zone, safe, blank_card

UA = "proxy-deckbuilder/1.0 (personal proxy printing)"
BULK = "https://api.scryfall.com/bulk-data/oracle-cards"
FOLDER = "cards"
SERIES = "oracle"

COLOR_NAMES = {"W": "White", "U": "Blue", "B": "Black", "R": "Red", "G": "Green"}
SUPERTYPES = {"Legendary", "Basic", "Snow", "World", "Ongoing", "Host", "Elite"}
PARTNER_KEYWORDS = {"Partner", "Partner with", "Friends forever",
                    "Choose a background", "Doctor's companion"}
ANY_NUMBER = re.compile(r"A deck can have (any number|up to \w+) of cards named", re.I)


def _req(url, accept="*/*"):
    return urllib.request.Request(url, headers={"User-Agent": UA, "Accept": accept})


def _get(url, accept="*/*", retries=3):
    last = None
    for attempt in range(retries):
        try:
            with urllib.request.urlopen(_req(url, accept), timeout=60) as r:
                return r.read()
        except Exception as e:                       # noqa: BLE001
            last = e
            if getattr(e, "code", None) in (400, 403, 404):
                raise
            time.sleep(1.5 * (attempt + 1))
    raise last


# ------------------------------------------------------------- normalise
def _faces(c):
    return c.get("card_faces") or [c]


def _type_split(type_line):
    """'Legendary Artifact Creature — Elf Druid' -> ('Artifact Creature',
    ['Legendary', 'Elf', 'Druid'])"""
    left, _, right = (type_line or "").partition("—")
    words = left.split()
    sup = [w for w in words if w in SUPERTYPES]
    main = " ".join(w for w in words if w not in SUPERTYPES)
    return main or "Unknown", sup + right.split()


def _int(v):
    try:
        return int(float(v))
    except (TypeError, ValueError):
        return None


def _image(face):
    return (face.get("image_uris") or {}).get("large")


def normalise(c):
    oid = c.get("oracle_id") or c.get("id")
    faces = _faces(c)
    front = faces[0]
    front_type = front.get("type_line") or c.get("type_line") or ""
    cat, types = _type_split(front_type)
    for f in faces[1:]:                      # back-face subtypes are searchable too
        types += [t for t in _type_split(f.get("type_line"))[1] if t not in types]
    text = "\n—\n".join(f.get("oracle_text") or "" for f in faces).strip("\n—")
    keywords = list(c.get("keywords") or [])

    card_id = f"{FOLDER}/{safe(oid)}.jpg"
    rec = blank_card(card_id, (c.get("set") or "").upper(), c.get("name") or oid)
    is_legend_creature = "Legendary" in front_type and "Creature" in front_type
    rec.update({
        "code": f"{(c.get('set') or '').upper()}-{c.get('collector_number')}",
        "cat": cat,
        "rarity": (c.get("rarity") or "").title() or None,
        "cost": _int(c.get("cmc")),
        "power": _int(front.get("power") if front.get("power") is not None else c.get("power")),
        "colors": [COLOR_NAMES[x] for x in (c.get("color_identity") or []) if x in COLOR_NAMES],
        "attrs": keywords,
        "types": types,
        "effect": text,
        "mana": c.get("mana_cost") or front.get("mana_cost"),
        "legal": (c.get("legalities") or {}).get("commander") == "legal",
        # Commander flags
        "commander": bool(is_legend_creature
                          or "can be your commander" in text
                          or "Background" in front_type),
        "partner": bool(PARTNER_KEYWORDS & set(keywords) or "Background" in front_type),
        "unlimited": bool(("Basic" in front_type and "Land" in front_type)
                          or ANY_NUMBER.search(text)),
        "set_name": c.get("set_name"),
        "_img": _image(c) or _image(front),
    })
    # double-faced: each face has its own image; print the back after the front
    if not c.get("image_uris") and len(faces) > 1 and _image(faces[1]):
        rec["_img_b"] = _image(faces[1])
        rec["_back"] = f"{FOLDER}/{safe(oid)}_b.jpg"
    return rec


def keep(c):
    """Commander-relevant cards only: legal or banned there. Tokens, art
    cards, emblems, planes and un-cards are all 'not_legal'."""
    return (c.get("legalities") or {}).get("commander") in ("legal", "banned")


# ------------------------------------------------------------- fetch
def list_sets():
    return [{"id": SERIES, "label": "Scryfall Oracle Cards (one printing per card)"}]


def fetch(ctx, force=False, sets=None):
    """Card details only -- images are downloaded on demand."""
    game = GAME
    ctx.current("Scryfall Oracle Cards")
    ctx.log("asking Scryfall for the current Oracle Cards file...")
    info = json.loads(_get(BULK, "application/json"))
    url = info.get("jsonl_download_uri") or info.get("download_uri")
    ctx.log(f"downloading {url.rsplit('/', 1)[-1]} "
            f"({(info.get('compressed_size') or info.get('size') or 0) / 1e6:.0f} MB)")
    raw = _get(url)
    if ctx.cancelled():
        ctx.log("cancelled")
        return {}

    stream = io.TextIOWrapper(gzip.GzipFile(fileobj=io.BytesIO(raw))
                              if url.endswith(".gz") else io.BytesIO(raw),
                              encoding="utf-8")
    if url.endswith(".jsonl.gz") or url.endswith(".jsonl"):
        records = (json.loads(line) for line in stream if line.strip())
    else:
        records = iter(json.load(stream))

    meta, total = {}, 0
    for c in records:
        total += 1
        if not keep(c):
            continue
        rec = normalise(c)
        meta[os.path.splitext(os.path.basename(rec["id"]))[0]] = rec
    ctx.log(f"{len(meta)} Commander cards (of {total} in the file)")

    st = ctx.state().setdefault("series", {}).setdefault(SERIES, {})
    st.update(label=list_sets()[0]["label"], fetched=ctx.now(),
              cards=len(meta), meta=len(meta), source=info.get("updated_at"))
    os.makedirs(os.path.join(game.data_dir(), FOLDER), exist_ok=True)
    ctx.log("done -- images download as you browse")
    return {"meta": meta}


# ------------------------------------------------------------- images
_GATE = threading.BoundedSemaphore(6)       # be gentle with the CDN
_LOCKS = {}
_LOCKS_LOCK = threading.Lock()


def ensure_image(card_id, meta):
    """Download one card image (front or "_b" back face) if missing."""
    dest = os.path.join(GAME.data_dir(), card_id.replace("/", os.sep))
    if os.path.exists(dest):
        return dest
    stem = os.path.splitext(os.path.basename(card_id))[0]
    back = stem.endswith("_b")
    m = meta.get(stem[:-2] if back else stem) or {}
    url = m.get("_img_b" if back else "_img")
    if not url:
        raise FileNotFoundError(f"no image known for {card_id}")
    with _LOCKS_LOCK:
        lock = _LOCKS.setdefault(card_id, threading.Lock())
    with lock:
        if os.path.exists(dest):            # another request just fetched it
            return dest
        with _GATE:
            data = _get(url, "image/jpeg,image/*;q=0.9,*/*;q=0.5")
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        tmp = dest + ".part"
        with open(tmp, "wb") as f:
            f.write(data)
        os.replace(tmp, dest)
    return dest


GAME = Game(
    code="mtg",
    name="Magic: The Gathering",
    # Commander: 1 commander (or 2 with Partner / Friends forever / Choose a
    # Background / Doctor's companion), 100 cards in all including the
    # commander(s), singleton by name except basic lands and "any number"
    # cards, every card's colour identity within the commanders'.
    identity=Zone(code="commander", label="Commander", min=1, max=2, copies=1,
                  card_flag="commander", counts_toward_total=True,
                  also_in_deck=True, pair_flag="partner"),
    deck=Zone(code="deck", label="Deck", min=100, max=100, copies=1),
    restriction="domain",
    restriction_note=("Every card's colour identity must be within your "
                      "commander's (colourless cards fit any deck)."),
    copies_by="name",
    labels={"color": "Colour identity", "cat": "Card type", "attr": "Keyword",
            "cost": "Mana value", "power": "Power", "type": "Type"},
    color_hex={"White": "#e9e2c8", "Blue": "#3a76d8", "Black": "#4a4a52",
               "Red": "#d94141", "Green": "#2f9e50"},
    lazy_images=True,
    ensure_image=ensure_image,
    fetch=fetch,
    list_sets=list_sets,
    short="MTG",
    accent="#c26a2e",
    notes="Commander: 100 cards including the commander, singleton.",
)
