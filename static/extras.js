// Indian Standard Time everywhere in the browser
for (const k of ['toLocaleString', 'toLocaleTimeString', 'toLocaleDateString']) {
  const f = Date.prototype[k];
  Date.prototype[k] = function (l, o) { return f.call(this, 'en-IN', { timeZone: 'Asia/Kolkata', hour12: true, ...o }); };
}
window.goApprove = () => { S.tab = 'rm'; render(); };
function decorate() {
  if (!S) return;
  const replies = {};
  [...(S.links || [])].reverse().forEach(l => (l.reply || []).forEach(r => { replies[r.slot] = r.text; }));
  document.querySelectorAll('[data-qslot]').forEach(card => {
    const slot = Number(card.dataset.qslot);
    const waiting = (S.pending || []).some(p => p.r.slot === slot);
    if (!waiting && (S.items || []).some(i => i.slot === slot && !/message/i.test(i.src || ''))) return card.remove();
    const input = card.querySelector('input[id^="qAns_"]');
    if (!replies[slot] || !waiting || !input) return;
    input.value = replies[slot]; input.readOnly = true;
    const btn = input.parentElement.querySelector('button.p');
    btn.textContent = 'Approve this answer'; btn.onclick = goApprove;
    input.parentElement.insertAdjacentHTML('beforebegin', '<div class="sm" style="margin-top:6px"><b>✓ Answered by client.</b> Waiting for your approval.</div>');
  });
  if (S.tab === 'cl' && S.pending.length && (S.signoffs || []).some(s => s.signed)) {
    const h = [...document.querySelectorAll('h3.gh')].find(x => /status/i.test(x.textContent));
    if (h) h.insertAdjacentHTML('afterend', '<button type="button" class="p" onclick="goApprove()">Review &amp; approve new items from client</button>');
  }
}
// Redraws keep opened boxes open and keep the scroll position
const draw = render;
let lastTab = '';
render = function () {
  const key = d => d.querySelector('summary')?.textContent.trim();
  const same = S && S.tab === lastTab, sc = document.querySelector('.main-scroll'), y = sc?.scrollTop;
  const open = new Set([...document.querySelectorAll('details[open]')].map(key));
  draw.apply(this, arguments);
  if (same) { document.querySelectorAll('details').forEach(d => { if (open.has(key(d))) d.open = true; }); if (sc) sc.scrollTop = y; }
  lastTab = S && S.tab;
  decorate();
};
// Walkthrough
const STEPS = [
  ['left', '#sbOpenBtn, #sbCloseBtn', 'Left panel', 'This button opens and closes your main menu.'],
  ['left', 'Requirements', 'Requirements', 'See what is confirmed, waiting and missing.'],
  ['left', 'Questions', 'Questions', 'Answer open points or send them to your client.'],
  ['left', 'Approvals', 'Approvals', 'Accept, edit or reject each item.'],
  ['left', 'Build Prompt', 'Build Prompt', 'Create the prompt to build the website.'],
  ['left', 'Client Sign-off', 'Client Sign-off', 'Get the client’s final Yes or No.'],
  ['', '#rpToggleBtn', 'Right panel', 'This button opens your project documents.'],
  ['right', 'Message', 'Message', 'The client’s own words, marked by status.'],
  ['right', 'Brief', 'Brief', 'Your project brief. Copy or print it.'],
  ['right', 'Summary', 'Summary', 'A quick view of the project.'],
  ['right', 'Readiness', 'Readiness', 'Shows if you are ready to start building.'],
  ['', '#testGeminiBtn, #aiStatusPill', 'Gemini AI', 'Check that the AI is connected.']];
const $all = q => [...document.querySelectorAll(q)];
const onScreen = e => { const r = e.getBoundingClientRect(); return r.width && r.height && r.right > 8 && r.left < innerWidth - 8; };
const sideOpen = () => $all('#sidebar .sb-item').some(onScreen);
const rightOpen = () => !!document.querySelector('.app-shell.right-open');
function tour() {
  if (document.querySelector('.tour-card')) return;
  const make = c => { const e = document.createElement('div'); e.className = c; document.body.append(e); return e; };
  const block = make('tour-block'), ring = make('tour-ring'), card = make('tour-card');
  const narrow = innerWidth <= 800, hadSide = sideOpen(), hadRight = rightOpen();
  let i = 0;
  const setRight = on => { if (rightOpen() !== on) document.getElementById('rpToggleBtn')?.click(); };
  const setSide = on => {
    if (sideOpen() === on) return;
    if (on) document.getElementById('sbOpenBtn')?.click();
    else if (narrow) document.getElementById('backdrop')?.click();
  };
  const end = () => { [block, ring, card].forEach(e => e.remove()); setRight(hadRight); setSide(hadSide); };
  const show = () => {
    const [panel, target, title, text] = STEPS[i];
    setRight(panel === 'right');
    if (narrow) setSide(panel === 'left' && i > 0); else if (panel === 'left') setSide(true);
    card.style.visibility = ring.style.visibility = 'hidden';
    setTimeout(() => place(target, panel, title, text), 380);
  };
  const place = (target, panel, title, text) => {
    const list = target[0] === '#' ? $all(target) : $all(panel === 'left' ? '#sidebar .sb-item' : '.right-pane button')
      .filter(e => e.textContent.trim().startsWith(target));
    const el = list.find(onScreen);
    if (!el) { if (++i < STEPS.length) show(); else end(); return; }
    el.scrollIntoView({ block: 'nearest' });
    const r = el.getBoundingClientRect(), last = i === STEPS.length - 1;
    Object.assign(ring.style, { visibility: '', left: r.left - 4 + 'px', top: r.top - 4 + 'px', width: r.width + 8 + 'px', height: r.height + 8 + 'px' });
    card.innerHTML = `<b>${title}</b><p>${text}</p><div class="tour-foot"><span>${i + 1} / ${STEPS.length}</span><span>${last ? '' : '<button class="skip">Skip</button>'}<button class="next">${last ? 'Finish' : 'Next'}</button></span></div>`;
    card.querySelector('.next').onclick = () => { if (++i < STEPS.length) show(); else end(); };
    card.querySelector('.skip')?.addEventListener('click', end);
    const w = card.offsetWidth, h = card.offsetHeight, fit = (v, max) => Math.max(10, Math.min(v, max - 10));
    let x, y, side;
    if (panel === 'left' && i > 0 && r.right + w + 24 < innerWidth) {
      side = 'left'; x = r.right + 16; y = fit(r.top - 12, innerHeight - h);
    } else {
      side = r.bottom + h + 24 < innerHeight ? 'top' : 'bottom';
      x = fit(r.left + r.width / 2 - w / 2, innerWidth - w); y = side === 'top' ? r.bottom + 16 : r.top - h - 16;
    }
    card.dataset.side = side;
    card.style.setProperty('--notch', (side === 'left' ? r.top + r.height / 2 - y : r.left + r.width / 2 - x) + 'px');
    Object.assign(card.style, { left: x + 'px', top: y + 'px', visibility: '' });
  };
  show();
}
let inside = false;
setInterval(async () => {
  const bar = document.querySelector('.topbar'), now = !!(bar && bar.getClientRects().length);
  if (now === inside) return;
  inside = now;
  if (!now) return;
  try {
    const me = await (await fetch('/api/me')).json(), name = (me.user && (me.user.username || me.user)) || me.username;
    if (!name) { inside = false; return; }
    if (name !== 'demo') { if (localStorage.getItem('br_tour_' + name)) return; localStorage.setItem('br_tour_' + name, '1'); }
    setTimeout(tour, 600);
  } catch (e) { /* no walkthrough */ }
}, 800);
