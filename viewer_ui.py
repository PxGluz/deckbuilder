#!/usr/bin/env python3
"""
Card viewer -- served at /viewer by deckbuilder.py.

A read-only browser over the same library: every filter the deck builder has,
but no leader requirement, no colour lock and no 50-card limit, so the whole
collection stays visible. Clicking a card opens its details rather than adding
it to anything.

Reuses /api/cards and /thumb, so there is no extra server state.
"""
import ui_common


def handle_get(h, path):
    if path == "/viewer":
        h._send(200, HTML, "text/html; charset=utf-8")
        return True
    return False


HTML = r"""<!doctype html>
<html><head><meta charset="utf-8"><title>Card Viewer</title>
<style>
*{box-sizing:border-box}
body{margin:0;font:14px/1.45 system-ui,Segoe UI,sans-serif;background:#14161a;color:#e6e8ec}
header{display:flex;gap:9px;align-items:center;padding:10px 14px;background:#1b1e24;
  border-bottom:1px solid #2a2f38;position:sticky;top:0;z-index:6;flex-wrap:wrap}
h1{font-size:15px;margin:0 8px 0 0;font-weight:600}
a.nav{color:#aab2c0;text-decoration:none;padding:5px 10px;border-radius:6px;border:1px solid transparent}
a.nav:hover{background:#232833}a.nav.on{background:#2f6feb;color:#fff;font-weight:600}
input,select,button{font:inherit;color:inherit;background:#232833;border:1px solid #333a47;
  border-radius:6px;padding:6px 9px}
button{cursor:pointer}button:hover{background:#2c3342}
#fltBtn.active{background:#2f6feb;border-color:#2f6feb;font-weight:600}
#filters{display:none;gap:8px;padding:9px 14px;background:#181b21;
  border-bottom:1px solid #2a2f38;flex-wrap:wrap;align-items:flex-end;
  position:sticky;top:53px;z-index:5}
#filters.on{display:flex}
#filters .f{display:flex;flex-direction:column;gap:3px}
#filters label{font-size:11px;color:#7c8698}
#filters select,#filters input{padding:4px 7px;font-size:13px}
main{display:grid;grid-template-columns:1fr 390px;align-items:start}
#grid{padding:14px;display:grid;gap:12px}
.c{position:relative;border-radius:8px;overflow:hidden;background:#1b1e24;
  border:1px solid #2a2f38;cursor:pointer;transition:.12s}
.c:hover{border-color:#2f6feb;transform:translateY(-2px)}
.c.sel{border-color:#2f6feb;box-shadow:0 0 0 2px #2f6feb66}
.c img{width:100%;display:block;aspect-ratio:63.5/88;object-fit:cover;background:#0d0f12}
.c .nm{padding:5px 7px;font-size:11px;color:#aab2c0;white-space:nowrap;
  overflow:hidden;text-overflow:ellipsis}
aside{position:sticky;top:53px;height:calc(100vh - 53px);overflow:auto;
  background:#1b1e24;border-left:1px solid #2a2f38;padding:14px}
#big{width:100%;border-radius:10px;box-shadow:0 6px 22px #0008;display:block;
  background:#0d0f12;aspect-ratio:63.5/88;object-fit:contain}
#dName{font-size:17px;font-weight:600;margin:11px 0 2px}
#dSub{color:#7c8698;font-size:12px;margin-bottom:10px}
table.meta{width:100%;border-collapse:collapse;font-size:13px;margin-bottom:11px}
table.meta td{padding:4px 0;border-bottom:1px solid #232833;vertical-align:top}
table.meta td:first-child{color:#7c8698;width:38%}
.eff{background:#181b21;border:1px solid #2a2f38;border-radius:8px;padding:10px;
  font-size:13px;white-space:pre-wrap;line-height:1.5}
.swatch{display:inline-block;width:10px;height:10px;border-radius:50%;
  margin-right:4px;vertical-align:-1px;box-shadow:0 0 0 1px #0006}
.hint{color:#7c8698;font-size:13px}
.stat{color:#7c8698;font-size:12px}
.pill{display:inline-block;background:#232833;border:1px solid #333a47;border-radius:20px;
  padding:1px 9px;font-size:11px;margin:0 4px 4px 0;color:#cfd6e2}
__PICKER_CSS__
</style></head><body>
<header>
  __PICKER_HTML__
  <a class="nav" id="navDeck" href="/">Deck Builder</a><a class="nav" id="navMaker" href="/maker">Card Maker</a>
  <a class="nav on" id="navViewer" href="/viewer">Viewer</a><a class="nav" id="navTable" href="/table">Table</a><a class="nav" id="navGuide" href="/guide">Help</a>
  <input id="q" placeholder="Search name, code, type, effect..." style="width:230px">
  <select id="setSel" style="width:130px"><option value="">All sets</option></select>
  <button id="fltBtn">Filters</button>
  <select id="sortSel" title="sort order">
    <option value="code">Card number</option>
    <option value="name">Name</option>
    <option value="cost">Cost &uarr;</option>
    <option value="cost-">Cost &darr;</option>
    <option value="power">Power &uarr;</option>
    <option value="power-">Power &darr;</option>
  </select>
  <select id="sizeSel" title="card size">
    <option value="110">Small</option>
    <option value="150" selected>Medium</option>
    <option value="210">Large</option>
  </select>
  <span class="stat" id="stat"></span>
</header>
<div id="filters">
  <div class="f"><label>Colour</label><select id="fColor"></select></div>
  <div class="f"><label>Category</label><select id="fCat"></select></div>
  <div class="f"><label>Attribute</label><select id="fAttr"></select></div>
  <div class="f"><label>Rarity</label><select id="fRar"></select></div>
  <div class="f"><label>Cost</label><select id="fCost"></select></div>
  <div class="f"><label>Counter</label><select id="fCtr"></select></div>
  <div class="f"><label>RAM</label><select id="fRam"></select></div>
  <div class="f"><label>Type</label><select id="fType" style="max-width:170px"></select></div>
  <div class="f"><label>Power min</label><input id="fPmin" type="number" step="1000" style="width:92px"></div>
  <div class="f"><label>Power max</label><input id="fPmax" type="number" step="1000" style="width:92px"></div>
  <div class="f"><label>&nbsp;</label><button id="fClear">Clear</button></div>
</div>
<main>
  <div><div id="pagerTop" class="pager"></div><div id="grid"></div>
    <div id="pagerBot" class="pager"></div></div>
  <aside id="detail"><div class="hint">Click a card to see its details.
    Use &larr; and &rarr; to step through the results.</div></aside>
</main>
<script>
let CARDS=[], VIS=[], SEL=-1, qTimer=null;
const $=s=>document.querySelector(s);
let GAME=new URLSearchParams(location.search).get('game')||'';
let GQ='';
const api=p=>p+(GAME?((p.includes('?')?'&':'?')+'game='+encodeURIComponent(GAME)):'');
const thumb=(id,w)=>'/thumb/'+encodeURI(id)+'?w='+(w||220)+GQ;
const esc=s=>String(s==null?'':s).replace(/[&<>"]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));
const COLOR_HEX={Red:'#d94141',Green:'#2f9e50',Blue:'#3a76d8',
                 Purple:'#9b55c9',Black:'#4a4a52',Yellow:'#d9b53a'};
const fv=id=>{const e=$(id);return e?e.value:''};
let LABELS={};                          // the game's names for shared fields
const LB=(k,d)=>LABELS[k]||d;

function activeCount(){
  return ['#fColor','#fCat','#fAttr','#fRar','#fCost','#fCtr','#fRam','#fType','#fPmin','#fPmax']
    .filter(id=>fv(id)!=='').length;
}
function filtered(){
  const f=$('#q').value.trim().toLowerCase(), set=fv('#setSel');
  const col=fv('#fColor'), cat=fv('#fCat'), att=fv('#fAttr'), rar=fv('#fRar');
  const cost=fv('#fCost'), ctr=fv('#fCtr'), typ=fv('#fType'), ram=fv('#fRam');
  const pmin=fv('#fPmin')===''?null:+fv('#fPmin');
  const pmax=fv('#fPmax')===''?null:+fv('#fPmax');
  let out=CARDS.filter(c=>{
    if(set && c.set!==set) return false;
    if(col && !(c.colors||[]).includes(col)) return false;
    if(cat && c.cat!==cat) return false;
    if(att && !(c.attrs||[]).includes(att)) return false;
    if(rar && c.rarity!==rar) return false;
    if(typ && !(c.types||[]).includes(typ)) return false;
    if(cost!==''){ if(cost==='none'){ if(c.cost!=null) return false; }
                   else if(c.cost!==+cost) return false; }
    if(ctr!==''){ if(ctr==='none'){ if(c.counter!=null) return false; }
                  else if(c.counter!==+ctr) return false; }
    if(ram!=='' && c.ram!==+ram) return false;
    if(pmin!=null && !(c.power!=null && c.power>=pmin)) return false;
    if(pmax!=null && !(c.power!=null && c.power<=pmax)) return false;
    if(!f) return true;
    return (c.name||'').toLowerCase().includes(f)
        || c.id.toLowerCase().includes(f)
        || (c.code||'').toLowerCase().includes(f)
        || (c.types||[]).some(t=>t.toLowerCase().includes(f))
        || (c.effect||'').toLowerCase().includes(f);
  });
  const s=fv('#sortSel'), desc=s.endsWith('-'), key=desc?s.slice(0,-1):s;
  const nul=desc?-Infinity:Infinity;          // missing values sort last either way
  out.sort((a,b)=>{
    let r;
    if(key==='name') r=(a.name||'').localeCompare(b.name||'');
    else if(key==='code') r=(a.code||a.id).localeCompare(b.code||b.id);
    else r=((a[key]==null?nul:a[key])-(b[key]==null?nul:b[key]));
    if(r===0) r=(a.code||a.id).localeCompare(b.code||b.id);
    return desc?-r:r;
  });
  return out;
}

// one page of PAGE_SIZE cards at a time; data-i stays the index into VIS so
// the arrow keys can step across page boundaries
const PAGE_SIZE=120;
let PAGE_NO=0;
function render(){
  VIS=filtered();
  PAGE_NO=0;
  const n=activeCount();
  $('#fltBtn').classList.toggle('active',n>0);
  $('#fltBtn').textContent='Filters'+(n?' ('+n+')':'');
  $('#stat').textContent=VIS.length+' of '+CARDS.length+' cards';
  const w=fv('#sizeSel');
  $('#grid').style.gridTemplateColumns='repeat(auto-fill,minmax('+w+'px,1fr))';
  renderPage();
}
function renderPage(){
  const n=Math.max(1,Math.ceil(VIS.length/PAGE_SIZE));
  PAGE_NO=Math.min(Math.max(0,PAGE_NO),n-1);
  const from=PAGE_NO*PAGE_SIZE;
  $('#grid').innerHTML=VIS.slice(from,from+PAGE_SIZE).map((c,k)=>{
    const i=from+k;
    return '<div class="c'+(i===SEL?' sel':'')+'" data-i="'+i+'">'
      +'<img loading="lazy" src="'+thumb(c.id,220)+'">'
      +'<div class="nm" title="'+esc(c.id)+'">'+esc(c.name||c.id)+'</div></div>';
  }).join('') || '<div class="hint">Nothing matches these filters.</div>';
  const ph=pagerHtml(PAGE_NO,VIS.length,PAGE_SIZE);
  $('#pagerTop').innerHTML=ph; $('#pagerBot').innerHTML=ph;
}
function goPage(p){ PAGE_NO=p; renderPage(); window.scrollTo(0,0); }

function show(i){
  if(i<0||i>=VIS.length) return;
  const pg=Math.floor(i/PAGE_SIZE);
  if(pg!==PAGE_NO){ PAGE_NO=pg; SEL=i; renderPage(); }
  SEL=i; const c=VIS[i];
  document.querySelectorAll('#grid .c').forEach(e=>
    e.classList.toggle('sel',+e.dataset.i===i));
  const row=(k,v)=>v==null||v===''||(Array.isArray(v)&&!v.length)?''
    :'<tr><td>'+k+'</td><td>'+v+'</td></tr>';
  const cols=(c.colors||[]).map(x=>'<span class="swatch" style="background:'
    +(COLOR_HEX[x]||'#888')+'"></span>'+esc(x)).join(' &nbsp;');
  const types=(c.types||[]).map(t=>'<span class="pill">'+esc(t)+'</span>').join('');
  $('#detail').innerHTML=
    '<img id="big" src="'+thumb(c.id,600)+'">'
    +'<div id="dName">'+esc(c.name||c.id)+'</div>'
    +'<div id="dSub">'+esc(c.code||'')+(c.cat?' &middot; '+esc(c.cat):'')
      +' &middot; '+esc(c.set)+'</div>'
    +'<table class="meta">'
    +row('Rarity',esc(c.rarity))
    +row(c.life!=null?'Life':LB('cost','Cost'), c.life!=null?c.life:c.cost)
    +row(LB('power','Power'),c.power)
    +row(LB('ram','RAM'),c.ram)
    +row('Counter',c.counter)
    +row(LB('color','Colour'),cols)
    +row(LB('attr','Attribute'),(c.attrs||[]).map(esc).join(' / '))
    +row('Champion',esc(c.champion))
    +row('Block',c.block)
    +'</table>'
    +(types?'<div style="margin-bottom:10px">'+types+'</div>':'')
    +(c.effect?'<div class="eff">'+esc(c.effect)+'</div>'
              :'<div class="hint">No effect text stored for this card.</div>');
  const el=document.querySelector('#grid .c[data-i="'+i+'"]');
  if(el) el.scrollIntoView({block:'nearest'});
}

wirePager([$('#pagerTop'),$('#pagerBot')],goPage);
$('#grid').addEventListener('click',e=>{
  const c=e.target.closest('.c'); if(c) show(+c.dataset.i);});
$('#q').addEventListener('input',()=>{clearTimeout(qTimer);
  qTimer=setTimeout(()=>{SEL=-1;render();},140);});
['#setSel','#sortSel','#sizeSel','#fColor','#fCat','#fAttr','#fRar','#fCost','#fCtr','#fRam','#fType']
  .forEach(id=>$(id).addEventListener('change',()=>{SEL=-1;render();}));
['#fPmin','#fPmax'].forEach(id=>$(id).addEventListener('input',()=>{
  clearTimeout(qTimer); qTimer=setTimeout(()=>{SEL=-1;render();},220);}));
$('#fltBtn').onclick=()=>$('#filters').classList.toggle('on');
$('#fClear').onclick=()=>{
  ['#fColor','#fCat','#fAttr','#fRar','#fCost','#fCtr','#fRam','#fType','#fPmin','#fPmax']
    .forEach(id=>{ if($(id)) $(id).value=''; }); SEL=-1; render();};
document.addEventListener('keydown',e=>{
  if(/^(INPUT|SELECT|TEXTAREA)$/.test(e.target.tagName)) return;
  if(e.key==='ArrowRight'){e.preventDefault();show(SEL<0?0:SEL+1);}
  if(e.key==='ArrowLeft'){e.preventDefault();show(SEL<0?0:SEL-1);}
});

function buildFilters(fc){
  const opt=v=>'<option value="'+esc(v)+'">'+esc(v)+'</option>';
  // hide controls the current game has no values for (One Piece has no RAM,
  // Cyberpunk has no Counter or Attribute) rather than showing empty ones
  const fill=(id,items,any,extra)=>{
    const el=$(id); if(!el) return;
    const box=el.closest('.f');
    const has=(items&&items.length)||!!extra;
    if(box) box.style.display=has?'':'none';
    if(!has){ el.value=''; return; }
    const k=el.value;
    el.innerHTML='<option value="">'+any+'</option>'+(extra||'')+items.map(opt).join('');
    el.value=k;
  };
  fill('#setSel',fc.sets||[],'All sets');
  fill('#fColor',fc.colors||[],'Any');
  fill('#fCat',fc.cats||[],'Any');
  fill('#fAttr',fc.attrs||[],'Any');
  fill('#fRar',fc.rarities||[],'Any');
  fill('#fCost',fc.costs||[],'Any','<option value="none">none</option>');
  fill('#fCtr',fc.counters||[],'Any',
       (fc.counters&&fc.counters.length)?'<option value="none">none</option>':'');
  fill('#fRam',fc.rams||[],'Any');
  fill('#fType',fc.types||[],'Any');
  // Power scales differ per game -- One Piece counts in thousands, Cyberpunk
  // in ones -- so take the step from the data (gcd of the values present)
  // rather than assuming either.
  const ps=(fc.powers||[]).filter(x=>x!=null);
  const gcd=(a,b)=>{ while(b){ const t=b; b=a%b; a=t; } return a; };
  const step=ps.filter(x=>x>0).reduce(gcd,0)||1;
  const lo=ps.length?Math.min.apply(null,ps):0;
  const hi=ps.length?Math.max.apply(null,ps):0;
  ['#fPmin','#fPmax'].forEach(id=>{
    const el=$(id); if(!el) return;
    const box=el.closest('.f'); if(box) box.style.display=ps.length?'':'none';
    el.step=step; el.min=lo; el.max=hi;
    el.placeholder=ps.length?(lo+'-'+hi):'';
  });
}
__PICKER_JS__
(async()=>{
  const d=await (await fetch(api('/api/cards'))).json();
  CARDS=d.cards; GAME=d.game||GAME;
  const R=d.rules||{};
  LABELS=R.labels||{}; Object.assign(COLOR_HEX,R.colorHex||{});
  applyFilterLabels(LABELS);
  document.querySelectorAll('#sortSel option').forEach(o=>{
    const k=o.value.replace('-',''), arrow=o.value.endsWith('-')?' ↓':' ↑';
    if(k==='cost'||k==='power') o.textContent=LB(k,k[0].toUpperCase()+k.slice(1))+arrow;
  });
  GQ=GAME?('&game='+encodeURIComponent(GAME)):'';
  const q=GAME?('?game='+encodeURIComponent(GAME)):'';
  $('#navDeck').href='/'+q; $('#navMaker').href='/maker'+q;
  $('#navViewer').href='/viewer'+q;   // the active tab too
  $('#navTable').href='/table'+q; $('#navGuide').href='/guide'+q;
  if(!d.hasMaker) $('#navMaker').style.display='none';
  buildGamePicker(d.games, GAME, c=>'/viewer?game='+encodeURIComponent(c));
  buildFilters(d.facets||{}); render();
})();
</script></body></html>
"""

# the shared game picker replaces the old page title
HTML = (HTML.replace("__PICKER_CSS__", ui_common.PICKER_CSS)
        .replace("__PICKER_HTML__", ui_common.PICKER_HTML)
        .replace("__PICKER_JS__", ui_common.PICKER_JS))
