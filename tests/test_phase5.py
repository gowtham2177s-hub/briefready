import re
from base import Base, item


class Phase5UiNavTests(Base):
    def test_left_panel_topbar_and_right_panel_structure(self):
        c = self.client('uidev')
        html = c.get('/').get_data(as_text=True)
        with open('static/backend.js', encoding='utf-8') as f:
            bjs = f.read()

        # Left panel removes Summary & Checks, History and Login/Switch while preserving bottom account & logout
        self.assertNotIn('Summary &amp; Checks', html)
        self.assertNotIn('id="histBtn"', html)
        self.assertNotIn('id="topSignInBtn"', html)
        self.assertNotIn('id="switchAcctBtn"', html)
        self.assertNotIn('New chat', html)
        self.assertNotIn('New chat', bjs)
        self.assertIn('id="userPill"', html)
        self.assertIn('id="userPop"', html)
        self.assertIn('id="outMenuBtn"', html)

        # Primary nav items kept cleanly
        for tab_name in ('Requirements', 'Questions', 'Approvals', 'Build Prompt', 'Client Sign-off'):
            self.assertIn(tab_name, html)

        # Topbar right has mirrored panel toggle icon and selected project dropdown
        self.assertIn('id="rpToggleBtn"', html)
        self.assertIn('id="plist"', html)
        self.assertIn("if($('#plist'))$('#plist').value=pid?String(pid):'';", bjs)

        # Right panel is closed by default, opens after client message analysis, and tabs are ordered Message, Brief, Summary, Readiness
        self.assertIn("let UI={rpOpen:false,rpTab:'msg',rpWide:false};", html)
        self.assertIn("if(data.kind==='message'){\n    UI.rpTab='msg';\n    UI.rpOpen=true;", bjs)
        rp_block = re.search(r'<div class="rp-tabs"[^>]*>([\s\S]*?)</div>', html).group(1)
        tabs_order = re.findall(r'data-rp="([^"]+)"', rp_block)
        self.assertEqual(tabs_order, ['msg', 'br', 'sum', 'rd'])

        # Deep Sanity Check and History link live inside Readiness
        rd_fn = html.split('function readiness(){')[1].split('const tip=')[0]
        self.assertIn("runSanity()", rd_fn)
        self.assertIn("openRightPane('hs')", rd_fn)

    def test_message_tab_safety_colors_and_not_mentioned_helpers(self):
        with open('static/index.html', encoding='utf-8') as f:
            html = f.read()
        with open('static/styles.css', encoding='utf-8') as f:
            css = f.read()

        # Underlines, blue/purple separation, Not mentioned, and safe escaping present
        msg_fn = html.split('function buildMsgTabHtml(){')[1].split('function defaultEstRows(){')[0]
        self.assertIn('Original Client Message', msg_fn)
        self.assertIn('Client Answers', msg_fn)
        self.assertIn('Developer Entries', msg_fn)
        self.assertIn('Not mentioned', msg_fn)
        self.assertIn('Not an original-message quote', msg_fn)
        self.assertIn('Developer entry', msg_fn)
        self.assertIn('esc(raw.slice(', html)
        self.assertIn('u-green', html)
        self.assertIn('u-orange', html)
        self.assertIn('u-red', html)
        self.assertIn('.msg-blue', css)
        self.assertIn('.msg-purple', css)

        # Client input containing script tags is stored raw on backend (never executed) and escaped on UI render
        c = self.client('uidev2')
        pid = self.project(c, 'XSS Test')
        xss = 'Build a bakery site <script>alert(1)</script>'
        self.reply = {'items': [item('Bakery site', 'bakery site', 'type')]}
        res = self.source(c, pid, xss).get_json()
        self.assertEqual(res['project']['text'], xss)

    def test_estimate_defaults_inr_and_no_invented_figures(self):
        with open('static/index.html', encoding='utf-8') as f:
            html = f.read()
        est_block = html.split('function defaultEstRows(){')[1].split('const SB_PRIMARY=')[0]
        self.assertIn("currency:'₹',rate:0,buffer:0", est_block)
        self.assertNotIn("rate:40", est_block)
        self.assertNotIn("hrs:8", est_block)
        self.assertNotIn("hrs:4", est_block)

    def test_mobile_390px_css_prevents_overflow_and_stacks_requirements(self):
        with open('static/styles.css', encoding='utf-8') as f:
            css = f.read()
        self.assertIn('@media (max-width: 480px)', css)
        self.assertIn('overflow-x: hidden', css)
        self.assertIn('.req-row-sum {\n    grid-template-columns: 1fr;', css)
