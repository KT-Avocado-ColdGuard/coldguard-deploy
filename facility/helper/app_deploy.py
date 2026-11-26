#!/usr/bin/python3 -I
"""시설에 이미 존재하는 Deployment 세 개만 수정하며 Secret / PVC / Service는 변경하지 않습니다.

시설에서 Python 표준 라이브러리와 k3s kubectl을 사용해 실행합니다.
스냅샷은 시설에서 root만 읽을 수 있도록 보관하며 환경 변수 값이 포함될 수 있습니다.
"""
import copy
import datetime as dt
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import uuid

NAMESPACE = 'coldguard'
SERVICES = ('collector', 'controller', 'field-web')
MODULES = {'collector': 'collector.data_collector',
           'controller': 'controller.controller_svc',
           'field-web': 'field_web.field_web'}
ROOT = Path('/var/lib/coldguard/app-deployments')
FIXED_KUBECTL = ('/usr/local/bin/kubectl', '--kubeconfig=/etc/coldguard/deploy-kubeconfig')
IMAGE = re.compile(r'^921677330384\.dkr\.ecr\.ap-northeast-2\.amazonaws\.com/'
                   r'coldguard-prod-(collector|controller|field-web)'
                   r'(?::[0-9a-f]{40}|@sha256:[0-9a-f]{64})$')


class DeployError(Exception):
    pass


class Kube:
    def __init__(self):
        self.argv = list(FIXED_KUBECTL)

    def run(self, *args, timeout=60):
        proc = subprocess.run(self.argv + ['-n', NAMESPACE] + list(args),
                              text=True, capture_output=True, timeout=timeout)
        if proc.returncode:
            # kubectl patch 오류에 환경 변수 값이 포함될 수 있으므로 상세 내용은 출력하지 않습니다.
            raise DeployError('kubectl command failed: ' + ' '.join(args[:2]))
        return proc.stdout

    def get(self, kind, name):
        return json.loads(self.run('get', kind, *([name] if name else []), '-o', 'json'))

    def patch(self, name, body):
        return json.loads(self.run('patch', 'deployment', name, '--type=strategic',
                                   '-p', json.dumps(body), '-o', 'json'))

    def rollout(self, name, timeout):
        self.run('rollout', 'status', 'deployment/' + name,
                 '--timeout=' + str(timeout) + 's', timeout=timeout + 30)


def container(deployment, name):
    found = [c for c in deployment['spec']['template']['spec']['containers'] if c['name'] == name]
    if len(found) != 1:
        raise DeployError('Expected container missing: ' + name)
    return found[0]


def validate_images(images):
    if not isinstance(images, dict) or set(images) != set(SERVICES):
        raise DeployError('Provide all three app_images; central-worker is not a facility target')
    for name, image in images.items():
        match = IMAGE.fullmatch(image) if isinstance(image, str) else None
        if not match or match.group(1) != name:
            raise DeployError('Use matching ECR repository and full commit SHA or digest: ' + name)


def check_live(kube, name):
    obj = kube.get('deployment', name)
    spec = obj['spec']
    if spec.get('replicas', 1) != 1 or spec.get('strategy', {}).get('type') != 'Recreate':
        raise DeployError('Expected replicas=1 and strategy=Recreate: ' + name)
    container(obj, name)
    if spec.get('paused'):
        raise DeployError('Deployment is paused: ' + name)
    status = obj.get('status', {})
    if status.get('observedGeneration', 0) < obj['metadata']['generation'] or status.get('updatedReplicas', 0) != 1 or status.get('readyReplicas', 0) != 1 or status.get('availableReplicas', 0) != 1:
        raise DeployError('Deployment must be stable and Ready before changing: ' + name)
    # 기존 참조를 유지하며 Secret / ConfigMap / PVC API를 직접 조회하지 않습니다.
    return obj


def desired_template(obj, name, image):
    template = copy.deepcopy(obj['spec']['template'])
    target = container({'spec': {'template': template}}, name)
    target.update(image=image, command=['python', '-m', MODULES[name]], args=[])
    return template


def same_template(left, right):
    # Kubernetes 조회 결과에서 빈 args가 생략되므로, 누락된 값과 빈 목록을 동일하게 처리합니다.
    def normalize(value):
        value = copy.deepcopy(value)
        for item in value['spec']['containers']:
            if not item.get('args'):
                item.pop('args', None)
        return value
    return normalize(left) == normalize(right)


def apply_one(kube, name, previous, target_template, timeout):
    # 현재 환경 변수 / 보안 설정 / 볼륨 / 프로브를 유지하고, 동시 변경이 감지되면 중단합니다.
    current = kube.get('deployment', name)
    if current['metadata']['resourceVersion'] != previous['metadata']['resourceVersion']:
        raise DeployError('Deployment changed since preflight; rerun plan: ' + name)
    target = container({'spec': {'template': target_template}}, name)
    patch = {'metadata': {'resourceVersion': current['metadata']['resourceVersion']},
             'spec': {'template': {'spec': {'containers': [{
                 'name': name, 'image': target['image'],
                 'command': target.get('command'), 'args': target.get('args')} ]}}}}
    kube.patch(name, patch)
    kube.rollout(name, timeout)


def write_private(path, data):
    temporary = path.with_suffix('.tmp')
    fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, 'w', encoding='utf-8') as output:
        json.dump(data, output, ensure_ascii=False, indent=2)
    os.replace(temporary, path)


def load_backup(path):
    root = ROOT.resolve()
    target = Path(path).resolve()
    if target.parent != root:
        raise DeployError('Backup must be a direct child of ' + str(root))
    data = json.loads((target / 'snapshot.json').read_text(encoding='utf-8'))
    if data.get('namespace') != NAMESPACE or set(data.get('before', {})) != set(SERVICES):
        raise DeployError('Invalid backup')
    return target, data


def rollback(kube, directory, data, timeout):
    restored = []
    # 역순으로 처리하며 이번 실행에서 변경한 이미지 / 실행 명령 / 인자만 복원합니다.
    for name in reversed(data.get('attempted', [])):
        current = kube.get('deployment', name)
        old = data['before'][name]
        original = old['spec']['template']
        live = current['spec']['template']
        if same_template(live, original):
            continue
        # Deployment 컨트롤러의 pod-template-hash 주석이 있는 경우 이를 무시합니다.
        expected = data['targets'][name]
        if not same_template(live, expected):
            raise DeployError('Concurrent template change; manual review required: ' + name)
        apply_one(kube, name, current, original, timeout)
        restored.append(name)
    data['restored'] = restored
    write_private(directory / 'snapshot.json', data)
    return restored


def validate_request(request):
    if not isinstance(request, dict):
        raise DeployError('Request must be a JSON object')
    if set(request) - {'mode', 'images', 'backup_dir', 'timeout'}:
        raise DeployError('Unexpected request fields')
    if request.get('mode', 'plan') not in ('plan', 'apply', 'rollback'):
        raise DeployError('Invalid mode')
    timeout = request.get('timeout', 180)
    if isinstance(timeout, bool) or not isinstance(timeout, int) or not 30 <= timeout <= 1800:
        raise DeployError('Timeout must be an integer between 30 and 1800')
    if 'backup_dir' in request and not isinstance(request['backup_dir'], str):
        raise DeployError('Invalid backup directory')


def read_request():
    if len(sys.argv) != 1:
        raise DeployError('Arguments are forbidden; send JSON through stdin')
    raw = sys.stdin.read(65537)
    if len(raw) > 65536:
        raise DeployError('Request is too large')
    request = json.loads(raw)
    validate_request(request)
    return request


def execute(request, kube):
    validate_request(request)
    mode = request.get('mode', 'plan')
    timeout = int(request.get('timeout', 180))
    if mode not in ('plan', 'apply', 'rollback') or not 30 <= timeout <= 1800:
        raise DeployError('Invalid mode or timeout')
    if mode == 'rollback':
        directory, data = load_backup(request.get('backup_dir', ''))
        restored = rollback(kube, directory, data, timeout)
        return {'changed': bool(restored), 'mode': mode, 'restored': restored, 'backup_dir': str(directory)}
    images = request.get('images', {})
    validate_images(images)
    # 자동 확장기가 세 Deployment를 변경하는 작업과 충돌하지 않도록 확인합니다.
    hpas = kube.get('hpa', '')
    if any(h.get('spec', {}).get('scaleTargetRef', {}).get('name') in SERVICES
           and h.get('spec', {}).get('scaleTargetRef', {}).get('kind') == 'Deployment'
           for h in hpas.get('items', [])):
        raise DeployError('Facility app has HPA; coordinate scaling before deployment')
    before = {name: check_live(kube, name) for name in SERVICES}
    targets = {name: desired_template(before[name], name, images[name]) for name in SERVICES}
    changes = [name for name in SERVICES if not same_template(before[name]['spec']['template'], targets[name])]
    summary = {'mode': mode, 'changed': False, 'would_change': changes,
               'images': {name: {'before': container(before[name], name)['image'],
                                 'after': images[name]} for name in SERVICES}}
    if mode == 'plan' or not changes:
        return summary
    stamp = dt.datetime.now(dt.timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    directory = ROOT / (stamp + '-' + uuid.uuid4().hex[:8])
    directory.mkdir(mode=0o700, parents=True)
    os.chmod(directory, 0o700)
    data = {'namespace': NAMESPACE, 'before': before, 'targets': targets, 'attempted': []}
    write_private(directory / 'snapshot.json', data)
    try:
        for name in changes:
            data['attempted'].append(name)
            write_private(directory / 'snapshot.json', data)
            apply_one(kube, name, before[name], targets[name], timeout)
    except Exception:
        # 실행 기록은 시설에 보관하고, 실패하면 다음 서비스 배포를 진행하지 않습니다.
        try:
            rollback(kube, directory, data, timeout)
            outcome = 'rollback succeeded'
        except Exception:
            outcome = 'rollback incomplete; operator review required'
        raise DeployError('Deployment failed; ' + outcome + '; backup_dir=' + str(directory)) from None
    summary.update(changed=True, backup_dir=str(directory))
    return summary


def main():
    try:
        import fcntl
        request = read_request()
        os.umask(0o077)
        ROOT.mkdir(mode=0o700, parents=True, exist_ok=True)
        with (ROOT / '.lock').open('a') as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            result = execute(request, Kube())
        print(json.dumps(result), flush=True)
        return 0
    except Exception as exc:
        # 요청 본문 / kubeconfig 내용 / 하위 프로세스의 원본 오류는 출력하지 않습니다.
        message = str(exc) if isinstance(exc, DeployError) else type(exc).__name__
        print(json.dumps({'changed': False, 'error': message}), flush=True)
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
