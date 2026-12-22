'use strict';
const el = id => document.getElementById(id);
const node = (tag, text, cls='') => {
  const n = document.createElement(tag);
  n.textContent = text; n.className = cls; return n;
};
function field(label, detail, cls='') {
  const n = node('div','');
  n.append(node('b',label,cls),node('small',detail)); return n;
}
let state, loading=false, practice=location.hash==='#practice', version=0;
function clearBoard(){
  state=null;
  el('board').hidden=true;
  el('mode').hidden=true;
  for(const id of ['people','shifts','metrics','shift']) el(id).replaceChildren();
  el('query').value=''; el('filter').value=''; el('gaps').checked=false;
}
function login(){
  clearBoard(); el('logout').hidden=true; el('login').hidden=false; el('notice').textContent='';
}
function coverage(){
  const root=el('shifts'); root.replaceChildren();
  for(const s of state.shifts){
    if(el('gaps').checked && !s.vacant) continue;
    const line=node('div','','entry');
    const count=field(s.vacant ? s.vacant+' open':'Staffed',s.filled+' of '+s.needed+' assigned',s.vacant?'warn':'ok');
    const bar=node('progress',''); bar.max=s.needed; bar.value=s.filled; bar.setAttribute('aria-label',s.name);
    count.append(bar);
    line.append(field(s.name,s.role+' · '+s.slot),field(s.start+' – '+s.end,'Report '+s.report+' · '+s.point),
                field('Coordinator',s.lead),count);
    root.append(line);
  }
  if(!root.children.length) root.append(node('p',state.shifts.length?'All configured shifts are staffed.':'No enabled shifts. Use Duty setup in WhatsApp to set staffing targets.'));
}
function roster(){
  if(!state) return;
  const root=el('people'), q=el('query').value.trim().toLowerCase(), filter=el('filter').value, shift=el('shift').value;
  const digits=q.replace(/\D/g,'').replace(/^0(\d{9})$/,'27$1');
  const labels=new Map(state.shifts.map(s=>[s.id,s.name+' · '+s.start]));
  root.replaceChildren();
  for(const p of state.people){
    const duties=Object.entries(p.duties);
    if(q && !p.name.toLowerCase().includes(q) && q!=='#'+p.id &&
       !(digits && /^[+0-9 ()-]+$/.test(q) && String(p.phone).replace(/\D/g,'').includes(digits))) continue;
    if(filter && filter!==(duties.length?'yes':'no')) continue;
    if(shift && !Object.values(p.duties).includes(shift)) continue;
    const row=node('div','','entry');
    row.append(field(p.name+' · #'+p.id,p.phone),field('Available',p.preferences.slots.join(', ')),
               field('Prefers',p.preferences.roles.join(', ')),
               field(duties.length?'Assigned':'Unassigned',duties.map(([slot,r])=>slot+': '+(labels.get(r)||r)).join(' / '),duties.length?'ok':'warn'));
    root.append(row);
  }
  el('total').textContent=root.children.length+' / '+state.people.length;
  if(!root.children.length) root.append(node('p','No volunteers match this view.'));
}
function render(d){
  state=d; document.body.classList.toggle('test',d.practice);
  el('scope').textContent=d.practice?'Practice · Test data only':'Official · Irene Festival Run';
  el('mode').hidden=!d.testing; el('mode').textContent=d.practice?'View official':'View practice';
  el('logout').hidden=false; el('login').hidden=true; el('board').hidden=false;
  el('window').textContent='Public registration · '+d.registration+(d.opens?' · '+d.opens+' – '+d.closes+' SAST':'');
  el('updated').textContent='Updated '+d.time.slice(11,19)+' SAST';
  el('metrics').replaceChildren(field(d.people.length,'Confirmed volunteers'),field(d.assigned,'Assigned people'),
    field(d.waiting,'Unassigned people'),field(d.filled+' / '+d.required,'Positions filled'),field(d.vacancies,'Open positions',d.vacancies?'warn':'ok'));
  el('note').textContent='One person can cover several positions. '+d.generic+' general assignments excluded from shift targets.';
  const prev=el('shift').value;
  el('shift').replaceChildren(new Option('All shifts',''),...d.shifts.map(s=>new Option(s.name+' · '+s.start,s.id)));
  if(d.shifts.some(s=>s.id===prev)) el('shift').value=prev;
  coverage(); roster();
}
async function refresh(){
  if(loading) return;
  loading=true; const id=version;
  try{
    const res=await fetch('/festival/data?practice='+practice,{cache:'no-store',signal:AbortSignal.timeout(12000)});
    if(id!==version) return;
    if(res.status===401) return login();
    if(res.status===403){clearBoard();el('logout').hidden=false;el('mode').hidden=false;el('mode').textContent='View official';el('notice').textContent='Practice access is unavailable.';return;}
    if(!res.ok) throw Error();
    const data=await res.json();
    if(id===version){render(data);el('notice').textContent='';}
  } catch {if(id===version) el('notice').textContent='Refresh failed. Data may be out of date. Retrying in 15 seconds.';}
  finally {loading=false;}
}
el('auth').onsubmit=async e=>{
  e.preventDefault(); el('error').textContent='';
  try{
    const res=await fetch('/festival/login',{method:'POST',headers:{'X-Festival-Code':el('code').value.trim()}});
    if(!res.ok) throw Error();
    el('code').value=''; await refresh();
  }catch{el('error').textContent='Unable to sign in. Request a fresh code from the bot.';}
};
el('mode').onclick=()=>{if(loading)return;practice=!practice;location.hash=practice?'practice':'';clearBoard();refresh();};
el('logout').onclick=async()=>{
  version++;login();
  try{const res=await fetch('/festival/logout',{method:'POST',headers:{'X-Festival':'1'}});if(!res.ok)throw Error();}
  catch{el('error').textContent='Sign-out failed. Reconnect and retry.';el('logout').hidden=false;}
};
el('gaps').onchange=coverage; el('query').oninput=roster; el('filter').onchange=roster; el('shift').onchange=roster;
el('refresh').onclick=refresh;
setInterval(()=>{if(!document.hidden && el('login').hidden)refresh();},15000);
document.addEventListener('visibilitychange',()=>{if(!document.hidden && el('login').hidden)refresh();});
window.addEventListener('pageshow',e=>{if(e.persisted){clearBoard();refresh();}});
refresh();
