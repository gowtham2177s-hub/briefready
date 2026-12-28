"""Pure Python checks: nothing here talks to the network or the database."""
import io, json, re, xml.etree.ElementTree as ET, zipfile, zlib

CATEGORIES = ['type', 'objective', 'audience', 'pages', 'features', 'design', 'branding', 'content', 'media',
              'roles', 'authentication', 'integrations', 'platform', 'budget', 'timeline', 'responsibilities']
SLOT_NAMES = ['Project Type', 'Project Objective', 'Target Audience', 'Pages and Sections', 'Features and Functionality',
              'Design Preferences', 'Branding and Identity', 'Content and Copy', 'Media and Assets',
              'User Roles and Permissions', 'Authentication and Security', 'Integrations and APIs',
              'Platform and Technology', 'Budget', 'Deadline and Timeline', 'Responsibilities and Ownership']
SINGLE = {'type', 'objective', 'color', 'pagecount', 'budget', 'deadline', 'style'}
VAGUE = re.compile(r'\b(modern|clean|simple|professional|attractive|beautiful|nice|user[- ]friendly|quickly|asap|soon|fast|'
                   r'urgently|urgent|as soon as possible|affordable|cheap|low[- ]cost|reasonable|everything|whatever|'
                   r'all (?:the )?(?:necessary )?features|jaldi|fatafat|sasta|kam budget)\b', re.I)
UNSURE = re.compile(r"^\s*(?:i )?(?:don'?t know|not sure|tbd|later|no idea|decide later|maybe)\b", re.I)
FOLLOW_UP = {5: 'What should the design look like? Please share one or two example sites you like.',
             14: 'What date or time range do you need this by?',
             13: 'What budget range do you have in mind?',
             4: 'Which features must be included, and which are optional?'}
FEATURES = [('login', 10, r'log[- ]?in|sign[- ]?in|user accounts?|authentication|discord login|google login|oauth'),
            ('online payment', 11, r'online payments?|payment gateway|payments?|checkout|stripe|razorpay|paypal|subscriptions?|entry fees?'),
            ('product listings', 4, r'product listings?|product catalog(?:ue)?'), ('shopping cart', 4, r'cart'),
            ('admin panel', 9, r'admin (?:panel|dashboard)|dashboard'), ('search', 4, r'search'), ('blog', 4, r'blog'),
            ('contact form', 4, r'contact form'), ('chat feature', 4, r'live chat|chat ?bot'),
            ('google maps', 11, r'google maps'), ('newsletter', 4, r'newsletter'),
            ('user profiles', 9, r'user profiles?|profiles?')]

def norm(s):
    return ' '.join(str(s).lower().split())

def evidence_ok(quote, text):
    """True only if the quote appears in the saved source on word boundaries."""
    q = norm(quote)
    return bool(q) and re.search(r'(?<!\w)' + re.escape(q) + r'(?!\w)', norm(text)) is not None

def clean(value, limit):
    """Untrusted text: strip control characters and cap the length."""
    return re.sub(r'[\x00-\x08\x0b-\x1f\x7f]', '', str(value if value is not None else '')).strip()[:limit]

def value_of(label):
    return norm(re.sub(r'^[^:]{1,40}: ', '', label)).strip(' .,;')

def vague_words(text):
    return [m.group(0) for m in VAGUE.finditer(text)]

def key_for(slot, value, given=''):
    """A stable key, so that the same topic from different sources can be compared."""
    given = norm(given)
    if given in SINGLE or given.startswith(('feat:', 'page:')):
        return given[:80]
    for name, fslot, pattern in FEATURES:
        if slot in (4, 9, 10, 11) and re.search(r'(?<!\w)(?:' + pattern + r')(?!\w)', value, re.I):
            return 'feat:' + name
    single = {0: 'type', 1: 'objective', 13: 'budget', 14: 'deadline'}.get(slot)
    if single:
        return single
    if slot == 3:
        return 'pagecount' if re.search(r'\b(\d+|one|two|three|four|five|six|seven|eight|ten)[- ]pages?\b', value, re.I) else 'page:' + norm(value)[:60]
    return ('feat:' if slot == 4 else f's{slot}:') + norm(value)[:60]

def conflicts(a, b):
    """Two findings on the same topic that cannot both be true."""
    if a['key'] != b['key'] or a['kind'] != 'requirement' or b['kind'] != 'requirement':
        return False
    if ('Excluded' in a['flags']) != ('Excluded' in b['flags']):
        return True
    if a['key'] not in SINGLE:
        return False
    x, y = value_of(a['label']), value_of(b['label'])
    return x != y and x not in y and y not in x

def finding(kind, slot, key, label, quote='', flags=(), question=''):
    label = clean_repeated(label)
    return {'kind': kind, 'slot': slot, 'key': key, 'label': label, 'quote': quote,
            'flags': list(flags), 'question': question}

def clean_repeated(label):
    """Collapse consecutive duplicate words and redundant trailing slot phrases."""
    s = clean(label, 400)
    if not s:
        return s
    m = re.match(r'^([^:]{1,40}:\s*)(.+)$', s)
    prefix, val = (m.group(1), m.group(2)) if m else ('', s)
    # Collapse consecutive duplicated words such as "blue and and white" or "website website"
    val = re.sub(r'\b([a-z0-9]+)(?:\s+\1\b)+', r'\1', val, flags=re.I)
    p_low = prefix.lower()
    if 'colour scheme' in p_low or 'color scheme' in p_low or 'design' in p_low:
        val = re.sub(r'\s+(?:colou?r\s+scheme|design\s+preferences?)$', '', val, flags=re.I).strip()
    elif 'budget' in p_low:
        val = re.sub(r'\s+budget$', '', val, flags=re.I).strip()
    elif 'timeline' in p_low or 'deadline' in p_low:
        val = re.sub(r'\s+(?:timeline|deadline)$', '', val, flags=re.I).strip()
    return (prefix + (val or (m.group(2) if m else s))).strip()

def from_gemini(data, source_text):
    """Validate Gemini's JSON (accepting {"items":[...]} or bare list [...]). Returns (findings, dropped)."""
    if isinstance(data, list):
        data = {'items': data}
    if not isinstance(data, dict) or not isinstance(data.get('items'), list):
        raise ValueError('items list missing')
    out, dropped = [], 0
    for raw in data['items'][:60]:
        if not isinstance(raw, dict):
            dropped += 1
            continue
        kind, category = raw.get('kind'), raw.get('category')
        value, quote = clean(raw.get('value'), 300), clean(raw.get('quote'), 500)
        question = clean(raw.get('question'), 300)
        if kind not in ('requirement', 'unclear', 'missing', 'contradiction') or category not in CATEGORIES or not value:
            dropped += 1
            continue
        slot = CATEGORIES.index(category)
        if kind == 'missing':
            quote = ''
        elif not evidence_ok(quote, source_text):
            dropped += 1
            continue
        flags = [f for f, k in (('Excluded', 'excluded'), ('Conditional', 'conditional')) if raw.get(k) is True]
        if kind == 'requirement' and VAGUE.fullmatch(value):
            kind = 'unclear'
        label = f'{SLOT_NAMES[slot]}: {value}'
        key = key_for(slot, value)
        if kind != 'requirement':
            key = f'{kind}:{slot}:{norm(value)[:60]}'
        out.append(finding(kind, slot, key, label, quote, flags, question or (FOLLOW_UP.get(slot, '') if kind == 'unclear' else '')))
    return out + missed_vague(out, source_text), dropped

def missed_vague(found, text):
    """Vague words must be flagged even if the model overlooked them."""
    out = []
    for word in dict.fromkeys(w.lower() for w in vague_words(text)):
        if any(f['kind'] == 'unclear' and word in norm(f['quote']) for f in found):
            continue
        slot = 14 if word in ('quickly', 'asap', 'soon', 'fast', 'urgently', 'urgent', 'as soon as possible', 'jaldi', 'fatafat') else \
            13 if word in ('affordable', 'cheap', 'low-cost', 'low cost', 'reasonable', 'sasta', 'kam budget') else \
            4 if 'features' in word or word in ('everything', 'whatever') else 5
        out.append(finding('unclear', slot, 'vague:' + word, f'Vague term: “{word}”', word,
                           question=f'You wrote “{word}”. ' + FOLLOW_UP[slot]))
    return out

def from_rules(candidates, source_text, require_quote=True):
    """Validate findings proposed by the browser's rules or by interview choices."""
    out, dropped = [], 0
    for raw in candidates[:60] if isinstance(candidates, list) else []:
        if not isinstance(raw, dict):
            dropped += 1
            continue
        slot, label = raw.get('slot'), clean(raw.get('label'), 400)
        quote = clean(raw.get('quote'), 500) if require_quote else source_text
        if type(slot) is not int or not 0 <= slot <= 15 or not label or (require_quote and not evidence_ok(quote, source_text)):
            dropped += 1
            continue
        kind = 'unclear' if raw.get('cls') == 'U' else 'requirement'
        flags = [f for f in raw.get('flags', []) if f in ('Excluded', 'Conditional', 'Suggestion', 'Possibility', 'Question', 'Preference')] \
            if isinstance(raw.get('flags'), list) else []
        key = key_for(slot, value_of(label), clean(raw.get('key'), 80))
        question = f'You wrote “{quote[:80]}”. ' + FOLLOW_UP.get(slot, 'What exactly do you mean?') if kind == 'unclear' else ''
        out.append(finding(kind, slot, key, label, quote, flags, question))
    return out, dropped

def from_answer(slot, answer):
    """A client's typed answer, kept verbatim. Vague or unsure answers stay unclear."""
    kind = 'unclear' if UNSURE.search(answer) or VAGUE.search(answer) else 'requirement'
    label = f'{SLOT_NAMES[slot]}: {answer[:300]}'
    key = key_for(slot, answer)
    if kind == 'unclear':
        key = f'unclear:{slot}:{norm(answer)[:60]}'
    return finding(kind, slot, key, label, answer, question=FOLLOW_UP.get(slot, '') if kind == 'unclear' else '')

PROMPT_SECTIONS_10 = [
    ('overview', '1. Developer Role and Project Overview'),
    ('goal_users', '2. Goal and Target Users'),
    ('pages_features', '3. Pages, Features and Behaviour'),
    ('flows_design', '4. User Flows and Design'),
    ('database_data', '5. Database and Data Requirements'),
    ('integrations_tech', '6. Integrations and Technology'),
    ('constraints', '7. Constraints, Budget and Deadline'),
    ('acceptance', '8. Quality and Acceptance Criteria'),
    ('testing_open', '9. Testing and Open Questions'),
    ('delivery', '10. Development and Delivery Instructions'),
]

def prompt_draft_status(accepted):
    """Return (is_draft, missing_core_names) when Goal, Pages, or Features are absent."""
    req = [i for i in accepted if i['kind'] == 'requirement' and 'Excluded' not in i['flags']]
    covered = {i['slot'] for i in req}
    missing = []
    if 1 not in covered and 0 not in covered:
        missing.append('Goal')
    if 3 not in covered:
        missing.append('Pages')
    if not (covered & {4, 9, 10, 11}):
        missing.append('Features')
    return bool(missing), missing

def build_prompt(name, accepted, disputed_slots, signed_ids=()):
    """Build 10-section developer prompt from approved items only."""
    req = [i for i in accepted if i['kind'] == 'requirement']
    if not accepted:
        return ''
    signed_set = set(signed_ids or ())
    def fmt_req(i):
        v = re.sub(r'^[^:]{1,40}: ', '', i['label'])
        tag = ' [Signed-Off Baseline]' if i.get('id') in signed_set else ''
        cond = ' (only if the stated condition is met)' if 'Conditional' in i['flags'] else ''
        return f'{v}{cond}{tag} (#R{i.get("id", "?")})'
    def pick(slots, excluded=False):
        return [fmt_req(i) for i in req if i['slot'] in slots and ('Excluded' in i['flags']) == excluded]

    is_draft, missing_core = prompt_draft_status(accepted)
    draft_tag = f' [DRAFT — missing: {", ".join(missing_core)}]' if is_draft else ''
    goal_list = pick([0, 1, 2])
    pages = pick([3])
    features = pick([4, 9, 10, 11])
    design = pick([5, 6])
    data_reqs = [fmt_req(i) for i in req if i['slot'] in (4, 8, 9, 10) and 'Excluded' not in i['flags']]
    integrations = pick([11, 12])
    constraints = pick([7, 13, 14, 15]) + ['Do NOT include: ' + v for v in pick(range(16), True)]
    checks = ([f'The {v} screen/page renders cleanly and is reachable' for v in pages]
              + [f'{v} behaves strictly as approved' for v in features]
              + [f'Confirm excluded scope is absent: {v}' for v in pick(range(16), True)])

    guess = [re.sub(r'^[^:]{1,40}: ', '', i['label']) + (f' (ask: {i["question"]})' if i['question'] else '')
             for i in accepted if i['kind'] != 'requirement']
    covered = {i['slot'] for i in req}
    guess += [f'{SLOT_NAMES[s]}: not specified' for s in (1, 2, 3, 4, 5, 7, 12, 13, 14) if s not in covered]
    guess += [f'{SLOT_NAMES[s]}: the client gave conflicting information, confirm before building' for s in sorted(disputed_slots)]

    def sec(title, lines):
        body = '\n'.join('- ' + l for l in lines) if lines else '- None specified yet — see DO NOT GUESS below'
        return f'## {title}\n{body}'

    header = (f'# Build prompt: {name}{draft_tag}\n'
              'Role: Senior Full-Stack Developer. Build ONLY the verified requirements approved below.')
    overview_lines = (goal_list or [f'Project: {name}']) + (
        ['Baseline status: Locked against latest client sign-off'] if signed_set else ['Baseline status: Approved project requirements']
    )
    flows = (design or ['Follow clean, responsive layout consistent with approved pages']) + [
        f'Primary flow covers approved features ({len(features)} confirmed)' if features else 'Primary flow awaits confirmed features'
    ]
    delivery = [
        'Implement incremental tests verifying each acceptance check.',
        'Do not invent unapproved features, tools, prices, or deadlines listed in DO NOT GUESS.',
        'Deliver runnable build with clear setup and verification steps.',
    ]
    guess_block = '## DO NOT GUESS\n' + ('\n'.join('- ' + g for g in guess) if guess else '- No open questions remaining')
    return '\n\n'.join([
        header,
        sec('1. Developer Role and Project Overview', overview_lines),
        sec('2. Goal and Target Users', goal_list),
        sec('3. Pages, Features and Behaviour', pages + features),
        sec('4. User Flows and Design', flows),
        sec('5. Database and Data Requirements', data_reqs or ['Persist only data required by approved features']),
        sec('6. Integrations and Technology', integrations),
        sec('7. Constraints, Budget and Deadline', constraints),
        sec('8. Quality and Acceptance Criteria', checks),
        '## 9. Testing and Open Questions\n- Write automated tests for every approved feature and exclusion.\n\n' + guess_block,
        sec('10. Development and Delivery Instructions', delivery),
    ])

def verify_prompt_evidence_lock(sections_dict, accepted):
    """Ensure every 10-section key is complete (not cut off) and represents every approved requirement."""
    if not isinstance(sections_dict, dict):
        return False, 'Prompt payload is not a dictionary.'
    req = [i for i in accepted if i['kind'] == 'requirement']
    full_parts = []
    for key, _ in PROMPT_SECTIONS_10:
        val = clean(sections_dict.get(key), 4000)
        if not val or len(val) < 12 or val.endswith(('...', '…')):
            return False, f'Section "{key}" is missing or incomplete.'
        full_parts.append(val)
    combined = norm('\n'.join(full_parts))
    allowed_nums = set(re.findall(r'\d+', ' '.join(i['label'] + ' ' + i.get('quote', '') for i in req)))
    # Allow section header numbers 1..10
    allowed_nums |= {str(n) for n in range(1, 11)}
    # Verify every approved requirement is represented either by #R<id> or key content tokens
    for item in req:
        rid_tok = f'r{item.get("id")}'
        val = norm(value_of(item['label']))
        toks = [w for w in re.findall(r'[a-z0-9]+', val) if len(w) > 2]
        matched = (rid_tok in combined) or (toks and all(t in combined for t in toks[:3]))
        if not matched:
            return False, f'Missing approved requirement in generated prompt: {item["label"]}'
    return True, ''

def format_10_section_prompt(name, sections_dict, base_prompt, accepted):
    """Assemble verified Gemini 10-section prompt preserving DO NOT GUESS & draft header."""
    is_draft, missing_core = prompt_draft_status(accepted)
    draft_tag = f' [DRAFT — missing: {", ".join(missing_core)}]' if is_draft else ''
    guess_part = base_prompt.split('## DO NOT GUESS', 1)[1] if '## DO NOT GUESS' in base_prompt else '\n- Confirm open items before building'
    if '\n## 10.' in guess_part:
        guess_part = guess_part.split('\n## 10.', 1)[0]
    blocks = [f'# Build prompt: {name}{draft_tag}\nRole: Senior Full-Stack Developer. Verified Evidence-Locked prompt.']
    for key, title in PROMPT_SECTIONS_10:
        text = clean(sections_dict.get(key), 4000)
        blocks.append(f'## {title}\n{text}')
    blocks.append('## DO NOT GUESS' + guess_part)
    return '\n\n'.join(blocks)

SECTIONS = ['goal', 'pages', 'features', 'design', 'constraints', 'acceptance_checks']

def check_wording(data, accepted):
    """Keep only AI-written lines that cite approved items and add no new numbers."""
    by_id = {i['id']: i for i in accepted if i['kind'] == 'requirement'}
    out = {}
    for section in SECTIONS:
        out[section] = []
        for line in data.get(section, []) if isinstance(data.get(section), list) else []:
            if not isinstance(line, dict) or not isinstance(line.get('ids'), list):
                continue
            text = clean(line.get('text'), 400).replace('\n', ' ')
            cited = [by_id[i] for i in line['ids'] if type(i) is int and i in by_id]
            source = ' '.join(c['label'] + ' ' + c['quote'] for c in cited)
            if text and cited and set(re.findall(r'\d+', text)) <= set(re.findall(r'\d+', source)):
                out[section].append(text)
    return out

def apply_wording(prompt, wording):
    """Swap in checked AI wording section by section; DO NOT GUESS is never AI-written."""
    titles = {'goal': ('## Goal\n', '## 2. Goal and Target Users\n'),
              'pages': ('## Pages\n', '## 3. Pages, Features and Behaviour\n'),
              'features': ('## Features\n', '## 3. Pages, Features and Behaviour\n'),
              'design': ('## Design\n', '## 4. User Flows and Design\n'),
              'constraints': ('## Constraints\n', '## 7. Constraints, Budget and Deadline\n'),
              'acceptance_checks': ('## Acceptance checks\n', '## 8. Quality and Acceptance Criteria\n')}
    blocks = prompt.split('\n\n')
    for key, hdrs in titles.items():
        if not wording.get(key):
            continue
        for n, b in enumerate(blocks):
            if any(b.startswith(h) for h in hdrs):
                title_line = b.split('\n')[0]
                keep = [l for l in b.split('\n')[1:] if l.startswith('- Do NOT include') or ' is not present' in l or 'excluded scope' in l]
                existing_extra = [l for l in b.split('\n')[1:] if key == 'pages' and not any(l.startswith('- ' + w) for w in wording.get('features', [])) and 'Feature' in l]
                blocks[n] = '\n'.join([title_line] + ['- ' + t for t in wording[key]] + existing_extra + keep)
                break
    return '\n\n'.join(blocks)

PREVIEWS = ('Minimal', 'Bold', 'Corporate')
VAGUE_KIND = {'design': (5, r'modern|clean|simple|professional|attractive|beautiful|nice'),
              'time': (14, r'quick|quickly|asap|soon|fast|urgent|urgently|as soon as possible')}

def vague_items(items, kind):
    slot, words = VAGUE_KIND[kind]
    return [i['id'] for i in items if i['kind'] == 'unclear' and i['slot'] == slot
            and re.search(r'\b(?:' + words + r')\b', i['label'] + ' ' + i['quote'], re.I)]

def line_text(i):
    return (('Do NOT include: ' if 'Excluded' in i['flags'] else '') + i['label']
            + (' (only if the stated condition is met)' if 'Conditional' in i['flags'] else ''))

def _pdf_text(raw):
    chunks = []
    # Scan uncompressed streams and zlib-compressed FlateDecode streams for PDF text operators
    parts = [raw]
    for m in re.finditer(rb'stream[\r\n]+(.*?)[\r\n]+endstream', raw, re.S):
        stream = m.group(1)
        try:
            parts.append(zlib.decompress(stream))
        except Exception:
            parts.append(stream)
    for part in parts:
        for bt in re.finditer(rb'BT(.*?)ET', part, re.S):
            block = bt.group(1)
            for s in re.finditer(rb'\(([^()\\]*(?:\\.[^()\\]*)*)\)\s*(?:Tj|\'|")|\[(.*?)\]\s*TJ', block, re.S):
                raw_lit = s.group(1)
                if raw_lit is not None:
                    txt = re.sub(rb'\\([()\\])', rb'\1', raw_lit).replace(rb'\n', b'\n').replace(rb'\r', b' ')
                    chunks.append(txt.decode('latin-1', errors='ignore'))
                else:
                    inner = [re.sub(rb'\\([()\\])', rb'\1', x.group(1)).decode('latin-1', errors='ignore')
                             for x in re.finditer(rb'\(([^()\\]*(?:\\.[^()\\]*)*)\)', s.group(2))]
                    if inner:
                        chunks.append(''.join(inner))
    return re.sub(r'[ \t]+', ' ', ' '.join(chunks)).strip()

def extract_doc_text(filename, raw, limit=5000):
    """Extract readable plain text from .txt, .md, .csv, .json, .docx, or text-based .pdf."""
    ext = (filename.rsplit('.', 1)[-1].lower() if '.' in filename else '')
    text = ''
    if ext in ('txt', 'md', 'csv', 'json', 'log'):
        text = raw.decode('utf-8', errors='replace')
    elif ext == 'docx':
        try:
            with zipfile.ZipFile(io.BytesIO(raw)) as zf:
                xml_bytes = zf.read('word/document.xml')
            root = ET.fromstring(xml_bytes)
            paras = []
            for p in root.iter():
                if p.tag.endswith('}p'):
                    runs = [t.text for t in p.iter() if t.tag.endswith('}t') and t.text]
                    if runs:
                        paras.append(''.join(runs))
            text = '\n'.join(paras)
        except Exception as e:
            raise ValueError('Could not read this .docx file.') from e
    elif ext == 'pdf':
        text = _pdf_text(raw)
        if not text:
            raise ValueError('No readable text found in this PDF (it may be scanned). Paste the text instead.')
    else:
        raise ValueError('Unsupported file type. Upload .txt, .md, .csv, .json, .docx, or text-based .pdf.')
    cleaned = clean(text, limit + 1)
    if not cleaned:
        raise ValueError('The uploaded file appears to be empty.')
    truncated = len(cleaned) > limit
    return cleaned[:limit], truncated

MEDIA_MIME = {
    'png': 'image/png', 'jpg': 'image/jpeg', 'jpeg': 'image/jpeg', 'webp': 'image/webp',
    'mp3': 'audio/mpeg', 'wav': 'audio/wav', 'm4a': 'audio/mp4', 'ogg': 'audio/ogg', 'webm': 'audio/webm',
}

def media_mime(filename):
    ext = (filename.rsplit('.', 1)[-1].lower() if '.' in filename else '')
    return MEDIA_MIME.get(ext)

def _deadline_days(accepted):
    for i in accepted:
        if i['kind'] == 'requirement' and i['slot'] == 14 and 'Excluded' not in i['flags']:
            txt = norm(i['label'] + ' ' + i['quote'])
            if 'tomorrow' in txt:
                return 1
            m = re.search(r'\b(\d+)\s+(day|week|month)s?\b', txt)
            if m:
                n, u = int(m.group(1)), m.group(2)
                return n * (30 if u == 'month' else 7 if u == 'week' else 1)
            if 'next week' in txt or 'this week' in txt:
                return 7
    return None

def _budget_amount(accepted):
    for i in accepted:
        if i['kind'] == 'requirement' and i['slot'] == 13 and 'Excluded' not in i['flags']:
            m = re.search(r'([$₹£€])\s?(\d[\d,]*)(\s*k)?', i['label'] + ' ' + i['quote'], re.I)
            if m:
                val = int(m.group(2).replace(',', '')) * (1000 if m.group(3) else 1)
                return m.group(1), val
    return None, None

def feasibility(accepted, est=None):
    """Cross-requirement logical contradictions and timeline/budget feasibility alerts."""
    reqs = [i for i in accepted if i['kind'] == 'requirement']
    has_inc = lambda *keys: [i for i in reqs if (i['key'] in keys or any(k in norm(i['label']) for k in keys)) and 'Excluded' not in i['flags']]
    has_exc = lambda *keys: [i for i in reqs if (i['key'] in keys or any(k in norm(i['label']) for k in keys)) and 'Excluded' in i['flags']]
    alerts = []

    no_login = has_exc('feat:login', 'login')
    need_acct = has_inc('feat:user profiles', 'user profiles', 'feat:admin panel', 'subscriptions', 'saved favorites', 'save favourite')
    if no_login and need_acct:
        alerts.append({
            'severity': 'high',
            'title': 'Account logic conflict: Login is excluded, but account-based features are included',
            'why': f'“{no_login[0]["label"]}” conflicts with “{need_acct[0]["label"]}”, which normally requires user sign-in or roles.',
            'action': 'Confirm with the client whether admin-only login is allowed or whether accounts are needed.',
            'ids': [no_login[0]['id'], need_acct[0]['id']],
            'engine': 'rules',
        })

    no_pay = has_exc('feat:online payment', 'online payment')
    paid_flow = has_inc('feat:shopping cart', 'shopping cart', 'subscriptions', 'entry fees', 'checkout')
    cod = has_inc('feat:cod', 'cash on delivery', 'feat:phone order')
    if no_pay and paid_flow and not cod:
        alerts.append({
            'severity': 'high',
            'title': 'Payment conflict: Online payments are excluded alongside an online ordering flow',
            'why': f'“{no_pay[0]["label"]}” conflicts with “{paid_flow[0]["label"]}” without an offline payment alternative.',
            'action': 'Ask whether orders will be Cash on Delivery, WhatsApp/invoice, or paid online.',
            'ids': [no_pay[0]['id'], paid_flow[0]['id']],
            'engine': 'rules',
        })

    browse = has_inc('feat:browse only', 'browse only')
    cart = has_inc('feat:shopping cart', 'feat:online payment')
    if browse and cart:
        alerts.append({
            'severity': 'high',
            'title': 'Flow conflict: Browse-only site alongside cart or online payment',
            'why': f'“{browse[0]["label"]}” conflicts with “{cart[0]["label"]}”.',
            'action': 'Confirm whether customers can buy online or only browse.',
            'ids': [browse[0]['id'], cart[0]['id']],
            'engine': 'rules',
        })

    days = _deadline_days(accepted)
    complex_items = [i for i in reqs if 'Excluded' not in i['flags'] and i['slot'] in (4, 9, 10, 11)]
    est_hours = 0
    if isinstance(est, dict) and isinstance(est.get('rows'), list):
        base = sum(max(0, float(r.get('hrs') or 0)) for r in est['rows'] if isinstance(r, dict))
        est_hours = base * (1 + max(0, float(est.get('buffer') or 0)) / 100.0)
    if days is not None and ((days <= 10 and len(complex_items) >= 3) or (est_hours > 0 and est_hours > days * 6)):
        dl_item = next(i for i in reqs if i['slot'] == 14)
        alerts.append({
            'severity': 'high',
            'title': f'Timeline feasibility risk: {days}-day deadline for {len(complex_items)} functional feature(s)',
            'why': f'Delivering this scope within {days} day(s)' + (f' (~{round(est_hours)} estimated hours)' if est_hours else '') + ' leaves little buffer for client review and QA.',
            'action': 'Phase secondary features into v2 or agree a longer launch date before committing.',
            'ids': [dl_item['id']] + [c['id'] for c in complex_items[:3]],
            'engine': 'rules',
        })

    cur, budget = _budget_amount(accepted)
    if budget is not None and isinstance(est, dict) and est.get('rate'):
        est_cost = est_hours * float(est.get('rate') or 0)
        if est.get('currency') == cur and est_cost > budget * 1.4:
            b_item = next(i for i in reqs if i['slot'] == 13)
            alerts.append({
                'severity': 'medium',
                'title': f'Budget mismatch: Estimated cost ({cur}{round(est_cost):,}) exceeds stated budget ({cur}{budget:,})',
                'why': 'Approved scope currently estimates above the client’s target budget.',
                'action': 'Trim optional features or confirm the updated quote before starting.',
                'ids': [b_item['id']],
                'engine': 'rules',
            })
    return alerts

def possible_readings(item):
    """Deterministic fallback Possible Readings for unclear or vague client statements."""
    slot = item.get('slot', 5)
    if slot == 5:
        return [
            {'title': 'Minimal & Clean', 'meaning': 'Fast brochure-style layout with plenty of whitespace, clear typography, and subtle hover states.', 'hours_hint': '8–12 hrs'},
            {'title': 'Bold & Dark-Themed', 'meaning': 'High-contrast modern dark showcase with strong visual sections and custom accents.', 'hours_hint': '14–20 hrs'},
            {'title': 'Corporate & Structured', 'meaning': 'Trust-first layout with structured service grids, testimonials, and clear lead forms.', 'hours_hint': '10–16 hrs'},
        ]
    if slot == 14:
        return [
            {'title': 'MVP Launch in 2 Weeks', 'meaning': 'Core pages and primary user journey live first; secondary features follow in phase 2.', 'hours_hint': '20–30 hrs'},
            {'title': 'Full Build in 4–6 Weeks', 'meaning': 'All requested pages, integrations, testing, and client feedback rounds included.', 'hours_hint': '40–65 hrs'},
            {'title': 'Flexible / Milestone-Based', 'meaning': 'Target launch after final client sign-off and content handoff (no rush fee).', 'hours_hint': 'Standard pace'},
        ]
    if slot == 13:
        return [
            {'title': 'Starter Scope ($400–$800 / ₹30k–₹65k)', 'meaning': 'Static or lightweight site with 3–5 pages, responsive design, and contact form.', 'hours_hint': '15–25 hrs'},
            {'title': 'Growth Web App ($1,000–$2,500 / ₹80k–₹2L)', 'meaning': 'User accounts, database, admin dashboard, and payment/API integration.', 'hours_hint': '35–70 hrs'},
            {'title': 'Custom / Phased Budget', 'meaning': 'Split into MVP phase 1 now and paid phase 2 enhancements later.', 'hours_hint': 'Phased'},
        ]
    return [
        {'title': 'Must-Have Core Scope', 'meaning': f'Include “{item.get("quote", "this item")}” in Phase 1 before launch.', 'hours_hint': '6–12 hrs'},
        {'title': 'Optional / Phase 2 Backlog', 'meaning': 'Defer until after initial launch so timeline and budget stay predictable.', 'hours_hint': '0 hrs now'},
        {'title': 'Out of Scope (Exclude)', 'meaning': 'Do not build this in the current agreement unless requested via Change Request.', 'hours_hint': '0 hrs'},
    ]

def scope_compare(baseline, findings, rate=40):
    """Compare mid-project findings against approved/signed-off baseline items."""
    by_key = {i['key']: i for i in baseline if i['kind'] == 'requirement'}
    in_scope, out_of_scope, conflict_list = [], [], []
    hours_map = {3: 4, 4: 6, 5: 4, 9: 8, 10: 8, 11: 10, 12: 6}
    for f in findings:
        if f['kind'] == 'missing':
            continue
        prev = by_key.get(f['key'])
        if prev:
            if conflicts(f, prev):
                conflict_list.append({
                    'label': f['label'], 'quote': f['quote'], 'against': prev['label'],
                    'reason': 'Changes or reverses an item already in the baseline.',
                })
            else:
                in_scope.append({'label': f['label'], 'quote': f['quote'], 'reason': 'Already covered by agreed scope.'})
        else:
            hrs = hours_map.get(f['slot'], 4)
            out_of_scope.append({
                'label': f['label'], 'quote': f['quote'], 'slot': f['slot'], 'key': f['key'],
                'est_hours': hrs, 'est_cost': round(hrs * rate, 2),
                'reason': 'New scope item not present in the agreed baseline.',
            })
    return {'in_scope': in_scope, 'out_of_scope': out_of_scope, 'conflicts': conflict_list}

def task_pack(name, accepted, disputed_slots):
    """Convert approved items into structured build tasks for GitHub/Linear/Notion export."""
    reqs = [i for i in accepted if i['kind'] == 'requirement']
    tasks = []
    for i in reqs:
        excluded = 'Excluded' in i['flags']
        val = re.sub(r'^[^:]{1,40}: ', '', i['label'])
        prefix = 'Verify exclusion: ' if excluded else 'Implement: ' if i['slot'] in (4, 9, 10, 11) else 'Build page: ' if i['slot'] == 3 else 'Apply: '
        tasks.append({
            'id': f'R{i["id"]}',
            'title': prefix + val,
            'category': SLOT_NAMES[i['slot']],
            'acceptance': (f'{val} must NOT be included.' if excluded else f'{val} matches approved requirement (quote: “{i["quote"]}”).'),
            'status': 'disputed' if i['slot'] in disputed_slots else 'ready',
        })
    return tasks

WHY_IMPORTANT = {
    0: 'Defines what you are building so screens and architecture fit the right format.',
    1: 'Clarifies the main purpose of the project so design and features focus on real goals.',
    2: 'Helps shape the layout, tone, and usability for the people who will actually use it.',
    3: 'Lists the exact pages and screens needed so nothing important is missed.',
    4: 'Identifies interactive tools like forms, search, or booking, which drive most build time.',
    5: 'Locks in visual style and colours early so design matches expectations without rework.',
    6: 'Clarifies logo and brand assets so the finished build stays visually consistent.',
    7: 'Sets who writes the text and copy so launch is not delayed waiting for content.',
    8: 'Clarifies who supplies photos, videos, and graphics so media is ready on time.',
    9: 'Defines what guests, users, or admins can see and do inside the system.',
    10: 'Sign-in and account security add significant build effort and affect private features.',
    11: 'Identifies third-party tools like payments or maps that need API setup or accounts.',
    12: 'Captures hosting, device, or tech rules before development choices are locked in.',
    13: 'Helps match scope and engineering choices to a realistic budget.',
    14: 'Confirms an exact calendar target date instead of vague timing so milestones stay realistic.',
    15: 'Makes clear who handles testing, domain setup, hosting, and final approvals.',
}

PRIORITY_SLOTS = {
    0: 'P1', 1: 'P1', 3: 'P1', 4: 'P1', 13: 'P1', 14: 'P1',
    5: 'P2', 7: 'P2', 8: 'P2', 9: 'P2', 10: 'P2', 11: 'P2', 15: 'P2',
    2: 'P3', 6: 'P3', 12: 'P3',
}

RULE_QUESTIONS = {
    0: 'What type of product do you want to build (website, web app, mobile app, or landing page)?',
    1: 'What is the main objective of this project, and what should visitors do after viewing it?',
    2: 'Who is the target audience or main group of users for this project?',
    3: 'Which specific pages or sections must be included?',
    4: 'Which core features do you need in the first version?',
    5: 'Do you have a design style, colour scheme, or example sites you like?',
    6: 'Do you already have a logo or brand guidelines to follow?',
    7: 'Who will provide the written text and page copy?',
    8: 'Who will supply the photos, images, and project media?',
    9: 'Who will log in or manage content (guests, members, or admins)?',
    10: 'Does this project need user accounts or login, or should it stay public with no login?',
    11: 'Does this project need external integrations like payments, maps, or email tools?',
    12: 'Are there any hosting, browser, or technology requirements?',
    13: 'What is your budget range for this project?',
    14: 'What is the exact target launch date (YYYY-MM-DD)?',
    15: 'Who is responsible for domain, hosting, and final content approvals?',
}

RULE_SUGGESTIONS = {
    0: ['Business / Brochure Website', 'Web Application / Dashboard', 'E-commerce Store', 'Mobile App'],
    1: ['Generate leads and enquiries', 'Showcase work / information', 'Sell products or take bookings', 'Manage internal users & data'],
    2: ['Local retail customers', 'Business / B2B clients', 'Students / learners', 'General public visitors'],
    3: ['Home, About, Contact', 'Home, About, Services, Contact', 'Home, Catalog, Detail, Contact', 'Home, Dashboard, Profile, Settings'],
    4: ['Contact form & enquiry alerts', 'Online ordering & checkout', 'Booking / appointment calendar', 'Search, filters & admin panel'],
    5: ['Clean minimal light theme', 'Modern dark sleek style', 'Bold & colourful showcase', 'Classic corporate layout'],
    6: ['Client will supply logo & brand colours', 'Minimal logo & palette needed', 'Match existing social pages'],
    7: ['Client will provide all text', 'Developer drafts copy, client reviews', 'Reuse content from old site'],
    8: ['Client will provide photos/videos', 'Use clean stock photos temporarily', 'Developer handles graphics & icons'],
    9: ['Public visitors + single admin', 'Customers + staff roles', 'Guests only (no user accounts)'],
    10: ['No login needed (public site)', 'Email & password sign-in', 'Admin-only login'],
    11: ['None needed in v1', 'Email notifications only', 'Payment gateway + maps'],
    12: ['No preference (developer recommends)', 'Python / Flask + SQLite', 'Static HTML/CSS/JS'],
    13: ['Under ₹25,000', '₹25,000 – ₹75,000', '₹75,000 – ₹2,00,000', 'Flexible based on scope'],
    14: ['Within 2 weeks', 'Within 1 month', 'Specific calendar date (YYYY-MM-DD)'],
    15: ['Client provides domain & approvals', 'Developer deploys, client tests', 'Shared ownership'],
}

def same_requirement(a, b):
    """True when two non-conflicting findings represent the same unique requirement."""
    if a.get('kind') != b.get('kind'):
        return False
    if ('Excluded' in a.get('flags', [])) != ('Excluded' in b.get('flags', [])):
        return False
    if conflicts(a, b):
        return False
    na, nb = norm(a.get('label', '')), norm(b.get('label', ''))
    if na and na == nb and a.get('slot') == b.get('slot'):
        return True
    va, vb = value_of(a.get('label', '')), value_of(b.get('label', ''))
    if a.get('key') and a.get('key') == b.get('key') and a.get('slot') == b.get('slot'):
        if va and va == vb:
            return True
        if b.get('engine') != 'client' and va and vb and (va in vb or vb in va):
            return True
    return False

_RELATIVE_TIME_RE = re.compile(
    r'\b(next week|this week|next month|this month|tomorrow|tonight|end of (?:the )?(?:week|month)|'
    r'soon|asap|quickly|fast|urgently|urgent|in a week|in \d+(?:-\d+)? (?:days?|weeks?|months?)|'
    r'within \d+(?:-\d+)? (?:days?|weeks?|months?)|(?:a )?few (?:days?|weeks?|months?))\b', re.I
)
_EXACT_DATE_RE = re.compile(
    r'(\b\d{4}-\d{1,2}-\d{1,2}\b|\b\d{1,2}-\d{1,2}-\d{2,4}\b|\b\d{1,2}/\d{1,2}(?:/\d{2,4})?\b|'
    r'\b(?:jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)[a-z]*\s+\d{1,2}(?:st|nd|rd|th)?(?:,?\s+\d{4})?\b|'
    r'\b\d{1,2}(?:st|nd|rd|th)?\s+(?:of\s+)?(?:jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)[a-z]*(?:,?\s+\d{4})?\b)',
    re.I
)

def is_relative_timeline(text):
    """True when a timeline expresses relative urgency/duration without an exact calendar date."""
    s = clean(text, 400)
    return bool(s) and bool(_RELATIVE_TIME_RE.search(s)) and not bool(_EXACT_DATE_RE.search(s))

_SPECIFIC_ASSUMPTIONS = [
    'ecommerce', 'e-commerce', 'shopify', 'woocommerce', 'wordpress', 'stripe', 'paypal', 'razorpay',
    'checkout', 'shopping cart', 'payment gateway', 'payments', 'blog', 'newsletter', 'google maps',
    'mobile app', 'ios', 'android', 'oauth', 'google login', 'discord login', 'crm', 'cms',
    'multilingual', 'seo audit', 'analytics dashboard', 'inventory', 'booking calendar',
]

def _assumes_unconfirmed(question_text, allowed_context):
    q_low = norm(question_text)
    ctx_low = norm(allowed_context)
    # Reject specific unconfirmed tools/features not present in client context
    for term in _SPECIFIC_ASSUMPTIONS:
        if re.search(r'(?<!\w)' + re.escape(term) + r'(?!\w)', q_low) and term not in ctx_low:
            return True
    # Reject currency numbers invented by AI when not present in client context
    for amt in re.findall(r'[$₹€£]\s*\d+', question_text):
        digits = re.sub(r'\D', '', amt)
        if digits and digits not in ctx_low:
            return True
    return False

def _tokens(text):
    stop = {'what', 'which', 'would', 'could', 'should', 'your', 'this', 'that', 'with', 'have', 'will',
            'from', 'they', 'there', 'project', 'like', 'want', 'need', 'does', 'into', 'for', 'the', 'and'}
    return {w for w in re.findall(r'[a-z0-9]+', norm(text)) if len(w) > 2 and w not in stop}

def filter_questions(raw_qs, message, items, already_answered=(), gemini_ok=True, max_q=8, not_needed=(), priority_overrides=None):
    """Enforce question rules: full context, missing-only, dedupe, no assumptions, P1-P3, suggestions, rule fallback."""
    accepted = [i for i in items if i.get('status') == 'accepted']
    rel_deadline = any(
        i.get('slot') == 14 and i.get('kind') == 'requirement' and is_relative_timeline(i.get('label', '') + ' ' + i.get('quote', ''))
        for i in accepted
    )
    unclear_slots = {i['slot'] for i in items if i.get('kind') in ('unclear', 'contradiction')}
    not_needed_set = {int(s) for s in (not_needed or []) if isinstance(s, int) or str(s).isdigit()}
    settled_slots = {
        i['slot'] for i in accepted
        if i.get('kind') == 'requirement' and not (i['slot'] == 14 and rel_deadline) and i['slot'] not in unclear_slots
    }
    skip_slots = settled_slots | not_needed_set
    allowed_context = ' '.join(
        [message or ''] + [f"{i.get('label', '')} {i.get('quote', '')}" for i in items]
    )
    answered_tokens = [_tokens(a) for a in already_answered if a]

    def already_done(q_text, slot):
        qt = _tokens(q_text)
        if not qt:
            return True
        for at in answered_tokens:
            if len(qt & at) >= max(2, min(len(qt), len(at)) * 0.6):
                return True
        return False

    out = []
    seen_slots = set()
    seen_tokens = []

    overrides = priority_overrides if isinstance(priority_overrides, dict) else {}

    def add_q(q_text, slot, why, mode_label, suggestions=None):
        q_clean = clean(q_text, 280)
        if not q_clean or not (0 <= slot <= 15):
            return False
        if slot in skip_slots:
            return False
        if slot in seen_slots:
            return False
        qt = _tokens(q_clean)
        if any(len(qt & st) >= max(2, int(len(qt) * 0.6)) for st in seen_tokens):
            return False
        if already_done(q_clean, slot):
            return False
        ov = overrides.get(str(slot))
        prio = ov if ov in ('P1', 'P2', 'P3') else PRIORITY_SLOTS.get(slot, 'P3')
        if slot == 14 and rel_deadline and ov not in ('P1', 'P2', 'P3'):
            prio = 'P1'
        sugs = [clean(s, 100) for s in (suggestions or [])[:4] if isinstance(s, str) and clean(s, 100)]
        if not sugs:
            sugs = RULE_SUGGESTIONS.get(slot, [])[:4]
        out.append({
            'question': q_clean,
            'slot': slot,
            'category': SLOT_NAMES[slot],
            'priority': prio,
            'why': clean(why, 240) or WHY_IMPORTANT.get(slot, ''),
            'suggestions': sugs,
            'source_mode': mode_label,
        })
        seen_slots.add(slot)
        seen_tokens.append(qt)
        return True

    if gemini_ok and isinstance(raw_qs, list):
        for rq in raw_qs[:12]:
            if not isinstance(rq, dict):
                continue
            cat = rq.get('category')
            slot = rq.get('slot') if type(rq.get('slot')) is int else (CATEGORIES.index(cat) if cat in CATEGORIES else -1)
            q_txt = rq.get('question', '')
            if not (0 <= slot <= 15) or _assumes_unconfirmed(q_txt, allowed_context):
                continue
            add_q(q_txt, slot, rq.get('why', ''), 'Gemini AI', rq.get('suggestions'))

    # Basic / Rule Mode fallback: always consider Goal(1), Pages(3), Features(4), Budget(13), Deadline(14) + other open slots
    ordered_slots = [1, 3, 4, 13, 14, 0, 5, 7, 8, 9, 10, 11, 15, 2, 6, 12]
    for slot in ordered_slots:
        if len(out) >= max_q:
            break
        if slot in skip_slots or slot in seen_slots:
            continue
        q_txt = RULE_QUESTIONS[slot]
        if slot == 14 and rel_deadline:
            rel_item = next((i for i in accepted if i.get('slot') == 14 and is_relative_timeline(i.get('label', ''))), None)
            quoted = rel_item.get('quote') or rel_item.get('label', '') if rel_item else 'relative timing'
            q_txt = f'What is the exact target launch date (YYYY-MM-DD) instead of “{clean(quoted, 50)}”?'
        add_q(q_txt, slot, WHY_IMPORTANT.get(slot, ''), 'Rule Mode', RULE_SUGGESTIONS.get(slot, []))

    prio_rank = {'P1': 0, 'P2': 1, 'P3': 2}
    out.sort(key=lambda x: (prio_rank.get(x['priority'], 2), x['slot']))
    has_gemini = any(x['source_mode'] == 'Gemini AI' for x in out)
    has_rules = any(x['source_mode'] == 'Rule Mode' for x in out)
    engine = 'hybrid' if (has_gemini and has_rules) else ('gemini' if has_gemini else 'rules')
    return {'questions': out[:max_q], 'mode': engine}
