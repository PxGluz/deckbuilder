#!/usr/bin/env python3
"""
Custom card maker UI -- served at /maker by deckbuilder.py.

Kept in its own module so the (working) deck builder stays untouched; it only
gains a nav link and a two-line route delegation.

Routes
    GET  /maker                     the page
    GET  /api/maker/schema/<key>    every control the template exposes
    GET  /api/maker/arts            images already available to use as artwork
    POST /api/maker/art             raw image upload -> stored server-side
    POST /api/maker/preview         spec -> PNG (downscaled, fast)
    POST /api/maker/save            spec -> full-res PNG written into data/
"""
import io
import json
import os
import re
import ui_common

import cardmaker as cm

HERE = os.path.dirname(os.path.abspath(__file__))
ART_DIR = os.path.join(cm.CACHE_DIR, "art")
os.makedirs(ART_DIR, exist_ok=True)

PREVIEW_SCALE = 0.35


def _root():
    """The Card Maker builds One Piece cards, so it reads and writes that
    game's library (data/onepiece/) rather than the shared data/ parent."""
    try:
        import games
        return games.get("onepiece").data_dir()
    except Exception:
        from deckbuilder import DATA_DIR
        return DATA_DIR


def _safe(name):
    name = os.path.basename(name or "art")
    return re.sub(r"[^A-Za-z0-9._ \-]+", "_", name) or "art"


def _resolve_art(spec):
    """Map the client's art reference onto a real path."""
    a = spec.get("art") or ""
    if not a:
        return None
    if a.startswith("upload:"):
        return os.path.join(ART_DIR, _safe(a[7:]))
    # otherwise a card id from the One Piece library
    root = _root()
    p = os.path.normpath(os.path.join(root, a.replace("/", os.sep)))
    return p if os.path.abspath(p).startswith(os.path.abspath(root)) else None


def handle_get(h, path):
    if path == "/maker":
        h._send(200, HTML, "text/html; charset=utf-8")
        return True

    if path.startswith("/api/maker/schema/"):
        key = path.rsplit("/", 1)[-1]
        if key not in cm.TEMPLATES:
            h._send(404, json.dumps({"error": f"no template for '{key}'"}))
            return True
        s = cm.ui_schema(key)
        s["fontWarning"] = cm.substitutions()
        h._send(200, json.dumps(s))
        return True

    if path == "/api/maker/templates":
        h._send(200, json.dumps({"templates": sorted(cm.TEMPLATES.keys())}))
        return True

    if path == "/api/maker/arts":
        import games
        from deckbuilder import scan_cards
        ups = [f"upload:{f}" for f in sorted(os.listdir(ART_DIR))
               if os.path.splitext(f)[1].lower() in
               (".png", ".jpg", ".jpeg", ".webp", ".bmp")]
        h._send(200, json.dumps({"data": [c["id"] for c in scan_cards(games.get("onepiece"))],
                                 "uploads": ups}))
        return True
    return False


def handle_post(h, path, raw):
    if path == "/api/maker/art":
        fn = _safe(h.headers.get("X-Filename", "art.png"))
        with open(os.path.join(ART_DIR, fn), "wb") as f:
            f.write(raw)
        h._send(200, json.dumps({"ok": True, "ref": f"upload:{fn}"}))
        return True

    if path in ("/api/maker/preview", "/api/maker/save"):
        try:
            spec = json.loads(raw or b"{}")
        except Exception:
            h._send(400, json.dumps({"error": "bad json"}))
            return True
        spec = dict(spec)
        spec["art"] = _resolve_art(spec)
        try:
            if path.endswith("preview"):
                img = cm.render(spec, scale=PREVIEW_SCALE)
                buf = io.BytesIO()
                img.save(buf, "PNG")
                h._send(200, buf.getvalue(), "image/png")
            else:
                import games
                name = _safe(spec.get("saveName") or "custom-card")
                if not name.lower().endswith(".png"):
                    name += ".png"
                # custom cards get their own folder, kept apart from the
                # scraped sets so they can be filtered/hidden independently
                folder = os.path.join(_root(), games.CUSTOM_SET)
                os.makedirs(folder, exist_ok=True)
                out = os.path.join(folder, name)
                cm.render(spec, scale=1.0).save(out)
                h._send(200, json.dumps(
                    {"ok": True, "file": f"{games.CUSTOM_SET}/{name}"}))
        except Exception as exc:
            h._send(400, json.dumps({"error": f"{type(exc).__name__}: {exc}"}))
        return True
    return False


HTML = r"""<!doctype html>
<html><head><meta charset="utf-8"><title>Custom Card Maker</title>
<style>
*{box-sizing:border-box}
body{margin:0;font:14px/1.45 system-ui,Segoe UI,sans-serif;background:#14161a;color:#e6e8ec}
header{display:flex;gap:10px;align-items:center;padding:10px 14px;background:#1b1e24;
  border-bottom:1px solid #2a2f38;position:sticky;top:0;z-index:5;flex-wrap:wrap}
h1{font-size:15px;margin:0 8px 0 0;font-weight:600}
a.nav{color:#aab2c0;text-decoration:none;padding:5px 10px;border-radius:6px;border:1px solid transparent}
a.nav:hover{background:#232833}a.nav.on{background:#2f6feb;color:#fff;font-weight:600}
input,select,button,textarea{font:inherit;color:inherit;background:#232833;
  border:1px solid #333a47;border-radius:6px;padding:6px 9px}
textarea{width:100%;min-height:78px;resize:vertical}
button{cursor:pointer}button:hover{background:#2c3342}
button.primary{background:#2f6feb;border-color:#2f6feb;font-weight:600}
button:disabled{opacity:.5;cursor:default}
main{display:grid;grid-template-columns:1fr 480px;gap:0;align-items:start}
#form{padding:14px;max-height:calc(100vh - 53px);overflow:auto}
aside{position:sticky;top:53px;padding:14px;border-left:1px solid #2a2f38;background:#1b1e24;
  height:calc(100vh - 53px);overflow:auto}
.fld{margin:0 0 10px}
.fld label{display:block;font-size:12px;color:#aab2c0;margin-bottom:3px}
.fld input,.fld select{width:100%}
.row2{display:grid;grid-template-columns:1fr 1fr;gap:10px}
details{border:1px solid #2a2f38;border-radius:8px;margin:10px 0;background:#181b21}
summary{cursor:pointer;padding:8px 10px;font-weight:600;font-size:13px;color:#cfd6e2}
details .body{padding:10px;border-top:1px solid #2a2f38}
.sec{margin:0 0 8px;padding-left:10px;border-left:2px solid #2a2f38}
.chk{display:flex;align-items:center;gap:7px;font-size:13px;color:#cfd6e2;margin:5px 0}
#prev{width:100%;border-radius:10px;box-shadow:0 4px 18px #0007;background:#0d0f12;display:block}
.warn{background:#3a2c12;border:1px solid #6b4f16;color:#f0d79a;padding:8px 10px;
  border-radius:6px;font-size:12px;margin-bottom:10px}
.status{font-size:12px;color:#7c8698;margin:8px 0;min-height:16px}
.bar{display:flex;gap:8px;margin-top:10px}
__PICKER_CSS__
</style></head><body>
<header>
  __PICKER_HTML__
  <a class="nav" href="/?game=onepiece">Deck Builder</a><a class="nav on" href="/maker">Card Maker</a><a class="nav" href="/viewer?game=onepiece">Viewer</a><a class="nav" href="/table?game=onepiece">Table</a><a class="nav" href="/guide?game=onepiece">Help</a>
  <span style="flex:1"></span>
  <input id="saveName" placeholder="file name" value="my-card" style="width:150px">
  <button class="primary" id="save">Save to data/</button>
</header>
<main>
  <div id="form">
    <div id="fontWarn"></div>
    <div class="row2">
      <div class="fld"><label>Card type</label>
        <select id="ctype"><option value="character">Character</option>
        <option value="leader">Leader</option><option value="event">Event / Stage</option></select></div>
      <div class="fld"><label>Artwork</label>
        <select id="artSel"><option value="">(none)</option></select></div>
    </div>
    <div class="fld"><label>Upload artwork</label><input type="file" id="artUp" accept="image/*"></div>
    <div id="primary"></div>
    <details><summary>More text fields</summary><div class="body" id="secondary"></div></details>
    <div id="opts"></div>
  </div>
  <aside>
    <img id="prev" alt="preview">
    <div class="status" id="status">Loading template...</div>
    <div class="bar"><button id="render" class="primary" style="flex:1">Update preview</button></div>
    <div class="status">Changing a frame option bakes a new plate (~15s, once per
      combination). Text and artwork changes are instant.</div>
  </aside>
</main>
<script>
let SCHEMA=null, OVER={}, TEXTS={}, ART="", busy=false; const OPEN=new Set();
const $=s=>document.querySelector(s);
const esc=s=>String(s).replace(/[&<>"]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));

function radioHTML(sec){
  const cur=(sec.options.find(o=>OVER[o.path]===true)||sec.options.find(o=>o.on)||{}).path||"";
  // an option can hold further option sets (Attribute > Original > Strike/Slash,
  // Colored Frames > Red > Normal Frame > Standard/SP/...): nest them here so
  // nothing the template exposes is unreachable
  const sel=sec.options.find(o=>o.path===cur);
  const nested=(sel&&sel.children&&sel.children.length)
    ? `<div class="sec">${sel.children.map(secHTML).join('')}</div>` : '';
  return `<div class="fld"><label>${esc(sec.name)}</label>
    <select data-radio="${esc(sec.path)}">
      <option value="">(off)</option>
      ${sec.options.map(o=>`<option value="${esc(o.path)}" ${o.path===cur?'selected':''}>${esc(o.name)}</option>`).join('')}
    </select>${nested}</div>`;
}
function secHTML(sec){
  if(sec.kind==='radio') return radioHTML(sec);
  const on = sec.path in OVER ? OVER[sec.path] : sec.on;
  const kids=(sec.children||[]).map(secHTML).join('');
  if(!kids) return `<label class="chk"><input type="checkbox" data-tog="${esc(sec.path)}" ${on?'checked':''}> ${esc(sec.name)}</label>`;
  return `<details data-p="${esc(sec.path)}" ${OPEN.has(sec.path)?'open':''}>
    <summary>${esc(sec.name)}</summary><div class="body">
    <label class="chk"><input type="checkbox" data-tog="${esc(sec.path)}" ${on?'checked':''}> show this group</label>
    <div class="sec">${kids}</div></div></details>`;
}
function renderOpts(){
  document.querySelectorAll('#opts details[data-p]').forEach(d=>{
    if(d.open) OPEN.add(d.dataset.p); else OPEN.delete(d.dataset.p);
  });
  $('#opts').innerHTML=SCHEMA.sections.map(secHTML).join('');
}
function textHTML(t){
  const v=TEXTS[t.paths[0]] ?? "";
  const ctl = t.multiline
    ? `<textarea data-txt='${esc(JSON.stringify(t.paths))}'>${esc(v)}</textarea>`
    : `<input data-txt='${esc(JSON.stringify(t.paths))}' value="${esc(v)}">`;
  return `<div class="fld"><label>${esc(t.label)}</label>${ctl}</div>`;
}

async function loadSchema(key){
  $('#status').textContent='Loading template...';
  const r=await fetch('/api/maker/schema/'+key);
  if(!r.ok){ $('#status').textContent='No PSD found for '+key; return; }
  SCHEMA=await r.json(); OVER={}; TEXTS={};
  SCHEMA.texts.forEach(t=>{ if(t.primary) t.paths.forEach(p=>TEXTS[p]=t.default); });
  $('#primary').innerHTML=SCHEMA.texts.filter(t=>t.primary).map(textHTML).join('');
  $('#secondary').innerHTML=SCHEMA.texts.filter(t=>!t.primary).map(textHTML).join('');
  renderOpts();
  $('#status').textContent='Ready.';
  preview();
}

document.addEventListener('change',async e=>{
  const t=e.target;
  if(t.id==='ctype'){ await loadSchema(t.value); return; }
  if(t.id==='artSel'){ ART=t.value; preview(); return; }
  if(t.id==='artUp'){
    const f=t.files[0]; if(!f) return;
    $('#status').textContent='Uploading artwork...';
    const r=await fetch('/api/maker/art',{method:'POST',headers:{'X-Filename':f.name},body:f});
    const d=await r.json(); ART=d.ref; await loadArts(); $('#artSel').value=ART; preview(); return;
  }
  if(t.dataset.radio){
    const sec=findRadio(SCHEMA.sections,t.dataset.radio);
    sec.options.forEach(o=>OVER[o.path]=(o.path===t.value));
    OVER[sec.path]=!!t.value;
    renderOpts();          // selected option may expose its own sub-options
    preview(); return;
  }
  if(t.dataset.tog){ OVER[t.dataset.tog]=t.checked; preview(); return; }
});
document.addEventListener('input',e=>{
  const t=e.target;
  if(t.dataset.txt){
    JSON.parse(t.dataset.txt).forEach(p=>TEXTS[p]=t.value);
    clearTimeout(window._tt); window._tt=setTimeout(preview,450);
  }
});
function findRadio(secs,path){
  for(const s of secs){
    if(s.path===path&&s.kind==='radio') return s;
    let r=s.children&&findRadio(s.children,path); if(r) return r;
    for(const o of (s.options||[])){ r=o.children&&findRadio(o.children,path); if(r) return r; }
  }
  return null;
}
function spec(){ return {type:$('#ctype').value,overrides:OVER,texts:TEXTS,art:ART}; }

async function preview(){
  if(busy||!SCHEMA) return; busy=true;
  $('#render').disabled=true; $('#status').textContent='Rendering...';
  const t0=performance.now();
  try{
    const r=await fetch('/api/maker/preview',{method:'POST',
      headers:{'Content-Type':'application/json'},body:JSON.stringify(spec())});
    if(!r.ok){ $('#status').textContent='Error: '+(await r.json()).error; }
    else{ const b=await r.blob();
      if(window._u) URL.revokeObjectURL(window._u);
      window._u=URL.createObjectURL(b); $('#prev').src=window._u;
      $('#status').textContent=`Rendered in ${((performance.now()-t0)/1000).toFixed(1)}s`; }
  }catch(err){ $('#status').textContent='Error: '+err; }
  busy=false; $('#render').disabled=false;
}
$('#render').onclick=preview;
$('#save').onclick=async()=>{
  const s=spec(); s.saveName=$('#saveName').value||'custom-card';
  $('#status').textContent='Rendering full resolution...';
  const r=await fetch('/api/maker/save',{method:'POST',
    headers:{'Content-Type':'application/json'},body:JSON.stringify(s)});
  const d=await r.json();
  $('#status').textContent = d.error ? ('Error: '+d.error)
    : `Saved ${d.file} to data/ - it is now available in the Deck Builder.`;
  loadArts();
};
async function loadArts(){
  const d=await (await fetch('/api/maker/arts')).json();
  const cur=$('#artSel').value;
  $('#artSel').innerHTML='<option value="">(none)</option>'
    +d.uploads.map(u=>`<option value="${esc(u)}">${esc(u.slice(7))} (upload)</option>`).join('')
    +d.data.map(u=>`<option value="${esc(u)}">${esc(u)}</option>`).join('');
  $('#artSel').value=cur||ART||'';
}
__PICKER_JS__
(async()=>{
  try{
    const d=await (await fetch('/api/cards?game=onepiece')).json();
    buildGamePicker(d.games,'onepiece',
      c=>c==='onepiece'?'/maker':('/?game='+encodeURIComponent(c)));
  }catch(e){}
  await loadArts();
  await loadSchema('character');
  if(SCHEMA&&SCHEMA.fontWarning&&SCHEMA.fontWarning.length)
    $('#fontWarn').innerHTML=`<div class="warn"><b>Substituted fonts:</b> `
      +esc(SCHEMA.fontWarning.join(', '))+`. Drop the matching Roboto .ttf files in
      <code>fonts/</code> for exact output (Roboto is free, Apache 2.0).</div>`;
})();
</script></body></html>
"""

# the shared game picker replaces the old page title
HTML = (HTML.replace("__PICKER_CSS__", ui_common.PICKER_CSS)
        .replace("__PICKER_HTML__", ui_common.PICKER_HTML)
        .replace("__PICKER_JS__", ui_common.PICKER_JS))
