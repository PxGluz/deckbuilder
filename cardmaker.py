#!/usr/bin/env python3
"""
Custom card renderer driven by the One Piece TCG template PSDs.

How it works
------------
The templates are toggle-based: ~300 layers organised into mutually exclusive
option groups (frame colour, attribute, cost digit, rarity border, ...) plus a
handful of editable text layers. Rendering a custom card means:

  1. set layer visibility to the chosen options
  2. hide the artwork placeholder  -> leaves a transparent window
  3. hide the text layers we intend to replace
  4. composite  -> an RGBA "frame plate"
  5. at runtime: user art UNDER the plate, fresh text drawn OVER it

Step 4 costs ~15 s, so plates are cached on disk keyed by the option set. Art
and text are composited at runtime (~100 ms), which is why editing the name or
swapping artwork stays instant -- only changing a frame option re-bakes.

Fonts: the templates render with Roboto (free, Apache 2.0). Photoshop lists
MyriadPro in every FontSet but only as a fallback. EurostileCondensedBQ-Bold
is used solely for the fixed CHARACTER/LEADER/EVENT/STAGE logos, which we
never redraw, so it is never needed. Drop Roboto .ttf files in ./fonts for
exact output; otherwise we substitute Arial and say so.
"""
import hashlib
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
TPL_DIR = os.path.join(HERE, "templates")
CACHE_DIR = os.path.join(HERE, "cache")
PLATE_DIR = os.path.join(CACHE_DIR, "plates")
FONT_DIR = os.path.join(HERE, "fonts")
for d in (TPL_DIR, CACHE_DIR, PLATE_DIR, FONT_DIR):
    os.makedirs(d, exist_ok=True)

CANVAS = (1800, 2514)

# Template discovery: ./templates first, then the user's Downloads folder.
TEMPLATE_PATTERNS = {
    "character": ["Template_Character*.psd"],
    "leader": ["Template_Leader*.psd"],
    "event": ["Template_Event*.psd"],
}

# Layers that hold the artwork placeholder, per template. Hiding these opens
# the transparent window that user art shows through.
ART_GROUPS = {
    "character": ["/Card/Picture"],
    "leader": ["/Outer Section/Base", "/Card/Picture"],
    "event": ["/Card/Picture"],
}

# Fixed strings we never redraw (they use the one commercial font).
NEVER_REDRAW = re.compile(r"(Logo|Copyright|BANDAI|NOT FOR SALE|^EN$|^JP$)", re.I)

# Decorative placeholders that ship visible in the PSD but are meaningless on a
# finished card. Hidden unless explicitly turned back on, so "full fidelity"
# stays available without them polluting every default render.
DEFAULT_HIDE = re.compile(r"(Keyword Placeholders|FAQ Page)", re.I)


def find_templates():
    import glob
    found = {}
    downloads = os.path.join(os.path.expanduser("~"), "Downloads")
    for key, pats in TEMPLATE_PATTERNS.items():
        for base in (TPL_DIR, downloads):
            for pat in pats:
                hits = sorted(glob.glob(os.path.join(base, pat)))
                if hits:
                    found[key] = hits[-1]
                    break
            if key in found:
                break
    return found


TEMPLATES = find_templates()


# ------------------------------------------------------------------ schema
def _textinfo(layer):
    d = {}
    try:
        rd = layer.resource_dict
        fonts = []
        for f in rd.get("FontSet", []):
            nm = f.get("Name")
            nm = nm.value if hasattr(nm, "value") else str(nm)
            if "Invis" not in nm:
                fonts.append(nm)
        d["fonts"] = fonts
        ss = layer.engine_dict["StyleRun"]["RunArray"][0]["StyleSheet"]["StyleSheetData"]
        d["size"] = round(float(ss.get("FontSize", 0)), 2)
        fill = ss.get("FillColor")
        if fill:
            v = [round(float(x) * 255) for x in fill["Values"]]
            d["color"] = v[1:] if len(v) == 4 else v      # ARGB -> RGB
        d["tracking"] = float(ss.get("Tracking", 0))
        para = layer.engine_dict["ParagraphRun"]["RunArray"][0]["ParagraphSheet"]["Properties"]
        d["justify"] = int(para.get("Justification", 0))
    except Exception as e:
        d["err"] = type(e).__name__
    try:
        t = layer.transform
        d["origin"] = [round(float(t[4]), 2), round(float(t[5]), 2)]
    except Exception:
        d["origin"] = None
    return d


def _node(layer, path):
    p = f"{path}/{layer.name}"
    n = {"name": layer.name, "path": p, "kind": layer.kind,
         "visible": bool(layer.visible), "bbox": list(layer.bbox)}
    if layer.kind == "type":
        n["text"] = layer.text.rstrip("\r")
        n["editable"] = not bool(NEVER_REDRAW.search(layer.name))
        n.update({"type": _textinfo(layer)})
    if layer.is_group():
        kids = [_node(c, p) for c in layer]
        n["children"] = kids
        vis = [k for k in kids if k["visible"]]
        # a radio set: several interchangeable children, at most one active
        n["radio"] = (len(kids) >= 2 and len(vis) <= 1
                      and all(k["kind"] in ("group", "pixel", "shape") for k in kids))
    return n


def build_schema(key, force=False):
    """Extract the full option tree for one template (cached to JSON)."""
    out = os.path.join(CACHE_DIR, f"schema_{key}.json")
    if os.path.exists(out) and not force:
        with open(out, encoding="utf-8") as f:
            return json.load(f)
    if key not in TEMPLATES:
        raise FileNotFoundError(f"no PSD found for '{key}'")
    from psd_tools import PSDImage
    psd = PSDImage.open(TEMPLATES[key])
    doc = {"key": key, "path": TEMPLATES[key],
           "size": [psd.width, psd.height],
           "layers": [_node(l, "") for l in psd]}
    with open(out, "w", encoding="utf-8") as f:
        json.dump(doc, f, indent=1, ensure_ascii=False)
    return doc


def iter_nodes(doc):
    def walk(ns):
        for n in ns:
            yield n
            yield from walk(n.get("children") or [])
    return walk(doc["layers"])


def text_fields(doc):
    return [n for n in iter_nodes(doc)
            if n["kind"] == "type" and n.get("editable")]


# Fields worth surfacing at the top of the form; everything else is still
# reachable further down, so nothing is hidden from the user.
PRIMARY = re.compile(r"^(Name|Type|Power|Effect Text|Card Number|Life|"
                     r"Trigger Effect|Artist Name)\s*$", re.I)
MULTILINE = re.compile(r"(Effect|Trigger Effect)", re.I)


def parent_visibility(doc, overrides):
    """Effective visibility of each layer's ANCESTOR chain.

    The templates carry parallel 'Characteristics (For Yellow)' /
    '(White Border)' sets, so several layers share a name. Only the set whose
    ancestors are visible may be drawn -- otherwise a single "Name" value
    would be painted two or three times on top of itself.
    """
    out = {}

    def walk(nodes, parent_on):
        for n in nodes:
            out[n["path"]] = parent_on
            on = overrides.get(n["path"], n["visible"])
            if n["path"] not in overrides and DEFAULT_HIDE.search(n["name"]):
                on = False
            walk(n.get("children") or [], parent_on and on)
    walk(doc["layers"], True)
    return out


def ui_schema(key):
    """Compact description of every control the template exposes."""
    doc = build_schema(key)

    def section(n):
        kids = n.get("children") or []
        if n.get("radio"):
            # An option may itself contain further option sets -- e.g.
            # Attribute > Original > {Strike, Slash, ...} or
            # Colored Frames > Red > Normal Frame > {SP, Counterless, Standard}.
            # Carry them so the UI can nest the controls instead of losing them.
            opts = []
            for k in kids:
                if k.get("radio"):
                    # the option is itself a choice set whose members are bare
                    # pixel layers, e.g. Attribute > Original > Strike/Slash/...
                    sub = [section(k)]
                else:
                    sub = [section(c) for c in (k.get("children") or [])
                           if c["kind"] == "group"]
                opts.append({"name": k["name"], "path": k["path"],
                             "on": k["visible"], "children": [s for s in sub if s]})
            return {"kind": "radio", "name": n["name"], "path": n["path"],
                    "options": opts, "on": n["visible"]}
        sub = [section(k) for k in kids
               if k["kind"] == "group" or (k["kind"] != "type" and k.get("children"))]
        sub = [s for s in sub if s]
        return {"kind": "group", "name": n["name"], "path": n["path"],
                "on": n["visible"], "children": sub}

    sections = [section(n) for n in doc["layers"] if n["kind"] == "group"]

    # Collapse same-named duplicates (the parallel Characteristics sets) into
    # one control that writes to every matching layer. render() then draws
    # only whichever copy is actually visible.
    groups = {}
    for t in text_fields(doc):
        label = t["name"].strip()
        g = groups.setdefault(label, {
            "label": label, "paths": [], "default": t.get("text", ""),
            "primary": bool(PRIMARY.match(label)),
            "multiline": bool(MULTILINE.search(label))})
        g["paths"].append(t["path"])
    texts = sorted(groups.values(), key=lambda t: (not t["primary"], t["label"]))
    return {"key": key, "size": doc["size"], "sections": sections, "texts": texts}


# ------------------------------------------------------------------- bake
def plate_key(key, overrides):
    blob = json.dumps({"t": key, "o": sorted(overrides.items())}, sort_keys=True)
    return hashlib.sha1(blob.encode()).hexdigest()[:16]


def plate_path(key, overrides):
    return os.path.join(PLATE_DIR, f"{key}_{plate_key(key, overrides)}.png")


def bake(key, overrides, hide_text=True, progress=None):
    """Composite a frame plate (art window transparent). Cached on disk."""
    out = plate_path(key, overrides)
    if os.path.exists(out):
        return out
    if key not in TEMPLATES:
        raise FileNotFoundError(f"no PSD found for '{key}'")
    from psd_tools import PSDImage
    if progress:
        progress("loading template")
    psd = PSDImage.open(TEMPLATES[key])

    index = {}

    def walk(layer, path=""):
        p = f"{path}/{layer.name}"
        index[p] = layer
        if layer.is_group():
            for c in layer:
                walk(c, p)
    for l in psd:
        walk(l)

    missing = []
    for path, vis in overrides.items():
        if path in index:
            index[path].visible = bool(vis)
        else:
            missing.append(path)

    for g in ART_GROUPS.get(key, []):
        if g in index:
            index[g].visible = False

    for path, layer in index.items():
        if path not in overrides and DEFAULT_HIDE.search(layer.name):
            layer.visible = False

    if hide_text:
        doc = build_schema(key)
        for tf in text_fields(doc):
            if tf["path"] in index and tf["path"] not in overrides:
                index[tf["path"]].visible = False

    if progress:
        progress("compositing (~15s)")
    img = psd.composite(force=True).convert("RGBA")
    img.save(out)
    if missing:
        print(f"  [bake] {len(missing)} unknown layer path(s) ignored", file=sys.stderr)
    return out


# ------------------------------------------------------------------- text
_FALLBACK = {
    "Roboto-Regular": ["Roboto-Regular.ttf", "arial.ttf"],
    "Roboto-Medium": ["Roboto-Medium.ttf", "Roboto-Regular.ttf", "arialbd.ttf"],
    "Roboto-Bold": ["Roboto-Bold.ttf", "arialbd.ttf"],
    "Roboto-Black": ["Roboto-Black.ttf", "arialbd.ttf"],
    # Google Fonts ships the condensed faces as "Roboto_Condensed-*.ttf"
    # (underscore); older bundles use "RobotoCondensed-*.ttf". Accept both so
    # the files work whichever way they were downloaded.
    "RobotoCondensed-Bold": ["RobotoCondensed-Bold.ttf", "Roboto_Condensed-Bold.ttf",
                             "ARIALNB.TTF", "arialbd.ttf"],
    "RobotoCondensed-Black": ["RobotoCondensed-Black.ttf", "Roboto_Condensed-Black.ttf",
                              "ARIALNB.TTF", "arialbd.ttf"],
    "RobotoCondensed-Regular": ["RobotoCondensed-Regular.ttf", "Roboto_Condensed-Regular.ttf",
                                "ARIALN.TTF", "arial.ttf"],
}
_font_cache = {}
_substituted = set()


def load_font(name, size):
    from PIL import ImageFont
    ck = (name, round(size))
    if ck in _font_cache:
        return _font_cache[ck]
    cands = _FALLBACK.get(name, [name + ".ttf", "arial.ttf"])
    win = os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts")
    for c in cands:
        for base in (FONT_DIR, win):
            p = os.path.join(base, c)
            if os.path.exists(p):
                try:
                    f = ImageFont.truetype(p, max(1, round(size)))
                    # Judge by family, not list position: "Roboto_Condensed-*"
                    # and "RobotoCondensed-*" are both the correct face, only a
                    # non-Roboto file (Arial) is a genuine substitution.
                    if not os.path.basename(p).lower().startswith("roboto"):
                        _substituted.add(name)
                    _font_cache[ck] = f
                    return f
                except Exception:
                    pass
    from PIL import ImageFont as IF
    _substituted.add(name)
    f = IF.load_default()
    _font_cache[ck] = f
    return f


def substitutions():
    return sorted(_substituted)


def _wrap(draw, text, font, max_w):
    lines = []
    for para in text.split("\n"):
        if not para:
            lines.append("")
            continue
        words, cur = para.split(" "), ""
        for w in words:
            t = (cur + " " + w).strip()
            if draw.textlength(t, font=font) <= max_w or not cur:
                cur = t
            else:
                lines.append(cur)
                cur = w
        lines.append(cur)
    return lines


def draw_text(img, field, value, scale=1.0):
    """Draw one text field using the metrics extracted from the PSD."""
    from PIL import ImageDraw
    if value is None or value == "":
        return
    ti = field.get("type", {})
    fonts = ti.get("fonts") or ["Roboto-Regular"]
    size = (ti.get("size") or 40) * scale
    font = load_font(fonts[0], size)
    color = tuple(ti.get("color") or (0, 0, 0))
    just = ti.get("justify", 0)
    x0, y0, x1, y1 = [v * scale for v in field["bbox"]]

    d = ImageDraw.Draw(img)
    box_w = max(40.0, (x1 - x0))
    # multi-line fields (effect text) wrap inside a wider box
    wide = field["name"].lower().startswith(("effect", "trigger effect"))
    if wide:
        box_w = (1689 - 137) * scale
        x0 = 137 * scale
    lines = _wrap(d, str(value), font, box_w) if wide else [str(value)]

    lh = size * 1.22
    y = y0
    for ln in lines:
        w = d.textlength(ln, font=font)
        if just == 2:
            x = (x0 + x1) / 2 - w / 2
        elif just == 1:
            x = x1 - w
        else:
            x = x0
        d.text((x, y), ln, font=font, fill=color)
        y += lh


def render(spec, scale=1.0, progress=None):
    """spec: {type, overrides:{path:bool}, texts:{path:str}, art:path}"""
    from PIL import Image
    key = spec["type"]
    doc = build_schema(key)
    plate = bake(key, spec.get("overrides", {}), progress=progress)

    W, H = CANVAS
    if scale != 1.0:
        W, H = round(W * scale), round(H * scale)
    card = Image.new("RGBA", (W, H), (255, 255, 255, 255))

    art = spec.get("art")
    if art and os.path.exists(art):
        a = Image.open(art).convert("RGB")
        card.paste(_cover(a, (W, H)), (0, 0))

    pl = Image.open(plate).convert("RGBA")
    if pl.size != (W, H):
        pl = pl.resize((W, H), Image.LANCZOS)
    card.alpha_composite(pl)

    fields = {f["path"]: f for f in text_fields(doc)}
    vis = parent_visibility(doc, spec.get("overrides", {}))
    for path, val in (spec.get("texts") or {}).items():
        if path in fields and vis.get(path, True):
            draw_text(card, fields[path], val, scale)
    return card.convert("RGB")


def _cover(img, size):
    """Scale-and-crop to fill, preserving aspect."""
    from PIL import Image
    tw, th = size
    iw, ih = img.size
    s = max(tw / iw, th / ih)
    img = img.resize((max(1, round(iw * s)), max(1, round(ih * s))), Image.LANCZOS)
    iw, ih = img.size
    return img.crop(((iw - tw) // 2, (ih - th) // 2,
                     (iw - tw) // 2 + tw, (ih - th) // 2 + th))


# -------------------------------------------------------------------- CLI
if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    s1 = sub.add_parser("templates");
    s2 = sub.add_parser("schema"); s2.add_argument("key"); s2.add_argument("--force", action="store_true")
    s3 = sub.add_parser("render"); s3.add_argument("spec"); s3.add_argument("out")
    s3.add_argument("--scale", type=float, default=1.0)
    a = ap.parse_args()

    if a.cmd == "templates":
        for k, v in TEMPLATES.items():
            print(f"  {k:10s} {v}")
        if not TEMPLATES:
            print("  none found (put the .psd files in ./templates or ~/Downloads)")
    elif a.cmd == "schema":
        d = build_schema(a.key, force=a.force)
        n = list(iter_nodes(d))
        print(f"{a.key}: {len(n)} layers, {sum(1 for x in n if x.get('radio'))} option sets, "
              f"{len(text_fields(d))} editable text fields")
    elif a.cmd == "render":
        spec = json.load(open(a.spec, encoding="utf-8"))
        img = render(spec, scale=a.scale, progress=lambda m: print("  ..." + m))
        img.save(a.out)
        if substitutions():
            print(f"  NOTE: substituted fonts: {substitutions()} (drop Roboto .ttf in ./fonts)")
        print(f"wrote {a.out} {img.size}")
