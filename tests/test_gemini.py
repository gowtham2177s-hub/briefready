import io
import json
import os
import urllib.error
from unittest import mock

import ai
from base import Base


def http_err(code, body_text=''):
    return urllib.error.HTTPError(
        'https://generativelanguage.googleapis.com/v1beta/models/test:generateContent',
        code,
        f'HTTP {code}',
        {},
        io.BytesIO(body_text.encode('utf-8')),
    )


class GeminiIntegrationTests(Base):
    def test_starts_unverified_and_connects_only_after_real_call(self):
        c = self.client('asha')
        me = c.get('/api/me').get_json()
        self.assertTrue(me['gemini_status']['configured'])
        self.assertFalse(me['gemini_status']['connected'])
        self.assertFalse(me['gemini_status']['verified'])

        # First test fails with invalid key -> connected remains False
        self.reply = http_err(401, '{"error":{"message":"API key invalid: AIzaSecret1234567890"}}')
        res = self.send(c, 'post', '/api/gemini/test').get_json()
        self.assertFalse(res['ok'])
        self.assertEqual(res['code'], 'invalid_key')
        self.assertFalse(res['status']['connected'])
        self.assertEqual(len(self.calls), 1)  # non-retryable 401 should not retry
        self.assertNotIn('AIzaSecret1234567890', json.dumps(res))

        # Recovery when real call succeeds -> connected auto-restores
        self.reply = {'ok': True, 'service': 'gemini'}
        ok_res = self.send(c, 'post', '/api/gemini/test').get_json()
        self.assertTrue(ok_res['ok'])
        self.assertTrue(ok_res['status']['connected'])
        self.assertIsNone(ok_res['status']['error'])

    def test_error_taxonomy_retries_and_safe_messages(self):
        c = self.client('asha')
        with mock.patch.dict(os.environ, {'GEMINI_RETRY_DELAY': '0'}):
            cases = [
                (http_err(403, 'API key not valid'), 'invalid_key', 1),
                (http_err(404, 'models/bad-model is not found'), 'invalid_model', 1),
                (http_err(429, 'Quota exceeded'), 'quota_exceeded', 2),
                (TimeoutError('timed out'), 'timeout', 1),
                (http_err(503, 'Service unavailable'), 'server_error', 2),
                (json.JSONDecodeError('bad', '{', 0), 'invalid_response', 2),
            ]
            for exc, expected_code, expected_attempts in cases:
                self.calls.clear()
                self.reply = exc
                r = self.send(c, 'post', '/api/gemini/test').get_json()
                self.assertFalse(r['ok'], expected_code)
                self.assertEqual(r['code'], expected_code)
                self.assertEqual(len(self.calls), expected_attempts, expected_code)
                self.assertFalse(r['status']['connected'])

    def test_bare_list_json_supported_and_basic_mode_preserves_data(self):
        c = self.client('asha')
        pid = self.project(c, 'Bakery')
        # Simulate Gemini returning a bare JSON list instead of {"items": [...]}
        self.reply = [
            {'kind': 'requirement', 'category': 'type', 'value': 'Bakery website', 'quote': 'bakery website'},
            {'kind': 'requirement', 'category': 'features', 'value': 'Online ordering', 'quote': 'online ordering'},
        ]
        r1 = self.source(c, pid, 'Build a bakery website with online ordering.').get_json()
        self.assertEqual(r1['added'], 2)
        self.assertTrue(r1['gemini_status']['connected'])
        iid = r1['project']['pending'][0]['id']
        self.decide(c, pid, iid, 'accept')

        # Now Gemini fails with 503 -> Basic Mode runs, existing approved items & messages remain untouched
        with mock.patch.dict(os.environ, {'GEMINI_RETRY_DELAY': '0'}):
            self.reply = http_err(503, 'overloaded')
            r2 = self.source(c, pid, 'Need a contact form', kind='reply',
                             candidates=[{'slot': 4, 'label': 'Feature: contact form', 'quote': 'contact form', 'cls': 'C'}]).get_json()
        self.assertEqual(r2['note'], 'Rule-based (Gemini unavailable)')
        self.assertEqual(r2['ai_error']['code'], 'server_error')
        self.assertTrue(r2['gemini_status']['connected'])  # busy server keeps the connection
        self.assertEqual(len(r2['project']['accepted']), 1)  # approved data preserved

        # Subsequent success automatically restores Gemini status
        self.reply = {'question': 'What is your target launch date?', 'why': 'Schedule', 'category': 'timeline'}
        q_res = self.send(c, 'post', f'/api/projects/{pid}/question').get_json()
        self.assertTrue(q_res['gemini_status']['connected'])
        self.assertTrue(c.get('/api/gemini/status').get_json()['status']['connected'])
