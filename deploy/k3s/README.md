# happyGallery 단일 노드 k3s 운영

이 디렉터리는 단일 노드 k3s의 서비스 배포·백업·복원 절차를 관리한다. 현재는 [ADR-0037](../../docs/ADR/0037_자가_호스팅_배포_토폴로지_기준/adr.md)에 따라 보유 노트북에 먼저 설치해 검증한다. OS·전원·회선·원격 백업 준비는 [노트북 설치 준비](../laptop/README.md)를 따른다. [클라우드 운영 준비](../../docs/Idea/0041_클라우드_운영_대안_비교/idea.md)는 대체 후보이며 VM 구매는 보류다. Docker Compose는 계속 로컬 개발·복구 진단용이며 이 manifest의 대체물이 아니다.

```text
Internet -> 공유기/호스트 방화벽 :80/:443 -> k3s Traefik
                                   -> /api/* -> app:8080
                                   -> 그 외   -> frontend:8080 (React Router Node SSR)
app -> mysql:3306 (Retain PVC)
app -> redis:6379 (비영속 세션/처리율 상태)
monitoring/prometheus -> app-management.happygallery.svc:8081/actuator/prometheus (cluster 내부 전용)
           -> alertmanager:9093 -> Telegram, 외부 SMTP 또는 HTTPS webhook
grafana -> prometheus:9090 (cluster 내부 전용)
```

단일 운영 호스트, 디스크, 전원, 네트워크 또는 k3s 장애는 전체 서비스 중단으로 이어진다. 이 구성은 고가용성을 제공하지 않는다.
Prometheus는 애플리케이션 내부 지표와 alert rule을 평가하고 내부 Alertmanager가 저장소 밖 Secret의 설정으로 Telegram, 외부 SMTP 또는 HTTPS webhook에 전달한다. 다만 둘 다 같은 운영 호스트에 있으므로 운영 호스트 자체 장애는 알릴 수 없다. 외부 uptime 감시와 알림 수신 서비스는 운영 호스트 밖에 별도로 둔다.

[장애 복구와 운영 점검](reliability.md)에서 Redis 장애 정책, backlog 경보, 시계열 수, 외부 점검 및 성능 측정 방법을 확인한다.
공용 운영 환경의 경보와 대시보드는 infrastructure의 `observability/stack/happygallery/`에서 관리한다. 공용 설정 검사는 인프라 저장소의 `./observability/check.sh`를 사용한다. 현재 수집 주소는 happygallery 네임스페이스의 app-management와 worker-management이며 관리 포트는 8081이다. 발송 자격 증명은 monitoring의 happygallery-alertmanager Secret으로 관리한다. 기존 앱 전용 Secret을 바꿔도 공용 환경에는 반영되지 않는다. 운영 전환 파일과 복귀 절차는 [배포 안내](cicd.md#공용-관측-전환)를 따른다.

단독 설치와 구버전 복구용 경보 원본은 이 저장소의 `monitoring/alerts.yml`이다. 변경 후 `./deploy/k3s/scripts/sync-prometheus-alerts.sh`를 실행하면 kustomize가 읽는 `base/prometheus-alerts.generated.yml`이 갱신된다. 생성 파일을 직접 편집하지 않으며 `validate.sh`는 원본, 생성 파일과 최종 ConfigMap 중 하나라도 달라지면 실패한다.

## 디렉터리

| 경로 | 역할 |
| --- | --- |
| `base/` | Namespace, Deployment/StatefulSet, ClusterIP Service, Ingress/TLS, PVC, NetworkPolicy |
| `addons/cloudflare-ddns/` | 홈서버 공인 IPv4를 Cloudflare DNS에 갱신하는 독립 Deployment |
| `cluster/` | k3s 기본 Traefik의 전달 헤더 신뢰 경계 설정 |
| `images/` | app·React Router Node SSR 컨테이너 빌드 |
| `examples/` | 저장소 밖에 만들 운영 env 파일의 키 목록 |
| `scripts/` | secret 생성, 이미지 import, rollout/rollback, 검증, 백업/복원 |
| `systemd/` | 운영 호스트의 배포 백업·실패 알림·검색엔진 변경 알림 unit 예시 |

선택 연동인 [무료 IndexNow](indexnow.md)는 상품·수업·이벤트·공지 변경을 검색엔진에 알린다. 기본 비활성 상태이며 운영자가 키와 timer를 설정한다.

`main` 병합 후 테스트·이미지 게시·롤링 배포를 자동 실행하려면 [GitHub Actions CI·Argo CD 설정](cicd.md)을 따른다. GitHub에서 빌드·검증한 이미지 다이제스트를 Argo CD가 동기화하고 호스트 실행기가 백업·반입·배포 전후 검증을 맡는다.

## 1. 배포 전 준비

기존 Ubuntu 호스트의 패키지·서비스·변경 로그 예약은 [Ansible 점검 및 적용 절차](../ansible/README.md)를 따른다.

- 수동 빌드 호스트에는 Docker, Git, Java 25, Ruby, Trivy를 설치한다. k3s 운영 호스트에는 Docker, Git, Ruby, `age`, `curl`, rclone을 설치한다. CI/CD 구성 후 운영 서버는 Java·Gradle·Trivy로 이미지를 다시 빌드하지 않는다.
- k3s는 `secrets-encryption: true`로 설치하고 `/etc/rancher/k3s/k3s.yaml`을 root 또는 지정 운영자만 읽게 한다.
- k3s 기본 Traefik과 local-path provisioner를 사용한다. 다른 Ingress/StorageClass를 쓰려면 manifest와 검증 스크립트를 함께 변경한다.
- cert-manager `v1.20.2` 정적 manifest를 공식 release에서 받아 출처와 checksum/signature를 검증해 운영 호스트에 보관한다.
- 직접 공개 시 DNS A 레코드는 실제 공인 IPv4를 가리킨다. 노트북은 공유기에서 TCP 80/443을 예약된 내부 IP로 전달하고, 유동 공인 IP는 [Cloudflare DDNS addon](free-integrations.md#1-cloudflare-dns-자동-갱신)으로 갱신한다. AAAA는 IPv6 연결을 검증한 뒤에만 추가한다. 외부 SSH 관리·CI/CD를 사용할 때는 별도 SSH 포트의 키 인증과 [배포 전용 키 제한](cicd.md)을 적용한다. Kubernetes API·DB 포트는 공개하지 않는다.
- 노트북 회선의 인바운드 접근 가능 여부를 먼저 확인한다. 별도 터널이나 프록시를 추가하면 전달 헤더 신뢰 경계와 실제 IP 기반 처리율 제한을 다시 검증한다.
- 운영 백업 대상은 호스트 장애·전원·회선과 분리된 원격 mount다. 클라우드 VM을 선택하면 다른 업체를 사용한다. 로컬 복원 훈련에서는 분리된 USB 디스크·NAS도 사용할 수 있지만 운영 호스트 내부 디스크나 같은 집의 사본만으로 운영 백업을 대체하지 않는다.
- 공개 결제 운영 전 기준 프로필의 대표자명, 전자우편주소, 통신판매업 신고번호와 `/terms`, `/privacy`, `/business-info`, footer 표시를 실제 사업자 정보와 다시 대조한다. `prod` 프로필은 필수 온라인 판매 고지가 완성될 때까지 결제 prepare를 `503`으로 차단한다.

k3s 설정 예시:

```yaml
# /etc/rancher/k3s/config.yaml
secrets-encryption: true
write-kubeconfig-mode: "0600"
```

설치 후 공통 구성:

```bash
sudo k3s secrets-encrypt status
./deploy/k3s/scripts/bootstrap-cluster.sh /opt/install/cert-manager-v1.20.2.yaml
```

`bootstrap-cluster.sh`는 노드가 정확히 한 개인지 확인하고 Traefik이 외부 요청의 임의 `X-Forwarded-*` 헤더를 무조건 신뢰하지 않도록 설정한다. NetworkPolicy는 `kube-system` 전체가 아니라 `app.kubernetes.io/name=traefik` Pod만 app/frontend/ACME solver에 접근하게 하므로 설치 후 이 label도 검사한다. 별도 프록시나 터널을 앞에 추가하면 해당 프록시 IP만 Traefik trusted IP로 지정하고 실제 IP, HTTPS scheme, rate-limit 버킷을 다시 검증해야 한다.

### 프론트엔드 CSP 설정

CSP 헤더는 HTML을 반환하는 `frontend/src/entry.server.tsx`에서 만든다. SSR 서버는 요청마다 새 nonce를 생성해 CSP 헤더와 React Router·스트림 렌더러에 같은 값을 전달한다. Traefik Ingress에는 CSP를 중복 설정하지 않는다. 허용 자원은 다음과 같다.

- 동일 출처의 API·정적 자원과 `data:` 이미지·폰트
- Toss Payments SDK와 결제 도메인
- jsDelivr Pretendard, Google Fonts
- Sentry 이벤트 수집 도메인
- SSR inline script와 JSON-LD의 요청별 nonce

현재는 `Content-Security-Policy-Report-Only`이므로 위반 요청을 차단하지 않는다. `report-uri`와 `report-to`를 설정하지 않아 위반 내역은 브라우저 개발자 도구 콘솔에서만 확인할 수 있다.

공개 전 k3s 프론트엔드를 실제 HTTPS 주소로 열어 홈·로그인·결제창과 Sentry 이벤트 전송을 확인한다. 예상하지 않은 출처가 없는지 확인하고 보고 수집 위치와 개인정보 처리 기준을 정한 뒤, 별도 변경으로 CSP 차단 모드를 적용한다.

운영 Node 서버는 React Router Express adapter를 사용하고 HTTP 접근 로그를 남기지 않는다. Toss 성공 콜백 URL의 `paymentKey`와 `orderId`가 Pod 로그에 저장되는 것을 막기 위해서다. 애플리케이션 오류 로그에는 기존 마스킹·안전 메시지 기준을 적용한다.

`validate.sh`는 Ingress가 CSP를 중복 소유하지 않는지 검사한다. `verify.sh`는 실제 HTTPS 응답의 CSP nonce와 SSR inline script nonce가 같은지 확인한다. 허용 출처는 배포 전 실제 브라우저 콘솔에서 확인하며, 구조화 데이터 본문은 정적 hash 대신 같은 요청 nonce를 사용한다.

frontend Deployment는 `INTERNAL_API_ORIGIN=http://app:8080`으로 공개 loader의 내부 API 대상을 고정한다. canonical·robots·sitemap의 대표 origin은 `frontend/src/shared/seo/metadata.ts`의 `https://happy-gallery.com` 한 곳에서 소유한다. manifest 렌더러는 `PUBLIC_HOST=happy-gallery.com`만 받아 Ingress·OAuth callback·SEO origin이 모두 같은 주소를 사용하게 한다. app ingress NetworkPolicy는 frontend Pod의 TCP 8080 접근만 명시적으로 허용한다.

## 2. Secret 준비

예제 파일을 `/etc/happygallery` 같은 저장소 밖 경로에 만든 뒤 권한을 제한한다. 값에는 shell 따옴표를 넣지 않는다.

```bash
sudo install -d -m 700 -o "$USER" -g "$(id -gn)" /etc/happygallery
sudo install -m 600 -o "$USER" -g "$(id -gn)" deploy/k3s/examples/mysql.env.example /etc/happygallery/mysql.env
sudo install -m 600 -o "$USER" -g "$(id -gn)" deploy/k3s/examples/redis.env.example /etc/happygallery/redis.env
sudo install -m 600 -o "$USER" -g "$(id -gn)" deploy/k3s/examples/app.env.example /etc/happygallery/app.env
sudo install -m 600 -o "$USER" -g "$(id -gn)" deploy/k3s/examples/alert-webhook-url.example /etc/happygallery/alert-webhook-url
```

- `FIELD_ENCRYPTION_KEY_ID`: `v1`처럼 배포 세대가 식별되는 1~32자 ID
- `ENCRYPT_KEY`, `HMAC_KEY`: 각각 별도로 `openssl rand -hex 32`
- DB/Redis/guest token 비밀값: 서로 재사용하지 않은 충분히 긴 암호학적 난수
- Toss, Google, Naver, Kakao, NHN Cloud Alimtalk·SMS: 각 제공자 운영 자격 증명
- 주소 검색: 무료 Kakao 우편번호 검색창을 사용하며 별도 키가 필요 없다. 기존 `ROAD_ADDRESS_*` 설정은 제거한다.
- 공휴일: 무료 API 활용 신청 후 서비스키를 설정하고 `PUBLIC_HOLIDAY_ENABLED=true`로 전환
- 스마트스토어: 기존 주문·재고 연동을 사용할 때만 `SMARTSTORE_ENABLED=true`와 커머스API 인증 정보를 설정한다. `SELF`는 기본값이며 `SELLER`는 `SMARTSTORE_ACCOUNT_ID`가 필요하다. 네이버 로그인 키와 구분한다.
- 심사 대기: 문자·알림톡 없이 최초 사전 점검을 진행할 때만 `NOTIFICATION_MODE=disabled`를 사용한다. 휴대폰 인증은 503으로 거부하고 고객 알림은 FAILED로 기록한다. 실제 영업 시작 조건과 전환 절차는 [알림 심사 대기 모드](notification-prelaunch.md)를 따른다.
- Alimtalk: NHN Cloud에 카카오 발신 프로필을 연결하고 `KakaoTemplateCatalog`의 모든 `HG_*` 템플릿을 승인받은 뒤 `ALIMTALK_SENDER_KEY`를 설정
- 알림 timeout: 예제의 `NOTIFICATION_TIMEOUT_MILLIS=5000`은 NHN transport 단계 합(`acquire 500 + connect 1000 + response 2000`)보다 크게 유지한다. 역전된 값은 애플리케이션 기동 시 거부한다.
- 결제 timeout: 애플리케이션 기본 `PAYMENT_TIMEOUT_MILLIS=5000`은 Toss transport 단계 합(`acquire 500 + connect 1000 + response 3000`)보다 크게 유지한다. 역전된 값은 애플리케이션 기동 시 거부한다.
- 이메일 인증: `EMAIL_VERIFICATION_PROVIDER=smtp`(기본값) 또는 `ncp`를 선택한다. `ncp` 설정과 이미지 재빌드는 [네이버 클라우드 메일 안내](ncp-mail.md)를 따른다. 선택한 제공자의 자격 증명만 필수다.
- 이메일 인증 SMTP: STARTTLS와 직접 SSL 중 정확히 하나를 사용하고 서버 인증서 호스트명을 검증한다. `EMAIL_VERIFICATION_TIMEOUT_MILLIS`는 연결·읽기·쓰기 timeout 합보다 크게 유지한다.
- active/previous AES·HMAC·guest token 키: DB 백업과 물리적으로 분리된 복구 저장소에도 보관

```bash
./deploy/k3s/scripts/create-secrets.sh \
  /etc/happygallery/mysql.env \
  /etc/happygallery/redis.env \
  /etc/happygallery/app.env \
  /etc/happygallery/alert-webhook-url
```

`alert-webhook-url`에는 Alertmanager JSON을 받을 외부 HTTPS endpoint 한 줄만 둔다. URL은 `happygallery-alertmanager` Secret의 파일로 mount되며 manifest, release metadata와 로그에는 기록하지 않는다. critical은 1시간, warning은 4시간 반복 간격으로 같은 receiver에 전달하고 해결 알림도 보낸다. 최초 rollout 전에 수신 서비스에서 테스트 alert가 실제 도착하는지 확인한다.

Resend SMTP를 사용하면 네 번째 인자를 `/etc/happygallery/alertmanager.env`로 바꾼다. 수신 주소만 별도로 지정하고 기존 `app.env`의 SMTP 자격 증명을 재사용한다. [Resend 장애 알림 설정](resend-alerts.md)에 개별 Secret 생성, 발송 검사, 백업 실패 알림 연결 절차가 있다. 회원 인증 메일과 장애 메일은 같은 Resend 발송 한도를 사용한다.

무료 Telegram을 사용하면 네 번째 인자에 `alertmanager-telegram.env`를 지정한다. [Telegram 운영 알림](telegram-alerts.md)은 봇 토큰과 채팅 ID만 사용하며, 앱의 메일 제공자 설정과 독립적으로 동작한다.

Alertmanager는 설정 전체를 Secret의 `alertmanager.yml`에서 읽는다. 구형 `webhook-url` 키만 있는 Secret은 rollout 전에 `create-alertmanager-secret.sh`로 갱신한다. 설정 생성 원본은 `deploy/k3s/alertmanager.yml`이며, 재알림 정책을 수정하면 Secret 재생성과 Alertmanager 재시작도 필요하다. SMTP 암호·웹훅 URL·Telegram 봇 토큰은 설정 본문과 분리된 Secret 파일에 저장한다.

Kubernetes Secret은 base64 인코딩이며 자체 암호화가 아니다. k3s 데이터 저장소 암호화, kubeconfig·호스트 접근 제한과 다른 장치의 복구 키 보관을 함께 적용한다.

- `create-secrets.sh`는 세 env 파일에서 예제의 허용 키만 받는다. `SPRING_PROFILES_ACTIVE`처럼 필수 운영 설정을 바꿀 수 있는 키는 거부한다.
- 운영 모드·`prod` 단일 프로필·처리율 제한·Secure cookie·관리 포트·전달 헤더·Actuator 상세 노출은 Secret보다 우선하는 Deployment `env`로 고정한다.
- 애플리케이션은 환경 후처리 단계에서 관리자 API key 비활성화와 MFA 등록 강제 등 핵심 보안값을 검증한다. 잘못된 설정은 Spring context·DataSource·Flyway 생성 전에 거부한다.
- 기존 MySQL PVC가 있으면 DB 비밀번호를 Secret에서만 바꿀 수 없다. MySQL 이미지의 초기화 환경 변수는 기존 DB 계정의 비밀번호를 변경하지 않기 때문이다.

기존 `happygallery-app` Secret의 active/previous AES·HMAC·guest token 키와 key ID는 일반 교체를 거부한다. 기존 MySQL PVC에서 이 Secret이 유실됐다면 새 키를 만들지 말고 분리 보관한 기존 키링을 먼저 복구한다. Toss/OAuth/알림 같은 일반 app Secret을 바꾸면 `kubectl -n happygallery rollout restart deployment/app`으로 새 Pod에 반영한다.

데이터 암호화 키는 다음 순서로 교체한다.

1. 키링을 지원하는 app 이미지를 먼저 배포한다. 아직 운영을 시작하지 않았으므로 이 버전부터 운영에 사용한다.
2. 새 키 파일과 기존 `backup.env`를 모두 600 권한으로 준비한다. 이전 키와 새 키의 복구 사본이 DB 백업과 분리돼 있는지 확인한 뒤 유지보수 시간에 교체한다.

`hg:<keyId>:` 형식으로 저장하기 시작한 뒤에는 구버전 이미지로만 되돌릴 수 없다. 수정 버전을 배포하거나 키 교체 전 백업을 복원한다. key ID는 보관 중인 백업의 키를 식별하므로 다른 키에 재사용하지 않는다.

```bash
sudo install -m 600 -o "$USER" -g "$(id -gn)" \
  deploy/k3s/examples/data-key-rotation.env.example \
  /etc/happygallery/data-key-rotation.env

CONFIRM_DATA_KEY_ROTATION=rotate-happygallery-data-keys \
  ./deploy/k3s/scripts/rotate-data-keys.sh \
  /etc/happygallery/data-key-rotation.env \
  /etc/happygallery/backup.env
```

전용 스크립트는 다음 순서를 강제한다.

1. 단일 app replica, digest 고정 app 이미지, MySQL PVC·Secret과 외부 백업 mount marker를 확인한다.
2. app을 0 replica로 줄이고 실제 Pod가 모두 사라진 뒤 fresh `age` 암호화 백업과 checksum을 만든다.
3. 현재 app과 같은 digest의 임시 Job을 Service 없이 임의 servlet/management port로 실행한다. Job만 새 AES/HMAC을 active로, 구 AES/HMAC을 previous로 읽고 `KEY_ROTATION_ENABLED=true`로 개인정보와 관리자 TOTP 비밀키를 재암호화·재색인한다. 휴대폰·이메일 인증 행은 전량 제거되어 사용자가 다시 인증해야 한다.
4. Job 성공 후에만 runtime Secret을 새 active/구 previous로 전환하고, Redis 세션·rate-limit 상태를 `FLUSHALL`해 전체 로그아웃시킨 뒤 app을 재기동한다.
5. 오류가 나면 임시 Job/Secret을 정리하고 app을 0 replica로 유지한다. 시작 단계와 원래 replica 수를 Secret annotation에 기록하므로 같은 env로 다시 실행하면 fresh 백업부터 또는 runtime Secret 전환 이후 단계부터 재개한다. 다른 target key ID로는 덮어쓸 수 없다.

성공 직후 `/etc/happygallery/app.env`도 현재 runtime Secret과 같은 active/previous 상태로 갱신한다. 값은 로그에 출력되지 않으므로 새 키 파일과 분리 보관한 구키를 사용한다. `PREVIOUS_ENCRYPT_KEYS`와 `PREVIOUS_HMAC_KEYS` 형식은 `sourceKeyId=64자리hex`이며, `GUEST_TOKEN_PREVIOUS_HMAC_SECRET`에는 구 guest key를 둔다. 이전 키가 남아 있는 동안 새 회전을 시작할 수 없다.

기존 데이터와 이전 키는 다음과 같이 처리한다.

- 소셜 계정의 `provider_id_enc`와 HMAC은 Job이 새 키로 다시 만든다.
- 비회원 결제 휴대폰 HMAC은 암호화 payload가 남아 있으면 Job이 새 키로 생성한다. payload가 삭제된 행은 이전 HMAC과 키 ID를 30일 보존 후 정리할 때까지 유지한다.
- 이전 비회원 토큰 검증 키는 일반·복구·결제 상태 조회 토큰 TTL 중 최댓값(기본 720시간)에 1시간을 더한 시각까지 유지한다.
- 키 교체 전에 준비된 비회원 결제 중 아직 주문·예약을 생성할 수 있는 결제가 있다면, 모두 완료되거나 보상 환불·대사가 끝날 때까지 기다린다. 토큰 보존기한과 결제 처리 조건을 모두 충족한 뒤 previous AES/HMAC/guest 키를 함께 제거한다.

```bash
CONFIRM_DATA_KEY_FINALIZATION=finalize-happygallery-data-keys \
  ./deploy/k3s/scripts/finalize-data-key-rotation.sh
```

finalize는 다음 항목이 모두 0건이고 이전 비회원 토큰의 보존기한이 지났는지 확인한다.

- active 키 ID를 사용하지 않는 `payment_attempt.owner_phone_hmac`과 `admin_user.totp_secret_enc`
- 키 교체 전에 준비됐으며 아직 주문·예약을 생성할 수 있는 비회원 결제

app을 0 replica로 중지한 뒤 같은 조건을 다시 확인하고 previous 키를 제거한다. 성공하면 원래 replica 수로 복구하고, 실패하면 app을 중지 상태로 유지한다. `finalizing`에서 중단되면 같은 명령으로 재개한다. 성공 후 `/etc/happygallery/app.env`의 세 previous 값도 비운다.

실행 환경에서 제거한 이전 키도 해당 키로 복원할 백업이 남아 있으면 다른 장치의 복구 묶음에 계속 보관한다.

기존 MySQL 자격 증명은 유지보수 창에서 DB 계정과 Kubernetes Secret을 함께 회전한다. 새 비밀번호는 저장소 밖 600 권한 파일로 준비하고, 성공 후 `/etc/happygallery/mysql.env`의 `MYSQL_ROOT_PASSWORD`/`MYSQL_PASSWORD`와 `/etc/happygallery/app.env`의 `DB_PASSWORD`도 같은 값으로 갱신한다. 스크립트는 app Pod가 실제로 모두 종료된 뒤 두 계정을 한 SQL 문장으로 바꾸고, Secret 갱신, MySQL 재시작, app 재기동 순서로 처리한다. `started`, `db-updated`, `secrets-updated`, `completed` 단계를 Secret annotation에 기록해 같은 회전 파일로 재개하며, 중간 실패 시 app은 중지 상태로 남긴다. `completed` 기록이 있어도 DB root/app 접속, MySQL·app Secret 값, 원래 app replica 복구 여부를 다시 확인하고 drift가 있으면 같은 목표로 복구한다. 부분 실패와 완료 응답 유실 재개 경로는 `scripts/validate.sh`의 fake kubectl 실행 테스트로 검증한다.

```bash
sudo install -m 600 -o "$USER" -g "$(id -gn)" \
  deploy/k3s/examples/mysql-rotation.env.example \
  /etc/happygallery/mysql-rotation.env
CONFIRM_MYSQL_CREDENTIAL_ROTATION=rotate-happygallery-mysql \
  ./deploy/k3s/scripts/rotate-mysql-credentials.sh \
  /etc/happygallery/mysql-rotation.env
```

Redis 비밀번호도 `create-secrets.sh`에서 직접 바꿀 수 없다. app과 Redis가 서로 다른 비밀번호를 읽는 구간을 없애기 위해 전용 절차가 app Pod를 모두 종료하고 Secret 교체와 Redis 재시작을 마친 뒤 기존 app replica 수를 복구한다. Redis Secret이 유실된 경우에도 같은 절차가 app을 먼저 중지하고 Secret을 재생성한다. 원래 app이 0 replica였다면 중지 상태를 유지한다. Redis 재시작으로 세션과 처리율 제한 상태가 초기화되므로 전체 회원 로그아웃을 허용하는 유지보수 창에서 실행하고, 성공 후 `/etc/happygallery/redis.env`도 같은 값으로 갱신한다.

```bash
sudo install -m 600 -o "$USER" -g "$(id -gn)" \
  deploy/k3s/examples/redis-rotation.env.example \
  /etc/happygallery/redis-rotation.env
CONFIRM_REDIS_CREDENTIAL_ROTATION=rotate-happygallery-redis \
  ./deploy/k3s/scripts/rotate-redis-credentials.sh \
  /etc/happygallery/redis-rotation.env
```

### 관리자 계정 등록

운영 관리자 계정은 DB에 직접 등록한다. 최초 설정 API나 토큰 활성화 절차는 사용하지 않는다.

1. `htpasswd`를 사용할 수 있는 터미널에서 비밀번호를 두 번 입력해 BCrypt 해시를 만든다. 입력값은 화면에 표시되지 않으며, 출력된 해시 전체를 복사한다.

   ```bash
   htpasswd -nBC 10 admin01 | cut -d ':' -f 2
   ```

2. 운영 DB에서 아이디와 해시를 등록한다. 해시를 평문 비밀번호로 바꾸지 않는다.

   ```sql
   INSERT INTO admin_user (username, password_hash)
   VALUES ('admin01', '생성한_BCrypt_해시');
   ```

- 아이디는 중복되지 않는 3~50자의 영문·숫자·`.`, `_`, `-`로 정한다. 비밀번호는 10자 이상, UTF-8 기준 72바이트 이하로 정한다.
- 계정 수는 1개로 제한하지 않는다. 추가 관리자도 서로 다른 아이디와 각자 생성한 비밀번호 해시로 같은 절차를 따른다.
- 앱 재시작 없이 `/admin`에서 아이디와 원래 비밀번호로 로그인할 수 있다. 운영 환경에서는 각 계정으로 인증 앱을 등록하고 복구 코드를 보관한 뒤 다시 로그인한다.
- Google Authenticator 등 인증 앱에서 등록 화면의 QR 코드를 스캔한다. 같은 휴대폰에서 설정할 때는 인증 앱 열기를 사용하거나 등록 키를 시간 기반으로 직접 입력한다. 앱이 열리지 않을 때는 연결 실패 안내에 따라 설치 여부를 확인하거나 QR 코드·등록 키를 사용한다.
- 기존 계정·비밀번호·MFA 데이터는 변경하지 않는다. 과거 마이그레이션의 `admin_setup_lock` 테이블은 호환성을 위해 남겨 두며 현재 코드는 사용하지 않는다.

## 3. 이미지 빌드와 k3s import

정기 배포는 아래 한 명령을 사용한다. `VITE_TOSS_CLIENT_KEY` 등 프런트 빌드 환경 변수는 기존과 같이 준비한다.

```bash
./deploy/k3s/scripts/deploy.sh /etc/happygallery/release.env
```

`deploy.sh`는 현재 Git SHA로 기존 빌드·테스트·취약점 검사·반입을 수행하고, containerd의 실제 app/frontend digest와 두 종류의 digest 별칭을 확인한다. `release.env`의 이미지 관련 다섯 값만 원자적으로 갱신하고 이전 내용은 `release.env.previous`에 보존한다. 도메인·OAuth·`VERIFIED_RECOVERY_BUNDLE`과 주석은 유지한다. 이어 기존 `rollout.sh`의 백업 검증·배포·공개 경로 검사를 실행한다. 기존 DB의 검증된 복구 묶음은 여전히 48시간 이내여야 하며, 자동으로 확인하지 않은 백업 경로를 선택하지 않는다.

배포 전 복구본 검증과 [매일 03시 정기 백업](r2-backups.md#정기-백업)을 함께 운영한다. `deploy.sh`는 진행 중인 백업을 기다리고 [DB·계약 변경이 없음을 확인한 경우](r2-backups.md#db-변경과-시점-복구)에만 30분 이내의 검증된 R2 복구본이 실행 버전·DB 스키마·키와 일치하면 재사용한다. 조건이 맞지 않으면 새 백업과 검증을 거친다. `CD_BACKUP_ENV`는 CD용 R2 조회 설정이며, 기본 경로는 `/etc/happygallery/cd-backup.env`다. `deploy.sh`는 백업 service가 끝날 때까지 최대 30분 기다리지만 timer나 watchdog을 시작·중지하지 않는다. rollout 실패 시 `release.env`는 배포를 시도한 이미지, `release.env.previous`는 직전 설정이며, `releases/current`는 기존 rollout의 성공 기록이다. GitOps 자동 복구 조건은 [배포 절차](cicd.md#실패한-이미지-배포-자동-복구)를 따른다. 배포 중 수동 DDL·키 변경을 함께 실행하지 않는다.

이미 빌드와 반입을 마쳤다면 다음 명령으로 재빌드 없이 설정 갱신·배포한다. 마지막 인자를 생략하면 현재 HEAD를 사용하며, 빌드 후 코드가 바뀌었다면 빌드했던 Git SHA를 지정한다.

```bash
./deploy/k3s/scripts/deploy.sh --imported /etc/happygallery/release.env <빌드한-Git-SHA>
```

위 명령은 Ubuntu의 `flock`·`systemctl`과 기존 k3s/sudo 권한을 사용한다. 설정 파일과 그 디렉터리는 실행 사용자가 쓸 수 있어야 하며 파일 권한은 600으로 둔다. 아래는 개별 빌드 단계가 필요한 경우의 상세 절차다.

백엔드 JAR는 이미지 안에서 `10001:10001` 소유·`0440` 권한으로 복사하고 `/app/app.jar` 절대 경로로 실행한다. 빌드 직후 `verify-app-image.sh`가 이미지의 기본 실행 사용자와 JAR 전체 읽기를 확인한다. CI는 입력 JAR를 `0600`으로 제한한 상태에서 같은 검사를 실행하므로, 서버의 `umask` 때문에 root만 읽을 수 있는 이미지가 만들어지는 문제를 배포 전에 잡는다. 이 검사는 DB 연결이나 애플리케이션 기동을 검증하지 않는다.

애플리케이션과 프런트 이미지는 현재 Git commit의 40자리 SHA로 태깅한다. 스크립트는 dirty worktree를 거부하고 Gradle clean build가 만든 실행 JAR `bootstrap/build/libs/happygallery-app.jar`만 사용한다. 모듈 간 테스트 classpath용 `*-plain.jar`는 배포 입력이 아니다. 프런트 런타임 이미지는 운영 의존성을 설치한 뒤 서버 실행에 쓰지 않는 npm/npx를 제거한다. 운영 설정으로 빌드한 실제 app/frontend 이미지에서 Trivy HIGH/CRITICAL과 EOL OS를 차단하고, 이미지 아키텍처와 k3s 노드 아키텍처 일치를 확인한 뒤 `docker save` 결과를 k3s containerd로 import한다. import 후 containerd content digest를 읽고 백업용 `이미지:tag@sha256:digest`와 CRI 조회용 `이미지@sha256:digest` 별칭을 함께 보존한다. 기존 별칭이 다른 digest를 가리키면 덮어쓰지 않고 중단한다.

```bash
export VITE_TOSS_CLIENT_KEY='운영 client key'
export VITE_SENTRY_DSN='선택값'
./deploy/k3s/scripts/build-import-images.sh
```

백엔드·프런트 Deployment는 `imagePullPolicy: Never`이므로 import되지 않은 이미지는 실행되지 않는다. `latest`를 사용하지 않으며 rollback 대상 이전 이미지와 digest 별칭도 containerd에서 지우지 않는다. 빌드 중 출력한 `APP_IMAGE`, `FRONTEND_IMAGE`, `APP_IMAGE_DIGEST`, `FRONTEND_IMAGE_DIGEST`, `IMAGE_TAG`를 release env에 기록한다. rollout은 tag가 가리키는 실제 containerd digest와 기록값이 다르면 중단하고, Pod manifest에는 `tag@sha256:digest`를 사용한다.

## 4. DNS, TLS와 release env

`release.env.example`을 저장소 밖에 복사한다. OAuth callback은 아래 exact URL이어야 하며 Google/Naver/Kakao 콘솔에도 똑같이 등록한다.

```text
https://<PUBLIC_HOST>/api/v1/auth/social/callback/google
https://<PUBLIC_HOST>/api/v1/auth/social/callback/naver
https://<PUBLIC_HOST>/api/v1/auth/social/callback/kakao
```

cert-manager는 HTTP-01을 사용하므로 인증서 최초 발급과 갱신 시 외부 TCP 80 접근이 필요하다. 공개 서비스는 Traefik 80/443뿐이며 app, MySQL, Redis, Prometheus, Alertmanager와 Actuator는 ClusterIP/Pod 네트워크 밖으로 노출하지 않는다.

## 5. 최초 배포와 업데이트

최초 배포:

```bash
./deploy/k3s/scripts/rollout.sh /etc/happygallery/release.env
```

후속 배포는 Flyway 실행 전에 최근 암호화 복구 묶음이 필요하다. `VERIFIED_RECOVERY_BUNDLE`에는 마지막에 게시된 `happygallery-<시각>.recovery.env` 경로를 넣는다. rollout은 이 commit marker와 checksum이 48시간 이내인지, marker가 가리키는 DB·미디어 archive와 각 sidecar, 호환 release의 metadata·manifest·runtime image metadata·image archive와 각 sidecar가 모두 존재하고 일치하는지 확인한 뒤에만 진행한다.

스크립트는 다음 순서로 실행한다. app Service는 전용 Traefik `ServersTransport`를 사용해 upstream 연결 3초, 응답 헤더 30초, idle keep-alive 15초를 적용한다. Redis는 256MiB 컨테이너 한도보다 낮은 192MiB에서 `noeviction`으로 쓰기를 거절해 커널 OOM 종료 대신 애플리케이션의 fail-open/fail-closed 정책으로 장애를 드러낸다.

1. cert-manager/Traefik CRD, runtime Secret, containerd 이미지와 digest 일치 확인
2. 실제 host, ACME email, commit SHA tag와 content digest로 manifest 렌더링
3. server-side dry-run
4. MySQL, Redis, app, frontend, Prometheus, Alertmanager, Grafana rollout 대기
5. Certificate Ready, 내부 Actuator, Prometheus target, HTTP -> HTTPS, SSR SEO/API 경계 검증
6. 적용한 manifest와 이미지 식별자를 `$HOME/.local/state/happygallery/releases`에 보존

실패 시 자동 rollback하지 않는다. 새 이미지의 Flyway가 이미 실행됐을 수 있으므로 DB 호환성과 백업을 먼저 확인한다.
app/frontend는 `maxUnavailable: 0`, `maxSurge: 1`의 롤링 배포를 사용한다. 새 Pod가 readiness를 10초 유지한 뒤 기존 Pod를 종료한다. 배포 스크립트는 일반 설정값·문서 변경과 호환 API·SQL 확장을 허용하고, 계약 파괴·데이터 전환이 필요한 변경과 현재 release 불일치를 적용 전에 거부한다. 인증·세션 및 민감한 Spring 설정 변경은 검토 기록을 확인한다. 정적 파일 보존·공개 경로 확인·배치 인계를 순서대로 수행하며, 판정 기준과 실패 복구는 [롤링 배포](rolling-deployments.md)를 따른다. 기반 서비스의 리소스·probe·Pod 주석 조정은 허용하지만 단일 인스턴스 재시작 중 일시 중단이 생길 수 있다. 이미지·볼륨·연결 변경은 별도 작업으로 처리한다.

V102는 휴대폰 인증 HMAC 입력에 인증 목적을 추가하고 기존 미완료 인증을 모두 폐기한다. 따라서
V102 적용 전에는 app 쓰기를 중단한 상태에서 복구 묶음을 확인해야 한다. 적용 뒤 이전 binary를
현재 DB에 연결하는 이미지 롤백은 금지한다. 이전 release로 돌아가야 하면 app을 0으로
유지한 채 V102 적용 전 DB와 호환 image를 같은 복구 묶음에서 복원하고 대사·활성화 절차를 따른다.

## 6. 검증과 내부 관리 접근

`/etc/rancher/k3s/k3s.yaml`은 클러스터 관리자 자격 증명이므로 일반 사용자에게 읽기 권한을 풀지 않는다. `permission denied`는 아래 명령의 조회 권한 문제이며 앱 배치 오류가 아니다. sudo 가능한 운영자 계정은 `sudo /usr/local/bin/k3s kubectl ...`로 조회한다. 배치 실패는 다음 로그에서 source와 예외를 확인한다. Pod 교체로 로그가 사라졌으면 다음 실행 로그와 실패 reason 지표를 함께 확인한다.

```bash
sudo /usr/local/bin/k3s kubectl -n happygallery logs deployment/app --since=24h \
  | grep -A 35 -E '개인정보 보존 정리 실패|개인정보 보존 기간 정리.*실패'
```

```bash
./deploy/k3s/scripts/verify.sh happy-gallery.com
kubectl -n happygallery get events --sort-by=.lastTimestamp
kubectl -n happygallery logs deployment/app --since=15m
kubectl -n monitoring port-forward service/prometheus 9090:9090
kubectl -n monitoring port-forward service/grafana 3000:3000
```

API 검사는 공개 상품 목록의 `200 + JSON 배열`과 공개 허용 목록 밖 경로의 비로그인 `401 + UNAUTHORIZED JSON`을 각각 확인한다. 후자는 `SecurityConfig`의 기본 거절 정책이며, 존재하지 않는 프런트 화면의 `404 + HTML`과 구분한다. 포트 전달을 준비하는 동안의 일시 연결 오류는 재시도하고, 제한 횟수 안에 연결되지 않을 때 마지막 curl 오류와 포트 전달 로그를 출력한다.

검증 스크립트는 모든 workload ready replica, MySQL·미디어·Prometheus·Alertmanager·Grafana PVC, private Service 유형, 내부 `app-management:8081` health, Prometheus scrape target과 활성 Alertmanager target, 공개 TLS와 API JSON 오류를 확인한다. 공개 경로에서는 루트 SSR HTML의 canonical·실제 본문·CSP nonce, `robots.txt`, `sitemap.xml`, 알 수 없는 route의 HTTP 404를 함께 검증한다. 운영 readiness는 DB와 Redis를 포함하므로 둘 중 하나가 내려가면 app은 ready endpoint에서 제외되고 Prometheus `AppDown` 경보가 발생한다. 결제 대사·환불·알림 outbox·주문 승인 대기·예약 취소 후속 작업은 DB backlog의 건수와 처리 예정·선점·생성 시각을 기준으로 15초마다 스냅샷하고, 갱신 지연도 별도 경보로 확인한다. `OrderApprovalPending`과 `BookingCancellationTaskPending`은 처리할 일이 남은 동안 warning을 유지하고 business receiver가 30분마다 다시 알린다. `OrderApprovalDeadlineApproaching`은 가장 오래된 승인 대기 주문이 18시간을 넘어 승인 마감까지 6시간 이하로 남은 상태가 5분 지속되면 critical로 알린다. 예약 확정과 후속 작업 없는 취소는 사건별 경보를 만들지 않고 관리자 예약 일정에서 확인한다. Alertmanager의 business receiver가 앞의 두 warning을, critical receiver가 승인 마감 경보를 실제 운영 채널로 전달하는지 점검한다. 결제 `paymentProvider` 서킷의 `OPEN` 또는 최근 2분 차단 호출은 즉시 critical, `alimtalkNotification`·`smsNotification`·`phoneVerificationSms`·`emailVerification`의 같은 조건은 즉시 warning으로 전달하고 Grafana에서 상태·실패율·호출 결과·차단 호출을 함께 확인한다. Grafana는 외부 Ingress가 없는 cluster 내부 익명 Viewer이며 운영자 `kubectl port-forward`로만 연다. `SKIP_PUBLIC_CHECK=true`는 DNS 연결 전 내부 점검에만 사용한다. 정적 연결 확인만으로 외부 receiver 수신 성공을 증명할 수 없으므로 실제 테스트 alert 수신 확인은 별도 운영 점검이다.

운영 호스트와 공유기·방화벽에서는 다음도 별도로 확인한다.

- 외부에서 80/443 이외 app 8080/8081, MySQL 3306, Redis 6379, Prometheus 9090 접근 불가
- 실제 브라우저에서 Secure 세션 cookie, CSRF, Google/Naver/Kakao callback, 결제 confirm
- 실제 클라이언트 IP별 rate-limit 분리
- 운영 호스트 재부팅 후 k3s, PVC와 workload 자동 복구
- 개인정보 보존 정리는 매일 서울 시각 03:30 실행한다. `PersonalDataRetentionFailed`는 항목별 `reason`과 마지막 실패 시각을 표시하고, 최근 7일의 마지막 실패·정상 완료를 비교한다. 전체 정상 완료가 확인되면 해제하며 10분 경과만으로 해제하지 않는다. Pod 교체 후에도 Prometheus 이력으로 비교하지만 7일간 지표가 없거나 저장소가 유실되면 해제될 수 있으므로 `Resolved`만으로 성공을 단정하지 않는다. 기존 `BatchExecutionFailed`의 `Resolved`는 최근 10분 실패 조건 종료였으며 복구 증명이 아니다.
- 배치 이름은 수집 작업의 `job=happygallery`와 구분되는 `exported_job` 라벨로 조회한다. 실패 원인은 `happygallery_batch_last_failure_seconds{exported_job="personal_data_retention"}`의 `reason`으로 확인한다. Grafana의 개인정보 정리 실패 항목 패널도 같은 비교를 사용한다. 새 실패 지표가 없는 이전 앱은 기존 최근 10분 경보를 유지한다. 이미 사라진 운영 로그의 원인을 새 지표로 소급 복원할 수는 없다.
- 단독 설치용 알림 규칙 회귀는 저장소 루트에서 `docker run --rm --entrypoint /bin/promtool -v "$PWD/monitoring:/rules:ro" -w /rules prom/prometheus:v3.14.0-distroless test rules alerts.test.yml`로 확인한다.
- 앱 Pod는 `kubectl -n happygallery get pods -l app.kubernetes.io/name=app -o wide`로 조회한다. Pod 교체 전 실패 로그는 기존 Pod 로그 보관본이 필요하다.
- `df -h`, `kubectl top` 또는 호스트 모니터링을 통한 디스크/메모리 여유

## 7. 외부 암호화 복구 백업

Cloudflare R2에는 [R2 백업 설정](r2-backups.md)을 따른다. `BACKUP_STORAGE=rclone`은 앱을 유지한 채 로컬 암호화 캐시를 만들고 R2로 전송한다. 업로드 내용을 다시 읽어 비교하고 완료 metadata까지 게시해야 성공한다. 아래의 mount marker는 실제 외부 매체를 쓰는 기본 `mounted` 방식에만 해당한다.

배포 전 백업은 app replica를 변경하지 않는다. `backup-data-online.sh`는 실행 앱의 `/app/media-backup-guard-v1` 지원을 확인하고, 미디어 PVC에 `.backup-in-progress` 보호 디렉터리를 만든다. 앱의 파일 삭제는 기존 `image_media_reference_lock` 행 잠금 뒤 이 보호를 확인해 보류하며 조회·주문·예약·업로드는 계속 처리한다. 백업은 같은 행 잠금을 짧게 얻었다가 즉시 해제해 이미 진행 중인 삭제가 끝났음을 확인한다. 이후 모든 업무 테이블이 InnoDB인지 확인한 상태에서 `mysqldump --single-transaction --quick --skip-lock-tables`로 DB 스냅샷을 만들고, 완료된 이미지 파일 이름 목록을 고정해 tar로 읽는다. 이미지 파일은 불변 UUID 이름으로 저장하므로 DB 스냅샷이 참조하는 파일을 보존하며, 스냅샷 이후 업로드된 여분 파일은 복원 뒤 고아 정리가 회수한다. 미디어 복사가 끝나면 삭제 보호를 해제하고 암호문을 R2에 전송한다. 키 회전 등으로 이미 0 replica인 앱은 그대로 둔다. 평문 SQL·이미지 archive는 만들지 않고 `gzip -> age` 스트림과 SHA-256 sidecar를 사용한다. 일반 백업에서 운영 테이블의 `CHECK TABLE`은 실행하지 않으며, 실제 복원 훈련에서 무결성을 검사한다.

DB 스냅샷과 삭제 보호 구간의 미디어를 하나의 복구 단위로 보관한다. `happygallery-<시각>.recovery.env`의 `DATABASE_BACKUP`과 `MEDIA_BACKUP`은 함께 복원한다. 백업 중 배포·키 변경을 감지하면 완료 marker를 게시하지 않는다. 배포·스키마 변경·키 회전 전에는 백업 service 실행이 끝난 뒤 진행한다. MySQL 스냅샷은 동시 DDL에 안전하지 않으므로 수동 `ALTER/CREATE/DROP/RENAME/TRUNCATE TABLE`도 함께 실행하지 않는다. 전환과 장애 정리는 [온라인 백업 운영](online-backups.md)을 따른다.

DB만 복원되고 실행할 바이너리가 사라지는 상황을 막기 위해 같은 외부 매체의 `releases/<IMAGE_TAG>/`에는 호환 app/frontend와 MySQL·Redis·Prometheus·Alertmanager·Grafana 이미지 archive, digest metadata와 렌더링 manifest를 commit SHA별 한 번 보존한다. runtime workload 목록은 `runtime_images_from_manifest.py` 한 곳만 소유하며, 백업과 복원은 해당 release의 `manifests.yaml`과 `runtime-images.env`를 parser가 대조해 만든 key·image·digest inventory를 순서대로 처리한다. 추출한 참조는 고정 tag 또는 SHA-256 digest 형식이어야 하며, containerd의 실제 digest와 archive checksum을 기존과 같이 검증한다. 각 복구 백업의 `happygallery-<시각>.recovery.env`는 DB·미디어 파일, release 경로, Flyway schema version, active 암호화 키 ID·keyring SHA-256 fingerprint와 키 회전 단계를 묶는다. fingerprint는 키 원문을 저장하지 않으면서 같은 ID에 잘못된 키를 넣은 복구도 차단한다. 모든 산출물은 먼저 `.partial`로 완성하고 DB·미디어 archive와 sidecar, recovery sidecar 순서로 이름을 확정한 뒤 `recovery.env`를 마지막에 게시한다. 따라서 같은 시각의 `recovery.env`가 없는 중단 산출물은 완성된 복구 묶음으로 사용하지 않는다. release archive는 여러 복구 백업이 공유하므로 자동 보존 정리에서 삭제하지 않는다. 해당 release를 가리키는 복구 백업이 더 없고 별도 복원 검증을 마친 뒤에만 수동 삭제한다.

1. 복원 전용 age identity를 운영 호스트와 분리해 보관하고 public recipient만 운영 호스트에 둔다.
2. 외부 매체가 실제 mount된 상태에서 전용 백업 디렉터리에 marker를 한 번 만든다.
3. 매체가 빠지면 host의 빈 mountpoint에 백업하지 않도록 marker가 없을 때 스크립트가 실패한다.

```bash
sudo mkdir -p /mnt/off-device/happygallery
sudo touch /mnt/off-device/happygallery/.happygallery-off-device-backup-target
sudo chmod 700 /mnt/off-device/happygallery

export BACKUP_DIR=/mnt/off-device/happygallery
export BACKUP_AGE_RECIPIENT='age1...'
./deploy/k3s/scripts/backup-mysql.sh
./deploy/k3s/scripts/prune-backups.sh
```

배포 시 자동 실행을 위한 service 설치:

```bash
sudo install -m 600 deploy/k3s/examples/backup.env.example /etc/happygallery/backup.env
sudo install -m 600 deploy/k3s/examples/backup-alert.env.example /etc/happygallery/backup-alert.env
sudo install -m 644 deploy/k3s/systemd/happygallery-backup.service.example /etc/systemd/system/happygallery-backup.service
sudo install -m 644 deploy/k3s/systemd/happygallery-backup-failure@.service.example /etc/systemd/system/happygallery-backup-failure@.service
sudo systemctl daemon-reload
```

[운영 도구 자동 갱신](host-tools.md)을 적용하면 백업과 실패 알림이 배포 성공 버전을 따라간다. 기본 unit은 저장소가 `/opt/happygallery`에 있다고 가정한다. 실제 checkout 경로와 `kubectl` 경로가 다르면 unit과 `/etc/happygallery/backup.env`를 함께 수정한다.

기존 단순 타이머를 교체하고 [정기 백업](r2-backups.md#정기-백업) 설치와 검증을 마친다.

성공한 실행은 `/var/lib/happygallery/backup.last-success`를 갱신하고, 실패하거나 30분 실행 제한을 넘으면 별도 알림 unit을 호출한다. 실행 제한으로 종료할 때는 삭제 보호 해제와 임시 자원 정리에 10분 종료 유예를 둔다. 배포 백업은 앱을 중지하지 않으므로 `AppDown` 경보도 숨기지 않는다. 백업이나 삭제 보호 해제가 실패하면 `OnFailure` unit이 설정한 Telegram·SMTP·webhook으로 알린다. 강제 종료로 삭제 보호가 남은 경우에는 실행 종료를 확인한 뒤 [온라인 백업 운영](online-backups.md)에 따라 정리한다. 로컬 heartbeat watchdog은 설치하지 않는다. 백업 성공 여부는 배포 로그·`Result=success`·R2에서 다시 내려받은 묶음 검증·외부 heartbeat로 확인하며, 서버 전체 중단은 [무료 외부 감시 설정](free-integrations.md#2-서버-밖에서-장애-감시)으로 확인한다. 매일 백업이 성공하면 배포가 없어도 하루 단위로 복구 시점이 생긴다. 실제 복구 가능 시점은 마지막 검증된 백업을 기준으로 판단한다.

## 8. 복원 훈련

이미지 준비 단계는 보존된 app/frontend의 실제 digest를 확인하고, CRI가 조회하는 `저장소@digest` 별칭을 등록한다. 기존 `저장소:태그@digest` 이름만 들어 있는 백업도 사용할 수 있다. 기존 app/frontend 별칭이 다른 digest를 가리키면 import 전에 중단하므로 원인을 확인한 뒤 복구한다.

복원은 분기마다 별도 테스트 namespace/클러스터에서 훈련한다. 운영 DB 복원이 필요하면 먼저 현재 DB의 추가 백업을 만들고 유지보수 창을 연다.

```bash
kubectl -n happygallery scale deployment/app --replicas=0

export CONFIRM_RESTORE=restore-happygallery
./deploy/k3s/scripts/restore-recovery-backup.sh \
  /mnt/off-device/happygallery/happygallery-YYYYMMDDTHHMMSSZ.recovery.env \
  /secure/off-device/age-identity.txt

# app은 계속 0 replica다. 출력된 일회용 대사 토큰을 기록하고 아래 세 대사를 먼저 완료한다.
export RESTORED_IMAGE_TAG='<호환 release의 IMAGE_TAG>'
export RESTORE_RECONCILIATION_TOKEN='<복원 완료 시 출력된 timestamp-checksum 토큰>'
export CONFIRM_RESTORED_RELEASE="$RESTORED_IMAGE_TAG"
export CONFIRM_RESTORED_PAYMENT_RECONCILIATION="$RESTORE_RECONCILIATION_TOKEN"
export CONFIRM_RESTORED_NOTIFICATION_RECONCILIATION="$RESTORE_RECONCILIATION_TOKEN"
export CONFIRM_RESTORED_PRIVACY_REQUEST_RECONCILIATION="$RESTORE_RECONCILIATION_TOKEN"
./deploy/k3s/scripts/activate-restored-release.sh \
  /mnt/off-device/happygallery/releases/"$RESTORED_IMAGE_TAG"
./deploy/k3s/scripts/verify.sh happy-gallery.com
```

복원 절차는 다음 조건을 강제한다.

- app desired replica가 0이고 종료 중인 app Pod까지 실제 0개
- ciphertext SHA-256 일치
- age 인증 복호화와 gzip 무결성 통과
- 복원 후 백업 대상 DB의 모든 기본 테이블에 `CHECK TABLE`을 실행하고 각각 정상 결과 확인
- 미디어 archive checksum·tar 무결성 통과 후 `app-media` PVC를 같은 백업 시점으로 교체
- DB 시점과 불일치할 Redis 세션·rate-limit 상태 삭제
- runtime active/previous 암호화·HMAC·비회원 토큰 keyring의 ID/fingerprint와 백업 메타데이터 일치
- 복원된 `flyway_schema_history`와 백업 메타데이터의 schema version 일치
- DB를 DROP하기 전 외부 이미지 archive checksum 검증, 필요 이미지 containerd import, app/frontend와 MySQL·Redis·Prometheus·Alertmanager·Grafana 전체 digest 재검증
- 데이터 복원과 검증이 끝나도 app 0 replica 유지
- `BACKUP_CREATED_AT`과 검증한 `recovery.env` SHA-256을 결합한 대사 토큰을 성공한 복원에만 발급
- app이 0인 동안 PG 콘솔·API의 결제/환불 결과와 복원 DB의 결제 시도·대사 필요 건 비교
- 알림 제공자 발송 결과와 복원 DB의 outbox·발송 로그 비교
- 저장소 밖 개인정보 열람·정정·삭제 요청 접수대장과 복원 DB 처리 결과 비교
- 세 대사 완료 확인 값을 해당 복원 대사 토큰과 일치시킨 뒤에만 app/frontend digest 반영과 app scale-up
- 토큰 marker는 활성화 직전에 `pending`에서 실행별 고유 `activating`, 성공 후 `consumed`로 원자적으로 이동해 재사용 차단. `pending -> activating` 이동에 성공해 marker 소유권을 얻은 실행만 실패 정리 수행

복원 진입점은 DB 교체부터 미디어 PVC 교체와 대사 토큰 발급까지 `restores/.restore-operation.lock` 디렉터리를 원자적으로 선점한다. 정상 종료와 오류·일반 종료 신호에서는 자신이 선점한 실행 락을 정리하므로, 같은 운영 호스트에서 서로 다른 복구 묶음을 동시에 실행해도 두 번째 실행은 DB를 DROP하기 전에 실패한다. `SIGKILL`이나 전원 차단 뒤 실행 락이 남으면 자동으로 회수하지 않는다. 복원 프로세스가 실제로 끝났는지와 DB·미디어 교체 지점을 먼저 확인한 뒤 운영자가 락을 정리한다. 이 일시 실행 락은 아래의 지속성 있는 대사 상태 marker와 별개다.

대사 토큰 marker는 release 상태 디렉터리와 같은 상위 경로의 `restores/`에 600 권한으로 둔다. 완료하지 않은 `pending` 또는 실행별 고유 `activating` marker가 있으면 새 복원을 시작하지 않는다. 경쟁 실행 중 `pending -> activating` 이동에 성공한 프로세스만 자기 실행 ID가 포함된 marker와 실패 정리 책임을 얻으며, 이동에 실패한 프로세스는 기존 실행의 app이나 marker를 건드리지 않고 종료한다. marker 이동 직후 일반 종료 신호가 도착해도 고유 marker 존재로 소유권을 판별한다. 활성화 시작 뒤 명령 실패, 명시적 오류, `SIGHUP`·`SIGINT`·`SIGTERM` 종료가 발생하면 소유 실행의 종료 정리가 app을 다시 0개로 내리고 Pod 종료를 확인한 뒤 marker를 `pending`으로 되돌려 같은 복원의 재시도를 허용한다. app 중지나 marker 복구를 확인하지 못했거나 `SIGKILL`·전원 차단처럼 종료 정리를 실행할 수 없으면 토큰을 임의 재사용하지 말고 app, DB, 적용 image와 현재 marker를 먼저 수동 확인한다.

활성화 후 회원 로그인, 개인정보 복호화, 이름/전화번호 HMAC 조회, 주문·예약·결제 이력, 상품 이미지 응답과 Flyway 상태를 확인한다. 백업 시점의 active/previous AES·HMAC 키링을 잃었거나 다른 키를 쓰면 데이터 복구가 완료된 것이 아니다. guest token 연속성이 필요하면 백업 시점 guest active/previous 키도 함께 복구한다.

## 9. 롤백

Argo CD 사용 시 [실패한 이미지 배포 자동 복구](cicd.md#실패한-이미지-배포-자동-복구)의 진행 여부를 먼저 확인한다. 아래는 수동 절차다.

release 디렉터리에는 생성한 매니페스트·tag/digest 이미지 식별자·DB 전환 검증 계획을 저장하며 비밀값은 남기지 않는다. 이미지 롤백은 DB와 Flyway 적용 내역을 되돌리지 않으므로 아래 확인값이 있어야 실행된다. 단계별 DB 전환이 시작됐다면 확인값과 별도로 호환 커밋 하한을 검사한다. 이전 스키마를 사용하는 이미지로의 롤백은 차단하며, 진행 중인 GitOps 동기화를 먼저 완료해야 한다. 전환 순서와 기록 대사는 [Flyway 이력을 이용한 확장·축소](rolling-deployments.md#flyway-이력을-이용한-확장축소)를 따른다.

```bash
export CONFIRM_ROLLBACK='<이전 IMAGE_TAG>'
export ACKNOWLEDGE_DATABASE_NOT_ROLLED_BACK=true
./deploy/k3s/scripts/rollback.sh \
  "$HOME/.local/state/happygallery/releases/<이전 release 디렉터리>"
```

롤백은 digest로 고정한 app/frontend Deployment 이미지와 app의 `SENTRY_RELEASE`만 되돌린다. 이전 매니페스트 전체를 재적용하거나 MySQL StatefulSet·PVC·Redis·StorageClass·ClusterIssuer·NetworkPolicy를 변경하지 않는다.

- 이전 digest 별칭이 containerd에 남아 있어야 한다.
- 이전 애플리케이션과 현재 DB 스키마가 양방향으로 호환되지 않으면 DB 복원이나 수정 배포를 선택한다.
- DB 복원 후 app이 0 replica인 상태에서는 `activate-restored-release.sh`를 사용한다. 일반 롤백은 준비된 replica가 있어야 실행할 수 있다.

V102 이후 DB는 V102 이전 애플리케이션과 호환되지 않는다. 이전 이미지가 필요하면 V102 적용 전 DB 복구 묶음도 함께 복원한다. 현재 DB를 유지한 채 이미지만 되돌리면 안 된다.

## 10. 정적 검증

클러스터 없이 저장소 산출물을 확인한다.

```bash
./deploy/k3s/scripts/validate.sh
```

이 명령은 다음 설정과 스크립트를 검사한다.

- 기본 형식: Kustomize 렌더링, YAML 파싱, shell 구문, Prometheus 경보·Grafana 대시보드 원본과 배포본의 일치, 릴리스 매니페스트에서 실행 이미지 추출.
- 배포·통신: probe·종료 유예, Retain PVC, 내부 Prometheus 접근, OAuth 콜백, app/frontend digest 고정, SSR 내부 API와 app 8080 수신 허용, Ingress의 CSP 비중복. Redis·Prometheus·Alertmanager·Grafana는 단일 인스턴스 `Recreate`인지 확인한다.
- 운영 설정: 필수 환경 변수 고정, Secret의 우회 키 거부, 직접 공개 Service와 `latest` 금지, 데이터와 연결된 암호화 키·DB·Redis Secret의 단독 교체 방지.
- 백업: 최근 묶음 재사용 또는 새 백업 실행, app replica 유지, 이미지 삭제 보호·잠금 확인·완료 파일 목록 고정, 구버전 앱 거부, 실패 후 보호 해제를 검사한다. DB·미디어·릴리스 부속 파일을 모두 완성한 뒤 `recovery.env`를 게시한다.
- 복원·재기동: 복원 전 Pod 종료, 복원 후 자동 기동 금지, PG·알림·개인정보 요청 내역 대조, 호환 digest 선반영. 재기동 중 명령 실패·명시적 오류·HUP/INT/TERM 종료 시 app을 중단하고 marker를 복구하는지, 상태 저장 리소스의 롤백을 막는지 확인한다.
- 키 교체: app 중단 → 새 백업 → 동일 digest의 Job → 실행용 Secret → Redis → app 순서를 확인한다. finalize는 소셜 데이터 변환 완료, 비회원 토큰 보존기한, 실패 시 app 중단을 검사한다.

실제 TLS·DNS·방화벽, containerd 이미지 반입, PVC 연결, SSR nonce 일치, 브라우저 CSP 콘솔, 백업 마운트와 복원·키 교체 성공 여부는 운영 호스트에서 확인해야 한다.


## 운영 도구의 Python 전환

배포·백업·알림 도구는 Python 3.10 이상과 PyYAML을 사용한다. 기존 Shell 진입점은 유지한다. Ubuntu 호스트는 `sudo apt install python3 python3-yaml`, 개발 환경·CI는 `python3 -m pip install -r deploy/k3s/scripts/requirements.txt`로 준비한다. 시스템 Python이 pip 설치를 제한하면 venv를 만들고 활성화한다. systemd 실행 계정에서도 `python3 -c 'import yaml'`이 성공해야 한다.

GitOps 호스트 실행기는 [cicd.md의 설치 절차](cicd.md#3-호스트-실행기-설치)에 따라 공통 모듈과 Node 훅 파일까지 함께 재설치한다. IndexNow systemd unit도 새 Python 경로로 갱신하고 `systemctl daemon-reload`한다. 첫 Python release 승격 전에 준비한다. 기존 Ruby 도구를 삭제하는 작업과 호스트의 Ruby 패키지 제거는 별개이며, 다른 서비스가 사용하는 패키지를 제거하지 않는다.

의존성 PR과 자동병합 정책은 [업데이트 운영 절차](dependency-updates.md)를 따른다.


## API·Worker 실행 분리

[배포 설정](background-mode.json)은 API와 Worker를 분리한다. [실행 모드와 점검 절차](worker.md)에 따라 Argo CD 동기화 상태와 실제 Pod 수를 확인한다. 복원이나 자격 증명 교체 전에는 Worker부터 중지한다.
