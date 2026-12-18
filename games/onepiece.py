#!/usr/bin/env python3
"""
One Piece TCG (en.onepiece-cardgame.com).

The HTML parsing lives in library.py -- that site embeds each card's detail
panel in the set page, so listing a set yields images and full metadata in one
request. This module owns the orchestration and the deck rules.
"""
import os
import time
from concurrent.futures import ThreadPoolExecutor

import json

import library

from .base import CACHE_DIR, Game, Zone, safe, blank_card

# ---------------------------------------------------------------- SAMPLE
# The official art carries a "SAMPLE" overlay. It is an alpha composite, so it
# is removed once, when a card is imported, rather than on every PDF export --
# that way the gallery, previews and viewer all show clean cards too.
#
# Only some sets can be cleaned. The across-card variance inside the lettering
# says how opaque the overlay is there: about 0.30 of the ring's variance means
# a translucent overlay that this map describes, and the art comes back; about
# 0.85-1.00 means the lettering is opaque, and nothing is recoverable from
# under it.
#
#   translucent, recovers        OP06-OP17, EB02-EB04, PRB01-02, ST11 onwards
#   opaque                       OP01-OP03, OP05, P, ST01-ST10
#   different lettering          EB01 (its own map), OP04 and ST13 (left alone)
#
# EB01 draws SAMPLE smaller, inset about 40px a side, so the common map
# subtracts around its strokes rather than on them -- which is why it first
# measured as translucent yet cleaned 25% darker than its own surroundings. It
# has its own map now. OP04 and ST13 look similar on the numbers but no map
# produced an acceptable result for them, so they keep their watermark.
#
# Sets are cleanable unless listed here. Every set since OP06 / ST11 uses the
# same translucent lettering, so a set released after this list was written
# (OP18, EB05, ST37...) gets the common map, the one OP17 uses.
# clean_card_glyph's own safety check still refuses any card whose result
# would come out damaged, so a set that changed its lettering keeps its
# watermark rather than being ruined. If one does, list it here.
NOT_CLEANABLE_SETS = frozenset([
    "OP01", "OP02", "OP03", "OP04", "OP05", "P",
    "ST01", "ST02", "ST03", "ST04", "ST05", "ST06", "ST07", "ST08", "ST09",
    "ST10", "ST13",
])

# sets whose lettering needs its own map rather than the common one
SET_VARIANTS = {"EB01": "EB01"}

_CLEANED = None


def _alpha(cset=None):
    import remove_sample_watermark as rsw
    return rsw.load_glyph_alpha(SET_VARIANTS.get(safe(str(cset or "")).upper()))


def can_clean(cset):
    """Whether this set's SAMPLE overlay is the removable kind."""
    s = safe(str(cset or "")).upper()
    return bool(s) and s != "CUSTOM" and s not in NOT_CLEANABLE_SETS


def _cleaned_path(game):
    return os.path.join(CACHE_DIR, f"cleaned_{game.code}.json")


def cleaned_set(game):
    """Which files have already been un-blended.

    Tracked explicitly because un-blending is NOT idempotent: running it twice
    over-corrects and visibly washes the card out.
    """
    global _CLEANED
    if _CLEANED is None:
        try:
            with open(_cleaned_path(game), encoding="utf-8") as f:
                _CLEANED = set(json.load(f))
        except Exception:
            _CLEANED = set()
    return _CLEANED


def save_cleaned(game):
    with open(_cleaned_path(game), "w", encoding="utf-8") as f:
        json.dump(sorted(cleaned_set(game)), f)


def clean_bytes(data, cset=None):
    """Return the image with the watermark removed, or unchanged if it can't be.

    Unchanged when the set's overlay is the opaque kind, when the image is not
    card-shaped, or when the removal fails its own safety check.
    """
    import cv2
    import numpy as np
    import remove_sample_watermark as rsw
    if cset is not None and not can_clean(cset):
        return data
    img = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)
    if img is None:
        return data
    out = rsw.clean_card_glyph(img, _alpha(cset))
    if out is None:
        return data                      # wrong shape, or would damage the card
    ok, buf = cv2.imencode(".png", out)
    return buf.tobytes() if ok else data


def clean_library(ctx, force=False):
    """One-off pass over art imported before cleaning-on-import existed."""
    game = GAME
    root = game.data_dir()
    done = set() if force else cleaned_set(game)
    todo = []
    for cur, _dirs, files in os.walk(root):
        for fn in files:
            if not fn.lower().endswith(".png"):
                continue
            rel = os.path.relpath(os.path.join(cur, fn), root).replace(os.sep, "/")
            top = rel.split("/")[0]
            if top == "custom":
                continue                 # cards you made are already clean
            if not can_clean(top):
                continue                 # opaque overlay: nothing to recover
            if rel not in done:
                todo.append((rel, os.path.join(cur, fn)))

    ctx.log(f"{len(todo)} image(s) carry a removable SAMPLE overlay")
    ctx.total(len(todo))
    ok = fail = held = 0
    for rel, full in todo:
        if ctx.cancelled():
            ctx.log("cancelled")
            break
        try:
            with open(full, "rb") as f:
                data = f.read()
            out = clean_bytes(data, rel.split("/")[0])
            if out is data:
                held += 1                # safety check said no: keep the original
                ctx.tick()
                continue
            tmp = full + ".part"
            with open(tmp, "wb") as f:
                f.write(out)
            os.replace(tmp, full)
            cleaned_set(game).add(rel)
            ok += 1
            if ok % 200 == 0:
                save_cleaned(game)
        except Exception as e:            # noqa: BLE001
            fail += 1
            ctx.log(f"  ! {rel}: {e}")
        ctx.tick()
    save_cleaned(game)
    ctx.log(f"done -- {ok} cleaned, {held} left as-is, {fail} failed")
    return {"cleaned": ok, "held": held, "failed": fail}


WORKERS = 3
DELAY = 0.25


def list_sets():
    try:
        return [{"id": s["id"], "label": s["label"]} for s in library.list_series()]
    except Exception:
        return []


def normalise(card_id, cset, stem, m):
    rec = blank_card(card_id, cset, m.get("name") or stem)
    rec.update({
        "code": m.get("code"),
        "cat": m.get("category"),
        "rarity": m.get("rarity"),
        "cost": m.get("cost"),
        "life": m.get("life"),
        "power": m.get("power"),
        "counter": m.get("counter"),
        "colors": list(m.get("colors") or []),
        # dual attributes arrive as "Slash/Special"
        "attrs": [a.strip() for a in (m.get("attribute") or "").split("/") if a.strip()],
        "types": list(m.get("types") or []),
        "block": m.get("block"),
        "effect": m.get("effect") or "",
        "legal": True,
    })
    return rec


def fetch(ctx, force=False, sets=None, images=True):
    """sets = series ids; default is every series not yet fetched."""
    game = GAME
    root = game.data_dir()
    os.makedirs(root, exist_ok=True)

    series = library.list_series()
    by_id = {s["id"]: s for s in series}
    if sets:
        targets = [by_id[i] for i in sets if i in by_id]
    elif not images or force:
        # force with no selection means every set, not "every set I haven't
        # fetched" -- otherwise a full re-download silently matches nothing
        targets = list(series)
    else:
        done = set(ctx.state().get("series", {}))
        targets = [s for s in series if s["id"] not in done]

    ctx.log(f"{len(targets)} set(s) to process" + (" (forced)" if force else ""))
    meta, grand = {}, {"new": 0, "skipped": 0, "failed": 0}

    for s in targets:
        if ctx.cancelled():
            ctx.log("cancelled")
            break
        ctx.current(s["label"])
        try:
            cards, cmeta = library.parse_series(s["id"])
        except Exception as e:                       # noqa: BLE001
            ctx.log(f"FAILED to list {s['label']}: {e}")
            continue
        time.sleep(DELAY)

        for stem, m in cmeta.items():
            cset = safe(library.set_of(stem))
            meta[stem] = normalise(f"{cset}/{safe(stem)}.png", cset, stem, m)

        st = ctx.state().setdefault("series", {}).setdefault(s["id"], {})
        st.update({"label": s["label"], "meta": len(cmeta)})

        if not images:
            ctx.log(f"{s['label']}: {len(cmeta)} cards' details")
            ctx.tick()
            continue

        ctx.total(ctx.total_so_far() + len(cards))
        counts = {"new": 0, "skipped": 0, "failed": 0}

        def one(c):
            if ctx.cancelled():
                return
            folder = os.path.join(root, safe(library.set_of(c["id"])))
            os.makedirs(folder, exist_ok=True)
            dest = os.path.join(folder, safe(c["id"]) + ".png")
            try:
                if os.path.exists(dest) and os.path.getsize(dest) > 0 and not force:
                    counts["skipped"] += 1
                else:
                    data = library._get(c["url"], binary=True)
                    if not data:
                        raise ValueError("empty response")
                    if GAME.clean_on_import:
                        cset = safe(library.set_of(c["id"]))
                        out = clean_bytes(data, cset)
                        if out is not data:   # record only what was really cleaned
                            data = out
                            cleaned_set(GAME).add(
                                os.path.relpath(dest, root).replace(os.sep, "/"))
                    tmp = dest + ".part"
                    with open(tmp, "wb") as f:
                        f.write(data)
                    os.replace(tmp, dest)
                    counts["new"] += 1
                    time.sleep(DELAY)
            except Exception as e:                   # noqa: BLE001
                counts["failed"] += 1
                ctx.log(f"  ! {c['id']}: {e}")
            finally:
                ctx.tick()

        with ThreadPoolExecutor(max_workers=WORKERS) as ex:
            list(ex.map(one, cards))

        st.update({"fetched": ctx.now(), "cards": len(cards),
                   "new": counts["new"], "failed": counts["failed"]})
        for k in grand:
            grand[k] += counts[k]
        ctx.log(f"{s['label']}: {counts['new']} new, {counts['skipped']} already had, "
                f"{counts['failed']} failed")

    save_cleaned(GAME)
    ctx.log(f"done -- {grand['new']} downloaded, {grand['skipped']} skipped, "
            f"{grand['failed']} failed")
    out = dict(grand)
    out["meta"] = meta
    return out


GAME = Game(
    code="onepiece",
    name="One Piece TCG",
    identity=Zone(code="leader", label="Leader", min=1, max=1, copies=1,
                  card_type="LEADER", counts_toward_total=False),
    # 50 cards, at most 4 of any one card number
    deck=Zone(code="deck", label="Deck", min=50, max=50, copies=4),
    restriction="color",
    restriction_note="Deck cards must share a colour with your Leader.",
    fetch=fetch,
    list_sets=list_sets,
    short="OP",
    watermarked=True,
    clean_on_import=True,
    accent="#d94141",
    notes="Standard construction: 1 Leader and exactly 50 other cards.",
)
