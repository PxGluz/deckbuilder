#!/usr/bin/env python3
"""
The game picker shared by every page.

It sits where the page title used to be, top-left. A native <select> cannot
show images, so this is a small custom dropdown: a button showing the current
game, and a menu of the rest.

Each game draws as a chip with its short mark in its accent colour. That chip
is generated here, not bundled artwork -- drop logos/<code>.png to use a real
logo instead and it is picked up automatically.
"""

PICKER_CSS = """
.pager{display:flex;gap:6px;align-items:center;justify-content:center;flex-wrap:wrap;
  padding:8px 14px;color:#7c8698;font-size:13px}
.pager button{padding:3px 10px}
.pager button:disabled{opacity:.35;cursor:default}
.pager input{width:62px;padding:3px 6px;text-align:center}
.gp{position:relative;margin:0 6px 0 0}
.gp-btn{display:flex;align-items:center;gap:8px;background:#232833;
  border:1px solid #333a47;border-radius:8px;padding:5px 9px 5px 6px;cursor:pointer}
.gp-btn:hover{background:#2c3342;border-color:#3d4557}
.gp-btn .gp-name{font-weight:600;font-size:13px;white-space:nowrap}
.gp-caret{color:#7c8698;font-size:10px;margin-left:1px}
.gp-mark{width:26px;height:26px;border-radius:6px;display:flex;flex:0 0 auto;
  align-items:center;justify-content:center;font-size:11px;font-weight:800;
  letter-spacing:.3px;color:#13151a;object-fit:contain;background:#444}
.gp-menu{display:none;position:absolute;left:0;top:calc(100% + 6px);z-index:40;
  background:#1b1e24;border:1px solid #2a2f38;border-radius:10px;padding:5px;
  box-shadow:0 10px 30px #000b;min-width:210px}
.gp.open .gp-menu{display:block}
.gp-menu button{display:flex;align-items:center;gap:9px;width:100%;
  background:none;border:0;border-radius:7px;padding:7px;cursor:pointer;
  color:#e6e8ec;font-size:13px;text-align:left}
.gp-menu button:hover{background:#232833}
.gp-menu button.on{background:#2f6feb;font-weight:600}
.gp-menu .sub{color:#7c8698;font-size:11px;margin-left:auto;padding-left:10px}
.gp-menu button.on .sub{color:#dbe6ff}
"""

PICKER_HTML = """<div class="gp" id="gamePick">
  <button class="gp-btn" id="gpBtn" aria-haspopup="true" aria-expanded="false">
    <span class="gp-mark" id="gpMark">--</span>
    <span class="gp-name" id="gpName">Loading...</span>
    <span class="gp-caret">&#9662;</span>
  </button>
  <div class="gp-menu" id="gpMenu"></div>
</div>"""

# hrefFor(code) decides where picking a game navigates; each page supplies it.
# applyFilterLabels renames the shared filter slots to the game's own terms
# (Riftbound's "cost" is Energy, its "colour" is Domain, ...).
PICKER_JS = """
// ---- shared pager: the gallery shows one page of cards at a time ----
// pagerHtml draws the bar; wirePager hooks clicks/typing on any number of
// bars to go(page) with a 0-based page number.
function pagerHtml(page,total,size){
  if(total<=size) return total?`<span>${total} card${total===1?'':'s'}</span>`:'';
  const n=Math.ceil(total/size), a=page*size+1, b=Math.min(total,(page+1)*size);
  const dis=c=>c?'':' disabled';
  return `<button data-pg="0"${dis(page>0)} title="First page">&laquo;</button>`
    +`<button data-pg="${page-1}"${dis(page>0)}>&lsaquo; Prev</button>`
    +`<span>Page <input type="number" class="pgnum" min="1" max="${n}" value="${page+1}"> of ${n}</span>`
    +`<button data-pg="${page+1}"${dis(page<n-1)}>Next &rsaquo;</button>`
    +`<button data-pg="${n-1}"${dis(page<n-1)} title="Last page">&raquo;</button>`
    +`<span>&middot; cards ${a}&ndash;${b} of ${total}</span>`;
}
function wirePager(els,go){
  els.forEach(el=>{
    el.addEventListener('click',e=>{
      const b=e.target.closest('button[data-pg]'); if(b&&!b.disabled) go(+b.dataset.pg); });
    el.addEventListener('change',e=>{
      if(e.target.classList.contains('pgnum')) go((+e.target.value||1)-1); });
  });
}
const FILTER_SLOTS={'#fColor':'color','#fCat':'cat','#fAttr':'attr','#fRar':'rarity',
  '#fCost':'cost','#fCtr':'counter','#fRam':'ram','#fType':'type',
  '#fPmin':['power',' min'],'#fPmax':['power',' max']};
function applyFilterLabels(labels){
  labels=labels||{};
  Object.entries(FILTER_SLOTS).forEach(([sel,k])=>{
    const el=document.querySelector(sel); if(!el) return;
    const lab=el.closest('.f')&&el.closest('.f').querySelector('label'); if(!lab) return;
    if(lab.dataset.dflt===undefined) lab.dataset.dflt=lab.textContent;
    const key=Array.isArray(k)?k[0]:k, suf=Array.isArray(k)?k[1]:'';
    lab.textContent=labels[key]?labels[key]+suf:lab.dataset.dflt;
  });
}
function gpMark(g){
  return g.hasLogo
    ? `<img class="gp-mark" src="/logo/${encodeURIComponent(g.code)}" alt="">`
    : `<span class="gp-mark" style="background:${g.accent||'#444'}">${esc(g.short||'?')}</span>`;
}
function buildGamePicker(list, current, hrefFor){
  list = list || [];
  const cur = list.find(g=>g.code===current) || list[0];
  if(!cur){ document.querySelector('#gamePick').style.display='none'; return; }
  document.querySelector('#gpBtn').innerHTML =
    gpMark(cur)+`<span class="gp-name">${esc(cur.name)}</span>`
    +(list.length>1?'<span class="gp-caret">&#9662;</span>':'');
  document.querySelector('#gpMenu').innerHTML = list.map(g=>
    `<button data-game="${esc(g.code)}" class="${g.code===current?'on':''}">`
    +gpMark(g)+`<span>${esc(g.name)}</span>`
    +(g.cards!=null?`<span class="sub">${g.cards}</span>`:'')+`</button>`).join('');
  const wrap=document.querySelector('#gamePick');
  if(list.length<2){ document.querySelector('#gpBtn').style.cursor='default'; return; }
  document.querySelector('#gpBtn').onclick=e=>{
    e.stopPropagation();
    wrap.classList.toggle('open');
    document.querySelector('#gpBtn').setAttribute('aria-expanded',
      wrap.classList.contains('open'));
  };
  document.querySelector('#gpMenu').onclick=e=>{
    const b=e.target.closest('button[data-game]');
    if(b) location.href=hrefFor(b.dataset.game);
  };
  document.addEventListener('click',()=>wrap.classList.remove('open'));
  document.addEventListener('keydown',e=>{
    if(e.key==='Escape') wrap.classList.remove('open');
  });
}
"""
