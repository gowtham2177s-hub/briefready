(()=>{let id=null,ver=0,last='',chain=Promise.resolve();
const bar=document.createElement('div');bar.style.cssText='position:fixed;left:8px;bottom:8px;z-index:99;background:#fff;color:#111;border:1px solid #888;padding:8px;max-width:min(360px,90vw);max-height:50vh;overflow:auto;font-size:13px';
const status=document.createElement('div'),out=document.createElement('div');
const btn=(t,f,p=bar)=>{const b=document.createElement('button');b.textContent=t;b.onclick=f;b.style.cssText='margin:2px;padding:8px 12px;background:#0f172a;color:#fff;border:1px solid #0f172a';p.append(b)};
const line=t=>{const d=document.createElement('div');d.textContent=t;out.append(d)};
const api=async(u,m,b)=>{const r=await fetch(u,{method:m||'GET',headers:{'Content-Type':'application/json'},body:b&&JSON.stringify(b)}),j=await r.json();if(!r.ok)throw Error(j.error);return j};
function save(){chain=chain.then(async()=>{if(!S)return;const j=JSON.stringify(S);if(j===last)return;try{const r=await api(id?'/api/projects/'+id:'/api/projects',id?'PUT':'POST',{state:S,version:ver});id=r.id;ver=r.version;S.projectId=id;last=JSON.stringify(S);status.textContent='Saved (version '+ver+')'}catch(e){status.textContent='Not saved: '+e.message}})}
const base=render;render=function(){if(S&&!S.projectId)id=null;base();save()};
const context=()=>S.text+'\nAccepted: '+S.items.filter(i=>i.cls==='C').map(i=>i.label).join('; ')+'\nAnswered: '+S.msgs.map(m=>m.text).join('; ');
async function ai(mode){if(!S)return toast('Analyse a request first');out.textContent='Asking Gemini…';try{const r=await api('/api/ai/'+mode,'POST',{text:mode==='analyse'?S.text:context()});out.textContent='';
if(mode==='analyse')r.items.forEach(i=>line(i.status+(i.supported?' (quote found)':' (no evidence)')+': '+i.description));
else{line(r.priority+': '+r.question);line(r.why);const answer=a=>{if(!a||/^stop$/i.test(a)){out.textContent='';return}const n=S.pending.length;merge(a);S.msgs[S.msgs.length-1].label='AI interview: '+r.question;S.pending.slice(n).forEach(c=>c.r.src='ai-interview');S.hist[S.hist.length-1].type='AI interview answer received';render();out.textContent=S.pending.length>n?'Accept it in Reply Merge to apply.':'Saved as a message; no rule recognised a requirement.'};
r.options.forEach(o=>btn(o,()=>answer(o),out));btn('Own answer / STOP',()=>answer(prompt('Your answer')),out)}}catch(e){out.textContent=e.message}}
btn('Gemini review',()=>ai('analyse'));btn('Gemini question',()=>ai('question'));bar.append(status,out);document.body.append(bar);bar.hidden=true;const o=document.createElement('button');o.textContent='AI';o.style.cssText='position:fixed;right:8px;bottom:8px;z-index:100';o.onclick=()=>bar.hidden=!bar.hidden;document.body.append(o);
api('/api/projects/latest').then(({project:p})=>{status.textContent='Backend connected';if(!p||S)return;id=p.id;ver=p.version;S=p.state;S.projectId=id;(S.pending||[]).forEach(c=>{if(c.ex)c.ex=S.items.find(i=>i.key===c.ex.key&&i.quote===c.ex.quote)});document.getElementById('req').value=S.text;last=JSON.stringify(S);render()}).catch(()=>status.textContent='Demo without backend: nothing is saved')})();



