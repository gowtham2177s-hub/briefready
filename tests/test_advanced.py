import io, os, time
from unittest import mock
import ai, checks
from base import Base, item


class AdvancedFeatures(Base):
    def test_multimodal_upload_image_audio_and_scanned_pdf(self):
        c = self.client('asha')
        with mock.patch.object(ai, 'call_media', return_value={'text': 'Build a bakery site with menu page'}):
            for fname in ('wireframe.png', 'voice.mp3', 'scanned.pdf'):
                r = c.post('/api/extract-file', data={'file': (io.BytesIO(b'%PDF-fake-bytes'), fname)},
                           headers={'X-CSRF-Token': c.csrf}, content_type='multipart/form-data')
                self.assertEqual((r.status_code, r.get_json()['text']), (200, 'Build a bakery site with menu page'))

        with mock.patch.dict(os.environ, {'GEMINI_API_KEY': '', 'GEMINI_MODEL': ''}):
            r_no = c.post('/api/extract-file', data={'file': (io.BytesIO(b'pngbytes'), 'shot.png')},
                          headers={'X-CSRF-Token': c.csrf}, content_type='multipart/form-data')
            self.assertEqual(r_no.status_code, 400)

    def test_mixed_language_vague_words(self):
        found = checks.missed_vague([], 'Website jaldi chahiye and sasta hona chahiye')
        self.assertEqual({f['quote'] for f in found}, {'jaldi', 'sasta'})
        self.assertEqual({f['slot'] for f in found}, {13, 14})

    def test_cross_requirement_feasibility_and_sanity_check(self):
        c = self.client('asha')
        pid = self.project(c, 'GamerHub')
        self.reply = {'items': [
            item('login', 'do not add login', 'authentication', excluded=True),
            item('user profiles', 'user profiles', 'roles'),
            item('shopping cart', 'shopping cart', 'features'),
            item('online payment', 'online payment', 'integrations'),
            item('within 5 days', 'within 5 days', 'timeline'),
        ]}
        self.source(c, pid, 'Website with user profiles, shopping cart, online payment within 5 days, do not add login.')
        for i in c.get(f'/api/projects/{pid}').get_json()['pending']:
            self.decide(c, pid, i['id'])

        v = c.get(f'/api/projects/{pid}').get_json()
        titles = [a['title'] for a in v['alerts']]
        self.assertTrue(any('Account logic conflict' in t for t in titles))
        self.assertTrue(any('Timeline feasibility risk' in t for t in titles))

        accepted_ids = [i['id'] for i in v['accepted']]
        self.reply = {'alerts': [
            {'severity': 'medium', 'title': 'Custom AI check', 'why': 'Needs review', 'action': 'Clarify', 'ids': [accepted_ids[0]]},
            {'severity': 'high', 'title': 'Fake hallucinated check', 'why': 'Bad', 'action': 'None', 'ids': [999999]},
        ]}
        r = self.send(c, 'post', f'/api/projects/{pid}/sanity-check').get_json()
        self.assertTrue(any(a['title'] == 'Custom AI check' for a in r['alerts']))
        self.assertFalse(any(a['title'] == 'Fake hallucinated check' for a in r['alerts']))

    def test_possible_readings_and_client_answer_analyse(self):
        c = self.client('asha')
        pid = self.project(c, 'Studio')
        self.reply = {'items': []}
        p = self.source(c, pid, 'Need a modern site').get_json()['project']
        iid = p['pending'][0]['id']

        self.reply = {'readings': [{'title': 'Clean Minimal', 'meaning': 'Simple layout', 'hours_hint': '10 hrs'}]}
        r = self.send(c, 'post', f'/api/projects/{pid}/items/{iid}/readings').get_json()
        self.assertEqual((r['engine'], r['readings'][0]['title']), ('gemini', 'Clean Minimal'))

        self.reply = RuntimeError('down')
        r_fb = self.send(c, 'post', f'/api/projects/{pid}/items/{iid}/readings').get_json()
        self.assertEqual(r_fb['engine'], 'rules')
        self.assertGreaterEqual(len(r_fb['readings']), 2)

        # Client link answer queued raw, then owner triggers Gemini analysis on it
        lr = self.send(c, 'post', f'/api/projects/{pid}/links', questions=[{'slot': 4, 'text': 'Features?'}])
        anon = self.app.test_client()
        anon.post('/api' + lr.get_json()['path'], json={'answers': ['Add blog and newsletter']})
        link_iid = c.get(f'/api/projects/{pid}').get_json()['pending'][-1]['id']
        self.reply = {'items': [item('blog', 'blog'), item('newsletter', 'newsletter')]}
        res = self.send(c, 'post', f'/api/projects/{pid}/items/{link_iid}/analyse').get_json()
        self.assertEqual(res['added'], 2)

    def test_scope_guard_and_change_request_lifecycle(self):
        c = self.client('asha')
        pid = self.project(c, 'Shop')
        self.send(c, 'put', f'/api/projects/{pid}/state', version=1, state={'est': {'currency': '$', 'rate': 50}})
        self.reply = {'items': [item('contact form', 'contact form')]}
        self.source(c, pid, 'Website with a contact form')
        for i in c.get(f'/api/projects/{pid}').get_json()['pending']:
            self.decide(c, pid, i['id'])

        # Lock baseline with sign-off
        sr = self.send(c, 'post', f'/api/projects/{pid}/signoffs')
        s_url = '/api/c' + sr.get_json()['path']
        anon = self.app.test_client()
        anon.post(s_url, json={'answers': [{'ok': True, 'comment': ''}]})

        # Mid-project scope check
        self.reply = {'items': [item('contact form', 'contact form'), item('live chat', 'live chat')]}
        sc = self.send(c, 'post', f'/api/projects/{pid}/scope-check',
                       text='Keep contact form and also add live chat').get_json()
        self.assertEqual(sc['baseline_type'], 'signed_off')
        self.assertEqual(len(sc['in_scope']), 1)
        self.assertEqual(len(sc['out_of_scope']), 1)
        self.assertEqual((sc['total_hours'], sc['total_cost']), (6, 300.0))

        # Create Change Request link and verify client approval + replay protection
        cr_r = self.send(c, 'post', f'/api/projects/{pid}/change-requests',
                         title='Add Live Chat', message='Please add live chat', items=sc['out_of_scope'])
        self.assertEqual(cr_r.status_code, 201)
        cr_api = '/api/c' + cr_r.get_json()['path']
        self.assertEqual(anon.get(cr_api).get_json()['delta_cost'], 300.0)
        self.assertEqual(anon.post(cr_api, json={'decision': 'approved', 'signer_name': 'Sam'}).status_code, 200)
        self.assertEqual(anon.post(cr_api, json={'decision': 'declined'}).status_code, 409)

        proj = c.get(f'/api/projects/{pid}').get_json()
        self.assertEqual(proj['change_requests'][0]['decision'], 'approved')
        self.assertTrue(any(i['src'] == 'Change Request' for i in proj['pending']))

        # Expiry & isolation checks on a second CR
        cr2 = self.send(c, 'post', f'/api/projects/{pid}/change-requests',
                        title='Dark Mode', message='Add dark mode', items=sc['out_of_scope'], days=1).get_json()
        other = self.client('ben')
        self.assertEqual(self.send(other, 'delete', f'/api/projects/{pid}/change-requests/{cr2["project"]["change_requests"][0]["id"]}').status_code, 404)
        with mock.patch('app.time.time', return_value=time.time() + 2 * 86400):
            self.assertEqual(anon.get('/api/c' + cr2['path']).status_code, 404)

    def test_prompt_includes_structured_task_pack(self):
        c = self.client('asha')
        pid = self.project(c, 'Tasks')
        self.reply = {'items': [item('blog', 'blog'), item('login', 'no login', 'authentication', excluded=True)]}
        self.source(c, pid, 'Site with blog, no login')
        for i in c.get(f'/api/projects/{pid}').get_json()['pending']:
            self.decide(c, pid, i['id'])
        out = self.send(c, 'post', f'/api/projects/{pid}/prompt').get_json()
        self.assertEqual(len(out['tasks']), 2)
        self.assertTrue(any('Implement: blog' in t['title'] for t in out['tasks']))
        self.assertTrue(any('Verify exclusion: login' in t['title'] for t in out['tasks']))
