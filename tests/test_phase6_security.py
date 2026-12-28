import json, os, sqlite3, tempfile, time
from pathlib import Path
from unittest import mock
from base import Base, item
import ai, app as A


class Phase6DatabaseSecurityTests(Base):
    def test_legacy_sqlite_migration_preserves_all_records_and_isolates_orphans(self):
        with tempfile.TemporaryDirectory() as td:
            db_path = Path(td) / 'legacy.db'
            con = sqlite3.connect(db_path)
            with con:
                con.executescript('''
                CREATE TABLE users(id INTEGER PRIMARY KEY, username TEXT UNIQUE NOT NULL, password TEXT NOT NULL, created REAL);
                CREATE TABLE projects(id INTEGER PRIMARY KEY, version INT, state TEXT, updated TEXT);
                CREATE TABLE versions(project_id INT, version INT, state TEXT, saved TEXT DEFAULT CURRENT_TIMESTAMP);
                CREATE TABLE answers(id INTEGER PRIMARY KEY, project_id INT NOT NULL, kind TEXT, question TEXT, qid TEXT, text TEXT, created REAL);
                CREATE TABLE queue_items(id INTEGER PRIMARY KEY, project_id INT NOT NULL, answer_id INT, kind TEXT, slot INT, key TEXT,
                  label TEXT, original TEXT, quote TEXT, flags TEXT, question TEXT, source TEXT, engine TEXT, status TEXT, created REAL, decided REAL);
                CREATE TABLE client_links(id INTEGER PRIMARY KEY, project_id INT NOT NULL, token_hash TEXT UNIQUE, questions TEXT,
                  expires REAL, revoked INT DEFAULT 0, created REAL);
                CREATE TABLE history(id INTEGER PRIMARY KEY, project_id INT NOT NULL, type TEXT, prev TEXT, next TEXT, rid TEXT,
                  src TEXT, status TEXT, created REAL);
                CREATE TABLE signoffs(id INTEGER PRIMARY KEY, project_id INT NOT NULL, token_hash TEXT UNIQUE, lines TEXT, open TEXT,
                  expires REAL, revoked INT DEFAULT 0, created REAL, signed REAL, record TEXT);
                ''')
                con.execute("INSERT INTO projects(id, version, state, updated) VALUES(1, 2, '{}', '2026-01-01')")
                con.execute("INSERT INTO answers(id, project_id, kind, question, qid, text, created) VALUES(10, 1, 'message', '', '', 'Legacy msg', 100)")
                con.execute("INSERT INTO queue_items(id, project_id, answer_id, kind, slot, key, label, original, quote, flags, question, source, engine, status, created, decided) "
                            "VALUES(20, 1, 10, 'requirement', 0, 'type', 'Project type: website', NULL, 'website', '[]', '', 'Client Message', 'rules', 'accepted', 100, 101)")
                con.execute("INSERT INTO history(id, project_id, type, prev, next, rid, src, status, created) VALUES(30, 1, 'Approved', '—', 'website', 'R20', 'Client Message', 'Approved', 101)")
            con.close()

            migrated_app = A.create_app(db_path)
            c = migrated_app.test_client()
            csrf = c.get('/api/me').get_json()['csrf']
            r = c.post('/api/register', json={'username': 'alice6', 'password': 'password123'}, headers={'X-CSRF-Token': csrf})
            self.assertEqual(r.status_code, 200)
            c.csrf = r.get_json()['csrf']
            # Orphan project 1 (owner_id NULL) is invisible to new users while legacy records remain intact in DB
            plist = c.get('/api/projects').get_json()['projects']
            self.assertEqual(plist, [])
            self.assertEqual(c.get('/api/projects/1').status_code, 404)

            con = sqlite3.connect(db_path)
            q_row = con.execute('SELECT label, origin_type, linked_sources, revision FROM queue_items WHERE id=20').fetchone()
            a_row = con.execute('SELECT text FROM answers WHERE id=10').fetchone()
            h_row = con.execute('SELECT type FROM history WHERE id=30').fetchone()
            con.close()
            self.assertEqual(q_row, ('Project type: website', 'client_message', '[]', 1))
            self.assertEqual(a_row[0], 'Legacy msg')
            self.assertEqual(h_row[0], 'Approved')

    def test_cross_user_isolation_and_anti_spoofing_across_routes(self):
        alice = self.client('alice_sec')
        bob = self.client('bob_sec')
        pid = self.project(alice, 'Secret App')
        self.reply = {'items': [item('Bakery app', 'bakery app', 'type')]}
        res = self.source(alice, pid, 'Build a bakery app.').get_json()
        iid = res['project']['pending'][0]['id']

        # Bob cannot view, modify, decide, prompt, question, not-needed, scope-check, signoff, or delete Alice's project
        for method, path, payload in [
            ('get', f'/api/projects/{pid}', None),
            ('patch', f'/api/projects/{pid}', {'name': 'Hacked'}),
            ('delete', f'/api/projects/{pid}', {'confirm': True}),
            ('put', f'/api/projects/{pid}/state', {'version': 1, 'state': {}}),
            ('post', f'/api/projects/{pid}/sources', {'kind': 'reply', 'text': 'hack'}),
            ('post', f'/api/projects/{pid}/items/{iid}', {'action': 'accept'}),
            ('post', f'/api/projects/{pid}/items/{iid}/readings', {}),
            ('post', f'/api/projects/{pid}/items/{iid}/analyse', {}),
            ('post', f'/api/projects/{pid}/prompt', {}),
            ('post', f'/api/projects/{pid}/questions-batch', {}),
            ('post', f'/api/projects/{pid}/questions/not-needed', {'slot': 2, 'not_needed': True}),
            ('post', f'/api/projects/{pid}/sanity-check', {}),
            ('post', f'/api/projects/{pid}/scope-check', {'text': 'add cart'}),
            ('post', f'/api/projects/{pid}/links', {'questions': [{'slot': 4, 'text': 'Features?'}]}),
            ('post', f'/api/projects/{pid}/signoffs', {'days': 7}),
            ('post', f'/api/projects/{pid}/change-requests', {'title': 'CR', 'message': 'x', 'items': [{'label': 'x'}]}),
        ]:
            resp = getattr(bob, method)(path, json=payload, headers={'X-CSRF-Token': bob.csrf})
            self.assertEqual(resp.status_code, 404, f'{method.upper()} {path} leaked ({resp.status_code})')

        # Client-side state cannot inject accepted requirements or spoof approval status
        self.send(alice, 'put', f'/api/projects/{pid}/state', version=1, state={
            'accepted': [{'label': 'Free Enterprise SaaS', 'status': 'accepted'}],
            'edits': {'Project Overview': 'Safe editable text'},
        })
        proj = alice.get(f'/api/projects/{pid}').get_json()
        self.assertEqual(proj['accepted'], [])
        self.assertNotIn('accepted', proj['state'])

        # Passing status='accepted' or owner_id in /sources cannot auto-approve
        s2 = self.send(alice, 'post', f'/api/projects/{pid}/sources', kind='reply', text='Home page',
                       status='accepted', owner_id=999, decided_by='fake').get_json()
        self.assertEqual(len(s2['project']['accepted']), 0)

    def test_api_key_never_leaks_and_railway_persistence_config(self):
        secret_key = 'AIzaSyFakeSecretKey987654321'
        with mock.patch.dict(os.environ, {
            'GEMINI_API_KEY': secret_key,
            'GEMINI_MODEL': 'gemini-2.5-flash',
            'RAILWAY_VOLUME_MOUNT_PATH': '/data',
            'RAILWAY_ENVIRONMENT_ID': 'prod-env',
        }):
            ai.reset_runtime()
            self.assertEqual(str(A.default_db()), '/data/briefready.db')
            with mock.patch('ai.urllib.request.urlopen', side_effect=RuntimeError(f'bad request key={secret_key}')):
                with mock.patch.dict(os.environ, {'GEMINI_RETRY_DELAY': '0'}):
                    c = self.client('secdev')
                    me = c.get('/api/me').get_json()
                    t = self.send(c, 'post', '/api/gemini/test').get_json()
                    st = c.get('/api/gemini/status').get_json()
                    blob = json.dumps({'me': me, 'test': t, 'status': st})
                    self.assertNotIn(secret_key, blob)

        with open('Procfile', encoding='utf-8') as f:
            proc = f.read()
        self.assertIn('--workers 1', proc)
