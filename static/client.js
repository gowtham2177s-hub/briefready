(async()=>{
const sign=location.pathname.startsWith('/s/'),url='/api/c/'+(sign?'s/':'')+encodeURIComponent(location.pathname.split('/').pop()),f=document.getElementById('f'),msg=document.getElementById('msg'),title=document.getElementById('title');
const add=(tag,text)=>{const e=document.createElement(tag);if(text)e.textContent=text;f.append(e);return e};
try{
  const r=await fetch(url,{credentials:'omit'}),d=await r.json();if(!r.ok)throw Error(d.error);
  title.textContent=d.project;
  const el=(p,tag,props)=>{const e=Object.assign(document.createElement(tag),props);p.append(e);return e};
  const radio=(p,name,value,label)=>{const l=el(p,'label'),r=el(l,'input',{type:'radio',name,value});l.append(' '+label);return r};
  if(sign&&d.signed){title.textContent=d.project;msg.textContent='Already submitted on '+d.signed+'.';return}
  let get;
  if(sign){
    add('p','This is a confirmation record, not a legal signature. You can submit once.');
    const rows=d.lines.map((t,i)=>{const s=add('fieldset');el(s,'legend',{textContent:t});const yes=radio(s,'l'+i,'y','Yes, that’s what I meant'),no=radio(s,'l'+i,'n','No');yes.required=true;
      return{yes,no,c:el(s,'textarea',{maxLength:1000,placeholder:'Comment'})}});
    if(d.open.length){add('h2','Not agreed');d.open.forEach(t=>add('p',t))}
    get=()=>rows.map(r=>({ok:r.yes.checked,comment:r.c.value}));
  }else{
    add('p','We will not guess what words like “modern” or “quick” mean. Please choose or tell us.');
    const fields=d.questions.map((q,i)=>{const s=add('fieldset');el(s,'legend',{textContent:q});const type=(d.types||[])[i];
      if(type==='design'){
        const radios=['Minimal','Bold','Corporate','None of these'].map(n=>{const r=radio(s,'d'+i,n==='None of these'?'none':n,n);
          if(n!=='None of these')el(r.parentNode,'div',{className:'pv '+n,innerHTML:'<b>Your headline</b><span>A short line about your business.</span><i>Button</i>'});return r});
        const t=el(s,'textarea',{maxLength:1000,placeholder:'If none of these, describe what you want'});
        return()=>{const r=radios.find(r=>r.checked);return r?{choice:r.value,text:t.value}:''};
      }
      if(type==='time'){
        const date=el(el(s,'label',{textContent:'Date '}),'input',{type:'date'}),l=el(s,'label',{textContent:'or within '}),n=el(l,'input',{type:'number',min:1,max:365}),u=el(l,'select');
        ['days','weeks','months'].forEach(x=>el(u,'option',{textContent:x}));
        return()=>date.value?{date:date.value}:n.value?{amount:Number(n.value),unit:u.value}:'';
      }
      const t=el(s,'textarea',{maxLength:1000});return()=>t.value});
    get=()=>fields.map(g=>g());
  }
  const b=add('button',sign?'Submit once':'Send answers');f.hidden=false;
  f.onsubmit=async e=>{e.preventDefault();b.disabled=true;msg.textContent='Sending…';
    try{const r=await fetch(url,{method:'POST',credentials:'omit',headers:{'Content-Type':'application/json'},body:JSON.stringify({answers:get()})}),d=await r.json();
      if(!r.ok)throw Error(d.error);f.hidden=true;msg.textContent='Thank you. Your answers were sent.'}
    catch(x){msg.textContent=x.message+' Your text is still here.';b.disabled=false}};
}catch(x){title.textContent='Link not available';msg.textContent=x.message}
})();
