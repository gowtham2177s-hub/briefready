"""SQLite access. Every query is parameterized."""
import json, sqlite3, time

SCHEMA = '''
CREATE TABLE IF NOT EXISTS users(id INTEGER PRIMARY KEY, username TEXT UNIQUE NOT NULL, password TEXT NOT NULL, created REAL);
CREATE TABLE IF NOT EXISTS projects(id INTEGER PRIMARY KEY, version INT, state TEXT, updated TEXT);
CREATE TABLE IF NOT EXISTS versions(project_id INT, version INT, state TEXT, saved TEXT DEFAULT CURRENT_TIMESTAMP);
CREATE TABLE IF NOT EXISTS answers(id INTEGER PRIMARY KEY, project_id INT NOT NULL, kind TEXT, question TEXT, qid TEXT, text TEXT, created REAL);
CREATE TABLE IF NOT EXISTS queue_items(id INTEGER PRIMARY KEY, project_id INT NOT NULL, answer_id INT, kind TEXT, slot INT, key TEXT,
  label TEXT, original TEXT, quote TEXT, flags TEXT, question TEXT, source TEXT, engine TEXT, status TEXT, created REAL, decided REAL);
CREATE TABLE IF NOT EXISTS client_links(id INTEGER PRIMARY KEY, project_id INT NOT NULL, token_hash TEXT UNIQUE, questions TEXT,
  expires REAL, revoked INT DEFAULT 0, created REAL);
CREATE TABLE IF NOT EXISTS history(id INTEGER PRIMARY KEY, project_id INT NOT NULL, type TEXT, prev TEXT, next TEXT, rid TEXT,
  src TEXT, status TEXT, created REAL);
CREATE TABLE IF NOT EXISTS signoffs(id INTEGER PRIMARY KEY, project_id INT NOT NULL, token_hash TEXT UNIQUE, lines TEXT, open TEXT,
  expires REAL, revoked INT DEFAULT 0, created REAL, signed REAL, record TEXT);
CREATE TABLE IF NOT EXISTS change_requests(id INTEGER PRIMARY KEY, project_id INT NOT NULL, token_hash TEXT UNIQUE,
  title TEXT, message TEXT, baseline TEXT, items_json TEXT, delta_hours REAL DEFAULT 0, delta_cost REAL DEFAULT 0,
  currency TEXT DEFAULT '$', expires REAL, revoked INT DEFAULT 0, created REAL, decided REAL, decision TEXT,
  signer_name TEXT, comment TEXT);
'''

class Store:
    def __init__(self, path):
        self.path = str(path)
        con = sqlite3.connect(self.path)
        with con:
            con.executescript(SCHEMA)
            have = {r[1] for r in con.execute('PRAGMA table_info(projects)')}
            # Upgrade the earlier single-user table. Old rows keep owner_id NULL and are visible to nobody.
            for column in ('owner_id INT', 'name TEXT', 'ai_cache TEXT'):
                if column.split()[0] not in have:
                    con.execute('ALTER TABLE projects ADD COLUMN ' + column)
            u_have = {r[1] for r in con.execute('PRAGMA table_info(users)')}
            for column in ('first_name TEXT', 'last_name TEXT', 'age INT', 'dob TEXT', 'address TEXT', 'email TEXT'):
                if column.split()[0] not in u_have:
                    con.execute('ALTER TABLE users ADD COLUMN ' + column)
            for table, column in (
                ('projects', 'not_needed_slots TEXT'),
                ('answers', 'contributor TEXT'),
                ('answers', 'entry_role TEXT'),
                ('queue_items', 'decided_by TEXT'),
                ('queue_items', 'ref TEXT'),
                ('queue_items', 'note TEXT'),
                ('queue_items', 'origin_type TEXT'),
                ('queue_items', 'contributor TEXT'),
                ('queue_items', 'linked_sources TEXT'),
                ('queue_items', 'revision INT'),
                ('queue_items', 'supersedes_id INT'),
                ('queue_items', 'priority TEXT'),
            ):
                if column.split()[0] not in {r[1] for r in con.execute(f'PRAGMA table_info({table})')}:
                    con.execute(f'ALTER TABLE {table} ADD COLUMN {column}')
            con.execute("UPDATE queue_items SET origin_type='client_message' WHERE origin_type IS NULL AND source='Client Message'")
            con.execute("UPDATE queue_items SET origin_type='developer_entry' WHERE origin_type IS NULL AND source IN ('Interview Answer','Developer Entry')")
            con.execute("UPDATE queue_items SET origin_type='client_answer' WHERE origin_type IS NULL AND source IN ('Client Link Answer','Reply Merge','Change Request','Sign-off')")
            con.execute("UPDATE queue_items SET origin_type='client_message' WHERE origin_type IS NULL")
            con.execute("UPDATE queue_items SET linked_sources='[]' WHERE linked_sources IS NULL")
            con.execute("UPDATE queue_items SET revision=1 WHERE revision IS NULL")
            con.execute("UPDATE projects SET not_needed_slots='[]' WHERE not_needed_slots IS NULL")
        con.close()

    def _do(self, sql, args, fetch):
        con = sqlite3.connect(self.path, timeout=15)
        con.row_factory = sqlite3.Row
        try:
            with con:
                cur = con.execute(sql, args)
                return [dict(r) for r in cur.fetchall()] if fetch else (cur.lastrowid, cur.rowcount)
        finally:
            con.close()

    def all(self, sql, *args):
        return self._do(sql, args, True)

    def one(self, sql, *args):
        rows = self.all(sql, *args)
        return rows[0] if rows else None

    def insert(self, table, **values):
        # table and column names come from our own code, never from a request
        cols = ','.join(values)
        return self._do(f'INSERT INTO {table}({cols}) VALUES({",".join("?" * len(values))})', tuple(values.values()), False)[0]

    def run(self, sql, *args):
        return self._do(sql, args, False)[1]

    def log(self, pid, type_, prev='—', next_='—', rid='—', src='—', status='—'):
        self.insert('history', project_id=pid, type=type_, prev=prev, next=next_, rid=rid, src=src, status=status, created=time.time())

    def items(self, pid, *statuses):
        marks = ','.join('?' * len(statuses))
        rows = self.all(f'SELECT * FROM queue_items WHERE project_id=? AND status IN ({marks}) ORDER BY id', pid, *statuses)
        for r in rows:
            r['flags'] = json.loads(r['flags'])
            r['linked_sources'] = json.loads(r.get('linked_sources') or '[]')
        return rows

    def delete_project(self, pid):
        for table in ('answers', 'queue_items', 'client_links', 'history', 'versions', 'signoffs', 'change_requests'):
            self.run(f'DELETE FROM {table} WHERE project_id=?', pid)
        self.run('DELETE FROM projects WHERE id=?', pid)
