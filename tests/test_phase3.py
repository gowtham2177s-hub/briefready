from base import Base, item


class Phase3PromptTests(Base):
    def test_empty_approvals_blocks_and_directs_to_approvals(self):
        c = self.client('asha')
        pid = self.project(c, 'Blank')
        out = self.send(c, 'post', f'/api/projects/{pid}/prompt').get_json()
        self.assertTrue(out['blocked'])
        self.assertEqual(out['redirect'], 'rm')
        self.assertEqual(out['prompt'], '')

    def test_draft_label_ten_sections_and_signoff_baseline(self):
        c = self.client('asha')
        pid = self.project(c, 'Bakery')
        # Approve only a feature (Goal & Pages missing -> clearly labelled DRAFT)
        self.reply = {'items': [item('online ordering', 'online ordering', 'features')]}
        p = self.source(c, pid, 'Need online ordering').get_json()['project']
        iid = p['pending'][0]['id']
        self.decide(c, pid, iid)
        res = self.send(c, 'post', f'/api/projects/{pid}/prompt').get_json()
        self.assertFalse(res['blocked'])
        self.assertTrue(res['is_draft'])
        self.assertIn('[DRAFT', res['prompt'])
        for sec in ('1. Developer Role and Project Overview', '2. Goal and Target Users',
                    '3. Pages, Features and Behaviour', '8. Quality and Acceptance Criteria',
                    '10. Development and Delivery Instructions'):
            self.assertIn(sec, res['prompt'])

        # Sign off approved items -> subsequent prompt uses signed-off copy as strongest baseline
        sr = self.send(c, 'post', f'/api/projects/{pid}/signoffs')
        s_url = '/api/c' + sr.get_json()['path']
        self.app.test_client().post(s_url, json={'answers': [{'ok': True, 'comment': ''}]})
        res2 = self.send(c, 'post', f'/api/projects/{pid}/prompt').get_json()
        self.assertTrue(res2['signed_baseline'])
        self.assertIn('[Signed-Off Baseline]', res2['prompt'])

    def test_evidence_lock_accepts_complete_and_rejects_cutoff_or_missing(self):
        c = self.client('asha')
        pid = self.project(c, 'Shop')
        self.reply = {'items': [
            item('Bakery site', 'bakery site', 'type'),
            item('Home', 'Home', 'pages'),
            item('online ordering', 'online ordering', 'features'),
        ]}
        p = self.source(c, pid, 'Bakery site with Home page and online ordering').get_json()['project']
        for it in p['pending']:
            self.decide(c, pid, it['id'])
        acc = c.get(f'/api/projects/{pid}').get_json()['accepted']
        rids = [f'#R{i["id"]}' for i in acc]

        # Valid 10-section Gemini output with optional suggestions separated
        self.reply = {
            'sections': {
                'overview': f'Act as senior developer building {rids[0]} for Shop.',
                'goal_users': f'Deliver project type {rids[0]} for bakery visitors.',
                'pages_features': f'Build {rids[1]} and implement {rids[2]} strictly as approved.',
                'flows_design': 'Responsive flow connecting Home to ordering.',
                'database_data': 'Store orders created via online ordering feature.',
                'integrations_tech': 'Standard web backend without unapproved tools.',
                'constraints': 'Respect DO NOT GUESS for unconfirmed items.',
                'acceptance': f'Verify {rids[1]} and {rids[2]} end to end.',
                'testing_open': 'Run automated unit and acceptance tests.',
                'delivery': 'Provide setup instructions and test summary.',
            },
            'optional_suggestions': ['Consider adding email order receipts if client approves later.'],
        }
        ok_res = self.send(c, 'post', f'/api/projects/{pid}/prompt', ai=True).get_json()
        self.assertFalse(ok_res['fallback'])
        self.assertTrue(ok_res['evidence_lock'])
        self.assertEqual(ok_res['ai_suggestions'], ['Consider adding email order receipts if client approves later.'])
        self.assertNotIn('Consider adding email order receipts', ok_res['prompt'])

        # Reject cut-off or requirement-omitting AI output and fall back to verified template
        self.reply = {
            'sections': {
                'overview': f'Build {rids[0]}...',  # cut-off ellipsis AND omits online ordering!
                'goal_users': 'Bakery site',
                'pages_features': f'Build {rids[1]} only',
                'flows_design': 'Simple design flow',
                'database_data': 'Basic storage',
                'integrations_tech': 'None specified',
                'constraints': 'Follow scope',
                'acceptance': 'Test home page',
                'testing_open': 'Unit tests required',
                'delivery': 'Deliver runnable app',
            },
        }
        fb_res = self.send(c, 'post', f'/api/projects/{pid}/prompt', ai=True).get_json()
        self.assertTrue(fb_res['fallback'])
        self.assertFalse(fb_res['evidence_lock'])
        self.assertIn('Template fallback', fb_res['note'])
        self.assertIn('online ordering', fb_res['prompt'])
