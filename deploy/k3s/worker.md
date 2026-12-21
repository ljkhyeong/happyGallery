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

처리 지연이 의심되면 아래 실행 시각과 각 요청의 다음 처리 가능 시각을 함께 확인한다. 재시도 대기 중인 건은 배치가 실행돼도 바로 처리되지 않는다.

분리 모드의 Worker는 Pod 1개를 `Recreate` 방식으로 배포한다. 메모리 요청 512Mi·상한 1Gi, CPU 요청 100m·상한 1코어다. API와 앱 이미지 및 미디어 PVC를 공유하고 업무 HTTP 포트는 닫는다(`SERVER_PORT=-1`). 관리 포트 8081에는 내부 Prometheus가 접근한다. `prod` 단일 프로필과 기존 보안 검사는 유지한다. Flyway는 API만 실행하고 Argo CD는 API 준비 후 Worker를 시작한다.

DB 커넥션은 기본 API 12 + Worker 4 = 최대 16개다. 롤링 배포 중 이전 버전과 새 버전의 API가 함께 있으면 기본 최대 28개에 도구·운영 세션이 추가된다. 실제 설정에 맞춰 다시 계산한다. 호스트·DB를 공유하므로 노드 장애와 DB 부하·락 경합도 공유한다.

## 정기 작업 실행 시각

[BatchScheduler](../../application/src/main/java/com/personal/happygallery/application/batch/BatchScheduler.java)의 서울 시각 기준이다. 각 행의 ID는 배치 지표에서 작업을 구분할 때 사용한다. 같은 시각에 시작하는 작업 사이에는 실행 순서가 보장되지 않는다. 외부 연동이 꺼져 있거나 처리할 데이터가 없으면 실행 건수가 0일 수 있다.

| 실행 시각 | 작업 ID | 처리 내용 |
| --- | --- | --- |
| 매분 05초 | `payment_attempt_expiry` | 승인 요청을 시작하지 않은 결제 준비 건의 만료 처리 |
| 매분 15초 | `refund_recovery` | 미처리 환불과 선점 기한이 지난 환불 복구 |
| 매분 25초 | `shipment_tracking_registration` | 출고한 주문의 운송장 등록 |
| 매분 35초 | `payment_webhook_receipt` | 결제 상태 변경 웹훅과 PG 거래 내역 대조 |
| 매분 45초 | `payment_confirm_recovery` | 승인 도중 중단된 결제 복구 |
| 매분 50초 | `smartstore_order_sync` | 스마트스토어 변경 주문 수집 및 재고 반영 |
| 매분 55초 | `smartstore_stock_sync` | 스마트스토어에 최신 재고 전송 |
| 매시 정각·30분 | `shipment_tracking_refresh` | 우체국 배송 상태 갱신 |
| 매시 정각 | `order_auto_refund` | 승인 기한이 지난 주문 자동 환불 |
| 매시 정각 | `pickup_expire` | 픽업 기한이 지난 주문 미수령 처리 |
| 매시 정각 | `pickup_deadline_reminder` | 픽업 마감 2시간 전 알림 대상 조회 |
| 매시 05분 | `booking_d1_reminder` | 다음 날 예약 알림 대상 조회 |
| 매시 10분 | `booking_same_day_reminder` | 오전 7시 이후 당일 예약 알림 대상 조회 |
| 매시 15분 | `pass_expiry_notification` | 만료까지 7일 이내인 이용권 알림 대상 조회 |
| 매시 40분 | `payment_settlement_sync` | 토스페이먼츠 정산 내역과 결제·환불 원장 대조 |
| 매시 50분 | `smartstore_settlement_sync` | 스마트스토어 정산 내역 수집 및 대사 |
| 매일 00:00 | `pass_expiry` | 만료된 이용권의 잔여 횟수 소멸 |
| 매일 03:30 | `personal_data_retention` | 보존 기간이 끝난 데이터 정리 |
| 매일 04:20 | `public_holiday_snapshot` | 공휴일 정보 갱신 |

[배치 실행 로그](../../application/src/main/java/com/personal/happygallery/application/batch/BatchLoggingAspect.java)에서 완료 로그의 실패 건수와 사유를 먼저 확인한다. 일부 항목만 실패하면 경고 로그에 성공·실패 건수가 함께 남는다. 작업 자체가 예외로 종료되면 오류 로그와 배치 실패 지표를 확인한다.

### 작업 종료 후 다시 실행하는 스케줄러

아래 간격은 이전 실행이 끝난 뒤 다음 실행까지의 기본 대기 시간이다. 예를 들어 알림 발송 결과는 접수 30초 후부터 조회 대상이 되며 그 이후 첫 조회 주기에 처리한다.

| 작업 | 기본 간격 | 설정 키 |
| --- | --- | --- |
| 일반 알림 발송 | 5초 | `app.notification.outbox.poll-delay-ms` |
| 알림 발송 결과 조회 | 10초 | `app.notification.delivery-result.poll-delay-ms` |
| 재입고 알림 대상 조회 | 60초 | `app.product.restock-alert.poll-delay-ms` |
| 미처리 작업 지표 갱신 | 15초 | `app.monitoring.backlog.refresh-delay-ms` |
| 미디어 저장소 사용량 갱신 | 5분 | `app.media.usage-refresh-ms` |

앞의 세 작업은 백그라운드 작업을 켠 프로세스에서만 실행한다. 마지막 두 지표는 API와 Worker가 모두 갱신한다. [SchedulingConfig](../../bootstrap/src/main/java/com/personal/happygallery/bootstrap/config/SchedulingConfig.java)는 키 교체 모드(`app.key-rotation.enabled=true`)에서 스케줄링을 활성화하지 않는다.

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
