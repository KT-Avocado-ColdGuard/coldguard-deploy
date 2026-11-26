import importlib.util
from pathlib import Path
import tempfile
import unittest

spec = importlib.util.spec_from_file_location('prepare_release', Path(__file__).parents[1] / 'prepare_release.py')
app = importlib.util.module_from_spec(spec)
spec.loader.exec_module(app)


class ReleaseTests(unittest.TestCase):
    def release(self):
        return {'schema_version': 1, 'source_repository': 'KT-Avocado-ColdGuard/coldguard-apps',
                'source_sha': 'a' * 40,
                'ci_run_url': 'https://github.com/KT-Avocado-ColdGuard/coldguard-apps/actions/runs/123',
                'app_images': {s: app.REGISTRY + '/coldguard-prod-' + s + '@sha256:' + 'b' * 64 for s in app.SERVICES}}

    def test_release_validation(self):
        app.validate(self.release())

    def test_wrong_service_and_registry_rejected(self):
        value = self.release()
        value['app_images']['collector'] = 'other/image:latest'
        with self.assertRaises(ValueError):
            app.validate(value)

    def test_inventory_uses_key_and_strict_host_verification(self):
        with tempfile.TemporaryDirectory() as tmp:
            key, hosts = Path(tmp) / 'key', Path(tmp) / 'known_hosts'
            key.touch()
            hosts.touch()
            value = app.make_inventory('100.114.239.104', str(key.resolve()), str(hosts.resolve()))
            host = value['all']['children']['onprem']['hosts']['facility-01']
            self.assertEqual(host['ansible_user'], 'cg-deploy')
            self.assertFalse(host['ansible_become'])
            self.assertIn('StrictHostKeyChecking=yes', host['ansible_ssh_common_args'])

    def test_inventory_rejects_shell_text_and_missing_key(self):
        for host in ('host;id', '$(id)', '-option'):
            with self.assertRaises(ValueError):
                app.make_inventory(host, '/missing-key', '/missing-hosts')


if __name__ == '__main__':
    unittest.main()
