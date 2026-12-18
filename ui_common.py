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
// ---- guided tour: highlights parts of the real pages with a message box ----
// Runs once on the host's first visit (never through a match link or for a
// tunnel guest), and again from the Help tab (/guide -> ?tour=1). Progress
// lives in localStorage "pdb-tour" so the tour can walk across pages.
const TOUR_STEPS=[
  {page:'/', title:'Welcome!', text:'This short tour shows you around: building a deck, printing it, the Viewer and the Table. Use <b>Next</b> (or the arrow keys). <b>Esc</b> ends it; replay it from the <b>Help</b> tab.'},
  {page:'/', sel:'#gamePick', title:'Pick a game', text:'Shows the current game. Click it to switch between One Piece, Riftbound, Cyberpunk and Magic. Every page follows your choice.'},
  {page:'/', sel:'#gallery', title:'The cards', text:'First you only see the cards that can lead a deck (Leader, Legend or Commander): <b>click one</b> to pick it. Then <b>click</b> any card to add a copy, <b>right-click</b> to remove one.', place:'inside'},
  {page:'/', sel:['#q','#setSel','#fltBtn'], title:'Find cards', text:'Search by name or text, limit to one set, or open <b>Filters</b> for colour, type, cost and more.'},
  {page:'/', sel:'main > aside', title:'Your deck', text:'Your leader and deck list, with <b>+</b> / <b>-</b> buttons. The checks at the top follow the game&#39;s rules; a <b>&#10007;</b> means something still needs fixing.'},
  {page:'/', sel:['#deckName','#deckSel','#save'], title:'Save and load', text:'Name your deck and press <b>Save</b>. Open saved decks from the list next to it.'},
  {page:'/', sel:['label:has(#marks)','#export'], title:'Print proxies', text:'<b>Export PDF</b> makes printable pages of real-size cards, 9 per page. Tick <b>cut marks</b> for cutting guides. Print at 100% / actual size.'},
  {page:'/', sel:'#libBtn', title:'Card library', text:'Missing cards or a new set out? <b>Refresh libraries</b> downloads the latest card images.'},
  {page:'/', sel:'#navViewer', title:'Next: the Viewer', text:'Press <b>Next</b> to go to the Viewer.'},
  {page:'/viewer', sel:'#grid', title:'Viewer', text:'Every card of the game, with no deck rules. Search and filter like in the Deck Builder, then <b>click</b> a card...', place:'inside'},
  {page:'/viewer', sel:'#detail', title:'Card details', text:'...to see it large here with all its details. The arrow keys step through the results.'},
  {page:'/viewer', sel:'#navTable', title:'Next: the Table', text:'Press <b>Next</b> to see where you play.'},
  {page:'/table', sel:'.board:not(.top) .pbar', title:'Start a game', text:'Each player picks a deck here and presses <b>Start</b>: it shuffles, draws the opening hand and sets up life, DON!!, runes or battlefields.'},
  {page:'/table', sel:'.board:not(.top)', title:'Your board', text:'<b>Drag</b> cards between zones. <b>Click</b> the deck to draw, <b>click</b> a card to tap it, <b>right-click</b> anything for more (flip, counters, shuffle...). The table doesn&#39;t enforce rules: play as on a real table.', place:'inside'},
  {page:'/table', sel:['#nextTurn','#undo'], title:'Turns and undo', text:'<b>Next turn</b> passes the turn and untaps the next player&#39;s cards. <b>Undo</b> (Ctrl+Z) takes back a move.'},
  {page:'/table', sel:['h3:has(+ #log)','#log'], title:'Game log', text:'Every move is written here. Hover a card name to see the card.'},
  {page:'/table', sel:['#uploadBtn','#hostBtn'], title:'Play online', text:'<b>Host online game</b> gives you a link for a friend; they only need a browser. <b>Upload deck</b> loads a deck file from anywhere.'},
  {page:'/table', sel:'#navGuide', title:'That&#39;s it!', text:'Replay this tour any time from <b>Help</b>. Have fun!'},
];
const Tour=(()=>{
  let i=-1, guest=false, els=[], timer=0;
  const KEY='pdb-tour';
  const game=()=>new URLSearchParams(location.search).get('game')||'';
  const q=()=>game()?'?game='+encodeURIComponent(game()):'';
  const okStep=s=>!(guest && s.page!=='/table');
  function css(){
    if(document.getElementById('tourCss')) return;
    const st=document.createElement('style'); st.id='tourCss';
    st.textContent='#tourBlock{position:fixed;inset:0;z-index:9000}'
      +'#tourDim{position:fixed;inset:0;z-index:9001;pointer-events:none;width:100vw;height:100vh}'
      +'.tourRing{position:fixed;z-index:9001;border-radius:9px;pointer-events:none;box-shadow:0 0 0 3px #2f6feb,0 0 18px #2f6feb88}'
      +'#tourBox{position:fixed;z-index:9002;width:330px;background:#1b1e24;color:#e6e8ec;border:1px solid #2f6feb;'
      +'border-radius:12px;padding:14px 16px 12px;box-shadow:0 14px 44px #000c;font:14px/1.5 system-ui,Segoe UI,sans-serif;transition:top .25s,left .25s}'
      +'#tourBox h4{margin:0 0 6px;font-size:16px}#tourBox p{margin:0 0 12px;color:#cfd6e2}'
      +'#tourBox .tb{display:flex;align-items:center;gap:6px}#tourBox .tb .n{flex:1;color:#7c8698;font-size:12px}'
      +'#tourBox button{font:inherit;font-size:13px;color:#e6e8ec;background:#232833;border:1px solid #333a47;border-radius:6px;padding:5px 11px;cursor:pointer}'
      +'#tourBox button.p{background:#2f6feb;border-color:#2f6feb;color:#fff;font-weight:600}'
      +'#tourBox button.x{background:none;border:none;color:#7c8698;padding:5px 4px}#tourBox button:disabled{opacity:.35}';
    document.head.appendChild(st);
  }
  function ui(){
    css();
    if(document.getElementById('tourBox')) return;
    document.body.insertAdjacentHTML('beforeend','<div id="tourBlock"></div><svg id="tourDim"><path fill="rgba(5,8,14,.72)" fill-rule="evenodd"></path></svg><div id="tourRings"></div>'
      +'<div id="tourBox"><h4></h4><p></p><div class="tb"><span class="n"></span>'
      +'<button class="x" data-t="end">Skip tour</button><button data-t="back">Back</button>'
      +'<button class="p" data-t="next">Next</button></div></div>');
    document.getElementById('tourBox').onclick=e=>{
      const t=e.target.dataset.t; if(t==='next') go(1); if(t==='back') go(-1); if(t==='end') end(); };
    document.addEventListener('keydown',key,true);
    addEventListener('resize',place); addEventListener('scroll',place,true);
    timer=setInterval(place,400);          // follow pages that shift as they load
  }
  function key(e){
    if(i<0) return;
    if(e.key==='ArrowRight'||e.key==='Enter'){ e.preventDefault(); e.stopPropagation(); go(1); }
    else if(e.key==='ArrowLeft'){ e.preventDefault(); e.stopPropagation(); go(-1); }
    else if(e.key==='Escape'){ e.preventDefault(); e.stopPropagation(); end(); }
  }
  function remove(){
    ['tourBlock','tourDim','tourRings','tourBox'].forEach(id=>{ const el=document.getElementById(id); if(el) el.remove(); });
    document.removeEventListener('keydown',key,true);
    clearInterval(timer);
  }
  function end(){ i=-1; try{ localStorage.removeItem(KEY); }catch(e){} remove(); }
  const visible=el=>{ if(!el) return false; const r=el.getBoundingClientRect(); return r.width>0&&r.height>0; };
  function find(s){
    if(!s.sel) return [];
    return [].concat(s.sel).map(x=>document.querySelector(x)).filter(visible);
  }
  // move by d, crossing to another page when the step lives there
  function go(d){
    let n=i+d;
    while(n>=0 && n<TOUR_STEPS.length && !okStep(TOUR_STEPS[n])) n+=d;
    if(n<0) return;
    if(n>=TOUR_STEPS.length){ end(); return; }
    const s=TOUR_STEPS[n];
    try{ localStorage.setItem(KEY,String(n)); }catch(e){}
    if(s.page!==location.pathname){ location.href=s.page+q(); return; }
    show(n,d);
  }
  function show(n,d){
    i=n; ui();
    const s=TOUR_STEPS[n];
    document.getElementById('tourBox').style.visibility='hidden';   // until this step is ready
    let tries=0;
    (function wait(){
      if(i!==n) return;
      els=find(s);
      // a big area (the card grid) still loading: wait until it has filled in
      const empty=s.place==='inside' && els.length && els[0].getBoundingClientRect().height<120;
      if(s.sel && (!els.length || (empty && tries<30))){
        if(empty){ tries++; setTimeout(wait,100); return; }
        if(++tries<30){ setTimeout(wait,100); return; }
        go(d||1); return;                  // not on this screen: skip it
      }
      const box=document.getElementById('tourBox');
      box.querySelector('h4').innerHTML=s.title;
      box.querySelector('p').innerHTML=s.text;
      const list=TOUR_STEPS.filter(okStep), k=list.indexOf(s);
      box.querySelector('.n').textContent=(k+1)+' / '+list.length;
      box.querySelector('[data-t=back]').disabled=k===0;
      box.querySelector('[data-t=next]').textContent=k===list.length-1?'Finish':'Next';
      if(els.length){
        const r=els[0].getBoundingClientRect();
        if(r.height<innerHeight*0.8 && (r.top<60||r.bottom>innerHeight-10)) els[0].scrollIntoView({block:'center'});
      }
      place();
      box.style.visibility='';
      box.querySelector('[data-t=next]').focus({preventScroll:true});
    })();
  }
  // dim the page with one hole per highlighted element, then put the box
  // next to them (or inside the corner of a big area)
  function place(){
    if(i<0) return;
    const dim=document.querySelector('#tourDim path'), rings=document.getElementById('tourRings'),
          box=document.getElementById('tourBox');
    if(!dim||!box) return;
    const W=innerWidth, H=innerHeight, bw=box.offsetWidth, bh=box.offsetHeight, m=12, p=6;
    const holes=els.map(e=>{ const r=e.getBoundingClientRect();
      const L=Math.max(r.left-p,2), T=Math.max(r.top-p,2);
      return {L, T, R:Math.min(r.right+p,W-2), B:Math.min(r.bottom+p,H-2)}; });
    dim.setAttribute('d','M0 0H'+W+'V'+H+'H0Z'+holes.map(h=>'M'+h.L+' '+h.T+'H'+h.R+'V'+h.B+'H'+h.L+'Z').join(''));
    rings.innerHTML=holes.map(h=>'<div class="tourRing" style="left:'+h.L+'px;top:'+h.T+'px;width:'
      +(h.R-h.L)+'px;height:'+(h.B-h.T)+'px"></div>').join('');
    if(!holes.length){ box.style.left=(W-bw)/2+'px'; box.style.top=(H-bh)/2+'px'; return; }
    const area=h=>(h.R-h.L)*(h.B-h.T);
    let u={L:Math.min(...holes.map(h=>h.L)), T:Math.min(...holes.map(h=>h.T)),
           R:Math.max(...holes.map(h=>h.R)), B:Math.max(...holes.map(h=>h.B))};
    if(area(u)>3*holes.reduce((a,h)=>a+area(h),0)) u=holes[0];   // scattered: follow the first
    const clampX=x=>Math.max(m,Math.min(x,W-bw-m)), clampY=y=>Math.max(m,Math.min(y,H-bh-m));
    const inside=TOUR_STEPS[i].place==='inside';
    let x, y;
    if(!inside && H-u.B>bh+m){ x=clampX(u.L); y=u.B+m; }
    else if(!inside && u.T>bh+m){ x=clampX(u.L); y=u.T-bh-m; }
    else if(!inside && W-u.R>bw+m){ x=u.R+m; y=clampY(u.T); }
    else if(!inside && u.L>bw+m){ x=u.L-bw-m; y=clampY(u.T); }
    else { x=clampX(u.R-bw-24); y=clampY(u.B-bh-24); }
    box.style.left=x+'px'; box.style.top=y+'px';
  }
  async function isGuest(){
    try{ const r=await fetch('/api/room/whoami'); return r.ok?!!(await r.json()).guest:false; }catch(e){ return false; }
  }
  async function init(){
    const P=new URLSearchParams(location.search);
    let saved=null; try{ saved=localStorage.getItem(KEY); }catch(e){}
    if(P.get('tour')){
      guest=await isGuest();
      P.delete('tour'); history.replaceState(null,'',location.pathname+(P.toString()?'?'+P:''));
      try{ localStorage.setItem('pdb-tutorial-seen','1'); }catch(e){}
      i=-1; go(1); return;
    }
    if(saved!=null){
      const n=+saved, s=TOUR_STEPS[n];
      if(s && s.page===location.pathname){ guest=await isGuest(); show(n,1); }
      else end();
      return;
    }
    let seen=true; try{ seen=!!localStorage.getItem('pdb-tutorial-seen'); }catch(e){}
    if(seen || P.get('room')) return;
    if(await isGuest()) return;
    try{ localStorage.setItem('pdb-tutorial-seen','1'); }catch(e){}
    i=-1; go(1);
  }
  if(document.readyState==='loading') document.addEventListener('DOMContentLoaded',init); else init();
  return {start:()=>{ i=-1; go(1); }, end};
})();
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
