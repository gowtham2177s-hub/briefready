import json, time
from unittest import mock
from base import Base, item


class SignOff(Base):
    def setup_one(self):
        c = self.client('owner')
        pid = self.project(c)
        self.reply = {'items': [item('contact form', 'contact form')]}
        self.source(c, pid, 'A modern site with a contact form, quickly.')
        items = c.get(f'/api/projects/{pid}').get_json()['pending']
        for i in items:
            self.decide(c, pid, i['id'])
        r = self.send(c, 'post', f'/api/projects/{pid}/signoffs')
        return c, pid, '/api/c' + r.get_json()['path'].replace('/s/', '/s/')

    def view(self, c, pid):
        return c.get(f'/api/projects/{pid}').get_json()

    def answer(self, url, ok=True):
        n = len(self.app.test_client().get(url).get_json()['lines'])
        return self.app.test_client().post(url, json={'answers': [{'ok': ok, 'comment': '<b>x</b>'}] * n})

    def test_single_submission(self):
        _, _, url = self.setup_one()
        self.assertEqual(self.answer(url).status_code, 200)
        self.assertEqual(self.answer(url).status_code, 409)

    def test_expiry(self):
        _, _, url = self.setup_one()
        with mock.patch('time.time', return_value=time.time() + 8 * 86400):
            self.assertEqual(self.app.test_client().get(url).status_code, 404)
            self.assertEqual(self.app.test_client().post(url, json={}).status_code, 404)

    def test_revocation(self):
        c, pid, url = self.setup_one()
        self.send(c, 'delete', f'/api/projects/{pid}/signoffs/{self.view(c, pid)["signoffs"][0]["id"]}')
        self.assertEqual(self.app.test_client().get(url).status_code, 404)

    def test_no_returns_to_queue_and_nothing_is_auto_approved(self):
        c, pid, url = self.setup_one()
        self.answer(url, ok=False)
        v = self.view(c, pid)
        self.assertEqual([i for i in v['accepted'] if i['cls'] == 'C'], [])
        self.assertIn('Client said No', v['pending'][0]['note'])

    def test_locked_copy_survives_later_edits(self):
        c, pid, url = self.setup_one()
        self.answer(url)
        before = self.view(c, pid)['signoffs'][0]['record']
        self.reply = {'items': [item('blog', 'blog')]}
        self.source(c, pid, 'Add a blog', kind='reply')
        for i in self.view(c, pid)['pending']:
            self.decide(c, pid, i['id'])
        v = self.view(c, pid)
        self.assertEqual(v['signoffs'][0]['record'], before)
        self.assertTrue(any('blog' in x['now'] for x in v['changes']))

    def test_isolation_and_shared_items_only(self):
        c, pid, url = self.setup_one()
        other = self.client('other')
        self.assertEqual(self.send(other, 'post', f'/api/projects/{pid}/signoffs').status_code, 404)
        mine = self.project(other)
        sid = self.view(c, pid)['signoffs'][0]['id']
        self.assertEqual(self.send(other, 'delete', f'/api/projects/{mine}/signoffs/{sid}').status_code, 404)
        self.assertEqual(set(self.app.test_client().get(url).get_json()), {'project', 'signed', 'lines', 'open'})

    def test_choices_wait_for_approval_and_have_a_trail(self):
        c, pid, _ = self.setup_one()
        self.reply = {'items': []}
        r = self.send(c, 'post', f'/api/projects/{pid}/links',
                      questions=[{'slot': 5, 'text': 'Style?'}, {'slot': 14, 'text': 'When?'}])
        url = '/api' + r.get_json()['path']
        anon = self.app.test_client()
        self.assertEqual(anon.get(url).get_json()['types'], ['design', 'time'])
        self.assertEqual(anon.post(url, json={'answers': ['modern', 'quick']}).status_code, 400)
        self.assertEqual(anon.post(url, json={'answers': [{'choice': 'Bold'}, {'amount': 3, 'unit': 'weeks'}]}).status_code, 200)
        v = self.view(c, pid)
        self.assertNotIn('Bold', self.prompt(c, pid))
        for i in v['pending']:
            self.decide(c, pid, i['id'])
        out = self.send(c, 'post', f'/api/projects/{pid}/prompt').get_json()
        self.assertIn('Bold style (client’s selection)', out['prompt'])
        self.assertNotIn('Approved by', out['prompt'])
        self.assertNotIn('Vague term', out['prompt'])
        self.assertTrue(all(t['by'] == 'owner' for t in out['trail']))

    def test_email_username_and_mistakes_do_not_lock_out(self):
        c = self.client()
        for _ in range(8):
            self.assertEqual(self.send(c, 'post', '/api/register', username='a b', password='password123').status_code, 400)
        self.assertEqual(self.send(c, 'post', '/api/register', username='asha@gmail.com', password='password123').status_code, 200)

    def test_signer_details_and_receipt_recorded(self):
        c, pid, url = self.setup_one()
        n = len(self.app.test_client().get(url).get_json()['lines'])
        r = self.app.test_client().post(url, json={'signer_name': 'Alex', 'signer_email': 'alex@test.com',
                                                   'answers': [{'ok': True, 'comment': ''}] * n})
        self.assertEqual(r.status_code, 200)
        rec = r.get_json()['record']
        self.assertEqual((rec['signer_name'], rec['signer_email']), ('Alex', 'alex@test.com'))
        self.assertEqual(self.view(c, pid)['signoffs'][0]['record']['signer_name'], 'Alex')
