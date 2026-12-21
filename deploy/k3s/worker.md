# API와 Worker 전환

API와 Worker는 같은 앱 이미지와 DB를 사용하고 별도 프로세스로 실행한다. API는 HTTP 요청과 알림 outbox·환불 요청의 DB 저장을 맡는다. Worker는 정기 업무, Outbox 발송·결과 조회, 재입고 알림, 결제·환불 복구와 정산·정리를 실행한다. API에서 저장한 일반 알림과 환불 요청은 Worker가 주기적으로 조회해 처리한다. 휴대폰 인증 SMS는 요청 중에 발송한다.

## 실행 모드와 리소스

[배포 설정](background-mode.json)은 `enabled: true`로 Worker를 분리한다. 로컬과 테스트에서는 별도 설정이 없으면 API 프로세스에서 백그라운드 작업도 실행한다.

| 배포 모드 | API의 `APP_BACKGROUND_ENABLED` | Worker Pod 수 | 알림·환불 처리 |
| --- | --- | --- | --- |
| 분리(`true`) | `false` | 1 | Worker가 DB에 저장된 요청을 조회해 실행 |
| 통합(`false`) | `true` | 0 | API에서 커밋 직후 실행을 시도하고 배치로 누락분 처리 |

실제 반영 여부는 Argo CD의 동기화 커밋과 Pod 상태를 함께 확인한다. GitOps 브랜치에 게시한 커밋을 Argo CD가 적용했는지 확인하고, API와 Worker가 같은 이미지 다이제스트로 실행되는지 비교한다.

```bash
sudo k3s kubectl -n happygallery get deployment app worker
sudo k3s kubectl -n happygallery get pods -o custom-columns='POD:.metadata.name,READY:.status.containerStatuses[*].ready,IMAGE:.status.containerStatuses[*].imageID'
```

일반 알림은 기본 5초 간격으로 발송 대상을 찾는다. 발송 결과 조회 작업은 기본 10초 간격으로 실행하고 각 건은 접수 후 30초부터 조회한다. 환불 복구 배치는 매분 실행한다. 이 주기는 처리 완료 시한을 보장하지 않는다.

분리 모드의 Worker는 Pod 1개를 `Recreate` 방식으로 배포한다. 메모리 요청 512Mi·상한 1Gi, CPU 요청 100m·상한 1코어다. API와 앱 이미지 및 미디어 PVC를 공유하고 업무 HTTP 포트는 닫는다(`SERVER_PORT=-1`). 관리 포트 8081에는 내부 Prometheus가 접근한다. `prod` 단일 프로필과 기존 보안 검사는 유지한다. Flyway는 API만 실행하고 Argo CD는 API 준비 후 Worker를 시작한다.

DB 커넥션은 기본 API 12 + Worker 4 = 최대 16개다. 롤링 배포 중 이전 버전과 새 버전의 API가 함께 있으면 기본 최대 28개에 도구·운영 세션이 추가된다. 실제 설정에 맞춰 다시 계산한다. 호스트·DB를 공유하므로 노드 장애와 DB 부하·락 경합도 공유한다.

## 통합 모드에서 분리 모드로 전환

1. Python 도구와 최신 [호스트 실행기](cicd.md#3-호스트-실행기-설치)를 준비하고 현재 배포·백업·복구 상태를 확인한다.
2. 운영 서버에서 `sudo k3s kubectl top nodes`, `sudo k3s kubectl -n happygallery top pods`, `free -h`, `sudo k3s kubectl describe node`로 실제 사용량과 리소스 요청량을 확인한다. Worker의 리소스 상한과 롤링 배포 중 추가로 실행할 API Pod까지 고려한다. DB `max_connections`·Hikari 사용률도 확인한다. 부족하면 통합 모드를 유지한다.
3. `deploy/k3s/background-mode.json`을 `{"enabled": true}`로 바꾸는 별도 PR을 검증·병합한다. CI·호스트가 같은 설정 파일에서 렌더링하므로 환경별로 역할을 따로 지정하지 않는다.
4. PreSync는 공유 PVC의 배포 잠금을 잡는다. Sync는 API 업무 스케줄러를 끄고 API의 Flyway 실행과 상태 확인을 마친 뒤 Worker를 시작한다. PostSync는 API·Worker의 이미지와 실행 수, 기존 Pod 종료 여부, 공개 URL 응답을 확인한 뒤 잠금을 해제한다. 실패한 혼합 상태에서는 잠금을 유지한다.
5. API·Worker 각 1개, Prometheus의 Worker 수집 상태(`UP`), 미처리 알림 감소와 환불·시간 단위 배치의 성공 지표를 확인한다. API p95·Hikari·메모리를 전환 전과 비교한다.

`APP_BACKGROUND_ENABLED=false`는 업무 스케줄러와 즉시 비동기 발송을 끈다. 일반 알림 저장과 운영 지표 갱신은 유지한다. Worker는 `true`로 실행한다. 잘못된 불리언 값을 지정하면 기동에 실패한다.

배포 중에도 `OperationalBacklogMetrics`는 기본 15초 간격으로 결제·주문 승인·예약 취소 후속 작업·스마트스토어 주문 처리·환불·알림의 미처리 현황을 조회한다. 지표가 갱신돼도 업무 배치가 실행됐다고 볼 수 없다. 지표가 끊기면 수집 대상과 DB 조회 오류를 확인하고, 지표가 갱신되는데 대기 시간이 늘면 Worker 기동 여부와 배치 일시 정지 상태를 확인한다.

## 유지보수와 복구

키/DB/Redis 자격 증명 회전, DB·미디어 복원, 이미지 롤백 전에 Argo CD 자동 동기화를 끄고 Worker부터 중지한다.

```bash
sudo k3s kubectl -n happygallery scale deployment/worker --replicas=0
sudo k3s kubectl -n happygallery wait --for=delete pod \
  -l app.kubernetes.io/name=worker --timeout=120s
```

스크립트는 Worker의 목표 Pod 수가 0이고 기존 Pod가 없어야 쓰기를 시작한다. 상태 조회 실패를 Worker 없음으로 처리하지 않는다. API 중지·백업·대사 절차도 그대로 수행한다. 자격 증명 회전 후 새 Secret·API를 확인하고 Worker Pod 한 개를 다시 띄워 상태와 배치 실행을 확인한다. 실패 시 Worker는 중지 상태로 유지한다.

분리 모드에서 이미지를 롤백하거나 복원한 릴리스를 활성화할 때는 Worker에도 보관한 앱 이미지 다이제스트를 적용하고 API 준비가 끝난 뒤 실행한다. 실행 모드가 다르면 이미지만 롤백할 수 없다. 모드 변경은 GitOps 배포 절차를 따른다. DB 복원 후 기존 PG·알림·개인정보 요청 대사를 마치기 전에는 Worker를 시작하지 않는다.

통합 모드로 돌아가려면 `enabled: false` PR을 배포한다. Argo CD는 Worker를 먼저 축소하고 API 업무 스케줄러를 켠다. PostSync는 이전 Worker 종료 후 잠금을 해제한다. Pod 수만 수동으로 조정해 역할을 바꾸지 않는다.

온라인 백업은 기존 미디어 삭제 보호·DB 스냅샷을 유지한다. Worker도 공유 PVC 잠금을 사용하며 앱 이미지 아카이브 하나로 두 프로세스를 복구한다. 파일 잠금과 RWO 공유는 단일 노드 k3s 전용이다.

## 관측과 검증

배치 지표는 `background_enabled!="false"`로 API 초기값을 제외하고 라벨이 없는 기존 통합 모드 지표도 포함한다. Worker는 `happygallery-worker` 수집 작업과 `WorkerDown` 경보로 확인한다. 비활성 모드는 수집 대상 목록이 비어 있어 WorkerDown이 발생하지 않는다.

`validate.sh`와 `deploy/k3s/scripts/python_tests/test_worker.py`는 통합·분리 모드의 매니페스트 생성, 유지보수 차단, 이전 Worker 종료 실패와 복구 이미지 다이제스트를 검증한다. Prometheus 규칙은 CI의 `promtool test rules monitoring/alerts.test.yml`로 검증한다. 실제 배포 시에는 서버 리소스와 DB 부하, systemd 서비스 상태, Argo CD 동기화 결과를 별도로 확인한다.
