"""비공개 시설 배포 정보를 검증하고, 필요한 경우 SSH 접속용 인벤토리를 작성합니다."""
import json
import os
from pathlib import Path
import re
import shlex
import sys

REGISTRY = '921677330384.dkr.ecr.ap-northeast-2.amazonaws.com'
SERVICES = {'collector', 'controller', 'field-web'}


def validate(data):
    if not isinstance(data, dict) or data.get('schema_version') != 1:
        raise ValueError('Invalid release schema')
    if data.get('source_repository') != 'KT-Avocado-ColdGuard/coldguard-apps':
        raise ValueError('Unexpected source repository')
    if not re.fullmatch('[0-9a-f]{40}', data.get('source_sha', '')):
        raise ValueError('Invalid source SHA')
    if not re.fullmatch(r'https://github\.com/KT-Avocado-ColdGuard/coldguard-apps/actions/runs/[0-9]+',
                        data.get('ci_run_url', '')):
        raise ValueError('Invalid CI link')
    images = data.get('app_images')
    if not isinstance(images, dict) or set(images) != SERVICES:
        raise ValueError('Expected exactly three facility images')
    for name, image in images.items():
        if not isinstance(image, str) or not re.fullmatch(
                re.escape(REGISTRY + '/coldguard-prod-' + name) + r'@sha256:[0-9a-f]{64}', image):
            raise ValueError('Unexpected image repository or digest')
    return data


def make_inventory(host, key, hosts_file):
    if not re.fullmatch('[a-zA-Z0-9][a-zA-Z0-9.-]*', host):
        raise ValueError('Invalid facility host')
    paths = [Path(key), Path(hosts_file)]
    if any(not p.is_absolute() or not p.is_file() for p in paths):
        raise ValueError('SSH key and known_hosts must be existing absolute file paths')
    options = '-o BatchMode=yes -o StrictHostKeyChecking=yes -o IdentitiesOnly=yes '
    options += '-o UserKnownHostsFile=' + shlex.quote(hosts_file)
    return {'all': {'children': {'onprem': {'hosts': {'facility-01': {
        'ansible_host': host, 'ansible_user': 'cg-deploy', 'ansible_connection': 'ssh',
        'ansible_become': False, 'ansible_python_interpreter': '/usr/bin/python3',
        'ansible_private_key_file': key, 'ansible_ssh_common_args': options}}}}}}


def main():
    try:
        data = validate(json.loads(Path('facility/releases/site01.json').read_text()))
        os.umask(0o077)
        reports = Path('reports')
        reports.mkdir(exist_ok=True)
        Path('reports/app-release.json').write_text(json.dumps({'app_images': data['app_images']}))
        print('Release validation OK: ' + data['source_sha'])
        if len(sys.argv) == 2 and sys.argv[1] == '--inventory':
            value = make_inventory(os.environ['FACILITY_HOST'], os.environ['FACILITY_SSH_KEY_PATH'],
                                   os.environ['FACILITY_KNOWN_HOSTS_PATH'])
            Path('reports/inventory.json').write_text(json.dumps(value))
        elif len(sys.argv) != 1:
            raise ValueError('Unexpected arguments')
        return 0
    except Exception as exc:
        print('Release preparation failed: ' + type(exc).__name__)
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
