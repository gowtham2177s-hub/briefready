import os, unittest
from unittest import mock
import ai


class StayConnected(unittest.TestCase):
    def setUp(self):
        self.env = mock.patch.dict(os.environ, {'GEMINI_API_KEY': 'test-key', 'GEMINI_MODEL': 'test-model'})
        self.env.start()
        ai._mark_success()

    def tearDown(self):
        self.env.stop()

    def test_temporary_errors_keep_connection(self):
        for code in ('server_error', 'timeout', 'quota_exceeded', 'invalid_response', 'network_error'):
            ai._mark_failure(code, 'x', True)
            self.assertTrue(ai.status()['connected'], code)
            self.assertEqual(ai.status()['error']['code'], code)

    def test_setup_errors_disconnect(self):
        for code in ('invalid_key', 'invalid_model'):
            ai._mark_success()
            ai._mark_failure(code, 'x')
            self.assertFalse(ai.status()['connected'], code)


if __name__ == '__main__':
    unittest.main()
