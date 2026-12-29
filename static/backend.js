// The server is the source of truth. This file loads its state into the existing views.
(()=>{
let csrf='',me=null,meProfile=null,pid=null,ver=0,saved='',timer=null,chain=Promise.resolve(),working=false,allProjects=[],hasGemini=false,geminiStatus=null,micRec=null,micChunks=[];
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
const local=()=>JSON.stringify({edits:S.edits,qs:S.qs,iv:S.iv,ticks:S.ticks,prompt:S.prompt,est:S.est});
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

function clearProjectLinkStorage(targetPid){
  try{
    if(targetPid!=null)sessionStorage.removeItem('br_link_'+targetPid);
    else Object.keys(sessionStorage).filter(k=>k.startsWith('br_link_')).forEach(k=>sessionStorage.removeItem(k));
  }catch(e){}
}
const asItem=i=>({...i,id:i.key+'@'+i.id,qid:i.id,ai:i.engine==='gemini',ver:[{v:1,quote:i.quote}],
  intent:['Suggestion','Possibility','Question','Preference'].find(f=>i.flags.includes(f))||'Explicit'});
function load(p,tab){
  const keep=S&&pid===p.id?S:{};
  if(pid&&pid!==p.id)clearProjectLinkStorage(pid);
  if(pid!==p.id){UI.rpOpen=false;UI.userClosedBrief=false;}
  pid=p.id;ver=p.version;
  const st=p.state||{},acc=p.accepted.map(asItem);
  let rememberedLink=keep.linkUrl||'';
  if(!rememberedLink){try{rememberedLink=sessionStorage.getItem('br_link_'+p.id)||'';}catch(e){}}
  if(rememberedLink&&Array.isArray(p.links)&&p.links.length&&!p.links.some(l=>!l.revoked&&!l.expired)){rememberedLink='';clearProjectLinkStorage(p.id);}
  const persistedSq=(st.smart_qs&&Array.isArray(st.smart_qs.questions)&&st.smart_qs.questions.length)?st.smart_qs:null;
  const keepSq=(keep.smartQs&&keep.smartQs.mode!=='rules')?keep.smartQs:null;
  S={text:p.text,name:p.name,time:'',msgs:p.messages,hist:p.history,links:p.links,signoffs:p.signoffs,changes:p.changes,
    notNeeded:p.not_needed||[],slotPriorities:st.slot_priorities||{},
    alerts:keep.deepAlerts||p.alerts||[],change_requests:p.change_requests||[],
    trail:keep.trail,tasks:keep.tasks,signUrl:keep.signUrl,crUrl:keep.crUrl,readings:keep.readings||{},scopeCheck:keep.scopeCheck,
    smartQs:persistedSq||keepSq||keep.smartQs||null,smartQsSig:keep.smartQsSig||'',smartQsLoading:false,qNotice:keep.qNotice||'',
    edits:keep.edits||st.edits||{},qs:keep.qs||st.qs||{},iv:keep.iv||st.iv,ticks:keep.ticks||st.ticks||{},
    est:keep.est!==undefined?keep.est:st.est,
    prompt:keep.prompt!==undefined?keep.prompt:st.prompt,promptNote:keep.promptNote,note:keep.note,linkUrl:rememberedLink,suggested:keep.suggested,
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
  if($('#plist'))$('#plist').value=pid?String(pid):'';
  renderProjectList();
  if(hasWork()){
    render();
  }else{
    $('#wsx').hidden=true;$('#wsx').innerHTML='';
    $('#try').hidden=false;$('#how').hidden=false;
    renderSidebarNav();syncShellChrome();
  }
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

const PRIO_MAP={0:'P1',1:'P1',3:'P1',4:'P1',13:'P1',14:'P1',5:'P2',7:'P2',8:'P2',9:'P2',10:'P2',11:'P2',15:'P2',2:'P3',6:'P3',12:'P3'};
const Q_LABEL={
  0:'What type of product do you want to build?',1:'What is the main goal of this project?',2:'Who is the target audience?',
  3:'Which pages or sections are needed?',4:'Which features must be included?',5:'What design style or colour scheme do you prefer?',
  6:'Do you have branding or a logo?',7:'Who will provide the written text and copy?',8:'Who will supply images and media?',
  9:'Which user roles and permissions are needed?',10:'Does this project require login or authentication?',
  11:'What third-party integrations or APIs are needed?',12:'What platform or technology should be used?',
  13:'What is your budget range?',14:'What is the target deadline?',15:'Who owns hosting, testing, and approvals?'
};
const ORIGIN_LABEL={'client_message':'Original Client Message','client_answer':'Client Answer','developer_entry':'Developer Entry','signoff_feedback':'Sign-off Feedback'};
const STATUS_INFO={
  green:{cls:'st-green',label:'Confirmed (Client Message)'},
  blue:{cls:'st-blue',label:'Confirmed (Client Answer)'},
  purple:{cls:'st-purple',label:'Confirmed (Developer Entry)'},
  orange:{cls:'st-orange',label:'Waiting for Approval'},
  red:{cls:'st-red',label:'Needs Answer / Unclear'}
};

const RULE_SUGGESTIONS_JS={
  0:['Business / Brochure Website','Web Application / Dashboard','E-commerce Store','Mobile App'],
  1:['Generate leads and enquiries','Showcase work / information','Sell products or take bookings','Manage internal users & data'],
  2:['Local retail customers','Business / B2B clients','Students / learners','General public visitors'],
  3:['Home, About, Contact','Home, About, Services, Contact','Home, Catalog, Detail, Contact','Home, Dashboard, Profile, Settings'],
  4:['Contact form & enquiry alerts','Online ordering & checkout','Booking / appointment calendar','Search, filters & admin panel'],
  5:['Clean minimal light theme','Modern dark sleek style','Bold & colourful showcase','Classic corporate layout'],
  6:['Client will supply logo & brand colours','Minimal logo & palette needed','Match existing social pages'],
  7:['Client will provide all text','Developer drafts copy, client reviews','Reuse content from old site'],
  8:['Client will provide photos/videos','Use clean stock photos temporarily','Developer handles graphics & icons'],
  9:['Public visitors + single admin','Customers + staff roles','Guests only (no user accounts)'],
  10:['No login needed (public site)','Email & password sign-in','Admin-only login'],
  11:['None needed in v1','Email notifications only','Payment gateway + maps'],
  12:['No preference (developer recommends)','Python / Flask + SQLite','Static HTML/CSS/JS'],
  13:['Under ₹25,000','₹25,000 – ₹75,000','₹75,000 – ₹2,00,000','Flexible based on scope'],
  14:['Within 2 weeks','Within 1 month','Specific calendar date (YYYY-MM-DD)'],
  15:['Client provides domain & approvals','Developer deploys, client tests','Shared ownership']
};
function instantRuleQuestions(){
  const nn=new Set(S&&S.notNeeded||[]);
  const unclear=new Set((S&&S.items||[]).filter(i=>i.kind!=='requirement').map(i=>i.slot));
  const settled=new Set((S&&S.items||[]).filter(i=>i.kind==='requirement'&&!unclear.has(i.slot)&&!(i.slot===14&&needsExactDateJs(i))).map(i=>i.slot));
  const order=[1,3,4,13,14,0,5,7,8,9,10,11,15,2,6,12],out=[];
  for(const slot of order){
    if(out.length>=8)break;
    if(nn.has(slot)||settled.has(slot))continue;
    let q=Q_LABEL[slot]||('Clarify '+(slot===0?'Project Type':SL[slot-1]));
    if(slot===14){
      const relItem=(S&&S.items||[]).find(i=>i.slot===14&&i.kind==='requirement'&&needsExactDateJs(i));
      if(relItem)q='What is the exact target launch date (YYYY-MM-DD) instead of “'+String(relItem.quote||relItem.label).slice(0,50)+'”?';
    }
    const prio=(S&&S.slotPriorities&&S.slotPriorities[String(slot)])||PRIO_MAP[slot]||'P3';
    out.push({question:q,slot,category:slot===0?'Project Type':(SL[slot-1]||'Project'),priority:prio,why:WHY_SLOT[slot]||'',suggestions:RULE_SUGGESTIONS_JS[slot]||[],source_mode:'Rule Mode'});
  }
  return{questions:out,mode:'rules'};
}
function ensureSmartQsLoaded(){
  if(!S||!pid)return;
  const sig=S.items.map(i=>i.id+':'+i.label).join('|')+'|'+S.pending.length+'|'+(S.notNeeded||[]).join(',');
  if(S.smartQs&&(S.smartQs.mode==='gemini'||S.smartQs.mode==='hybrid'))return;
  if(!geminiStatus||!geminiStatus.connected){
    if(!S.smartQs||S.smartQsSig!==sig){S.smartQsSig=sig;S.smartQs=instantRuleQuestions();}
    return;
  }
  if(!S.smartQsLoading&&S.smartQsSig!==sig){
    S.smartQsSig=sig;
    S.smartQsLoading=true;
    setTimeout(()=>loadSmartQuestions(false),20);
  }
}

window.reqTab=()=>{
  const sl=slots(),RL=rel(sl),nn=new Set(S.notNeeded||[]);
  const rows=[],coveredSlots=new Set();
  const normVal=s=>cleanRepeatedLabel(s).replace(/^[^:]{1,40}:\s*/,'')||'—';
  const reqNameOf=i=>{
    const m=String(i.label||'').match(/^([^:]{1,40}):/);
    if(m&&!['Feature','Page','Requirement'].includes(m[1]))return m[1];
    return i.slot===0?'Project Type':(SL[i.slot-1]||m&&m[1]||'Requirement');
  };
  S.items.forEach(i=>{
    coveredSlots.add(i.slot);
    const col=(i.kind!=='requirement'||(i.clash&&i.clash.length))?'red':(i.status_color||(i.origin_type==='developer_entry'?'purple':i.origin_type==='client_answer'?'blue':'green'));
    const stInfo=col==='red'&&((i.clash&&i.clash.length)||i.kind==='contradiction')?{cls:'st-red',label:'Conflict — Needs Review'}:col==='red'?{cls:'st-red',label:'Unclear — Needs Clarification'}:(STATUS_INFO[col]||STATUS_INFO.green);
    rows.push({
      prio:i.priority||(S.slotPriorities&&S.slotPriorities[String(i.slot)])||PRIO_MAP[i.slot]||'P3',
      name:reqNameOf(i),
      qLabel:i.question_label||Q_LABEL[i.slot]||'Project requirement',
      value:i.value_display||normVal(i.label),
      st:stInfo,
      src:ORIGIN_LABEL[i.origin_type]||srcLabel(i.src),
      item:i,
      sortSlot:i.slot
    });
  });
  S.pending.forEach(p=>{
    const r=p.r;
    coveredSlots.add(r.slot);
    rows.push({
      prio:r.priority||(S.slotPriorities&&S.slotPriorities[String(r.slot)])||PRIO_MAP[r.slot]||'P3',
      name:reqNameOf(r),
      qLabel:r.question_label||Q_LABEL[r.slot]||'Pending proposal',
      value:r.value_display||normVal(r.label),
      st:{cls:'st-orange',label:'Waiting for Approval'},
      src:srcLabel(r.src),
      item:r,
      pendingObj:p,
      sortSlot:r.slot
    });
  });
  RL.filter(s=>(s.status==='Missing'||(s.status==='Needs Clarification'&&!s.u.length))&&!coveredSlots.has(s.n)&&!nn.has(s.n)).forEach(s=>{
    rows.push({
      prio:(S.slotPriorities&&S.slotPriorities[String(s.n)])||PRIO_MAP[s.n]||'P3',
      name:s.name,
      qLabel:Q_LABEL[s.n]||'Open question',
      value:'—',
      st:{cls:'st-red',label:'Needs Answer'},
      src:'Not answered yet',
      missingSlot:s,
      sortSlot:s.n
    });
  });
  const confCount=S.items.filter(i=>i.cls==='C'&&!(i.clash&&i.clash.length)).length;
  const waitCount=S.pending.length;
  const needCount=rows.filter(r=>r.st.cls==='st-red').length;
  const prioCtrl=(prio,itemId,slot)=>{
    const arg=itemId!=null?`${itemId},null`:`null,${slot}`;
    return`<div class="row" style="margin-top:8px"><label class="sm" style="display:flex;align-items:center;gap:8px"><b>Priority:</b> <select aria-label="Change requirement priority" onchange="setReqPriority(${arg},this.value)"><option value="P1" ${prio==='P1'?'selected':''}>P1 — Must Have</option><option value="P2" ${prio==='P2'?'selected':''}>P2 — Important</option><option value="P3" ${prio==='P3'?'selected':''}>P3 — Nice to Have</option></select></label></div>`;
  };
  const renderRow=r=>{
    const i=r.item,m=r.missingSlot;
    const prioCls=r.prio==='P1'?'X':r.prio==='P2'?'U':'M';
    let body='';
    if(i){
      const linked=(i.linked_sources&&i.linked_sources.length)?`<div class="sm" style="margin-top:6px"><b>Linked sources (${i.linked_sources.length}):</b>`+i.linked_sources.map(ls=>`<div>• ${esc(srcLabel(ls.source))}${ls.contributor?' ('+esc(ls.contributor)+')':''}: “${esc(ls.quote)}” · ${esc(ls.created||'')}</div>`).join('')+'</div>':'';
      const revs=(i.revisions&&i.revisions.length)?`<div class="sm" style="margin-top:6px"><b>Previous approved version(s):</b>`+i.revisions.map(rv=>`<div>• v${rv.revision} (${esc(rv.rid)}): ${esc(rv.label)}${rv.approver?' · approved by '+esc(rv.approver):''}${rv.decided_at?' on '+esc(rv.decided_at):''}</div>`).join('')+'</div>':'';
      const itemHist=(i.history&&i.history.length)?i.history:(S.hist||[]).filter(hh=>hh.rid===i.rid);
      body=`<div class="req-body">
        <div class="q">${i.quote?evidence(i):'No verbatim quote recorded.'}</div>
        ${i.original?`<div class="sm" style="margin-top:4px"><b>Original value:</b> ${esc(i.original)}</div>`:''}
        <div class="sm" style="margin-top:6px"><b>Contributor:</b> ${esc(i.contributor||'Client')} · <b>Captured:</b> ${esc(i.created_at||'—')}</div>
        <div class="sm"><b>Approver:</b> ${esc(i.approver||'Waiting for approval')} · <b>Approved date:</b> ${esc(i.decided_at||'Pending')} · <b>Revision:</b> v${i.revision||1}${i.reapproval_pending?' (Edited revision pending in Approvals)':''}</div>
        ${prioCtrl(r.prio,i.qid,null)}
        ${linked}${revs}
        <div class="req-hist"><div class="sm" style="font-weight:700;margin-bottom:4px">Approval history</div>${itemHist.length?itemHist.map(hh=>`<div class="sm">• ${esc(hh.t)}: <b>${esc(hh.type)}</b>${hh.prev&&hh.prev!=='—'?` — ${esc(hh.prev)} → ${esc(hh.next)}`:''} (${esc(srcLabel(hh.src))})</div>`).join(''):`<div class="sm">• ${esc(i.status==='pending'?'Queued for approval':'Confirmed in project')} (${esc(i.created_at||'—')})</div>`}</div>
      </div>`;
    }else if(m){
      body=`<div class="req-body"><div class="sm"><b>Why this matters:</b> ${esc(WHY_SLOT[m.n]||'Needed to complete the project scope.')}</div><div class="sm" style="margin-top:4px"><b>Status:</b> Not yet answered — answer in the Questions tab.</div>${prioCtrl(r.prio,null,m.n)}</div>`;
    }
    return`<details class="it req-card"><summary><div class="req-row-sum"><div class="req-name-cell"><b>${esc(r.name)}</b><div class="sm">${esc(r.qLabel)}</div></div><div class="req-val-cell"><b>${esc(r.value)}</b></div><div class="sm req-src-cell">${esc(r.src)}</div><div class="req-prio-cell"><span class="b ${prioCls} prio-badge">${esc(r.prio)}</span></div><div class="req-status-cell"><span class="b ${r.st.cls}">${esc(r.st.label)}</span>${i&&i.changed_after_signoff?'<span class="b U">Changed after sign-off</span>':''}</div></div></summary>${body}</details>`;
  };
  const renderGroup=(title,desc,prio,collapsed)=>{
    const list=rows.filter(r=>r.prio===prio).sort((a,b)=>a.sortSlot-b.sortSlot);
    const emptyNote=`<div class="it sm" style="margin-bottom:8px">No requirements in ${esc(title)} yet.</div>`;
    return`<details class="req-group" ${collapsed?'':'open'}><summary>${esc(title)} (${list.length}) <span class="req-group-desc">${esc(desc)}</span></summary>${list.length?list.map(renderRow).join(''):emptyNote}</details>`;
  };
  const actionBtn=waitCount>0
    ?`<button type="button" class="p" onclick="selectView('rm')">Review items</button>`
    :`<button type="button" class="p" onclick="selectView('q')">Get answers</button>`;
  return`<div class="view-head"><div><h2>Requirements</h2><p>Read-only ledger of approved requirements, pending approvals, and open questions.</p></div><div class="row">${actionBtn}</div></div>
  <div class="req-counters">
    <div class="req-counter c-green"><span class="sm">Confirmed</span><strong>${confCount}</strong></div>
    <div class="req-counter c-orange"><span class="sm">Waiting for approval</span><strong>${waitCount}</strong></div>
    <div class="req-counter c-red"><span class="sm">Need answer</span><strong>${needCount}</strong></div>
  </div>
  ${renderGroup('P1 — Must Have','Critical for launch','P1',false)}${renderGroup('P2 — Important','Important for the project','P2',false)}${renderGroup('P3 — Nice to Have','Optional, may be useful in future','P3',false)}`;
};
window.setReqPriority=(itemId,slot,priority)=>busy('Saving priority…',async()=>{
  const payload=itemId!=null?{item_id:Number(itemId),priority}:{slot:Number(slot),priority};
  const r=await api('/api/projects/'+pid+'/priority','POST',payload);
  load(r.project,'req');
  toast('Priority updated to '+priority);
});

function visibleSmartQuestions(){
  const nnSet=new Set((S&&S.notNeeded)||[]);
  return((S&&S.smartQs&&S.smartQs.questions)||[]).filter(q=>!nnSet.has(q.slot));
}
window.questionsTab=()=>{
  ensureSmartQsLoaded();
  const sq=S.smartQs;
  const nn=S.notNeeded||[];
  const qs=visibleSmartQuestions();
  const modeLabel=sq?(sq.mode==='gemini'?'Gemini Mode':sq.mode==='hybrid'?'Gemini + Basic Mode':'Basic Mode'):'Basic Mode';
  const modeCls=(sq&&(sq.mode==='gemini'||sq.mode==='hybrid'))?'C':'U';
  const linkCard=`<div class="card" style="margin-bottom:14px">
    <div class="row" style="justify-content:space-between">
      <div><b>Create client link</b><div class="sm">Select questions below to let the client answer without an account. Answers go to Approvals.</div></div>
      <div class="row"><label class="sm">Expires <select id="qDays"><option value="1">1 day</option><option value="3">3 days</option><option value="7" selected>7 days</option><option value="14">14 days</option></select></label><button type="button" id="makeLinkBtn" class="p" onclick="makeLinkFromQuestions()">Create client link</button></div>
    </div>
    ${S.linkUrl?`<div class="it" style="margin-top:10px;border-color:var(--ok-bd)"><b>Shareable link:</b><div style="margin:4px 0;word-break:break-all"><a href="${esc(S.linkUrl)}" target="_blank" rel="noopener" style="color:var(--accent)">${esc(S.linkUrl)}</a></div><div class="row"><button type="button" onclick="copy(S.linkUrl,'Link copied')">Copy link</button><button type="button" class="p" onclick="window.open(S.linkUrl,'_blank','noopener')">Open</button><button type="button" onclick="copyInvite(S.linkUrl,'link')">Copy invite message</button></div></div>`:''}
    ${S.links&&S.links.length?`<div style="margin-top:10px"><div class="sm" style="font-weight:700;margin-bottom:4px">Client link status</div>${S.links.map(l=>`<div class="it sm" style="margin-bottom:6px">${l.count} question(s) · ${l.revoked?'Revoked':l.expired?'Expired':(l.submitted?'':'Waiting for client · ')+'Active until '+new Date(l.expires*1000).toLocaleString()} ${!l.revoked&&!l.expired?`<button type="button" onclick="revoke(${l.id})">Revoke</button>`:''}${l.submitted?`<div style="margin-top:6px"><b style="color:#067a55">✓ Client submitted the form successfully</b> · ${esc(l.submitted)} <button type="button" class="p" onclick="goApprove()">Review &amp; approve answers</button></div>`:''}</div>`).join('')}</div>`:''}
  </div>`;
  const qCards=qs.length?qs.map((q,idx)=>{
    const sugs=(q.suggestions&&q.suggestions.length)?`<div class="sug-row">${q.suggestions.map((sg,si)=>`<button type="button" class="sug-chip" onclick="pickQuestionSuggestion(${idx},${si})">${esc(sg)}</button>`).join('')}</div>`:'';
    const qp=(S.slotPriorities&&S.slotPriorities[String(q.slot)])||q.priority||'P3';
    return`<div class="it" data-qslot="${q.slot}">
      <div class="row" style="justify-content:space-between">
        <div class="row" style="gap:6px"><span class="b ${qp==='P1'?'X':qp==='P2'?'U':'M'} prio-badge">${esc(qp)}</span><span class="b M">${esc(q.category)}</span><span class="sm">${esc(q.source_mode||'Basic Mode')}</span></div>
        <div class="row"><label class="ck" style="margin:0"><input type="checkbox" class="qlcb" data-n="${q.slot}" data-qidx="${idx}" checked><span>Include in link</span></label><button type="button" onclick="markNotNeeded(${q.slot},true)">Not needed</button></div>
      </div>
      <div style="font-weight:650;margin-top:6px">${esc(q.question)}</div>
      <div class="sm" style="margin-top:2px">${esc(q.why||'')}</div>
      ${sugs}
      <div class="row" style="margin-top:8px">
        <select id="qRole_${idx}" aria-label="Entry source" style="width:auto">
          <option value="client_answer">Client answer</option>
          <option value="developer_entry">Developer entry</option>
        </select>
        <input id="qAns_${idx}" placeholder="Type answer or click a suggestion above…" aria-label="Answer question" onkeydown="if(event.keyCode===13){event.preventDefault();submitQuestionAnswer(${idx});}">
        <button type="button" class="p" onclick="submitQuestionAnswer(${idx})">Save to Approvals</button>
      </div>
    </div>`;
  }).join(''):`<div class="card"><p class="sm" style="margin:0">${sq?'No unanswered relevant questions remain.':'Generating context-aware questions…'}</p></div>`;
  const nnCard=nn.length?`<details class="card" style="margin-top:14px"><summary style="cursor:pointer;font-weight:650">Not needed (${nn.length}) — click to restore</summary><div style="margin-top:10px">${nn.map(s=>`<div class="it sm" style="display:flex;align-items:center;justify-content:space-between;gap:8px"><div><b>${esc(s===0?'Project Type':(SL[s-1]||('Requirement #'+s)))}</b><div class="sm">${esc(Q_LABEL[s]||'')}</div></div><button type="button" onclick="markNotNeeded(${s},false)">Restore</button></div>`).join('')}</div></details>`:'';
  const noticeHtml=S.qNotice?`<div class="it sm" style="border-color:var(--warn-bd);margin-bottom:12px">${esc(S.qNotice)}</div>`:'';
  return`<div class="view-head"><div><h2>Questions</h2><p>The only place to answer open questions. Every answer goes to Approvals — nothing is auto-approved.</p></div><div class="row"><span class="b ${modeCls}">${esc(modeLabel)}</span><button type="button" onclick="loadSmartQuestions(true)">Refresh questions</button></div></div>${noticeHtml}${linkCard}${qCards}${nnCard}`;
};

let creatingLink=false;
window.makeLinkFromQuestions=()=>{
  if(creatingLink||working)return;
  const boxes=[...document.querySelectorAll('.qlcb:checked')];
  const qs=visibleSmartQuestions();
  const chosen=boxes.map(x=>{
    const idx=x.dataset.qidx;
    if(idx!==undefined&&qs[Number(idx)])return{slot:qs[Number(idx)].slot,text:qs[Number(idx)].question};
    const q=qlist().find(qq=>qq.n==x.dataset.n);
    return q?{slot:q.n,text:qt(q)}:null;
  }).filter(Boolean);
  if(!chosen.length)return toast('Select at least one question first');
  const days=Number(($('#qDays')||{value:7}).value)||7;
  creatingLink=true;
  if($('#makeLinkBtn'))$('#makeLinkBtn').disabled=true;
  busy('Creating client link…',async()=>{
    try{
      const r=await api('/api/projects/'+pid+'/links','POST',{questions:chosen,days});
      const url=location.origin+r.path;
      S.linkUrl=url;
      try{sessionStorage.setItem('br_link_'+pid,url);}catch(e){}
      load(r.project,'q');
      toast('Client link created — copy or open below');
    }finally{
      creatingLink=false;
      if($('#makeLinkBtn'))$('#makeLinkBtn').disabled=false;
    }
  });
};

window.pickQuestionSuggestion=(idx,si)=>{
  const q=visibleSmartQuestions()[idx];
  const inp=$('#qAns_'+idx);
  if(q&&q.suggestions&&q.suggestions[si]&&inp){inp.value=q.suggestions[si];inp.focus();}
};
window.submitQuestionAnswer=idx=>{
  const q=visibleSmartQuestions()[idx];
  const inp=$('#qAns_'+idx),roleEl=$('#qRole_'+idx);
  const val=(inp&&inp.value||'').trim();
  if(!q||!val)return toast('Enter or pick an answer first');
  const entryRole=(roleEl&&roleEl.value)||'client_answer';
  busy('Sending answer to Approvals…',async()=>{
    await flush();
    const c=rulesFor(val,'reply');
    if(!c.some(r=>r.slot===q.slot&&r.cls==='C'))c.push(direct(val,q.slot));
    await send({kind:'reply',text:val,slot:q.slot,question:q.question,entry_role:entryRole,candidates:c},'rm');
  });
};
window.markNotNeeded=(slot,flag)=>busy(flag?'Moving to Not needed…':'Restoring question…',async()=>{
  const r=await api('/api/projects/'+pid+'/questions/not-needed','POST',{slot:Number(slot),not_needed:Boolean(flag)});
  S.smartQsSig='';
  load(r.project,'q');
  toast(flag?'Moved to Not needed':'Restored to Questions');
});
window.loadSmartQuestions=force=>{
  const run=async()=>{
    if(!pid||!S)return;
    const r=await fetch('/api/projects/'+pid+'/questions-batch',{method:'POST',headers:{'Content-Type':'application/json','X-CSRF-Token':csrf},body:JSON.stringify({refresh:Boolean(force),auto:!force})}).then(res=>res.ok?res.json():null).catch(()=>null);
    if(S){
      S.smartQsLoading=false;
      if(!r){
        if(force){S.qNotice='Could not refresh questions right now — kept current questions.';toast(S.qNotice);render();}
        return;
      }
      if(r.gemini_status)updateAIStatus(r.gemini_status);
      if(r.ai_error&&r.kept_existing){
        S.qNotice=r.ai_error.message||'Gemini refresh failed — kept your saved questions.';
        toast(S.qNotice);
        render();
        return;
      }
      if(r.ai_error&&force){
        S.qNotice=r.ai_error.message||'Gemini unavailable — using built-in questions.';
        toast(S.qNotice);
      }else{
        S.qNotice='';
      }
      S.smartQs={questions:r.questions,mode:r.mode};
      render();
    }
  };
  if(force)return busy('Refreshing questions with Gemini…',run);
  return run();
};
window.runSanity=()=>busy('Checking cross-requirement logic…',async()=>{
  await flush();
  const r=await api('/api/projects/'+pid+'/sanity-check','POST',{});
  if(r.gemini_status)updateAIStatus(r.gemini_status);
  S.deepAlerts=r.alerts;S.alerts=r.alerts;render();
  toast(r.alerts.length?r.alerts.length+' feasibility alert(s) found':'No cross-requirement conflicts found ('+r.engine+')');
});
window.loadReadings=iid=>busy('Generating Possible Readings…',async()=>{
  const r=await api('/api/projects/'+pid+'/items/'+iid+'/readings','POST',{});
  if(r.gemini_status)updateAIStatus(r.gemini_status);
  S.readings=S.readings||{};S.readings[iid]={items:r.readings,engine:r.engine};render();
});
window.analyseLinkItem=iid=>busy('Analysing client answer with Gemini…',async()=>{
  const r=await api('/api/projects/'+pid+'/items/'+iid+'/analyse','POST',{});
  if(r.gemini_status)updateAIStatus(r.gemini_status);
  load(r.project,'rm');toast(r.added?r.added+' item(s) extracted for review':'Analysed; no extra items found');
});

window.alertsCard=(extraAlerts=[])=>{
  const merged=[],seen=new Set();
  [...((S&&S.alerts)||[]),...(extraAlerts||[])].forEach(a=>{
    const sig=(a.title||'').toLowerCase()+'|'+(a.why||'').toLowerCase();
    if(!seen.has(sig)){seen.add(sig);merged.push(a);}
  });
  if(!merged.length)return'';
  return`<div class="card" style="border-color:var(--err-bd)"><div class="row" style="margin-bottom:8px"><h2 style="margin:0">Conflicts &amp; Logic Warnings (${merged.length})</h2></div>${merged.map(a=>`<div class="it sm" style="margin-bottom:8px">${bg(a.severity==='high'?'X':'U',a.severity.toUpperCase())}${bg('M',esc(a.engine||'rules'))}<b>${esc(a.title)}</b><div style="margin-top:4px">${esc(a.why)}</div>${a.action?`<div style="margin-top:4px"><i>→ ${esc(a.action)}</i></div>`:''}</div>`).join('')}</div>`;
};

window.approvalsTab=()=>{
  const metaLine=r=>`<div class="sm" style="margin-top:4px"><b>Source:</b> ${esc(srcLabel(r.src))} · <b>Contributor:</b> ${esc(r.contributor||'Client')} · <b>Date:</b> ${esc(r.created_at||'—')}${r.revision>1?' · <b>Revision:</b> v'+r.revision+' (reapproval)':''}</div>`;
  const card=c=>{const r=c.r;const rdBox=S.readings&&S.readings[c.id]?`<div class="card" style="margin:8px 0 0;padding:10px"><div class="sm" style="font-weight:700;margin-bottom:6px">Possible Readings (${esc(S.readings[c.id].engine||'rules')})</div>${S.readings[c.id].items.map(x=>`<div class="it sm" style="margin-bottom:6px"><b>${esc(x.title)}</b> ${x.hours_hint?`<span class="b M">${esc(x.hours_hint)}</span>`:''}<br>${esc(x.meaning)}</div>`).join('')}</div>`:'';
    return`<div class="it">${bg('M',c.type.toUpperCase())}${bg('st-orange','WAITING FOR APPROVAL')}${bg('M',esc(srcLabel(r.src)))}${r.ai?bg('U','AI Suggestion'):r.engine==='rules'?bg('M','Basic Mode'):r.engine==='sample'?bg('M','Sample data'):''}${r.original?bg('U','Edited'):''}
    <div style="margin-top:4px"><b>${esc(r.label)}</b></div>${r.original?`<div class="sm"><b>Original value:</b> ${esc(r.original)}</div>`:''}${r.quote?`<div class="q">${evidence(r)}</div>`:''}${metaLine(r)}${r.asked?`<div class="sm"><b>Question:</b> ${esc(r.asked)}</div>`:''}${r.question?`<div class="sm">Follow-up to ask: ${esc(r.question)}</div>`:''}<div class="sm">${esc(c.why)}</div>${r.note?`<div class="it X">${esc(r.note)}</div>`:''}
    ${S.editing===c.id?`<input id="edl" maxlength="400" aria-label="Edit wording" value="${esc(r.label)}"><div class="row" style="margin-top:8px"><button class="p" onclick="saveEdit(${c.id})">Save wording</button><button onclick="S.editing=0;render()">Cancel</button></div>`:
    `<div class="row" style="margin-top:8px"><button class="p" onclick="dec(${c.id},1)">Accept</button><button onclick="S.editing=${c.id};render()">Edit</button><button onclick="dec(${c.id},0)">Reject</button>${c.r.cls==='U'?`<button onclick="loadReadings(${c.id})">Possible Readings</button>`:''}${r.src==='Client Link Answer'&&hasGemini?`<button onclick="analyseLinkItem(${c.id})">Analyse with Gemini</button>`:''}</div>`}${rdBox}</div>`};
  const errBox=S.aiError?`<div class="it" style="border-color:var(--warn-bd)"><div class="row" style="justify-content:space-between"><b>Gemini Unavailable — Using Basic Mode</b><span class="b U">${esc(S.aiError.code||'error')}</span></div><p class="sm" style="margin:6px 0">${esc(S.aiError.message||'')} All existing project data and approvals are preserved.</p><div class="row">${S.lastAiRetry?`<button type="button" class="p" onclick="retryLastGemini()">Retry Gemini</button>`:''}<button type="button" onclick="S.aiError=null;render()">Continue in Basic Mode</button></div></div>`:'';
  const approvedEditBox=S.items.length?`<details class="card" style="margin-top:12px"><summary style="cursor:pointer;font-weight:650">Approved items (${S.items.length}) — propose revision (material changes require reapproval)</summary><div style="margin-top:10px">${S.items.map(i=>`<div class="it sm"><div class="row" style="justify-content:space-between"><div><b>${esc(i.label)}</b><div class="sm">Approver: ${esc(i.approver||'Owner')} · ${esc(i.decided_at||i.created_at||'')} · v${i.revision||1}</div></div>${S.editing===i.qid?'':`<button type="button" onclick="S.editing=${i.qid};render()">Propose edit</button>`}</div>${S.editing===i.qid?`<div class="row" style="margin-top:8px"><input id="edl" maxlength="400" value="${esc(i.label)}"><button type="button" class="p" onclick="saveEdit(${i.qid})">Submit revision</button><button type="button" onclick="S.editing=0;render()">Cancel</button></div>`:''}</div>`).join('')}</div></details>`:'';
  return`${errBox}${S.note?`<div class="it U">${esc(S.note)}</div>`:''}<p class="sm">Nothing changes the brief until you accept it. Material edits to approved items enter Approvals for reapproval while keeping the previous version.</p>${S.pending.length?'<div class="row" style="margin-bottom:10px"><button onclick="allm(1)">Accept all without conflicts</button><button onclick="allm(0)">Reject all</button></div>'+S.pending.map(card).join(''):'<div class="card"><p class="sm" style="margin:0">Nothing is waiting for approval.</p></div>'}
  <div class="card"><h2>Paste the client’s latest reply</h2><textarea id="rep" maxlength="5000" aria-label="Client reply" placeholder="e.g. The deadline is 2026-06-15."></textarea><div class="row" style="margin-top:8px"><button class="p" onclick="merge()">Analyse reply</button></div></div>${approvedEditBox}`;
};

window.checklist=()=>{
  const d=S.items.filter(i=>i.cls==='C'&&!i.flags.includes('Excluded')&&(i.slot===3||i.key.startsWith('feat:')));
  return`<div style="margin-bottom:16px;padding-bottom:14px;border-bottom:1px solid var(--pdf-border)"><h3 style="margin:0 0 8px;font-size:14px">Deliverables checklist</h3>${d.length?d.map(i=>`<label class="ck"><input type="checkbox" data-k="${esc(i.key)}" ${S.ticks[i.key]?'checked':''} onchange="tick(this)"><span>${esc(i.label.replace(/^[^:]+: /,''))}</span></label>`).join(''):'<p class="sm">Approve pages or features to build the checklist.</p>'}<button type="button" class="no-print" style="margin-top:6px" onclick="draftOverview()">Draft overview with Gemini</button></div>`;
};
window.tick=box=>{S.ticks[box.dataset.k]=box.checked;flush()};
window.draftOverview=()=>busy('Asking Gemini…',async()=>{
  const r=await api('/api/projects/'+pid+'/prompt','POST',{ai:true});
  const m=r.note&&!r.fallback&&r.prompt.match(/## (?:Goal|2\. Goal and Target Users)\n([\s\S]*?)\n\n/);
  if(!m){toast(r.note||'Approve some items first');return}
  S.edits['Project Overview']=m[1].replace(/^- /gm,'• ');render();toast('AI wording added. Review and edit it.');
});

window.geminiQ=()=>`<div class="row" style="margin-bottom:12px"><button type="button" onclick="askGemini()">Suggest a question with Gemini</button></div>${S.suggested?`<div class="it">${bg('U','AI Suggestion')}<b>${esc(S.suggested.question)}</b><div class="sm">${esc(S.suggested.why)}</div><div class="row" style="margin-top:8px"><input placeholder="Client’s answer" aria-label="Client answer to the AI question"><button type="button" onclick="merge(this.previousSibling.value,S.suggested.slot||4)">Save answer</button></div></div>`:''}`;
window.askGemini=()=>busy('Asking Gemini…',async()=>{await flush();const r=await api('/api/projects/'+pid+'/question','POST',{});if(r.gemini_status)updateAIStatus(r.gemini_status);S.suggested=r;render()});

function tasksFromLocal(){
  const list=S.tasks&&S.tasks.length?S.tasks:S.items.filter(i=>i.cls==='C').map(i=>({
    id:i.rid,title:(i.flags.includes('Excluded')?'Verify exclusion: ':i.slot===3?'Build page: ':'Implement: ')+i.label.replace(/^[^:]{1,40}: /,''),
    category:SL[i.slot-1]||'Project',acceptance:i.flags.includes('Excluded')?'Must NOT be included.':`Matches requirement (${i.quote||'approved'}).`,status:'ready'
  }));
  return list;
}
window.copyTasksMd=()=>{
  const t=tasksFromLocal();
  if(!t.length)return toast('Approve some items first');
  const md='# Build Tasks: '+(S.name||'Project')+'\n\n'+t.map(x=>`- [ ] **${x.title}** (${x.category} · ${x.id})\n  - Acceptance: ${x.acceptance}`).join('\n');
  copy(md,'GitHub-ready Markdown tasks copied');
};
window.downloadTasks=fmt=>{
  const t=tasksFromLocal();
  if(!t.length)return toast('Approve some items first');
  let body,mime,ext;
  if(fmt==='json'){body=JSON.stringify({project:S.name,tasks:t},null,2);mime='application/json';ext='json';}
  else{const q=s=>'"'+String(s).replace(/"/g,'""')+'"';body='ID,Title,Category,Status,Acceptance\n'+t.map(x=>[x.id,x.title,x.category,x.status,x.acceptance].map(q).join(',')).join('\n');mime='text/csv';ext='csv';}
  const a=document.createElement('a');a.href=URL.createObjectURL(new Blob([body],{type:mime}));a.download='briefready-tasks.'+ext;a.click();setTimeout(()=>URL.revokeObjectURL(a.href),1000);
};
window.promptTab=()=>{
  if(!S.items.some(i=>i.kind==='requirement'||i.cls==='U')){
    return`<div class="card"><h2>No approved requirements yet</h2><p class="sm">Approve at least one requirement before generating a Build Prompt. Nothing unapproved is ever included.</p><div class="row"><button type="button" class="p" onclick="selectView('rm')">Go to Approvals →</button></div></div>`;
  }
  const signed=Boolean(S.promptMeta&&S.promptMeta.signed_baseline||(S.signoffs&&S.signoffs.some(s=>s.signed)));
  const draft=Boolean(S.promptMeta&&S.promptMeta.is_draft);
  const miss=(S.promptMeta&&S.promptMeta.missing_core)||[];
  const sugs=(S.promptMeta&&S.promptMeta.ai_suggestions)||[];
  return`<div class="card">
    <div class="row" style="justify-content:space-between;margin-bottom:8px">
      <h2 style="margin:0">Developer Build Prompt</h2>
      <div class="row">${signed?'<span class="b st-green">Baseline: Signed-off Copy</span>':'<span class="b st-blue">Baseline: Approved Items</span>'}${draft?`<span class="b st-orange">DRAFT (${esc(miss.join(', '))} missing)</span>`:''}</div>
    </div>
    <p class="sm">Generated strictly from approved requirements. Edit, copy, or regenerate below.</p>
    ${S.promptNote?`<div class="it sm" style="margin-bottom:10px;border-color:${S.promptMeta&&S.promptMeta.fallback?'var(--warn-bd)':'var(--ok-bd)'}">${esc(S.promptNote)}</div>`:''}
    <textarea style="min-height:360px" aria-label="Build prompt" oninput="S.prompt=this.value">${esc(S.prompt||'')}</textarea>
    <div class="row" style="margin-top:10px">
      <button type="button" class="p" onclick="regen(false)">${S.prompt?'Regenerate':'Generate'}</button>
      <button type="button" onclick="regen(true)">Generate with Gemini</button>
      <button type="button" onclick="copy(S.prompt||'','Prompt copied')">Copy</button>
    </div>
  </div>
  ${sugs.length?`<div class="card" style="border-color:var(--warn-bd)"><h2>Optional AI Suggestions (Not Client-Approved)</h2><p class="sm">Kept strictly separate from approved client facts above.</p><ul>${sugs.map(x=>`<li class="sm">${esc(x)}</li>`).join('')}</ul></div>`:''}
  <div class="card"><h2>Export build tasks (GitHub / Linear / Notion)</h2><p class="sm">Turn approved requirements and exclusions into developer tickets.</p><div class="row"><button type="button" onclick="copyTasksMd()">Copy Markdown checklist</button><button type="button" onclick="downloadTasks('csv')">Download CSV</button><button type="button" onclick="downloadTasks('json')">Download JSON</button></div></div>
  ${S.trail?`<div class="card"><h2>Proof trail</h2><p class="sm">Click an instruction. This is not part of the copied prompt. Regenerate after new approvals.</p>${S.trail.map(t=>`<details class="it"><summary>${esc(t.text)}</summary><div class="sm" style="margin-top:6px"><b>Original message:</b> ${esc(t.original)}<br>${t.question?`<b>Question:</b> ${esc(t.question)}<br>`:''}<b>Client’s answer:</b> ${esc(t.answer||'No separate answer')}<br><b>Approved by:</b> ${esc(t.by)} · ${esc(t.at)}</div></details>`).join('')}</div>`:''}`;
};
window.regen=ai=>busy(ai?'Building Evidence-Locked prompt with Gemini…':'Building 10-section prompt…',async()=>{
  if(S.prompt&&!confirm('Replace the current prompt, including your edits?'))return;
  const r=await api('/api/projects/'+pid+'/prompt','POST',{ai});
  if(r.gemini_status)updateAIStatus(r.gemini_status);
  if(r.blocked){toast(r.message||'Approve items first');selectView('rm');return;}
  S.prompt=r.prompt;S.trail=r.trail;S.tasks=r.tasks;S.promptNote=r.note;S.promptMeta={signed_baseline:r.signed_baseline,is_draft:r.is_draft,missing_core:r.missing_core,ai_suggestions:r.ai_suggestions,fallback:r.fallback};render();
});

window.scopeTab=()=>{
  const sc=S.scopeCheck,crs=S.change_requests||[],signed=S.signoffs&&S.signoffs.some(s=>s.signed);
  const cur=(sc&&sc.currency)||(S.est&&S.est.currency)||'$';
  const resHtml=sc?`<div class="card">
    <div class="row" style="margin-bottom:8px"><h2 style="margin:0">Scope analysis</h2><span class="b M">${esc(sc.baseline_type==='signed_off'?'Signed-off baseline':'Approved baseline')} · ${esc(sc.engine)}</span></div>
    ${sc.in_scope.length?`<h3 class="gh">Already in scope (${sc.in_scope.length})</h3>`+sc.in_scope.map(x=>`<div class="it sm">${bg('C','IN SCOPE')}<b>${esc(x.label)}</b><div class="q">“${esc(x.quote)}”</div></div>`).join(''):''}
    ${sc.conflicts.length?`<h3 class="gh">Conflicts with agreed scope (${sc.conflicts.length})</h3>`+sc.conflicts.map(x=>`<div class="it sm">${bg('X','CONFLICT')}<b>${esc(x.label)}</b><div class="q">“${esc(x.quote)}”</div><div>Against: ${esc(x.against)}</div></div>`).join(''):''}
    <h3 class="gh">Out of scope / Change Request (${sc.out_of_scope.length})</h3>
    ${sc.out_of_scope.length?sc.out_of_scope.map((x,i)=>`<div class="it"><label class="ck"><input type="checkbox" class="cro" data-i="${i}" checked><span><b>${esc(x.label)}</b> · +<input type="number" class="crh" data-i="${i}" min="0" step="0.5" value="${x.est_hours}" style="width:74px;display:inline;padding:3px 6px"> hrs (${esc(cur)}${Math.round(x.est_hours*sc.rate)})</span></label><div class="q">“${esc(x.quote)}”</div><div class="sm">${esc(x.reason)}</div></div>`).join('')+
      `<div class="row" style="margin-top:10px"><input id="crTitle" placeholder="Change Request title (e.g. Phase 1.5 Add-ons)" value="Mid-project Scope Addition"><button class="p" onclick="createCR()">Create Change Request Link</button></div>`:
      '<p class="sm">No new out-of-scope features detected in that message.</p>'}
  </div>`:'';
  return`<div class="card"><h2>Baseline: ${signed?'Locked Sign-off Record':'Current Approved Scope'}</h2><p class="sm">${signed?'Comparing new client messages against your locked client sign-off.':'No client sign-off yet — comparing against currently approved items.'}</p>
    <textarea id="scMsg" maxlength="5000" placeholder="Paste the client’s new mid-project message (e.g. Can you also add live chat and user profiles before launch?)"></textarea>
    <div class="row" style="margin-top:8px"><button class="p" onclick="runScopeCheck()">Check Scope Impact</button></div>
  </div>${resHtml}
  ${S.crUrl?`<div class="card" style="border-color:var(--ok-bd)"><b>Change Request Link (shown once):</b><div style="margin:6px 0"><a href="${esc(S.crUrl)}" target="_blank" rel="noopener" style="color:var(--accent)">${esc(S.crUrl)}</a></div><div class="row"><button onclick="copy(S.crUrl,'Link copied')">Copy link</button><button onclick="copyInvite(S.crUrl,'change')">Copy invite message</button></div></div>`:''}
  <div class="card"><h2>Change Requests</h2>${crs.length?crs.map(c=>`<div class="it sm">${bg(c.decision==='approved'?'C':c.decision==='declined'?'X':c.revoked||c.expired?'M':'U',(c.decision||'waiting').toUpperCase())}<b>${esc(c.title)}</b> · +${c.delta_hours} hrs (${esc(c.currency)}${c.delta_cost})<div>${c.items.map(i=>esc(i.label)).join('; ')}</div>${c.signer_name?`<div>By: ${esc(c.signer_name)} (${esc(c.decided)})</div>`:''}${c.comment?`<div>Comment: ${esc(c.comment)}</div>`:''}${!c.decision&&!c.revoked&&!c.expired?`<div class="row" style="margin-top:6px"><button onclick="revokeCR(${c.id})">Revoke</button></div>`:''}</div>`).join(''):'<p class="sm" style="margin:0">No change requests yet.</p>'}</div>`;
};
window.runScopeCheck=()=>{
  const t=($('#scMsg')||{value:''}).value.trim();
  if(!t)return toast('Paste a mid-project client message first');
  busy('Checking against baseline…',async()=>{
    await flush();
    const r=await api('/api/projects/'+pid+'/scope-check','POST',{text:t,candidates:rulesFor(t,'reply')});
    if(r.gemini_status)updateAIStatus(r.gemini_status);
    S.scopeCheck=Object.assign(r,{text:t});render();
  });
};
window.createCR=()=>{
  const sc=S.scopeCheck;if(!sc)return;
  const chosen=[...document.querySelectorAll('.cro:checked')].map(cb=>{
    const idx=Number(cb.dataset.i),it=sc.out_of_scope[idx],hrsEl=document.querySelector(`.crh[data-i="${idx}"]`);
    return{...it,est_hours:hrsEl?Number(hrsEl.value)||0:it.est_hours};
  });
  if(!chosen.length)return toast('Tick at least one out-of-scope item');
  const title=($('#crTitle')||{value:'Scope Change Request'}).value.trim()||'Scope Change Request';
  busy('Creating Change Request link…',async()=>{
    const r=await api('/api/projects/'+pid+'/change-requests','POST',{title,message:sc.text,items:chosen,days:7});
    S.crUrl=location.origin+r.path;load(r.project,'sc');
  });
};
window.revokeCR=id=>{if(confirm('Revoke this Change Request link?'))busy('Revoking…',async()=>{const r=await api('/api/projects/'+pid+'/change-requests/'+id,'DELETE');S.crUrl='';load(r.project,'sc');});};

window.copyInvite=(url,kind)=>{
  const name=(S&&S.name)||'your project';
  const msg=kind==='signoff'
    ?`Hi,\n\nI’ve prepared the confirmation brief for "${name}". Please review and confirm each line at this private link:\n${url}\n\nThank you!`
    :kind==='change'
    ?`Hi,\n\nRegarding the extra scope discussed for "${name}", I’ve summarised the impact and hours at this approval link:\n${url}\n\nPlease review and approve or decline there.`
    :`Hi,\n\nBefore I confirm scope and timeline for "${name}", could you answer a few quick questions at this private link (no login needed)?\n${url}\n\nThank you!`;
  copy(msg,'Invite message copied');
};
window.copyReminder=kind=>{
  const name=(S&&S.name)||'your project';
  const txt=kind==='signoff'
    ?`Hi,\n\nQuick reminder to review and submit the brief confirmation link I shared for "${name}" whenever you have a minute. Thanks!`
    :`Hi,\n\nQuick reminder on the short question link I sent for "${name}" — once you submit your answers, I can lock in the timeline and brief. Thanks!`;
  copy(txt,'Reminder copied');
};
window.linkTab=()=>signCard();
window.revoke=id=>{if(confirm('Revoke this link? The client can no longer use it.'))busy('Revoking…',async()=>{const r=await api('/api/projects/'+pid+'/links/'+id,'DELETE');S.linkUrl='';clearProjectLinkStorage(pid);load(r.project,'q');toast('Client link revoked')})};

const signCard=()=>{
  const isLocal=/^(localhost|127\.0\.0\.1)$/i.test(location.hostname);
  const localWarn=isLocal?`<div class="it sm" style="border-color:var(--warn-bd);margin-bottom:10px"><b>Local server notice:</b> Links starting with <code>localhost</code> or <code>127.0.0.1</code> only work on this device and are not publicly accessible to remote clients unless deployed (e.g. Railway).</div>`:'';
  return`<div class="card">
    <h2>Client Sign-off</h2>
    <p class="sm">Sends latest approved requirements and lists open points as not agreed. This is a project confirmation record, not a legal signature.</p>
    ${localWarn}
    <div class="row"><button type="button" class="p" onclick="makeSign()">Create link (7-day expiry)</button></div>
    ${S.signUrl?`<div class="it" style="margin-top:10px;border-color:var(--ok-bd)"><b>Copy link now (shown once · expires in 7 days):</b><div style="margin:4px 0"><a href="${esc(S.signUrl)}" target="_blank" rel="noopener" style="color:var(--accent)">${esc(S.signUrl)}</a></div><div class="row"><button type="button" onclick="copy(S.signUrl,'Sign-off link copied')">Copy link</button></div></div>`:''}
    ${S.changes&&S.changes.length?`<h3 class="gh">Changed after sign-off</h3><p class="sm">Approve changes, then send a new sign-off.</p>${S.changes.map(c=>`<div class="it sm"><b>Agreed:</b> ${esc(c.agreed)}<br><b>Now:</b> ${esc(c.now)}</div>`).join('')}`:''}
    <h3 class="gh">Sign-off status &amp; history</h3>
    ${S.signoffs&&S.signoffs.length?S.signoffs.map(s=>s.signed
      ?`<details open class="it sm" style="margin-top:8px"><summary>${bg('st-green','SUBMITTED')}Client filled the sign-off form successfully · ${esc(s.signed)}${s.record&&s.record.signer_name?' · '+esc(s.record.signer_name):''}</summary><div class="req-body">${s.record.signer_email?`<div><b>Email:</b> ${esc(s.record.signer_email)}</div>`:''}${(s.record.lines||[]).map(l=>`<div><b style="color:${l.ok?'#067a55':'#c0103c'}">Client said ${l.ok?'YES':'NO'}:</b> ${esc(l.text)}${l.comment?' — '+esc(l.comment):''}</div>`).join('')}${(s.record.open||[]).map(o=>`<div class="sm">Not agreed: ${esc(o)}</div>`).join('')}</div></details>`
      :`<div class="it sm" style="margin-top:8px;display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap"><div>${s.revoked?bg('X','REVOKED'):s.expired?bg('M','EXPIRED'):bg('st-orange','WAITING FOR CLIENT')}<span>${s.revoked?'Cancelled / revoked':s.expired?'Expired':'Active (expires '+esc(s.expires_at||'in 7 days')+')'}</span></div>${!s.revoked&&!s.expired?`<button type="button" onclick="revokeSign(${s.id})">Revoke</button>`:''}</div>`).join(''):'<p class="sm" style="margin:6px 0 0">No sign-off links created yet.</p>'}
  </div>`;
};
window.makeSign=()=>busy('Creating sign-off link…',async()=>{await flush();const r=await api('/api/projects/'+pid+'/signoffs','POST',{days:7});S.signUrl=location.origin+r.path;load(r.project,'cl');toast('7-day sign-off link ready')});
window.revokeSign=id=>{if(confirm('Revoke this sign-off link?'))busy('Revoking…',async()=>{const r=await api('/api/projects/'+pid+'/signoffs/'+id,'DELETE');S.signUrl='';load(r.project,'cl');toast('Sign-off link revoked')})};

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
window.saveEdit=id=>{const label=$('#edl').value;busy('Saving…',async()=>{const r=await api('/api/projects/'+pid+'/items/'+id,'POST',{action:'edit',label});S.editing=0;load(r.project,'rm');toast('Saved for approval / reapproval')})};

// ---------- sources ----------
const rulesFor=(t,src)=>{RC=0;const keep=S;S=S||{items:[]};try{return extract(t,src)}finally{S=keep}};
async function send(data,tab){
  const r=await api('/api/projects/'+pid+'/sources','POST',data);
  if(r.gemini_status)updateAIStatus(r.gemini_status);
  load(r.project,tab);
  S.aiError=r.ai_error||null;
  S.lastAiRetry=r.ai_error?data:null;
  S.note=[r.note,r.cached?'Unchanged text: saved AI result reused.':'',r.dropped?r.dropped+' finding(s) discarded because their evidence did not check out.':''].filter(Boolean).join(' · ');
  if(data.kind==='message'){
    UI.rpTab='msg';
    UI.rpOpen=true;
    UI.userClosedBrief=false;
  }
  render();toast(r.added?r.added+' item(s) await your approval':'Saved. No new findings.');
}
window.retryLastGemini=()=>{
  if(!S||!S.lastAiRetry||!pid)return runGeminiTest();
  const payload=S.lastAiRetry;
  busy('Retrying with Gemini…',async()=>{
    await send(payload,S.tab||'rm');
    if(!S.aiError)toast('Gemini restored and extraction succeeded');
  });
};
analyse=function(){
  const t=$('#req').value.trim();
  if(!t){$('#err').textContent='Please paste a request first.';return}$('#err').textContent='';
  localStorage.setItem('br_draft',t);
  busy('Analysing with Gemini… this can take up to a minute',async()=>{
    await flush();
    if(!pid||(S&&S.text&&S.text!==t))await create(t.slice(0,40));
    await send({kind:'message',text:t,candidates:rulesFor(t,'request')},'rm');
    localStorage.removeItem('br_draft');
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
    const v=S.iv;if(id==='cat')v.cat=o!=null?['food','ecom','portfolio','edu','saas','game'][o]:(catText(text)||'biz');
    if(id==='design')v.fu.design=c.some(r=>r.cls==='U');if(id==='design_fu')v.fu.design=false;
    v.ans[id]={opt:o,text};if(!v.order.includes(id))v.order.push(id);v.view=null;prune();render();await flush();
  });
};
ivStop=function(){S.iv.stopped=true;render();toast('Interview paused. Your answers are saved.')};
ivSkip=function(id){const v=S.iv;v.ans[id]={skipped:true,text:'Skipped'};if(!v.order.includes(id))v.order.push(id);v.view=null;render()};

// ---------- projects ----------
function renderProjectList(){
  const box=$('#projList');
  if(!box)return;
  if(!allProjects.length){box.innerHTML='<div class="sm" style="padding:6px 10px">No projects yet</div>';return;}
  box.innerHTML=allProjects.map(p=>`
    <div class="proj-row ${p.id===pid?'on':''}" data-pid="${p.id}">
      <button type="button" class="proj-btn" onclick="openProject(${p.id})">${esc(p.name)}</button>
      <button type="button" class="proj-more" aria-label="Project options" onclick="toggleProjMenu(event,${p.id})">⋯</button>
      <div class="proj-menu" hidden>
        <button type="button" onclick="renameProject(${p.id})">Rename</button>
        <button type="button" class="danger" onclick="deleteProject(${p.id})">Delete</button>
      </div>
    </div>`).join('');
}
window.toggleProjMenu=(e,id)=>{
  e.stopPropagation();
  document.querySelectorAll('.proj-row').forEach(r=>{
    const m=r.querySelector('.proj-menu');
    if(Number(r.dataset.pid)===id){const open=m.hidden;m.hidden=!open;r.classList.toggle('menu-open',open);}
    else{m.hidden=true;r.classList.remove('menu-open');}
  });
};

function blank(){
  if(pid)clearProjectLinkStorage(pid);
  S=null;pid=null;$('#wsx').hidden=true;$('#wsx').innerHTML='';
  $('#req').value=localStorage.getItem('br_draft')||'';
  $('#cnt').textContent=$('#req').value.length+' / 5000';
  if(me){$('#try').hidden=false;$('#how').hidden=false;}
  renderProjectList();renderSidebarNav();syncShellChrome();
}
async function list(){
  const {projects}=await api('/api/projects');
  allProjects=projects;
  $('#plist').innerHTML='<option value="">'+(projects.length?'Select project':'No projects yet')+'</option>'+projects.map(p=>`<option value="${p.id}">${esc(p.name)}</option>`).join('');
  $('#plist').value=pid||'';
  renderProjectList();
  return projects;
}
async function create(name){const p=await api('/api/projects','POST',{name});S=null;pid=null;load(p,'req');await list()}
window.openProject=(id,tab)=>busy('Loading…',async()=>{
  await flush();
  const p=await api('/api/projects/'+id);
  if(pid!==id)S=null;
  load(p,tab);
  $('#plist').value=id;
  if(window.innerWidth<=960)$('#shell').classList.add('left-closed');
});
window.renameProject=id=>{
  const target=allProjects.find(x=>x.id===id);
  if(!target)return toast('Open a project first');
  const n=prompt('New name',target.name);
  if(n&&n.trim())busy('Renaming…',async()=>{
    const p=await api('/api/projects/'+id,'PATCH',{name:n.trim()});
    if(pid===id)load(p);
    await list();
  });
};
window.deleteProject=id=>{
  const target=allProjects.find(x=>x.id===id);
  if(!target)return toast('Open a project first');
  if(confirm('Delete “'+target.name+'” with all its messages, approvals and links? This cannot be undone.'))busy('Deleting…',async()=>{
    clearTimeout(timer);await chain;
    await api('/api/projects/'+id,'DELETE',{confirm:true});
    localStorage.removeItem('br_reply_'+id);
    clearProjectLinkStorage(id);
    if(pid===id)blank();
    const p=await list();
    if(pid===null&&p.length)load(await api('/api/projects/'+p[0].id),'req');
  });
};

$('#plist').onchange=e=>e.target.value&&openProject(Number(e.target.value));
$('#pnew').onclick=()=>busy('Starting new project…',async()=>{
  await flush();
  localStorage.removeItem('br_draft');
  blank();
  $('#plist').value='';
  if(window.innerWidth<=960)$('#shell').classList.add('left-closed');
  $('#req').focus();
});
$('#pren').onclick=()=>pid?renameProject(pid):toast('Open a project first');
$('#pdel').onclick=()=>pid?deleteProject(pid):toast('Open a project first');
$('#preset').onclick=()=>{
  $('#userPop').hidden=true;$('#userPill').setAttribute('aria-expanded','false');
  if(confirm('Reset the shared demo to its sample project?'))busy('Resetting…',async()=>{clearTimeout(timer);await api('/api/demo/reset','POST',{});blank();await enter()});
};

// ---------- session & ChatGPT-style bottom-left profile ----------
function updateProfileUI(){
  const av=$('#userAvatar'),nm=$('#userName'),sub=$('#userSub'),head=$('#userPopHead'),out=$('#outMenuBtn');
  if(me){
    const fullName=meProfile&&meProfile.first_name?(meProfile.first_name+' '+(meProfile.last_name||'')).trim():me;
    const initials=fullName.replace(/[^a-z0-9]/gi,'').slice(0,2).toUpperCase()||'U';
    av.textContent=initials;
    nm.textContent=fullName;
    sub.textContent=me==='demo'?'Shared demo account':(meProfile&&meProfile.email?meProfile.email:'Signed in');
    head.textContent='Signed in as '+fullName;
    out.hidden=false;
    $('#who').textContent=me;
  }else{
    av.textContent='?';
    nm.textContent='Guest';
    sub.textContent='Sign in to save projects';
    head.textContent='Not signed in';
    out.hidden=true;
    $('#who').textContent='';
  }
}

function updateAIStatus(st){
  if(st&&typeof st==='object'){geminiStatus=st;hasGemini=Boolean(st.configured);}
  else{hasGemini=Boolean(st);if(!geminiStatus)geminiStatus={configured:hasGemini,connected:false,verified:false,model:'',mode:'basic',error:null};}
  const pill=$('#aiStatusPill'),dot=$('#aiDot'),txt=$('#aiText'),tbtn=$('#testGeminiBtn');
  if(!pill)return;
  pill.hidden=!me;
  if(tbtn)tbtn.hidden=!me;
  const conn=Boolean(geminiStatus&&geminiStatus.connected);
  const ver=Boolean(geminiStatus&&geminiStatus.verified);
  const cfg=Boolean(geminiStatus&&geminiStatus.configured);
  dot.className='dot '+(conn?'ok':'warn');
  if(!cfg)txt.textContent='Basic Mode (No Key)';
  else if(conn)txt.textContent='Gemini: Connected';
  else if(ver&&geminiStatus.error)txt.textContent='Basic Mode · Retry';
  else txt.textContent='Gemini: Test Needed';
}

function renderAIModal(){
  const s=geminiStatus||{configured:hasGemini,connected:false,verified:false,model:'',error:null};
  const cfg=s.configured,conn=s.connected,err=s.error;
  let body='';
  if(!cfg){
    body=`<div class="it"><span class="b U">BASIC MODE</span><b>Gemini key or model is not configured</b><p class="sm" style="margin:6px 0 0">Basic Mode works offline and preserves all existing data and approvals. Add <code>GEMINI_API_KEY</code> and <code>GEMINI_MODEL</code> to <code>.env</code> and restart, then click Test Gemini.</p></div>`;
  }else if(conn){
    body=`<div class="it" style="border-color:var(--ok-bd)"><span class="b C">CONNECTED</span><b>Gemini AI verified and connected</b><p class="sm" style="margin:6px 0 0">Model: <code>${esc(s.model||'gemini')}</code>${s.latency_ms!=null?' · Latency: '+s.latency_ms+' ms':''}${s.checked_at?' · Verified: '+esc(s.checked_at):''}. All AI outputs still pass Python evidence verification.</p></div>`;
  }else if(s.verified&&err){
    body=`<div class="it" style="border-color:var(--warn-bd)"><span class="b X">${esc((err.code||'error').toUpperCase())}</span><b>Running in Basic Mode</b><p class="sm" style="margin:6px 0 0">${esc(err.message||'Gemini call failed.')}</p><p class="sm" style="margin:6px 0 0">Your existing messages, projects, and approvals remain safely preserved.</p></div>`;
  }else{
    body=`<div class="it"><span class="b U">NOT TESTED YET</span><b>Gemini key detected, waiting for live check</b><p class="sm" style="margin:6px 0 0">Model: <code>${esc(s.model||'—')}</code>. Gemini shows Connected only after a real API call succeeds.</p></div>`;
  }
  $('#aiModalBody').innerHTML=body+`<div class="row" style="margin-top:10px"><button type="button" class="p" onclick="runGeminiTest()">${s.verified&&err?'Retry Test Gemini':'Test Gemini'}</button><button type="button" onclick="$('#aiModal').hidden=true">Continue in Basic Mode</button></div>`;
}
window.runGeminiTest=()=>busy('Testing Gemini connection…',async()=>{
  const r=await api('/api/gemini/test','POST',{});
  if(r.status)updateAIStatus(r.status);
  if(S&&r.ok)S.aiError=null;
  renderAIModal();
  $('#aiModal').hidden=false;
  toast(r.ok?(r.message||'Gemini connected!'):(r.error||'Gemini test failed — Basic Mode active'));
  if(S)render();
});
$('#aiStatusPill').onclick=()=>{renderAIModal();$('#aiModal').hidden=false;};
if($('#testGeminiBtn'))$('#testGeminiBtn').onclick=()=>{renderAIModal();$('#aiModal').hidden=false;runGeminiTest();};

async function uploadMediaFile(file){
  const fd=new FormData();fd.append('file',file);
  const r=await fetch('/api/extract-file',{method:'POST',headers:{'X-CSRF-Token':csrf},body:fd});
  const j=await r.json().catch(()=>({error:'Failed to read file.'}));
  if(!r.ok)throw Error(j.error||'Failed to read file.');
  $('#req').value=j.text;$('#cnt').textContent=j.text.length+' / 5000';
  localStorage.setItem('br_draft',j.text);
  toast(j.truncated?'Loaded first 5,000 chars from '+j.filename:'Loaded '+j.filename+'. Click Analyse Request.');
}
$('#attachBtn').onclick=()=>$('#fileIn').click();
$('#fileIn').onchange=e=>{
  const file=e.target.files&&e.target.files[0];
  e.target.value='';
  if(!file)return;
  busy('Reading '+file.name+'…',()=>uploadMediaFile(file));
};
if($('#micBtn'))$('#micBtn').onclick=async()=>{
  if(micRec&&micRec.state==='recording'){micRec.stop();return;}
  if(!navigator.mediaDevices||!navigator.mediaDevices.getUserMedia||typeof MediaRecorder==='undefined'){
    return toast('Voice recording is not supported in this browser. Use Attach file for audio.');
  }
  try{
    const stream=await navigator.mediaDevices.getUserMedia({audio:true});
    micChunks=[];micRec=new MediaRecorder(stream);
    micRec.ondataavailable=e=>{if(e.data&&e.data.size)micChunks.push(e.data);};
    micRec.onstop=()=>{
      stream.getTracks().forEach(t=>t.stop());
      $('#micBtn').textContent='Record voice';$('#micBtn').classList.remove('p');
      const blob=new Blob(micChunks,{type:micRec.mimeType||'audio/webm'});
      const ext=(blob.type.includes('mp4')||blob.type.includes('m4a'))?'m4a':blob.type.includes('ogg')?'ogg':'webm';
      busy('Transcribing voice note…',()=>uploadMediaFile(new File([blob],'voice-note.'+ext,{type:blob.type})));
    };
    micRec.start();
    $('#micBtn').textContent='Stop recording';$('#micBtn').classList.add('p');
    toast('Recording… click Stop recording when finished');
  }catch(err){toast('Microphone permission denied or unavailable.');}
};

function show(signedIn){
  $('#auth').hidden=signedIn;
  ['#sbPrimary','#sbProjectsWrap','#pbar','#try','#how'].forEach(x=>$(x).hidden=!signedIn);
  if(!signedIn){
    $('#wsx').hidden=true;$('#wsx').innerHTML='';
    $('#sbWorkspace').hidden=true;
  }
  updateAIStatus(hasGemini);
  updateProfileUI();
  syncShellChrome();
}

async function showAuth(){
  clearProjectLinkStorage(null);
  me=null;meProfile=null;clearTimeout(timer);S=null;pid=null;allProjects=[];
  $('#wsx').innerHTML='';
  const m=await api('/api/me');csrf=m.csrf;updateAIStatus(m.gemini_status||m.gemini);show(false);
  $('#demobox').hidden=!m.demo;
  if(m.demo)$('#democred').textContent='Username: '+m.demo.username+' · Password: '+m.demo.password;
}

async function enter(){
  const m=await api('/api/me');csrf=m.csrf;updateAIStatus(m.gemini_status||m.gemini);if(!m.user)return showAuth();me=m.user;meProfile=m.profile||null;show(true);
  $('#preset').hidden=me!=='demo';
  const p=await list();
  if(p.length){load(await api('/api/projects/'+p[0].id),'req');}
  else blank();
}

function setAuthMode(mode){
  const reg=mode==='register';
  $('#authTabIn').classList.toggle('on',!reg);
  $('#authTabReg').classList.toggle('on',reg);
  $('#authTabIn').setAttribute('aria-selected',String(!reg));
  $('#authTabReg').setAttribute('aria-selected',String(reg));
  $('#auth').classList.toggle('wide',reg);
  $('#authHeading').textContent=reg?'Create your BriefReady account':'Sign in to BriefReady';
  $('#authf').hidden=reg;
  $('#regf').hidden=!reg;
  $('#autherr').textContent='';
}
$('#authTabIn').onclick=()=>setAuthMode('signin');
$('#authTabReg').onclick=()=>setAuthMode('register');
$('#regDob').onchange=e=>{
  if(!e.target.value)return;
  const b=new Date(e.target.value+'T00:00:00'),now=new Date();
  if(!Number.isNaN(b.getTime())){
    let age=now.getFullYear()-b.getFullYear();
    const m=now.getMonth()-b.getMonth();
    if(m<0||(m===0&&now.getDate()<b.getDate()))age--;
    if(age>=1&&age<=120)$('#regAge').value=age;
  }
};

$('#outMenuBtn').onclick=()=>busy('Signing out…',async()=>{
  $('#userPop').hidden=true;$('#userPill').setAttribute('aria-expanded','false');
  await flush();await api('/api/logout','POST',{});
  Object.keys(localStorage).filter(k=>k.startsWith('br_')&&k!=='br_theme').forEach(k=>localStorage.removeItem(k));
  $('#req').value='';setAuthMode('signin');await showAuth();
});

async function signIn(url,payload){
  $('#autherr').textContent='';
  try{const r=await api(url,'POST',payload);csrf=r.csrf;$('#pass').value='';$('#regPass').value='';$('#regPass2').value='';await enter()}catch(e){$('#autherr').textContent=e.message}
}
$('#authf').onsubmit=e=>{e.preventDefault();signIn('/api/login',{username:$('#user').value,password:$('#pass').value})};
$('#regf').onsubmit=e=>{
  e.preventDefault();
  const pw=$('#regPass').value,pw2=$('#regPass2').value;
  if(pw!==pw2){$('#autherr').textContent='Passwords do not match.';return;}
  signIn('/api/register',{
    require_profile:true,
    first_name:$('#regFirst').value.trim(),
    last_name:$('#regLast').value.trim(),
    dob:$('#regDob').value,
    age:$('#regAge').value,
    email:$('#regEmail').value.trim(),
    address:$('#regAddr').value.trim(),
    username:$('#regUser').value.trim(),
    password:pw,
  });
};
$('#demobtn').onclick=async()=>{const m=await api('/api/me');csrf=m.csrf;signIn('/api/login',{username:m.demo.username,password:m.demo.password})};
enter().catch(()=>{$('#auth').hidden=false;$('#autherr').textContent='Cannot reach the server.'});
// Look for new client submissions without a reload
setInterval(async () => {
  if (!S || !pid || document.hidden || !['q', 'rm', 'cl'].includes(S.tab) || /INPUT|TEXTAREA|SELECT/.test(document.activeElement.tagName)) return;
  try {
    const r = await api('/api/projects/' + pid), p = r.project || r;
    const sig = (l, s) => JSON.stringify([(l || []).map(x => x.submitted), (s || []).map(x => x.signed)]);
    if (sig(p.links, p.signoffs) !== sig(S.links, S.signoffs)) { load(p, S.tab); toast('New reply from your client'); }
  } catch (e) { /* try again later */ }
}, 15000);
})();
