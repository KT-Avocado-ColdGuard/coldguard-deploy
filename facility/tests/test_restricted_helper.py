import contextlib
import importlib.util
import io
import json
from pathlib import Path
import sys
import tempfile
import types
import unittest
from unittest.mock import patch

spec = importlib.util.spec_from_file_location('restricted_helper', Path(__file__).parents[1] / 'helper/app_deploy.py')
app = importlib.util.module_from_spec(spec)
spec.loader.exec_module(app)


class RestrictedTests(unittest.TestCase):
    def run_main(self, body, argv=None, failure=None):
        with tempfile.TemporaryDirectory() as tmp:
            output = io.StringIO()
            fake_lock = types.SimpleNamespace(LOCK_EX=1, LOCK_NB=2, flock=lambda *a: None)
            with patch.object(app, 'ROOT', Path(tmp)), patch.object(sys, 'argv', argv or ['helper']), \
                 patch.object(sys, 'stdin', io.StringIO(body)), patch.dict(sys.modules, {'fcntl': fake_lock}), \
                 patch.object(app, 'execute', side_effect=failure, return_value={'changed': False}) as execute, \
                 contextlib.redirect_stdout(output):
                result = app.main()
            return result, json.loads(output.getvalue()), execute.call_count

    def test_stdin_object_and_fixed_command(self):
        code, data, calls = self.run_main('{"mode":"plan"}')
        self.assertEqual((code, calls), (0, 1))
        self.assertEqual(app.Kube().argv, ['/usr/local/bin/kubectl', '--kubeconfig=/etc/coldguard/deploy-kubeconfig'])

    def test_file_argument_is_rejected(self):
        code, data, calls = self.run_main('{}', ['helper', '/tmp/request.json'])
        self.assertEqual((code, calls), (1, 0))

    def test_command_override_is_rejected(self):
        code, data, calls = self.run_main('{"kubectl":["/bin/sh"]}')
        self.assertEqual((code, calls), (1, 0))

    def test_non_object_malformed_and_oversized_requests(self):
        for raw in ('[]', 'null', 'true', '123', '"text"', '{broken', ' ' * 65537):
            with self.subTest(raw=raw[:20]):
                code, data, calls = self.run_main(raw)
                self.assertEqual((code, calls), (1, 0))
                self.assertFalse(data['changed'])

    def test_unexpected_exception_is_json_and_does_not_leak_message(self):
        code, data, calls = self.run_main('{}', failure=RuntimeError('secret-value'))
        self.assertEqual(code, 1)
        self.assertEqual(data['error'], 'RuntimeError')
        self.assertNotIn('secret-value', json.dumps(data))

    def test_timeout_validation(self):
        for timeout in (True, '180', 0, 1801, None):
            with self.assertRaises(app.DeployError):
                app.validate_request({'timeout': timeout})

    def test_registry_is_fixed(self):
        valid = {name: '921677330384.dkr.ecr.ap-northeast-2.amazonaws.com/coldguard-prod-' + name + ':' + 'a' * 40
                 for name in app.SERVICES}
        app.validate_images(valid)
        for value in ('000000000000.dkr.ecr.ap-northeast-2.amazonaws.com',
                      '921677330384.dkr.ecr.us-east-1.amazonaws.com'):
            bad = dict(valid)
            bad['collector'] = value + '/coldguard-prod-collector:' + 'a' * 40
            with self.assertRaises(app.DeployError):
                app.validate_images(bad)

    def test_reference_resources_are_not_read(self):
        spec2 = importlib.util.spec_from_file_location('oldtests', Path(__file__).with_name('test_app_deploy.py'))
        old = importlib.util.module_from_spec(spec2)
        spec2.loader.exec_module(old)
        kube = old.FakeKube()
        with patch.object(kube, 'get', wraps=kube.get) as get, patch.object(kube, 'run', side_effect=AssertionError('Forbidden resource query')):
            app.check_live(kube, 'collector')
        self.assertEqual(get.call_args_list, [unittest.mock.call('deployment', 'collector')])

    @unittest.skipIf(sys.platform == 'win32', 'Linux flock test')
    def test_second_lock_is_refused(self):
        import fcntl
        with tempfile.TemporaryDirectory() as tmp, patch.object(app, 'ROOT', Path(tmp)):
            with (Path(tmp) / '.lock').open('a') as lock:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                output = io.StringIO()
                with patch.object(sys, 'argv', ['helper']), patch.object(sys, 'stdin', io.StringIO('{}')), contextlib.redirect_stdout(output):
                    self.assertEqual(app.main(), 1)
                self.assertEqual(json.loads(output.getvalue())['error'], 'BlockingIOError')


if __name__ == '__main__':
    unittest.main()
