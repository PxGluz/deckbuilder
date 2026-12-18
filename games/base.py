#!/usr/bin/env python3
"""
Game definitions: everything that differs between card games.

Adding a game means writing one module here that exposes a Game, with:

  * a scraper that fills data/<code>/<set>/ and returns card metadata
  * a normalised card record (the UI and PDF export never see game specifics)
  * deck-construction rules, declared rather than coded where possible

Everything outside this package -- the PDF export, the gallery, filters,
previews, the viewer -- is game-agnostic and driven by what a Game reports.
"""
import os
import re
from dataclasses import dataclass, field, asdict
from typing import Callable, Optional

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA_DIR = os.path.join(HERE, "data")
CACHE_DIR = os.path.join(HERE, "cache")
CUSTOM_SET = "custom"
LOOSE_SET = "(loose)"


@dataclass
class Zone:
    """One deck zone, e.g. the Leader slot or the main deck.

    min/max are card counts; copies is the per-card limit within the zone.
    unique_by names a card field that must not repeat (Cyberpunk Legends must
    have unique names). card_type, when set, restricts which cards may go in.
    """
    code: str
    label: str
    min: Optional[int] = None
    max: Optional[int] = None
    copies: Optional[int] = None
    unique_by: Optional[str] = None
    card_type: Optional[str] = None       # matched against the card's "cat"
    # alternatively, a card field that must be truthy (MTG "commander": any
    # legendary creature, or a card whose text says it can be your commander)
    card_flag: Optional[str] = None
    counts_toward_total: bool = True
    # identity zone only: its cards may also be played in the main deck
    # (a legendary creature can be in the 99 as well as be the commander)
    also_in_deck: bool = False
    # identity zone only: with more than one card, all of them must have this
    # field truthy (MTG partners / backgrounds)
    pair_flag: Optional[str] = None


@dataclass
class Game:
    code: str                       # folder name under data/ and the URL key
    name: str
    identity: Zone                  # Leader / Legends -- picked first
    deck: Zone
    # How the identity cards restrict the main deck:
    #   "color" -> deck cards must share a colour with the identity
    #   "ram"   -> per colour, max RAM of a deck card <= RAM the identity gives
    #   None    -> no restriction
    restriction: Optional[str] = None
    restriction_note: str = ""
    # Shown in the game picker. "short" is a 2-3 letter mark drawn on a chip in
    # "accent"; drop logos/<code>.png (or .webp/.jpg/.svg) to use a real logo
    # instead -- nothing is bundled, so the artwork choice stays yours.
    short: str = "?"
    accent: str = "#4a4a52"
    # Only One Piece's source images carry a SAMPLE watermark, so the
    # "remove SAMPLE" export option is hidden for games that don't need it.
    watermarked: bool = False
    # Cleaning is only safe once the overlay's alpha has been measured
    # from THIS source and validated. Off until then: over-subtracting
    # crushes the watermark region to black and is not recoverable
    # without re-downloading.
    clean_on_import: bool = False
    # Colours that never count against the restriction (Riftbound Colorless).
    neutral_colors: list = field(default_factory=list)
    # What the per-card copy limit counts by: "id" (each image file) or
    # "name" (alt arts / showcase printings share the limit).
    copies_by: str = "id"
    # Optional extra zones, all declared so the UI stays generic:
    #   champion  -- one deck card that must match the identity's "champion"
    #                field (Riftbound's Chosen Champion); counts in the deck
    #   side      -- zones filled by card type (Riftbound battlefields)
    #   runes     -- a resource deck split across the identity's colours,
    #                built with a ratio control rather than card by card
    champion: Optional[Zone] = None
    side: list = field(default_factory=list)
    runes: Optional[Zone] = None
    # cap on cards flagged "signature", which must also match the champion
    signature_max: Optional[int] = None
    # UI names for the shared filter slots, e.g. {"cost": "Energy"}; keys are
    # color, cat, attr, rarity, cost, counter, ram, type, power
    labels: dict = field(default_factory=dict)
    color_hex: dict = field(default_factory=dict)
    # Libraries too big to download whole (MTG: ~30k cards). The card list
    # comes from metadata alone, and ensure_image(card_id) downloads a card's
    # image the first time anything (thumbnail, preview, PDF) needs it.
    lazy_images: bool = False
    ensure_image: Optional[Callable] = None
    # Filled in by each game module:
    fetch: Optional[Callable] = None          # (progress, force) -> dict
    list_sets: Optional[Callable] = None
    notes: str = ""

    def data_dir(self):
        return os.path.join(DATA_DIR, self.code)

    def meta_path(self):
        return os.path.join(CACHE_DIR, f"cardmeta_{self.code}.json")

    def state_path(self):
        return os.path.join(CACHE_DIR, f"library_{self.code}.json")

    def logo_path(self):
        base = os.path.join(HERE, "logos")
        for ext in (".png", ".webp", ".jpg", ".jpeg", ".svg"):
            p = os.path.join(base, self.code + ext)
            if os.path.exists(p):
                return p
        return None

    def spec(self):
        """Rules the browser needs. Kept declarative so the UI stays generic."""
        return {
            "code": self.code,
            "name": self.name,
            "identity": asdict(self.identity),
            "deck": asdict(self.deck),
            "restriction": self.restriction,
            "watermarked": self.watermarked,
            "restrictionNote": self.restriction_note,
            "neutralColors": list(self.neutral_colors),
            "copiesBy": self.copies_by,
            "champion": asdict(self.champion) if self.champion else None,
            "side": [asdict(z) for z in self.side],
            "runes": asdict(self.runes) if self.runes else None,
            "signatureMax": self.signature_max,
            "labels": dict(self.labels),
            "colorHex": dict(self.color_hex),
            "customSet": CUSTOM_SET,
            "notes": self.notes,
        }


def safe(s):
    return re.sub(r"[^A-Za-z0-9._\-]+", "_", str(s))


def blank_card(card_id, cset, name):
    """The normalised record every game must produce."""
    return {
        "id": card_id,          # path relative to data/<game>/
        "set": cset,
        "name": name,
        "code": None,           # printed collector number
        "cat": None,            # card type: LEADER / Legend / Unit / ...
        "rarity": None,
        "cost": None,
        "life": None,           # One Piece leaders
        "power": None,
        "counter": None,        # One Piece
        "ram": None,            # Cyberpunk
        "colors": [],
        "attrs": [],
        "types": [],            # tribes / classifications
        "block": None,
        "effect": "",
        "legal": True,
    }
