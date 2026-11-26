# 시설 자동 배포

이 디렉터리는 비공개 coldguard-deploy 전용입니다. 계정 ID를 고정한 helper가 있으므로 공개 IaC 저장소에 그대로 복사하지 않습니다. Argo CD는 central-worker/와 control-api/만 감시하므로 facility/는 중앙 배포 대상이 아닙니다.

## 역할

- helper/app_deploy.py: 시설에 관리자가 설치하는 root 소유 실행 파일의 원본
- playbooks/deploy-apps.yml: SSH cg-deploy 계정으로 고정 helper를 호출. 전체 become을 사용하지 않음
- prepare_release.py: 게시 버전 및 SSH 설정 검증
- releases/site01.json: 앱 CI가 자동 생성하는 시설 버전 파일. 최초에는 없으며 수동으로 임의 생성하지 않음
- .github/workflows/deploy-facility.yml: 버전 파일의 main 변경으로 자동 실행

시설 helper는 인자를 받지 않고 표준입력의 JSON만 읽습니다. 허용 필드는 mode / images / backup_dir / timeout이며 kubectl 입력은 거부합니다. Namespace, 세 Deployment와 컨테이너 이름, 실행 모듈, registry, kubectl 및 kubeconfig가 코드에 고정돼 있습니다.

## 관리자 설치

기존 테스트용 helper를 원본 저장소에서 임시 복사하는 방식과 다릅니다. 관리자가 이 비공개 저장소의 검토된 커밋을 받은 다음 실행합니다.

```bash
python3 -m unittest discover -s facility/tests -v
sudo install -o root -g root -m 0755 facility/helper/app_deploy.py /usr/local/sbin/coldguard-app-deploy
sudo head -n 1 /usr/local/sbin/coldguard-app-deploy
sudo stat -c '%U:%G %a %n' /usr/local/sbin/coldguard-app-deploy /etc/coldguard/deploy-kubeconfig
```

첫 줄은 #!/usr/bin/python3 -I 입니다. helper와 상위 디렉터리는 cg-deploy가 수정할 수 없어야 합니다. kubeconfig는 root:root 0600이며 관리자 kubeconfig가 아니라 coldguard/cg-deploy SA 인증이어야 합니다.

sudoers는 관리자가 visudo로 검토합니다. 인자를 허용하지 않는 형식은 다음과 같습니다.

```text
cg-deploy ALL=(root) NOPASSWD: /usr/local/sbin/coldguard-app-deploy ""
```

호출 예:

```bash
sudo -n /usr/local/sbin/coldguard-app-deploy < request.json
```

request.json은 경로 인자가 아니라 shell이 표준입력으로 보내는 파일입니다. 요청에 kubectl이나 임의 명령을 넣을 수 없습니다. sudo python / 임시 helper 실행 / 전체 sudo 권한은 필요하지 않습니다.

## Kubernetes 권한

- coldguard Namespace의 collector / controller / field-web Deployment get, patch
- rollout status를 위한 Deployment list/watch: resourceNames와 kubectl의 metadata.name 필터 호환성 확인
- HPA list: 해당 세 서비스에 HPA가 연결돼 있으면 배포 중단
- 운영 확인용 Pod get/list/watch, pods/log get은 정책에 따라 별도 부여
- helper는 Secret / PVC / ConfigMap을 직접 조회하지 않음
- create/delete/update/scale/exec 권한은 요구하지 않음

Secret/PVC의 존재·Bound 상태를 직접 확인하던 사전 검사는 제거했습니다. 참조 자체는 현재 Deployment에서 그대로 보존합니다. 제한된 권한에서도 배포할 수 있지만, 그만큼 리소스 상태 확인은 관리자가 별도로 수행해야 합니다.

## 무인 접속 사전 확인

student의 cg-runner 실행 계정에서 SSH 키와 확인된 known_hosts를 사용합니다. StrictHostKeyChecking을 끄지 않습니다. 키 경로만 GitHub Variables로 지정하고 키 내용은 서버의 전용 계정이 관리합니다.

```bash
ansible-playbook -i 승인된_inventory facility/playbooks/deploy-apps.yml -e @승인된_이미지파일 -e app_mode=plan
```

새 경로에는 -k / -K / --ask-vault-pass를 사용하지 않습니다. 변경된 인증 경로에서 plan / apply / rollback / 재apply를 다시 검증해야 합니다. 기존 수동 경로 검증이 새 권한 검증까지 대신하지 않습니다.

## coldguard-deploy의 Actions 설정

Repository Variables:

| 이름 | 값 |
|---|---|
| FACILITY_CD_ENABLED | 준비와 권한 시험이 끝난 뒤 true. 미지정이면 시설 workflow 비활성 |
| FACILITY_HOST | 100.114.239.104 |
| FACILITY_SSH_KEY_PATH | cg-runner가 읽을 수 있는 SSH 개인키의 실제 절대 경로 |
| FACILITY_KNOWN_HOSTS_PATH | cg-runner의 확인된 known_hosts 실제 절대 경로 |

Repository Secret: DISCORD_WEBHOOK_URL. 기존 apps 저장소의 동명 Secret은 이 저장소로 자동 공유되지 않습니다.

Runner는 비공개 이 저장소에만 등록하고 labels self-hosted / linux / x64 / coldguard-facility를 부여합니다. PR 검증은 GitHub 제공 실행기에서 수행합니다. student 기존 IaC 계정/경로와 분리합니다. Runner에는 Python 3.11 이상, venv, SSH, Git과 패키지 설치용 네트워크가 필요합니다.

## 동작

앱 CI가 성공한 버전 파일을 main에 커밋하면 시설 workflow가 자동 실행됩니다. 두 번의 최신 release 확인으로 대기 중 뒤처진 실행은 건너뛰고, 시설별 concurrency와 helper flock으로 동시 배포를 방지합니다. superseded release 건너뜀은 배포 성공 알림을 보내지 않습니다. 수동 IaC 담당자는 앱 Deployment 교체 작업이 겹치지 않게 운영해야 합니다.

plan -> apply -> 재plan(would_change가 빈 목록인지 확인) 순서입니다. helper의 rollout 완료와 적용 버전 확인까지 성공하면 Discord에 알립니다. MQTT/DB 업무 기능 전체 성공을 주장하지 않습니다.

실패 시 helper가 이번 변경의 복구를 시도하고 결과를 오류로 반환합니다. 복구 성공도 배포 성공으로 표시하지 않습니다. 보고서에 backup_dir가 남습니다. SSH 단절이나 서버 강제 종료 시 자동 복구 완료를 보장하지 못하므로 실제 상태 확인 후 대응합니다.

로그 원문을 Discord로 보내지 않습니다. Ansible 결과 및 이미지 목록만 비공개 실행의 14일 보관 Artifact로 남깁니다. 실제 root snapshot이나 SSH 키, kubeconfig를 Artifact에 넣지 않습니다.

## 롤백

이번 실행이 기록한 실제 backup_dir를 사용합니다. DB/PVC 데이터 복원이 아닙니다.

```bash
ansible-playbook -i 승인된_inventory facility/playbooks/deploy-apps.yml -e app_mode=rollback -e app_confirm_apply=true -e app_backup_dir=/var/lib/coldguard/app-deployments/실제_실행번호
```

현재 자동 workflow는 release 파일 변경으로 실행합니다. 비상 수동 복구 시에는 자동 배포와 겹치지 않도록 먼저 담당자와 중단·재개를 조율합니다. 이후 운영할 버전을 release와 일치시키세요.
