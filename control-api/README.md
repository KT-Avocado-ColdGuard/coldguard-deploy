# control-api (중앙 통제 API)

Argo CD Application `control-api`(coldguard-gitops `argocd/control-api.yaml`)가 이 폴더를 coldguard 네임스페이스에 배포한다. `*.md`는 배포 대상에서 빠진다.

- 코드: coldguard-apps `control_api/` (엔드포인트·상태·오류는 그 README)
- tailnet 노출: coldguard-gitops `infra/aws/ingress/control-api.yaml` (Tailscale Ingress → Service `control-api:80`)
- 수신 허용(NetworkPolicy): Tailscale Ingress 프록시 → 8000, Prometheus agent → 9204. 통제 API는 MySQL 3306, Mosquitto 1883으로 나간다.

## Secret (Git에 넣지 않는다, 배포 전에 만든다)
| 이름 | 키 | 내용 |
|---|---|---|
| `control-api-mqtt` | `password` | 중앙 Mosquitto `control-api` 계정 비밀번호 |
| `control-api-keys` | `keys.json` | API 키 목록(JSON 배열) |
| `mysql-auth` | `api-password` | 이미 있음(DB 계정 `coldguard_api`) |

```bash
# MQTT 비밀번호: 화면에 표시하지 않고 입력받는다.
read -rsp 'control-api MQTT 비밀번호: ' MQ_PASS; echo
kubectl -n coldguard create secret generic control-api-mqtt --from-literal=password="$MQ_PASS"
unset MQ_PASS

# API 키: 홈 폴더의 coldguard-api-keys에 키별 파일과 keys.json을 만든다(저장소 밖, 커밋 금지).
mkdir -p ~/coldguard-api-keys && cd ~/coldguard-api-keys
for name in kt-ui admin kt-load; do openssl rand -hex 32 > "$name.key"; done
printf '[\n {"name":"kt-ui","key":"%s","scope":"command","sites":["site01"]},\n {"name":"admin","key":"%s","scope":"command","sites":["site01"]},\n {"name":"kt-load","key":"%s","scope":"read","sites":["site01"]}\n]\n' \
  "$(cat kt-ui.key)" "$(cat admin.key)" "$(cat kt-load.key)" > keys.json
kubectl -n coldguard create secret generic control-api-keys --from-file=keys.json=keys.json
cd -

kubectl -n coldguard get secret control-api-mqtt control-api-keys
```
- kt-ui: 관제 UI 서버용(명령 가능). admin: 비상 A(관리자 CLI)용. kt-load: 부하 시험기용(조회만, 시나리오가 정해지면 바꾼다).
- 키는 사용하는 담당에게만 따로 전달한다. 채팅·저장소·로그에 붙이지 않는다.

## 키 바꾸기·추가 (예: site02 배포 후 권한 추가)
keys.json을 고친 뒤 Secret을 다시 만들고 파드를 다시 시작한다(키는 기동할 때 읽는다).
```bash
cd ~/coldguard-api-keys
kubectl -n coldguard create secret generic control-api-keys --from-file=keys.json=keys.json --dry-run=client -o yaml | kubectl apply -f -
kubectl -n coldguard rollout restart deployment/control-api
kubectl -n coldguard rollout status deployment/control-api
cd -
```
키 파일 형식이 틀리면 새 파드가 뜨지 않고(로그 `control_api_config_error`) 기존 파드가 계속 응답한다.

## 새 버전 배포
deployment.yaml의 image 줄 SHA만 coldguard-apps main CI가 올린 SHA로 바꿔 push한다. 교체 중에도 새 파드가 준비된 뒤 기존 파드가 내려간다.

## 확인
```bash
kubectl -n coldguard get deploy,pods,svc -l app.kubernetes.io/name=control-api
kubectl -n coldguard get ingress control-api-tailnet
kubectl -n coldguard logs deploy/control-api --tail=20     # control_api_start, control_api_mqtt_connect(Success)

# 클러스터 밖에서 확인(포트 포워딩, 다른 터미널에서 켜 둔다)
kubectl -n coldguard port-forward svc/control-api 18080:80
curl -s http://localhost:18080/readyz
curl -s -H "Authorization: Bearer $(cat ~/coldguard-api-keys/admin.key)" http://localhost:18080/api/v1/me
curl -s -H "Authorization: Bearer $(cat ~/coldguard-api-keys/admin.key)" http://localhost:18080/api/v1/devices
```
