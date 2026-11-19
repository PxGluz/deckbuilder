# Proxy Deck Builder + Custom Card Maker

```bash
python deckbuilder.py
```

Opens two pages, linked by the nav in the header:

| Page | What it does |
|---|---|
| `/` **Deck Builder** | Pick cards, set quantities, export a print-ready PDF |
| `/viewer` **Viewer** | Browse and filter the whole library, no deck rules |
| `/maker` **Card Maker** | Build custom cards from the template PSDs (One Piece only) |

Every page takes `?game=<code>`. The **game picker sits top-left**, where the
page title used to be: a chip plus the game's name, with a dropdown for the
rest.

The chip is generated from the game's short mark and accent colour set in
`games/<code>.py`. To use a real logo instead, drop a file named after the
game code into `logos/` (`logos/cyberpunk.png`, `.webp`/`.jpg`/`.svg` also
work) and it is picked up automatically. None are bundled.

## Games

| Code | Game | Source | Cards |
|---|---|---|---|
| `onepiece` | One Piece TCG | en.onepiece-cardgame.com (HTML) | ~4800 |
| `cyberpunk` | Cyberpunk TCG | api.netdeck.gg (JSON API) | 151 |
| `riftbound` | Riftbound | content.publishing.riotgames.com (the gallery's JSON API) | ~1400 |

Each game lives in one file under `games/`, declaring its scraper, how its
card records map onto the common schema, and its deck rules. Everything else
— PDF export, gallery, filters, previews, the viewer — is game-agnostic and
driven by what the game reports, so **adding a game is one module plus one
line in `games/__init__.py`**.

```
games/base.py        Zone + Game dataclasses, the common card record
games/onepiece.py    scraper orchestration + One Piece rules
games/cyberpunk.py   netdeck API scraper + Cyberpunk rules
games/riftbound.py   Riot content API scraper + Riftbound rules
games/__init__.py    registry, shared fetch runner, per-game metadata
```

A game can also declare extra zones, all generic in the builder: a
`champion` zone (one deck card that must match the identity's champion),
`side` zones filled by card type (battlefields), a `runes` zone built as a
ratio across the identity's colours, a `signature_max`, `copies_by="name"`
so alt arts share the copy limit, and `labels` that rename the shared filter
slots (Riftbound's cost is *Energy*, colour is *Domain*, ...).

Card libraries are stored per game:

```
data/onepiece/OP17/OP17-001.png
data/cyberpunk/welcometonightcityretail/cb-v-streetkid.png
data/<game>/custom/...
```

### Deck rules

Declared per game and enforced live in the builder:

| | One Piece | Cyberpunk (Standard) | Riftbound |
|---|---|---|---|
| Identity zone | 1 Leader | **3 Legends**, 1 copy each, all different cards | 1 **Champion Legend** |
| Deck | exactly 50, max 4 copies | **40–50**, max 3 copies | **exactly 40** incl. the Chosen Champion, max 3 per card name |
| Restriction | deck shares a colour with the Leader | **RAM**: per colour, a deck card's RAM must not exceed the RAM your Legends provide in that colour | **Domain identity**: every domain on a card must be one of the Legend's two (Colorless fits anywhere) |
| Extra zones | — | — | **Chosen Champion** (a champion unit of the Legend's champion), **3 Battlefields** (different names), **12 Runes** split by a ratio slider |
| Illegal cards | — | rejected (the API marks them) | tokens are rejected |

Riftbound in the builder: pick a Legend, then the first matching champion unit
you click becomes the Chosen Champion (further copies go to the main deck).
Battlefield and rune cards go to their own zones. The rune panel starts at an
even split. A slider sets the ratio, and each domain has a dropdown for which
rune printing gets printed. Battlefields are rotated to portrait on download
so they print in the same 3×3 grid. Signature cards are not limited or
tied to the Legend's champion (set `signature_max` in `games/riftbound.py` to
turn that rule on).

The identity zone is picked first: the gallery shows only those cards until it
is full, then switches to deck-legal cards. **Change** reopens it.

## Viewer

The deck builder deliberately constrains what you can see — leaders only until
one is picked, then colour-locked to it. The viewer is the same library with
none of that: every card visible, every filter available, and clicking a card
opens its details instead of adding it to anything.

- the deck builder's full filter set, plus a **sort** (card number, name, cost,
  power, each ascending or descending) and a card **size** control
- clicking a card shows it large with its stats, types and effect text
- **&larr;** and **&rarr;** step through the current results

Read-only: it reuses `/api/cards` and `/thumb`, and holds no state of its own.

## Layout fidelity

Card size, grid and gutters match the reference `proxy-cards.pdf` exactly —
measured from its content stream, not eyeballed. Margins are centred instead
(see below):

| | |
|---|---|
| page | 612 × 792 pt (US Letter) |
| card | 180 × 249.4489 pt = **63.5 × 88 mm**, standard TCG |
| grid | 3 × 3, row-major, 9 per page |
| gutters | 1.4173 pt (0.5 mm) |
| margins | **centred** — 34.5827 pt left/right, 20.4094 pt top/bottom |

Images are stretched to the card rect (`keep_proportion=False`), matching what
the reference does, so source art of any aspect lands identically. Repeated
cards are embedded once and referenced N times, as the reference reuses
`/I0 /I1 /I2`.

**One deliberate difference from the reference:** it anchors the grid top-left,
leaving 14.17 pt on the left but 54.99 pt on the right. Printing at *actual
size* then clips the left column on printers whose unprintable margin is wider
than 14 pt. We centre the identical grid instead — same 63.5 × 88 mm cards,
same 0.5 mm gutters, origin shifted 7.2 mm right and 2.2 mm down. Margins are
computed from the page and grid size, so changing the card size or gutters
keeps it centred automatically.

## Card Maker

Drives the three template PSDs directly. Everything they expose is reachable:
frame colour, foil/normal/SP variants, rarity borders, attribute icons
(original / digital / dual), cost, rarity, counter, trigger bars, WINNER
labels, multicolour leaders — plus all editable text.

### How it works

The watermark-style templates are toggle-based: ~300 layers in mutually
exclusive groups. Rendering a card means setting layer visibility, hiding the
artwork placeholder (which leaves a transparent window), hiding the text layers
we intend to replace, and compositing.

That composite costs **~14 s**, so it is done once per *frame configuration*
and cached in `cache/plates/`. Artwork and text are composited at runtime on
top of the cached plate, which is why:

- changing a **frame option** → ~14 s the first time, instant thereafter
- changing **text or artwork** → ~0.1 s, always

### Fonts

Text renders in **Roboto** (free, Apache 2.0). Without it the renderer falls
back to Arial and tells you which fonts it substituted — see `fonts/README.txt`.
The one commercial font in the PSDs (EurostileCondensedBQ-Bold) is only used
for the fixed CHARACTER/LEADER/EVENT/STAGE logos, which are never redrawn, so
it is never required.

## Card libraries

**Refresh libraries** in the Deck Builder header fetches official card images
from `en.onepiece-cardgame.com/cardlist/` into per-set folders.

- **Fetch missing sets** — downloads only sets not fetched before. Sets you
  already have are skipped instantly; individual images are skipped if the file
  already exists, so an interrupted run resumes cheaply.
- **Force re-fetch selected** — tick sets and re-download them, for when a set
  gets errata'd or new alt-arts are added.

Progress is live, and the run can be cancelled mid-way. What has been fetched
is recorded in `cache/library.json`.

Cards are filed by the prefix of their **card ID**, not the product page they
appeared on — so an SP reprint of an OP12 card shipping in the OP17 product
still lands in `data/OP12/`, where you'd look for it.

The scraper uses one small connection pool with a delay between requests and
retries with backoff. The site publishes no `robots.txt`. Card images are
Bandai's copyright; this only automates fetching them for personal proxy
printing.

## Deck rules

The builder enforces the basic construction rules:

- **Leader first.** On load the gallery shows **leaders only** — nothing else
  can be added until one is chosen.
- **One leader.** Once picked, leaders disappear from the gallery entirely.
  Use **Change** on the leader panel to go back to the leader list and swap.
- **Colour lock.** With a leader set, the gallery shows only cards sharing one
  of its colours. Dual-colour leaders accept either colour, and the leader
  panel shows the locked colours as swatches.
- **50 cards**, excluding the leader. The counter reads `n / 50` and turns red
  if it is ever exceeded.
- **Clear deck** empties the leader and every card, after a confirmation.

Swapping to a leader of a different colour drops cards that no longer match and
tells you how many were removed. The leader is exported and printed first, and
is saved with the deck (older deck files without one still load — the leader is
inferred from the entries).

## Card data

The detail panel the site shows when you click a card is already embedded in
the series page, so the scraper collects it while parsing — **no extra
requests**. Stored in `cache/cardmeta.json`, keyed by card id:

`name · code · rarity · category · cost (or life, for leaders) · power ·
counter · colours · block icon · attribute · types · effect text · card sets`

**Update card data only** in the library dialog re-parses the series pages
without downloading a single image — roughly two minutes for the whole
catalogue. Use it to backfill details for sets you already have, or after an
errata. It works on the ticked sets, or all of them if none are ticked.

## Filtering and previews

**Filters** in the header opens a bar with dropdowns for colour, category,
attribute, rarity, cost, counter and type, plus a power min/max. The button
shows how many filters are active and a readout says how many cards match.
Dual attributes are split, so filtering on `Slash` also matches
`Slash/Special` cards.

The search box now covers card name, card code, types and effect text — so
searching a keyword finds every card whose rules text mentions it.

The Deck Builder header has a **set** dropdown and a **custom** checkbox.
Custom cards from the Card Maker go to `data/custom/` and are toggled
independently; images sitting loose in `data/` are grouped as `(loose)`.

Hovering a card in the gallery **or a row in the deck list** pops a large
preview that follows the cursor and flips to the other side near the screen
edge — so the deck list, which is otherwise just filenames, stays readable.
Previews are served from the same cached thumbnail endpoint at a larger width
(`/thumb/<id>?w=330`), so they cost one small request per card and are then
cached in memory.

Search is debounced: a full gallery render across a few thousand cards takes
roughly 150 ms, which would otherwise stutter on every keystroke.

## Folders

```
data/OP17/    scraped sets, one folder per card-ID prefix
data/custom/  cards made by the Card Maker
data/         loose images are allowed; they show up as "(loose)"
decks/        saved deck lists (JSON)
export/       generated PDFs
templates/    optional: put the .psd files here (otherwise found in ~/Downloads)
fonts/        drop Roboto .ttf here for exact text
cache/        baked frame plates, schemas, uploaded artwork, library.json
```

`cache/` is disposable — delete it to force a rebuild (plates re-bake on
demand). Deleting `cache/library.json` makes every set look un-fetched, but
already-downloaded images are still skipped, so it re-syncs cheaply.

## Command line

```bash
python deckbuilder.py --export decks/mydeck.json out.pdf --clean --cut-marks
python cardmaker.py templates              # show which PSDs were found
python cardmaker.py render spec.json out.png
python remove_sample_watermark.py in.pdf out.pdf

python library.py series                   # list sets + what's already fetched
python library.py fetch                    # all sets not yet fetched
python library.py fetch 569117 --force     # re-fetch one set
python library.py status                   # images per set folder
```

`--cut-marks` adds vector cutting guides (off by default, since the
reference's marks are baked into its own card images).

### The SAMPLE watermark

One Piece's official art carries a SAMPLE overlay; Cyberpunk's does not, so
anything watermark-related only appears for games whose `watermarked` flag is
set.

It is removed **when a card is imported**, not on every export — so the
gallery, hover previews and viewer all show clean art too, and exporting is
just a file copy. New downloads are cleaned automatically; art imported before
this existed is fixed once with:

```bash
python deckbuilder.py --clean-library onepiece
```

or **Remove SAMPLE from library** in the library dialog. Cleaned files are
recorded in `cache/cleaned_<game>.json`, because un-blending is **not**
idempotent — running it twice over-corrects and visibly washes the card out.

## Requirements

```bash
pip install pymupdf opencv-python numpy pillow psd-tools aggdraw
```

`psd-tools` and `aggdraw` are only needed for the Card Maker — without them the
deck builder still runs and the nav link reports the maker as unavailable.
