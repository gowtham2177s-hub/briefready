import json
import os
import re
from unittest import mock

import ai
from base import Base, item


class Round4RegressionTests(Base):
    def test_part1_client_link_creation_client_submission_and_dropdown(self):
        c = self.client('u4_links')
        pid = self.project(c, 'Bakery Shop')
        self.reply = {'items': [item('Website', 'website', 'type')]}
        self.source(c, pid, 'Build a website')

        # UI contains makeLinkFromQuestions, single-click guard, Copy link & Open buttons, and clean role labels
        with open('static/backend.js', encoding='utf-8') as f:
            bjs = f.read()
        self.assertIn('window.makeLinkFromQuestions=()', bjs)
        self.assertIn('if(creatingLink||working)return;', bjs)
        self.assertIn('>Open</button>', bjs)
        self.assertIn("sessionStorage.setItem('br_link_'+pid", bjs)
        self.assertNotIn('(Blue)', bjs)
        self.assertNotIn('(Purple)', bjs)
        self.assertIn('<option value="client_answer">Client answer</option>', bjs)
        self.assertIn('<option value="developer_entry">Developer entry</option>', bjs)

        # Create client link -> client opens without account and submits -> queued into Approvals (pending)
        r = self.send(c, 'post', f'/api/projects/{pid}/links',
                      questions=[{'slot': 3, 'text': 'Which pages do you need?'}], days=7)
        self.assertEqual(r.status_code, 201)
        path = r.get_json()['path']
        tok = path.split('/')[-1]

        anon = self.app.test_client()
        self.assertEqual(anon.get(path).status_code, 200)
        q_payload = anon.get(f'/api/c/{tok}').get_json()
        self.assertEqual(q_payload['project'], 'Bakery Shop')
        self.assertEqual(q_payload['questions'], ['Which pages do you need?'])

        sub = anon.post(f'/api/c/{tok}', json={'answers': ['Home, Menu, Contact pages']})
        self.assertEqual(sub.status_code, 200)

        proj = c.get(f'/api/projects/{pid}').get_json()
        client_pending = [x for x in proj['pending'] if x['src'] == 'Client Link Answer']
        self.assertEqual(len(client_pending), 1)
        self.assertIn('Home, Menu, Contact pages', client_pending[0]['label'])
        self.assertEqual(proj['accepted'], [])

    def test_part1_saved_gemini_questions_persistence_refresh_and_timeout(self):
        self.assertEqual(ai.TIMEOUT, 10)
        self.assertEqual(ai.TEST_TIMEOUT, 10)

        c = self.client('u4_qsave')
        pid = self.project(c, 'Cafe')
        self.reply = {'items': [item('Website', 'website', 'type')]}
        self.source(c, pid, 'Build a website for my cafe')

        # 1) Initial Gemini questions generation succeeds and persists to project state
        self.reply = {
            'questions': [
                {'question': 'What daily pastries or menu categories will you highlight?', 'why': 'Menu focus', 'category': 'objective'},
                {'question': 'Do customers order cakes ahead for pickup?', 'why': 'Order workflow', 'category': 'features'},
            ]
        }
        with mock.patch('app.ai.configured', return_value=True):
            r1 = self.send(c, 'post', f'/api/projects/{pid}/questions-batch', refresh=True).get_json()
        self.assertIn(r1['mode'], ('gemini', 'hybrid'))
        first_q = r1['questions'][0]['question']

        # 2) Simulated page reload (GET /api/projects/<pid>) still has saved Gemini questions
        reloaded = c.get(f'/api/projects/{pid}').get_json()
        saved_sq = reloaded['state'].get('smart_qs')
        self.assertIsInstance(saved_sq, dict)
        self.assertEqual(saved_sq['questions'][0]['question'], first_q)

        # 3) Auto-save state flush (PUT /state) does NOT wipe saved Gemini questions
        self.send(c, 'put', f'/api/projects/{pid}/state', version=reloaded['version'], state={'edits': {'Notes': 'ok'}})
        reloaded2 = c.get(f'/api/projects/{pid}').get_json()
        self.assertEqual(reloaded2['state']['smart_qs']['questions'][0]['question'], first_q)

        # 4) Refresh fails on TimeoutError -> no retry (1 call), keeps existing questions & returns error info
        self.calls.clear()
        self.reply = TimeoutError('timed out')
        with mock.patch('app.ai.configured', return_value=True):
            fail_res = self.send(c, 'post', f'/api/projects/{pid}/questions-batch', refresh=True).get_json()
        self.assertEqual(len(self.calls), 1)
        self.assertTrue(fail_res['kept_existing'])
        self.assertIsNotNone(fail_res['ai_error'])
        self.assertEqual(fail_res['questions'][0]['question'], first_q)

        # 5) Auto-load when disconnected does not call Gemini and returns saved questions cleanly
        self.calls.clear()
        with mock.patch('app.ai.configured', return_value=True):
            auto_res = self.send(c, 'post', f'/api/projects/{pid}/questions-batch', auto=True).get_json()
        self.assertEqual(len(self.calls), 0)
        self.assertEqual(auto_res['questions'][0]['question'], first_q)

        # 6) Successful Refresh replaces saved questions
        self.reply = {
            'questions': [
                {'question': 'Which wholesale or catering options do you need?', 'why': 'Business goal', 'category': 'objective'},
            ]
        }
        with mock.patch('app.ai.configured', return_value=True):
            ok_refresh = self.send(c, 'post', f'/api/projects/{pid}/questions-batch', refresh=True).get_json()
        self.assertFalse(ok_refresh['kept_existing'])
        reloaded3 = c.get(f'/api/projects/{pid}').get_json()
        self.assertTrue(any('catering options' in q['question'] for q in reloaded3['state']['smart_qs']['questions']))

    def test_part2_saved_priority_p3_group_and_badge_alignment_css(self):
        c = self.client('u4_prio')
        pid = self.project(c, 'Studio')
        self.reply = {'items': [item('Portfolio site', 'portfolio', 'type'), item('Contact form', 'contact form', 'features')]}
        res = self.source(c, pid, 'Build a portfolio website with contact form.').get_json()['project']
        iid = res['pending'][0]['id']
        # Default priority stays P1; untouched existing requirements do not move automatically
        self.assertEqual(res['pending'][0]['priority'], 'P1')

        # Approve item then move to P3 -> stays accepted and persists across reload
        self.decide(c, pid, iid)
        pr = self.send(c, 'post', f'/api/projects/{pid}/priority', item_id=iid, priority='P3')
        self.assertEqual(pr.status_code, 200)
        reloaded = c.get(f'/api/projects/{pid}').get_json()
        moved = next(x for x in reloaded['accepted'] if x['id'] == iid)
        self.assertEqual(moved['priority'], 'P3')
        self.assertEqual(moved['status'], 'accepted')

        # Open slot (13 = Budget, default P1) can also be changed to P3 and persists + flows to Questions
        sl_pr = self.send(c, 'post', f'/api/projects/{pid}/priority', slot=13, priority='P3')
        self.assertEqual(sl_pr.status_code, 200)
        with mock.patch('app.ai.configured', return_value=False):
            qb = self.send(c, 'post', f'/api/projects/{pid}/questions-batch').get_json()
        budget_q = next(q for q in qb['questions'] if q['slot'] == 13)
        self.assertEqual(budget_q['priority'], 'P3')

        # Cross-user isolation & invalid priority rejected
        bob = self.client('u4_other')
        self.assertEqual(self.send(bob, 'post', f'/api/projects/{pid}/priority', item_id=iid, priority='P1').status_code, 404)
        self.assertEqual(self.send(c, 'post', f'/api/projects/{pid}/priority', item_id=iid, priority='P9').status_code, 400)

        # UI/CSS checks for P3 Nice to Have empty group and fixed badge/status alignment
        with open('static/backend.js', encoding='utf-8') as f:
            bjs = f.read()
        with open('static/styles.css', encoding='utf-8') as f:
            css = f.read()
        self.assertIn('P3 — Nice to Have', bjs)
        self.assertIn('Optional, may be useful in future', bjs)
        self.assertIn('.b.prio-badge {', css)
        self.assertIn('.req-status-cell', css)
        self.assertIn('@media (max-width: 1024px) and (min-width: 721px)', css)

    def test_part3_and_part4_right_panel_message_colors_and_single_tooltips(self):
        c = self.client('u4_ui')
        html = c.get('/').get_data(as_text=True)
        with open('static/styles.css', encoding='utf-8') as f:
            css = f.read()

        # Part 3.1: single toggle button in topbar hidden when open; #rpCloseBtn uses panel SVG
        toggle_svg = re.search(r'id="rpToggleBtn"[^>]*>\s*(<svg[\s\S]*?</svg>)', html).group(1)
        close_svg = re.search(r'id="rpCloseBtn"[^>]*>\s*(<svg[\s\S]*?</svg>)', html).group(1)
        self.assertEqual(toggle_svg, close_svg)
        self.assertIn("$('#rpToggleBtn').hidden=!hasS||UI.rpOpen;", html)

        # Part 3.2: Copy and Print shown only on Brief tab
        self.assertIn("const showBriefTools=hasS&&UI.rpOpen&&UI.rpTab==='br';", html)
        self.assertIn("$('#rpCopyBtn').hidden=!showBriefTools;", html)
        self.assertIn("$('#rpPrintBtn').hidden=!showBriefTools;", html)

        # Part 3.3: Colored words without underlines in Message tab & CSS
        self.assertNotIn('Orange dashed', html)
        self.assertNotIn('Red wavy', html)
        self.assertNotIn('<u class="u-green">', html)
        self.assertIn('text-decoration: none;', css)
        self.assertIn('inspectMsgEv', html)

        # Part 4: Left sidebar buttons have data-tip & aria-label, NO native title attribute
        self.assertNotIn('id="pnew" type="button" data-tip="Start a new project chat or paste a fresh client request." title=', html)
        nav_fn = html.split('function renderSidebarNav(){')[1].split('window.selectView=')[0]
        self.assertIn('data-tip="${esc(tip)}" aria-label="${esc(l)}: ${esc(tip)}"', nav_fn)
        self.assertNotIn('title=', nav_fn)
