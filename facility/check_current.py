"""자체 실행기의 대기 시간이 지난 뒤 최신 배포 버전을 다시 확인합니다."""
import json
import os
from pathlib import Path
import subprocess
import urllib.request

req = urllib.request.Request(
    'https://api.github.com/repos/KT-Avocado-ColdGuard/coldguard-deploy/contents/facility/releases/site01.json?ref=main',
    headers={'Authorization': 'Bearer ' + os.environ['GH_TOKEN'],
             'Accept': 'application/vnd.github+json', 'User-Agent': 'coldguard-cd'})
with urllib.request.urlopen(req, timeout=30) as response:
    latest = json.load(response)['sha']
local = subprocess.check_output(['git', 'rev-parse', 'HEAD:facility/releases/site01.json'], text=True).strip()
current = latest == local
with open(os.environ['GITHUB_OUTPUT'], 'a') as output:
    output.write('current=' + str(current).lower() + '\n')
print('Release is current' if current else 'Skipped: newer facility release already exists')
