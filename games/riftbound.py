#!/usr/bin/env python3
"""
Riftbound TCG (playriftbound.com).

The card gallery at playriftbound.com/en-us/card-gallery/ is a Next.js page
fed by Riot's public publishing-content API, which pages through every card
as JSON -- no key, no HTML parsing:

    https://content.publishing.riotgames.com/publishing-content/v2.0/public/
        channel/riftbound_website/list/riftbound_gallery_cards
        ?locale=en_US&from=N&limit=200

Images come from Riot's Sanity CDN as 744x1039 PNG (~800 KB). The CDN can
transcode, so we ask for JPEG at q=92 (~200 KB) -- a quarter of the disk for
no visible difference in print. Battlefields are printed landscape; they are
rotated to portrait on download so the PDF grid, gallery and previews all
treat them like any other card.

How the API fields land in the common record (labels are per-game, see
GAME.labels, so the UI calls them by their Riftbound names):

    colors  <- domain          (Fury, Calm, Mind, Body, Chaos, Order, Colorless)
    cat     <- type+supertype  (Unit, Champion Unit, Signature Spell, Legend...)
    cost    <- energy
    ram     <- power           (the rune-power cost; slot reused, label "Power")
    power   <- might
    attrs   <- [Keywords] pulled from the rules text
    types   <- tags            (champion names, regions)
    champion<- which champion a Legend / champion unit / signature card is for
"""
import html as _html
import io
import json
import os
import re
import time
import urllib.request

from .base import Game, Zone, safe, blank_card

HOST = "https://content.publishing.riotgames.com"
LIST = ("/publishing-content/v2.0/public/channel/riftbound_website/list/"
        "riftbound_gallery_cards?locale=en_US&from=0&limit=200")
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
      "proxy-deckbuilder/1.0 (personal proxy printing)")
DELAY = 0.2
RETRIES = 3
JPEG_Q = 92

_CACHE = {"at": 0.0, "items": None}
CACHE_TTL = 15 * 60          # list_sets() is called every time the dialog opens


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


def fetch_all_cards(fresh=False):
    """Every card the gallery lists, following the API's own next links."""
    if (not fresh and _CACHE["items"] is not None
            and time.time() - _CACHE["at"] < CACHE_TTL):
        return _CACHE["items"]
    out, url = [], HOST + LIST
    while url:
        d = _get(url)
        data = d.get("data")
        out.extend(data if isinstance(data, list) else (data or {}).get("items") or [])
        nxt = (d.get("linkdata") or {}).get("next")
        url = HOST + nxt if nxt else None
        if url:
            time.sleep(DELAY)
    _CACHE.update(at=time.time(), items=out)
    return out


def list_sets():
    try:
        items = fetch_all_cards()
    except Exception:
        return []
    sets = {}
    for it in items:
        v = ((it.get("set") or {}).get("value") or {})
        if v.get("id"):
            sets[v["id"]] = v.get("label") or v["id"]
    # newest-first is what the site does; keep it stable by label otherwise
    return [{"id": k, "label": f"{lbl} ({k})"} for k, lbl in
            sorted(sets.items(), key=lambda kv: kv[1].lower())]


# ------------------------------------------------------------- normalise
_TAG_RE = re.compile(r"<[^>]+>")
_KW_RE = re.compile(r"\[([A-Z][A-Za-z'\-]+(?: [A-Z][A-Za-z'\-]+)*)(?: \d+)?\]")
_TYPE_FROM_ALT = re.compile(r"^Riftbound (\w+):")


_ICON_RE = re.compile(r":rb_([a-z0-9_]+):")
_NOT_KEYWORDS = {"Add", "No Text"}
CARD_TYPES = {"Unit", "Spell", "Gear", "Legend", "Battlefield", "Rune"}


def _icon(m):
    """':rb_might:' -> '{Might}', ':rb_rune_fury:' -> '{Fury rune}'.

    Braces, not brackets: [Brackets] are keywords and feed the filter.
    """
    parts = m.group(1).split("_")
    if parts[0] == "rune" and len(parts) > 1:
        return "{" + " ".join(parts[1:]).title() + " rune}"
    return "{" + " ".join(parts).title() + "}"


def _text(rich):
    body = ((rich or {}).get("richText") or {}).get("body") or ""
    body = re.sub(r"<br\s*/?>|</p>\s*<p>", "\n", body)
    return _ICON_RE.sub(_icon, _html.unescape(_TAG_RE.sub("", body))).strip()


def keywords(effect):
    out = set()
    for k in _KW_RE.findall(effect):
        k = k.title() if k.isupper() else k
        if k not in _NOT_KEYWORDS:
            out.add(k)
    return sorted(out)


def _labels(field, key):
    return [x.get("label") for x in ((field or {}).get(key) or []) if x.get("label")]


def _num(field):
    v = ((field or {}).get("value") or {}).get("id")
    try:
        return int(v)
    except (TypeError, ValueError):
        return None


def _types(c):
    ct = c.get("cardType") or {}
    types = _labels(ct, "type")
    supers = _labels(ct, "superType")
    if not types:
        # a few fresh cards ship without type data; the alt text still says
        m = _TYPE_FROM_ALT.match(((c.get("cardImage") or {})
                                  .get("accessibilityText") or ""))
        if m and m.group(1) in CARD_TYPES:
            types = [m.group(1)]
    return types, supers


def category(types, supers):
    """One printable label: 'Champion Unit', 'Signature Spell', 'Legend'..."""
    if "Legend" in types:
        return "Legend"
    if "Rune" in types:
        return "Rune"
    lead = [s for s in supers if s in ("Token", "Champion", "Signature")]
    return " ".join(lead + types) or "Unknown"


def normalise(c, champions):
    setc = safe(((c.get("set") or {}).get("value") or {}).get("id") or "misc")
    cid = safe(c.get("id") or c.get("publicCode"))
    types, supers = _types(c)
    cat = category(types, supers)
    tags = list((c.get("tags") or {}).get("tags") or [])
    base = c.get("name") or cid
    sub = c.get("subtitle")

    # which champion this card belongs to (Legend / champion unit / signature)
    champ = None
    if "Champion" in supers and "Unit" in types:
        champ = base
    elif "Legend" in types or "Signature" in supers:
        champ = next((t for t in tags if t in champions), None)

    name = base
    if "Champion" in supers and "Unit" in types and sub:
        name = f"{base}, {sub}"                 # "Ahri, Inquisitive" -- the full
                                                # card name, which copies count by
    elif "Legend" in types and champ:
        name = f"{champ} – {base}"         # "Annie - Dark Child"

    effect = "\n".join(t for t in (_text(c.get("text")), _text(c.get("effect"))) if t)
    rec = blank_card(f"{setc}/{cid}.jpg", setc, name)
    rec.update({
        "base_name": base,
        "code": c.get("publicCode"),
        "cat": cat,
        "rarity": ((c.get("rarity") or {}).get("value") or {}).get("label"),
        "cost": _num(c.get("energy")),
        "ram": _num(c.get("power")),
        "power": _num(c.get("might")),
        "colors": _labels(c.get("domain"), "values"),
        "attrs": keywords(effect),
        "types": tags,
        "effect": effect,
        "champion": champ,
        "signature": "Signature" in supers,
        # tokens are made during play, never deck-built
        "legal": "Token" not in supers,
        "landscape": c.get("orientation") == "landscape",
    })
    return rec, ((c.get("cardImage") or {}).get("url"))


def champion_names(items):
    return {c.get("name") for c in items
            if "Champion" in _labels((c.get("cardType") or {}), "superType")
            and "Unit" in _labels((c.get("cardType") or {}), "type")}


def _image_bytes(url, landscape):
    sep = "&" if "?" in url else "?"
    raw = _get(f"{url}{sep}fm=jpg&q={JPEG_Q}", binary=True)
    if not landscape:
        return raw
    from PIL import Image
    im = Image.open(io.BytesIO(raw)).convert("RGB")
    if im.width > im.height:
        im = im.transpose(Image.Transpose.ROTATE_270)   # 90 deg clockwise
    buf = io.BytesIO()
    im.save(buf, "JPEG", quality=95)
    return buf.getvalue()


def fetch(ctx, force=False, sets=None, images=True):
    game = GAME
    root = game.data_dir()
    os.makedirs(root, exist_ok=True)

    ctx.log("querying the card API...")
    items = fetch_all_cards(fresh=True)
    ctx.log(f"{len(items)} cards listed")
    champs = champion_names(items)

    meta, by_set = {}, {}
    for c in items:
        rec, url = normalise(c, champs)
        meta[os.path.splitext(os.path.basename(rec["id"]))[0]] = rec
        by_set.setdefault(rec["set"], []).append((rec, url))

    series = ctx.state().setdefault("series", {})
    labels = {s["id"]: s["label"] for s in list_sets()}
    if sets:
        targets = [s for s in sets if s in by_set]
    elif force or not images:
        targets = list(by_set)
    else:
        targets = [s for s in by_set if not (series.get(s) or {}).get("fetched")]
    ctx.log(f"{len(targets)} set(s) to process" + (" (forced)" if force else ""))

    if not images:
        for s in targets:
            series.setdefault(s, {}).update(label=labels.get(s, s), meta=len(by_set[s]))
        ctx.log(f"card details updated for {len(meta)} cards")
        return {"meta": meta}

    todo = [(s, rec, url) for s in targets for rec, url in by_set[s]]
    ctx.total(len(todo))
    new = skip = fail = 0
    for s, rec, url in todo:
        if ctx.cancelled():
            ctx.log("cancelled")
            break
        ctx.current(labels.get(s, s))
        dest = os.path.join(root, rec["id"].replace("/", os.sep))
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        try:
            if os.path.exists(dest) and os.path.getsize(dest) > 0 and not force:
                skip += 1
            elif not url:
                fail += 1
                ctx.log(f"  ! {rec['id']}: no image url")
            else:
                data = _image_bytes(url, rec.get("landscape"))
                tmp = dest + ".part"
                with open(tmp, "wb") as f:
                    f.write(data)
                os.replace(tmp, dest)
                new += 1
                time.sleep(DELAY)
        except Exception as e:                    # noqa: BLE001
            fail += 1
            ctx.log(f"  ! {rec['id']}: {e}")
        ctx.tick()

    if not ctx.cancelled():
        for s in targets:
            series.setdefault(s, {}).update(
                label=labels.get(s, s), fetched=ctx.now(),
                cards=len(by_set[s]), meta=len(by_set[s]))
    ctx.log(f"done -- {new} downloaded, {skip} already had, {fail} failed")
    return {"meta": meta, "new": new, "skipped": skip, "failed": fail}


GAME = Game(
    code="riftbound",
    name="Riftbound",
    # 1 Champion Legend, a Main Deck of exactly 40 cards including the Chosen
    # Champion, max 3 copies of a card by name, 12 runes, 3 battlefields with
    # different names. Every card must fit the Legend's domain identity.
    # No Signature-card cap: left out by choice (set signature_max=3 to add it).
    identity=Zone(code="legend", label="Legend", min=1, max=1, copies=1,
                  card_type="Legend", counts_toward_total=False),
    deck=Zone(code="deck", label="Main Deck", min=40, max=40, copies=3),
    restriction="domain",
    restriction_note=("Every card's domains must be within your Legend's two "
                      "domains (Colorless fits any deck)."),
    neutral_colors=["Colorless"],
    copies_by="name",
    champion=Zone(code="champion", label="Chosen Champion", min=1, max=1,
                  card_type="Champion Unit", counts_toward_total=True),
    side=[Zone(code="battlefields", label="Battlefields", min=3, max=3,
               copies=1, unique_by="name", card_type="Battlefield",
               counts_toward_total=False)],
    runes=Zone(code="runes", label="Runes", min=12, max=12,
               card_type="Rune", counts_toward_total=False),
    labels={"color": "Domain", "cat": "Card type", "attr": "Keyword",
            "cost": "Energy", "ram": "Power", "power": "Might", "type": "Tag"},
    color_hex={"Fury": "#d94141", "Calm": "#2f9e50", "Mind": "#3a76d8",
               "Body": "#e08a2c", "Chaos": "#9b55c9", "Order": "#d9b53a",
               "Colorless": "#9aa0aa"},
    fetch=fetch,
    list_sets=list_sets,
    short="RB",
    accent="#c9a45c",
    notes="Main Deck of exactly 40 cards, including the Chosen Champion.",
)
