# API와 Worker 전환

같은 저장소·app 이미지·DB를 사용하고 실행 프로세스만 나눈다. API는 HTTP 요청과 알림 outbox·환불 요청의 DB 저장을 맡는다. Worker는 정기 업무, Outbox 발송·결과 조회, 재입고 알림, 결제·환불 복구와 정산·정리를 실행한다. API의 커밋 후 즉시 발송은 생략하고 기존 polling이 회수한다. Outbox는 기본 5초, 환불 복구는 매분이므로 즉시 처리 시점과 차이가 생긴다.

## 기본 상태와 자원

`background-mode.json`의 `enabled: false`가 기본이다. API는 기존 합본으로 실행하고 Worker는 0 replica다. local·테스트도 설정이 없으면 기존 합본을 유지한다.

Worker는 1 replica·Recreate, 메모리 요청 512Mi·상한 1Gi, CPU 요청 100m·상한 1코어다. API와 같은 app digest·미디어 PVC를 사용하고 업무 HTTP 포트는 닫는다(`SERVER_PORT=-1`). management 8081만 내부 Prometheus가 접근한다. `prod` 단일 프로필과 기존 보안 검사는 유지한다. Flyway는 API만 실행하고 Argo CD는 API 준비 후 Worker를 시작한다.

DB 커넥션은 기본 API 12 + Worker 4 = 최대 16개다. API rolling 중 구·신 API가 함께 있으면 기본 최대 28개에 도구·운영 세션이 추가된다. 실제 설정에 맞춰 다시 계산한다. 호스트·DB를 공유하므로 노드 장애와 DB 부하·락 경합도 공유한다.

## 활성화

1. Python 도구와 최신 [호스트 실행기](cicd.md#3-호스트-실행기-설치)를 준비하고 현재 배포·백업·복구 상태를 확인한다.
2. 운영 서버에서 `sudo k3s kubectl top nodes`, `sudo k3s kubectl -n happygallery top pods`, `free -h`, `sudo k3s kubectl describe node`로 사용량과 requests를 확인한다. Worker 상한과 API rolling surge의 여유까지 확보한다. DB `max_connections`·Hikari 사용률도 확인한다. 부족하면 합본을 유지한다.
3. `deploy/k3s/background-mode.json`을 `{"enabled": true}`로 바꾸는 별도 PR을 검증·병합한다. CI·호스트가 같은 source 파일에서 렌더링하므로 환경별로 역할을 따로 지정하지 않는다.
4. PreSync는 공유 PVC의 배포 잠금을 잡는다. Sync는 API 업무 스케줄러를 끄고 API health/Flyway 완료 후 Worker를 시작한다. PostSync는 API·Worker 이미지·replica·구 Pod 종료·공개 경로를 확인한 뒤 잠금을 해제한다. 실패한 혼합 상태에서는 잠금을 유지한다.
5. API·Worker 각 1개, Worker target UP, Outbox backlog 감소와 환불·시간 단위 배치의 성공 지표를 확인한다. API p95·Hikari·메모리를 전환 전과 비교한다.

`APP_BACKGROUND_ENABLED=false`는 업무 스케줄러와 즉시 비동기 발송을 끈다. 관측성의 주기 조회와 outbox 저장은 유지한다. Worker는 true다. 잘못된 boolean은 기동을 거부한다.

## 유지보수와 복구

키/DB/Redis 자격증명 회전, DB·미디어 복원, image rollback 전에 Argo CD 자동 동기화를 끄고 Worker부터 중지한다.

```bash
sudo k3s kubectl -n happygallery scale deployment/worker --replicas=0
sudo k3s kubectl -n happygallery wait --for=delete pod \
  -l app.kubernetes.io/name=worker --timeout=120s
```

스크립트는 Worker가 0 replica이고 구 Pod가 없어야 쓰기를 시작한다. 상태 조회 실패를 Worker 없음으로 처리하지 않는다. API 중지·백업·대사 절차도 그대로 수행한다. 자격증명 회전 후 새 Secret·API를 확인하고 Worker를 1 replica로 재개해 health·배치를 확인한다. 실패 시 Worker는 중지 상태로 유지한다.

동일한 분리 모드의 image rollback·복원 release 활성화는 Worker도 보존한 app digest로 갱신하고 API 준비 후 재개한다. 실행 역할이 다른 release로의 image-only rollback은 차단한다. 역할 변경은 전체 GitOps release로 처리한다. DB 복원 후 기존 PG·알림·개인정보 요청 대사를 마치기 전에는 Worker를 시작하지 않는다.

합본 복귀는 `enabled: false` PR을 배포한다. Argo CD는 Worker를 먼저 축소하고 API 업무 스케줄러를 켠다. PostSync는 구 Worker 종료 후 잠금을 해제한다. 수동 scale만으로 역할을 바꾸지 않는다.

온라인 백업은 기존 미디어 삭제 보호·DB 스냅샷을 유지한다. Worker도 공유 PVC 잠금을 사용하며 app archive 하나로 두 프로세스를 복구한다. 파일 잠금과 RWO 공유는 단일 노드 k3s 전용이다.

## 관측과 검증

배치 지표는 `background_enabled!="false"`로 API 초기값을 제외하고 라벨이 없는 기존 합본 지표도 포함한다. Worker는 `happygallery-worker` scrape job과 `WorkerDown` 경보로 확인한다. 비활성 모드는 target 목록이 비어 있어 WorkerDown이 발생하지 않는다.

`validate.sh`와 `python_tests/test_worker.py`는 합본·분리 렌더링, 유지보수 차단, 구 Worker 종료 실패와 복구 digest를 검증한다. Prometheus 규칙은 CI의 `promtool test rules monitoring/alerts.test.yml`로 검증한다. 실제 서버 자원·DB 부하·systemd·Argo CD 전환은 운영 활성화에서 확인한다.
