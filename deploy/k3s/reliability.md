# 장애 복구와 운영 점검

## 장애 격리

app과 worker의 시작·생존 검사는 `/actuator/health/liveness`로 실행한다. DB·Redis가 일시적으로 응답하지 않아도 이 의존성 검사만으로 프로세스를 재시작하지 않는다. 애플리케이션 자체가 시작하지 못한 경우는 별개다.

인증 세션과 요청 제한에 Redis가 필요하므로 준비 검사에는 DB와 Redis를 모두 유지한다. 일부 API의 fail-open은 요청이 이미 도달한 상황의 정책이다. 전체 Redis 장애 때는 준비되지 않은 Pod에 신규 트래픽이 전달되지 않는다. Worker의 준비 상태만으로 예약 작업은 정지하지 않는다.

격리 환경에서 Redis 장애를 재현하고 readiness 실패, liveness 유지, 복구 후 readiness 정상화와 재시작 횟수를 대조한다. PG 환불 성공 직후 Worker가 멈춘 경우는 `RefundExecutionServiceUseCaseIT`에서 처리 중 레코드로 재현한다. 14일이 지난 건은 관리자 재시도도 거래 조회만 허용한다. 이전 앱으로 롤백하면 이 제한이 사라지므로 장기 미처리 환불을 먼저 대사한다.

## 메트릭 점검

Prometheus에서 아래 식을 각각 실행한다. 신규 배포 전후와 동일 요일의 피크 시간대를 비교한다. 식별자·원문 URL 같은 가변 라벨이 상위 메트릭에 증가하는지 확인하되 라벨 원문을 외부 로그에 복사하지 않는다.

```promql
topk(15, count by (__name__, job) ({job=~"happygallery|happygallery-worker"}))
```

```promql
count by (job, source) (happygallery_operational_backlog_refresh_age_seconds{application="happygallery"})
```

정상 수집 중인 각 job에는 payment, order_approval, booking_cancellation_task, smartstore_order_action, refund, notification이 필요하다. 하나라도 5분간 누락되면 OperationalBacklogMetricsMissing이 발생한다. 갱신 지연이 60초를 넘은 채 1분간 지속되면 OperationalBacklogRefreshStalled에서 job과 source를 확인하고 DB 조회 실패와 스케줄러 상태를 점검한다. 수집 실패는 AppDown·WorkerDown에서 확인한다.

## 외부 확인

- 저장소 관리자 권한으로 아래 읽기 전용 명령을 실행한다. 두 항목 모두 `enabled`인지 확인한다. 응답에 필드가 없다면 권한과 저장소 설정을 직접 확인한다. Trivy 검사는 푸시 차단 여부를 증명하지 않는다.
- 홈서버 밖에서 홈페이지의 HTTPS 상태·공방 이름과 `/api/v1/classes`의 JSON 응답을 각각 감시한다. 별도 알림 수신처까지 시험 경보가 전달되는지 확인한다. 내부 관리 포트는 공개하지 않는다.
- [R2 백업](r2-backups.md)의 무결성을 검증하고 [격리 복구 절차](cicd.md)에 따라 별도 장비에서 복원한다. 백업 시각·복원 소요 시간·Flyway 이력과 주문·환불 원장 정합성을 기록한다. 운영 DB에 덮어쓰지 않는다.

```sh
gh api repos/ljkhyeong/happyGallery --jq '.security_and_analysis | {secret_scanning,secret_scanning_push_protection}'
```

## 관리자 주문 화면 성능

로컬 E2E 백엔드와 Chromium을 준비하고 frontend에서 실행한다. 관리자 로그인 후 주문 목록 응답만 가상 데이터로 대체한다. 20건에서 1,000건까지 더보기를 반복한 뒤 Playwright 첨부 파일 `admin-order-long-tasks.json`에서 긴 작업 횟수와 최대 시간을 확인한다. 같은 장비에서 여러 번 비교한 뒤 가상 스크롤 도입을 결정한다.

```sh
MEASURE_ADMIN_ORDERS=1 npx playwright test admin-order-performance.spec.ts --reporter=html
```
