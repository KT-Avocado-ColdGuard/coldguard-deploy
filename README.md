# coldguard-deploy

중앙(EKS)에서 실행하는 ColdGuard 애플리케이션의 배포 매니페스트를 두는 **비공개** 저장소입니다.

인프라 매니페스트와 Argo CD Application 정의는 공개 저장소 `coldguard-gitops`에서 관리합니다. 이 저장소에는 ECR 이미지 주소처럼 **AWS 계정 ID가 들어가는 파일만** 둡니다. 공개 저장소에 계정 ID를 두지 않는다는 팀 원칙을 지키기 위해서입니다. (CI는 GitHub Variables로, 시설 배포는 비공개 온프렘 저장소로 같은 원칙을 지키고 있습니다.)

<br>

## 구조

```text
central-worker/      중앙 수집 워커 (중앙 MQTT → 중앙 MySQL)
  statefulset.yaml   파드 이름을 MQTT 클라이언트 ID로 쓰기 위해 StatefulSet 사용
  hpa.yaml           CPU 사용률로 2~4개 자동 조절
  service.yaml       헤드리스 서비스, /metrics(9203) 조회용
```

제어 API(`control-api/`)도 구현되면 같은 방식으로 이 저장소에 추가합니다.

<br>

`ops/`는 Argo CD가 감시하지 않는 수동 실행 파일 폴더입니다.

```text
ops/
  recover-central-worker.yaml   워커 세션 회수 Job (사용법은 파일 위 주석)
```

<br>

## 배포 흐름

1. `coldguard-apps` main에 머지하면 CI가 공용 이미지를 빌드·검사해 ECR에 커밋 SHA 태그로 올립니다.
2. 이 저장소의 `statefulset.yaml`에서 `image:` 줄의 SHA를 새 값으로 바꿔 반영합니다.
3. Argo CD가 1~3분 안에 변경을 감지해 EKS에 반영합니다.

Argo CD Application 정의(`coldguard-gitops/argocd/<앱>.yaml`)가 이 저장소의 폴더를 가리킵니다.

<br>

## 새 이미지 SHA 확인

```bash
aws ecr describe-images --repository-name coldguard-prod-central-worker \
  --query 'sort_by(imageDetails,&imagePushedAt)[-1].imageTags[0]' --output text
```

CI 실행 결과물(`ci-evidence-*`)의 `published-images.csv`에도 같은 값이 있습니다.

<br>

## 원칙

- 비밀번호·토큰은 이 저장소에도 넣지 않습니다. 쿠버네티스 Secret으로 따로 만듭니다.
  - `central-worker-mqtt` (key: `password`): 중앙 Mosquitto `central-worker` 계정 비밀번호
  - `mysql-auth` (key: `worker-password`): 중앙 MySQL `coldguard_worker` 계정 비밀번호
- 이미지 태그는 커밋 SHA만 사용합니다. `latest`처럼 바뀌는 태그는 쓰지 않습니다.
- Argo CD는 읽기 전용 토큰으로 이 저장소를 읽습니다. 토큰을 교체할 때는 `argocd` 네임스페이스의 저장소 Secret만 갱신합니다.

<br>

## 장애 대응: 워커 세션 회수

DB 장애 중에 HPA가 늘어난 워커 파드(2·3번)를 줄이면, 그 파드가 저장하지 못한 메시지가 중앙 Mosquitto의 해당 파드 세션에 남습니다. 파드 로그에 `drain_timeout`이 남고 종료 코드는 1입니다.

1. DB가 복구됐는지 확인합니다.
2. 같은 이름의 워커 파드가 떠 있지 않은지 확인합니다. 떠 있으면 그 파드가 알아서 처리하므로 회수할 필요가 없습니다.
3. `ops/recover-central-worker.yaml` 주석대로 회수 Job을 실행합니다. 로그가 `recover_start` → `drain_done`이면 성공입니다.
