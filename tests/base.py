import os, sys, tempfile, time, unittest
from unittest import mock
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
import ai, app as A, checks


class Base(unittest.TestCase):
    """Fresh database per test. Gemini is always a stand-in: no test uses the network."""
    def setUp(self):
        env = {'GEMINI_API_KEY': 'test', 'GEMINI_MODEL': 'test', 'DEMO_PASSWORD': '', 'SECRET_KEY': 'test'}
        patch = mock.patch.dict(os.environ, env)
        patch.start()
        self.addCleanup(patch.stop)
        self.calls = []
        self.reply = {'items': []}
        def fake(instruction, data):
            self.calls.append((instruction, data))
            if isinstance(self.reply, Exception):
                raise self.reply
            return self.reply
        gem = mock.patch.object(ai, 'call', fake)
        gem.start()
        self.addCleanup(gem.stop)
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.app = A.create_app(os.path.join(self.tmp.name, 't.db'))

    def client(self, name=None):
        c = self.app.test_client()
        c.csrf = c.get('/api/me').get_json()['csrf']
        if name:
            r = self.send(c, 'post', '/api/register', username=name, password='password123')
            self.assertEqual(r.status_code, 200, r.get_json())
            c.csrf = r.get_json()['csrf']
        return c

    def send(self, c, method, url, **body):
        return getattr(c, method)(url, json=body, headers={'X-CSRF-Token': c.csrf})

    def project(self, c, name='P'):
        return self.send(c, 'post', '/api/projects', name=name).get_json()['id']

    def source(self, c, pid, text, kind='message', **extra):
        return self.send(c, 'post', f'/api/projects/{pid}/sources', kind=kind, text=text, **extra)

    def decide(self, c, pid, iid, action='accept', **extra):
        return self.send(c, 'post', f'/api/projects/{pid}/items/{iid}', action=action, **extra)

    def prompt(self, c, pid):
        return self.send(c, 'post', f'/api/projects/{pid}/prompt').get_json()['prompt']


def item(value, quote, category='features', kind='requirement', **extra):
    return dict(kind=kind, category=category, value=value, quote=quote, **extra)
