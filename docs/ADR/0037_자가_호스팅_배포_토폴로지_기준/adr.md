# ADR-0037: 자가 호스팅 배포 토폴로지 기준

**날짜**: 2026-07-18
**최종 갱신**: 2026-10-06
**상태**: 채택 — 보유 노트북에 먼저 설치·검증, 운영 개시는 실환경 검증 후 결정

2026-09-05에 [ADR-0049의 클라우드 VM](../0049_저예산_클라우드_운영_기준/adr.md)을 비교한 뒤, 운영자가 i5-8250U·RAM 16GB 노트북의 Windows 삭제와 Linux 설치를 허용했다. 24시간 가동은 가능하며 2026-09-12에 Ubuntu Server 설치, 무선 연결, SSH 재접속과 DHCP 주소 예약을 확인했다. 장시간 연결과 정전 후 복구는 [점검 계획](../../../plan.md)을 따른다. 현재는 이 노트북에 먼저 설치해 운영 가능성을 검증하고 VM 구매는 보류한다. 호스트 설치와 확인 절차는 [노트북 설치와 점검](../../../deploy/laptop/README.md)를 따른다. 운영 백업은 집 전원·회선과 분리된 원격 저장소에 보관하며, Secret·암호화·복원·이미지·스키마 조건은 유지한다.

다른 개인 프로젝트를 같은 k3s에서 운영하는 안은 [프로젝트별 구성과 격리 검토](../../Idea/0042_노트북_여러_프로젝트_공동_운영_검토/idea.md)에 정리했다. 현재는 권고 단계이며, 이 ADR이나 기존 namespace·컨테이너 제한만으로 프로젝트 전체 자원·통신·디스크 격리가 완료됐다고 판단하지 않는다.

---

## 배경

기존 운영 기준은 CloudFront, S3, ALB, ECS Fargate, RDS와 ElastiCache를 조합한 AWS 배포였다. 현재는 비용과 운영 통제 범위를 다시 정리하면서 AWS 배포를 폐기하고, 소유한 단일 노트북에서 서비스를 자가 호스팅하기로 했다.

결정 당시 저장소에는 로컬 통합 실행을 위한 `docker-compose.yml`과 Nginx 설정만 있었다. 현재 Compose는 `local` 프로필, 개발용 기본값과 MySQL/Redis 호스트 포트를 사용하므로 그대로 운영 배포로 간주할 수 없다. 이 ADR은 목표 토폴로지와 운영 불변 조건을 정하며, 저장소 산출물이 실제 노트북 운영 검증까지 완료됐다는 의미는 아니다.

## 결정

### 1. 운영 목표는 단일 노트북의 k3s로 통일한다

- 운영 오케스트레이터는 단일 노트북에 설치한 단일 노드 k3s를 사용한다.
- Docker Compose는 로컬 개발, 통합 검증과 Kubernetes 장애 시 복구 진단용으로만 유지한다. Compose 구성을 운영 기준으로 승격하지 않는다.
- AWS의 CloudFront, S3, ALB, ECS Fargate, RDS, ElastiCache와 ECR은 현재 운영 토폴로지에서 제외한다.
- Kubernetes manifest와 운영 절차는 `deploy/k3s`를 기준으로 관리한다. 실제 노트북에서 외부 경로와 복구 훈련을 통과하기 전까지는 `운영 중`으로 보지 않는다.

### 2. 외부 요청은 TLS ingress 한 곳으로만 받는다

목표 요청 경로는 다음과 같다.

```text
브라우저
  -> DNS / 공유기 또는 방화벽
  -> k3s Ingress (TLS 종료, HTTP -> HTTPS)
       -> /api/* -> Spring Boot app -> cluster 내부 MySQL / Redis
       -> 그 외   -> React Router Node SSR
```

- 프론트엔드와 API는 같은 origin에서 제공한다.
- 외부에는 ingress의 HTTP/HTTPS 포트만 열고 애플리케이션, MySQL, Redis와 관리·모니터링 포트는 직접 공개하지 않는다.
- 인증서 발급·갱신, DNS, 공유기 포트 전달과 방화벽 규칙은 manifest와 운영 절차에서 구체화한다.
- CSP는 HTML을 반환하는 frontend SSR 서버가 응답별 nonce를 생성해 한 번만 설정하고 Traefik Ingress에는 중복하지 않는다. Toss Payments, 외부 폰트와 Sentry를 포함한 정책을 먼저 `Content-Security-Policy-Report-Only`로 배포한다. 중앙 report endpoint가 없는 현재 단계에서는 브라우저 콘솔 검증만 가능하다고 명시하며, 실제 위반 검토와 수집 개인정보 정책을 정한 뒤 강제 정책으로 전환한다.
- 대표 origin은 `https://happy-gallery.com`으로 고정하고 HTTP는 HTTPS로 영구 전환한다. 공개 문서 SSR, canonical, robots과 sitemap 경계는 ADR-0045를 따른다.

### 3. 전달 헤더는 통제된 ingress만 신뢰한다

- ingress는 외부 요청이 임의로 보낸 `X-Forwarded-For`, `X-Real-IP`, `X-Forwarded-Proto`를 신뢰하지 않고 자신이 관리하는 값으로 덮어쓰거나 정규화한다.
- 애플리케이션의 forwarded header 처리는 애플리케이션 직접 접근이 차단되고 통제된 ingress만
  앞단에 있을 때 `FORWARD_HEADERS_STRATEGY=native`로 활성화한다. 처리율 제한은 Tomcat이
  정규화한 `request.getRemoteAddr()`만 사용하고 별도 전달 헤더 신뢰 설정을 두지 않는다.
- 공유기, 터널 또는 별도 프록시를 추가하면 신뢰 가능한 프록시 홉을 명시하고 실제 클라이언트 IP, HTTPS 스킴과 처리율 제한 버킷을 다시 검증한다.
- 처리율 제한 키의 원문 비노출 기준은 ADR-0036을 유지한다.

### 4. 상태 저장소는 영속 볼륨과 별도 백업을 전제로 한다

- MySQL과 Redis는 cluster 내부 Service로만 접근한다. MySQL은 명시적인 영속 볼륨을 사용하고, Redis 영속화 여부는 세션 연속성 요구에 맞춰 정한다.
- 노트북 내부 볼륨은 백업이 아니다. MySQL 데이터, 관리자가 업로드한 상품 이미지와 복구에 필요한 설정·암호화 키는 노트북과 물리적으로 분리된 저장소에 암호화해 백업한다.
- Redis에는 세션과 처리율 제한처럼 재생성 가능한 상태만 저장한다. Redis 데이터를 별도 백업하지 않으며, 유실 시 전체 세션 로그아웃과 처리율 버킷 초기화를 허용한다.
- 백업 주기, 보존 기간, 무결성 확인과 복원 훈련 절차를 운영 manifest와 함께 확정한다.
- 운영 복구 백업은 정기 timer로 실행하지 않고 배포마다 실행한다. 같은 배포 시각의 MySQL 논리 백업과 미디어 볼륨 archive를 하나의 복구 묶음으로 관리한다. RPO는 배포 간격에 따라 달라지며, 더 짧은 RPO가 필요해지면 DB는 binlog 외부 연속 보관과 PITR로 전환하고 미디어는 증분 복제를 함께 검토한다.
- 배포와 Flyway 마이그레이션 전에는 복구 가능한 백업을 확인한다. 컨테이너 이미지 롤백이 데이터베이스 스키마를 되돌리지는 않는다.
- V102는 휴대폰 인증 HMAC에 `purpose`를 결합하고 기존 미완료 인증을 폐기한다. 적용 전 app 쓰기를 중단하고 복구 묶음을 확인하며, 적용 뒤에는 이전 binary를 현재 DB에 연결하지 않는다. 실패 시에는 forward fix를 우선하고, 이전 release로 돌아가야 하면 V102 적용 전 DB와 그 시점의 image를 함께 복원한다.

#### 4.1 이미지 저장과 공개 계약

- 관리자 인증이 필요한 `POST /api/v1/admin/media/images`가 multipart의 `file` 한 개를 받고, 애플리케이션 파일 시스템에 UUID 파일명으로 저장한다. DB에는 바이너리를 넣지 않고 상품·클래스·이벤트가 반환된 `/api/v1/media/images/{fileName}` URL을 참조한다.
- 공개 조회 API는 현재 공개 aggregate가 참조하는 이미지만 로그인 없이 반환하는 default-deny 경계다. `ACTIVE` 상품·클래스, 게시 상태이고 종료 전인 이벤트, 공개·미삭제 후기 중 하나라도 참조할 때만 허용하며 이벤트 종료 비교에는 애플리케이션의 서울 `Clock` 시각을 쿼리 인자로 전달한다. 업로드 직후 무참조 파일과 비활성·미게시 자산의 미리보기는 `/api/v1/admin/media/images/{fileName}` 계정 기반 Bearer 관리자 경로로 분리하고 local API key는 허용하지 않는다. 두 조회 모두 실제 형식의 `Content-Type`과 `Cache-Control: no-store`를 사용한다. 파일명은 UUID와 `jpg`, `png`, `webp` 확장자 조합만 허용하고 경로 정규화 후 저장 디렉터리 바로 아래 파일만 읽어 경로 이탈을 막는다.
- 업로드는 JPEG, PNG, WebP만 허용한다. 요청 `Content-Type`만 신뢰하지 않고 각 형식의 magic signature를 함께 검사한다. Spring multipart 제한은 파일 5MB, 요청 전체 6MB이고, 서비스도 비어 있는 파일과 `5 * 1024 * 1024`바이트를 넘는 byte 배열을 거부한다.
- 파일은 같은 저장 디렉터리에 임시 파일로 쓴 뒤 atomic move를 우선 사용해 완성되지 않은 파일이 공개 경로에 보이지 않게 한다. 참조 중인 UUID 파일은 덮어쓰지 않는 불변 모델이다. 어떤 aggregate도 참조하지 않는 파일은 첫 보존 배치에서 `.orphaned` 마커로 최초 관찰 시각을 기록한다. 전체 참조·디렉터리 스캔은 DB 트랜잭션 밖에서 수행한다. 7일 뒤 삭제 후보마다 짧은 `REQUIRES_NEW` 트랜잭션을 열어 `image_media_reference_lock` 단일 행을 잠그고, 해당 파일의 최신 참조만 다시 확인한 뒤 파일과 마커를 삭제하거나 마커를 해제한다. 새 상품·클래스·이벤트의 로컬 대표 이미지 URL은 저장 전에 URI path로 정규화해 query·fragment를 제거한다. 최신 참조 확인은 기존 데이터에 query·fragment가 남아 있어도 URI path 기준으로 같은 파일 참조로 보지만, 같은 path를 가진 외부 절대 URL은 로컬 파일로 해석하지 않는다. 로컬 이미지 URL 저장도 같은 행을 잠근 뒤 정규화된 최종 URL의 실제 파일 존재를 확인하므로 참조 저장과 삭제 사이 경쟁으로 dangling URL이 생기지 않으면서 긴 파일 스캔 동안 DB 잠금을 유지하지 않는다.
- 로컬 기본 경로는 `./data/media`다. k3s 운영에서는 `MEDIA_STORAGE_PATH=/var/lib/happygallery/media`로 고정하고, `ReadWriteOnce`, 5Gi, `local-path-retain` StorageClass의 `app-media` PVC를 그 경로에 mount한다.
- 애플리케이션은 저장소 사용량을 5분마다 `happygallery.media.storage` gauge로 갱신한다. Prometheus는 4Gi(5Gi의 80%) 초과가 10분 지속되거나 갱신 실패가 발생하거나 마지막 정상 갱신 후 15분이 지나면 경보를 보내며, 용량과 PVC mount, 고아 파일, 백업 상태를 점검한다.
- manifest는 특정 `hostPath`를 직접 지정하지 않는다. 실제 노트북 디렉터리 배치는 k3s local-path provisioner가 관리하며, 운영 스크립트는 그 경로를 하드코딩하지 않고 `app-media` PVC를 maintenance Pod에 mount해 백업·복원한다. PVC는 app Deployment와 분리한 manifest로 두고, 미디어 기능 도입 전 클러스터에서는 배포 전 백업이 이를 먼저 안전하게 생성할 수 있게 한다. `Retain` reclaim policy는 오삭제 완화 수단일 뿐 백업으로 간주하지 않는다.

#### 4.2 DB와 미디어의 일관 복구 단위

- 배포 백업은 app을 계속 실행한다. 미디어 PVC에 삭제 보호 디렉터리를 만든 뒤 `image_media_reference_lock` 행을 잠깐 잠가 선행 삭제의 완료를 확인한다. 앱은 이 행 잠금 뒤 보호 디렉터리를 확인해 물리적 삭제만 보류한다. InnoDB `mysqldump --single-transaction --quick --skip-lock-tables` 스냅샷 이후 완료된 불변 이미지 파일 목록을 고정해 보관하고 보호를 해제한다. 조회·주문·예약·업로드는 계속 처리하며, 이미 0 replica인 앱은 그대로 둔다. 구버전 앱은 온라인 백업을 거부한다.
- `deploy.sh`는 실행 중인 백업이 끝난 뒤 배포마다 systemd 백업 service를 실행하고, R2에서 새 복구 묶음을 다운로드·검증한 경우에만 rollout한다. 정합성은 시간 분리가 아닌 삭제 보호와 스냅샷에 의존한다. 백업과 배포·DDL·데이터 키 변경을 함께 실행하지 않으며, deployment generation, Secret revision, release와 Flyway 버전 변경을 발견한 묶음은 완료 상태로 게시하지 않는다.
- 배포 백업은 AppDown 경보를 silence하지 않는다. 백업 실패·실행 제한 초과는 기존 실패 알림으로 감시하며, 정기 timer와 로컬 heartbeat watchdog은 사용하지 않는다. SIGKILL·전원 장애로 미디어 삭제 보호가 남으면 다음 배포 백업도 중단하며, 운영자가 실행 종료를 확인한 뒤 소유 marker를 정리한다. 일반 백업에서는 운영 DB의 CHECK TABLE을 생략하고 복원 훈련에서 검사한다.
- 같은 UTC 시각으로 만든 DB 암호문, 미디어 암호문과 `happygallery-<시각>.recovery.env`를 하나의 복구 단위로 취급한다. 두 archive는 평문 파일을 남기지 않고 각각 `gzip -> age`로 외부 mount에 기록하며 SHA-256 sidecar를 검증한다. 백업은 모든 archive와 sidecar를 먼저 완성하고 `recovery.env`를 마지막에 원자적으로 게시한다. 이 commit marker가 없으면 중단된 불완전 묶음으로 보고 rollout과 복원에 사용하지 않는다. rollout은 marker, DB·미디어, 호환 release metadata·manifest·runtime image metadata·image archive의 sidecar 전체를 검증한다. 서로 다른 시각의 DB와 미디어를 임의로 조합해 복원하지 않는다.
- 외부 백업 위치는 `BACKUP_DIR`로 지정한 USB, NAS 또는 원격 mount다. marker 파일이 없으면 백업을 중단해 외부 매체가 빠진 상태에서 노트북의 빈 mountpoint에 기록하는 일을 막는다.
- 복원은 app replica와 잔여 Pod가 모두 0인 상태에서만 수행한다. 묶음의 DB·미디어 checksum, age·gzip·tar 무결성, 호환 이미지 다이제스트, Flyway version과 키링 fingerprint를 확인하고 DB와 `app-media` PVC를 같은 묶음으로 교체한 뒤 Redis 세션·처리율 상태를 비운다. 데이터 복원 진입점은 app을 자동 기동하지 않는다.
- 운영자는 app이 중지된 상태에서 복원 시점 이후의 PG 결제, 알림 제공자 발송 결과, 저장소 밖 개인정보 요청 접수대장을 복원 DB와 대사한다. 복원 진입점은 검증한 `BACKUP_CREATED_AT`과 `recovery.env` SHA-256을 결합한 대사 토큰을 성공한 복원에만 발급한다. 세 항목의 완료 확인을 이 토큰에 결합해 입력한 경우에만 별도 활성화 스크립트가 marker를 `pending -> 실행별 고유 activating -> consumed`로 일회 소비하고 app을 1 replica로 기동한다. 경쟁 실행에서는 `pending -> activating` 이동에 성공한 실행만 자기 실행 ID가 포함된 marker로 소유권과 실패 정리 책임을 증명한다. marker 이동 직후 신호가 와도 파일 존재로 소유권을 판별하며, 활성화 실패 후 app 중지를 확인한 경우에만 `pending`으로 되돌려 같은 복원을 재시도한다. 검증 또는 대사 중 하나라도 실패하거나 미완료이면 app을 중지 상태로 유지한다.

### 5. secret은 저장소와 이미지 밖에서 주입한다

- DB 자격 증명, `ENCRYPT_KEY`, `HMAC_KEY`, Toss, OAuth, 알림, Sentry와 관리자 초기 설정 값은 Git, 이미지와 일반 manifest에 평문으로 넣지 않는다.
- Kubernetes Secret은 저장 형식 자체가 암호화가 아니므로 노트북 파일 권한, k3s 접근 권한과 백업 접근 권한을 함께 제한한다.
- Secret 생성 스크립트는 MySQL, Redis, 애플리케이션 파일별 허용 키만 받는다. Pod의 운영 모드, `prod` 프로필, 처리율 제한, Secure cookie, management port와 전달 헤더 전략은 Secret보다 우선하는 명시적 `env`로 고정한다.
- 애플리케이션은 config data가 반영된 직후의 환경 후처리 단계에서 운영 모드 또는 `prod` 프로필의 `prod` 단일 활성 프로필, 관리자 API key 비활성화, MFA 등록 강제, 처리율 제한 활성화와 Secure cookie를 검증한다. 하나라도 어긋나면 Spring context, DataSource와 Flyway를 만들기 전에 거부해 운영 데이터에 local 설정을 연결하지 않는다.
- active `ENCRYPT_KEY`/`HMAC_KEY`, `PREVIOUS_ENCRYPT_KEYS`/`PREVIOUS_HMAC_KEYS`와 비회원 토큰 active/previous 서명 키는 데이터와 토큰의 전환 기간에 필요하다. MySQL 백업과 물리적으로 분리된 복구 저장소에 키 ID, 백업 시점과 함께 보관한다.
- 개발용 `.env`와 Compose 기본값을 운영 secret으로 재사용하지 않는다.

필드 암호화·HMAC과 비회원 토큰 키는 일반 Secret 교체로 바꾸지 않고 다음 유지보수 절차를 따른다.

1. 회전 입력에서 새 active 키와 target 키 ID, off-device 백업 목적지와 source 키 복구 가능성을 검증한다. 이 시점에는 runtime Secret을 바꾸지 않는다.
2. [`rotate-data-keys.sh`](../../../deploy/k3s/scripts/rotate-data-keys.sh)가 app을 0 replica로 축소하고 Pod 종료를 확인한 뒤 fresh off-device 암호화 백업을 생성하고 checksum을 검증한다.
3. 스크립트는 현재 app digest와 같은 servlet 이미지를 `SERVER_PORT=0`, `MANAGEMENT_PORT=0`으로 기동하는 임시 유지보수 Job에만 새 active·구 previous 키를 주입한다. Job은 Service가 없고 기본 deny NetworkPolicy가 적용되어 외부 ingress를 받지 않는다. 회전 runner는 `data_key_rotation_lock` 단일 행을 트랜잭션 잠금으로 선점하고 600초 제한의 단일 트랜잭션에서 AES 재암호화, HMAC 재생성과 `phone_verifications`·`email_verifications` 전량 삭제를 수행한 뒤 context를 닫는다.
4. Job이 성공한 뒤에만 runtime Secret을 새 active·구 previous 키로 전환하고 백업명·키 ID·비회원 토큰 제거 가능 시각을 annotation으로 기록한다. 이어 Redis를 비워 관리자·회원 세션과 처리율 제한 상태를 초기화하고 app을 새 keyring으로 기동한다. 진행 중이던 휴대폰·이메일 인증과 전체 로그인 세션이 무효화되는 점을 유지보수 공지에 포함한다.
5. 비회원 토큰 previous 키는 runtime 전환 시각부터 일반·복구·결제 상태 조회 토큰 TTL 중 최댓값에 1시간의 운영 여유를 더한 시각까지 유지한다. 기본 결제 상태 조회 TTL 720시간에서는 최소 721시간이다. 이 키는 결제 prepare의 비회원 인증 증거도 서명하므로, 회전 경계 전에 준비되어 아직 fulfillment 가능한 결제 시도가 남아 있으면 기간이 지나도 제거하지 않는다.
6. 운영자는 새 키 기준 백업과 복원 가능성을 확인한 뒤 [`finalize-data-key-rotation.sh`](../../../deploy/k3s/scripts/finalize-data-key-rotation.sh)를 실행한다. finalizer는 비회원 토큰 유예, 회전 경계 전 fulfillment 가능 비회원 결제 0건을 확인하고 app을 다시 0 replica로 축소한 뒤 같은 조건을 재검사해 runtime previous 키를 제거한다. 보존 중인 과거 백업에 필요한 키는 분리 복구 저장소에서 해당 백업과 같은 기간 유지한다.

스크립트는 runtime Secret의 `runtime-transitioned`, `completed`, `finalized` phase annotation으로 같은 target 키에 대한 재실행과 finalization 조건을 구분한다. 회전 또는 검증이 실패하면 새·구 키를 모두 보존하고 app을 0 replica로 유지한다. 트랜잭션 롤백 여부, MySQL 상태와 백업 복원 필요성을 확인하기 전에는 정상 app을 다시 기동하거나 previous 키를 제거하지 않는다.

현재 서비스는 운영 미개시이고 보존할 데이터가 없으므로 `hg:<keyId>:` 암호문만 읽는 release를 최초 운영 기준선으로 사용한다. 접두사 없는 암호문은 읽지 않는다. 구 binary 단독 rollback은 허용하지 않고 forward fix 또는 호환 키와 회전 전 DB 백업 복원을 사용한다.

### 6. 이미지는 불변 식별자로 배포하고 이전 버전을 보존한다

- 백엔드와 프론트엔드 이미지는 검증한 commit SHA 또는 digest로 식별한다. 운영 manifest에서 `latest`만 참조하지 않는다.
- 이미지는 로컬 registry를 사용하거나 k3s containerd로 명시적으로 가져오며, 선택한 방식을 배포 절차에 고정한다.
- 배포 전 build와 최소 검증을 통과시키고, 배포 후 rollout 상태와 health endpoint를 확인한다.
- 앱 교체의 계획 중단을 없애기 위해 app/frontend는 RollingUpdate(사용 불가 0, 추가 1)를 사용한다. 배포 검사는 값의 동일성이 아니라 변경 종류를 기준으로 한다. 가격·배송비 등 일반 설정, 문서·예시 변경, 호환 API·SQL 확장은 허용한다. 인증·세션과 민감한 Spring 설정은 검토 기록이 필요하며, 계약 파괴나 DB 연결·저장소 전환은 별도 작업으로 분리한다. 기반 서비스의 리소스·probe·Pod 주석 변경은 허용하되 단일 인스턴스 재시작에 따른 일시 중단을 안내한다. 상세 판정은 `deploy/k3s/rolling-deployments.md`에 둔다. 새 readiness 10초, 종료 전 10초 배수와 Spring graceful shutdown 30초를 45초 유예 안에 둔다.
- 단일 노드 공유 미디어 PVC의 작업별 파일 잠금으로 정기 배치의 동시 실행을 막는다. 배포 표식은 새 정기 실행을 일시정지하고 구 Pod 종료 후 해제한다. 표식을 모르는 구버전에서 최초 전환할 때도 새 배치가 먼저 시작되지 않는다. 놓친 cron은 자동 재생하지 않고 다음 예약 실행을 따른다. HTTP 업무 요청은 계속 처리한다.
- frontend 정적 파일은 전용 Retain PVC에 불변 파일로 누적한다. 기존·신규 assets를 게시하고 별도 Ingress 경로를 검증한 뒤 SSR을 교체한다. 저장소가 사라지면 보존한 frontend 이미지에서 해당 release 파일을 복구하며 initContainer가 현재 버전을 다시 게시한다. 과거 열린 탭까지 복구할 필요가 있으면 해당 과거 이미지도 게시한다. 실행 절차는 `deploy/k3s/rolling-deployments.md`를 따른다.
- `main` 대상 PR은 Dependency Review, npm audit, ESLint·React Hooks와 app/frontend 컨테이너 Trivy HIGH/CRITICAL 검사를 실행한다. 실제 운영 반입 스크립트도 운영 설정으로 다시 빌드한 app/frontend 이미지의 HIGH/CRITICAL과 EOL OS를 import 전에 차단한다. 프런트 런타임 이미지는 운영 의존성 설치 후 서버 실행에 쓰지 않는 npm/npx와 npm CLI 내부 패키지를 제거한다. Gradle Wrapper 배포 ZIP은 저장소에 고정한 SHA-256으로 검증하고 CI는 wrapper JAR도 검증한다. 실행 가능한 `bootJar` 경로는 `bootstrap/build/libs/happygallery-app.jar`로 고정해 CI artifact, Docker와 운영 반입 스크립트가 wildcard로 다른 JAR을 선택하지 않게 한다. Gradle 모듈 간 테스트 classpath에 필요한 `*-plain.jar`는 유지하지만 배포 입력으로 사용하지 않는다. Renovate는 Gradle·npm·GitHub Actions·Docker·Kubernetes·Python 의존성의 갱신 PR을 생성한다. HIGH/CRITICAL Java/npm 보안 수정 중 같은 마이너의 정식 패치만 전체 CI와 변경 범위 검사 후 자동 병합한다. 운영 연결은 `deploy/k3s/dependency-updates.md`를 따른다. 2026-10-06에 main보다 뒤처져 같은 보안 패치를 두 번 반영하게 만들던 검토 브랜치 `codexReview`를 폐지했다.
- 직전 이미지와 manifest를 보존해 애플리케이션을 롤백한다. Flyway가 적용된 경우에는 데이터 호환성과 복원 필요 여부를 별도로 판단한다.
- 현재 release의 app/frontend와 MySQL·Redis·Prometheus·Alertmanager·Grafana image archive, digest metadata와 manifest를 commit SHA별 한 번 off-device 백업에 보존한다. runtime image parser가 보존된 release manifest의 workload·container 목록과 metadata key 정의를 소유하는 유일한 registry이며, 백업·복원·검증 스크립트는 parser가 출력한 inventory를 순회한다. 이미지 참조는 별도 버전 상수로 복제하지 않고 manifest에서 정확히 추출하며, containerd의 실제 digest를 함께 기록하고 검증한다. 각 암호화 DB 백업은 Flyway version·active 암호화 키 ID·active/previous keyring fingerprint·키 회전 단계와 호환 release 경로를 기록한다. 복원 진입점은 키링을 대조하고, archive를 containerd에 가져온 뒤 모든 필수 이미지 다이제스트를 확인한 다음에만 기존 DB를 교체한다. fingerprint만 기록하고 키 원문은 기존 분리 복구 저장소에 둔다.
- Prometheus, Alertmanager, Grafana는 각각 Retain PVC와 `Recreate` 단일 인스턴스를 사용한다. Grafana는 외부 Ingress 없이 cluster 내부 Viewer로만 두고 운영자가 port-forward로 접근한다.
- 유동 공인 IPv4 갱신은 Cloudflare DNS API와 `favonia/cloudflare-ddns`를 사용한다. `happygallery-ops`의 독립 addon으로 배포하고 도메인 한 개의 DNS 토큰만 주입한다. 기존 DNS only·Traefik TLS 경로를 유지한다.
- 배포 백업 성공은 service의 성공 기록과 R2 복구 묶음 검증으로 확인하고, 성공 후 단계의 HTTPS heartbeat로 외부에 알린다. 정기 systemd watchdog은 사용하지 않는다. 같은 노트북의 전원·호스트 장애는 HetrixTools 무료 외부 웹·API 감시로 확인한다. 운영 애플리케이션에는 감시 SDK를 넣지 않는다. 활성화와 복구는 [무료 외부 연동](../../../deploy/k3s/free-integrations.md)을 따른다.
- GitHub Actions가 CI·이미지 게시·GitOps 희망 상태 승격을 담당하고 Argo CD가 k3s를 동기화한다. 배포 전후 호스트 작업은 로컬 socket으로 연결한다. 결정은 [ADR-0050](../0050_Argo_CD_배포와_호스트_작업_연결/adr.md)을 따른다.

### 7. probe와 종료 유예를 배포 계약에 포함한다

- manifest에는 startup/readiness/liveness probe를 정의하고 Spring Boot health endpoint를 기준으로 실제 기동 실패와 트래픽 수용 가능 상태를 구분한다.
- 운영 readiness group에는 `readinessState`, `db`, `redis`를 포함한다. MySQL 또는 Redis가 준비되지 않으면 app과 관리 Service의 ready endpoint에서 제외되고 Prometheus scrape 실패를 통해 `AppDown` 경보도 발생한다. liveness에는 외부 의존성을 넣지 않아 저장소의 일시 장애만으로 재시작 루프를 만들지 않는다.
- `terminationGracePeriodSeconds`는 애플리케이션 graceful shutdown 유예인 30초 이상으로 둔다.
- ingress timeout과 keep-alive는 ADR-0030의 외부 HTTP 연결 풀·timeout 기준과 함께 검증한다.

### 8. 단일 노드의 가용성 한계를 수용한다

- 노트북 전원, 디스크, 네트워크, 공유기 또는 k3s 장애는 곧 전체 서비스 중단으로 이어진다.
- 이 구성은 고가용성을 제공하지 않는다. 자동 재시작, 디스크 여유 공간 감시, 백업과 복원 절차로 복구 시간을 줄이는 수준을 목표로 한다.
- 무중단 운영이나 노드 장애 자동 복구가 요구되면 다중 노드 또는 관리형 인프라로의 이전을 별도 ADR로 결정한다.

## 현재 구현 상태와 남은 작업

2026-08-22 기준 `deploy/k3s`에 다음 산출물을 구현했다.

- namespace, app/frontend/MySQL/Redis/Prometheus/Alertmanager/Grafana workload, ClusterIP Service, TLS Ingress와 MySQL·미디어·모니터링 Retain PVC
- 관리자 전용 이미지 업로드·보호 미리보기, 현재 공개 참조만 허용하는 `no-store` 이미지 조회, 파일 형식·용량 검증과 원자적 로컬 파일 저장
- 5Gi `app-media` Retain PVC를 `/var/lib/happygallery/media`에 mount하고 maintenance Pod를 통해서만 백업·복원하는 구성
- Traefik 전달 헤더 기준, ingress·Prometheus만 허용하는 Actuator NetworkPolicy
- frontend Node SSR, 실제 HTTPS 응답의 CSP nonce 일치·Ingress 비중복 검증, frontend에서 app 8080으로의 제한된 내부 호출
- `happy-gallery.com` 기준 canonical·robots·sitemap, 공개 상세의 실제 SSR 본문과 404 응답
- 저장소 밖 env와 SMTP 수신 설정 또는 HTTPS webhook URL 파일에서 허용 키만 runtime Secret으로 생성·교체하고 운영 profile·보안 불변식 shadowing을 차단하는 절차
- commit SHA 이미지 build/import, server-side dry-run, rollout 검증, release manifest 보존과 수동 rollback
- 배포마다 app을 유지하는 온라인 스냅샷과 미디어 삭제 보호 기반 `age` 암호화 off-device MySQL·상품 이미지 백업, commit SHA별 호환 이미지 archive, Flyway·키 ID·digest 복구 메타데이터, checksum·보존 정리, app 중지 후 DB·미디어 복원·Redis 초기화와 운영 대사 확인 뒤 별도 활성화하는 절차
- 배포 백업 성공 heartbeat와 systemd 실패 SMTP·HTTPS webhook
- active/previous AES·HMAC keyring, 키 ID가 포함된 암호문, 단일 트랜잭션 회전 실행기와 소셜 provider ID lazy backfill
- app 중지·백업·Redis 초기화를 포함한 `rotate-data-keys.sh`, 유예 조건 확인 뒤 previous 키를 제거하는 `finalize-data-key-rotation.sh`
- Renovate와 PR Dependency Review, npm audit, ESLint·React Hooks, app/frontend 컨테이너 Trivy 검사

다음은 대상 노트북과 외부 환경에서만 완료할 수 있다.

- k3s와 cert-manager 설치, DNS, 공유기 포트 전달, 호스트 방화벽과 실제 TLS 발급
- 실제 외부 매체 또는 원격 mount 백업, 분리 보관한 age·필드 암호화 키로 DB·상품 이미지 복원 훈련
- 실제 운영 키로 필드·비회원 토큰 회전과 previous 키 제거, 회전 전후 백업 복원 훈련
- 외부 uptime 감시와 전원·디스크·네트워크 장애 알림. 애플리케이션 메트릭은 내부 Alertmanager에서 외부 SMTP 또는 HTTPS webhook으로 전달하지만 노트북 자체 중단은 감지할 수 없다.
- 실제 브라우저의 세션·CSRF·OAuth·결제·SMS 핵심 흐름과 CSP Report-Only 콘솔 검증, `happy-gallery.com` DNS·TLS·Google Search Console·네이버 서치어드바이저 소유 확인

따라서 저장소 구성은 `배포 준비 완료`, 실제 서비스는 위 검증 전까지 `운영 미개시`로 표현한다.

## 결과

### 장점

- 클라우드 고정 비용을 제거하고 운영 구성과 데이터 위치를 직접 통제한다.
- k3s manifest를 기준으로 서비스, ingress, 영속 볼륨과 배포 상태를 선언적으로 관리할 수 있다.
- 개발·진단용 Compose와 운영용 Kubernetes의 역할이 분명해진다.

### 단점

- 단일 노트북과 가정용 네트워크 장애가 전체 장애가 된다.
- TLS, DNS, 보안 패치, 백업, 복원과 하드웨어 관리를 직접 책임져야 한다.
- 실제 노트북의 외부 네트워크와 복원 절차를 직접 운영·검증해야 한다.

## 참고

- [ADR-0017 Filter 처리율 제한](../0017_Filter_처리율_제한/adr.md)
- [ADR-0024 비회원 접근 토큰 강화](../0024_비회원_토큰_강화/adr.md)
- [ADR-0025 정상 종료와 Executor 정리 정책](../0025_정상_종료와_Executor_정리_정책/adr.md)
- [ADR-0028 1차 배포 준비](../0028_배포_준비_알림_연동_로그_마스킹/adr.md)
- [ADR-0030 타임아웃 계층과 ingress keep-alive 기준선](../0030_타임아웃_계층과_ingress_keep_alive_기준선/adr.md)
- [ADR-0036 개인정보 평문 제거와 블라인드 인덱스 기준](../0036_개인정보_평문_제거와_블라인드_인덱스_기준/adr.md)
- [`deploy/k3s` 운영 절차](../../../deploy/k3s/README.md)


## API·Worker 실행 분리 보완 (2026-12-09)

API와 Worker는 같은 이미지와 DB를 사용하되 각각 별도의 Deployment로 배포한다. [배포 설정](../../../deploy/k3s/background-mode.json)에서 분리 모드를 사용한다. API의 업무 스케줄러·커밋 후 발송을 끄고 Worker가 DB의 미처리 작업을 회수한다. Worker는 업무 HTTP 포트 없이 내부 관리 포트와 공유 PVC 잠금을 사용한다. 배포·복원·회전은 두 프로세스의 중지·버전 일치를 확인한다. 전환 절차와 리소스 산정 기준은 [Worker 운영 가이드](../../../deploy/k3s/worker.md)를 따른다.
