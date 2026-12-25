(async () => {
  const sign = location.pathname.startsWith('/s/');
  const url = '/api/c/' + (sign ? 's/' : '') + encodeURIComponent(location.pathname.split('/').pop());
  const f = document.getElementById('f');
  const receipt = document.getElementById('receipt');
  const msg = document.getElementById('msg');
  const title = document.getElementById('title');
  const themeBtn = document.getElementById('cThemeBtn');

  function syncTheme() {
    const exp = document.documentElement.dataset.theme;
    const dark = exp === 'dark' || (!exp && window.matchMedia('(prefers-color-scheme: dark)').matches);
    themeBtn.textContent = dark ? 'Light mode' : 'Dark mode';
  }
  themeBtn.onclick = () => {
    const exp = document.documentElement.dataset.theme;
    const dark = exp === 'dark' || (!exp && window.matchMedia('(prefers-color-scheme: dark)').matches);
    const next = dark ? 'light' : 'dark';
    document.documentElement.dataset.theme = next;
    try { localStorage.setItem('br_theme', next); } catch (e) {}
    syncTheme();
  };
  syncTheme();

  const el = (p, tag, props) => {
    const e = Object.assign(document.createElement(tag), props || {});
    p.append(e);
    return e;
  };
  const add = (tag, text, cls) => el(f, tag, { textContent: text || '', className: cls || '' });
  const radio = (p, name, value, label) => {
    const l = el(p, 'label', { className: 'opt-row' });
    const r = el(l, 'input', { type: 'radio', name, value });
    el(l, 'span', { textContent: label });
    return r;
  };

  function showReceipt(projectName, rec) {
    receipt.innerHTML = '';
    const card = el(receipt, 'div', { className: 'card' });
    el(card, 'span', { className: 'badge', textContent: 'CONFIRMED · LOCKED RECORD' });
    el(card, 'h2', { textContent: projectName + ' — Sign-off Receipt', style: 'margin-top:4px' });
    const meta = [rec.date ? 'Submitted: ' + rec.date : '', rec.signer_name ? 'Confirmed by: ' + rec.signer_name : '', rec.signer_email ? 'Email: ' + rec.signer_email : ''].filter(Boolean).join(' · ');
    if (meta) el(card, 'p', { className: 'lead', textContent: meta, style: 'margin-bottom:12px' });
    (rec.lines || []).forEach(l => {
      const row = el(card, 'div', { style: 'padding:8px 0;border-top:1px solid var(--bd)' });
      el(row, 'span', { className: l.ok ? 'badge' : 'badge warn', textContent: l.ok ? 'CONFIRMED' : 'NEEDS CHANGE' });
      el(row, 'div', { textContent: l.text, style: 'font-weight:600' });
      if (l.comment) el(row, 'div', { textContent: 'Comment: ' + l.comment, style: 'color:var(--mu);font-size:13px;margin-top:3px' });
    });
    if (rec.open && rec.open.length) {
      el(card, 'h2', { textContent: 'Items still open (not agreed)' });
      rec.open.forEach(o => el(card, 'div', { textContent: '• ' + o, style: 'color:var(--mu);font-size:13.5px' }));
    }
    const actions = el(card, 'div', { className: 'inline-row no-print', style: 'margin-top:14px' });
    const pr = el(actions, 'button', { type: 'button', className: 'p', textContent: 'Print / Save PDF Receipt' });
    pr.onclick = () => window.print();
    receipt.hidden = false;
  }

  try {
    const r = await fetch(url, { credentials: 'omit' });
    const d = await r.json();
    if (!r.ok) throw Error(d.error);
    title.textContent = d.project;

    if (sign && d.signed) {
      const card = el(receipt, 'div', { className: 'card' });
      el(card, 'span', { className: 'badge', textContent: 'ALREADY SUBMITTED' });
      el(card, 'p', { textContent: 'This sign-off confirmation was already submitted on ' + d.signed + '.' });
      receipt.hidden = false;
      return;
    }

    let getBody;
    if (sign) {
      add('p', 'Review each line below and confirm whether it matches what you want. This is a confirmation record, not a legal signature. You can submit once.', 'lead');
      const signerCard = add('fieldset');
      el(signerCard, 'legend', { textContent: 'Your details (optional)' });
      const row = el(signerCard, 'div', { className: 'inline-row' });
      const nameIn = el(el(row, 'label', { textContent: 'Your name' }), 'input', { type: 'text', maxLength: 120, placeholder: 'e.g. Alex Rivera' });
      const emailIn = el(el(row, 'label', { textContent: 'Email' }), 'input', { type: 'email', maxLength: 120, placeholder: 'alex@company.com' });

      const rows = d.lines.map((t, i) => {
        const s = add('fieldset');
        el(s, 'legend', { textContent: (i + 1) + '. ' + t });
        const yes = radio(s, 'l' + i, 'y', 'Yes, that’s what I meant');
        const no = radio(s, 'l' + i, 'n', 'No, this needs a change');
        yes.required = true;
        return { yes, no, c: el(s, 'textarea', { maxLength: 1000, placeholder: 'Optional comment or requested change…' }) };
      });
      if (d.open.length) {
        const openBox = el(f, 'div', { className: 'card' });
        el(openBox, 'span', { className: 'badge warn', textContent: 'NOT AGREED YET' });
        el(openBox, 'h2', { textContent: 'Open points (will not be assumed)', style: 'margin-top:4px' });
        d.open.forEach(t => el(openBox, 'p', { textContent: '• ' + t, style: 'margin:4px 0;color:var(--mu);font-size:13.5px' }));
      }
      getBody = () => ({
        signer_name: nameIn.value.trim(),
        signer_email: emailIn.value.trim(),
        answers: rows.map(r => ({ ok: r.yes.checked, comment: r.c.value }))
      });
    } else {
      add('p', 'We will not guess what vague words mean. Please choose a clear option or tell us in your own words.', 'lead');
      const fields = d.questions.map((q, i) => {
        const s = add('fieldset');
        el(s, 'legend', { textContent: (i + 1) + '. ' + q });
        const type = (d.types || [])[i];
        if (type === 'design') {
          const radios = ['Minimal', 'Bold', 'Corporate', 'None of these'].map(n => {
            const rad = radio(s, 'd' + i, n === 'None of these' ? 'none' : n, n);
            if (n !== 'None of these') {
              el(s, 'div', {
                className: 'pv ' + n,
                innerHTML: '<b>Your headline</b><span>A short line introducing your business.</span><i>Call to action</i>'
              });
            }
            return rad;
          });
          const t = el(s, 'textarea', { maxLength: 1000, placeholder: 'If none of these fit, describe what you prefer or paste an example link…' });
          return () => {
            const rad = radios.find(x => x.checked);
            return rad ? { choice: rad.value, text: t.value } : '';
          };
        }
        if (type === 'time') {
          const row = el(s, 'div', { className: 'inline-row' });
          const date = el(el(row, 'label', { textContent: 'Exact target date' }), 'input', { type: 'date' });
          const num = el(el(row, 'label', { textContent: 'Or within (number)' }), 'input', { type: 'number', min: 1, max: 365, placeholder: 'e.g. 3' });
          const unit = el(el(row, 'label', { textContent: 'Unit' }), 'select');
          ['days', 'weeks', 'months'].forEach(x => el(unit, 'option', { textContent: x }));
          return () => date.value ? { date: date.value } : num.value ? { amount: Number(num.value), unit: unit.value } : '';
        }
        const t = el(s, 'textarea', { maxLength: 1000, placeholder: 'Type your answer here…' });
        return () => t.value;
      });
      getBody = () => ({ answers: fields.map(g => g()) });
    }

    const b = add('button', sign ? 'Submit confirmation once' : 'Send answers', 'p');
    f.hidden = false;
    f.onsubmit = async e => {
      e.preventDefault();
      b.disabled = true;
      msg.textContent = 'Sending…';
      try {
        const res = await fetch(url, {
          method: 'POST',
          credentials: 'omit',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify(getBody())
        });
        const out = await res.json();
        if (!res.ok) throw Error(out.error);
        f.hidden = true;
        msg.textContent = sign ? 'Thank you. Your confirmation has been recorded.' : 'Thank you. Your answers were sent to the project owner.';
        if (sign && out.record) showReceipt(d.project, out.record);
      } catch (x) {
        msg.textContent = x.message + ' Your text is still here.';
        b.disabled = false;
      }
    };
  } catch (x) {
    title.textContent = 'Link not available';
    msg.textContent = x.message;
  }
})();
