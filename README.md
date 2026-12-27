# Proxy Deck Builder + Custom Card Maker

On Windows: double-click **`setup.bat`** once, then **`run.bat`** to start the
app. By hand (see [Requirements](#requirements)):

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
| `mtg` | Magic: The Gathering (Commander) | Scryfall "Oracle Cards" bulk file | ~32 700 |

Magic is too big to download whole, so its library is built from card data
alone (`lazy_images`). Each image is fetched from Scryfall's CDN the first time a
thumbnail, preview or PDF needs it, and kept in `data/mtg/cards/`. **Refresh
libraries** re-downloads the daily bulk file (~25 MB). It holds one record per
card, on its most recent recognisable printing, so there are no reprint
duplicates. Double-faced cards print their back face right after the front.

Every gallery (deck builder and viewer, all games) shows **120 cards per
page**, with first / prev / page number / next / last controls above and
below. Changing the search or filters goes back to page 1; adding cards to the
deck does not. In the viewer, the arrow keys step across page boundaries.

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
tabletop_ui.py       the /table play table and its per-game layouts
online.py            online rooms, live sync, guest limits, Cloudflare tunnel
games/mtg.py         Scryfall bulk data + on-demand images + Commander rules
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

Riftbound in the builder goes step by step. The gallery shows only Legends;
after you pick one it shows only that champion's champion units, and the one
you click becomes the Chosen Champion. Next it shows only Battlefields until
you have picked 3. Then it shows the cards that can go in the main deck: no
tokens, no rune cards (the rune panel builds those) and only your champion's
Signature cards. Removing a pick in the panel takes the gallery back to that
step; further copies of your champion still go to the main deck. The rune panel starts at an
even split. A slider sets the ratio, and each domain has a dropdown for which
rune printing gets printed. Battlefields are rotated to portrait on download
so they print in the same 3×3 grid.

Magic (Commander): pick a commander. Only legendary creatures, cards that say
"can be your commander", and Backgrounds are offered. **Change** adds a second
commander when both have Partner, Friends forever, Choose a Background or
Doctor's companion. The deck is **100 cards including the commander(s)**,
singleton by name. Basic lands and "a deck can have any number of cards named
…" cards are unlimited. Every card's colour identity must be within the
commanders'. Banned cards are rejected. Other legendary creatures can still
go in the 99.

Riftbound Signature cards must be for the Legend's champion, but their number
is not limited (set `signature_max` in `games/riftbound.py` to cap it).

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

## Table

`/table` (the **Table** tab) is a manual play table for any game: the app
holds the cards and zones, and the players apply the rules, like on a real
table. Nothing is enforced.

- Pick a **layout** in the header. Each game has its own (One Piece, Cyberpunk,
  Riftbound, Commander) and every game also gets **Generic**. Layouts are data
  in `LAYOUTS` in `tabletop_ui.py`: zones, where they sit (CSS grid areas),
  which are face-down piles, trackers, and how a deck is laid out on Start.
- Each of the two players picks a saved deck and presses **Start**: identity
  cards go to their zone, extra zones (Chosen Champion, battlefields, rune
  deck) to theirs, the deck is shuffled, One Piece life cards are dealt from
  the Leader's life value, and the opening hand is drawn. **Mulligan**
  reshuffles the hand and redraws.
- **Drag** cards between zones (a pile gives its top card). **Click** a
  face-down pile to draw, an open pile to browse it, a card on the table to
  tap / rest it; **double-click** a hand card to play it.
- **Right-click** for the rest: flip face down, counters, transform
  (double-faced Magic cards), move to the top or bottom of a deck, give to the
  other player; on piles: draw X, shuffle, look at the top X, search, reveal.
- One Piece: life cards sit face down in an overlapping column down the left,
  so you can count them at a glance; click one to take it into your hand. DON!!
  are real cards: 10 in the DON!! deck beside the DON!! area (click the deck to
  bring one out), click one to rest it, and drag one onto your Leader or a
  Character to attach it. Attached DON!! come back rested on that player's
  next turn (**Next turn** / **Refresh active**), and also when the card leaves
  the field. The Field shows n / 5.
- Riftbound: Start picks one of your 3 battlefields at random for the
  Battlefield slot (the other two stay off the table). Battlefields lie
  sideways, and so does their hover preview. Units fighting there go in **At
  battlefield**, the rest in **Base**. Runes have their own row under the hand,
  like DON!!: click the rune deck to channel one, click a rune to exhaust it.
- Cyberpunk: dice down the left, then **Gigs** (dice only), the **Field**
  (n / 5) and **Legends / Energy**. Start puts your three Legends there, in random order, face
  down (right-click > Turn face up to call one), and any card moved into that
  row turns face down. Face-down cards have no hover preview and are never
  named in the log ("a face-down card" / "a face-down legend") until turned
  face up. Legends have a purple LEGEND back, energy the normal yellow one. Each player gets
  a d20, d12, d10, d8, d6 and d4 at their highest value, in their own colour
  (cyan / pink). **Click a die to roll it** (it spins on both screens, online
  too); right-click for +1 / -1, set a value, back to max, or move it to your
  or your opponent's Gigs. A die keeps its owner's colour on either board.
  Gigs shows the total as street cred. Dice can only be in Dice or Gigs.
  Test decks: `streetkid-red-green` and `netrunner-blue-yellow`.
- **Attaching cards** (every game): right-click a card > **Attach card
  to...**, then click the card on the table it goes under. It sits behind that
  card, each attached card sticking out below the one before (on both
  boards). Hovering the main card previews it; hovering a strip previews that
  attached card. Attached cards can't be picked as targets.
  A DON!! card's right-click menu has **Attach to a card...** too; it works
  like dropping the DON!! on the card. Attached DON!! stick out below the card
  after its attached cards; clicking or right-clicking a DON!! strip acts on
  the card (its menu can return them), and they come back at the next refresh.
  Attached cards move with their card; when that card goes to a pile they go
  to the same pile, and when it goes to the hand they stay where it was.
  Right-click an attached card for **Detach** (or drag it off), or the main
  card for **Detach all**.
- **Spawn token** (games with token cards, i.e. Riftbound) opens a picker:
  choose the player, zone and how many. Tokens are marked TOKEN and disappear
  when they leave the table. Only tokens in Riot's card gallery are listed
  (Gold, Recruit, Sprite, Bird, Buff, Reflection, Baron Pit...).
- The top board is mirrored: rows in reverse order and the hand at the far
  edge, so both players' front rows meet in the middle. Hovering a card name
  in the log previews it.
- Trackers per player (life, points, poison...), turn counter that
  untaps the new active player, coin, d6, a move log and **Ctrl+Z** undo.
  **Show hands** hides one player's hand for hot-seat play.
- The table is kept in the browser (localStorage, one per game), so a reload
  or server restart doesn't lose a game in progress.

## Tutorial

The first time the app is opened in a browser, a guided tour walks through
the real pages: it dims the screen, highlights one part at a time (game
picker, cards, filters, deck panel, save, Export PDF, Viewer, Table controls,
online play) and explains it in a box beside it. Next / Back or the arrow keys
move through it; Esc ends it. Replay it any time from the **Help** tab.
Someone joining an online match through a link doesn't get it (a guest who
presses Help sees only the Table part). The tour lives in `ui_common.py`;
the browser remembers it was shown in localStorage (`pdb-tutorial-seen`).

## Playing online

The Table can be played with a friend over the internet. Your PC stays the
server, holding the card images, decks and the game; your friend only needs a
browser.

1. Install Cloudflare's free `cloudflared` once (PowerShell), then restart
   the app:

   ```powershell
   winget install --id Cloudflare.cloudflared
   ```

2. On the Table, press **Host online game**. The app starts a Cloudflare
   quick tunnel and shows a link like
   `https://some-random-words.trycloudflare.com/table?game=riftbound&room=K7QX2M`.
   Send it to your friend.
3. Your friend opens the link and becomes Player 2. Each of you sees your own
   board at the bottom. Pick a deck on your board, or use **Upload deck** to
   load a deck file (`decks/<name>.json` from their own copy of this app), and
   press **Start**.

- Moves appear on the other screen right away. If you both change the same
  board at the same moment, the second move is dropped and that player is
  asked to redo it; moves on different boards are merged.
- **Undo** only takes back your own moves since your opponent last moved.
- Honour system: both browsers receive the whole table. Your opponent's hand
  is drawn as card backs, but could be read in the browser's developer tools.
- Guests (anyone coming through the link) can only use the Table, card
  images, the deck list and Upload deck. They can't open the deck builder,
  save, delete, export or refresh libraries.
- **Leave** as the host closes the game for both players: your opponent sees
  "The host closed the game", the link stops working (the tunnel is shut
  down), and you keep the table as an offline game. A guest pressing Leave
  just leaves; the room stays open for them to come back.
- A new link can take up to half a minute to appear, and up to a minute
  more before every internet provider's DNS knows it.
- Otherwise the link lasts while the app runs; hosting again makes a new one.
  Quick tunnels are Cloudflare's free testing service, without an uptime
  guarantee. A third player who opens the link watches.
- `online.py` holds the rooms, sync and tunnel; nothing is saved to disk.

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

`setup.bat` does all of this for you:

- finds Python 3.10 or newer (offers to install 3.12 with winget if missing)
- creates a private `.venv` folder in the project and installs the packages
  there, so your other Python installs are left alone
- offers to install `cloudflared`, needed only to host online games

It asks before installing Python or cloudflared, and is safe to run again to
repair or finish a setup. It doesn't download any cards: use **Refresh
libraries** in the app for that.

`run.bat` starts the app from that `.venv` and opens the browser; close its
window to stop the app. It runs setup first if needed, and if the app is already
running it just opens the page. Options are passed on: `run.bat --port 9000`.

By hand:

```bash
pip install pymupdf opencv-python numpy pillow psd-tools aggdraw
```

`psd-tools` and `aggdraw` are only needed for the Card Maker — without them the
deck builder still runs and the nav link reports the maker as unavailable.
