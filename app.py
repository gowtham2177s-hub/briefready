import datetime, hashlib, hmac, json, os, re, secrets, time
from datetime import timedelta
from functools import wraps
from pathlib import Path
from flask import Flask, abort, g, jsonify, request, session
from werkzeug.exceptions import HTTPException
from werkzeug.middleware.proxy_fix import ProxyFix
from werkzeug.security import check_password_hash, generate_password_hash

ROOT = Path(__file__).parent
if (ROOT / '.env').exists():
    for line in (ROOT / '.env').read_text(encoding='utf-8-sig').splitlines():
        if '=' in line and not line.lstrip().startswith('#'):
            k, v = line.split('=', 1)
            os.environ.setdefault(k.strip(), v.strip())

# Ensure demo account works out of the box after git pull without overwriting explicit DEMO_PASSWORD='' in tests.
if 'DEMO_PASSWORD' not in os.environ:
    os.environ['DEMO_PASSWORD'] = 'demo1234'

import ai, checks
from store import Store

MAX_TEXT = 5000
SOURCES = {'message': 'Client Message', 'reply': 'Reply Merge', 'interview': 'Interview Answer', 'link': 'Client Link Answer', 'change': 'Change Request'}
DEMO = 'demo'
SAMPLE = ('Build a modern website for our bakery and complete it quickly. We need Home, Menu and Contact pages with a contact form. '
          'Use a brown and white colour scheme. Do not add login. We would like it within 2-4 weeks.')

def default_db():
    if os.getenv('DB_PATH'):
        return os.environ['DB_PATH']
    return Path(os.getenv('RAILWAY_VOLUME_MOUNT_PATH') or ROOT) / 'briefready.db'

def secret_key(db):
    if os.getenv('SECRET_KEY'):
        return os.environ['SECRET_KEY']
    path = Path(db).parent / '.secret_key'
    if not path.exists():
        path.write_text(secrets.token_hex(32))
    return path.read_text().strip()

def ist(t):
    return time.strftime('%d %b %Y, %I:%M %p IST', time.gmtime(t + 19800))


def create_app(db=None):
    db = db or default_db()
    store = Store(db)
    ai.reset_runtime()
    app = Flask(__name__, static_folder='static')
    hosted = bool(os.getenv('RAILWAY_ENVIRONMENT_ID') or os.getenv('RAILWAY_ENVIRONMENT_NAME'))
    app.config.update(SECRET_KEY=secret_key(db), SESSION_COOKIE_HTTPONLY=True, SESSION_COOKIE_SAMESITE='Lax',
                      SESSION_COOKIE_SECURE=hosted or os.getenv('COOKIE_SECURE') == '1',
                      PERMANENT_SESSION_LIFETIME=timedelta(days=7), MAX_CONTENT_LENGTH=4 * 1024 * 1024)
    if hosted:
        app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1)
    hits = {}

    def limit(key, count, seconds):
        now = time.time()
        recent = [t for t in hits.get(key, []) if now - t < seconds]
        if len(recent) >= count:
            abort(429, 'Too many requests. Wait a little and try again.')
        hits[key] = recent + [now]
        if len(hits) > 5000:
            hits.clear()

    def body():
        d = request.get_json(silent=True)
        return d if isinstance(d, dict) else {}

    def text_of(d, name='text'):
        t = d.get(name)
        if not isinstance(t, str) or not t.strip():
            abort(400, 'Please enter some text first.')
        if len(t) > MAX_TEXT:
            abort(400, f'Text is too long. The limit is {MAX_TEXT} characters.')
        return checks.clean(t, MAX_TEXT)

    @app.before_request
    def csrf():
        if request.path != '/api/extract-file' and (request.content_length or 0) > 256 * 1024:
            abort(413, 'Request is too large.')
        # Client-link endpoints are authorised by the secret token in the URL and use no cookie.
        if request.method in ('POST', 'PUT', 'PATCH', 'DELETE') and not request.path.startswith('/api/c/'):
            sent, real = request.headers.get('X-CSRF-Token', ''), session.get('csrf', '')
            if not real or not hmac.compare_digest(sent.encode(), real.encode()):
                abort(403, 'Your session expired. Reload the page.')

    @app.after_request
    def headers(r):
        r.headers['X-Content-Type-Options'] = 'nosniff'
        r.headers['X-Frame-Options'] = 'DENY'
        r.headers['Referrer-Policy'] = 'no-referrer'
        r.headers['Content-Security-Policy'] = "default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; frame-ancestors 'none'"
        if request.path.startswith('/api/'):
            r.headers['Cache-Control'] = 'no-store'
        return r

    @app.errorhandler(HTTPException)
    def http_error(e):
        return jsonify(error=e.description), e.code

    def signed_in(f):
        @wraps(f)
        def wrapper(*args, **kw):
            user = store.one('SELECT * FROM users WHERE id=?', session.get('uid'))
            if not user:
                abort(401, 'Please sign in.')
            g.user = user
            return f(*args, **kw)
        return wrapper

    def owned(f):
        """Ownership is checked on every project request. Others get 404, not a hint that it exists."""
        @wraps(f)
        @signed_in
        def wrapper(pid, *args, **kw):
            p = store.one('SELECT * FROM projects WHERE id=? AND owner_id=?', pid, g.user['id'])
            if not p:
                abort(404, 'Project not found.')
            return f(p, *args, **kw)
        return wrapper

    def new_project(uid, name):
        return store.insert('projects', owner_id=uid, name=name, version=1, state='{}', updated=stamp())

    def stamp():
        return time.strftime('%Y-%m-%d %H:%M:%S', time.gmtime())

    def message_of(pid):
        row = store.one("SELECT text FROM answers WHERE project_id=? AND kind='message' ORDER BY id DESC LIMIT 1", pid)
        return row['text'] if row else ''

    def add_findings(pid, answer_id, kind, engine, findings, origin_type=None, contributor=None):
        """Everything enters the queue as pending. Non-conflicting duplicates link onto one unique requirement."""
        existing = store.items(pid, 'pending', 'accepted')
        rejected_sigs = {(i['kind'], i['key'], checks.norm(i['label']), 'Excluded' in i['flags'])
                         for i in store.items(pid, 'rejected')}
        otype = origin_type or ('client_message' if kind == 'message' else 'developer_entry' if kind == 'interview' else 'client_answer')
        contrib = checks.clean(contributor, 120) or ''
        added = 0
        now_t = time.time()
        for f in findings:
            sig = (f['kind'], f['key'], checks.norm(f['label']), 'Excluded' in f['flags'])
            if sig in rejected_sigs:
                continue
            match = next((e for e in existing if checks.same_requirement(f, e)), None)
            if match:
                links_list = list(match.get('linked_sources') or [])
                if match['answer_id'] != answer_id and not any(
                        ls.get('answer_id') == answer_id and checks.norm(ls.get('quote', '')) == checks.norm(f.get('quote', ''))
                        for ls in links_list):
                    links_list.append({
                        'answer_id': answer_id, 'source': SOURCES[kind], 'origin_type': otype,
                        'contributor': contrib, 'quote': f['quote'], 'created': utc(now_t),
                    })
                    match['linked_sources'] = links_list
                    store.run('UPDATE queue_items SET linked_sources=? WHERE id=?', json.dumps(links_list), match['id'])
                    store.log(pid, 'Source linked to existing requirement', match['source'], SOURCES[kind], f'R{match["id"]}', SOURCES[kind], 'Deduplicated')
                continue
            added += 1
            nid = store.insert('queue_items', project_id=pid, answer_id=answer_id, kind=f['kind'], slot=f['slot'], key=f['key'],
                               label=f['label'], original=None, quote=f['quote'], flags=json.dumps(f['flags']), question=f['question'],
                               source=SOURCES[kind], engine=engine, status='pending', created=now_t,
                               origin_type=otype, contributor=contrib, linked_sources='[]', revision=1)
            existing.append({**f, 'id': nid, 'answer_id': answer_id, 'source': SOURCES[kind], 'linked_sources': [], 'origin_type': otype, 'status': 'pending'})
        return added

    def ai_limit():
        limit(f'ai-min:{g.user["id"]}', 8, 60)
        limit(f'ai-day:{g.user["id"]}', 100, 86400)

    def analyse(project, text):
        """Gemini findings for unchanged text come from the cache."""
        if not ai.configured():
            raise ai.Unavailable('not configured')
        digest = hashlib.sha256((os.getenv('GEMINI_MODEL', '') + '\0' + text).encode()).hexdigest()
        cache = json.loads(project['ai_cache'] or '{}')
        if digest in cache:
            return cache[digest], True
        ai_limit()
        found = ai.extract(text)
        cache = dict(list(cache.items())[-9:])
        cache[digest] = found
        store.run('UPDATE projects SET ai_cache=? WHERE id=?', json.dumps(cache), project['id'])
        return found, False

    for col in ('submitted REAL', 'reply TEXT'):
        try:
            store.run('ALTER TABLE client_links ADD COLUMN ' + col)
        except Exception:
            pass  # already added

    def view(pid):
        p = store.one('SELECT * FROM projects WHERE id=?', pid)
        sources = {a['id']: a for a in store.all('SELECT * FROM answers WHERE project_id=? ORDER BY id', pid)}
        all_rows = store.items(pid, 'accepted', 'pending', 'superseded')
        by_id = {r['id']: r for r in all_rows}
        items = [r for r in all_rows if r['status'] in ('accepted', 'pending')]
        accepted = [i for i in items if i['status'] == 'accepted']
        hist = [{'id': f'E{n}', 'type': h['type'], 'prev': h['prev'], 'next': h['next'], 'rid': h['rid'], 'src': h['src'],
                 'status': h['status'], 't': ist(h['created'])}
                for n, h in enumerate(store.all('SELECT * FROM history WHERE project_id=? ORDER BY id', pid), 1)]
        signoff_rows = store.all('SELECT * FROM signoffs WHERE project_id=? ORDER BY id DESC', pid)
        last_signed = max((s for s in signoff_rows if s['signed']), key=lambda s: s['signed'], default=None)
        agreed_at_signoff = {}
        last_signed_ts = 0
        if last_signed:
            last_signed_ts = last_signed['signed'] or 0
            agreed_at_signoff = {l['id']: l['text'] for l in json.loads(last_signed['record']).get('lines', []) if l.get('id')}
        st_obj = json.loads(p['state'] or '{}')
        slot_priorities = st_obj.get('slot_priorities') if isinstance(st_obj.get('slot_priorities'), dict) else {}
        def shape(i):
            a = sources.get(i['answer_id'], {})
            rid = f'R{i["id"]}'
            if i['kind'] == 'contradiction':
                clash = []
            else:
                clash = [o for o in accepted if o['id'] != i['id'] and checks.conflicts(i, o)]
                if i['status'] == 'pending' and not clash:
                    clash = [o for o in items if o['id'] != i['id'] and o['status'] == 'pending' and checks.conflicts(i, o)]
            needs_exact_date = (i['slot'] == 14 and i['kind'] == 'requirement'
                                and checks.is_relative_timeline((i['label'] or '') + ' ' + (i['quote'] or '')))
            item_hist = [h for h in hist if h['rid'] == rid]
            otype = i.get('origin_type') or ('client_message' if i['source'] == 'Client Message' else 'developer_entry' if i['source'] == 'Interview Answer' else 'client_answer')
            if i['status'] == 'pending':
                status_color = 'orange'
            elif i['kind'] != 'requirement' or clash:
                status_color = 'red'
            elif otype == 'developer_entry':
                status_color = 'purple'
            elif otype == 'client_answer':
                status_color = 'blue'
            else:
                status_color = 'green'
            revs = []
            cur_sup = i.get('supersedes_id')
            seen_sup = set()
            while cur_sup and cur_sup in by_id and cur_sup not in seen_sup:
                seen_sup.add(cur_sup)
                prev_r = by_id[cur_sup]
                revs.append({
                    'id': prev_r['id'], 'rid': f'R{prev_r["id"]}', 'revision': prev_r.get('revision') or 1,
                    'label': prev_r['label'], 'quote': prev_r['quote'], 'source': prev_r['source'],
                    'approver': prev_r.get('decided_by') or '', 'decided_at': utc(prev_r.get('decided')) if prev_r.get('decided') else '',
                })
                cur_sup = prev_r.get('supersedes_id')
            reapproval_pending = any(p_it.get('supersedes_id') == i['id'] for p_it in items if p_it['status'] == 'pending')
            clean_lbl = checks.clean_repeated(i['label'])
            val_disp = re.sub(r'^[^:]{1,40}:\s*', '', clean_lbl) or '—'
            if 'Excluded' in i['flags'] and not val_disp.lower().startswith('excluded'):
                val_disp = 'Excluded: ' + val_disp
            changed_after_signoff = False
            if last_signed:
                if i['status'] == 'accepted' and i['kind'] == 'requirement':
                    changed_after_signoff = agreed_at_signoff.get(i['id']) != checks.line_text(i)
                elif i['status'] == 'pending' and (i.get('created') or 0) > last_signed_ts:
                    changed_after_signoff = True
            item_prio = i.get('priority')
            if item_prio not in ('P1', 'P2', 'P3'):
                sp = slot_priorities.get(str(i['slot']))
                item_prio = sp if sp in ('P1', 'P2', 'P3') else checks.PRIORITY_SLOTS.get(i['slot'], 'P3')
            return {'id': i['id'], 'rid': rid, 'kind': i['kind'], 'key': i['key'], 'slot': i['slot'],
                    'label': clean_lbl, 'value_display': val_disp, 'changed_after_signoff': changed_after_signoff,
                    'priority': item_prio,
                    'question_label': i.get('question') or a.get('question') or checks.RULE_QUESTIONS.get(i['slot'], ''),
                    'original': i['original'], 'quote': i['quote'], 'flags': i['flags'], 'question': i['question'],
                    'src': i['source'], 'origin_type': otype, 'status': i['status'], 'status_color': status_color,
                    'contributor': i.get('contributor') or a.get('contributor') or ('Developer' if otype == 'developer_entry' else 'Client'),
                    'approver': i.get('decided_by') or '', 'created_at': utc(i.get('created')),
                    'decided_at': utc(i['decided']) if i.get('decided') else '',
                    'revision': i.get('revision') or 1, 'supersedes_id': i.get('supersedes_id'),
                    'reapproval_pending': reapproval_pending, 'revisions': revs,
                    'linked_sources': i.get('linked_sources') or [],
                    'engine': i['engine'], 'st': a.get('text', ''), 'asked': a.get('question') or '',
                    'cls': 'C' if i['kind'] == 'requirement' else 'U',
                    'note': i['note'], 'needs_exact_date': needs_exact_date,
                    'why': checks.WHY_IMPORTANT.get(i['slot'], ''), 'history': item_hist,
                    'clash': [{'id': o['id'], 'label': o['label'], 'status': o['status']} for o in clash]}
        messages = [{'label': SOURCES[a['kind']] + (': ' + a['question'] if a['question'] else ''), 'text': a['text'],
                     'kind': a['kind'], 'entry_role': a.get('entry_role') or ('client_message' if a['kind'] == 'message' else 'developer_entry' if a['kind'] == 'interview' else 'client_answer'),
                     'contributor': a.get('contributor') or ('Developer' if a.get('entry_role') == 'developer_entry' or a['kind'] == 'interview' else 'Client'),
                     'question': a.get('question') or '',
                     't': ist(a['created'])}
                    for a in sources.values() if a['kind'] != 'message']
        links = [{'submitted': l['submitted'] and ist(l['submitted']), 'reply': json.loads(l['reply'] or '[]'), 'id': l['id'], 'expires': l['expires'], 'revoked': bool(l['revoked']), 'expired': l['expires'] < time.time(),
                  'count': len(json.loads(l['questions']))}
                 for l in store.all('SELECT * FROM client_links WHERE project_id=? ORDER BY id DESC', pid)]
        alerts = checks.feasibility(accepted, st_obj.get('est'))
        crs = [{'id': c['id'], 'title': c['title'], 'message': c['message'], 'items': json.loads(c['items_json']),
                'delta_hours': c['delta_hours'], 'delta_cost': c['delta_cost'], 'currency': c['currency'],
                'revoked': bool(c['revoked']), 'expired': c['expires'] < time.time(),
                'decided': c['decided'] and utc(c['decided']), 'decision': c['decision'],
                'signer_name': c['signer_name'], 'comment': c['comment']}
               for c in store.all('SELECT * FROM change_requests WHERE project_id=? ORDER BY id DESC', pid)]
        return {'id': pid, 'name': p['name'], 'version': p['version'], 'state': st_obj,
                'text': message_of(pid), 'accepted': [shape(i) for i in accepted],
                'pending': [shape(i) for i in items if i['status'] == 'pending'],
                'not_needed': json.loads(p.get('not_needed_slots') or '[]'),
                'messages': messages, 'history': hist, 'links': links, 'alerts': alerts, 'change_requests': crs,
                **signoff_view(pid, items)}

    # ---------- pages and session ----------
    @app.get('/')
    def home():
        return app.send_static_file('index.html')

    @app.get('/api/health')
    def health():
        return jsonify(ok=True, gemini=ai.configured(), gemini_status=ai.status())

    @app.get('/api/me')
    def me():
        session.setdefault('csrf', secrets.token_urlsafe(32))
        user = store.one('SELECT username, first_name, last_name, age, dob, address, email FROM users WHERE id=?', session.get('uid'))
        demo = os.getenv('DEMO_PASSWORD')
        profile = {k: user[k] for k in ('username', 'first_name', 'last_name', 'age', 'dob', 'address', 'email')} if user else None
        return jsonify(user=user and user['username'], profile=profile, csrf=session['csrf'], gemini=ai.configured(),
                       gemini_status=ai.status(), demo={'username': DEMO, 'password': demo} if demo else None)

    def ai_err_info(e):
        if isinstance(e, ai.Unavailable):
            return {'code': e.code, 'message': e.message, 'retryable': e.retryable}
        if isinstance(e, HTTPException):
            return {'code': 'quota_exceeded' if e.code == 429 else 'server_error',
                    'message': e.description or 'Gemini temporarily unavailable.', 'retryable': e.code in (429, 500, 502, 503, 504)}
        return {'code': 'server_error', 'message': 'Gemini unavailable right now. Using Basic Mode.', 'retryable': True}

    @app.get('/api/gemini/status')
    def gemini_status_route():
        return jsonify(status=ai.status())

    @app.post('/api/gemini/test')
    @signed_in
    def gemini_test_route():
        ai_limit()
        res = ai.test_connection()
        return jsonify(res)

    def start_session(uid):
        session.clear()
        session.permanent = True
        session['uid'], session['csrf'] = uid, secrets.token_urlsafe(32)
        return jsonify(ok=True, csrf=session['csrf'])

    @app.post('/api/register')
    def register():
        ip = request.remote_addr
        limit(f'reg-try:{ip}', 30, 3600)
        if len([t for t in hits.get(f'reg:{ip}', []) if time.time() - t < 3600]) >= 5:
            abort(429, 'Too many new accounts from this network. Try again in an hour.')
        d = body()
        name, pw = str(d.get('username', '')).strip().lower(), d.get('password')
        if not re.fullmatch(r'[a-z0-9_.@+-]{3,64}', name) or name == DEMO:
            abort(400, 'Username: 3-64 characters, no spaces. Letters, numbers and . _ - @ + are allowed.')
        if not isinstance(pw, str) or not 8 <= len(pw) <= 128:
            abort(400, 'Password must be 8 to 128 characters.')
        first_name = checks.clean(d.get('first_name'), 80)
        last_name = checks.clean(d.get('last_name'), 80)
        address = checks.clean(d.get('address'), 300)
        email = str(d.get('email', '')).strip().lower()[:120]
        dob = str(d.get('dob', '')).strip()[:20]
        raw_age = d.get('age')
        age = None
        if raw_age not in (None, ''):
            try:
                age = int(raw_age)
            except (TypeError, ValueError):
                abort(400, 'Age must be a valid number.')
        if d.get('require_profile') is True:
            if not first_name or not last_name:
                abort(400, 'First name and last name are required.')
            if not re.fullmatch(r'[^@\s]+@[^@\s]+\.[^@\s]+', email):
                abort(400, 'Please enter a valid email address.')
            try:
                born = datetime.date.fromisoformat(dob)
            except ValueError:
                abort(400, 'Please enter a valid date of birth (YYYY-MM-DD).')
            today = datetime.date.today()
            if born > today or born.year < 1900:
                abort(400, 'Please enter a valid date of birth.')
            if age is None:
                age = today.year - born.year - ((today.month, today.day) < (born.month, born.day))
            if not 1 <= age <= 120:
                abort(400, 'Please enter a valid age between 1 and 120.')
            if not address:
                abort(400, 'Address is required.')
        elif email and not re.fullmatch(r'[^@\s]+@[^@\s]+\.[^@\s]+', email):
            abort(400, 'Please enter a valid email address.')
        if store.one('SELECT 1 FROM users WHERE username=?', name):
            abort(409, 'That username is taken.')
        if email and store.one('SELECT 1 FROM users WHERE LOWER(email)=? OR username=?', email, email):
            abort(409, 'That email is already registered.')
        uid = store.insert('users', username=name, password=generate_password_hash(pw), created=time.time(),
                           first_name=first_name or None, last_name=last_name or None,
                           age=age, dob=dob or None, address=address or None, email=email or None)
        limit(f'reg:{ip}', 5, 3600)
        return start_session(uid)

    @app.post('/api/login')
    def login():
        d = body()
        name, pw = str(d.get('username', '')).strip().lower()[:64], str(d.get('password', ''))[:128]
        # Many judges may share the demo account, so its limit is looser.
        limit(f'login:{request.remote_addr}:{name}', 30 if name == DEMO else 5, 300)
        limit(f'login-ip:{request.remote_addr}', 60, 300)
        user = store.one('SELECT * FROM users WHERE username=? OR (email IS NOT NULL AND email!="" AND LOWER(email)=?)', name, name)
        if not user or not check_password_hash(user['password'], pw):
            abort(401, 'Wrong username or password.')
        return start_session(user['id'])

    @app.post('/api/logout')
    def logout():
        session.clear()
        return jsonify(ok=True)

    # ---------- projects ----------
    @app.get('/api/projects')
    @signed_in
    def projects():
        return jsonify(projects=store.all('SELECT id,name,updated FROM projects WHERE owner_id=? ORDER BY updated DESC,id DESC', g.user['id']))

    def name_of(d):
        name = checks.clean(d.get('name'), 80)
        if not name:
            abort(400, 'A project name is required.')
        return name

    @app.post('/api/projects')
    @signed_in
    def create():
        if store.one('SELECT COUNT(*) n FROM projects WHERE owner_id=?', g.user['id'])['n'] >= 100:
            abort(400, 'Project limit reached. Delete one first.')
        return jsonify(view(new_project(g.user['id'], name_of(body())))), 201

    @app.get('/api/projects/<int:pid>')
    @owned
    def read(p):
        return jsonify(view(p['id']))

    @app.patch('/api/projects/<int:pid>')
    @owned
    def rename(p):
        store.run('UPDATE projects SET name=?,updated=? WHERE id=?', name_of(body()), stamp(), p['id'])
        return jsonify(view(p['id']))

    @app.delete('/api/projects/<int:pid>')
    @owned
    def delete(p):
        if body().get('confirm') is not True:
            abort(400, 'Deletion must be confirmed.')
        store.delete_project(p['id'])
        return jsonify(ok=True)

    @app.put('/api/projects/<int:pid>/state')
    @owned
    def save_state(p):
        """Only presentation data. Requirements can change only through the approval queue."""
        d = body()
        s, v = d.get('state'), d.get('version')
        if not isinstance(s, dict) or type(v) is not int:
            abort(400, 'state and version required')
        old_state = json.loads(p['state'] or '{}')
        keep = {k: s[k] for k in ('edits', 'qs', 'iv', 'ticks', 'prompt', 'est') if k in s}
        for k in ('edits', 'qs', 'iv', 'ticks', 'est'):
            if k in keep and not isinstance(keep[k], dict):
                abort(400, 'Bad state.')
        for sk in ('smart_qs', 'slot_priorities'):
            if sk in old_state:
                keep[sk] = old_state[sk]
        if 'iv' in keep:
            iv = keep['iv']
            if not isinstance(iv.get('order', []), list) or not isinstance(iv.get('ans', {}), dict):
                abort(400, 'Bad interview state.')
            ok = re.compile(r'^[a-z_]{1,20}$')
            ids = list(iv.get('order', [])) + list(iv.get('ans', {})) + [iv[k] for k in ('view', 'cat') if iv.get(k)]
            if not all(isinstance(x, str) and ok.match(x) for x in ids):
                abort(400, 'Bad interview state.')
        j = json.dumps(keep)
        if len(j) > 100_000:
            abort(400, 'Project notes are too large.')
        if not store.run('UPDATE projects SET version=version+1,state=?,updated=? WHERE id=? AND version=?', j, stamp(), p['id'], v):
            abort(409, 'Changed in another tab. Reload the project.')
        store.insert('versions', project_id=p['id'], version=v + 1, state=j)
        store.run('DELETE FROM versions WHERE project_id=? AND version<=?', p['id'], v - 49)
        return jsonify(version=v + 1)

    @app.post('/api/extract-file')
    @signed_in
    def extract_file():
        limit(f'file:{g.user["id"]}', 20, 600)
        f = request.files.get('file')
        if not f or not f.filename:
            abort(400, 'Please choose a file to upload.')
        raw = f.read(4 * 1024 * 1024 + 1)
        if len(raw) > 4 * 1024 * 1024:
            abort(400, 'File is too large. Maximum upload size is 4 MB.')
        mime = checks.media_mime(f.filename)
        if mime:
            if not ai.configured():
                abort(400, 'Images and voice notes require Gemini AI to be configured in .env.')
            ai_limit()
            try:
                text = ai.transcribe_media(mime, raw)
            except ai.Unavailable:
                abort(503, 'Gemini could not read that media right now. Please try pasting the text instead.')
            return jsonify(text=text[:MAX_TEXT], truncated=len(text) > MAX_TEXT, filename=checks.clean(f.filename, 120), via='gemini-media')
        try:
            text, truncated = checks.extract_doc_text(f.filename, raw, MAX_TEXT)
            via = 'document'
        except ValueError as e:
            if f.filename.lower().endswith('.pdf') and ai.configured():
                ai_limit()
                try:
                    text = ai.transcribe_media('application/pdf', raw)
                    truncated = len(text) > MAX_TEXT
                    text = text[:MAX_TEXT]
                    via = 'gemini-pdf'
                except ai.Unavailable:
                    abort(400, str(e))
            else:
                abort(400, str(e))
        return jsonify(text=text, truncated=truncated, filename=checks.clean(f.filename, 120), via=via)

    # ---------- sources and AI ----------
    @app.post('/api/projects/<int:pid>/sources')
    @owned
    def add_source(p):
        d, pid = body(), p['id']
        kind = d.get('kind')
        if kind not in ('message', 'reply', 'interview'):
            abort(400, 'Unknown source type.')
        text = text_of(d)
        question, qid = checks.clean(d.get('question'), 300), checks.clean(d.get('qid'), 30)
        entry_role = d.get('entry_role') if d.get('entry_role') in ('client_message', 'client_answer', 'developer_entry') else (
            'client_message' if kind == 'message' else 'developer_entry' if kind == 'interview' else 'client_answer'
        )
        default_contrib = g.user['username'] if entry_role == 'developer_entry' else 'Client'
        contributor = checks.clean(d.get('contributor'), 120) or default_contrib
        if kind == 'message' and message_of(pid) not in ('', text):
            abort(409, 'This project already has a client message. Use Reply Merge, or create a new project.')
        # The person's words are saved before any AI call, so they are never lost.
        row = store.one('SELECT id FROM answers WHERE project_id=? AND kind=? AND text=? AND qid=?', pid, kind, text, qid)
        aid = row['id'] if row else store.insert('answers', project_id=pid, kind=kind, question=question, qid=qid, text=text,
                                                 created=time.time(), contributor=contributor, entry_role=entry_role)
        if not row:
            store.log(pid, SOURCES[kind] + ' received', next_=text[:80], src=SOURCES[kind], status='Saved')
        if qid:  # a changed interview answer withdraws the earlier, still-unapproved proposals
            store.run("UPDATE queue_items SET status='superseded' WHERE project_id=? AND status='pending' AND answer_id IN "
                      "(SELECT id FROM answers WHERE project_id=? AND qid=?)", pid, pid, qid)
        note, engine, dropped, cached, ai_error = '', 'gemini', 0, False, None
        if kind == 'interview' and d.get('choice') is True:
            engine = 'user'  # a ticked option needs no AI
            found, dropped = checks.from_rules(d.get('candidates'), text, require_quote=False)
        else:
            try:
                (found, dropped), cached = analyse(p, text)
            except (ai.Unavailable, HTTPException) as e:
                app.logger.warning('AI unavailable: %s', getattr(e, 'description', e))
                engine = 'rules'
                note = 'Rule-based (Gemini unavailable)'
                ai_error = ai_err_info(e)
                found, dropped = checks.from_rules(d.get('candidates'), text)
        if kind != 'message':
            # An answer to one question must not raise "missing" for everything it did not mention.
            found = [f for f in found if f['kind'] != 'missing']
            slot = d.get('slot') if type(d.get('slot')) is int and 0 <= d['slot'] <= 15 else None
            if not found and slot is not None:
                found = [checks.from_answer(slot, text)]
            # If the user answered a slot previously marked "Not needed", restore that slot automatically.
            nn = json.loads(p.get('not_needed_slots') or '[]')
            answered_slots = {f['slot'] for f in found}
            if any(s in nn for s in answered_slots):
                store.run('UPDATE projects SET not_needed_slots=? WHERE id=?', json.dumps([s for s in nn if s not in answered_slots]), pid)
        if kind == 'interview':
            for f in found:
                f['quote'] = text
        added = add_findings(pid, aid, kind, engine, found, origin_type=entry_role, contributor=contributor)
        return jsonify(project=view(pid), added=added, dropped=dropped, note=note, cached=cached,
                       ai_error=ai_error, gemini_status=ai.status())

    @app.post('/api/projects/<int:pid>/items/<int:iid>')
    @owned
    def decide(p, iid):
        d, pid = body(), p['id']
        action = d.get('action')
        item = next((i for i in store.items(pid, 'pending', 'accepted') if i['id'] == iid), None)
        if not item:
            abort(404, 'Item not found.')
        rid = f'R{iid}'
        if action == 'edit':
            raw_label = text_of(d, 'label')[:400]
            prefix = checks.SLOT_NAMES[item['slot']] + ': '
            label = raw_label if re.match(r'^[^:]{1,40}: ', raw_label) else prefix + raw_label
            label = checks.clean_repeated(label)
            new_key = checks.key_for(item['slot'], checks.value_of(label))
            if item['status'] == 'accepted':
                # Material edits to approved requirements preserve the previous version and require reapproval.
                material = checks.norm(checks.value_of(label)) != checks.norm(checks.value_of(item['label']))
                if material:
                    new_id = store.insert(
                        'queue_items', project_id=pid, answer_id=item['answer_id'], kind=item['kind'], slot=item['slot'],
                        key=new_key, label=label, original=item['label'], quote=item['quote'], flags=json.dumps(item['flags']),
                        question=item['question'], source=item['source'], engine=item['engine'], status='pending',
                        created=time.time(), origin_type=item.get('origin_type') or 'client_message',
                        contributor=item.get('contributor') or '', linked_sources=json.dumps(item.get('linked_sources') or []),
                        revision=(item.get('revision') or 1) + 1, supersedes_id=iid, priority=item.get('priority'),
                        note='Material edit awaiting reapproval'
                    )
                    store.log(pid, 'Edited revision queued for reapproval', item['label'], label, f'R{new_id}', item['source'], 'Awaiting reapproval')
                else:
                    store.run('UPDATE queue_items SET label=?,key=?,original=COALESCE(original,label) WHERE id=?', label, new_key, iid)
                    store.log(pid, 'Requirement wording normalized', item['label'], label, rid, item['source'], 'Edited by user')
            else:
                store.run('UPDATE queue_items SET label=?,key=?,original=COALESCE(original,label) WHERE id=?', label, new_key, iid)
                store.log(pid, 'Proposal edited', item['label'], label, rid, item['source'], 'Edited by user')
        elif action == 'reject':
            store.run("UPDATE queue_items SET status='rejected',decided=?,decided_by=? WHERE id=?", time.time(), g.user['username'], iid)
            store.log(pid, 'Change rejected', '—', item['label'], rid, item['source'], 'Rejected by user')
        elif action == 'accept':
            if item['status'] != 'pending':
                abort(400, 'Already decided.')
            sup_id = item.get('supersedes_id')
            clash = [o for o in store.items(pid, 'accepted') if o['id'] != sup_id and checks.conflicts(item, o)]
            if clash and d.get('replace') is not True:
                return jsonify(error='This contradicts an approved item.', conflict=[o['label'] for o in clash]), 409
            now_t = time.time()
            if sup_id:
                prev_item = store.one('SELECT * FROM queue_items WHERE id=? AND project_id=? AND status=?', sup_id, pid, 'accepted')
                if prev_item:
                    store.run("UPDATE queue_items SET status='superseded',decided=? WHERE id=?", now_t, sup_id)
                    store.log(pid, 'Previous revision superseded', prev_item['label'], item['label'], f'R{sup_id}', item['source'], 'Replaced by edited revision')
            for o in clash:
                store.run("UPDATE queue_items SET status='superseded',decided=? WHERE id=?", now_t, o['id'])
                store.log(pid, 'Approved item replaced', o['label'], item['label'], f'R{o["id"]}', item['source'], 'Replaced by user')
            store.run("UPDATE queue_items SET status='accepted',decided=?,decided_by=? WHERE id=?", now_t, g.user['username'], iid)
            for old in (item['ref'] or '').split(','):  # the approved answer closes the vague wording it was asked about
                if old:
                    store.run("UPDATE queue_items SET status='superseded' WHERE id=? AND project_id=? AND kind='unclear'", int(old), pid)
            store.log(pid, 'Change accepted', clash[0]['label'] if clash else '—', item['label'], rid, item['source'], 'Approved by user')
        else:
            abort(400, 'Unknown action.')
        return jsonify(project=view(pid))

    def approved(pid):
        accepted = store.items(pid, 'accepted')
        pending = store.items(pid, 'pending')
        disputed = {i['slot'] for i in accepted if i['kind'] == 'contradiction'}
        disputed |= {i['slot'] for i in pending if i['kind'] == 'contradiction' or any(checks.conflicts(i, o) for o in accepted)}
        return accepted, disputed

    @app.post('/api/projects/<int:pid>/prompt')
    @owned
    def prompt(p):
        pid = p['id']
        accepted, disputed = approved(pid)
        if not accepted:
            return jsonify(
                prompt='',
                blocked=True,
                redirect='rm',
                message='No approved requirements yet. Open Approvals and accept requirements first.',
                note='No approved items yet — visit Approvals first.',
                trail=[],
                tasks=[],
                is_draft=True,
                missing_core=['Goal', 'Pages', 'Features'],
                ai_suggestions=[],
                fallback=False,
                signed_baseline=False,
                gemini_status=ai.status(),
            )
        last_sign = store.one('SELECT record FROM signoffs WHERE project_id=? AND signed IS NOT NULL ORDER BY signed DESC LIMIT 1', pid)
        signed_ids = []
        if last_sign:
            signed_ids = [l['id'] for l in json.loads(last_sign['record']).get('lines', []) if l.get('ok')]
        is_draft, missing_core = checks.prompt_draft_status(accepted)
        base_prompt = checks.build_prompt(p['name'], accepted, disputed, signed_ids=signed_ids)
        text, note, ai_error, fallback = base_prompt, '', None, False
        ai_suggestions = []
        evidence_lock = True
        if body().get('ai') is True and any(i['kind'] == 'requirement' for i in accepted):
            try:
                if not ai.configured():
                    raise ai.Unavailable('not_configured')
                ai_limit()
                gen = ai.generate_dev_prompt(p['name'], accepted, signed_ids=signed_ids, disputed_slots=disputed)
                if gen['mode'] == 'wording':
                    text = checks.apply_wording(base_prompt, gen['wording'])
                    note = 'AI wording: review before use'
                else:
                    ok_lock, reason = checks.verify_prompt_evidence_lock(gen['sections'], accepted)
                    if ok_lock:
                        text = checks.format_10_section_prompt(p['name'], gen['sections'], base_prompt, accepted)
                        ai_suggestions = gen.get('optional_suggestions') or []
                        note = 'Gemini 10-section prompt (Evidence-Lock verified)'
                    else:
                        text = base_prompt
                        fallback = True
                        evidence_lock = False
                        note = f'Template fallback (Evidence-Lock rejected AI output: {reason})'
            except (ai.Unavailable, HTTPException) as e:
                text = base_prompt
                fallback = True
                note = 'Rule-based (Gemini unavailable)'
                ai_error = ai_err_info(e)
        return jsonify(
            prompt=text,
            blocked=False,
            note=note,
            trail=trail(pid, accepted),
            tasks=checks.task_pack(p['name'], accepted, disputed),
            is_draft=is_draft,
            missing_core=missing_core,
            signed_baseline=bool(signed_ids),
            ai_suggestions=ai_suggestions,
            fallback=fallback,
            evidence_lock=evidence_lock,
            ai_error=ai_error,
            gemini_status=ai.status(),
        )

    @app.post('/api/projects/<int:pid>/items/<int:iid>/analyse')
    @owned
    def analyse_item_source(p, iid):
        pid = p['id']
        item = next((i for i in store.items(pid, 'pending', 'accepted') if i['id'] == iid), None)
        if not item:
            abort(404, 'Item not found.')
        ans = store.one('SELECT * FROM answers WHERE id=?', item['answer_id'])
        if not ans:
            abort(400, 'No saved source text for this item.')
        try:
            (found, dropped), cached = analyse(p, ans['text'])
            found = [f for f in found if f['kind'] != 'missing']
            added = add_findings(pid, ans['id'], 'link' if ans['kind'] == 'link' else 'reply', 'gemini', found)
            store.log(pid, 'Client answer analysed with Gemini', next_=f'{added} item(s) queued', src='Gemini', status='Awaiting review')
            return jsonify(project=view(pid), added=added, dropped=dropped, cached=cached, note='', gemini_status=ai.status())
        except (ai.Unavailable, HTTPException) as e:
            err = ai_err_info(e)
            return jsonify(error=err['message'], ai_error=err, gemini_status=ai.status()), 503

    @app.post('/api/projects/<int:pid>/items/<int:iid>/readings')
    @owned
    def item_readings(p, iid):
        pid = p['id']
        item = next((i for i in store.items(pid, 'pending', 'accepted') if i['id'] == iid), None)
        if not item:
            abort(404, 'Item not found.')
        ai_error = None
        if ai.configured():
            try:
                ai_limit()
                return jsonify(readings=ai.readings(item, message_of(pid)), engine='gemini', gemini_status=ai.status())
            except (ai.Unavailable, HTTPException) as e:
                ai_error = ai_err_info(e)
        return jsonify(readings=checks.possible_readings(item), engine='rules', ai_error=ai_error, gemini_status=ai.status())

    @app.post('/api/projects/<int:pid>/sanity-check')
    @owned
    def sanity_check_route(p):
        pid = p['id']
        accepted, _ = approved(pid)
        st = json.loads(p['state'] or '{}')
        alerts = checks.feasibility(accepted, st.get('est'))
        engine, ai_error = 'rules', None
        if ai.configured() and accepted:
            try:
                ai_limit()
                ai_alerts = ai.sanity_check(accepted)
                seen_t = {a['title'].lower() for a in alerts}
                for a in ai_alerts:
                    if a['title'].lower() not in seen_t:
                        alerts.append(a)
                engine = 'gemini+rules'
            except (ai.Unavailable, HTTPException) as e:
                ai_error = ai_err_info(e)
        return jsonify(alerts=alerts, engine=engine, ai_error=ai_error, gemini_status=ai.status())

    @app.post('/api/projects/<int:pid>/scope-check')
    @owned
    def scope_check_route(p):
        d, pid = body(), p['id']
        text = text_of(d)
        accepted, _ = approved(pid)
        last_sign = store.one('SELECT record FROM signoffs WHERE project_id=? AND signed IS NOT NULL ORDER BY signed DESC LIMIT 1', pid)
        baseline_type = 'signed_off' if last_sign else 'approved'
        baseline = accepted
        if last_sign:
            rec_ids = {l['id'] for l in json.loads(last_sign['record']).get('lines', []) if l.get('ok')}
            signed_items = [i for i in accepted if i['id'] in rec_ids]
            if signed_items:
                baseline = signed_items
        st = json.loads(p['state'] or '{}')
        est = st.get('est') if isinstance(st.get('est'), dict) else {}
        rate = max(0, float(est.get('rate') or 0))
        currency = str(est.get('currency') or '₹')[:4]
        engine, ai_error = 'gemini', None
        try:
            (found, _), _ = analyse(p, text)
        except (ai.Unavailable, HTTPException) as e:
            engine = 'rules'
            ai_error = ai_err_info(e)
            found, _ = checks.from_rules(d.get('candidates'), text)
        res = checks.scope_compare(baseline, found, rate=rate)
        total_hours = sum(x['est_hours'] for x in res['out_of_scope'])
        total_cost = round(sum(x['est_cost'] for x in res['out_of_scope']), 2)
        return jsonify(baseline_type=baseline_type, engine=engine, currency=currency, rate=rate,
                       total_hours=total_hours, total_cost=total_cost, ai_error=ai_error, gemini_status=ai.status(), **res)

    @app.post('/api/projects/<int:pid>/change-requests')
    @owned
    def make_change_request(p):
        d, pid = body(), p['id']
        title = checks.clean(d.get('title') or 'Scope Change Request', 120)
        msg = text_of(d, 'message')
        items_in = d.get('items')
        if not isinstance(items_in, list) or not items_in:
            abort(400, 'Select at least one out-of-scope item for the change request.')
        clean_items = []
        for it in items_in[:20]:
            if not isinstance(it, dict):
                continue
            lbl = checks.clean(it.get('label'), 300)
            q = checks.clean(it.get('quote'), 300)
            hrs = max(0.0, float(it.get('est_hours') or 0))
            if lbl:
                clean_items.append({'label': lbl, 'quote': q, 'slot': int(it.get('slot') or 4), 'key': checks.clean(it.get('key') or '', 80), 'est_hours': hrs})
        if not clean_items:
            abort(400, 'Select at least one valid item.')
        delta_hours = round(sum(x['est_hours'] for x in clean_items), 1)
        st = json.loads(p['state'] or '{}')
        est = st.get('est') if isinstance(st.get('est'), dict) else {}
        rate = max(0.0, float(d.get('rate') if d.get('rate') is not None else (est.get('rate') or 0)))
        currency = checks.clean(d.get('currency') or est.get('currency') or '₹', 4)
        delta_cost = round(float(d.get('delta_cost') if d.get('delta_cost') is not None else (delta_hours * rate)), 2)
        days = d.get('days', 7)
        if days not in (1, 3, 7, 14):
            abort(400, 'Expiry must be 1, 3, 7 or 14 days.')
        accepted, _ = approved(pid)
        baseline = [checks.line_text(i) for i in accepted if i['kind'] == 'requirement'][:12]
        token = secrets.token_urlsafe(32)
        store.insert('change_requests', project_id=pid, token_hash=digest(token), title=title, message=msg,
                     baseline=json.dumps(baseline), items_json=json.dumps(clean_items),
                     delta_hours=delta_hours, delta_cost=delta_cost, currency=currency,
                     expires=time.time() + days * 86400, created=time.time())
        store.log(pid, 'Change request created', next_=f'{len(clean_items)} item(s), +{delta_hours}h / +{currency}{delta_cost}',
                  src='Change Request', status='Waiting for client')
        return jsonify(path='/cr/' + token, project=view(pid)), 201

    @app.delete('/api/projects/<int:pid>/change-requests/<int:crid>')
    @owned
    def revoke_change_request(p, crid):
        if not store.run('UPDATE change_requests SET revoked=1 WHERE id=? AND project_id=?', crid, p['id']):
            abort(404, 'Change request not found.')
        store.log(p['id'], 'Change request revoked', src='Change Request', status='Revoked')
        return jsonify(project=view(p['id']))

    def live_cr(token):
        limit(f'link:{request.remote_addr}', 60, 600)
        cr = store.one('SELECT * FROM change_requests WHERE token_hash=? AND revoked=0 AND expires>?', digest(token), time.time())
        if not cr:
            abort(404, 'This link is invalid, expired or revoked.')
        return cr

    @app.get('/cr/<token>')
    def cr_page(token):
        return app.send_static_file('client.html')

    @app.get('/api/c/cr/<token>')
    def cr_read(token):
        cr = live_cr(token)
        name = store.one('SELECT name FROM projects WHERE id=?', cr['project_id'])['name']
        return jsonify(project=name, title=cr['title'], message=cr['message'],
                       baseline=json.loads(cr['baseline']), items=json.loads(cr['items_json']),
                       delta_hours=cr['delta_hours'], delta_cost=cr['delta_cost'], currency=cr['currency'],
                       decided=cr['decided'] and utc(cr['decided']), decision=cr['decision'],
                       signer_name=cr['signer_name'] or '', comment=cr['comment'] or '')

    @app.post('/api/c/cr/<token>')
    def cr_submit(token):
        d, cr = body(), live_cr(token)
        decision = d.get('decision')
        if decision not in ('approved', 'declined'):
            abort(400, 'Choose whether to approve or decline this scope change.')
        signer_name = checks.clean(d.get('signer_name', ''), 120)
        comment = checks.clean(d.get('comment', ''), 1000)
        now = time.time()
        if not store.run('UPDATE change_requests SET decided=?,decision=?,signer_name=?,comment=? WHERE id=? AND decided IS NULL AND revoked=0',
                         now, decision, signer_name, comment, cr['id']):
            abort(409, 'This change request was already answered.')
        pid = cr['project_id']
        if decision == 'approved':
            aid = store.insert('answers', project_id=pid, kind='reply', question='Change Request: ' + cr['title'],
                               qid='', text=cr['message'], created=now)
            findings = [checks.finding('requirement', max(0, min(15, int(it.get('slot', 4)))),
                                       it.get('key') or checks.key_for(int(it.get('slot', 4)), it['label']),
                                       it['label'], it.get('quote') or cr['message'][:120])
                        for it in json.loads(cr['items_json'])]
            add_findings(pid, aid, 'change', 'client', findings, origin_type='client_answer', contributor=signer_name or 'Client')
            store.log(pid, 'Change request approved by client', next_=f'+{cr["delta_hours"]}h ({cr["currency"]}{cr["delta_cost"]})',
                      src='Change Request', status='Awaiting developer acceptance')
        else:
            store.log(pid, 'Change request declined by client', next_=cr['title'], src='Change Request', status='Kept original scope')
        return jsonify(ok=True, decision=decision, decided=utc(now))

    @app.post('/api/projects/<int:pid>/question')
    @owned
    def next_question(p):
        accepted, _ = approved(p['id'])
        asked = [a['question'] for a in store.all("SELECT question FROM answers WHERE project_id=? AND question!=''", p['id'])]
        context = {'message': message_of(p['id']), 'approved': [i['label'] for i in accepted], 'already_answered': asked}
        if not ai.configured():
            return jsonify(error=ai.SAFE_MESSAGES['not_configured'], gemini_status=ai.status()), 503
        ai_limit()
        try:
            res = ai.question(context)
            res['gemini_status'] = ai.status()
            return jsonify(res)
        except ai.Unavailable as e:
            return jsonify(error=e.message, ai_error=ai_err_info(e), gemini_status=ai.status()), 503

    @app.post('/api/projects/<int:pid>/questions-batch')
    @owned
    def questions_batch(p):
        d = body()
        pid = p['id']
        refresh = bool(d.get('refresh'))
        auto = bool(d.get('auto'))
        items = store.items(pid, 'accepted', 'pending')
        accepted = [i for i in items if i['status'] == 'accepted']
        asked = [a['question'] for a in store.all("SELECT question FROM answers WHERE project_id=? AND question!=''", pid)]
        answered = [a['text'] for a in store.all("SELECT text FROM answers WHERE project_id=? AND kind!='message'", pid)]
        not_needed = json.loads(p.get('not_needed_slots') or '[]')
        st_obj = json.loads(p['state'] or '{}')
        saved_sq = st_obj.get('smart_qs') if isinstance(st_obj.get('smart_qs'), dict) else None
        has_saved = bool(saved_sq and isinstance(saved_sq.get('questions'), list) and saved_sq['questions'])
        if auto and not refresh and has_saved:
            return jsonify({
                'questions': saved_sq['questions'],
                'mode': saved_sq.get('mode', 'gemini'),
                'kept_existing': True,
                'ai_error': None,
                'gemini_status': ai.status(),
            })
        msg = message_of(pid)
        context = {
            'project': p['name'],
            'message': msg,
            'approved': [i['label'] for i in accepted],
            'pending': [i['label'] for i in items if i['status'] == 'pending'],
            'not_needed': [checks.SLOT_NAMES[s] for s in not_needed if 0 <= s <= 15],
            'already_answered': asked + answered,
        }
        raw_qs, gemini_ok, ai_error = [], False, None
        should_call_ai = ai.configured() and (refresh or not auto or ai.status().get('connected'))
        if should_call_ai:
            try:
                ai_limit()
                raw_qs = ai.questions_batch(context)
                gemini_ok = True
            except (ai.Unavailable, HTTPException) as e:
                raw_qs, gemini_ok = [], False
                ai_error = ai_err_info(e)
        if not gemini_ok and has_saved and refresh:
            return jsonify({
                'questions': saved_sq['questions'],
                'mode': saved_sq.get('mode', 'gemini'),
                'kept_existing': True,
                'ai_error': ai_error or {'code': 'not_configured', 'message': 'Gemini unavailable right now — kept saved questions.'},
                'gemini_status': ai.status(),
            })
        slot_priorities = st_obj.get('slot_priorities') if isinstance(st_obj.get('slot_priorities'), dict) else {}
        res = checks.filter_questions(raw_qs, msg, items, asked + answered, gemini_ok=gemini_ok, max_q=8,
                                      not_needed=not_needed, priority_overrides=slot_priorities)
        if gemini_ok:
            st_obj['smart_qs'] = {'questions': res['questions'], 'mode': res['mode'], 'saved_at': stamp()}
            store.run('UPDATE projects SET state=? WHERE id=?', json.dumps(st_obj), pid)
        res['kept_existing'] = False
        res['ai_error'] = ai_error
        res['gemini_status'] = ai.status()
        return jsonify(res)

    @app.post('/api/projects/<int:pid>/priority')
    @owned
    def set_priority(p):
        d, pid = body(), p['id']
        prio = d.get('priority')
        if prio not in ('P1', 'P2', 'P3'):
            abort(400, 'Priority must be P1, P2, or P3.')
        item_id = d.get('item_id')
        slot = d.get('slot')
        if item_id is not None:
            if type(item_id) is not int:
                abort(400, 'Invalid requirement ID.')
            item = next((i for i in store.items(pid, 'accepted', 'pending') if i['id'] == item_id), None)
            if not item:
                abort(404, 'Requirement not found.')
            old_prio = item.get('priority') if item.get('priority') in ('P1', 'P2', 'P3') else checks.PRIORITY_SLOTS.get(item['slot'], 'P3')
            store.run('UPDATE queue_items SET priority=? WHERE id=? AND project_id=?', prio, item_id, pid)
            store.log(pid, 'Priority changed', old_prio, prio, f'R{item_id}', 'Requirements', 'Priority updated')
        elif slot is not None:
            if type(slot) is not int or not 0 <= slot <= 15:
                abort(400, 'Invalid requirement slot.')
            st_obj = json.loads(p['state'] or '{}')
            sp = st_obj.get('slot_priorities') if isinstance(st_obj.get('slot_priorities'), dict) else {}
            old_prio = sp.get(str(slot)) if sp.get(str(slot)) in ('P1', 'P2', 'P3') else checks.PRIORITY_SLOTS.get(slot, 'P3')
            sp[str(slot)] = prio
            st_obj['slot_priorities'] = sp
            sq = st_obj.get('smart_qs')
            if isinstance(sq, dict) and isinstance(sq.get('questions'), list):
                for q in sq['questions']:
                    if isinstance(q, dict) and q.get('slot') == slot:
                        q['priority'] = prio
            store.run('UPDATE projects SET state=? WHERE id=?', json.dumps(st_obj), pid)
            store.log(pid, 'Priority changed', old_prio, prio, f'S{slot}', 'Requirements', 'Priority updated')
        else:
            abort(400, 'item_id or slot is required.')
        return jsonify(ok=True, project=view(pid))

    @app.post('/api/projects/<int:pid>/questions/not-needed')
    @owned
    def mark_not_needed(p):
        d, pid = body(), p['id']
        slot = d.get('slot')
        flag = bool(d.get('not_needed', True))
        if type(slot) is not int or not 0 <= slot <= 15:
            abort(400, 'Invalid question slot.')
        nn = list(dict.fromkeys(json.loads(p.get('not_needed_slots') or '[]')))
        if flag:
            items = store.items(pid, 'accepted', 'pending')
            if any(i['slot'] == slot and (i['status'] == 'accepted' or i['kind'] == 'requirement') for i in items):
                abort(400, 'Answered or approved requirements cannot be moved to Not needed.')
            q_text = checks.norm(checks.RULE_QUESTIONS.get(slot, ''))
            ans_rows = store.all("SELECT question, text FROM answers WHERE project_id=? AND kind!='message'", pid)
            if any(q_text and q_text[:30] in checks.norm(a.get('question') or '') for a in ans_rows):
                abort(400, 'Answered questions cannot be moved to Not needed.')
            if slot not in nn:
                nn.append(slot)
            store.log(pid, 'Question marked Not needed', checks.SLOT_NAMES[slot], 'Not needed', '—', 'Questions', 'Hidden (restorable)')
        else:
            nn = [s for s in nn if s != slot]
            store.log(pid, 'Question restored from Not needed', 'Not needed', checks.SLOT_NAMES[slot], '—', 'Questions', 'Restored')
        store.run('UPDATE projects SET not_needed_slots=? WHERE id=?', json.dumps(nn), pid)
        return jsonify(project=view(pid))

    # ---------- client links ----------
    def digest(token):
        return hashlib.sha256(token.encode()).hexdigest()

    @app.post('/api/projects/<int:pid>/links')
    @owned
    def make_link(p):
        d = body()
        qs = [{'slot': q['slot'], 'text': checks.clean(q.get('text'), 300)} for q in d.get('questions', [])[:10]
              if isinstance(q, dict) and type(q.get('slot')) is int and 0 <= q['slot'] <= 15] if isinstance(d.get('questions'), list) else []
        qs = [q for q in qs if q['text']]
        open_items = store.items(p['id'], 'pending', 'accepted')
        for q in qs:
            for kind, (slot, _) in checks.VAGUE_KIND.items():
                ids = checks.vague_items(open_items, kind)
                if q['slot'] == slot and ids:
                    q.update(type=kind, ref=','.join(map(str, ids)))
        days = d.get('days', 7)
        if not qs:
            abort(400, 'Select at least one question.')
        if days not in (1, 3, 7, 14):
            abort(400, 'Expiry must be 1, 3, 7 or 14 days.')
        token = secrets.token_urlsafe(32)
        store.insert('client_links', project_id=p['id'], token_hash=digest(token), questions=json.dumps(qs),
                     expires=time.time() + days * 86400, created=time.time())
        store.log(p['id'], 'Client link created', next_=f'{len(qs)} question(s), {days} day(s)', src='Client link', status='Active')
        return jsonify(path='/c/' + token, project=view(p['id'])), 201

    @app.delete('/api/projects/<int:pid>/links/<int:lid>')
    @owned
    def revoke(p, lid):
        if not store.run('UPDATE client_links SET revoked=1 WHERE id=? AND project_id=?', lid, p['id']):
            abort(404, 'Link not found.')
        store.log(p['id'], 'Client link revoked', src='Client link', status='Revoked')
        return jsonify(project=view(p['id']))

    def live_link(token):
        limit(f'link:{request.remote_addr}', 60, 600)
        link = store.one('SELECT * FROM client_links WHERE token_hash=? AND revoked=0 AND expires>?', digest(token), time.time())
        if not link:
            abort(404, 'This link is invalid, expired or revoked.')
        return link

    @app.get('/c/<token>')
    def client_page(token):
        return app.send_static_file('client.html')

    @app.get('/api/c/<token>')
    def client_read(token):
        link = live_link(token)
        p = store.one('SELECT name FROM projects WHERE id=?', link['project_id'])
        qs = json.loads(link['questions'])
        extra = {'types': [q.get('type', 'text') for q in qs]} if any('type' in q for q in qs) else {}
        return jsonify(project=p['name'], questions=[q['text'] for q in qs], **extra)

    @app.post('/api/c/<token>')
    def client_answer(token):
        link = live_link(token)
        limit(f'answer:{link["id"]}', 10, 3600)
        qs, answers, pid = json.loads(link['questions']), body().get('answers'), link['project_id']
        if not isinstance(answers, list) or len(answers) != len(qs):
            abort(400, 'Answers must be text of up to 1000 characters each.')
        parsed = [read_answer(q, a) for q, a in zip(qs, answers)]  # validate all before saving any
        if not any(parsed):
            abort(400, 'Please answer at least one question.')
        if store.one('SELECT COUNT(*) n FROM answers WHERE project_id=?', pid)['n'] > 300:
            abort(429, 'This project cannot take more answers.')
        for q, got in zip(qs, parsed):
            if not got:
                continue
            a, found = got
            aid = store.insert('answers', project_id=pid, kind='link', question=q['text'], qid='', text=a,
                               created=time.time(), contributor='Client (via link)', entry_role='client_answer')
            if add_findings(pid, aid, 'link', 'client', [found], origin_type='client_answer', contributor='Client (via link)') and q.get('ref') and found['kind'] == 'requirement':
                store.run('UPDATE queue_items SET ref=? WHERE project_id=? AND answer_id=?', q['ref'], pid, aid)
            store.log(pid, 'Client Link Answer received', next_=a[:80], src='Client Link Answer', status='Awaiting review')
        store.run('UPDATE client_links SET submitted=?,reply=? WHERE id=?', time.time(),
                  json.dumps([{'slot': q['slot'], 'text': got[0]} for q, got in zip(qs, parsed) if got]), link['id'])
        return jsonify(ok=True)

    def read_answer(q, a):
        kind = q.get('type', 'text')
        if a in ('', None):
            return None
        if kind == 'design' and isinstance(a, dict) and a.get('choice') in checks.PREVIEWS:
            c = a['choice']
            return f'Selected preview: {c}', checks.finding('requirement', 5, 'style',
                f'Design Preferences: {c} style (client’s selection)', f'{c} preview', ['Selection'])
        if kind == 'design' and isinstance(a, dict) and a.get('choice') == 'none':
            a, kind = a.get('text'), 'text'
        if kind == 'time' and isinstance(a, dict):
            value = None
            n, unit = a.get('amount'), a.get('unit')
            if type(n) is int and 1 <= n <= 365 and unit in ('days', 'weeks', 'months'):
                value = f'within {n} {unit}'
            else:
                try:
                    day = datetime.date.fromisoformat(str(a.get('date')))
                    if day >= datetime.date.today() - timedelta(days=1):
                        value = f'by {day.isoformat()}'
                except ValueError:
                    pass
            if value:
                return value, checks.finding('requirement', 14, 'deadline', f'Deadline and Timeline: {value}', value)
        if kind != 'text' or not isinstance(a, str) or len(a) > 1000:
            abort(400, 'Choose a preview, give a date or duration, or type up to 1000 characters. We will not guess.')
        a = checks.clean(a, 1000)
        return (a, checks.from_answer(q['slot'], a)) if a else None

    # ---------- proof trail and sign-off ----------
    def utc(t):
        return ist(t) if t else 'not recorded'

    def trail(pid, accepted):
        sources = {a['id']: a for a in store.all('SELECT * FROM answers WHERE project_id=?', pid)}
        out = []
        for i in accepted:
            if i['kind'] == 'requirement':
                a = sources.get(i['answer_id'], {})
                out.append({'text': checks.line_text(i), 'original': (a.get('text') if a.get('kind') == 'message' else message_of(pid)) or 'No original message',
                            'question': a.get('question') or '', 'answer': a.get('text', '') if a.get('kind') != 'message' else '',
                            'by': i['decided_by'] or 'not recorded', 'at': utc(i['decided'])})
        return out

    def agreed_lines(pid):
        accepted, disputed = approved(pid)
        return [{'id': i['id'], 'text': checks.line_text(i)} for i in accepted
                if i['kind'] == 'requirement' and i['slot'] not in disputed], accepted, disputed

    def signoff_view(pid, items):
        rows = store.all('SELECT * FROM signoffs WHERE project_id=? ORDER BY id DESC', pid)
        out = [{'id': s['id'], 'revoked': bool(s['revoked']), 'expired': s['expires'] < time.time(),
                'expires_at': utc(s['expires']),
                'signed': s['signed'] and utc(s['signed']), 'record': s['record'] and json.loads(s['record'])} for s in rows]
        last = max((s for s in rows if s['signed']), key=lambda s: s['signed'], default=None)
        changes = []
        if last:
            old = {l['id']: l['text'] for l in json.loads(last['record'])['lines']}
            now = {i['id']: checks.line_text(i) for i in items if i['status'] == 'accepted' and i['kind'] == 'requirement'}
            changes = [{'agreed': old.get(k, '—'), 'now': now.get(k, 'No longer approved')}
                       for k in sorted(old.keys() | now.keys()) if old.get(k) != now.get(k)]
            changes += [{'agreed': '—', 'now': i['label'] + ' (waiting for approval)'} for i in items
                        if i['status'] == 'pending' and i['id'] not in old and i['created'] > last['signed']]
        return {'signoffs': out, 'changes': changes}

    @app.post('/api/projects/<int:pid>/signoffs')
    @owned
    def make_signoff(p):
        days, pid = body().get('days', 7), p['id']
        if days not in (1, 3, 7, 14):
            abort(400, 'Expiry must be 1, 3, 7 or 14 days.')
        lines, accepted, disputed = agreed_lines(pid)
        if not lines:
            abort(400, 'Approve at least one requirement first.')
        unresolved = [i['label'] for i in accepted if i['kind'] != 'requirement']
        unresolved += [f'{checks.SLOT_NAMES[s]}: conflicting information' for s in sorted(disputed)]
        unresolved += sorted({f'{checks.SLOT_NAMES[i["slot"]]}: still under review' for i in store.items(pid, 'pending')})
        token = secrets.token_urlsafe(32)
        store.insert('signoffs', project_id=pid, token_hash=digest(token), lines=json.dumps(lines), open=json.dumps(unresolved),
                     expires=time.time() + days * 86400, created=time.time())
        store.log(pid, 'Sign-off link created', src='Sign-off', status='Active')
        return jsonify(path='/s/' + token, project=view(pid)), 201

    @app.delete('/api/projects/<int:pid>/signoffs/<int:sid>')
    @owned
    def revoke_signoff(p, sid):
        if not store.run('UPDATE signoffs SET revoked=1 WHERE id=? AND project_id=?', sid, p['id']):
            abort(404, 'Link not found.')
        return jsonify(project=view(p['id']))

    def live_signoff(token):
        limit(f'link:{request.remote_addr}', 60, 600)
        s = store.one('SELECT * FROM signoffs WHERE token_hash=? AND revoked=0 AND expires>?', digest(token), time.time())
        if not s:
            abort(404, 'This link is invalid, expired or revoked.')
        return s

    @app.get('/s/<token>')
    def signoff_page(token):
        return app.send_static_file('client.html')

    @app.get('/api/c/s/<token>')
    def signoff_read(token):
        s = live_signoff(token)
        name = store.one('SELECT name FROM projects WHERE id=?', s['project_id'])['name']
        return jsonify(project=name, signed=s['signed'] and utc(s['signed']),
                       lines=[l['text'] for l in json.loads(s['lines'])], open=json.loads(s['open']))

    @app.post('/api/c/s/<token>')
    def signoff_submit(token):
        d = body()
        s, got = live_signoff(token), d.get('answers')
        signer_name = checks.clean(d.get('signer_name', ''), 120)
        signer_email = checks.clean(d.get('signer_email', ''), 120)
        lines, pid = json.loads(s['lines']), s['project_id']
        if not isinstance(got, list) or len(got) != len(lines) or not all(
                isinstance(a, dict) and type(a.get('ok')) is bool and isinstance(a.get('comment', ''), str)
                and len(a.get('comment', '')) <= 1000 for a in got):
            abort(400, 'Mark every line Yes or No. Comments are limited to 1000 characters.')
        done = [dict(l, ok=a['ok'], comment=checks.clean(a.get('comment'), 1000)) for l, a in zip(lines, got)]
        now = time.time()
        opened, notes = json.loads(s['open']), d.get('open_notes') or []
        notes = [checks.clean(n, 1000) if isinstance(n, str) else '' for n in notes][:len(opened)] if isinstance(notes, list) else []
        notes += [''] * (len(opened) - len(notes))
        rec_obj = {'date': utc(now), 'lines': done,
                   'open': [f'{o} — Client wrote: {n}' if n else f'{o} — Not agreed' for o, n in zip(opened, notes)]}
        if signer_name:
            rec_obj['signer_name'] = signer_name
        if signer_email:
            rec_obj['signer_email'] = signer_email
        record = json.dumps(rec_obj)
        if not store.run('UPDATE signoffs SET signed=?,record=? WHERE id=? AND signed IS NULL AND revoked=0', now, record, s['id']):
            abort(409, 'This sign-off was already submitted.')
        names = checks.SLOT_NAMES.items() if isinstance(checks.SLOT_NAMES, dict) else enumerate(checks.SLOT_NAMES)
        names = list(names)
        for label, note in zip(opened, notes):
            if not note:
                continue
            word = label.lower()
            slot = 14 if 'quick' in word else 5 if 'modern' in word else next((k for k, v in names if label.startswith(v)), 4)
            aid = store.insert('answers', project_id=pid, kind='link', question=label, qid='', text=note, created=now,
                               contributor=signer_name or 'Client', entry_role='client_answer')
            add_findings(pid, aid, 'link', 'client', [checks.finding('requirement', slot, f'signnote:{aid}', f'{label}: {note}'[:400], note)],
                         origin_type='client_answer', contributor=signer_name or 'Client')
        for l in done:
            if l['ok']:
                continue
            note = 'Client said No at sign-off: ' + (l['comment'] or 'no comment')
            if not store.run("UPDATE queue_items SET status='pending',note=?,created=? WHERE id=? AND project_id=? AND status='accepted'",
                             note, now, l['id'], pid):
                store.insert('queue_items', project_id=pid, kind='unclear', slot=0, key=f'signoff:{l["id"]}', label=l['text'],
                             quote='', flags='[]', question='', source='Sign-off', engine='client', status='pending',
                             note=note, created=now, origin_type='client_answer', contributor=signer_name or 'Client',
                             linked_sources='[]', revision=1)
        store.log(pid, 'Sign-off submitted', src='Sign-off', status='Recorded')
        return jsonify(ok=True, record=rec_obj)

    # ---------- demo ----------
    def seed_demo(uid):
        for p in store.all('SELECT id FROM projects WHERE owner_id=?', uid):
            store.delete_project(p['id'])
        pid = new_project(uid, 'Sample: bakery website')
        aid = store.insert('answers', project_id=pid, kind='message', question='', qid='', text=SAMPLE, created=time.time())
        f = checks.finding
        rows = [f('requirement', 0, 'type', 'Project Type: Website', 'website'),
                f('requirement', 3, 'page:home', 'Page: Home', 'Home'), f('requirement', 3, 'page:menu', 'Page: Menu', 'Menu'),
                f('requirement', 3, 'page:contact', 'Page: Contact', 'Contact pages'),
                f('requirement', 4, 'feat:contact form', 'Feature: contact form', 'contact form'),
                f('requirement', 5, 'color', 'Colour scheme: brown and white', 'brown and white colour scheme'),
                f('requirement', 10, 'feat:login', 'Feature: login', 'login', ['Excluded']),
                f('requirement', 14, 'deadline', 'Timeline range: within 2-4 weeks', 'within 2-4 weeks')]
        rows += checks.missed_vague([], SAMPLE)
        add_findings(pid, aid, 'message', 'sample', rows)
        for i in store.items(pid, 'pending')[:-1]:  # leave one pending so a judge can try approving
            store.run("UPDATE queue_items SET status='accepted',decided=? WHERE id=?", time.time(), i['id'])
        store.log(pid, 'Sample project loaded', src='Demo', status='Sample data')

    password = os.getenv('DEMO_PASSWORD')
    if password:
        user = store.one('SELECT id FROM users WHERE username=?', DEMO)
        hashed = generate_password_hash(password)
        if user:
            store.run('UPDATE users SET password=? WHERE id=?', hashed, user['id'])
        else:
            seed_demo(store.insert('users', username=DEMO, password=hashed, created=time.time()))

    @app.post('/api/demo/reset')
    @signed_in
    def reset_demo():
        if g.user['username'] != DEMO:
            abort(403, 'Only the demo account can be reset.')
        limit('demo-reset', 6, 60)
        seed_demo(g.user['id'])
        return jsonify(ok=True)

    return app

if __name__ == '__main__':
    create_app().run(host='127.0.0.1', port=int(os.getenv('PORT', 5000)))
