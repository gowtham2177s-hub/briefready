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
                   r'all (?:the )?(?:necessary )?features)\b', re.I)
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
    return {'kind': kind, 'slot': slot, 'key': key, 'label': label, 'quote': quote,
            'flags': list(flags), 'question': question}

def from_gemini(data, source_text):
    """Validate Gemini's JSON. Returns (findings, number dropped for failing a check)."""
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
        slot = 14 if word in ('quickly', 'asap', 'soon', 'fast', 'urgently', 'urgent', 'as soon as possible') else \
            13 if word in ('affordable', 'cheap', 'low-cost', 'low cost', 'reasonable') else \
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

def build_prompt(name, accepted, disputed_slots):
    """Build prompt from approved items only. `accepted` must already be filtered."""
    req = [i for i in accepted if i['kind'] == 'requirement']
    val = lambda i: re.sub(r'^[^:]{1,40}: ', '', i['label']) + (' (only if the stated condition is met)' if 'Conditional' in i['flags'] else '')
    def pick(slots, excluded=False):
        return [val(i) for i in req if i['slot'] in slots and ('Excluded' in i['flags']) == excluded]
    goal = pick([0, 1, 2])
    pages, features, design = pick([3]), pick([4, 9, 10, 11]), pick([5, 6])
    constraints = pick([7, 8, 12, 13, 14, 15]) + ['Do NOT include: ' + v for v in pick(range(16), True)]
    checks = [f'The {v} page exists and is reachable' for v in pages] + [f'{v} works as described' for v in features] + \
             [f'{v} is not present' for v in pick(range(16), True)]
    guess = [val(i) + (f' (ask: {i["question"]})' if i['question'] else '') for i in accepted if i['kind'] != 'requirement']
    covered = {i['slot'] for i in req}
    guess += [f'{SLOT_NAMES[s]}: not specified' for s in (1, 2, 3, 4, 5, 7, 12, 13, 14) if s not in covered]
    guess += [f'{SLOT_NAMES[s]}: the client gave conflicting information, confirm before building' for s in sorted(disputed_slots)]
    def block(title, lines):
        return f'## {title}\n' + ('\n'.join('- ' + l for l in lines) if lines else '- No approved items')
    return '\n\n'.join([f'# Build prompt: {name}',
        'Build only what is listed below. Treat everything under DO NOT GUESS as an open question: ask, do not invent.',
        block('Goal', goal), block('Pages', pages), block('Features', features), block('Design', design),
        block('Constraints', constraints), block('Acceptance checks', checks), block('DO NOT GUESS', guess)])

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
    titles = {'goal': 'Goal', 'pages': 'Pages', 'features': 'Features', 'design': 'Design',
              'constraints': 'Constraints', 'acceptance_checks': 'Acceptance checks'}
    blocks = prompt.split('\n\n')
    for key, title in titles.items():
        if not wording.get(key):
            continue
        for n, b in enumerate(blocks):
            if b.startswith(f'## {title}\n'):
                keep = [l for l in b.split('\n')[1:] if l.startswith('- Do NOT include') or l.endswith(' is not present')]
                blocks[n] = '\n'.join([f'## {title}'] + ['- ' + t for t in wording[key]] + keep)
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
