#!/usr/bin/env python3
"""
Tabletop -- served at /table by deckbuilder.py.

A manual play table, like a real one: the app holds the cards and the zones,
the players apply the rules. Works for every game; each game has its own
table layout (plus a Generic one), picked in the header.

    * two players on one screen, each loading one of the game's saved decks
    * "Start" lays the deck out: identity cards, side zones (champion,
      battlefields, rune deck...), shuffled deck, life cards, opening hand
    * drag cards between zones; click a deck to draw; click a field card to
      tap / rest it; right-click anything for the full menu (flip, counters,
      transform, move to top / bottom of a deck, give to the other player...)
    * per-player trackers (life, points, DON!!...), turn counter, coin, die
    * a move log, undo (Ctrl+Z), and the table survives a page reload

Layouts are data (LAYOUTS below): which zones a player has, where they sit
(CSS grid areas), which are face-down piles, and how a saved deck is laid out
on Start. Adding a layout needs no code.

Reuses /api/cards (card names, life values), /api/decks + /api/deck/<name>
and /thumb; holds no server state.
"""
import json

import ui_common

# Zone types: "row" spreads cards face up; "fan" overlaps them in a column so
# each one stays countable (One Piece life); "pile" stacks them (hidden piles
# show a card back, open piles show their top card). Every layout also gets
# a hand. Zone options: "hidden" (face down), "drawTo" (clicking moves the
# top card there), "max" (shown as n / max), "don" (DON!! cards: drop one on
# a card to attach it), "sideways" (cards lie landscape), "offtable" (kept
# but not drawn, e.g. unused battlefields), "diceOnly" (holds dice and
# nothing else; dice can't leave such zones), "vertical" (one column),
# "downOnEnter" (cards put here turn face down: Cyberpunk legends / energy),
# "sum" (the label shows the total of the dice in it). A layout's optional "below" grid
# goes under the hand (rune row); "hand_side" names a zone drawn at the right
# end of the hand row (Riftbound's banishment). "setup" says how Start lays out a saved deck:
#   identity  zone for the Leader / Legend(s) / Commander(s)
#   deck      zone for the main deck (shuffled)
#   zones     saved deck zone code -> table zone (champion, battlefields...)
#   other     where any other saved zone goes
#   shuffle   piles to shuffle after setup
#   hand      opening hand size
#   life      {"zone", "field", "count"}: move this many cards from the deck
#             to a life pile -- "field" reads it off the identity card
#   tokens    [{"zone", "id", "count"}]: cards that aren't in the deck (DON!!)
#   don       zone attached DON!! return to, rested, on the next refresh
#   pick      [{"from", "to", "count"}]: after shuffling, move this many at
#             random (Riftbound: 1 of the 3 battlefields)
#   tokens_to default zone for Spawn token
#   play      where double-clicking a hand card puts it
#   dice      {"zone", "sides": [20, 12, ...]}: dice in that order, at their
#             highest value, coloured for their owner
LAYOUTS = {
    "onepiece": [{
        "name": "One Piece",
        # life down the left, 5-card field across the top, leader + stage
        # under it, DON!! deck beside a row of DON!! cards, hand at the bottom
        # leader and stage keep one card's width (rested, so sideways) even
        # when empty, and widen for attached cards; the spell / counter slot
        # takes the rest up to the trash
        "cols": "calc(var(--cw,70px) + 22px) minmax(calc(var(--cw,70px) * 1.39 + 18px), max-content) "
                "minmax(calc(var(--cw,70px) * 1.39 + 18px), max-content) 1fr 110px",
        "areas": ["life chars chars chars deck",
                  "life leader stage play trash",
                  "dondeck don don don don"],
        "zones": [
            {"code": "life", "label": "Life", "type": "fan", "hidden": True,
             "drawTo": "hand"},
            {"code": "chars", "label": "Field", "type": "row", "max": 5},
            {"code": "deck", "label": "Deck", "type": "pile", "hidden": True},
            {"code": "leader", "label": "Leader", "type": "row"},
            {"code": "stage", "label": "Stage", "type": "row"},
            {"code": "play", "label": "Spell / Counter", "type": "row"},
            {"code": "trash", "label": "Trash", "type": "pile"},
            {"code": "dondeck", "label": "DON!! deck", "type": "pile",
             "drawTo": "don"},
            {"code": "don", "label": "DON!!", "type": "row", "don": True},
        ],
        "trackers": [],
        "setup": {"identity": "leader", "deck": "deck", "hand": 5,
                  "life": {"zone": "life", "field": "life", "count": 5},
                  "tokens": [{"zone": "dondeck", "id": "__don__", "count": 10}],
                  "don": "don", "play": "chars"},
    }],
    "cyberpunk": [{
        "name": "Cyberpunk",
        # dice down the left; gigs (dice only) across the top, the 5-unit
        # field and the face-down legends / energy row under it
        "cols": "calc(var(--cw,70px) * .8 + 28px) 1fr 110px",
        "areas": ["dice gigs gigs",
                  "dice field deck",
                  "dice legends trash"],
        "zones": [
            {"code": "dice", "label": "Dice", "type": "row", "diceOnly": True, "vertical": True},
            {"code": "gigs", "label": "Gigs", "type": "row", "diceOnly": True, "sum": "street cred"},
            {"code": "field", "label": "Field", "type": "row", "max": 5},
            {"code": "deck", "label": "Deck", "type": "pile", "hidden": True},
            {"code": "legends", "label": "Legends / Energy", "type": "row", "downOnEnter": True},
            {"code": "trash", "label": "Trash", "type": "pile"},
        ],
        "trackers": [],
        "setup": {"identity": "legends", "deck": "deck", "hand": 6, "play": "field",
                  "shuffle": ["legends"],             # legends in random order each game
                  "dice": {"zone": "dice", "sides": [20, 12, 10, 8, 6, 4]}},
    }],
    "riftbound": [{
        "name": "Riftbound",
        # front row: your battlefield (sideways) and the units fighting there;
        # behind it legend, champion and base; runes in their own row under
        # the hand, like DON!! in One Piece
        "cols": "minmax(calc(var(--cw,70px) * 1.39 + 18px), max-content) minmax(calc(var(--cw,70px) + 22px), max-content) 1fr 1fr 110px",
        "areas": ["battlefield battle battle battle deck",
                  "legend champion base base trash"],
        "hand_side": "banish",
        "below": {"cols": "110px 1fr", "areas": ["runedeck runes"]},
        "zones": [
            {"code": "battlefield", "label": "Battlefield", "type": "row", "sideways": True},
            {"code": "battle", "label": "At battlefield", "type": "row"},
            {"code": "deck", "label": "Main deck", "type": "pile", "hidden": True},
            {"code": "legend", "label": "Legend", "type": "row"},
            {"code": "champion", "label": "Champion", "type": "row"},
            {"code": "base", "label": "Base", "type": "row"},
            {"code": "trash", "label": "Trash", "type": "pile"},
            {"code": "banish", "label": "Banishment", "type": "pile"},
            {"code": "runedeck", "label": "Rune deck", "type": "pile", "hidden": True,
             "drawTo": "runes"},
            {"code": "runes", "label": "Runes", "type": "row",
             "tally": ["ready", "exhausted"]},
            # the two battlefields that weren't picked: kept, but not on the table
            {"code": "bfpool", "label": "Unused battlefields", "type": "pile",
             "hidden": True, "offtable": True},
        ],
        "trackers": [{"code": "points", "label": "Points", "value": 0}],
        "setup": {"identity": "legend", "deck": "deck", "hand": 4,
                  "zones": {"champion": "champion", "battlefields": "bfpool",
                            "runes": "runedeck"},
                  "shuffle": ["runedeck", "bfpool"],
                  "pick": [{"from": "bfpool", "to": "battlefield", "count": 1}],
                  "other": "base", "play": "base", "tokens_to": "base"},
    }],
    "mtg": [{
        "name": "Commander",
        "cols": "130px 1fr 1fr 110px",
        "areas": ["command battlefield battlefield library",
                  "command battlefield battlefield graveyard",
                  "lands lands lands exile"],
        "zones": [
            {"code": "command", "label": "Command zone", "type": "row"},
            {"code": "battlefield", "label": "Battlefield", "type": "row"},
            {"code": "lands", "label": "Lands", "type": "row"},
            {"code": "library", "label": "Library", "type": "pile", "hidden": True},
            {"code": "graveyard", "label": "Graveyard", "type": "pile"},
            {"code": "exile", "label": "Exile", "type": "pile"},
        ],
        "trackers": [{"code": "life", "label": "Life", "value": 40},
                     {"code": "poison", "label": "Poison", "value": 0},
                     {"code": "cmd", "label": "Cmdr dmg", "value": 0}],
        "setup": {"identity": "command", "deck": "library", "hand": 7,
                  "play": "battlefield"},
    }],
}

# works for any game
GENERIC = {
    "name": "Generic",
    "cols": "120px 1fr 1fr 110px",
    "areas": ["identity field field deck",
              "extra field field discard"],
    "zones": [
        {"code": "identity", "label": "Identity", "type": "row"},
        {"code": "field", "label": "Field", "type": "row"},
        {"code": "extra", "label": "Other", "type": "row"},
        {"code": "deck", "label": "Deck", "type": "pile", "hidden": True},
        {"code": "discard", "label": "Discard", "type": "pile"},
    ],
    "trackers": [{"code": "life", "label": "Life", "value": 20}],
    "setup": {"identity": "identity", "deck": "deck", "hand": 7,
              "other": "extra", "play": "field"},
}


def handle_get(h, path):
    if path == "/table":
        h._send(200, HTML, "text/html; charset=utf-8")
        return True
    return False


HTML = r"""<!doctype html>
<html><head><meta charset="utf-8"><title>Tabletop</title>
<style>
*{box-sizing:border-box}
body{margin:0;font:13px/1.4 system-ui,Segoe UI,sans-serif;background:#101216;color:#e6e8ec;
  user-select:none}
header{display:flex;gap:8px;align-items:center;padding:8px 12px;background:#1b1e24;
  border-bottom:1px solid #2a2f38;position:sticky;top:0;z-index:20;flex-wrap:wrap}
a.nav{color:#aab2c0;text-decoration:none;padding:5px 10px;border-radius:6px}
a.nav:hover{background:#232833}a.nav.on{background:#2f6feb;color:#fff;font-weight:600}
input,select,button{font:inherit;color:inherit;background:#232833;border:1px solid #333a47;
  border-radius:6px;padding:4px 8px}
button{cursor:pointer}button:hover{background:#2c3342}
button.primary{background:#2f6feb;border-color:#2f6feb;font-weight:600}
.sep{width:1px;height:22px;background:#2a2f38;margin:0 3px}
#turn{font-weight:600;color:#cfd6e2}
main{display:grid;grid-template-columns:1fr 250px;align-items:start}
#boards{padding:8px 10px;display:flex;flex-direction:column;gap:10px}
.board{border:1px solid #2a2f38;border-radius:10px;background:#15181d;padding:8px}
.board.active{border-color:#2f6feb;box-shadow:0 0 0 1px #2f6feb55}
.pbar{display:flex;gap:7px;align-items:center;flex-wrap:wrap;margin-bottom:7px}
.pbar .pn{font-weight:700;min-width:70px}
.pbar .trk{display:flex;align-items:center;gap:3px;background:#1d2128;border:1px solid #2a2f38;
  border-radius:6px;padding:2px 5px}
.pbar .trk b{min-width:22px;text-align:center;font-size:14px}
.pbar .trk button{padding:0 6px;line-height:1.3}
.pbar .trk span{color:#9aa4b5;font-size:11px}
.grid{display:grid;gap:6px}
.zone{background:#1a1e25;border:1px dashed #2f3746;border-radius:8px;padding:4px 5px 5px;
  min-height:118px;position:relative}
.zone.over{border-color:#2f6feb;background:#1c2433}
.zl{font-size:10px;color:#7c8698;text-transform:uppercase;letter-spacing:.4px;
  display:flex;justify-content:space-between;margin-bottom:3px}
.zc{display:flex;flex-wrap:wrap;gap:4px;min-height:96px;align-content:flex-start}
/* cards keep their own height (a card with attachments is taller); on the
   mirrored board they line up along the edge facing the middle */
.zc{align-items:flex-start}

.tc{touch-action:none;width:var(--cw,70px);aspect-ratio:63.5/88;border-radius:5px;position:relative;
  background:#0d0f12;cursor:grab;flex:0 0 auto;transition:transform .12s}
.tc img{width:100%;height:100%;object-fit:cover;border-radius:5px;display:block;pointer-events:none}
.tc.tapped{transform:rotate(90deg);margin:0 14px}
.tc .ctr{position:absolute;top:-5px;right:-5px;background:#e0a526;color:#111;font-weight:800;
  font-size:11px;min-width:19px;height:19px;border-radius:10px;display:flex;align-items:center;
  justify-content:center;box-shadow:0 1px 4px #000a;padding:0 4px}
.back{width:100%;height:100%;border-radius:5px;display:flex;align-items:center;
  justify-content:center;font-weight:900;color:#0008;font-size:15px;letter-spacing:.5px;
  background:repeating-linear-gradient(45deg,var(--acc) 0 8px,color-mix(in srgb,var(--acc) 78%,#000) 8px 16px);
  box-shadow:inset 0 0 0 3px #0005}
.back.ident{color:#fffc;font-size:10px;letter-spacing:1px;text-shadow:0 1px 2px #0008;
  box-shadow:inset 0 0 0 3px #0005,inset 0 0 0 5px #b9a4ff66}
/* attached cards: behind their host, each one sticking out further down
   than the one before; the visible strip previews on hover */
.tc.host{isolation:isolate;margin-bottom:calc(var(--cw,70px) * 1.385 * .24 * var(--n))}
.tc.host.tapped{margin:0 14px 0 calc(14px + var(--cw,70px) * 1.385 * .24 * var(--n))}
.tc.under{position:absolute;left:0;top:calc(var(--k) * 24%);width:100%;z-index:-1;cursor:grab}
/* the host's own picture takes the pointer, so hovering it previews the
   host and not what's under it */
.tc.host>img,.tc.host>.back{position:relative;pointer-events:auto}
.tc.under:hover{outline:2px solid #2f6feb;border-radius:5px}
/* attached DON!!: a strip below the card like an attached card; it belongs to
   the card (click / right-click act on the card, which can return it) */
.donu{position:absolute;left:0;top:calc(var(--k) * 24%);width:100%;aspect-ratio:63.5/88}
.donu .donface{align-items:flex-end;padding-bottom:4%;box-sizing:border-box}
body.picking #boards .tc.under{cursor:not-allowed}
body.picking #boards .zone:not(.hand) .zc>.tc:not(.die):not(.don){cursor:crosshair;box-shadow:0 0 0 2px #2f6feb88}
body.picking #boards .zone:not(.hand) .zc>.tc:not(.die):not(.don):hover{box-shadow:0 0 0 3px #58a6ff}
#pickBar{position:fixed;top:64px;left:50%;transform:translateX(-50%);z-index:90;display:none;
  background:#2f6feb;color:#fff;padding:7px 14px;border-radius:8px;box-shadow:0 6px 20px #000a;font-size:13px}
#pickBar button{margin-left:10px;padding:2px 9px}
.pile{display:flex;flex-direction:column;align-items:center;gap:3px}
.zl .over{color:#ff7b72;font-weight:700}
/* life: overlapping column, every card's edge visible so it can be counted */
.fan{display:flex;flex-direction:column;align-items:center;padding-bottom:4px}
.fan .tc{cursor:pointer}
.fan .tc+.tc{margin-top:calc(var(--cw,70px) * -.86)}
.fan .tc:hover{transform:translateX(6px)}
.board.top .fan{flex-direction:column-reverse}
.board.top .fan .tc+.tc{margin-top:0;margin-bottom:calc(var(--cw,70px) * -.86)}
/* DON!! cards */
.tc.don{width:calc(var(--cw,70px) * .78)}
.zone.vert .zc{flex-direction:column;flex-wrap:nowrap;align-items:center;gap:6px}
.zone.vert{min-height:0}
.tc.die{width:calc(var(--cw,70px) * .8);aspect-ratio:1;background:none;cursor:pointer}
.tc.die svg{width:100%;height:100%;display:block;overflow:visible;filter:drop-shadow(0 2px 3px #000a)}
.tc.die text{font:800 30px system-ui,Segoe UI,sans-serif;fill:#fff;paint-order:stroke;stroke:#0009;stroke-width:4px}
.tc.die:hover svg{filter:drop-shadow(0 0 6px #fff6) drop-shadow(0 2px 3px #000a)}
.tc.die.rolling svg{animation:dieroll .7s cubic-bezier(.3,.7,.4,1)}
@keyframes dieroll{0%{transform:rotate(0) scale(1)}35%{transform:rotate(250deg) scale(.82)}
  70%{transform:rotate(380deg) scale(1.08)}100%{transform:rotate(360deg) scale(1)}}
.zl .sum{color:#e6c34a;font-weight:700}
.donface{width:100%;height:100%;border-radius:5px;display:flex;align-items:center;
  justify-content:center;font-weight:900;font-style:italic;color:#fff;letter-spacing:.5px;
  font-size:calc(var(--cw,70px) * .2);text-shadow:0 1px 2px #000;
  background:radial-gradient(circle at 50% 40%,#d9a441 0,#a86a12 45%,#4a2a06 100%);
  box-shadow:inset 0 0 0 2px #f3cf7a88}
.tc.don.tapped{transform:rotate(90deg);margin:0 10px;filter:brightness(.6)}
.att{position:absolute;bottom:3px;left:3px;background:#a86a12;color:#fff;font-weight:800;
  font-size:10px;padding:1px 5px;border-radius:8px;box-shadow:0 1px 4px #000a}
.pile .tc{cursor:pointer}
.pile .cnt{font-size:12px;color:#cfd6e2;font-weight:600}
.pile .empty{width:var(--cw,70px);aspect-ratio:63.5/88;border-radius:5px;border:1px dashed #2f3746}
.hand .zc{min-height:104px}
.hand{margin-top:6px}
.hand.top{margin-top:0;margin-bottom:6px}
.hand+.grid,.handrow+.grid{margin-top:6px}
.handrow{margin-top:6px}.handrow.top{margin-top:0;margin-bottom:6px}
.handrow .hand{margin:0}
.tc.side{transform:rotate(-90deg);margin:calc(var(--cw,70px) * -.19) calc(var(--cw,70px) * .2)}
.tc.side.tapped{transform:rotate(0deg);margin:0}
aside{position:sticky;top:46px;height:calc(100vh - 46px);overflow:auto;background:#161a20;
  border-left:1px solid #2a2f38;padding:10px}
aside h3{margin:4px 0 6px;font-size:12px;color:#9aa4b5;text-transform:uppercase;letter-spacing:.4px}
#log{font-size:12px;color:#aab2c0}
#log div{padding:2px 0;border-bottom:1px solid #1f242c}
#log div b{color:#cfd6e2;font-weight:600}
#log .cref{cursor:help;border-bottom:1px dotted #6b7689}
#log .cref:hover{color:#fff;border-bottom-color:#2f6feb}
.hint{color:#7c8698;font-size:12px;line-height:1.5}
#menu{position:fixed;z-index:80;background:#1b1e24;border:1px solid #333a47;border-radius:8px;
  padding:4px;box-shadow:0 10px 30px #000b;display:none;min-width:180px;max-height:70vh;overflow:auto}
#menu button{display:block;width:100%;text-align:left;background:none;border:0;
  padding:5px 9px;border-radius:5px}
#menu button:hover{background:#2c3342}
#menu .mh{font-size:10px;color:#7c8698;padding:5px 9px 2px;text-transform:uppercase}
#drawer{position:fixed;right:250px;top:46px;bottom:0;width:min(520px,45vw);z-index:30;
  background:#181b21;border-left:1px solid #333a47;box-shadow:-10px 0 30px #0008;
  display:none;flex-direction:column}
#drawer.on{display:flex}
#drawer .dh{display:flex;align-items:center;gap:8px;padding:8px 10px;border-bottom:1px solid #2a2f38}
#drawer .dh b{flex:1}
#drawer .zc{padding:10px;overflow:auto;flex:1;--cw:92px}
#prev{position:fixed;z-index:90;pointer-events:none;display:none}
#prev img{width:300px;border-radius:12px;box-shadow:0 10px 34px #000c;display:block}
/* sideways preview (battlefields): rotate the portrait image about its centre */
#prev.side{width:416px;height:300px}
#prev.side img{position:absolute;left:58px;top:-58px;transform:rotate(-90deg)}
#tokModal{position:fixed;inset:0;background:#000a;z-index:85;display:none;align-items:center;justify-content:center}
#tokModal.on{display:flex}
#tokModal .tm{background:#181b21;border:1px solid #333a47;border-radius:12px;width:min(820px,92vw);
  max-height:84vh;display:flex;flex-direction:column;box-shadow:0 20px 60px #000c}
#tokModal .tmh{display:flex;gap:8px;align-items:center;padding:10px 12px;flex-wrap:wrap}
#tokGrid{display:flex;flex-wrap:wrap;gap:10px;padding:6px 12px 14px;overflow:auto}
#tokGrid .tok{width:110px;cursor:pointer;text-align:center;font-size:11px;color:#aab2c0}
#tokGrid .tok img{width:110px;border-radius:6px;display:block;margin-bottom:3px}
#tokGrid .tok:hover img{outline:2px solid #2f6feb}
.tc.token::after{content:'TOKEN';position:absolute;left:50%;bottom:-6px;transform:translateX(-50%);
  background:#6e40c9;color:#fff;font-size:8px;font-weight:800;padding:0 4px;border-radius:5px}
#roomBox{display:flex;gap:6px;align-items:center;background:#1d2a1f;border:1px solid #2e5a35;
  border-radius:8px;padding:3px 8px;font-size:12px}
#roomBox .dot{width:8px;height:8px;border-radius:50%;background:#3fb950;display:inline-block}
#roomBox .dot.off{background:#f85149}
#roomBox code{background:#0d1117;padding:1px 6px;border-radius:5px;user-select:all;max-width:340px;
  overflow:hidden;text-overflow:ellipsis;white-space:nowrap;display:inline-block;vertical-align:middle}
#hostModal{position:fixed;inset:0;background:#000a;z-index:86;display:none;align-items:center;justify-content:center}
#hostModal.on{display:flex}
#hostModal .tm{background:#181b21;border:1px solid #333a47;border-radius:12px;width:min(620px,92vw);
  padding:16px 18px;box-shadow:0 20px 60px #000c;line-height:1.55}
#hostModal input{width:100%;margin:6px 0 10px}
#hostModal pre{background:#0d1117;padding:8px 10px;border-radius:6px;user-select:all;white-space:pre-wrap}
#toast{position:fixed;left:50%;top:60px;transform:translateX(-50%);background:#2f6feb;
  color:#fff;padding:7px 14px;border-radius:8px;font-weight:600;display:none;z-index:95}
__PICKER_CSS__
</style></head><body>
<div id="menu"></div>
<div id="prev"><img alt=""></div>
<div id="toast"></div>
<div id="pickBar"></div>
<div id="hostModal"><div class="tm" id="hostBody"></div></div>
<div id="tokModal"><div class="tm">
  <div class="tmh"><b>Spawn token</b>
    <label>for <select id="tokPlayer"></select></label>
    <label>to <select id="tokZone"></select></label>
    <label>&times; <input id="tokCount" type="number" min="1" max="20" value="1" style="width:52px"></label>
    <input id="tokSearch" placeholder="search tokens..." style="flex:1;min-width:120px">
    <button id="tokClose">Close</button></div>
  <div class="hint" style="padding:0 12px 6px">Click a token to spawn it. Tokens disappear when they
    leave the table (to a hand, deck or discard pile).</div>
  <div id="tokGrid"></div></div></div>
<div id="drawer"><div class="dh"><b id="drawerTitle"></b>
  <button id="drawerShuffle">Shuffle &amp; close</button><button id="drawerClose">Close</button></div>
  <div class="zc" id="drawerCards"></div></div>
<header>
  __PICKER_HTML__
  <a class="nav" id="navDeck" href="/">Deck Builder</a><a class="nav" id="navViewer" href="/viewer">Viewer</a>
  <a class="nav on" id="navTable" href="/table">Table</a><a class="nav" id="navGuide" href="/guide">Help</a>
  <span class="sep"></span>
  <label>Layout <select id="layoutSel"></select></label>
  <button id="newGame">New game</button>
  <span class="sep"></span>
  <span id="turn"></span>
  <button id="nextTurn" class="primary">Next turn</button>
  <button id="untapAll" title="return attached DON!!, untap everything">Refresh active</button>
  <span class="sep"></span>
  <button id="spawnBtn" title="put a token onto the table">Spawn token</button>
  <button id="coin">Coin</button><button id="die">d6</button>
  <button id="undo" title="Ctrl+Z">Undo</button>
  <span class="sep"></span>
  <button id="uploadBtn" title="load a deck file (decks/<name>.json from any copy of this app)">Upload deck</button>
  <input id="uploadFile" type="file" accept=".json,application/json" multiple style="display:none">
  <button id="hostBtn" class="primary" title="put this table online and get a link for a friend">Host online game</button>
  <span id="roomBox" style="display:none"></span>
  <span class="sep"></span>
  <label id="viewLbl">Show hands <select id="viewSel">
    <option value="both">both</option><option value="0">Player 1 only</option>
    <option value="1">Player 2 only</option></select></label>
  <label>Card size <select id="sizeSel"><option value="58">S</option>
    <option value="70" selected>M</option><option value="88">L</option></select></label>
</header>
<main>
  <div id="boards"></div>
  <aside>
    <h3>How to play</h3>
    <div class="hint">
      Load a deck for each player and press <b>Start</b>.<br>
      <b>Drag</b> cards between zones (dragging a pile takes its top card).<br>
      <b>Click</b> a face-down pile to draw its top card; an open pile to browse it.<br>
      <b>Click</b> a card on the table to tap / rest it.<br>
      <b>Double-click</b> a hand card to play it.<br>
      <b>Right-click</b> anything for more: flip, counters, transform, move to
      top or bottom of a deck, look at the top cards, shuffle...<br>
      <b>Ctrl+Z</b> undoes. The table is kept if you reload.
    </div>
    <h3 style="margin-top:14px">Log</h3>
    <div id="log"></div>
  </aside>
</main>
<script>
const $=s=>document.querySelector(s);
const esc=s=>String(s==null?'':s).replace(/[&<>"]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));
const LAYOUTS=__LAYOUTS__, GENERIC=__GENERIC__;
let GAME=new URLSearchParams(location.search).get('game')||'';
let CARDS={}, RULES=null, GINFO=null, DECKS=[];
let L=null;                       // current layout
let S=null;                       // table state
let UNDO=[];
let uidSeq=1;
let TOP=1;                        // the player drawn on top, mirrored
// online: {code, seat (0/1, -1 = watching), token, version, base (last server
// state), link}. null when playing on one screen.
let ONLINE=null, IS_GUEST=false;
let UPLOADED={};                  // deck name -> deck json, from Upload deck

const thumb=(id,w)=>'/thumb/'+encodeURI(id)+'?w='+(w||180)+(GAME?'&game='+encodeURIComponent(GAME):'');
const api=p=>p+(GAME?((p.includes('?')?'&':'?')+'game='+encodeURIComponent(GAME)):'');
const DON='__don__';
const DIE='__die__';
// dice keep the colour of the player who brought them, wherever they go
const DIE_COLORS=['#14a8c8','#d6336c'];
const card=id=>CARDS[id]||{id,name:id===DON?'DON!!':id.split('/').pop().replace(/\.[^.]+$/,'')};
const layouts=()=>(LAYOUTS[GAME]||[]).concat([GENERIC]);
const zdef=code=>L.zones.find(z=>z.code===code);
const zlabel=code=>code==='hand'?'Hand':((zdef(code)||{}).label||code);

// ---------------------------------------------------------------- state
function blankPlayer(i){
  const zones={hand:[]};
  L.zones.forEach(z=>zones[z.code]=[]);
  const trackers={};
  (L.trackers||[]).forEach(t=>trackers[t.code]=t.value);
  return {name:'Player '+(i+1), deck:'', zones, trackers, handSize:(L.setup||{}).hand||7};
}
function newState(){
  return {game:GAME, layout:L.name, turn:1, active:0, log:[],
          players:[blankPlayer(0),blankPlayer(1)], uid:1};
}
function save(){
  if(ONLINE) return;                // the room on the server is the table
  try{ localStorage.setItem('pdb-table-'+GAME, JSON.stringify(S)); }catch(e){}
}
// give a state from elsewhere (saved, or the room) any zones the layout has
function normalize(s){
  s.players.forEach(P=>{ ['hand'].concat(L.zones.map(z=>z.code))
    .forEach(z=>{ if(!P.zones[z]) P.zones[z]=[]; }); });
  return s;
}
function load(){
  try{ const s=JSON.parse(localStorage.getItem('pdb-table-'+GAME)||'null');
       if(s && s.players && s.players.length===2) return normalize(s); }catch(e){}
  return null;
}
// every change goes through act(): snapshot for undo, apply, save, redraw
function act(fn){
  if(ONLINE && ONLINE.seat<0){ toast('You are watching this game'); return; }
  UNDO.push(JSON.stringify(S)); if(UNDO.length>80) UNDO.shift();
  fn(); save(); render();
  if(ONLINE) pushState();
}
function undo(){
  if(!UNDO.length){ toast(ONLINE?'Nothing to undo (undo only covers your moves since your opponent last moved)':'Nothing to undo'); return; }
  S=JSON.parse(UNDO.pop()); save(); render(); toast('Undone');
  if(ONLINE) pushState();
}
const rid=()=>Math.random().toString(36).slice(2,11);
function log(p,msg){
  S.log.unshift({id:rid(), t:S.turn, p, msg}); S.log.length=Math.min(S.log.length,300);
}

// ---------------------------------------------------------------- online sync
const clone=o=>JSON.parse(JSON.stringify(o));
const GLOBAL_KEYS=['turn','active','layout','game'];
// which parts of the table differ: player indexes, "g" for turn / layout
function diffKeys(a,b){
  const out=[];
  [0,1].forEach(i=>{ if(JSON.stringify(a.players[i])!==JSON.stringify(b.players[i])) out.push(i); });
  if(GLOBAL_KEYS.some(k=>JSON.stringify(a[k])!==JSON.stringify(b[k]))) out.push('g');
  return out;
}
// copy the touched parts of `from` onto `onto` (+ new log lines)
function overlay(onto,from,keys,base){
  const out=clone(onto);
  keys.forEach(k=>{ if(k==='g') GLOBAL_KEYS.forEach(g=>out[g]=from[g]); else out.players[k]=clone(from.players[k]); });
  const have=new Set(out.log.map(e=>e.id)), old=new Set(base.log.map(e=>e.id));
  out.log=from.log.filter(e=>!old.has(e.id)&&!have.has(e.id)).concat(out.log).slice(0,300);
  return out;
}
async function post(url,body){
  const r=await fetch(url,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)});
  let j={}; try{ j=await r.json(); }catch(e){}
  j.status=r.status; return j;
}
let SENDING=false, DIRTY=false;
// send the table to the room. One request at a time; moves made while one is
// in flight go in the next. A move that raced the opponent's is merged by the
// server when it touched other parts, otherwise this browser takes theirs.
async function pushState(){
  if(SENDING){ DIRTY=true; return; }
  SENDING=true;
  try{
    do{
      DIRTY=false;
      const sent=clone(S), base=ONLINE.base;
      const touched=diffKeys(base,sent);
      if(!touched.length) break;
      const known=new Set(base.log.map(e=>e.id));
      const r=await post('/api/room/move',{code:ONLINE.code, token:ONLINE.token, base:ONLINE.version,
        state:sent, touched, newlog:sent.log.filter(e=>!known.has(e.id))});
      if(r.ok){
        ONLINE.version=r.version;
        if(r.state){                  // merged with an opponent's move
          ONLINE.base=r.state;
          const mine=diffKeys(sent,S); // anything done while this was in flight
          S=normalize(mine.length?overlay(r.state,S,mine,sent):clone(r.state));
          render();
        } else ONLINE.base=sent;
        setConn(true);
      } else if(r.conflict){
        ONLINE.version=r.version; ONLINE.base=r.state; S=normalize(clone(r.state)); UNDO=[];
        syncLayout(); render();
        toast('Your opponent moved the same cards at the same moment. Your last move was dropped; please redo it.');
        break;
      } else if(r.closed){ closedByHost(); break; }
      else { setConn(false); toast(r.error||'Lost the connection to the room'); break; }
    } while(DIRTY);
  } catch(e){ setConn(false); toast('Connection problem: '+e.message); }
  finally{ SENDING=false; }
}
async function pollLoop(){
  while(ONLINE){
    try{
      const r=await (await fetch('/api/room/poll?code='+ONLINE.code+'&since='+ONLINE.version)).json();
      if(r.closed){ closedByHost(); break; }
      if(r.error){ setConn(false); toast(r.error); await new Promise(f=>setTimeout(f,3000)); continue; }
      setConn(true, r.seated);
      if(r.state && r.version>ONLINE.version){
        if(SENDING){ await new Promise(f=>setTimeout(f,150)); continue; }   // our move decides
        ONLINE.version=r.version; ONLINE.base=r.state;
        S=normalize(clone(r.state)); UNDO=[];
        syncLayout(); render();
      }
    } catch(e){ setConn(false); await new Promise(f=>setTimeout(f,2000)); }
  }
}
function syncLayout(){
  const nl=layouts().find(x=>x.name===S.layout);
  if(nl && nl!==L){ L=nl; $('#layoutSel').value=L.name; normalize(S); }
}
let SEATED=[];
function setConn(ok,seated){
  if(seated) SEATED=seated;
  const d=$('#roomBox .dot'); if(!d) return;
  d.classList.toggle('off',!ok);
  const other=ONLINE&&ONLINE.seat>=0?1-ONLINE.seat:-1;
  d.title=!ok?'connection lost, retrying':(other>=0&&!SEATED.includes(other)?'waiting for your opponent to join':'connected');
  const w=$('#roomBox .who'); if(w) w.textContent=(other>=0&&!SEATED.includes(other))?'waiting for opponent':'opponent joined';
}
function enterRoom(j){
  ONLINE={code:j.code, seat:j.seat, token:j.token, version:j.version, base:j.state, link:j.link||''};
  if(j.token) localStorage.setItem('pdb-room-'+j.code, j.token);
  S=normalize(clone(j.state)); UNDO=[];
  syncLayout();
  TOP=ONLINE.seat===1?0:1;          // you always sit at the bottom
  const u=new URL(location.href); u.searchParams.set('room',j.code); history.replaceState(null,'',u);
  $('#hostBtn').style.display='none'; $('#viewLbl').style.display='none';
  const you=ONLINE.seat<0?'watching':'you are '+S.players[ONLINE.seat].name;
  $('#roomBox').innerHTML='<span class="dot" title="connected"></span><b>Room '+esc(j.code)+'</b> &middot; '+esc(you)
    +' &middot; <span class="who">'+(ONLINE.seat===0?'waiting for opponent':'connected')+'</span>'
    +(ONLINE.link?' <code id="roomLink">'+esc(ONLINE.link)+'</code><button id="copyLink">Copy link</button>':'')
    +'<button id="leaveRoom">Leave</button>';
  $('#roomBox').style.display='flex';
  if($('#copyLink')) $('#copyLink').onclick=()=>copyText(ONLINE.link);
  $('#leaveRoom').onclick=leaveRoom;
  render(); pollLoop();
}
// the host leaving closes the game for both and takes the link down; the
// host keeps the table as their offline game
let LEAVING=false;
async function leaveRoom(){
  if(!ONLINE) return;
  const host=ONLINE.seat===0, code=ONLINE.code, token=ONLINE.token;
  if(!confirm(host?'Close the online game? Your opponent is disconnected and the link stops working.'
                  :'Leave the online game?')) return;
  if(host){
    LEAVING=true;                    // our own poll will hear "closed" too: ignore it
    const r=await post('/api/room/close',{code, token});
    if(!r.ok && r.status!==403){ LEAVING=false; toast(r.error||'Could not close the room'); return; }
    localStorage.removeItem('pdb-room-'+code);
    ONLINE=null; save();             // keep the table, now offline
  }
  const u=new URL(location.href); u.searchParams.delete('room'); location.href=u.toString();
}
function closedByHost(){
  if(!ONLINE || LEAVING) return;
  localStorage.removeItem('pdb-room-'+ONLINE.code);
  ONLINE=null; SENDING=false;
  $('#roomBox').innerHTML='<span class="dot off"></span><b>Game closed</b>';
  showHost('<b>The host closed the game</b><p>The online game has ended and its link no longer works. '
    +'Thanks for playing!</p><button class="primary" id="hostClose">OK</button>');
  $('#hostClose').onclick=hideHost;
}
function copyText(t){
  (navigator.clipboard?navigator.clipboard.writeText(t):Promise.reject()).then(
    ()=>toast('Link copied'), ()=>{ prompt('Copy this link:',t); });
}
function showHost(html){ $('#hostBody').innerHTML=html; $('#hostModal').classList.add('on'); }
function hideHost(){ $('#hostModal').classList.remove('on'); }
async function hostGame(){
  showHost('<b>Starting your online game…</b><p class="hint">Starting the Cloudflare tunnel. This can take up to half a minute.</p>');
  const t=await post('/api/tunnel/start',{});
  if(!t.url){
    showHost('<b>Couldn\'t get an online link</b><p>'+esc(t.error||'unknown error')+'</p>'
      +(t.installed?'':'<p>The app uses Cloudflare\'s free <b>cloudflared</b> tool to make the link. Install it once '
      +'in PowerShell, then restart the app:</p><pre>'+esc(t.install)+'</pre>')
      +'<button id="hostClose">Close</button>');
    $('#hostClose').onclick=hideHost; return;
  }
  S.layout=L.name; S.game=GAME;
  const j=await post('/api/room/create',{game:GAME, state:S});
  if(!j.code){ showHost('<b>Couldn\'t create the room</b><p>'+esc(j.error||'')+'</p><button id="hostClose">Close</button>');
    $('#hostClose').onclick=hideHost; return; }
  j.state=clone(S);
  j.link=t.url+'/table?game='+encodeURIComponent(GAME)+'&room='+j.code;
  enterRoom(j);
  showHost('<b>Your game is online</b><p>Send this link to your opponent. They open it in their browser; nothing to install.</p>'
    +'<input id="hostLinkIn" readonly value="'+esc(j.link)+'">'
    +'<button class="primary" id="hostCopy">Copy link</button> <button id="hostClose">Done</button>'
    +'<p class="hint" style="margin-top:10px">You are Player 1 (bottom). Each of you picks a deck on your own board '
    +'(or uses <b>Upload deck</b>) and presses Start. A brand-new link can take up to a minute to start '
    +'working. It stays up until you press <b>Leave</b> or close the app; hosting again makes a new one.</p>');
  $('#hostCopy').onclick=()=>copyText(j.link); $('#hostClose').onclick=hideHost;
  $('#hostLinkIn').select();
}
async function joinRoom(code){
  const j=await post('/api/room/join',{code, token:localStorage.getItem('pdb-room-'+code)});
  if(!j.code){ toast(j.error||'Could not join'); showHost('<b>Couldn\'t join</b><p>'+esc(j.error||'')+'</p>'
    +'<button id="hostClose">Play offline</button>'); $('#hostClose').onclick=()=>{
      const u=new URL(location.href); u.searchParams.delete('room'); location.href=u.toString(); }; return false; }
  if(j.game && j.game!==GAME){ location.href='/table?game='+encodeURIComponent(j.game)+'&room='+j.code; return true; }
  enterRoom(j);
  if(j.seat<0) toast('Both seats are taken; you are watching');
  return true;
}

// ---------------------------------------------------------------- upload deck
function loadUploaded(){
  try{ UPLOADED=JSON.parse(localStorage.getItem('pdb-uploaded-'+GAME)||'{}'); }catch(e){ UPLOADED={}; }
}
function saveUploaded(){
  try{ localStorage.setItem('pdb-uploaded-'+GAME, JSON.stringify(UPLOADED)); }
  catch(e){ toast('Deck kept for this visit only (browser storage full)'); }
}
async function uploadFiles(files){
  let added=0;
  for(const f of files){
    let d; try{ d=JSON.parse(await f.text()); }catch(e){ toast(f.name+' is not a deck file'); continue; }
    if(!d || !(Array.isArray(d.entries)||Array.isArray(d.deck))){ toast(f.name+' is not a deck file'); continue; }
    if(d.game && d.game!==GAME){ toast(f.name+' is a '+d.game+' deck, this table is '+GAME); continue; }
    const name=(d.name||f.name.replace(/\.json$/i,'')).trim();
    const ids=[].concat(d.entries||[],d.deck||[],d.identity||[]).map(e=>e.id);
    const missing=ids.filter(id=>!CARDS[id]).length;
    if(missing) toast(name+': '+missing+' card(s) aren\'t in this app\'s library and will show blank');
    UPLOADED[name]=d; added++;
  }
  if(added){ saveUploaded(); render(); toast(added+' deck(s) added: pick them from the deck list on your board'); }
}
$('#uploadBtn').onclick=()=>$('#uploadFile').click();
$('#uploadFile').onchange=e=>{ uploadFiles([...e.target.files]); e.target.value=''; };
$('#hostBtn').onclick=hostGame;
$('#hostModal').addEventListener('click',e=>{ if(e.target.id==='hostModal') hideHost(); });
function toast(msg){
  const t=$('#toast'); t.textContent=msg; t.style.display='block';
  clearTimeout(window._tt); window._tt=setTimeout(()=>t.style.display='none',1400);
}
const inst=id=>({u:1+Math.floor(Math.random()*2147483646), id, tapped:false, down:false, ctr:0, flip:false});
function shuffle(a){
  for(let i=a.length-1;i>0;i--){ const j=Math.floor(Math.random()*(i+1)); [a[i],a[j]]=[a[j],a[i]]; }
  return a;
}
// finds a card anywhere, including cards attached under another one (then
// "host" is that card, and i indexes host.under)
function findCard(u){
  for(let p=0;p<2;p++) for(const z in S.players[p].zones){
    const arr=S.players[p].zones[z];
    for(let i=0;i<arr.length;i++){
      const c=arr[i];
      if(c.u===u) return {p,z,i,c};
      const j=(c.under||[]).findIndex(x=>x.u===u);
      if(j>=0) return {p,z,i:j,c:c.under[j],host:c};
    }
  }
  return null;
}
function removeCard(f){ (f.host?f.host.under:S.players[f.p].zones[f.z]).splice(f.i,1); }
// put card su under card tu (one level: whatever was under su comes along)
function attachCard(su,tu){
  const s=findCard(su); let t=findCard(tu);
  if(!s||!t) return;
  if(t.host){ toast('That card is attached: pick the card it is under'); return; }
  if(t.c.id===DIE||t.c.id===DON){ toast('Pick a card to attach to'); return; }
  if(s.c.id===DIE){ toast('Dice can\'t be attached'); return; }
  if(t.z==='hand'||isPile(t.z)){ toast('Attach to a card on the table'); return; }
  if(s.c.id===DON){                                     // same as dropping a DON!! on a card
    removeCard(s); s.c.tapped=false;
    (t.c.att=t.c.att||[]).push(s.c);
    log(s.p,'attached DON!! to '+cref(t.c)+' (+'+t.c.att.length+')'); return;
  }
  if(s.c.u===t.c.u||(s.c.under||[]).some(x=>x.u===t.c.u)){ toast('Pick a different card'); return; }
  removeCard(s);
  const c=s.c, extra=c.under||[]; c.under=[]; c.tapped=false;
  if(c.att&&c.att.length) returnDon(s.p,c);
  (t.c.under=t.c.under||[]).push(c,...extra);
  const who=s.p===t.p?'':' ('+S.players[t.p].name+'\'s)';
  log(s.p,(s.z==='hand'&&c.down?'a card':cref(c))+' attached to '+cref(t.c)+who
      +(extra.length?' (+'+extra.length+' already under it)':''));
}
const isPile=z=>{ const d=zdef(z); return !!(d&&d.type==='pile'); };
const isHiddenPile=z=>{ const d=zdef(z); return !!(d&&d.type==='pile'&&d.hidden); };
const isHiddenZone=z=>{ const d=zdef(z); return !!(d&&d.hidden); };
const donZone=()=>(L.setup||{}).don;
// attached DON!! go back to the DON!! area, rested
function returnDon(p,c){
  const n=(c.att||[]).length; if(!n) return 0;
  const to=S.players[p].zones[donZone()];
  c.att.forEach(d=>{ d.tapped=true; if(to) to.push(d); });
  c.att=[]; return n;
}
const cname=c=>c.id===DIE?'d'+c.sides:(card(c.id).name||c.id);
// a card name in the log: hovering it previews the face that was showing
// face-down cards are never named, so the log can't give them away
const cref=c=>{ const id=c.flip&&card(c.id).back?card(c.id).back:c.id;
  if(c.down) return 'a face-down '+(isIdentityCard(c.id)?esc(identName()):'card');
  if(c.id===DIE) return '<b>d'+c.sides+'</b>';
  return c.id===DON?'<b>DON!!</b>':'<b class="cref" data-id="'+esc(id)+'">'+esc(cname(c))+'</b>'; };

// move a card; pos "top" (end of array) or "bottom" (start)
function move(u,toP,toZ,pos){
  const f=findCard(u); if(!f) return;
  const c=f.c, diceZone=!!(zdef(toZ)||{}).diceOnly;
  if((c.id===DIE)!==diceZone){
    toast(c.id===DIE?'Dice stay in Dice or Gigs':'Only dice go in '+zlabel(toZ)); return; }
  removeCard(f);
  // a card leaving the table drops what's attached to it: into the same pile,
  // or (to the hand) left where it was
  if(c.under&&c.under.length && (toZ==='hand'||isPile(toZ))){
    const n=c.under.length;
    c.under.forEach(x=>{ x.tapped=false; S.players[isPile(toZ)?toP:f.p].zones[isPile(toZ)?toZ:f.z].push(x); });
    c.under=[];
    log(f.p,n+' attached card'+(n>1?'s':'')+' &rarr; '+esc(zlabel(isPile(toZ)?toZ:f.z)));
  }
  if(c.token && (toZ==='hand'||isPile(toZ))){
    if(c.att&&c.att.length) returnDon(f.p,c);
    log(f.p,'token '+cref(c)+' left the table'); return;
  }
  c.tapped=false;
  if(isHiddenZone(toZ)){ c.down=false; c.up=false; }   // hidden zones hide by themselves
  const toDown=!!(zdef(toZ)||{}).downOnEnter && toZ!==f.z;
  if(toDown) c.down=true;                               // Cyberpunk energy: face down
  else if((zdef(f.z)||{}).downOnEnter && toZ!==f.z) c.down=false;   // leaving it: face up again
  if(c.att&&c.att.length&&toZ!==f.z) returnDon(f.p,c);
  if(toZ==='hand'||isPile(toZ)) c.ctr=0;
  const arr=S.players[toP].zones[toZ];
  if(pos==='bottom') arr.unshift(c); else arr.push(c);
  const who=f.p===toP?'':' (to '+S.players[toP].name+')';
  if(c.id===DON){ log(f.p,'DON!! '+esc(zlabel(f.z))+' &rarr; '+esc(zlabel(toZ))); return; }
  if(c.id===DIE){ log(f.p,'d'+c.sides+' ('+c.val+') '+esc(zlabel(f.z))+' &rarr; '+esc(zlabel(toZ))+who); return; }
  if((zdef(f.z)||{}).type==='fan' && toZ==='hand'){
    log(f.p,'took a '+esc(zlabel(f.z))+' card ('+S.players[f.p].zones[f.z].length+' left)'); return; }
  const hidden=(isHiddenZone(f.z)&&!c.up&&(toZ==='hand'||isHiddenZone(toZ)))
    || (toDown && (f.z==='hand'||isHiddenZone(f.z)));     // put face down from hand: stays secret
  log(f.p, (hidden?'a card':cref(c))+' '+esc(zlabel(f.z))+' &rarr; '
      +esc(zlabel(toZ))+(pos==='bottom'?' (bottom)':'')+who);
}
function draw(p,n,from){
  from=from||(L.setup||{}).deck||'deck';
  const to=(zdef(from)||{}).drawTo||'hand';
  const pile=S.players[p].zones[from]; let k=0;
  for(;k<n && pile.length;k++){ const c=pile.pop(); c.down=false; c.up=false; S.players[p].zones[to].push(c); }
  log(p,(to==='hand'?'drew '+k+' from ':'moved '+k+' to '+esc(zlabel(to))+' from ')+esc(zlabel(from)));
  if(k<n) toast(zlabel(from)+' is empty');
}

// ---------------------------------------------------------------- decks
// split a saved deck into identity / side zones / main deck (any deck format)
function deckParts(d){
  const all=d.entries||[];
  let ident=(d.identity&&d.identity.length)?d.identity:(d.leader?[{id:d.leader,qty:1}]:[]);
  let deck;
  if(Array.isArray(d.deck)) deck=d.deck;
  else {
    const s=new Set(ident.map(e=>e.id));
    deck=all.filter(e=>!s.has(e.id));
    if(!ident.length && RULES){         // very old decks: recover by card type
      const z=RULES.identity||{};
      const isId=e=>{ const c=card(e.id);
        return z.card_flag?!!c[z.card_flag]
             :(z.card_type&&String(c.cat||'').toUpperCase()===String(z.card_type).toUpperCase()); };
      ident=deck.filter(isId); deck=deck.filter(e=>!isId(e));
    }
  }
  return {ident, zones:d.zones||{}, deck};
}
async function startPlayer(p){
  const P=S.players[p], name=P.deck;
  if(!name){ toast('Pick a deck for '+P.name); return; }
  let d;
  if(name.startsWith('up:')){
    d=UPLOADED[name.slice(3)]; if(!d){ toast('Upload '+name.slice(3)+' again'); return; }
  } else {
    const r=await fetch('/api/deck/'+encodeURIComponent(name));
    if(!r.ok){ toast('Could not load '+name); return; }
    d=await r.json();
  }
  const parts=deckParts(d), st=L.setup||{};
  if(!name.startsWith('up:') && !DECKS.includes(name)) DECKS.push(name);
  act(()=>{
    const fresh=blankPlayer(p);
    fresh.name=P.name; fresh.deck=name; fresh.handSize=P.handSize;
    const shown=name.startsWith('up:')?name.slice(3):name;
    S.players[p]=fresh;
    const Z=fresh.zones;
    const put=(z,list)=>list.forEach(e=>{ for(let i=0;i<e.qty;i++){
      const c=inst(e.id); if((zdef(z)||{}).downOnEnter) c.down=true; Z[z].push(c); } });
    const idz=Z[st.identity]?st.identity:L.zones[0].code;
    put(idz,parts.ident);
    Object.entries(parts.zones).forEach(([code,list])=>{
      const z=(st.zones||{})[code]||st.other||idz;
      put(Z[z]?z:idz,list||[]);
    });
    const dk=Z[st.deck]?st.deck:'deck';
    put(dk,parts.deck); shuffle(Z[dk]);
    (st.shuffle||[]).forEach(z=>{ if(Z[z]) shuffle(Z[z]); });
    if(st.life && Z[st.life.zone]){
      const lead=parts.ident.length?card(parts.ident[0].id):{};
      const n=(st.life.field&&lead[st.life.field]!=null)?+lead[st.life.field]:(st.life.count||0);
      for(let i=0;i<n && Z[dk].length;i++) Z[st.life.zone].push(Z[dk].pop());
    }
    (st.pick||[]).forEach(k=>{
      if(!Z[k.from]||!Z[k.to]) return;
      shuffle(Z[k.from]);
      for(let i=0;i<k.count && Z[k.from].length;i++){
        const c=Z[k.from].pop(); Z[k.to].push(c);
        log(p,esc(zlabel(k.to))+': '+cref(c)+' (picked at random)');
      }
    });
    if(st.dice && Z[st.dice.zone]) st.dice.sides.forEach(n=>Z[st.dice.zone].push(newDie(n,p)));
    (st.tokens||[]).forEach(t=>{ if(Z[t.zone]) for(let i=0;i<t.count;i++) Z[t.zone].push(inst(t.id)); });
    log(p,'loaded <b>'+esc(shown)+'</b>');
    draw(p,+fresh.handSize||0,dk);
  });
}
function newDie(sides,owner){
  return Object.assign(inst(DIE),{sides, val:sides, col:owner});
}
// a roll stores a fresh roll id: every screen that hasn't seen it animates it
function rollDie(c,p){
  c.val=1+Math.floor(Math.random()*c.sides); c.roll=rid();
  log(p,'rolled d'+c.sides+': <b>'+c.val+'</b>');
}
function setDie(c,p,v){
  v=Math.max(1,Math.min(c.sides,v)); if(v===c.val) return;
  c.val=v; log(p,'set d'+c.sides+' to <b>'+v+'</b>');
}
function mulligan(p){
  act(()=>{
    const P=S.players[p], dk=(L.setup||{}).deck||'deck', n=P.zones.hand.length;
    while(P.zones.hand.length) P.zones[dk].push(P.zones.hand.pop());
    shuffle(P.zones[dk]); log(p,'mulligan ('+n+' back)');
    draw(p,+P.handSize||n,dk);
  });
}

// ---------------------------------------------------------------- render
// the identity cards (Cyberpunk Legends, Leaders...) get their own back, so
// face-down Legends stand apart from face-down energy
const isIdentityCard=id=>{ const t=RULES&&RULES.identity&&RULES.identity.card_type;
  return !!t && String(card(id).cat||'').toUpperCase()===String(t).toUpperCase(); };
const identName=()=>String((RULES&&RULES.identity&&RULES.identity.card_type)||'card').toLowerCase();
function backHtml(c){
  if(c && isIdentityCard(c.id))
    return '<div class="back ident" style="--acc:#7c4dff">'+esc(String(RULES.identity.card_type).toUpperCase())+'</div>';
  const acc=(GINFO&&GINFO.accent)||'#555', mark=(GINFO&&GINFO.short)||'?';
  return '<div class="back" style="--acc:'+acc+'">'+esc(mark)+'</div>';
}
const isSideways=id=>/battlefield/i.test(card(id).cat||'');
function hidden(p){
  if(ONLINE) return p!==ONLINE.seat;
  const v=$('#viewSel').value; return v!=='both' && +v!==p; }
const mine=p=>!ONLINE||p===ONLINE.seat;
function donHtml(c){
  return '<div class="tc don'+(c.tapped?' tapped':'')+'" data-u="'+c.u+'" title="DON!!">'
    +'<div class="donface">DON!!</div></div>';
}
// flat shapes standing in for each die: d4 triangle, d6 square, d8 diamond,
// d10 kite, d12 pentagon, d20 hexagon with its triangle face
const DIE_SHAPES={
  4:{body:'M50 6 95 90H5Z', lines:'', ty:72},
  6:{body:'M20 10H80Q90 10 90 20V80Q90 90 80 90H20Q10 90 10 80V20Q10 10 20 10Z', lines:'', ty:61},
  8:{body:'M50 4 94 50 50 96 6 50Z', lines:'M6 50H94', ty:61},
  10:{body:'M50 4 95 44 50 96 5 44Z', lines:'M5 44 28 56 50 46 72 56 95 44M28 56 50 96 72 56', ty:40},
  12:{body:'M50 4 95 37 78 93H22L5 37Z', lines:'M50 22 74 40 65 70H35L26 40ZM50 4V22M95 37 74 40M78 93 65 70M22 93 35 70M5 37 26 40', ty:58},
  20:{body:'M50 3 93 27V73L50 97 7 73V27Z', lines:'M50 24 78 70H22ZM50 3V24M93 27 78 70M93 73 78 70M50 97 78 70M50 97 22 70M7 73 22 70M7 27 22 70M7 27 50 24M93 27 50 24', ty:60},
};
function dieSvg(sides,val,col){
  const sh=DIE_SHAPES[sides]||DIE_SHAPES[6];
  const fs=String(val).length>1?26:32;
  return '<svg viewBox="0 0 100 100"><path d="'+sh.body+'" fill="'+col+'" stroke="#0007" stroke-width="3" stroke-linejoin="round"/>'
    +(sh.lines?'<path d="'+sh.lines+'" fill="none" stroke="#fff5" stroke-width="2" stroke-linejoin="round"/>':'')
    +'<text x="50" y="'+sh.ty+'" text-anchor="middle" dominant-baseline="middle" style="font-size:'+fs+'px">'+val+'</text></svg>';
}
function dieHtml(c){
  return '<div class="tc die" data-u="'+c.u+'"'+(c.roll?' data-roll="'+c.roll+'"':'')
    +' title="d'+c.sides+' · click to roll, right-click for more">'
    +dieSvg(c.sides,c.val,DIE_COLORS[c.col]||DIE_COLORS[0])+'</div>';
}
// play the roll animation for rolls this screen hasn't shown yet (also the
// opponent's, online); on page load the existing ones are just remembered
const SEEN_ROLLS=new Set(); let ROLLS_READY=false;
function animateRolls(){
  document.querySelectorAll('.tc.die[data-roll]').forEach(el=>{
    const r=el.dataset.roll; if(SEEN_ROLLS.has(r)) return;
    SEEN_ROLLS.add(r); if(!ROLLS_READY) return;
    const f=findCard(+el.dataset.u); if(!f) return;
    const c=f.c, col=DIE_COLORS[c.col]||DIE_COLORS[0], t0=performance.now();
    el.classList.add('rolling');
    const tick=()=>{
      if(!el.isConnected) return;
      if(performance.now()-t0<620){
        el.innerHTML=dieSvg(c.sides,1+Math.floor(Math.random()*c.sides),col);
        setTimeout(tick,70);
      } else { el.innerHTML=dieSvg(c.sides,c.val,col); setTimeout(()=>el.classList.remove('rolling'),100); }
    };
    tick();
  });
  ROLLS_READY=true;
}
function cardHtml(c,p,z,opts){
  opts=opts||{};
  if(c.id===DON) return donHtml(c);
  if(c.id===DIE) return dieHtml(c);
  const face=!(c.down||opts.back);
  const id=c.flip&&card(c.id).back?card(c.id).back:c.id;
  const side=face&&isSideways(id);
  // attached cards sit under this one, each peeking out a bit further down
  // and attached DON!! after them, the same way
  const top=!opts.back&&!opts.under;
  const under=top&&c.under&&c.under.length?c.under:[], dons=top&&c.att&&c.att.length?c.att:[];
  const n=under.length+dons.length;
  return '<div class="tc'+(c.tapped&&!opts.under?' tapped':'')+(side?' side':'')+(c.token?' token':'')
    +(n?' host':'')+(opts.under?' under':'')+'" data-u="'+c.u+'"'
    +(n?' style="--n:'+n+'"':'')+(opts.under?' style="--k:'+opts.under+';z-index:'+(-opts.under)+'"':'')
    +(face?' data-id="'+esc(id)+'"':'')+' title="'+(face?esc(cname(c)):'')+'">'
    +under.map((x,k)=>cardHtml(x,p,z,{under:k+1})).join('')
    +dons.map((x,j)=>{ const k=under.length+j+1;
      return '<div class="donu" title="attached DON!!" style="--k:'+k+';z-index:'+(-k)+'"><div class="donface">DON!!</div></div>'; }).join('')
    +(face?'<img loading="lazy" src="'+thumb(id)+'">':backHtml(c))
    +(c.ctr?'<div class="ctr">'+(c.ctr>0?'+':'')+c.ctr+'</div>':'')
    +'</div>';
}
function zoneHtml(p,z){
  const d=zdef(z), arr=S.players[p].zones[z]||[];
  let inner, count=arr.length||'';
  if(d.type==='fan'){
    inner='<div class="fan">'+arr.map(c=>cardHtml(c,p,z,{back:d.hidden&&!c.up})).join('')+'</div>';
    count=arr.length;
  } else if(d.don||d.tally){
    const r=arr.filter(c=>c.tapped).length, w=d.tally||['active','rested'];
    inner=arr.map(c=>cardHtml(c,p,z)).join('');
    count=arr.length?(arr.length-r)+' '+w[0]+' \u00b7 '+r+' '+w[1]:'';
  } else if(d.type==='pile'){
    const top=arr[arr.length-1];
    inner='<div class="pile" data-pile="1">'
      +(top?cardHtml(top,p,z,{back:d.hidden}):'<div class="empty"></div>')
      +'<div class="cnt">'+arr.length+'</div></div>';
  } else inner=arr.map(c=>cardHtml(c,p,z)).join('');
  if(d.sum){
    const t=arr.reduce((a,c)=>a+(c.id===DIE?c.val:0),0);
    count=arr.length?'<span class="sum">'+esc(d.sum)+' '+t+'</span>':'';
  }
  return '<div class="zone'+(d.vertical?' vert':'')+'" style="grid-area:'+z+'" data-p="'+p+'" data-z="'+z+'">'
    +'<div class="zl"><span>'+esc(d.label)+'</span><span'+(d.max&&arr.length>d.max?' class="over"':'')+'>'
      +(d.type==='pile'?'':(d.max?arr.length+' / '+d.max:count))+'</span></div>'
    +'<div class="zc">'+inner+'</div></div>';
}
function boardHtml(p){
  const P=S.players[p];
  const up=Object.keys(UPLOADED).sort();
  const deckOpts='<option value="">deck...</option>'
    +(up.length?'<optgroup label="Uploaded">'+up.map(n=>'<option value="up:'+esc(n)+'"'
      +('up:'+n===P.deck?' selected':'')+'>'+esc(n)+'</option>').join('')+'</optgroup>':'')
    +(DECKS.length?'<optgroup label="'+(IS_GUEST?'Host\'s decks':'Saved decks')+'">'+DECKS.map(n=>
    '<option'+(n===P.deck?' selected':'')+'>'+esc(n)+'</option>').join('')+'</optgroup>':'');
  const trk=(L.trackers||[]).map(t=>'<span class="trk"><span>'+esc(t.label)+'</span>'
    +'<button data-trk="'+t.code+'" data-d="-1">-</button><b>'+(P.trackers[t.code]??t.value)+'</b>'
    +'<button data-trk="'+t.code+'" data-d="1">+</button></span>').join('');
  const hand=P.zones.hand;
  // the player across the table (drawn on top) sees the board mirrored, like
  // a real table: rows in reverse order and the hand at the far edge
  const top=p===TOP;
  const grid=(cols,areas)=>{
    const names=new Set(areas.join(' ').split(/\s+/));
    const rows=top?areas.slice().reverse():areas;
    return '<div class="grid" style="grid-template-columns:'+cols+';grid-template-areas:'
      +rows.map(a=>'&quot;'+a+'&quot;').join(' ')+'">'
      +L.zones.filter(z=>names.has(z.code)&&!z.offtable).map(z=>zoneHtml(p,z.code)).join('')+'</div>';
  };
  const gridHtml=grid(L.cols,L.areas);
  const belowHtml=L.below?grid(L.below.cols,L.below.areas):'';
  let handHtml='<div class="zone hand'+(top?' top':'')+'" style="grid-area:hand" data-p="'+p+'" data-z="hand"><div class="zl"><span>Hand</span><span>'
      +hand.length+'</span></div><div class="zc">'
      +hand.map(c=>cardHtml(c,p,'hand',{back:hidden(p)})).join('')+'</div></div>';
  if(L.hand_side) handHtml='<div class="grid handrow'+(top?' top':'')+'" style="grid-template-columns:1fr 110px;'
      +'grid-template-areas:&quot;hand '+L.hand_side+'&quot;">'+handHtml+zoneHtml(p,L.hand_side)+'</div>';
  return '<div class="board'+(top?' top':'')+(S.active===p?' active':'')+'" data-board="'+p+'">'
    +'<div class="pbar"><span class="pn">'+esc(P.name)+(ONLINE&&p===ONLINE.seat?' (you)':'')+(S.active===p?' &#9679;':'')+'</span>'
    +(mine(p)?'<select data-deck="'+p+'">'+deckOpts+'</select>'
    +'<label>hand <input data-hand="'+p+'" type="number" min="0" max="15" value="'+P.handSize+'" style="width:48px"></label>'
    +'<button class="primary" data-start="'+p+'">Start</button>'
    +'<button data-mull="'+p+'">Mulligan</button>':(P.deck?'<span class="hint">'+esc(P.deck.replace(/^up:/,''))+'</span>':''))
    +trk+'</div>'
    +(top?belowHtml+handHtml+gridHtml:gridHtml+handHtml+belowHtml)+'</div>';
}
function render(){
  if(!S||!L) return;
  document.documentElement.style.setProperty('--cw',$('#sizeSel').value+'px');
  // player 2 sits across the table, so on top
  $('#boards').innerHTML=boardHtml(TOP)+boardHtml(1-TOP);
  $('#turn').textContent='Turn '+S.turn+' · '+S.players[S.active].name;
  $('#log').innerHTML=S.log.slice(0,120).map(e=>'<div>T'+e.t+' '
    +(e.p!=null?'<b>P'+(e.p+1)+'</b> ':'')+e.msg+'</div>').join('');
  if(DRAWER) renderDrawer();
  animateRolls();
}

// ---------------------------------------------------------------- drawer
// browse a pile (search the deck, look at the top N, browse the trash)
let DRAWER=null;                   // {p,z,n}  n = only the top n
function openDrawer(p,z,n){ DRAWER={p,z,n:n||0}; $('#drawer').classList.add('on'); renderDrawer();
  if(n) act(()=>log(p,'looks at the top '+n+' of '+esc(zlabel(z))));
  else if(isHiddenPile(z)) act(()=>log(p,'searches '+esc(zlabel(z)))); }
function closeDrawer(){ DRAWER=null; $('#drawer').classList.remove('on'); }
function renderDrawer(){
  const arr=S.players[DRAWER.p].zones[DRAWER.z];
  const list=arr.slice().reverse().slice(0,DRAWER.n||arr.length);   // top first
  $('#drawerTitle').textContent=S.players[DRAWER.p].name+' — '+zlabel(DRAWER.z)
    +(DRAWER.n?' (top '+DRAWER.n+')':' ('+arr.length+')')+' · top first';
  $('#drawerCards').innerHTML=list.map(c=>cardHtml(Object.assign({},c,{down:false,tapped:false}),DRAWER.p,DRAWER.z)).join('')
    ||'<div class="hint">Empty.</div>';
}

// ---------------------------------------------------------------- menus
function menu(x,y,items){
  const m=$('#menu');
  m.innerHTML=items.map((it,i)=>it.h?'<div class="mh">'+esc(it.h)+'</div>'
    :'<button data-mi="'+i+'">'+esc(it.t)+'</button>').join('');
  m.style.display='block';
  const w=m.offsetWidth, h=m.offsetHeight;
  m.style.left=Math.min(x,innerWidth-w-6)+'px'; m.style.top=Math.min(y,innerHeight-h-6)+'px';
  m.onclick=e=>{ const b=e.target.closest('button[data-mi]'); if(!b) return;
    hideMenu(); items[+b.dataset.mi].f(); };
}
function hideMenu(){ $('#menu').style.display='none'; }
function moveTargets(p,u){
  const out=[{h:'Move to'}];
  ['hand'].concat(L.zones.filter(z=>!z.offtable&&!z.diceOnly).map(z=>z.code)).forEach(z=>{
    out.push({t:zlabel(z)+(isPile(z)?' (top)':''),f:()=>act(()=>move(u,p,z,'top'))});
    if(isHiddenZone(z)) out.push({t:zlabel(z)+' (bottom)',f:()=>act(()=>move(u,p,z,'bottom'))});
  });
  const o=1-p, f=findCard(u);
  if(f) out.push({t:'Give to '+S.players[o].name+' ('+zlabel(f.z)+')',
                  f:()=>act(()=>move(u,o,S.players[o].zones[f.z]?f.z:'hand','top'))});
  return out;
}
// "Attach card to...": the next left click on a table card is the target
let ATTACH=null;
function startAttach(u){
  const f=findCard(u); if(!f) return;
  ATTACH=u; document.body.classList.add('picking');
  const nm=f.c.down?'this card':esc(cname(f.c));
  $('#pickBar').innerHTML='Click the card to attach <b>'+nm+'</b> to <button id="pickCancel">Cancel (Esc)</button>';
  $('#pickBar').style.display='block';
  $('#pickCancel').onclick=e=>{ e.stopPropagation(); endAttach(); };
}
function endAttach(){ ATTACH=null; document.body.classList.remove('picking'); $('#pickBar').style.display='none'; }
document.addEventListener('click',e=>{
  if(ATTACH==null || e.target.closest('#pickBar')) return;
  e.stopPropagation(); e.preventDefault();
  const tc=e.target.closest('#boards .tc'), su=ATTACH;
  if(tc && tc.classList.contains('under')){ toast('Attached cards can\'t be picked: click a main card'); return; }
  endAttach();
  if(tc) act(()=>attachCard(su,+tc.dataset.u));
},true);
function dieMenu(x,y,f){
  const c=f.c, p=f.p, o=1-p;
  const items=[{h:'d'+c.sides+' · showing '+c.val},
    {t:'Roll',f:()=>act(()=>rollDie(c,p))},
    {t:'+1',f:()=>act(()=>setDie(c,p,c.val+1))},
    {t:'-1',f:()=>act(()=>setDie(c,p,c.val-1))},
    {t:'Set value...',f:()=>{ const v=parseInt(prompt('Value (1-'+c.sides+')',c.val),10);
       if(v>0) act(()=>setDie(c,p,v)); }},
    {t:'Back to max ('+c.sides+')',f:()=>act(()=>setDie(c,p,c.sides))},
    {h:'Move to'}];
  L.zones.filter(z=>z.diceOnly&&!(z.code===f.z)).forEach(z=>
    items.push({t:z.label,f:()=>act(()=>move(c.u,p,z.code,'top'))}));
  L.zones.filter(z=>z.diceOnly).forEach(z=>
    items.push({t:S.players[o].name+' – '+z.label,f:()=>act(()=>move(c.u,o,z.code,'top'))}));
  menu(x,y,items);
}
function cardMenu(x,y,u){
  const f=findCard(u); if(!f) return;
  if(f.c.id===DIE) return dieMenu(x,y,f);
  const c=f.c, hasBack=!!card(c.id).back;
  const items=[{h:cname(c)},
    {t:c.tapped?'Untap / stand':'Tap / rest',f:()=>act(()=>{ c.tapped=!c.tapped;
       log(f.p,(c.tapped?'tapped ':'untapped ')+cref(c)); })},
    {t:c.down?'Turn face up':'Turn face down',f:()=>act(()=>{ c.down=!c.down;
       log(f.p,c.down?'turned a card face down':'turned '+cref(c)+' face up'); })},
    {t:'Counter +1',f:()=>act(()=>{ c.ctr++; })},
    {t:'Counter -1',f:()=>act(()=>{ c.ctr--; })},
    {t:'Clear counters',f:()=>act(()=>{ c.ctr=0; })}];
  if(isHiddenZone(f.z)) items.splice(1,0,{t:c.up?'Turn face down again':'Turn face up (reveal)',
       f:()=>act(()=>{ c.up=!c.up; log(f.p,(c.up?'revealed '+cref(c)+' in ':'hid a card in ')+esc(zlabel(f.z))); })});
  if(c.token) items.push({t:'Remove token',f:()=>act(()=>{ const g=findCard(c.u);
       if(g){ removeCard(g); returnDon(g.p,c); log(g.p,'removed token '+cref(c)); } })});
  if(c.att&&c.att.length) items.push({t:'Return attached DON!! ('+c.att.length+')',
       f:()=>act(()=>{ const n=returnDon(f.p,c); log(f.p,'returned '+n+' DON!! from '+cref(c)); })});
  if(c.id===DON) items.splice(1,0,{t:'Attach to a card...',f:()=>startAttach(c.u)});
  else {
    items.splice(1,0,{t:'Attach card to...',f:()=>startAttach(c.u)});
    if(f.host) items.splice(2,0,{t:'Detach',f:()=>act(()=>move(c.u,f.p,f.z,'top'))});
    if(c.under&&c.under.length) items.splice(2,0,{t:'Detach all ('+c.under.length+')',
      f:()=>act(()=>{ const n=c.under.length; S.players[f.p].zones[f.z].push(...c.under.map(x=>(x.tapped=false,x)));
        c.under=[]; log(f.p,'detached '+n+' card'+(n>1?'s':'')+' from '+cref(c)); })});
  }
  if(hasBack) items.push({t:'Transform (other face)',f:()=>act(()=>{ c.flip=!c.flip;
       log(f.p,'transformed '+cref(c)); })});
  menu(x,y,items.concat(moveTargets(f.p,u)));
}
function pileMenu(x,y,p,z){
  const arr=S.players[p].zones[z];
  const items=[{h:S.players[p].name+' — '+zlabel(z)+' ('+arr.length+')'},
    {t:'Draw 1 to hand',f:()=>act(()=>draw(p,1,z))},
    {t:'Draw X...',f:()=>{ const n=+prompt('Draw how many?','2'); if(n>0) act(()=>draw(p,n,z)); }},
    {t:'Shuffle',f:()=>act(()=>{ shuffle(arr); log(p,'shuffled '+esc(zlabel(z))); })},
    {t:'Look at top X...',f:()=>{ const n=+prompt('Look at how many?','3'); if(n>0) openDrawer(p,z,n); }},
    {t:'Browse / search all',f:()=>openDrawer(p,z,0)},
    {t:'Reveal top card',f:()=>act(()=>{ const c=arr[arr.length-1];
       if(c) log(p,'revealed '+cref(c)+' from '+esc(zlabel(z))); })}];
  const dz=L.zones.find(d=>d.type==='pile'&&!d.hidden);
  if(dz && dz.code!==z) items.push({t:'Top card to '+dz.label,
     f:()=>act(()=>{ const c=arr[arr.length-1]; if(c) move(c.u,p,dz.code,'top'); })});
  menu(x,y,items);
}

// ---------------------------------------------------------------- events
document.addEventListener('click',e=>{ if(!e.target.closest('#menu')) hideMenu(); });
document.addEventListener('keydown',e=>{
  if(e.key==='Escape'){ if(ATTACH!=null) endAttach(); hideMenu(); closeDrawer(); $('#tokModal').classList.remove('on'); }
  if((e.ctrlKey||e.metaKey)&&e.key.toLowerCase()==='z'&&!/INPUT|SELECT/.test(e.target.tagName)){
    e.preventDefault(); undo(); }
});
const boardsEl=$('#boards');
boardsEl.addEventListener('click',e=>{
  const t=e.target;
  const b=t.closest('button');
  if(b){
    if(b.dataset.start!=null) return startPlayer(+b.dataset.start);
    if(b.dataset.mull!=null) return mulligan(+b.dataset.mull);
    if(b.dataset.trk){
      const p=+b.closest('[data-board]').dataset.board, k=b.dataset.trk, d=+b.dataset.d;
      return act(()=>{ const T=S.players[p].trackers; T[k]=(T[k]||0)+d;
        const lab=((L.trackers||[]).find(x=>x.code===k)||{}).label||k;
        log(p,esc(lab)+' '+(d>0?'+':'')+d+' &rarr; '+T[k]); });
    }
    return;
  }
  const zone=t.closest('.zone'); if(!zone) return;
  const p=+zone.dataset.p, z=zone.dataset.z;
  if(t.closest('[data-pile]')){
    if(isHiddenPile(z)||(zdef(z)||{}).drawTo) act(()=>draw(p,1,z)); else openDrawer(p,z,0);
    return;
  }
  const tc=t.closest('.tc'); if(!tc||z==='hand') return;
  const f=findCard(+tc.dataset.u); if(!f) return;
  if(f.host) return;
  if(f.c.id===DIE){ act(()=>rollDie(f.c,p)); return; }
  const dt=(zdef(z)||{}).drawTo;
  if(dt){ act(()=>move(f.c.u,p,dt,'top')); return; }
  act(()=>{ f.c.tapped=!f.c.tapped; log(p,(f.c.tapped?'tapped ':'untapped ')+cref(f.c)); });
});
boardsEl.addEventListener('dblclick',e=>{
  const tc=e.target.closest('.zone.hand .tc'); if(!tc) return;
  const p=+tc.closest('.zone').dataset.p, to=(L.setup||{}).play||L.zones[0].code;
  act(()=>move(+tc.dataset.u,p,to,'top'));
});
function onContext(e){
  const zone=e.target.closest('.zone');
  const tc=e.target.closest('.tc');
  if(e.target.closest('#drawer') && tc){ e.preventDefault(); cardMenu(e.clientX,e.clientY,+tc.dataset.u); return; }
  if(!zone) return;
  e.preventDefault();
  const p=+zone.dataset.p, z=zone.dataset.z;
  if(isPile(z)) return pileMenu(e.clientX,e.clientY,p,z);
  if(tc) return cardMenu(e.clientX,e.clientY,+tc.dataset.u);
}
document.addEventListener('contextmenu',onContext);
// decks saved in the builder after this page opened: re-read the list
async function refreshDecks(){
  DECKS=(await (await fetch(api('/api/decks'))).json()).decks||[];
}
boardsEl.addEventListener('focusin',async e=>{
  const t=e.target; if(t.dataset.deck==null) return;
  const before=DECKS.join('|'); await refreshDecks();
  if(DECKS.join('|')!==before) render();
});
boardsEl.addEventListener('change',e=>{
  const t=e.target;
  if(t.dataset.deck!=null){ S.players[+t.dataset.deck].deck=t.value; save(); }
  if(t.dataset.hand!=null){ S.players[+t.dataset.hand].handSize=+t.value; save(); }
});

// drag and drop with pointer events: a card, a pile's top card, or a card
// out of the drawer, onto any zone (dropping on a card in the same row
// reorders). Pointer events work with mouse, pen and touch alike.
let DRAG=null;                     // {u, x, y, el, ghost, moved}
let SUPPRESS_CLICK=false;
document.addEventListener('pointerdown',e=>{
  if(e.button!==0 || ATTACH!=null) return;
  const tc=e.target.closest&&e.target.closest('.tc'); if(!tc) return;
  DRAG={u:+tc.dataset.u, x:e.clientX, y:e.clientY, el:tc, ghost:null, moved:false};
});
document.addEventListener('pointermove',e=>{
  if(!DRAG) return;
  if(!DRAG.moved){
    if(Math.abs(e.clientX-DRAG.x)+Math.abs(e.clientY-DRAG.y)<6) return;
    DRAG.moved=true; hidePrev();
    const g=DRAG.el.cloneNode(true); g.classList.remove('tapped');
    g.style.cssText='position:fixed;z-index:70;pointer-events:none;opacity:.85;'
      +'width:'+DRAG.el.offsetWidth+'px;transform:rotate(4deg);box-shadow:0 8px 24px #000a';
    document.body.appendChild(g); DRAG.ghost=g; DRAG.el.style.opacity='.35';
  }
  DRAG.ghost.style.left=(e.clientX-DRAG.ghost.offsetWidth/2)+'px';
  DRAG.ghost.style.top=(e.clientY-DRAG.ghost.offsetHeight/2)+'px';
  const z=document.elementFromPoint(e.clientX,e.clientY);
  const zone=z&&z.closest('#boards .zone');
  document.querySelectorAll('.zone.over').forEach(x=>{ if(x!==zone) x.classList.remove('over'); });
  if(zone) zone.classList.add('over');
});
document.addEventListener('pointerup',e=>{
  const d=DRAG; DRAG=null; if(!d) return;
  document.querySelectorAll('.zone.over').forEach(z=>z.classList.remove('over'));
  if(!d.moved) return;
  d.ghost.remove(); d.el.style.opacity='';
  SUPPRESS_CLICK=true; setTimeout(()=>SUPPRESS_CLICK=false,0);
  const under=document.elementFromPoint(e.clientX,e.clientY);
  const z=under&&under.closest('#boards .zone'); if(!z) return;
  const f=findCard(d.u); if(!f) return;
  const p=+z.dataset.p, zc=z.dataset.z;
  const onto=under.closest('.tc');
  if(f.c.id===DON && onto && +onto.dataset.u!==d.u && zc!=='hand' && !isPile(zc)){
    const t=findCard(+onto.dataset.u);
    if(t && t.c.id!==DON){
      act(()=>{ removeCard(f); f.c.tapped=false;
        (t.c.att=t.c.att||[]).push(f.c);
        log(f.p,'attached DON!! to '+cref(t.c)+' (+'+t.c.att.length+')'); });
      return;
    }
  }
  if(f.host){ act(()=>move(d.u,p,zc,'top')); return; }   // attached card: detach to the drop zone
  if(f.p===p && f.z===zc){            // same row: drop before the card under it
    const over=under.closest('.tc');
    if(!over||isPile(zc)||+over.dataset.u===d.u) return;
    act(()=>{ const arr=S.players[p].zones[zc], c=arr.splice(f.i,1)[0];
      const j=arr.findIndex(x=>x.u===+over.dataset.u); arr.splice(j<0?arr.length:j,0,c); });
    return;
  }
  act(()=>move(d.u,p,zc,'top'));
});
document.addEventListener('pointercancel',()=>{ if(DRAG&&DRAG.ghost){ DRAG.ghost.remove(); DRAG.el.style.opacity=''; } DRAG=null; });
document.addEventListener('dragstart',e=>e.preventDefault());   // no native image drag
document.addEventListener('click',e=>{ if(SUPPRESS_CLICK){ e.stopPropagation(); e.preventDefault(); } },true);

// hover preview of face-up cards
const PV=$('#prev'), PVI=PV.querySelector('img');
let pvId=null;
function hidePrev(){ PV.style.display='none'; pvId=null; }
document.addEventListener('mousemove',e=>{
  const tc=e.target.closest&&e.target.closest('.tc[data-id],.cref[data-id],#tokGrid img[data-id]');
  if(!tc||(DRAG&&DRAG.moved)){ if(pvId) hidePrev(); return; }
  if(tc.dataset.id!==pvId){ pvId=tc.dataset.id; PVI.src=thumb(pvId,300); PV.style.display='block';
    PV.classList.toggle('side',isSideways(pvId)); }
  const side=PV.classList.contains('side');
  const W=side?300*88/63.5:300, H=side?300:300*88/63.5;
  let x=e.clientX+18, y=e.clientY-H/2;
  if(x+W>innerWidth-6) x=e.clientX-W-18;
  y=Math.max(6,Math.min(y,innerHeight-H-6));
  PV.style.left=x+'px'; PV.style.top=y+'px';
},{passive:true});

// header controls
$('#nextTurn').onclick=()=>act(()=>{
  S.active=1-S.active; if(S.active===0) S.turn++;
  refresh(S.active);
  log(null,'<b>'+esc(S.players[S.active].name)+'</b>’s turn');
});
function refresh(p){
  let n=0; Object.values(S.players[p].zones).forEach(a=>a.forEach(c=>{ n+=returnDon(p,c); }));
  untapAll(p);
  if(n) log(p,n+' attached DON!! returned');
}
function untapAll(p){ Object.values(S.players[p].zones).forEach(a=>a.forEach(c=>c.tapped=false)); }
$('#untapAll').onclick=()=>act(()=>{ refresh(S.active); log(S.active,'untapped everything'); });
// ---------------------------------------------------------------- tokens
// one entry per token name (several printings of Gold / Sprite exist)
const tokenCards=()=>{ const seen=new Set();
  return Object.values(CARDS).filter(c=>/^token/i.test(c.cat||''))
    .sort((a,b)=>String(a.name).localeCompare(String(b.name))||String(a.id).localeCompare(String(b.id)))
    .filter(c=>!seen.has(c.name)&&seen.add(c.name)); };
function openTokens(){
  hidePrev();
  const st=L.setup||{};
  $('#tokPlayer').innerHTML=S.players.map((P,i)=>'<option value="'+i+'"'+(i===S.active?' selected':'')+'>'+esc(P.name)+'</option>').join('');
  const zs=L.zones.filter(z=>z.type!=='pile'&&!z.offtable&&!z.don&&!z.diceOnly);
  const def=st.tokens_to||st.play||zs[0].code;
  $('#tokZone').innerHTML=zs.map(z=>'<option value="'+z.code+'"'+(z.code===def?' selected':'')+'>'+esc(z.label)+'</option>').join('');
  $('#tokSearch').value=''; renderTokens();
  $('#tokModal').classList.add('on'); $('#tokSearch').focus();
}
function renderTokens(){
  const q=$('#tokSearch').value.trim().toLowerCase();
  const list=tokenCards().filter(c=>!q||(c.name+' '+c.cat+' '+(c.effect||'')).toLowerCase().includes(q));
  $('#tokGrid').innerHTML=list.map(c=>'<div class="tok" data-tok="'+esc(c.id)+'"><img loading="lazy" src="'
    +thumb(c.id,220)+'" data-id="'+esc(c.id)+'">'+esc(c.name)+'<br><span style="color:#7c8698">'
    +esc(c.cat)+'</span></div>').join('')||'<div class="hint">No tokens match.</div>';
}
$('#spawnBtn').onclick=openTokens;
$('#tokClose').onclick=()=>$('#tokModal').classList.remove('on');
$('#tokModal').addEventListener('click',e=>{
  if(e.target.id==='tokModal'){ $('#tokModal').classList.remove('on'); return; }
  const t=e.target.closest('[data-tok]'); if(!t) return;
  const p=+$('#tokPlayer').value, z=$('#tokZone').value, n=Math.max(1,Math.min(20,+$('#tokCount').value||1));
  act(()=>{ for(let i=0;i<n;i++){ const c=inst(t.dataset.tok); c.token=true; S.players[p].zones[z].push(c); }
    log(p,'spawned '+(n>1?n+'\u00d7 ':'')+cref({id:t.dataset.tok})+' in '+esc(zlabel(z))); });
  $('#tokModal').classList.remove('on');
});
$('#tokSearch').addEventListener('input',renderTokens);
$('#coin').onclick=()=>act(()=>{ const r=Math.random()<.5?'heads':'tails'; log(null,'coin: <b>'+r+'</b>'); toast('Coin: '+r); });
$('#die').onclick=()=>act(()=>{ const r=1+Math.floor(Math.random()*6); log(null,'d6: <b>'+r+'</b>'); toast('d6: '+r); });
$('#undo').onclick=undo;
$('#newGame').onclick=()=>{ if(!confirm('Clear the table and start over?')) return;
  const keep=S.players.map(P=>({name:P.name,deck:P.deck,handSize:P.handSize}));
  act(()=>{ S=newState(); keep.forEach((k,i)=>Object.assign(S.players[i],k)); log(null,'new game'); }); };
$('#layoutSel').onchange=e=>{
  const nl=layouts().find(x=>x.name===e.target.value); if(!nl) return;
  if(!confirm('Switching layout clears the table'+(ONLINE?' for both players':'')+'. Continue?')){ e.target.value=L.name; return; }
  const keep=S.players.map(P=>({name:P.name,deck:P.deck,handSize:P.handSize}));
  act(()=>{ L=nl; S=newState(); keep.forEach((k,i)=>Object.assign(S.players[i],k)); log(null,'layout: '+esc(L.name)); });
};
$('#viewSel').onchange=render;
$('#sizeSel').onchange=render;
$('#drawerClose').onclick=closeDrawer;
$('#drawerShuffle').onclick=()=>{ const d=DRAWER; closeDrawer();
  if(d) act(()=>{ shuffle(S.players[d.p].zones[d.z]); log(d.p,'shuffled '+esc(zlabel(d.z))); }); };
// cards dragged out of the drawer land like any other; double-click takes one to hand
$('#drawer').addEventListener('dblclick',e=>{
  const tc=e.target.closest('.tc'); if(!tc||!DRAWER) return;
  act(()=>move(+tc.dataset.u,DRAWER.p,'hand','top'));
});

__PICKER_JS__
(async()=>{
  const d=await (await fetch(api('/api/cards'))).json();
  GAME=d.game||GAME; RULES=d.rules;
  d.cards.forEach(c=>CARDS[c.id]=c);
  GINFO=(d.games||[]).find(g=>g.code===GAME)||null;
  const q=GAME?('?game='+encodeURIComponent(GAME)):'';
  $('#navDeck').href='/'+q; $('#navViewer').href='/viewer'+q; $('#navTable').href='/table'+q; $('#navGuide').href='/guide'+q;
  buildGamePicker(d.games, GAME, c=>'/table?game='+encodeURIComponent(c));
  try{ const w=await (await fetch('/api/room/whoami')).json(); IS_GUEST=!!w.guest; }catch(e){}
  if(IS_GUEST){ ['#navDeck','#navViewer','#hostBtn','#gamePick'].forEach(s=>{ const el=$(s); if(el) el.style.display='none'; }); }
  loadUploaded();
  await refreshDecks();
  if(!Object.values(CARDS).some(c=>/^token/i.test(c.cat||''))) $('#spawnBtn').style.display='none';
  const st0=JSON.parse(localStorage.getItem('pdb-table-'+GAME)||'null');
  L=layouts().find(x=>st0&&x.name===st0.layout)||layouts()[0];
  const saved=load();
  $('#layoutSel').innerHTML=layouts().map(x=>'<option>'+esc(x.name)+'</option>').join('');
  L=layouts().find(x=>saved&&x.name===saved.layout)||layouts()[0];
  $('#layoutSel').value=L.name;
  S=saved||newState();
  S.uid=Math.max(S.uid||1, uidSeq);
  render();
  const room=new URLSearchParams(location.search).get('room');
  if(room) await joinRoom(room.toUpperCase());
  else if(IS_GUEST) showHost('<b>No game here yet</b><p>Ask the host for the full link to their game (it ends in &room=…).</p>');
})();
</script></body></html>
"""

HTML = (HTML.replace("__PICKER_CSS__", ui_common.PICKER_CSS)
        .replace("__PICKER_HTML__", ui_common.PICKER_HTML)
        .replace("__PICKER_JS__", ui_common.PICKER_JS)
        .replace("__LAYOUTS__", json.dumps(LAYOUTS))
        .replace("__GENERIC__", json.dumps(GENERIC)))
