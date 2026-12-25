// The server is the source of truth. This file loads its state into the existing views.
(()=>{
let csrf='',me=null,pid=null,ver=0,saved='',timer=null,chain=Promise.resolve(),working=false;
const api=async(url,method='GET',data)=>{
  const r=await fetch(url,{method,headers:{'Content-Type':'application/json','X-CSRF-Token':csrf},body:data&&JSON.stringify(data)});
  const j=await r.json().catch(()=>({error:'The server did not answer. Your text is still here; try again.'}));
  if(!r.ok){if(r.status===401&&me)showAuth();throw Object.assign(Error(j.error||'Request failed'),{status:r.status,data:j});}
  return j;
};
// One action at a time, with a visible loading state.
async function busy(message,fn){
  if(working)return;working=true;$('#busymsg').textContent=message;$('#busy').hidden=false;
  try{await fn()}catch(e){toast(e.message==='Failed to fetch'?'No connection. Your text is still here; try again.':e.message)}
  finally{working=false;$('#busy').hidden=true}
}
const local=()=>JSON.stringify({edits:S.edits,qs:S.qs,iv:S.iv,ticks:S.ticks,prompt:S.prompt});
function flush(){
  clearTimeout(timer);
  chain=chain.then(async()=>{
    if(!S||!pid||local()===saved)return;
    const sent=local(),id=pid;
    const r=await api('/api/projects/'+id+'/state','PUT',{state:JSON.parse(sent),version:ver});
    if(id===pid){ver=r.version;saved=sent}
  }).catch(e=>toast('Not saved: '+e.message));
  return chain;
}
const later=()=>{clearTimeout(timer);timer=setTimeout(flush,800)};
document.addEventListener('input',()=>S&&later());document.addEventListener('focusout',()=>S&&later());

const asItem=i=>({...i,id:i.key+'@'+i.id,qid:i.id,ai:i.engine==='gemini',ver:[{v:1,quote:i.quote}],
  intent:['Suggestion','Possibility','Question','Preference'].find(f=>i.flags.includes(f))||'Explicit'});
function load(p,tab){
  const keep=S&&pid===p.id?S:{};
  pid=p.id;ver=p.version;
  const st=p.state||{},acc=p.accepted.map(asItem);
  S={text:p.text,name:p.name,time:'',msgs:p.messages,hist:p.history,links:p.links,signoffs:p.signoffs,changes:p.changes,trail:keep.trail,signUrl:keep.signUrl,
    edits:keep.edits||st.edits||{},qs:keep.qs||st.qs||{},iv:keep.iv||st.iv,ticks:keep.ticks||st.ticks||{},
    prompt:keep.prompt!==undefined?keep.prompt:st.prompt,promptNote:keep.promptNote,note:keep.note,linkUrl:keep.linkUrl,suggested:keep.suggested,
    items:acc.filter(i=>i.kind!=='missing'),gaps:acc.filter(i=>i.kind==='missing'),pending:[],tab:tab||keep.tab||'req'};
  if(!keep.items)saved=local();
  const slotState=slots();
  S.pending=p.pending.map(x=>{const r=asItem(x),ok=x.clash.filter(c=>c.status==='accepted'),
    type=x.kind==='contradiction'||x.clash.length?'Contradiction':x.kind==='missing'?'Missing Information':x.kind==='unclear'?'Still Unresolved':
      slotState[x.slot-1]&&slotState[x.slot-1].status==='Settled'?'Newly Introduced Topic':'Newly Confirmed';
    return{id:x.id,type,r,old:ok.length?ok.map(c=>c.label).join('; '):'—',
      why:x.clash.length?'Conflicts with '+(ok.length?'an approved item':'another waiting item')+': '+x.clash.map(c=>c.label).join('; '):
        x.kind==='missing'?'Needed for the brief but not found. Accepting records it as an open question.':
        x.kind==='unclear'?'Vague wording. Accepting records it as unclear, not as a requirement.':'Waiting for your approval.'};});
  $('#req').value=p.text||localStorage.getItem('br_draft')||'';$('#cnt').textContent=$('#req').value.length+' / 5000';
  if(p.text||p.accepted.length||p.pending.length||p.messages.length||S.iv||S.tab==='iv')render();else{$('#wsx').hidden=true}
}

const baseRender=render;
render=function(){
  if(!S)return;
  const open=document.activeElement&&document.activeElement.id,draft=localStorage.getItem('br_reply_'+pid)||'';
  baseRender();
  const rep=$('#rep');if(rep){rep.value=draft;rep.oninput=()=>localStorage.setItem('br_reply_'+pid,rep.value)}
  if(open==='ivc'&&$('#ivc'))$('#ivc').focus();
  later();
};
const baseQlist=qlist;
qlist=function(){return baseQlist().map(q=>{const own=[...S.gaps,...S.items.filter(i=>i.cls==='U')].find(i=>i.slot===q.n&&i.question);return own?{...q,q:own.question}:q})};
const baseBrief=briefDefs;
briefDefs=function(){
  const open=S.gaps.map(i=>'• '+i.label+(i.question?' (ask: '+i.question+')':'')).concat(S.items.filter(i=>i.kind==='contradiction').map(i=>'• Conflicting statement: '+i.label+' (“'+i.quote+'”)'));
  const d=baseBrief();if(open.length)d.splice(d.length-1,0,['Open Items (do not assume)',open.join('\n')]);return d;
};

window.evidence=i=>i.flags.includes('Selection')?'Client’s selection (not their own words): '+esc(i.quote):i.src==='Interview Answer'?'Interview answer (not a client quote): “'+esc(i.quote)+'”':
  (i.src==='Client Link Answer'?'Client’s link answer: ':'Client wrote: ')+'“'+esc(i.quote)+'” '+(verify(i)?'· ✓ found in saved source':'· ✗ not found');

window.approvalsTab=()=>{
  const card=c=>{const r=c.r;return`<div class="it">${bg(c.type==='Contradiction'?'X':c.type.startsWith('Newly')?'C':'U',c.type.toUpperCase())}${bg('M',esc(r.src))}${r.ai?bg('U','AI Suggestion'):r.engine==='rules'?bg('M','Rule-based (Gemini unavailable)'):r.engine==='sample'?bg('M','Sample data'):''}${r.original?bg('U','Edited'):''}
    <div style="margin-top:4px"><b>${esc(r.label)}</b></div>${r.original?`<div class="sm">Original: ${esc(r.original)}</div>`:''}${r.quote?`<div class="q">${evidence(r)}</div>`:''}${r.asked?`<div class="sm">Question: ${esc(r.asked)}</div>`:''}${r.question?`<div class="sm">Follow-up to ask: ${esc(r.question)}</div>`:''}<div class="sm">${esc(c.why)}</div>${r.note?`<div class="it X">${esc(r.note)}</div>`:''}
    ${S.editing===c.id?`<input id="edl" maxlength="400" aria-label="Edit wording" value="${esc(r.label)}"><div class="row" style="margin-top:6px"><button class="p" onclick="saveEdit(${c.id})">Save wording</button><button onclick="S.editing=0;render()">Cancel</button></div>`:
    `<div class="row" style="margin-top:6px"><button class="p" onclick="dec(${c.id},1)">Accept</button><button onclick="S.editing=${c.id};render()">Edit</button><button onclick="dec(${c.id},0)">Reject</button></div>`}</div>`};
  return`${S.note?`<div class="it U">${esc(S.note)}</div>`:''}<p class="sm">Nothing changes the brief until you accept it.</p>${S.pending.length?'<div class="row" style="margin-bottom:8px"><button onclick="allm(1)">Accept all without conflicts</button><button onclick="allm(0)">Reject all</button></div>'+S.pending.map(card).join(''):'<p>Nothing is waiting for approval.</p>'}
  <div class="card"><h2>Paste the client’s latest reply</h2><textarea id="rep" maxlength="5000" aria-label="Client reply" placeholder="e.g. The deadline is next week."></textarea><div class="row" style="margin-top:8px"><button class="p" onclick="merge()">Analyse reply</button></div></div>`;
};

window.checklist=()=>{
  const d=S.items.filter(i=>i.cls==='C'&&!i.flags.includes('Excluded')&&(i.slot===3||i.key.startsWith('feat:')));
  return`<div class="card" style="margin-bottom:12px"><h2>Deliverables checklist</h2>${d.length?d.map(i=>`<label class="ck"><input type="checkbox" data-k="${esc(i.key)}" ${S.ticks[i.key]?'checked':''} onchange="tick(this)">${esc(i.label.replace(/^[^:]+: /,''))}</label>`).join(''):'<p class="sm">Approve pages or features to build the checklist.</p>'}<button onclick="draftOverview()">Draft overview with Gemini</button></div>`;
};
window.tick=box=>{S.ticks[box.dataset.k]=box.checked;flush()};
window.draftOverview=()=>busy('Asking Gemini…',async()=>{
  const r=await api('/api/projects/'+pid+'/prompt','POST',{ai:true});
  const m=r.note.startsWith('AI')&&r.prompt.match(/## Goal\n([\s\S]*?)\n\n/);
  if(!m){toast(r.note||'Approve some items first');return}
  S.edits['Project Overview']=m[1].replace(/^- /gm,'• ');render();toast('AI wording added. Review and edit it.');
});

window.geminiQ=()=>`<div class="row" style="margin-bottom:8px"><button onclick="askGemini()">Suggest a question with Gemini</button></div>${S.suggested?`<div class="it">${bg('U','AI Suggestion')}<b>${esc(S.suggested.question)}</b><div class="sm">${esc(S.suggested.why)}</div><div class="row" style="margin-top:6px"><input placeholder="Client’s answer" aria-label="Client answer to the AI question"><button onclick="merge(this.previousSibling.value,S.suggested.slot||4)">Save answer</button></div></div>`:''}`;
window.askGemini=()=>busy('Asking Gemini…',async()=>{await flush();S.suggested=await api('/api/projects/'+pid+'/question','POST',{});render()});

window.promptTab=()=>`<div class="card"><h2>Build prompt</h2><p class="sm">Only approved items become instructions. Open points are listed under DO NOT GUESS. You can edit the text before copying.</p>${S.promptNote?`<p class="U sm">${esc(S.promptNote)}</p>`:''}<textarea style="min-height:360px" aria-label="Build prompt" oninput="S.prompt=this.value">${esc(S.prompt||'')}</textarea><div class="row" style="margin-top:8px"><button class="p" onclick="regen(false)">${S.prompt?'Regenerate':'Generate'}</button><button onclick="regen(true)">Generate with Gemini wording</button><button onclick="copy(S.prompt||'','Prompt copied')">Copy</button></div></div>${S.trail?`<div class="card"><h2>Proof trail</h2><p class="sm">Click an instruction. This is not part of the copied prompt. Regenerate after new approvals.</p>${S.trail.map(t=>`<details class="it"><summary>${esc(t.text)}</summary><div class="sm"><b>Original message:</b> ${esc(t.original)}<br>${t.question?`<b>Question:</b> ${esc(t.question)}<br>`:''}<b>Client’s answer:</b> ${esc(t.answer||'No separate answer')}<br><b>Approved by:</b> ${esc(t.by)} · ${esc(t.at)}</div></details>`).join('')}</div>`:''}`;
window.regen=ai=>busy(ai?'Asking Gemini…':'Building…',async()=>{
  if(S.prompt&&!confirm('Replace the current prompt, including your edits?'))return;
  const r=await api('/api/projects/'+pid+'/prompt','POST',{ai});S.prompt=r.prompt;S.trail=r.trail;S.promptNote=r.note;render();
});

window.linkTab=()=>{
  const qs=linkQs();
  return`<div class="card"><h2>Send questions to the client</h2><p class="sm">The client needs no account and sees only the project name and the ticked questions. Their answers wait for your approval.</p>${qs.map(q=>`<label class="ck"><input type="checkbox" class="lq" data-n="${q.n}">${esc(qt(q))}</label>`).join('')||'<p class="sm">No open questions.</p>'}<div class="row"><label>Expires in <select id="days"><option value="1">1 day</option><option value="3">3 days</option><option value="7" selected>7 days</option><option value="14">14 days</option></select></label><button class="p" onclick="makeLink()">Create link</button></div>
  ${S.linkUrl?`<div class="it" style="margin-top:10px"><b>Copy this link now. It is shown only once.</b><div><a href="${esc(S.linkUrl)}" target="_blank" rel="noopener" style="color:var(--cy)">${esc(S.linkUrl)}</a></div><button onclick="copy(S.linkUrl,'Link copied')">Copy link</button></div>`:''}</div>
  <h3 class="gh">Links</h3>${S.links.map(l=>`<div class="it sm">${l.count} question(s) · ${l.revoked?'Revoked':l.expired?'Expired':'Active until '+new Date(l.expires*1000).toLocaleString()} ${!l.revoked&&!l.expired?`<button onclick="revoke(${l.id})">Revoke</button>`:''}</div>`).join('')||'<p class="sm">None yet.</p>'}<button onclick="openProject(${pid},'rm')">Check for new answers</button>${signCard()}`;
};
window.makeLink=()=>{
  const chosen=[...document.querySelectorAll('.lq:checked')].map(x=>{const q=linkQs().find(q=>q.n==x.dataset.n);return{slot:q.n,text:qt(q)}});
  if(!chosen.length){toast('Tick at least one question');return}
  const days=Number($('#days').value);
  busy('Creating link…',async()=>{const r=await api('/api/projects/'+pid+'/links','POST',{questions:chosen,days});S.linkUrl=location.origin+r.path;load(r.project)});
};
window.revoke=id=>{if(confirm('Revoke this link? The client can no longer use it.'))busy('Revoking…',async()=>{const r=await api('/api/projects/'+pid+'/links/'+id,'DELETE');S.linkUrl='';load(r.project)})};

const linkQs=()=>{
  const qs=qlist().filter(q=>!(S.qs[q.n]||{}).rm&&!(S.qs[q.n]||{}).res);
  [...S.items,...S.pending.map(p=>p.r)].filter(i=>i.cls==='U'&&(i.slot===5||i.slot===14)&&!qs.some(q=>q.n===i.slot))
    .forEach(i=>qs.some(q=>q.n===i.slot)||qs.push({n:i.slot,q:i.slot===5?'Which design style do you mean?':'By what date, or within how long?'}));
  return qs;
};
const signCard=()=>`<div class="card"><h2>Client sign-off</h2><p class="sm">Sends approved lines, and lists open points as not agreed. A confirmation record, not a legal signature.</p><button class="p" onclick="makeSign()">Create sign-off link (7 days)</button>${S.signUrl?`<div class="it"><b>Shown only once:</b> ${esc(S.signUrl)} <button onclick="copy(S.signUrl,'Link copied')">Copy link</button></div>`:''}
${S.changes.length?`<h3 class="gh">Changed after sign-off</h3><p class="sm">Approve changes, then send a new sign-off.</p>${S.changes.map(c=>`<div class="it sm"><b>Agreed:</b> ${esc(c.agreed)}<br><b>Now:</b> ${esc(c.now)}</div>`).join('')}`:''}
${S.signoffs.map(s=>s.signed?`<details class="it sm"><summary>Locked record, ${esc(s.signed)}</summary>${s.record.lines.map(l=>`<div>${l.ok?'Yes':'No'}: ${esc(l.text)} ${esc(l.comment)}</div>`).join('')}${s.record.open.map(o=>`<div>Not agreed: ${esc(o)}</div>`).join('')}</details>`:`<div class="it sm">${s.revoked?'Revoked':s.expired?'Expired':`Waiting for client <button onclick="revokeSign(${s.id})">Revoke</button>`}</div>`).join('')}</div>`;
window.makeSign=()=>busy('Creating link…',async()=>{await flush();const r=await api('/api/projects/'+pid+'/signoffs','POST',{days:7});S.signUrl=location.origin+r.path;load(r.project)});
window.revokeSign=id=>{if(confirm('Revoke this sign-off link?'))busy('Revoking…',async()=>{const r=await api('/api/projects/'+pid+'/signoffs/'+id,'DELETE');S.signUrl='';load(r.project)})};

// ---------- approval queue ----------
async function decide(id,action,replace){
  try{return await api('/api/projects/'+pid+'/items/'+id,'POST',{action,replace})}
  catch(e){
    if(e.status!==409||!e.data.conflict||replace!==undefined)throw e;
    if(!confirm('This contradicts what you already approved:\n\n'+e.data.conflict.join('\n')+'\n\nReplace it? History keeps both.'))return null;
    return decide(id,action,true);
  }
}
dec=(id,ok)=>busy('Saving…',async()=>{const r=await decide(id,ok?'accept':'reject');if(r){load(r.project);toast(ok?'Accepted':'Rejected')}});
allm=ok=>{const ids=S.pending.filter(p=>!ok||p.type!=='Contradiction').map(p=>p.id);busy('Saving…',async()=>{let skipped=0;
  for(const id of ids){try{const r=await api('/api/projects/'+pid+'/items/'+id,'POST',{action:ok?'accept':'reject'});load(r.project)}catch(e){if(e.status!==409)throw e;skipped++}}
  const left=S.pending.length;toast(left?left+' item(s) still need your decision'+(skipped?' (conflicts)':''):'Done');})};
window.saveEdit=id=>{const label=$('#edl').value;busy('Saving…',async()=>{const r=await api('/api/projects/'+pid+'/items/'+id,'POST',{action:'edit',label});S.editing=0;load(r.project)})};

// ---------- sources ----------
const rulesFor=(t,src)=>{RC=0;const keep=S;S=S||{items:[]};try{return extract(t,src)}finally{S=keep}};
async function send(data,tab){
  const r=await api('/api/projects/'+pid+'/sources','POST',data);
  load(r.project,tab);S.note=[r.note,r.cached?'Unchanged text: saved AI result reused.':'',r.dropped?r.dropped+' finding(s) discarded because their evidence did not check out.':''].filter(Boolean).join(' · ');
  render();toast(r.added?r.added+' item(s) await your approval':'Saved. No new findings.');
}
analyse=function(){
  const t=$('#req').value.trim();
  if(!t){$('#err').textContent='Please paste a request first.';return}$('#err').textContent='';
  localStorage.setItem('br_draft',t);
  busy('Analysing with Gemini… this can take up to a minute',async()=>{
    await flush();
    if(!pid||(S&&S.text&&S.text!==t))await create(t.slice(0,40));
    await send({kind:'message',text:t,candidates:rulesFor(t,'request')},'rm');
    localStorage.removeItem('br_draft');$('#wsx').scrollIntoView();
  });
};
merge=function(a,qn){
  const t=(typeof a==='string'?a:($('#rep')||{value:''}).value).trim();
  if(!t){toast('Type or paste the client’s message first');return}
  busy('Analysing the reply…',async()=>{
    await flush();
    const c=rulesFor(t,'reply');if(qn&&!c.some(r=>r.slot===qn&&r.cls==='C'))c.push(direct(t,qn));
    if(qn){S.qs[qn]=Object.assign(S.qs[qn]||{},{answer:t,st:'received'});await flush()}
    await send({kind:'reply',text:t,slot:qn,question:qn?T[qn-1]:'',candidates:c},'rm');
    localStorage.removeItem('br_reply_'+pid);if($('#rep'))$('#rep').value='';
  });
};

// ---------- guided interview ----------
function prune(){const v=S.iv;v.order.slice().forEach(id=>{const q=QB.find(x=>x.id===id);if(q&&id!=='cat'&&!q.when(ctx())){delete v.ans[id];v.order=v.order.filter(x=>x!==id)}})}
ivAns=function(id,o,txt){
  const q=QB.find(x=>x.id===id),text=o!=null?q.opts[o].t:txt;
  const slot=id==='cat'?0:(q.slot||4);
  let c;
  if(o!=null)c=q.opts[o].s.map(s=>({key:s[0],slot:s[1],label:s[2],cls:s[4]||'C',flags:s[3]?['Excluded']:[]}));
  else if(id==='cat')c=[{key:'type',slot:0,label:'Project type: '+text,cls:'C',flags:[]}];
  else{c=rulesFor(text,'reply').filter(i=>i.slot>0);if(!c.length)c=[direct(text,slot)];c=c.map(i=>({...i,quote:text}))}
  if(o==null)c=c.map(i=>({...i,quote:text}));
  busy('Saving your answer…',async()=>{
    await flush();
    await send({kind:'interview',text,question:q.text,qid:id,slot,choice:o!=null,candidates:c},'iv');
    const v=S.iv;if(id==='cat')v.cat=o!=null?['food','ecom','portfolio','edu'][o]:(catText(text)||'biz');
    if(id==='design')v.fu.design=c.some(r=>r.cls==='U');if(id==='design_fu')v.fu.design=false;
    v.ans[id]={opt:o,text};if(!v.order.includes(id))v.order.push(id);v.view=null;prune();render();await flush();
  });
};
ivStop=function(){S.iv.stopped=true;render();toast('Interview paused. Your answers are saved.')};
ivSkip=function(id){const v=S.iv;v.ans[id]={skipped:true,text:'Skipped'};if(!v.order.includes(id))v.order.push(id);v.view=null;render()};

// ---------- projects ----------
function blank(){S=null;pid=null;$('#wsx').hidden=true;$('#wsx').innerHTML='';$('#req').value=localStorage.getItem('br_draft')||''}
async function list(){
  const {projects}=await api('/api/projects');
  $('#plist').innerHTML=(projects.length?'':'<option value="">No projects yet</option>')+projects.map(p=>`<option value="${p.id}">${esc(p.name)}</option>`).join('');
  if(pid)$('#plist').value=pid;
  return projects;
}
async function create(name){const p=await api('/api/projects','POST',{name});S=null;pid=null;load(p,'req');await list()}
window.openProject=(id,tab)=>busy('Loading…',async()=>{await flush();const p=await api('/api/projects/'+id);if(pid!==id)S=null;load(p,tab);$('#plist').value=id});
$('#plist').onchange=e=>e.target.value&&openProject(Number(e.target.value));
$('#pnew').onclick=()=>{const n=prompt('Project name');if(n&&n.trim())busy('Creating…',async()=>{await flush();localStorage.removeItem('br_draft');await create(n.trim())})};
$('#pren').onclick=()=>{if(!pid)return toast('Open a project first');const n=prompt('New name',S.name);if(n&&n.trim())busy('Renaming…',async()=>{load(await api('/api/projects/'+pid,'PATCH',{name:n.trim()}));await list()})};
$('#pdel').onclick=()=>{if(!pid)return toast('Open a project first');if(confirm('Delete “'+S.name+'” with all its messages, approvals and links? This cannot be undone.'))busy('Deleting…',async()=>{clearTimeout(timer);await chain;await api('/api/projects/'+pid,'DELETE',{confirm:true});localStorage.removeItem('br_reply_'+pid);blank();const p=await list();if(p.length)load(await api('/api/projects/'+p[0].id),'req')})};
$('#preset').onclick=()=>{if(confirm('Reset the shared demo to its sample project?'))busy('Resetting…',async()=>{clearTimeout(timer);await api('/api/demo/reset','POST',{});blank();await enter()})};
$('#iv0').onclick=()=>busy('Starting…',async()=>{await flush();await create('Guided interview');S.iv={ans:{},order:[],fu:{}};S.tab='iv';render();$('#wsx').scrollIntoView()});

// ---------- session ----------
function show(signedIn){$('#auth').hidden=signedIn;['#pbar','#try','#how'].forEach(x=>$(x).hidden=!signedIn);if(!signedIn){$('#wsx').hidden=true;$('#who').textContent=''}}
async function showAuth(){me=null;clearTimeout(timer);S=null;pid=null;$('#wsx').innerHTML='';const m=await api('/api/me');csrf=m.csrf;show(false);
  $('#demobox').hidden=!m.demo;if(m.demo)$('#democred').textContent='Username: '+m.demo.username+' · Password: '+m.demo.password}
async function enter(){
  const m=await api('/api/me');csrf=m.csrf;if(!m.user)return showAuth();me=m.user;show(true);
  $('#who').innerHTML=`${esc(me)} <button id="out">Sign out</button>`;
  $('#out').onclick=()=>busy('Signing out…',async()=>{await flush();await api('/api/logout','POST',{});Object.keys(localStorage).filter(k=>k.startsWith('br_')).forEach(k=>localStorage.removeItem(k));$('#req').value='';await showAuth()});
  $('#preset').hidden=me!=='demo';
  const p=await list();if(p.length){load(await api('/api/projects/'+p[0].id),'req')}else blank();
}
async function signIn(url,username,password){
  $('#autherr').textContent='';
  try{const r=await api(url,'POST',{username,password});csrf=r.csrf;$('#pass').value='';await enter()}catch(e){$('#autherr').textContent=e.message}
}
$('#authf').onsubmit=e=>{e.preventDefault();signIn('/api/login',$('#user').value,$('#pass').value)};
$('#reg').onclick=()=>signIn('/api/register',$('#user').value,$('#pass').value);
$('#demobtn').onclick=async()=>{const m=await api('/api/me');csrf=m.csrf;signIn('/api/login',m.demo.username,m.demo.password)};
enter().catch(()=>{$('#auth').hidden=false;$('#autherr').textContent='Cannot reach the server.'});
})();
