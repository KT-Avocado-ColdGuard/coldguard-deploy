"""배포 상태만 알리며 애플리케이션 로그 원문이나 인증정보는 포함하지 않습니다."""
import json
import os
import urllib.error
import urllib.request
import re


def main():
    url = os.environ.get('DISCORD_WEBHOOK_URL', '')
    if not re.fullmatch(r'https://(?:discord|discordapp)\.com/api(?:/v[0-9]+)?/webhooks/[0-9]+/[^/?\s]+', url):
        print('Missing or invalid Discord webhook Secret')
        return 1
    result = os.environ['DEPLOY_RESULT']
    status = '배포 및 rollout 확인 성공 / 업무 기능은 별도 확인' if result == 'success' else '배포 실패 / 복구 결과는 비공개 실행 로그 확인'
    message = ('[시설 배포] facility-01 / site01\n대상: collector / controller / field-web\n'
               + '결과: ' + status + '\n배포 저장소 커밋: ' + os.environ['DEPLOY_COMMIT']
               + '\n' + os.environ['RUN_URL'])
    body = json.dumps({'content': message, 'allowed_mentions': {'parse': []}}).encode()
    req = urllib.request.Request(url, data=body, method='POST',
                                 headers={'Content-Type': 'application/json', 'User-Agent': 'ColdGuard-CD'})
    try:
        with urllib.request.urlopen(req, timeout=15) as response:
            if response.status not in (200, 204):
                raise ValueError('Unexpected response')
        print('Deployment notification sent')
        return 0
    except Exception as exc:
        print('Notification failed: ' + type(exc).__name__)
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
