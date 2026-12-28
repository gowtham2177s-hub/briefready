from base import Base, item


class Phase4SignoffTests(Base):
    def test_signoff_ui_has_single_card_no_question_sharing_and_localhost_warning(self):
        c = self.client('devp4')
        html = c.get('/').get_data(as_text=True)
        with open('static/backend.js', encoding='utf-8') as f:
            backend_js = f.read()
        with open('static/client.js', encoding='utf-8') as f:
            client_js = f.read()
        self.assertIn("['cl','Client Sign-off'", html)
        self.assertNotIn("['cl','Client Link'", html)
        self.assertIn('Client Sign-off', backend_js)
        self.assertIn('project confirmation record, not a legal signature', backend_js)
        self.assertIn('confirmation record, not a legal signature', client_js)
        self.assertIn('127\\.0\\.0\\.1', backend_js)
        sign_block = backend_js.split('window.linkTab=()=>signCard();')[1].split('window.makeSign=')[0]
        self.assertNotIn('copyReminder', sign_block)
        self.assertNotIn('Check for new answers', sign_block)
        self.assertNotIn('S.links', sign_block)

    def test_changed_after_signoff_flagged_on_later_acceptance_and_edit(self):
        c = self.client('devp4')
        pid = self.project(c, 'Bakery Site')
        self.reply = {'items': [
            item('Bakery website', 'bakery website', 'type'),
            item('Contact page', 'Contact page', 'pages'),
            item('Launch 2026-07-01', '2026-07-01', 'deadline'),
        ]}
        res = self.source(c, pid, 'Build a bakery website with Contact page. Launch 2026-07-01.').get_json()
        for it in res['project']['pending']:
            if it['kind'] == 'requirement':
                self.decide(c, pid, it['id'])

        r = self.send(c, 'post', f'/api/projects/{pid}/signoffs', days=7).get_json()
        self.assertEqual(len(r['project']['signoffs']), 1)
        self.assertIn('expires_at', r['project']['signoffs'][0])
        tok = r['path'].split('/')[-1]

        # Open points are returned in public signoff payload
        pub_client = self.app.test_client()
        pub = pub_client.get(f'/api/c/s/{tok}').get_json()
        self.assertEqual(pub['project'], 'Bakery Site')
        self.assertGreaterEqual(len(pub['lines']), 1)
        self.assertIn('open', pub)

        # Client confirms all items once; duplicate blocked
        ans = [{'ok': True, 'comment': 'Agreed'} for _ in pub['lines']]
        sub = pub_client.post(f'/api/c/s/{tok}', json={'signer_name': 'Sam', 'signer_email': 'sam@bakery.test', 'answers': ans})
        self.assertEqual(sub.status_code, 200)
        dup = pub_client.post(f'/api/c/s/{tok}', json={'answers': ans})
        self.assertIn(dup.status_code, (404, 409))

        # Add a new requirement after signoff and approve it
        self.reply = {'items': [item('Menu page', 'Menu page', 'pages')]}
        r2 = self.send(c, 'post', f'/api/projects/{pid}/sources',
                       kind='reply', text='We also need Menu page.', slot=3, candidates=[]).get_json()
        new_pending = [it for it in r2['project']['pending'] if 'menu' in it['label'].lower()]
        self.assertTrue(new_pending)
        self.assertTrue(new_pending[0]['changed_after_signoff'])
        acc = self.decide(c, pid, new_pending[0]['id']).get_json()
        proj = acc['project']
        self.assertTrue(any('Menu' in ch['now'] for ch in proj['changes']))
        menu_items = [it for it in proj['accepted'] if 'menu' in it['label'].lower()]
        self.assertTrue(menu_items and menu_items[0]['changed_after_signoff'])

        # Creating a second signoff preserves the historical first signoff
        r3 = self.send(c, 'post', f'/api/projects/{pid}/signoffs', days=7).get_json()
        self.assertEqual(len(r3['project']['signoffs']), 2)
        self.assertTrue(any(s['signed'] for s in r3['project']['signoffs']))
