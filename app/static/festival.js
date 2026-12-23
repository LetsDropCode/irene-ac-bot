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
    const res=await fetch('/festival/login',{method:'POST',headers:{'X-Festival':practice?'practice':'official','X-Festival-Code':el('code').value.trim()}});
    if(res.status===429){el('error').textContent='Too many attempts. Wait five minutes, then request a new code.';return;}
    if(!res.ok) throw Error();
    el('code').value=''; await refresh();
  }catch{el('error').textContent='Unable to sign in. Request a fresh code from the bot.';}
};
el('mode').onclick=()=>{if(loading)return;practice=!practice;location.hash=practice?'practice':'';clearBoard();refresh();};
el('logout').onclick=async()=>{
  version++;login();
  try{const res=await fetch('/festival/logout',{method:'POST',headers:{'X-Festival':'1','X-Festival-Mode':practice?'practice':'official'}});if(!res.ok)throw Error();}
  catch{el('error').textContent='Sign-out failed. Reconnect and retry.';el('logout').hidden=false;}
};
let tab='Home',filters={},busy=false,limit=60;
const panel=el('panel'),detail=el('detail'),tools=el('tools'),content=el('content');
const pages=['Home','Overview','Race day','Post-race','Volunteers','Duties','Vacancies','Reports','History','Messages','Alerts','Settings'];
function button(text,fn,cls=''){
  const b=node('button',text,cls);b.type='button';b.onclick=fn;return b;
}
function select(labels,values=labels,value){
  const s=node('select','');
  labels.forEach((t,i)=>s.add(new Option(t,values[i])));
  if(value!==undefined)s.value=value;
  return s;
}
function line(...args){const r=node('div','','entry');r.append(...args);return r;}
function box(title,cls=''){
  const b=node('section','',cls);b.append(node('h2',title));content.append(b);return b;
}
function clearBoard(){
  state=null;editing=null;tab='Home';filters={};panel.close();detail.replaceChildren();
  el('board').hidden=true;el('mode').hidden=true;
  for(const id of ['content','tools','metrics','tabs'])el(id).replaceChildren();
}
function login(){clearBoard();el('logout').hidden=true;el('login').hidden=false;el('notice').textContent='';}
function mask(v){return v && /^\+?\d+$/.test(v)?'•••• '+v.slice(-4):v||'Missing';}
function phone(v){
  const b=button(mask(v),()=>{b.textContent=b.textContent===mask(v)?v:mask(v);});
  b.title='Show or hide number';return b;
}
const shiftBy=id=>[...state.shifts,...state.disabled].find(s=>s.id===id);
const duties=p=>Object.entries(p.duties).map(([slot,id])=>slot+' · '+(shiftBy(id)?.name||id)).join('\n');
function match(p,s){
  if(p.duties[s.slot]===s.id)return 'Assigned';
  if(!p.preferences.slots.includes(s.slot))return 'Unavailable';
  if(p.duties[s.slot])return 'Period occupied';
  if(overlap(p,s))return 'Time conflict';
  if(state.offers.some(o=>o.volunteer===p.id&&o.duty===s.id&&o.attendance==='No-show'))return 'Previous no-show';
  if(state.offers.some(o=>o.volunteer===p.id&&o.duty===s.id&&o.status==='Declined'))return 'Previously declined';
  return p.preferences.roles.includes(s.role)?'Preferred':'Alternative';
}
function overlap(p,s){
  return Object.values(p.duties).some(id=>{
    const t=shiftBy(id);return t && t.slot!==s.slot && t.end>s.report && s.end>t.report;
  });
}
function alerts(){
  const list=[];
  for(const s of state.shifts){
    if(!s.filled)list.push([s.name,'No volunteers',()=>showShift(s)]);
    else if(s.filled*2<s.needed)list.push([s.name,'Below 50% coverage',()=>showShift(s)]);
    if(!s.activeLead)list.push([s.name,'Inactive coordinator',()=>showShift(s)]);
  }
  for(const p of state.people){
    const issues=[];
    if(state.offers.some(o=>o.volunteer===p.id&&o.attendance==='No-show'&&['Pending','Accepted'].includes(o.status)))issues.push('No-show');
    if(state.offers.some(o=>o.volunteer===p.id&&o.status==='Pending'))issues.push('Awaiting response');
    if(!Object.keys(p.duties).length)issues.push('Unassigned');
    if(!p.name.trim()||!p.phone||!p.preferences.roles.length||!p.preferences.slots.length)issues.push('Incomplete profile');
    for(const r of Object.values(p.duties)){
      const s=shiftBy(r);
      if(!s)issues.push('General duty');
      if(!p.preferences.roles.includes(s?.role||r))issues.push('Outside preferences');
      if(s&&overlap(p,s))issues.push('Time conflict');
    }
    if(issues.length)list.push([p.name+' #'+p.id,[...new Set(issues)].join(' · '),()=>person(p)]);
  }
  return list;
}
function remaining(target){
  const delta=Date.parse(target+'+02:00')-Date.parse(state.time);
  return delta<=0?'Reached':Math.floor(delta/86400000)+'d '+Math.floor(delta/3600000%24)+'h '+Math.floor(delta/60000%60)+'m';
}
function overview(){
  const d=state, pct=d.required?Math.round(100*d.filled/d.required):0;
  const hero=box(d.required?pct+'% of shift positions filled':'Set staffing targets in Duties','hero');
  const bar=node('progress','');bar.max=d.required||1;bar.value=d.filled;bar.setAttribute('aria-label','Coverage');
  hero.append(bar,node('p','Race day · '+remaining('2027-03-22T00:00')+'   /   '+(d.registration==='Closed'?'Registration closed':
    d.registration==='Open'?'Closes in '+remaining(d.end):'Opens in '+remaining(d.start))),
    node('small',d.generic+' general assignments outside shift targets. Pending responses reserve places. A decline reopens the position.'));
  const trend=box('Daily recruitment');
  const roles=select(['All preferences',...d.roles],['',...d.roles],filters.role||'');
  roles.onchange=()=>{filters.role=roles.value;draw();};
  trend.append(roles,node('p','Green shows new registrations. Orange shows withdrawals. Preferences may overlap.'));
  const chart=node('div','','chart'),days={};
  const events=d.events, from=events.at(-1)?.occurred.slice(0,10)||d.time.slice(0,10);
  for(let t=Date.parse(from);t<=Date.parse(d.time.slice(0,10));t+=86400000)days[new Date(t).toISOString().slice(0,10)]=[0,0];
  for(const e of events){
    const i=['Registration','Withdrawal'].indexOf(e.kind);
    if(i<0)continue;
    const prefs=i?e.detail.previousRoles:e.detail.roles;
    if(!filters.role||prefs?.includes(filters.role)) (days[e.occurred.slice(0,10)]??=[0,0])[i]++;
  }
  const max=Math.max(1,...Object.values(days).flat());
  for(const [day,pair] of Object.entries(days)){
    const group=node('div','','bar'),plot=node('div','','plot');
    for(const count of pair){const col=node('i','');col.style.height=(100*count/max)+'%';plot.append(col);}
    group.append(node('small',pair.join(' / ')),plot,node('small',day.slice(5)));chart.append(group);
  }
  trend.append(chart,node('small','Tracking since '+from+' SAST. Opening balances excluded.'));
  chart.scrollLeft=filters.scroll??chart.scrollWidth;chart.onscroll=()=>{filters.scroll=chart.scrollLeft;};
  const issues=alerts(),boxA=box('Attention required · '+issues.length);
  for(const [name,issue,open] of issues.slice(0,limit))boxA.append(line(node('b',name),node('span',issue,'warn'),button('Review',open)));
  if(!issues.length)boxA.append(node('p','No current issues.'));
  more(boxA,issues.length);
}
function more(parent,n){if(n>limit)parent.append(button('Show more',()=>{limit+=60;draw();}));}
function navigate(next){tab=next;limit=60;filters={};draw(true);}
function control(name,label,choices){
  const s=select([label,...choices.map(x=>x[0])],['',...choices.map(x=>x[1])],filters[name]||'');
  s.setAttribute('aria-label',label);s.onchange=()=>{filters[name]=s.value;limit=60;draw();};tools.append(s);
}
function roster(reset){
  if(reset){
    const q=node('input','');q.type='search';q.placeholder='Name, phone or #ID';q.id='query';q.setAttribute('aria-label','Search volunteers');q.value=filters.q||'';
    q.oninput=()=>{filters.q=q.value;limit=60;draw();};tools.append(q);
    control('status','All volunteers',[['Assigned','yes'],['Unassigned','no']]);
    control('period','Any availability',state.slots.map(x=>[x,x]));
    control('preference','All preferences',state.roles.map(x=>[x,x]));
    control('shift','All shifts',state.shifts.map(s=>[s.name+' '+s.start,s.id]));
    control('order','Name A–Z',[['Name Z–A','desc'],['Volunteer ID','id'],['Unassigned first','duties']]);
  }
  const q=(filters.q||'').trim().toLowerCase(),digits=q.replace(/\D/g,'').replace(/^0(\d{9})$/,'27$1');
  const list=state.people.filter(p=>
    (!q||p.name.toLowerCase().includes(q)||q==='#'+p.id||(digits&&/^[+0-9 ()-]+$/.test(q)&&String(p.phone).includes(digits)))&&
    (!filters.status||filters.status===(Object.keys(p.duties).length?'yes':'no'))&&
    (!filters.period||p.preferences.slots.includes(filters.period))&&(!filters.preference||p.preferences.roles.includes(filters.preference))&&
    (!filters.shift||Object.values(p.duties).includes(filters.shift)));
  list.sort((a,b)=>filters.order==='id'?a.id-b.id:filters.order==='duties'?Object.keys(a.duties).length-Object.keys(b.duties).length:
    a.name.localeCompare(b.name)*(filters.order==='desc'?-1:1));
  const root=box('Volunteers · '+list.length+' / '+state.people.length);root.id='people';
  for(const p of list.slice(0,limit))root.append(line(button(p.name+' #'+p.id,()=>person(p)),field('Available',p.preferences.slots.join(', ')),field('Prefers',p.preferences.roles.join(', ')),field('Duties',duties(p)||'Unassigned')));
  more(root,list.length);
}
function coverage(reset){
  if(reset){
    tools.append(button('Create shift',()=>shiftForm(),'primary'));
    control('sort','Largest gap first',[['Start time','time'],['Duty name','name'],['Coverage','pct']]);
    control('period','Any period',state.slots.map(x=>[x,x]));
  }
  const all=tab==='Duties', list=state.shifts.filter(s=>(all||s.vacant)&&(!filters.period||s.slot===filters.period));
  list.sort((a,b)=>filters.sort==='time'?a.start.localeCompare(b.start):filters.sort==='name'?a.name.localeCompare(b.name):
    filters.sort==='pct'?a.filled/a.needed-b.filled/b.needed:b.vacant-a.vacant);
  const root=box(tab+' · '+list.length);
  if(!list.length)root.append(node('p',state.shifts.length?'No matching shifts.':'Create a shift to set your first staffing target.'));
  for(const s of list){
    const level=s.filled*2<s.needed?'critical':s.vacant?'partial':'';
    const count=field(s.vacant?s.vacant+' open':'Staffed',s.filled+' of '+s.needed,level==='critical'?'warn':level?'mid':'ok');
    const bar=node('progress','',level);bar.max=s.needed;bar.value=s.filled;count.append(bar);
    root.append(line(button(s.name,()=>showShift(s)),field(s.start+' – '+s.end,s.role+' · '+s.point),field('Coordinator',leadName(s.lead)),count));
  }
  if(all)for(const s of state.disabled)root.append(line(button(s.name,()=>showShift(s)),node('b','Disabled'),node('small',s.start)));
}
function render(d){
  const reset=!state||state.revision!==d.revision;
  state=d;document.body.classList.toggle('test',d.practice);
  el('scope').textContent=d.practice?'Practice · Test data only':'Official · Live changes';
  el('mode').hidden=!d.testing;el('mode').textContent=d.practice?'View official':'View practice';
  el('logout').hidden=false;el('login').hidden=true;el('board').hidden=false;
  el('window').textContent=(practice?'Simulated registration · ':'Public registration · ')+d.registration+(d.opens?' · '+d.opens+' – '+d.closes+' SAST':'');
  el('updated').textContent='Updated '+d.time.slice(11,19)+' SAST';
  el('metrics').replaceChildren(field(d.people.length,'Confirmed volunteers'),field(d.assigned,'Assigned people'),field(d.waiting,'Unassigned people'),field(d.filled+' / '+d.required,'Positions filled'),field(d.vacancies,'Open positions',d.vacancies?'warn':'ok'));
  draw(reset);
}
function draw(reset=false){
  if(!state)return;
  if(reset){
    tools.replaceChildren();
    el('tabs').replaceChildren(...pages.map(t=>button(t,()=>navigate(t),tab===t?'active':'')),button('Full screen',()=>document.fullscreenElement?document.exitFullscreen():document.documentElement.requestFullscreen()));
  }
  if(!reset&&tab==="Reports"&&content.children.length)return;
  content.replaceChildren();
  if(tab==='Home')home();
  if(tab==='Overview')overview();
  if(tab==='Volunteers')roster(reset);
  if(['Duties','Vacancies'].includes(tab))coverage(reset);
  if(tab==='History')historyView(reset);
  if(tab==='Reports')reports(reset);
  if(tab==='Settings'){settingsView();setup();}
  if(tab==='Post-race')postRace(reset);
  if(tab==='Race day')raceDay(reset);
  if(tab==='Messages')messagesView();
  if(tab==='Alerts')alertsView(reset);
}
let editing;
function openPanel(title){
  if(!panel.open){editing=state;panel.showModal();}
  el('badge').textContent=practice?'PRACTICE ONLY':'OFFICIAL · Updates WhatsApp immediately';
  el('problem').textContent='';detail.replaceChildren(node('h2',title));panel.scrollTop=0;
}
function review(change,description){
  openPanel('Review changes');
  detail.append(node('p',description,'summary'),button(practice?'Confirm practice change':'Confirm official change',async()=>{
    if(busy)return;
    busy=true;el('problem').textContent='Saving…';
    try{
      const res=await fetch('/festival/change',{method:'POST',headers:{'Content-Type':'application/json','X-Festival':practice?'practice':'official'},
        body:JSON.stringify({...change,revision:editing.revision,window:editing.window,practice})});
      if(res.status===401)return login();
      const data=await res.json();
      if(!res.ok){el('problem').textContent=typeof data.message==='string'?data.message:'Unable to save. Check details and refresh.';return;}
      panel.close();version++;while(loading)await new Promise(r=>setTimeout(r,60));
      await refresh();
      if(state&&!el('notice').textContent)el('notice').textContent='Saved · '+data.message.split('\n')[0];
    } catch{el('problem').textContent='Save status unknown. Refresh before retrying.';}
    finally{busy=false;}
  },'primary'));
}
panel.oncancel=e=>{if(busy)e.preventDefault();};
el('dismiss').onclick=()=>{if(!busy)panel.close();};
function person(p){
  openPanel(p.name+' #'+p.id);
  detail.append(phone(p.phone),node('p','Preferences · '+p.preferences.roles.join(', ')),node('p',duties(p)||'No assignments','summary'));
  responseRows(p);
  for(const slot of p.preferences.slots){
    const available=editing.shifts.filter(s=>s.slot===slot);
    const choices=available.map(s=>[s.name+' · '+s.start+' ('+s.vacant+' open)',s.id,s.role]);
    if(!available.length&&!editing.disabled.some(s=>s.slot===slot))editing.roles.forEach((r,i)=>choices.push([r,String(i+1),r]));
    if(p.duties[slot])choices.push(['Remove duty','0','']);
    const r=node('div','','row');r.append(node('b',slot));
    if(choices.length){
      const s=select(choices.map(x=>x[0]),choices.map(x=>x[1]));
      r.append(s,button('Review assignment',()=>assign(p,slot,choices[s.selectedIndex])));
    }else r.append(node('small','No enabled shifts'));
    detail.append(r);
  }
  if(practice||editing.me===p.id)detail.append(button('Edit signup',()=>signup(p)));
}
function assign(p,slot,[title,target,role]){
  const warning=role&&!p.preferences.roles.includes(role)?'\nOutside preferences. Confirm with the volunteer first.':'';
  review({action:'assign',member:p.id,version:p.revision,slot:editing.slots.indexOf(slot)+1,target},
    p.name+' #'+p.id+' · '+slot+'\nCurrent: '+(shiftBy(p.duties[slot])?.name||p.duties[slot]||'Unassigned')+'\nChange: '+title+warning);
}
function showShift(s){
  openPanel(s.name);
  detail.append(node('p',s.role+' · '+s.slot+'\nReport '+s.report+' · '+s.start+' – '+s.end+' SAST\n'+s.point+'\n'+s.task,'summary'),
    node('b',leadName(s.lead)+' '),phone(s.lead));
  const controls=node('div','','row');
  controls.append(button('Edit shift',()=>shiftForm(s)),button(s.enabled?'Disable':'Enable',()=>review({action:'toggle',target:s.id},(s.enabled?'Disable ':'Enable ')+s.name+' · '+s.start)));
  detail.append(controls);
  if(!s.enabled)return;
  detail.append(node('h3',s.filled+' of '+s.needed+' assigned · '+s.vacant+' vacant'));
  const order=['Assigned','Preferred','Alternative','Period occupied','Time conflict','Previously declined','Previous no-show'];
  const matches=editing.people.map(p=>[p,match(p,s)]).filter(([,m])=>order.includes(m)).sort((a,b)=>order.indexOf(a[1])-order.indexOf(b[1]));
  for(const [p,m] of matches){
    const pending=editing.offers.find(o=>o.volunteer===p.id&&o.duty===s.id&&['Pending','Accepted'].includes(o.status));
    const r=line(button(p.name+' #'+p.id,()=>person(p)),field(pending?.status||m,mask(p.phone)));
    if(['Preferred','Alternative'].includes(m)&&s.vacant&&s.activeLead)r.append(button('Assign',()=>assign(p,s.slot,[s.name+' · '+s.start,s.id,s.role])));
    if(m==='Assigned')r.append(phone(p.phone));
    detail.append(r);
  }
  if(!matches.length)detail.append(node('p','No volunteers available for this period.'));
}
function input(type,value='',max){
  const x=node('input','');x.type=type;x.value=value;x.required=true;
  if(max)x.maxLength=max;
  if(type==='number'){x.min=1;x.max=999;}
  return x;
}
function form(fields,submit){
  const f=node('form',''),grid=node('div','','grid');
  for(const [label,control] of fields){const l=node('label',label);l.append(control);grid.append(l);}
  f.append(grid,node('p',''),node('button','Review changes','primary'));detail.append(f);
  f.onsubmit=e=>{e.preventDefault();submit(fields.map(x=>x[1].value.trim()));};
}
function shiftForm(s={}){
  openPanel(s.id?'Edit shift':'Create shift');
  detail.append(node('p','22 March 2027 · SAST. Assigned volunteers can see their coordinator’s number. Avoid the | character.'));
  const choose=(items,value)=>select(items,items.map((_,i)=>i+1),Math.max(1,items.indexOf(value)+1));
  const leads=editing.leads;
  form([['Availability',choose(editing.slots,s.slot)],['Preference category',choose(editing.roles,s.role)],
    ['Report',input('time',s.report)],['Start',input('time',s.start)],['End',input('time',s.end)],
    ['Volunteers required',input('number',s.needed||1)],['Duty name',input('text',s.name,24)],
    ['Meeting point',input('text',s.point,70)],['Coordinator',select(leads.map(leadName),leads,s.lead||leads[0])],
    ['Responsibilities',input('text',s.task,90)]],v=>review({action:'shift',fields:[s.id?s.id.slice(1):'NEW',...v]},
    v[6]+' · '+editing.roles[v[1]-1]+' · '+editing.slots[v[0]-1]+'\nReport '+v[2]+' · '+v[3]+' – '+v[4]+' SAST\nRequired: '+v[5]+'\nMeet: '+v[7]+'\nCoordinator: '+mask(v[8])+'\n'+v[9]));
}
function schedule(){
  openPanel('Registration dates');
  detail.append(node('p',practice?'This simulated schedule leaves public registration and rehearsal access unchanged.':'Changes affect all member registrations. Times use SAST.'));
  form([['Opens',input('datetime-local',editing.start)],['Closes',input('datetime-local',editing.end)]],
    v=>review({action:'schedule',target:v.map(t=>t.replace(/\D/g,'')).join(':')},v.join(' to ')+' SAST'));
  detail.append(button('Close registration',()=>review({action:'schedule',target:'close'},'Close registration immediately and clear the scheduled dates.')));
}
function signup(p){
  openPanel(practice?'Practice volunteer':'My signup');
  const change={action:'signup',member:p?.id||0,version:p?.revision||0};
  for(const [name,list] of [['slots',editing.slots],['roles',editing.roles]]){
    const group=node('div','','checks');
    change[name]=[];
    list.forEach((x,i)=>{
      const label=node('label',''),c=input('checkbox',String(i+1));c.checked=!!p?.preferences[name].includes(x);
      c.onchange=()=>{change[name]=Array.from(group.querySelectorAll(':checked')).map(n=>n.value);};
      label.append(c,x);group.append(label);c.onchange();
    });detail.append(group);
  }
  detail.append(button('Review signup',()=>review(change,'Availability: '+change.slots.map(i=>editing.slots[i-1]).join(', ')+'\nPreferences: '+change.roles.map(i=>editing.roles[i-1]).join(', ')+'\nRemoved periods cancel their duties. Official registrations share your name and number with the race committee.'),'primary'));
  if(p)detail.append(button('Withdraw',()=>review({...change,action:'withdraw'},'Withdraw '+p.name+' #'+p.id+' and remove all duties.')));
}
function setup(){
  const b=box('Registration and duties');
  b.append(node('p',(practice?'Simulated dates · ':'Public registration · ')+(state.start?state.start+' – '+state.end+' SAST':'Closed')));
  const row=node('div','','row');
  row.append(button('Registration dates',schedule),button('Create shift',()=>shiftForm()),button(practice?'Add test volunteer':'My signup',()=>signup(state.people.find(p=>p.id===state.me))));
  b.append(row,node('p',practice?'Practice dates are for rehearsal only. Test volunteers remain available until public registration opens.':'Only your own registration can be changed here. Changes take effect in WhatsApp without a separate sync.'));
}
function historyView(reset){
  if(reset)control('type','All events',[...new Set(state.events.map(e=>e.kind))].map(t=>[t,t]));
  const list=state.events.filter(e=>!filters.type||e.kind===filters.type);
  const b=box('Activity · SAST');
  for(const e of list.slice(0,limit)){
    const d=e.detail,fmt=x=>Object.values(x||{}).join(', ')||'None';
    const info=d.attendance?d.name+' · '+d.previous+' → '+d.attendance:d.name|| (d.before||d.after?fmt(d.before)+' → '+fmt(d.after):'');
    const r=line(field(e.kind,e.occurred.slice(0,19).replace('T',' ')),field(e.channel,e.editor?'•••• '+e.editor:''),
      field(e.volunteer?'#'+e.volunteer:'',info));
    if(Object.keys(d).length)r.append(button('Details',()=>{
      openPanel(e.kind);
      for(const [k,v] of Object.entries(d)){
        const val=Array.isArray(v)?v.join(', '):v&&typeof v==='object'?Object.entries(v).map(([slot,role])=>slot+' · '+role).join(', '):v;
        detail.append(node('p',k.replace(/([A-Z])/g,' $1')+' · '+(val??'—')));
      }
    }));
    b.append(r);
  }
  more(b,list.length);
}
function reports(reset){

  const b=box('Download reports');
  b.append(node('p','Fresh database snapshot. Reports include private contact information. Share only with authorised organisers.'));
  const kinds={postrace:'Post-race report',recognition:'Volunteer recognition',register:'Volunteer register',allocation:'Duty allocations',roster:'Individual shift roster',vacancies:'Outstanding vacancies',waiting:'Unassigned volunteers',attendance:'Race-day attendance and signature register',history:'Registration and assignment history'};
  for(const [kind,title] of Object.entries(kinds)){
    const s=select(state.shifts.map(t=>t.name+' · '+t.start),state.shifts.map(t=>t.id),filters.report);
    s.onchange=()=>{filters.report=s.value;};
    const r=line(node('b',title),kind==='roster'?s:node('span',''));
    for(const fmt of ['xlsx','pdf'])r.append(button(fmt==='xlsx'?'Excel':'PDF',()=>downloadReport(kind,fmt,s.value)));
    b.append(r);
  }
}
el('manual').onclick=async()=>{
  const scope=practice;
  try{
    const res=await fetch('/festival/manual?practice='+scope,{cache:'no-store'});
    if(res.status===401)return login();
    if(res.status===403){el('notice').textContent='Practice is closed. Switch to Official to download the guide.';return;}
    if(!res.ok||res.headers.get('content-type')!=='application/pdf')throw Error();
    const a=node('a','');
    a.download='Irene_Festival_Run_2027_Admin_Manual.pdf';
    a.href=URL.createObjectURL(await res.blob());
    a.click();setTimeout(()=>URL.revokeObjectURL(a.href),30000);
  }catch{el('notice').textContent='Manual unavailable. Try again or send '+(scope?'VOLUNTEER TEST MANUAL':'VOLUNTEER MANUAL')+' in WhatsApp.';}
};
el('refresh').onclick=refresh;
setInterval(()=>{if(!document.hidden&&el('login').hidden&&!busy)refresh();},15000);
document.addEventListener('visibilitychange',()=>{if(!document.hidden&&el('login').hidden)refresh();});
window.addEventListener('pageshow',e=>{if(e.persisted){clearBoard();refresh();}});
refresh();
function home(){
  const d=state;
  const next=d.registration==='Scheduled'?'Opens in '+remaining(d.start):d.registration==='Open'?'Closes in '+remaining(d.end):'Registration closed';
  const hero=box('Race day · '+remaining('2027-03-22T00:00'),'hero');
  const bar=node('progress','');bar.max=d.required||1;bar.value=d.filled;bar.setAttribute('aria-label','Staffing coverage');
  hero.append(node('p',next+'  ·  '+(d.required?Math.round(d.filled*100/d.required)+'% staffed':'No staffing targets yet')),bar);
  const shortcuts=node('div','','shortcuts');
  const quick=(title,subtitle,fn)=>{
    const b=button('',fn);b.append(node('strong',title),node('small',subtitle));shortcuts.append(b);
  };
  quick('Post-race','Reports, certificates and thanks',()=>navigate('Post-race'));
  quick('Race day','Check in and manage no-shows',()=>navigate('Race day'));
  quick('Create a shift','Set a role, target and lead',()=>shiftForm());
  quick('Allocate duties',d.waiting+' people unassigned',()=>{navigate('Volunteers');filters.status='no';draw(true);});
  quick('Registration dates',practice?'Rehearse opening and closing':'Manage the public window',schedule);
  quick('Get a roster','Download Excel or PDF',()=>navigate('Reports'));
  if(practice)quick('Add test volunteer','Try a signup and assignment',()=>signup());
  else quick('My signup',d.me?'Review or withdraw':'Register when open',()=>signup(d.people.find(p=>p.id===d.me)));
  quick('Duty responses',d.offers.filter(o=>o.status==='Pending').length+' pending · '+d.offers.filter(o=>o.status==='Accepted').length+' accepted',()=>navigate('Alerts'));
  quick('Roster alerts',d.alerts.filter(a=>!a.seen&&a.recipient!=='volunteer').length+' unreviewed',()=>navigate('Alerts'));
  quick('Coordinators and settings','Contacts and notifications',()=>navigate('Settings'));
  quick('WhatsApp guide','Commands and access',guide);
  content.append(shortcuts);
  const grid=node('div','','home-grid');
  const left=node('section',''),right=node('section','');
  const gaps=d.shifts.filter(s=>s.vacant),mine=d.shifts.filter(s=>s.mine);
  left.append(node('h2','Priority vacancies'));
  if(!d.shifts.length)left.append(node('p','Create shifts to measure coverage. Existing general assignments stay on the roster.'),
    button('Set up duties',()=>navigate('Duties')));
  else if(!gaps.length)left.append(node('p','Every configured position is filled.'));
  for(const s of gaps.slice(0,4)){
    const r=node('div','','task');
    r.append(field(s.name,s.start+' · '+s.filled+' of '+s.needed+' assigned'),button(s.vacant+' open',()=>showShift(s),'warn'));left.append(r);
  }
  if(gaps.length)left.append(button('All vacancies',()=>navigate('Vacancies')));
  right.append(node('h2','My coordinator shifts'));
  if(!mine.length)right.append(node('p','No enabled shifts list your number as coordinator.'));
  for(const s of mine){
    const r=node('div','','task');r.append(field(s.name,'Report '+s.report+' · '+s.point),button('Roster',()=>showShift(s)));right.append(r);
  }
  right.append(button('All duties',()=>navigate('Duties')));
  grid.append(left,right);content.append(grid);
  const issues=alerts(), focus=box('Committee checklist');
  for(const [name,issue,open] of issues.slice(0,4))focus.append(line(node('b',name),node('span',issue,'warn'),button('Review',open)));
  if(!issues.length)focus.append(node('p','No roster issues flagged.'));
  focus.append(button('Coverage and trends · '+issues.length+' alerts',()=>navigate('Overview')));
  const recent=box('Recent changes');
  for(const e of d.events.filter(x=>!['Signed in','Signed out'].includes(x.kind)&&!x.kind.startsWith('Exported')).slice(0,5)){
    const p=d.people.find(p=>p.id===e.volunteer);
    recent.append(line(field(e.kind,e.channel),node('span',e.occurred.slice(0,16).replace('T',' ')+' SAST'),
        p?button(p.name+' #'+p.id,()=>person(p)):node('span',e.detail.name|| (e.volunteer?'#'+e.volunteer:''))));
  }
  recent.append(button('Activity history',()=>navigate('History')));
}
function guide(){
  openPanel('Working across web and WhatsApp');
  detail.append(node('p',practice?'Practice uses anonymous entries and a separate duty plan. Practice dates never change public access.':'Official saves update the bot immediately. Request a fresh WhatsApp reply to see the changes.'));
  const prefix=practice?'VOLUNTEER TEST ':'VOLUNTEER ';
  for(const [cmd,desc] of [['ADMIN','Roster and setup'],['STATUS','Recruitment totals'],['VACANCIES','Understaffed shifts'],['FIND #1','Find a volunteer'],['WEB','New sign-in code'],['MANUAL','Festival Admin PDF']]){
    detail.append(line(node('b',prefix+cmd),node('span',desc)));
  }
  detail.append(node('p','A volunteer can send MY DUTY to see official assignments. Volunteers send VOLUNTEER ALERTS ON for duty updates. Coordinators send FESTIVAL ALERTS ON for roster changes.'));
}

function leadName(number){
  const c=state.contacts.find(v=>v.phone===number);
  return c?c.name+' · '+c.area+' · '+mask(number):mask(number);
}
function contactForm(c){
  openPanel(c?'Edit coordinator':'Add coordinator');
  detail.append(node('p','Use a responsibility such as Water point 2. Assign this person to a shift in Duties. Assigned volunteers see their coordinator’s number. This does not grant committee access.'));
  const number=input('tel',c?.phone,20);number.readOnly=!!c;
  form([['Name',input('text',c?.name,50)],['WhatsApp number',number],['Responsibility',input('text',c?.area,70)],
    ['Status',select(['Active','Inactive'],['on','off'],c&&!c.active?'off':'on')]],
    fields=>review({action:'contact',fields},fields[0]+' · '+fields[2]+'\n'+fields[1]+'\n'+(fields[3]==='on'?'Active':'Inactive')+'\nCoordinator access only. No invitation will be sent.'));
}
function settingsView(){
  const directory=box('Coordinators');
  directory.append(button('Add coordinator',()=>contactForm(),'primary'),node('p','Add water-point, marshal and other area leads here. Then select the coordinator when creating or editing a shift. Only the four committee numbers can access this Hub.'));
  for(const c of state.contacts){
    const n=state.shifts.filter(s=>s.lead===c.phone).length;
    directory.append(line(field(c.name,c.area),phone(c.phone),field(c.active?n+' shifts':'Inactive',
      practice?'Simulation only':c.opted?'WhatsApp on':'Not opted in'),button('Edit',()=>contactForm(c))));
  }
  const n=state.notifications,notify=box('WhatsApp notifications');
  notify.append(node('p',practice?'Practice records simulated notifications only. No WhatsApp messages are sent.':
    'Volunteers opt in with VOLUNTEER ALERTS ON. Coordinators and committee members send FESTIVAL ALERTS ON from their own phone. Send the same command ending in OFF to unsubscribe.'));
  for(const [key,title,description] of [
    ['notify_volunteers','Assignment updates','New, reassigned, updated and removed duties'],
    ['notify_leads','Roster alerts','Declines, withdrawals and reduced availability']]){
    const row=line(field(title,description),node('b',n[key]?'Enabled':'Paused',n[key]?'ok':'warn'));
    row.append(button(n[key]?'Pause':'Enable',()=>{
      openPanel(title);
      const next={...n,[key]:!n[key]};
      review({action:'notifications',fields:[next.notify_volunteers?'on':'off',next.notify_leads?'on':'off']},
        (n[key]?'Pause ':'Enable ')+title.toLowerCase()+' for this environment. Earlier alerts are not resent.');
    }));notify.append(row);
  }
  notify.append(button(state.rosterOpted?'Stop my roster alerts':'Opt into roster alerts',()=>{
    openPanel('My roster alerts');
    review({action:'subscribe',target:state.rosterOpted?'off':'on'},state.rosterOpted?'Stop roster alerts for my number.':'Receive committee roster changes via WhatsApp.');
  }));
  if(state.me){
    const p=state.people.find(x=>x.id===state.me);
    notify.append(button(p.opted?'Stop my duty alerts':'Opt into duty alerts',()=>{
      openPanel('My duty alerts');review({action:'memberAlerts',member:p.id,target:p.opted?'off':'on'},'Change my personal assignment notifications.');
    }));
  }
}
function responseRows(p){
  const offers=editing.offers.filter(o=>o.volunteer===p.id&&['Pending','Accepted'].includes(o.status));
  detail.append(node('small',practice?'Test responses are simulated.':p.opted?'WhatsApp duty updates enabled':'No WhatsApp opt-in. Volunteer can still send MY DUTY.'));
  for(const o of offers){
    const row=node('div','','row');
    row.append(field(o.label+' · '+o.status,o.slot+' · '+o.attendance,o.status==='Accepted'?'ok':'mid'));
    if(o.status==='Pending'&&(practice||editing.me===p.id)){
      for(const action of ['accept','decline']){
        row.append(button(action==='accept'?'Accept duty':'Decline duty',()=>review(
          {action,member:p.id,target:String(o.id)},p.name+' · '+o.label+'\n'+(action==='accept'?'Confirm this duty.':'Free this position. Other duties and registration stay active.'))));
      }
    }
    detail.append(row);
  }
}
function alertsView(reset){
  if(reset){
    control('response','All responses',['Pending','Accepted','Declined','Withdrawn','Changed','Availability removed'].map(k=>[k,k]));
    control('unread','All alerts',[['Unacknowledged','yes']]);
    control('kind','All alert types',['Thank you','Duty update','Reminder','Assignment','Removed','Declined','Withdrawn','Availability removed'].map(k=>[k,k]));
  }
  const data=state.alerts.filter(a=>(!filters.unread||!a.seen)&&(!filters.kind||filters.kind===a.kind));
  const inbox=box('Notification log · '+data.length);
  inbox.append(node('p',practice?'Simulation only. Contact details stay in the practice plan.':'Meta accepted means the provider accepted the request. It does not confirm delivery. Acknowledging an alert marks it reviewed for the committee.'));
  for(const a of data.slice(0,limit)){
    const r=line(field(a.kind+' · #'+a.volunteer,a.created.slice(0,16).replace('T',' ')+' SAST'),node('span',a.message),
      field(a.status,a.recipient==='volunteer'?'Volunteer':a.recipient==='hub'?'Committee':mask(a.recipient)));
    const buttons=node('div','','row');
    if(!a.seen)buttons.append(button('Acknowledge',()=>{openPanel('Review');review({action:'seen',member:a.id},'Mark this alert as reviewed for the committee?');}));
    else buttons.append(node('small','Reviewed'));
    if(!a.audience&&['Rejected','Template unavailable','Not opted in','Paused','Hub only'].includes(a.status))buttons.append(button('Retry',()=>{
      openPanel('Retry alert');review({action:'retry',member:a.id},a.message+'\nRecheck eligibility and queue this update if still applicable.');
    }));
    r.append(buttons);inbox.append(r);
  }
  if(!data.length)inbox.append(node('p','No alerts for this view.'));
  more(inbox,data.length);
  const list=state.offers.filter(o=>!filters.response||filters.response===o.status);
  const replies=box('Duty responses · '+list.length);
  for(const o of list.slice(0,limit)){
    const p=state.people.find(p=>p.id===o.volunteer);
    replies.append(line(field(o.label,o.slot),field(o.status,o.changed.slice(0,16).replace('T',' '),o.status==='Accepted'?'ok':o.status==='Pending'?'mid':'warn'),
      p?button(p.name+' #'+p.id,()=>person(p)):node('span','Former volunteer #'+o.volunteer)));
  }
  more(replies,list.length);
}

const reminderLabels = {
  'Pending':'Awaiting a response · 24 hours after assignment',
  'Day before':'Accepted · 24 hours before reporting',
  'Two hours':'Accepted · 2 hours before reporting'
};
function messagesView(){
  const updates=box('WhatsApp duty updates');
  updates.append(node('p',practice?'Practice only. All sends are simulated.':'Only confirmed volunteers who opted into duty alerts can receive updates.'),
    button('Compose update',composeUpdate,'primary'),button('Notification log',()=>navigate('Alerts')));
  if(!state.notifications.notify_volunteers)updates.append(node('p','Volunteer notifications are paused in Settings.'));
  const reminders=box('Automatic reminders');
  reminders.append(node('p','For configured shifts on 22 March 2027. Each reminder runs once per assignment, before reporting time. All times are SAST.'));
  for(const [key,label] of Object.entries(reminderLabels)){
    reminders.append(line(field(label,state.reminders.includes(key)?'On':'Off')));
  }
  reminders.append(button('Edit reminders',()=>{
    openPanel('Automatic reminders');
    const keys=Object.keys(reminderLabels);
    form(keys.map(k=>[reminderLabels[k],select(['Off','On'],['off','on'],editing.reminders.includes(k)?'on':'off')]),values=>{
      const fields=keys.filter((k,i)=>values[i]==='on');
      review({action:'reminders',fields},fields.length?
        (practice?'Simulate these rules in practice':'Enable automatic WhatsApp sends, including currently due reminders')+'\n'+fields.map(k=>reminderLabels[k]).join('\n'):'Turn off all automatic reminders.');
    });
  }));
  if(practice)reminders.append(button('Simulate reminders',()=>{
    openPanel('Test the reminder clock');
    detail.append(node('p','Run enabled rules at a chosen time. Repeat runs skip reminders already simulated for the same assignment. Check Alerts for results.'));
    form([['Test date and time · SAST',input('datetime-local','2027-03-21T12:00')]],
      ([target])=>review({action:'simulate',target},'Simulate reminders at '+target.replace('T',' ')+' SAST'));
  }));
  const recent=box('Recent messages');
  for(const a of state.alerts.filter(a=>a.audience).slice(0,20)){
    recent.append(line(field(a.kind+' · #'+a.volunteer,a.audience+' · '+a.created.slice(0,16).replace('T',' ')+' SAST'),node('span',a.message),node('b',a.status)));
  }
}
function composeUpdate(){
  openPanel('WhatsApp duty update');
  const groups=[['All confirmed volunteers','All'],['No assignment','Unassigned'],['Awaiting response','Pending'],['Accepted','Accepted'],
    ...editing.shifts.map(s=>[s.name+' · '+s.start+' '+s.id,'shift:'+s.id]),
    ...editing.roles.map(r=>['Role · '+r,'role:'+r]),
    ...editing.people.map(p=>[p.name+' #'+p.id,'person:'+p.id])];
  const choices=select(groups.map(g=>g[0]),groups.map(g=>g[1]));
  const body=input('text','',250);
  detail.append(node('p','Duty information only. Choose a group or individual and review everyone included before confirming.'));
  form([['Audience',choices],['Update · 250 characters',body]],([target,message])=>{
    const ids=new Set();
    for(const o of editing.offers){
      if(!['Pending','Accepted'].includes(o.status))continue;
      const shift=editing.shifts.find(s=>s.id===o.duty);
      if([o.status,'shift:'+o.duty,'role:'+(shift?.role||o.duty)].includes(target))ids.add(o.volunteer);
    }
    const matches=editing.people.filter(p=>target==='All'||target==='person:'+p.id||ids.has(p.id)||
      (target==='Unassigned'&&!Object.keys(p.duties).length));
    const eligible=matches.filter(p=>p.opted);
    if(!message||!eligible.length||!editing.notifications.notify_volunteers){
      el('problem').textContent='Enter an update, select an audience with opted-in volunteers and check notifications are enabled.';return;
    }
    review({action:'broadcast',target,fields:[message,crypto.randomUUID()],recipients:eligible.map(p=>p.id)},
      (practice?'Simulate for ':'Queue WhatsApp for ')+eligible.length+' · '+choices.selectedOptions[0].text+
      '\n'+(matches.length-eligible.length)+' excluded without consent\n\nIrene Festival Run · 22 March 2027. Your volunteer duty update: '+
      message.replace(/\s+/g,' ') + '. Reply MY DUTY to review your current duties and accept or decline. Reply VOLUNTEER ALERTS OFF to stop duty updates.\n\n'+
      eligible.map(p=>p.name+' #'+p.id).join(', '));
  });
}

function raceDay(reset){
  const statuses=['Expected','Checked in','No-show'];
  if(reset){
    const q=input('search',filters.q||'');
    q.placeholder='Name or #ID';q.setAttribute('aria-label','Find a volunteer');
    q.oninput=()=>{filters.q=q.value;limit=60;draw();};tools.append(q);
    control('shift','All shifts',state.shifts.map(s=>[s.name+' · '+s.report,s.id]));
    control('attendance','All attendance',statuses.map(s=>[s,s]));
  }
  const live=state.time.slice(0,10)==='2027-03-22';
  const people=new Map(state.people.map(p=>[p.id,p]));
  const active=state.offers.filter(o=>people.has(o.volunteer)&&['Pending','Accepted'].includes(o.status)
    &&(!filters.shift||filters.shift===o.duty));
  const tally=(list,key)=>list.filter(o=>o.attendance===key).length;
  const summary=box('Race day · 22 March 2027');
  summary.append(node('p',practice?'Practice only · Times show when you recorded each test.':
    live?'Attendance is open · Times in SAST':'Official attendance is editable on race day only · SAST'));
  const totals=node('div','','grid');
  totals.append(field(new Set(active.filter(o=>o.attendance==='Checked in').map(o=>o.volunteer)).size,'Volunteers present'));
  for(const key of statuses)totals.append(field(tally(active,key),key+' · duties'));
  summary.append(totals,node('p','A no-show holds the position until released. Check in a late arrival or release the duty and choose a replacement.'));
  for(const s of state.shifts){
    if(filters.shift&&filters.shift!==s.id)continue;
    const list=active.filter(o=>o.duty===s.id),missing=tally(list,'No-show');
    if(!missing&&!s.vacant&&!filters.shift)continue;
    summary.append(line(field(s.name,s.report+' · '+s.point),field(tally(list,'Checked in')+' of '+s.needed+' present',missing+' no-shows · '+s.vacant+' open'),
      button(s.vacant?'Find replacement':'View shift',()=>showShift(s))));
  }
  const archived=state.offers.filter(o=>o.recorded&&!['Pending','Accepted'].includes(o.status)&&(!filters.shift||filters.shift===o.duty));
  if(archived.length){
    const log=node('details','');
    log.append(node('summary','Past assignments with attendance · '+archived.length));
    for(const o of archived)log.append(line(field('#'+o.volunteer+' · '+o.label,o.slot+' · '+o.status),field(o.attendance,o.recorded.slice(0,19).replace('T',' ')+' SAST')));
    summary.append(log);
  }
  const q=(filters.q||'').trim().toLowerCase();
  const list=active.filter(o=>{
    const p=people.get(o.volunteer);
    return (!filters.attendance||filters.attendance===o.attendance)&&
      (!q||p.name.toLowerCase().includes(q)||q.replace(/^#/,'')===String(p.id));
  }).sort((a,b)=>people.get(a.volunteer).name.localeCompare(people.get(b.volunteer).name));
  const b=box('Duty register · '+list.length);
  b.append(button('Attendance reports',()=>navigate('Reports')));
  if(!list.length)b.append(node('p','No matching duties. Assign volunteers in Duties or change your filters.'));
  for(const o of list.slice(0,limit)){
    const p=people.get(o.volunteer),s=shiftBy(o.duty);
    const row=line(button(p.name+' #'+p.id,()=>person(p)),
      field(o.label,o.slot+(s?' · '+s.report+' · '+s.point:'')),
      field(o.attendance,o.status+(o.recorded?' · '+o.recorded.slice(11,19)+' SAST':''),o.attendance==='Checked in'?'ok':o.attendance==='No-show'?'warn':''));
    const actions=node('div','','row');
    function mark(code,label){
      actions.append(button(label,()=>{
        openPanel('Attendance');
        review({action:'attendance',member:p.id,target:String(o.id),version:p.revision,fields:[code]},
          label+' · '+p.name+' #'+p.id+'\n'+o.label+' · '+o.slot+'\nCurrent attendance: '+o.attendance+
          (code==='absent'?'\nThe duty stays assigned until released.':''));
      },code==='in'?'primary':''));
    }
    if(practice||live){
      if(o.attendance!=='Checked in')mark('in','Check in');
      if(o.attendance==='Expected'){
        if(practice||!s||state.time.slice(11,16)>=s.report)mark('absent','No-show');
        else actions.append(node('small','No-show available at '+s.report));
      }else mark('reset','Reset to expected');
      if(o.attendance==='No-show')actions.append(button('Release duty',()=>{
        openPanel('Release duty');
        assign(p,o.slot,['Release no-show position and keep signup. Duty removal notifications apply.','0','']);
      }));
    }
    row.append(actions);b.append(row);
  }
  more(b,list.length);
}

async function downloadReport(kind,fmt,shift="",member=0){
      const mode=practice;
      try{
        const res=await fetch('/festival/export?'+new URLSearchParams({practice:mode,kind,fmt,shift,member}),{method:'POST',headers:{'X-Festival':mode?'practice':'official'}});
        if(res.status===401)return login();
        if(!res.ok)throw Error();
        const a=node('a','');a.download='festival-'+(mode?'practice':'official')+'-'+kind+(member?'-'+member:'')+'.'+fmt;
        a.href=URL.createObjectURL(await res.blob());a.click();setTimeout(()=>URL.revokeObjectURL(a.href),30000);
      }catch{el('notice').textContent='Report unavailable. Check the selected shift and refresh.';}
}

function thankVolunteers(member=0){
  openPanel('Volunteer thank-you');
  const report=editing.postrace;
  const list=report.recognition.filter(r=>r.thanks==='Ready'&&(!member||member===r.id));
  if(!list.length){detail.append(node('p','No eligible volunteers.'));return;}
  review({action:'thanks',member,recipients:list.map(r=>r.id)},
    (practice?'Simulate':'Send by WhatsApp after Meta approval check')+' · '+list.length+' volunteer(s)\n\n'+
    report.body+'\n\n'+list.map(r=>r.name+' #'+r.id).join(', ')+
    '\n\nEach volunteer can receive one thank-you. No certificates are attached.');
}

function postRace(reset){
  const d=state.postrace;
  if(reset){
    const q=input('search',filters.q||'');
    q.placeholder='Name or #ID';q.setAttribute('aria-label','Find a contributor');
    q.oninput=()=>{filters.q=q.value;limit=60;draw();};tools.append(q);
    control('thanks','All thank-you statuses',[...new Set(d.recognition.map(r=>r.thanks))].map(t=>[t,t]));
  }
  const overview=box('Post-race report');
  const grid=node('div','','grid');
  grid.append(field(d.present+' / '+d.assigned,'Volunteers present / assigned or recorded'),
    field(d.checkins,'Duty check-ins'),field(d.absent,'No-show records'),field(d.unknown,'Unmarked duties'));
  overview.append(grid,node('p','Recorded duties include released positions. Each contributor counts once. Unmarked duties are still awaiting an attendance decision.'));
  for(const fmt of ['xlsx','pdf'])overview.append(button('Report · '+(fmt==='xlsx'?'Excel':'PDF'),()=>downloadReport('postrace',fmt)));
  const shifts=node('details','');
  shifts.append(node('summary','Shift breakdown · '+d.shifts.length));
  for(const s of d.shifts)shifts.append(line(field(s.name,s.required===null?'General duty':'Target '+s.required),
    field(s.present+' present',s.absent+' no-shows · '+s.unknown+' unmarked')));
  overview.append(shifts);
  const thanks=box('Thank-you messages');
  const count=d.recognition.filter(r=>r.thanks==='Ready').length;
  const enabled=d.open&&state.notifications.notify_volunteers;
  thanks.append(node('p',d.body),node('p',practice?'Practice only. Messages are simulated and certificates are marked as samples.':
    'Official certificates and sends open on 23 March 2027 SAST. Volunteers opt in with VOLUNTEER THANKS ON. Sending requires Meta approval.'));
  if(!state.notifications.notify_volunteers)thanks.append(node('p','Volunteer notifications are paused in Settings.'));
  if(enabled&&count)thanks.append(button('Review all eligible · '+count,()=>thankVolunteers(),'primary'));
  thanks.append(button('Message log',()=>navigate('Alerts')));
  const q=(filters.q||'').trim().toLowerCase();
  const list=d.recognition.filter(r=>(!filters.thanks||filters.thanks===r.thanks)&&
    (!q||r.name.toLowerCase().includes(q)||String(r.id)===q.replace(/^#/,'')));
  const b=box('Volunteer recognition · '+list.length);
  for(const fmt of ['xlsx','pdf'])b.append(button('Full list · '+(fmt==='xlsx'?'Excel':'PDF'),()=>downloadReport('recognition',fmt)));
  if(d.open&&d.recognition.some(r=>r.named))b.append(button('All named certificates · PDF',()=>downloadReport('certificates','pdf')));
  if(!list.length)b.append(node('p','No matching check-ins. Review Race day or change the filters.'),button('Race day',()=>navigate('Race day')));
  for(const r of list.slice(0,limit)){
    const actions=node('div','','row');
    if(d.open&&r.named)actions.append(button('Certificate',()=>downloadReport('certificates','pdf','',r.id)));
    if(practice&&r.named&&['Ready','No opt-in'].includes(r.thanks)){
      const target=r.thanks==='Ready'?'off':'on';
      actions.append(button('Test opt-'+(target==='on'?'in':'out'),()=>{
        openPanel('Practice only');
        review({action:'testThanksConsent',member:r.id,target},r.name+' · Turn practice thank-you consent '+target);
      }));
    }
    if(enabled&&r.thanks==='Ready')actions.append(button('Review thank-you',()=>thankVolunteers(r.id)));
    b.append(line(field(r.name,r.distinction),node('span',r.duties.join(', ')),field(r.thanks,'Thank-you status'),actions));
  }
  more(b,list.length);
}
