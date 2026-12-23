import os, sys, tempfile, unittest
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
import app as A

class T(unittest.TestCase):
    def setUp(self):
        self.db = os.path.join(tempfile.mkdtemp(), 't.db'); self.c = A.create_app(self.db).test_client()
    def test_evidence(self):
        self.assertTrue(A.evidence_ok('Online  Payment', 'need online payment.'))
        self.assertFalse(A.evidence_ok('pay', 'need payment'))
    def test_persist_and_conflict(self):
        p = self.c.post('/api/projects', json={'state': {'a': 1}}).get_json()
        u = f"/api/projects/{p['id']}"
        self.assertEqual(self.c.put(u, json={'state': {'a': 2}, 'version': 1}).status_code, 200)
        self.assertEqual(self.c.put(u, json={'state': {'a': 3}, 'version': 1}).status_code, 409)
        again = A.create_app(self.db).test_client().get('/api/projects/latest').get_json()
        self.assertEqual(again['project']['state'], {'a': 2})
    def test_fallback_and_lock(self):
        old = A.gemini
        try:
            def fail(p): raise TimeoutError
            A.gemini = fail
            self.assertEqual(self.c.post('/api/ai/analyse', json={'text': 'x'}).status_code, 503)
            A.gemini = lambda p: {'items': [{'quote': 'blog', 'status': 'confirmed'}]}
            r = self.c.post('/api/ai/analyse', json={'text': 'a shop'}).get_json()
            self.assertEqual(r['items'][0]['status'], 'needs review')
        finally: A.gemini = old
if __name__ == '__main__': unittest.main()
