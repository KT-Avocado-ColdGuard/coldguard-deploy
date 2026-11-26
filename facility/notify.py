"""인증정보나 앱 로그 원문 없이 시설 배포 결과만 알립니다."""
import json
import os
from pathlib import Path
import re
import urllib.request


def build_message(env, release):
    result = env["DEPLOY_RESULT"]
    if result == "success":
        title = "✅ 시설 배포 완료"
        status = "배포 설정 반영 및 Pod 준비 완료를 확인했습니다."
    elif result == "cancelled":
        title = "⚪ 시설 배포 취소"
        status = "실행이 취소되었습니다. 시설의 현재 상태와 복구 결과를 확인해 주세요."
    else:
        title = "❌ 시설 배포 실패"
        status = "배포 또는 사전 검증에 실패했습니다. 복구 성공 여부는 비공개 Actions 로그를 확인해 주세요."
    images = []
    image_values = release.get('app_images', {})
    if not isinstance(image_values, dict):
        image_values = {}
    for service in ("collector", "controller", "field-web"):
        value = image_values.get(service, "")
        if isinstance(value, str) and value:
            images.append("- " + value.rsplit("/", 1)[-1])
    return (
        f"## {title}\n\n"
        "- 대상: facility-01 / site01\n"
        "- 서비스: collector / controller / field-web\n"
        f"- 상태: {status}\n"
        f"- 앱 커밋 SHA: `{release.get('source_sha', '확인 불가')}`\n"
        f"- 배포 설정 커밋 SHA: `{env['DEPLOY_COMMIT']}`\n"
        f"- 실행 결과: <{env['RUN_URL']}>\n\n"
        + ("**배포 대상 이미지**\n" + "\n".join(images) + "\n\n" if images else "")
        + "※ 배포 상태 확인 결과입니다. 측정값 저장 / 웹 조작 / 명령 왕복은 별도로 확인해 주세요."
    )


def main():
    url = os.environ.get("DISCORD_WEBHOOK_URL", "")
    if not re.fullmatch(r"https://(?:discord|discordapp)\.com/api(?:/v[0-9]+)?/webhooks/[0-9]+/[^/?\s]+", url):
        print("Missing or invalid Discord webhook Secret")
        return 1
    try:
        release = json.loads((Path(__file__).parent / "releases/site01.json").read_text(encoding="utf-8"))
        if not isinstance(release, dict):
            release = {}
    except (OSError, ValueError):
        release = {}
    req = urllib.request.Request(
        url,
        data=json.dumps({"content": build_message(os.environ, release), "allowed_mentions": {"parse": []}}).encode("utf-8"),
        method="POST",
        headers={"Content-Type": "application/json", "User-Agent": "ColdGuard-CD"},
    )
    try:
        with urllib.request.urlopen(req, timeout=15) as response:
            if response.status not in (200, 204):
                raise ValueError("Unexpected response")
        print("Deployment notification sent")
        return 0
    except Exception as exc:
        print("Notification failed: " + type(exc).__name__)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
