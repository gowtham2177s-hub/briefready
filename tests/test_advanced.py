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

    def test_profile_registration_email_login_and_me_profile(self):
        c = self.app.test_client()
        c.csrf = c.get('/api/me').get_json()['csrf']
        # Missing profile fields rejected when require_profile=True
        bad = self.send(c, 'post', '/api/register', require_profile=True, username='alice1', password='password123')
        self.assertEqual(bad.status_code, 400)
        # Complete Google/Facebook style registration succeeds and returns profile
        ok = self.send(c, 'post', '/api/register', require_profile=True,
                       first_name='Alice', last_name='Sharma', age='24', dob='2002-05-10',
                       address='12 MG Road, Bengaluru', email='alice@example.com',
                       username='alicesharma', password='password123')
        self.assertEqual(ok.status_code, 200)
        me = c.get('/api/me').get_json()
        self.assertEqual(me['user'], 'alicesharma')
        self.assertEqual(me['profile']['first_name'], 'Alice')
        self.assertEqual(me['profile']['last_name'], 'Sharma')
        self.assertEqual(me['profile']['age'], 24)
        self.assertEqual(me['profile']['email'], 'alice@example.com')
        # Logout then log in using email address instead of username
        self.send(c, 'post', '/api/logout')
        c.csrf = c.get('/api/me').get_json()['csrf']
        login_res = self.send(c, 'post', '/api/login', username='alice@example.com', password='password123')
        self.assertEqual(login_res.status_code, 200)
        self.assertEqual(c.get('/api/me').get_json()['user'], 'alicesharma')

    def test_accepted_edit_repeats_exact_date_and_history(self):
        c = self.client('asha')
        pid = self.project(c, 'Portfolio')
        self.reply = {
            'items': [
                item('color', 'blue and white colour scheme', 'design'),
                item('deadline', 'next week', 'timeline'),
            ]
        }
        self.source(c, pid, 'Use a blue and white colour scheme and finish next week.')
        pending = c.get(f'/api/projects/{pid}').get_json()['pending']
        for p in pending:
            self.decide(c, pid, p['id'])
        proj = c.get(f'/api/projects/{pid}').get_json()
        dl = next(i for i in proj['accepted'] if i['slot'] == 14)
        self.assertTrue(dl['needs_exact_date'])
        # Propose edits on approved items: material edits preserve original until reapproved
        col = next(i for i in proj['accepted'] if i['slot'] == 5)
        self.send(c, 'post', f'/api/projects/{pid}/items/{col["id"]}', action='edit',
                  label='Design Preferences: blue and white colour scheme')
        self.send(c, 'post', f'/api/projects/{pid}/items/{dl["id"]}', action='edit',
                  label='Deadline and Timeline: by 2026-08-15')
        mid = c.get(f'/api/projects/{pid}').get_json()
        self.assertEqual(len(mid['pending']), 2)
        for p_rev in mid['pending']:
            self.decide(c, pid, p_rev['id'], 'accept')
        after = c.get(f'/api/projects/{pid}').get_json()
        col_after = next(i for i in after['accepted'] if i['slot'] == 5)
        dl_after = next(i for i in after['accepted'] if i['slot'] == 14)
        self.assertEqual(col_after['label'], 'Design Preferences: blue and white')
        self.assertEqual(col_after['quote'], 'blue and white colour scheme')
        self.assertFalse(dl_after['needs_exact_date'])
        self.assertTrue(len(dl_after['revisions']) >= 1)
        self.assertTrue(any(h['type'] == 'Previous revision superseded' for h in after['history']))

    def test_smart_questions_filtering_priorities_and_rule_fallback(self):
        c = self.client('asha')
        pid = self.project(c, 'Portfolio')
        self.reply = {
            'items': [
                item('type', 'portfolio website', 'type'),
                item('Home page', 'Home', 'pages'),
            ]
        }
        self.source(c, pid, 'Create a portfolio website with Home page.')
        for p in c.get(f'/api/projects/{pid}').get_json()['pending']:
            self.decide(c, pid, p['id'])
        # Mock Gemini batch output containing:
        # 1) valid missing objective question, 2) settled 'type' question (drop), 3) assumed Stripe question (drop)
        self.reply = {
            'questions': [
                {'question': 'What is the main purpose of your portfolio and what should visitors do?', 'why': 'Clarifies goals', 'category': 'objective'},
                {'question': 'What kind of website are you building?', 'why': 'Type', 'category': 'type'},
                {'question': 'Will you connect Stripe payments for checkout?', 'why': 'Payments', 'category': 'integrations'},
            ]
        }
        with mock.patch('app.ai.configured', return_value=True):
            out = self.send(c, 'post', f'/api/projects/{pid}/questions-batch').get_json()
        qs = out['questions']
        self.assertTrue(any('main purpose' in q['question'] and q['source_mode'] == 'Gemini AI' for q in qs))
        self.assertFalse(any('kind of website' in q['question'].lower() for q in qs))
        self.assertFalse(any('stripe' in q['question'].lower() for q in qs))
        self.assertTrue(all(q['priority'] in ('P1', 'P2', 'P3') for q in qs))
        # When Gemini fails / unconfigured, Rule Mode fallback runs cleanly
        with mock.patch('app.ai.configured', return_value=False):
            rules_out = self.send(c, 'post', f'/api/projects/{pid}/questions-batch').get_json()
        self.assertEqual(rules_out['mode'], 'rules')
        self.assertTrue(len(rules_out['questions']) >= 3)
        self.assertTrue(all(q['source_mode'] == 'Rule Mode' for q in rules_out['questions']))
