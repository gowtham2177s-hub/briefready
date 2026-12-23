import json, os, re, sqlite3, urllib.request
from pathlib import Path
from flask import Flask, jsonify, request

ROOT = Path(__file__).parent
if (ROOT/'.env').exists():
    for line in (ROOT/'.env').read_text(encoding='utf-8-sig').splitlines():
        if '=' in line and not line.startswith('#'):
            k, v = line.split('=', 1); os.environ.setdefault(k.strip(), v.strip())

def norm(s): return ' '.join(str(s).lower().split())

def evidence_ok(quote, text):
    """True only if the quote appears in the client's text on word boundaries."""
    q = norm(quote)
    return bool(q) and re.search(r'(?<!\w)' + re.escape(q) + r'(?!\w)', norm(text)) is not None

def gemini(prompt):
    key, model = os.getenv('GEMINI_API_KEY'), os.getenv('GEMINI_MODEL')
    if not key or not model: raise RuntimeError('Gemini is not configured in .env')
    req = urllib.request.Request(
        f'https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent',
        json.dumps({'contents': [{'parts': [{'text': prompt}]}],
                    'generationConfig': {'responseMimeType': 'application/json'}}).encode(),
        {'Content-Type': 'application/json', 'x-goog-api-key': key})
    with urllib.request.urlopen(req, timeout=40) as r:
        return json.loads(json.load(r)['candidates'][0]['content']['parts'][0]['text'])

def create_app(db=ROOT/'briefready.db'):
    app = Flask(__name__, static_folder='static')
    def run(sql, args=()):
        con = sqlite3.connect(db)
        try:
            with con:
                cur = con.execute(sql, args); return cur.fetchall(), cur.lastrowid, cur.rowcount
        finally: con.close()
    run('CREATE TABLE IF NOT EXISTS projects(id INTEGER PRIMARY KEY, version INT, state TEXT, updated TEXT)')
    run('CREATE TABLE IF NOT EXISTS versions(project_id INT, version INT, state TEXT, saved TEXT DEFAULT CURRENT_TIMESTAMP)')
    def body():
        d = request.get_json(silent=True); return d if isinstance(d, dict) else {}

    @app.get('/')
    def home(): return app.send_static_file('index.html')

    @app.get('/api/health')
    def health(): return jsonify(ok=True, gemini=bool(os.getenv('GEMINI_API_KEY') and os.getenv('GEMINI_MODEL')))

    @app.get('/api/projects/latest')
    def latest():
        rows = run('SELECT id,version,state FROM projects ORDER BY updated DESC, id DESC LIMIT 1')[0]
        if not rows: return jsonify(project=None)
        i, v, s = rows[0]; return jsonify(project={'id': i, 'version': v, 'state': json.loads(s)})

    @app.post('/api/projects')
    def create():
        s = body().get('state')
        if not isinstance(s, dict): return jsonify(error='state required'), 400
        j = json.dumps(s)
        pid = run("INSERT INTO projects(version,state,updated) VALUES(1,?,strftime('%Y-%m-%d %H:%M:%f','now'))", (j,))[1]
        run('INSERT INTO versions(project_id,version,state) VALUES(?,1,?)', (pid, j))
        return jsonify(id=pid, version=1), 201

    @app.put('/api/projects/<int:pid>')
    def save(pid):
        d = body(); s, v = d.get('state'), d.get('version')
        if not isinstance(s, dict) or not isinstance(v, int): return jsonify(error='state and version required'), 400
        j = json.dumps(s)
        n = run("UPDATE projects SET version=version+1,state=?,updated=strftime('%Y-%m-%d %H:%M:%f','now') WHERE id=? AND version=?", (j, pid, v))[2]
        if not n: return jsonify(error='Changed elsewhere. Reload the page.'), 409
        run('INSERT INTO versions(project_id,version,state) VALUES(?,?,?)', (pid, v+1, j))
        return jsonify(id=pid, version=v+1)

    @app.post('/api/ai/<mode>')
    def ai(mode):
        d = body(); text = str(d.get('text', ''))[:8000]
        if mode not in ('analyse', 'question') or not text.strip(): return jsonify(error='text required'), 400
        try:
            if mode == 'analyse':
                out = gemini('Extract requirements from the client message. Never invent. Return JSON {"items":[{"description":"","quote":"exact words from message","status":"confirmed|unclear|missing|suggestion|contradiction"}]}\nMessage:\n' + text)
                items = [i for i in out['items'] if isinstance(i, dict)]
                for i in items:
                    i['supported'] = evidence_ok(i.get('quote', ''), text)
                    if i.get('status') == 'confirmed' and not i['supported']: i['status'] = 'needs review'
                return jsonify(items=items)
            out = gemini('Ask the single most important unanswered question about this software project. Do not repeat answered ones. Return JSON {"question":"","why":"","priority":"P1|P2|P3|P4","options":["","","",""]}\nContext:\n' + text)
            if not out.get('question') or len(out.get('options', [])) != 4: raise ValueError('bad model output')
            return jsonify(out)
        except Exception as e:
            app.logger.warning('Gemini failed: %s', type(e).__name__)
            return jsonify(error='Gemini unavailable. The built-in rules still work; you can retry.', fallback=True), 503
    return app

if __name__ == '__main__':
    create_app().run(host='127.0.0.1', port=5000)
