"""Local credential loading without real API calls or personal credentials."""
import json
import os
from pathlib import Path
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'packages'))
from ia_learning_core import core


class CredentialTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(self.folder.cleanup)
        self.folder_path = Path(self.folder.name)
        self.path = self.folder_path / 'deepseek_api_key.json'

    def write(self, value, path=None):
        (path or self.path).write_text(json.dumps(value), encoding='utf-8-sig')

    def environment(self, **values):
        """Isolate one test from the developer's environment variables."""
        return patch.dict(os.environ, {'DEEPSEEK_API_KEY': '', 'IA_LEARNING_CONFIG_PATH': '', **values})

    def sources(self, *, user=None, repository=None):
        """Point both credential file candidates at controlled paths."""
        return patch.multiple(
            core,
            USER_CONFIG_PATH=user or self.folder_path / 'absent-user.json',
            DEEPSEEK_CONFIG_PATH=repository or self.folder_path / 'absent-repository.json',
        )

    def test_local_save_creates_user_file_and_updates_existing_repository_file(self):
        user = self.folder_path / 'user' / self.path.name
        with self.environment(), self.sources(user=user, repository=self.path):
            self.write({'other': 42, 'api_key': 'old'})
            core.save_deepseek_api_key(' new ')
            self.assertEqual(json.loads(self.path.read_text()), {'other': 42, 'api_key': 'new'})
            self.assertFalse(user.exists())
            self.path.unlink()
            core.save_deepseek_api_key('first')
            self.assertEqual(core.load_deepseek_api_key(user), 'first')

    def test_invalid_edits_and_broken_files_do_not_overwrite_credentials(self):
        with self.environment(IA_LEARNING_CONFIG_PATH=str(self.path)):
            core.save_deepseek_api_key('original')
            with self.assertRaises(ValueError):
                core.save_deepseek_api_key('invalid key')
            self.assertEqual(core.load_deepseek_api_key(), 'original')
            self.path.write_text('{')
            with self.assertRaises(ValueError):
                core.save_deepseek_api_key('replacement')
            self.assertEqual(self.path.read_text(), '{')

    def test_default_candidates_keep_repository_root_last(self):
        self.assertEqual(core.DEEPSEEK_CONFIG_PATH, ROOT / 'deepseek_api_key.json')
        with self.environment():
            candidates = list(core.config_candidates())
        self.assertEqual(candidates[0], core.USER_CONFIG_PATH)
        self.assertEqual(candidates[-1], core.DEEPSEEK_CONFIG_PATH)
        self.write({'api_key': '  test-only-key  '})
        with self.sources(repository=self.path), self.environment():
            self.assertEqual(core.load_deepseek_api_key(), 'test-only-key')

    def test_user_config_wins_over_repository_root(self):
        user = self.folder_path / 'user' / 'deepseek_api_key.json'
        user.parent.mkdir()
        self.write({'api_key': 'user-key'}, user)
        self.write({'api_key': 'repo-key'})
        with self.sources(user=user, repository=self.path), self.environment():
            self.assertEqual(core.load_deepseek_api_key(), 'user-key')

    def test_environment_key_used_without_any_file(self):
        with self.sources(), self.environment(DEEPSEEK_API_KEY=' env-key '):
            self.assertEqual(core.load_deepseek_api_key(), 'env-key')
        with self.sources(), self.environment(DEEPSEEK_API_KEY='bad key'):
            with self.assertRaisesRegex(ValueError, '无效字符'):
                core.load_deepseek_api_key()

    def test_config_path_environment_variable_and_explicit_argument(self):
        configured = self.folder_path / 'configured.json'
        self.write({'api_key': 'configured-key'}, configured)
        self.write({'api_key': 'explicit-key'})
        with self.sources(repository=configured), self.environment(IA_LEARNING_CONFIG_PATH=str(configured)):
            self.assertEqual(core.load_deepseek_api_key(), 'configured-key')
            self.assertEqual(core.load_deepseek_api_key(self.path), 'explicit-key')

    def test_missing_configured_path_does_not_fall_back(self):
        self.write({'api_key': 'repo-key'})
        missing = self.folder_path / 'typo.json'
        with self.sources(repository=self.path), self.environment(IA_LEARNING_CONFIG_PATH=str(missing)):
            with self.assertRaisesRegex(ValueError, 'IA_LEARNING_CONFIG_PATH'):
                core.load_deepseek_api_key()
            self.assertEqual(core.load_deepseek_api_key(self.path), 'repo-key')

    def test_missing_empty_or_wrong_type_is_actionable(self):
        with self.assertRaisesRegex(ValueError, '缺少'):
            core.load_deepseek_api_key(self.path)
        for value in ({}, [], None, {'api_key': 123}, {'api_key': ''}, {'api_key': '  '}):
            self.write(value)
            with self.assertRaisesRegex(ValueError, 'api_key'):
                core.load_deepseek_api_key(self.path)

    def test_invalid_config_does_not_echo_secret(self):
        secret = 'private-test-value'
        self.path.write_text('{"api_key": "' + secret, encoding='utf-8')
        with self.assertRaises(ValueError) as caught:
            core.load_deepseek_api_key(self.path)
        self.assertNotIn(secret, str(caught.exception))
        for key in ('test\nHeader: value', 'test key', '密钥'):
            self.write({'api_key': key})
            with self.assertRaisesRegex(ValueError, '无效字符'):
                core.load_deepseek_api_key(self.path)

    def test_core_reads_updated_key_before_each_request(self):
        received = []
        ready = threading.Event()
        def transport(key, payload):
            received.append(key)
            ready.set()
            return json.dumps({'choices': [{'message': {'content': '{"sentences": []}'}, 'finish_reason': 'stop'}]})
        session = core.LearningCore(transport, config_path=self.path)
        self.addCleanup(session.close)
        for index, key in enumerate(('test-first', 'test-second')):
            self.write({'api_key': key})
            ready.clear()
            session.annotate('English text ' + str(index), 'Return JSON.', 'test-model')
            self.assertTrue(ready.wait(2))
        self.assertEqual(received, ['test-first', 'test-second'])

    def test_missing_key_does_not_start_transport(self):
        with patch.object(core, 'request_annotations') as transport:
            session = core.LearningCore(config_path=self.path)
            self.addCleanup(session.close)
            with self.assertRaises(ValueError):
                session.annotate('English text', 'Return JSON.', 'test-model')
            transport.assert_not_called()
            self.assertFalse(session.annotation_pending)


if __name__ == '__main__':
    unittest.main()
