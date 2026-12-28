import os
from unittest import mock

from base import Base, item


class Phase2Tests(Base):
    def test_status_colors_and_strict_approval_gate(self):
        c = self.client('asha')
        pid = self.project(c, 'Bakery')
        # 1) Original client message item starts pending -> must be ORANGE, not green
        self.reply = {'items': [item('Bakery website', 'Bakery website', 'type')]}
        p1 = self.source(c, pid, 'Bakery website').get_json()['project']
        self.assertEqual(p1['pending'][0]['status_color'], 'orange')
        self.decide(c, pid, p1['pending'][0]['id'])

        # 2) Client answer starts pending (ORANGE) -> becomes BLUE only after acceptance
        p2 = self.source(c, pid, '₹50,000', kind='reply', slot=13, question='Budget?', entry_role='client_answer').get_json()['project']
        self.assertEqual(p2['pending'][0]['status_color'], 'orange')
        self.decide(c, pid, p2['pending'][0]['id'])

        # 3) Developer entry starts pending (ORANGE) -> becomes PURPLE only after acceptance
        p3 = self.source(c, pid, 'Flask + SQLite', kind='reply', slot=12, question='Tech?', entry_role='developer_entry').get_json()['project']
        self.assertEqual(p3['pending'][0]['status_color'], 'orange')
        self.decide(c, pid, p3['pending'][0]['id'])

        # 4) Vague term -> accepted unclear stays RED
        self.reply = {'items': []}
        p4 = self.source(c, pid, 'Make it modern', kind='reply').get_json()['project']
        self.decide(c, pid, p4['pending'][0]['id'])

        v = c.get(f'/api/projects/{pid}').get_json()
        colors = {i['slot']: i['status_color'] for i in v['accepted']}
        self.assertEqual(colors[0], 'green')
        self.assertEqual(colors[13], 'blue')
        self.assertEqual(colors[12], 'purple')
        self.assertEqual(colors[5], 'red')
        self.assertEqual(v['accepted'][0]['approver'], 'asha')

    def test_duplicate_requirement_links_sources_instead_of_cloning(self):
        c = self.client('asha')
        pid = self.project(c, 'Shop')
        self.reply = {'items': [item('online payment', 'online payment', 'integrations')]}
        r1 = self.source(c, pid, 'We need online payment.').get_json()
        iid = r1['project']['pending'][0]['id']
        self.decide(c, pid, iid)

        # Second message confirming the same feature links onto R1 without creating duplicate rows
        self.reply = {'items': [item('online payment', 'Yes use online payment', 'integrations')]}
        r2 = self.source(c, pid, 'Yes use online payment for orders.', kind='reply').get_json()
        self.assertEqual(r2['added'], 0)
        self.assertEqual(len(r2['project']['pending']), 0)
        self.assertEqual(len(r2['project']['accepted']), 1)
        linked = r2['project']['accepted'][0]['linked_sources']
        self.assertEqual(len(linked), 1)
        self.assertEqual(linked[0]['quote'], 'Yes use online payment')

    def test_questions_not_needed_and_suggestions_and_up_to_8(self):
        c = self.client('asha')
        pid = self.project(c, 'Site')
        self.reply = {'items': [item('Website', 'website', 'type')]}
        r1 = self.source(c, pid, 'Build a website').get_json()
        self.decide(c, pid, r1['project']['pending'][0]['id'])

        # Up to 8 questions generated in Basic Mode with Goal/Pages/Features/Budget/Deadline and suggestions
        with mock.patch('app.ai.configured', return_value=False):
            qb = self.send(c, 'post', f'/api/projects/{pid}/questions-batch').get_json()
        self.assertEqual(len(qb['questions']), 8)
        slots = [q['slot'] for q in qb['questions']]
        for must_slot in (1, 3, 4, 13, 14):
            self.assertIn(must_slot, slots)
        self.assertTrue(all(q.get('suggestions') for q in qb['questions']))

        # Approved slot (0 = Project Type) cannot be moved to Not needed
        bad = self.send(c, 'post', f'/api/projects/{pid}/questions/not-needed', slot=0, not_needed=True)
        self.assertEqual(bad.status_code, 400)

        # Unanswered slot (e.g. 2 = Target Audience) can be moved to Not needed & restored
        ok = self.send(c, 'post', f'/api/projects/{pid}/questions/not-needed', slot=2, not_needed=True)
        self.assertEqual(ok.status_code, 200)
        self.assertIn(2, ok.get_json()['project']['not_needed'])
        with mock.patch('app.ai.configured', return_value=False):
            qb2 = self.send(c, 'post', f'/api/projects/{pid}/questions-batch').get_json()
        self.assertNotIn(2, [q['slot'] for q in qb2['questions']])

        res = self.send(c, 'post', f'/api/projects/{pid}/questions/not-needed', slot=2, not_needed=False)
        self.assertNotIn(2, res.get_json()['project']['not_needed'])

    def test_material_edit_preserves_previous_version_and_requires_reapproval(self):
        c = self.client('asha')
        pid = self.project(c, 'App')
        self.reply = {'items': [item('₹25,000', '₹25,000', 'budget')]}
        r1 = self.source(c, pid, 'Budget is ₹25,000').get_json()
        orig_id = r1['project']['pending'][0]['id']
        self.decide(c, pid, orig_id)

        # Material edit on accepted item keeps original accepted and opens pending revision
        ed = self.send(c, 'post', f'/api/projects/{pid}/items/{orig_id}', action='edit', label='Budget: ₹45,000').get_json()['project']
        self.assertEqual(len(ed['accepted']), 1)
        self.assertEqual(ed['accepted'][0]['label'], 'Budget: ₹25,000')
        self.assertTrue(ed['accepted'][0]['reapproval_pending'])
        self.assertEqual(len(ed['pending']), 1)
        rev_id = ed['pending'][0]['id']
        self.assertEqual(ed['pending'][0]['revision'], 2)

        # Accepting the revision supersedes original and records revision trail
        fin = self.decide(c, pid, rev_id, 'accept').get_json()['project']
        self.assertEqual(len(fin['accepted']), 1)
        self.assertEqual(fin['accepted'][0]['label'], 'Budget: ₹45,000')
        self.assertEqual(fin['accepted'][0]['revisions'][0]['label'], 'Budget: ₹25,000')
