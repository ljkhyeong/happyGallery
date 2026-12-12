# 앱 교체 중 요청을 유지하는 롤링 배포

단일 노트북의 app/frontend 교체는 새 Pod를 먼저 기동하고 준비가 끝난 뒤 기존 Pod를 종료한다. Kubernetes의 [RollingUpdate](https://kubernetes.io/docs/concepts/workloads/controllers/deployment/)에서 `maxUnavailable: 0`, `maxSurge: 1`, `minReadySeconds: 10`을 사용한다. 준비 실패나 자원 부족 때 기존 Pod를 먼저 축소하지 않는다. 노트북·Wi-Fi·DB·Redis 자체 장애나 종료 유예보다 긴 요청까지 보호하는 고가용성 구성은 아니다.

## 실행 순서와 전제

서버 `/opt/happygallery`에서 실행한다. 작업 트리는 깨끗해야 하고, 기존 release manifest와 이미지 SHA/digest, 48시간 이내 검증한 외부 복구 묶음이 있어야 한다. 운영 Toss client key를 기존 안내대로 `VITE_TOSS_CLIENT_KEY`에 설정한다. Secret 값은 출력하거나 이 문서에 기록하지 않는다.

```bash
cd /opt/happygallery
./deploy/k3s/scripts/deploy.sh /etc/happygallery/release.env
```

이 명령은 **배포 백업 → 빌드 → 취약점 검사 → k3s import → 이미지 설정 자동 갱신 → 롤링 배포 → 공개 경로 검증**을 수행한다. 백업 service와 R2 복구 묶음 검증이 성공하지 않으면 이미지 설정을 갱신하지 않는다. 이미지를 아직 빌드하지 않았다면 `--imported`를 사용하지 않는다. 정기 백업 timer와 watchdog은 사용하지 않는다.

1. 현재 release와 실제 실행 이미지가 같고 노드가 하나인지 확인한다. 가격·배송비 등 일반 설정 변경, 문서 변경과 호환 API 확장은 자동 허용한다. DB 연결·저장 경로 등 기반 설정과 기반 서비스 이미지·볼륨 변경은 별도 전환 대상으로 표시한다. 인증·세션은 CI의 저장 계약 테스트로 검증하고, 보호 Spring 설정 변경은 별도 전환 대상으로 차단한다. 상세 판정은 아래 표를 따른다. 구버전 앱이 온라인 백업 표식을 제공하지 않는 최초 전환은 사전에 검증한 R2 복구 묶음을 1회 사용하고, 새 app의 온라인 백업 표식을 확인한 뒤 완료한다.
2. 이전 frontend에서 파일을 받아 새 파일과 함께 `frontend-assets` PVC에 게시한다. 같은 이름의 다른 내용은 거부하며 파일을 덮어쓰거나 이전 파일을 삭제하지 않는다. 전용 정적 서버가 준비되고 `/assets/happygallery-asset-store-v1.txt`가 `shared-assets-v1`을 반환한 뒤 앱 교체로 진행한다.
3. 미디어 PVC의 `.deployment-in-progress/owner`로 새 업무 배치 시작을 잠시 보류한다. 인스턴스별 backlog 스냅샷·이미지 용량을 수집하는 조회 전용 모니터링은 배포 중에도 갱신한다. 새 app 이미지의 `/app/rolling-deployment-v1` 지원 표시를 확인한다. 이 파일 잠금 방식은 같은 노드의 파일시스템 공유가 전제다.
4. 새 app/frontend가 준비되면 기존 Pod를 종료한다. app readiness에는 DB·Redis 상태가 포함된다. `preStop` 10초 후 [Spring graceful shutdown](https://docs.spring.io/spring-boot/reference/web/graceful-shutdown.html)이 처리 중인 요청을 최대 30초 기다린다. 최초 전환의 구 Pod는 원래 배포된 종료 설정을 사용한다.
5. 구 app Pod의 삭제까지 확인하고 배포 검증을 마친 뒤 배치 보호를 해제한다. 다음 cron부터 재개하며 누락된 시각의 cron을 소급 실행하지 않는다. 알림·재시도 지연을 확인하고 일/시간 단위 배치가 걸친 경우 필요한 작업만 관리자 실행으로 보완한다.

공통 Redis를 통해 세션을 공유한다. 배포 도중 Redis 비밀번호·세션 직렬화·암호화 키를 함께 바꾸지 않는다. 첫 롤링 전환에도 기존에 진행 중이던 작업을 강제로 무한히 기다리지는 않으므로 장시간 배치와 겹치지 않는 시각을 선택한다. 블루그린도 공유 DB·세션·파일 호환성 조건은 동일하며, 이 노트북에서는 추가 app 한 개로 교체하는 롤링 방식을 기본으로 한다.

## 실제 요청 연속성 확인

맥의 별도 터미널에서 아래 명령을 실행해 놓고 서버에서 배포한다. HTTPS 페이지 응답과 API는 기존 `verify.sh`로 확인하며, 여기서는 배포 전·중·후의 HTTP 실패 유무를 관찰한다. 완료 후 Ctrl+C로 끝낸다.

```bash
while true; do
  date '+%H:%M:%S'
  for path in /healthz /api/v1/products; do
    curl -sS --connect-timeout 3 --max-time 5 -o /dev/null \
      -w "$path HTTP %{http_code} / %{time_total}s\n" "https://happy-gallery.com$path"
  done
  sleep 1
done
```

다른 창에서는 `sudo k3s kubectl -n happygallery get pods -w`로 구·신 Pod가 겹쳐 실행되는지 확인한다. 로그인한 브라우저를 새로고침하고 배포 전에 열어 둔 페이지의 화면 이동·JS 요청도 검사한다. HTTP 관찰 몇 분의 성공을 모든 장애에 대한 무중단 보장으로 표현하지 않는다.

## 실패와 복구

새 앱이 준비되지 않으면 기존 Pod를 강제로 지우거나 `scale ... --replicas=0`으로 바꾸지 않는다. 로그·이벤트·메모리·readiness부터 확인한다. 구버전과 신버전이 남은 실패에서는 배치 표식을 유지하며 배포 기록 `current`도 바꾸지 않는다. 자동 DB rollback은 하지 않는다.

적용 후 실패했다면 후보 디렉터리의 `metadata.env`, `manifests.yaml`, `previous-app-pods.txt`와 실제 이미지·Pod를 비교한다. 이미지를 현재 기록으로 되돌리거나 후보 버전을 완성하는 결정을 먼저 한다. 기존/신규 배치가 함께 실행되지 않도록 **이전 Pod가 모두 종료되고 목표 app 하나가 Ready인 상태에서만** 소유 표식을 정리한다. 서버에서 다음 읽기 명령으로 확인한다.

```bash
sudo k3s kubectl -n happygallery get pods -l app.kubernetes.io/name=app -o wide
sudo k3s kubectl -n happygallery exec deployment/app -- \
  cat /var/lib/happygallery/media/.deployment-in-progress/owner
```

실제 미디어 마운트는 manifest의 `/var/lib/happygallery/media`를 사용한다. 소유자와 종료 상태를 확인한 뒤 해당 표식의 `owner` 파일과 빈 디렉터리만 제거한다. 성공한 목표 manifest로 공개 검증을 마치고 `releases/current`와 `release.env`를 맞춘다. 다음 배포에서 다시 백업 service가 실행된다. SIGKILL/전원 장애의 잔여 표식도 같은 절차를 따른다.

정적 저장소는 현재·이전 이미지에서 다시 만들 수 있는 캐시로 DB/사용자 미디어 백업 대상에 포함하지 않는다. 새 디스크 복구에서는 initContainer가 해당 release의 파일을 게시한다. PVC는 2Gi 요청이지만 local-path의 실제 디스크 사용량 제한은 아니므로 호스트 디스크와 누적 용량을 확인한다. 과거 asset 자동 삭제는 구현하지 않았다. 이미지 보존 기간과 오래 열린 탭 지원 기간을 결정한 뒤 별도 정리 정책을 적용한다.

DB 구조가 바뀌는 release는 호환 컬럼 추가 → 새 코드 전환 → 구 코드 제거 후 제약/컬럼 정리처럼 expand/contract를 설계한다. 차단 검사를 끄거나 `Recreate`로 자동 전환해서 진행하지 않는다.

스키마 초기화 예외는 보존할 운영 데이터가 없어 migration 이력을 기준선 하나로 합친 1회 초기화 release뿐이다. `deploy/k3s/schema-reset.json`에 새 `id`와 `V1__` 기준선 경로를 기록하면 그 release에 한해 migration·OpenAPI 호환 검사를 생략한다. 배포한 표식은 수정하지 않고, 다음 초기화가 필요하면 새 `id`를 쓴다. 서버 배포는 같은 값을 `HAPPYGALLERY_SCHEMA_RESET`으로 지정하고, 기존 앱 Pod가 없고 `happygallery` DB에 테이블이 없으며 Redis 키가 하나도 없을 때만 진행한다. 빈 DB는 회원·관리자 ID와 자격 버전을 처음부터 다시 발급하므로, 남은 세션이 새 계정으로 인증되지 않도록 Redis도 비어 있어야 한다. 값이 다르거나 초기화 release가 아닌데 변수가 남아 있으면 앱을 교체하기 전에 멈춘다. 운영 데이터를 지우는 작업은 배포 스크립트가 하지 않으며, 운영자가 백업을 확인한 뒤 결정한다.

초기화 release는 다음 순서로 진행한다. 배포 전 백업은 기존 DB가 있어야 만들 수 있으므로 비우기 전에 끝낸다.

1. 기존 앱과 DB가 그대로인 상태에서 `HAPPYGALLERY_SCHEMA_RESET=<id>`로 `deploy.sh`를 실행한다. 백업·R2 복구 묶음 검증·이미지 반입과 `release.env` 갱신을 마친 뒤, 앱이 실행 중이라 앱 교체 전에 멈춘다. 출력된 복구 묶음 경로를 기록한다.
2. 운영자가 복구 묶음을 확인하고 앱을 멈춘 뒤 DB와 Redis를 비운다.
3. 같은 변수와 1단계의 복구 묶음 경로(`VERIFIED_RECOVERY_BUNDLE_OVERRIDE`)를 지정해 `rollout.sh /etc/happygallery/release.env`를 실행한다. 새 앱이 빈 DB에 기준선을 적용하고 나머지 공개 경로 검증을 진행한다.

## 변경 종류별 호환성 검사

| 대상 | 자동 허용 | 차단 또는 별도 검토 |
|---|---|---|
| app-config | 가격·배송비·토큰 유효시간 등 일반 값 변경, 새 일반 설정과 메타데이터 추가 | 기존 설정 키 삭제, DB/Redis 연결·미디어 경로·보안 경계 변경 |
| OpenAPI | 경로·선택 필드 추가, 선택적 요청 본문 추가, 문서·예시 변경, 순서에 의미가 없는 목록 재정렬 | 기존 필드·경로 삭제, 타입·제약 변경, 요청 필수 조건 추가, 응답 필수 보장 제거 |
| SQL migration | 새 파일의 nullable 컬럼 추가·새 테이블 생성, 검토된 데이터 보정, 선행 이력·데이터·실행 버전을 확인한 단계별 백필·축소 | 기존 migration 수정·삭제, 검토 없는 구조 변경·UPDATE, DELETE·조건 없는 UPDATE, 실행형 주석, 자동 판정 범위 밖 SQL·Java migration |
| 기반 서비스 spec | 컨테이너 리소스·기존 probe 조정, Pod 주석 변경 | 이미지·볼륨·연결·실행 명령·selector 변경, probe 삭제 |
| Spring 설정·빌드 | 일반 업무 값·로그 설정·주석 변경, 빌드 파일 변경 | DB 연결·세션·암호화·보안 관련 Spring 설정 변경은 별도 전환 필요 |

기반 서비스의 리소스·probe·Pod 주석 변경은 단일 인스턴스 재시작으로 일시 중단이 생길 수 있어 안내를 출력한다. 이 허용이 해당 서비스의 무중단을 보장하지는 않는다. app-config의 보호 항목은 `rolling_release.py`의 `PROTECTED_CONFIG_KEYS`와 자격증명 키 검사에 정의한다. 일반 값 변경은 별도의 허용 목록을 늘리지 않아도 배포할 수 있다. 토큰 유효시간은 기존 숫자와 같은지가 아니라 양의 정수인지 검사한다.

OpenAPI는 실제 속성 이름과 문서 키를 구분한다. `properties.description`은 실제 필드이므로 삭제·타입 변경을 허용하지 않는다. 요청·응답에서 참조하는 schema는 각각의 방향으로 검사하며, 요청에 사용하는 schema의 필수 항목 추가를 응답 확장으로 잘못 허용하지 않는다. 순환 참조도 검사한다. 오류에는 변경된 계약 경로를 표시하고, 계약·migration·ConfigMap·기반 서비스에서 발견한 차단 사유를 함께 출력한다. 값 원문은 출력하지 않는다.

## 의도된 계약 폐기

사용하지 않는 API·전용 schema·설정을 제거하는 전환은 [ADR-0052](../../docs/ADR/0052_검토한_계약_폐기_전환/adr.md)를 따른다. 삭제는 호환 확장으로 취급하지 않는다. 이전 호출자가 남아 있지 않은 근거, 구·신 Pod 공존, 신규 설치 대안, 이전 이미지 복구 조건을 PR에서 검토한다.

단일 활성 기록 [contract-retirement.json](contract-retirement.json)에 새 `id`, 기준 커밋 `baseline`, 검토 근거와 `removals`를 적는다. 각 항목은 파일·객체 키 경로·기준 항목의 SHA-256으로 고정한다. 해시는 `ops_common.fingerprint`가 사용하는 정규화 JSON(UTF-8, 키 정렬, 공백 없는 구분자) 기준이다.

### GitHub 입력 화면에서 생성

[계약 폐기 기록 생성 워크플로](../../.github/workflows/contract-retirement.yml)는 `workflow_dispatch`로만 실행한다. 일반 PR CI에는 검토 근거를 입력하는 단계가 추가되지 않는다. 이 워크플로 파일이 먼저 `main`에 병합돼야 GitHub의 Actions 화면에서 실행할 수 있다.

최초 한 번 저장소 **Settings → Secrets and variables → Actions**에 `CONTRACT_RETIREMENT_PUSH_TOKEN` Secret을 등록한다. 이 저장소만 선택한 fine-grained PAT에 **Contents: Read and write** 권한을 부여한다. 만료 전에 교체하고 토큰을 입력 폼이나 소스에 적지 않는다. 기본 `GITHUB_TOKEN`으로 만든 커밋은 일반 사용자 push와 같은 자동 실행을 보장하지 않으므로, 기존 PR의 `synchronize` CI를 실행하는 게시 단계에 전용 토큰을 사용한다. 토큰은 생성용 실행기에는 전달하지 않는다.

1. API·설정과 관련 테스트·사용처를 수정하고 `codex/work-*` 브랜치에 커밋·푸시한다. IDE의 Git 화면을 사용해도 된다. 최신 `main`을 작업 브랜치에 merge 또는 rebase하고, 같은 저장소에서 `main`을 대상으로 PR을 연다.
2. GitHub **Actions → 계약 폐기 기록 생성 → Run workflow**를 연다. 실행 브랜치 드롭다운은 `main`으로 두고 `target_branch`에 PR의 작업 브랜치를 입력한다.
3. 전환 이름과 이유·호출자/구버전 영향·복구 방법·검증 결과를 입력하고 실행한다. 이 입력은 의도된 폐기 전환을 준비할 때만 필요하다.
4. 워크플로가 고정한 PR head에서 OpenAPI·TypeScript client를 재생성하고 타입 검사, 폐기 기록 생성을 수행한다. 게시 전에는 main의 실행 로직으로 산출물과 기존 소스 호환성을 재검증한다. 성공하면 기록·OpenAPI·생성 client만 같은 작업 브랜치에 한 커밋으로 추가한다.
5. PR의 생성 diff와 기존 CI 결과를 확인한다. 생성 작업 성공은 PR CI 통과나 사람의 검토를 대신하지 않으며 자동 병합·배포하지 않는다. 로컬 작업을 이어가기 전에 IDE에서 원격 커밋을 pull한다.

원격에 푸시한 코드만 처리한다. main/fork/태그·열린 PR이 없는 브랜치는 받지 않는다. 최신 main이 작업 브랜치에 반영되지 않았거나 게시 전 확인에서 main 또는 PR head가 바뀌었으면 중단하며, 마지막 push도 예상 head와 일치할 때만 수행해 다른 작업자의 커밋을 보존한다. 폐기 대상 없음·빈 근거·검증 실패이면 원격 커밋을 만들지 않는다. 실패한 실행의 원인을 고친 뒤 다시 실행한다.

### 터미널에서 생성

기록은 생성 명령으로 준비한다. 먼저 API·설정 코드를 변경하고, API를 변경했다면 `./gradlew --no-daemon :adapter-in-web:openapi3`로 계약을 재생성한다. 프로젝트 Python 의존성은 [requirements.txt](scripts/requirements.txt)를 따른다.

```bash
git fetch origin main
python3 deploy/k3s/scripts/prepare_contract_retirement.py --name remove-old-api
```

기본 비교 기준은 `origin/main`이며 다른 버전과 비교하려면 `--base <커밋 또는 브랜치>`를 지정한다. 삭제된 전체 API 경로·전용 schema·보호 설정을 자동으로 찾고, 기준 SHA·서울 날짜를 붙인 전환 ID·항목별 해시·범위를 채운다. 화면에 표시된 대상을 확인한 뒤 다음 네 질문에 답하면 JSON을 저장한다.

1. 폐기 이유
2. 기존 호출자·구버전 영향과 전환 방법
3. 문제 발생 시 복구 방법
4. 실행한 검증과 결과

작성 중인 기록은 기본적으로 보존한다. 내용을 교체하려면 보존 여부를 확인한 뒤 `--overwrite`를 지정한다. 입력 취소·입력 중 대상 변경·남은 schema 참조·그 밖의 API/보호 설정 비호환 변경이 있으면 저장하지 않는다. 생성 명령은 검토 근거를 대신 작성하거나 CI 예외를 확대하지 않으며, 생성된 diff 검토와 기존 검증은 그대로 필요하다.

- 기준 커밋과 실제 비교 기준에 항목이 있으면 둘 다 해시가 일치해야 한다. 후보 소스에서는 항목이 완전히 없어야 한다. API의 개별 필드 변경을 폐기로 처리할 수 없다.
- 검토한 항목만 비교 기준에서 제외하고 나머지 API·보호 설정·migration·워크로드 검사는 유지한다. 검토하지 않은 다른 삭제나 MFA 설정 변경은 계속 차단한다. 폐기 schema를 참조하는 새 계약도 차단한다.
- 기록이 추가·교체된 소스 전환에서만 적용한다. 동일 `id`의 내용 변경과 기록 삭제를 거절한다. 다음 배포에서 기록이 그대로면 폐기 예외를 적용하지 않으므로 상시 허용 목록으로 재사용할 수 없다. 새 폐기는 새 `id`와 검토 근거가 필요하며 이전 기록은 Git 이력에 남는다.
- CI와 서버, 로컬 종료 검사는 같은 판정기를 사용한다. 성공 로그에 적용한 폐기 전환과 항목 수를 별도로 표시한다. 기록은 사람의 승인이나 호출자 부재를 자동 증명하지 않으므로 PR 검토를 대신하지 않는다.

이번 최초 관리자 설정 폐기는 운영자가 이미 계정을 생성·로그인·비밀번호 변경까지 확인한 상태를 전제로 한다. 일반 로그인·MFA·세션 형식과 기존 DB 이력을 유지하고 신규 설치는 SQL 등록으로 전환한다. `rollback.sh`는 보존한 이전 digest로 app/frontend 이미지만 되돌리며, DB 보정 SQL을 실행하지 않는다.

## 세션 계약과 PR 검토

변경 파일은 Git diff에서 찾으며 상시 허용 경로 목록은 사용하지 않는다. 데이터 보정과 의도된 계약 폐기 전환에 한해 해시별 검토 기록을 사용한다. `SessionCompatibilityTest`는 운영 기준 `df0d4ead`의 가입 intent·계정 연결/재인증 intent·재인증 증명 JSON을 고정한다. 현재 reader가 이전 상태를 소비하고, 현재 writer가 같은 저장 계약을 유지하는지 Spring context 없이 확인한다. 기존 fixture는 구현에 맞춰 덮어쓰지 않는다. 새 형식이 필요하면 이전 형식을 읽는 기간과 구버전 공존·롤백 절차를 함께 설계한다.

이 검사는 애플리케이션의 JSON 상태와 세션 키 계약을 검증한다. Redis 직렬화 라이브러리 전체나 모든 과거 이미지의 동작을 보장하지는 않는다. 새로 도입한 가입 대기 상태는 구버전에 기능 자체가 없으므로 기존 형식과의 호환으로 취급하지 않는다. 새로운 세션 형식·데이터 의미·외부 연동·복구 정책처럼 자동 판정할 수 없는 변경은 해당 PR에서 변경 이유, 구버전 호환 여부와 전환 절차를 검토한다. PR 템플릿에 기록하며 포괄적인 파일별 승인 목록을 만들지 않는다.

CI는 API·migration·보호 설정 검사와 웹 테스트를 통과시킨다. 운영 파이프라인은 같은 commit에서 이미지를 만들고 검사한 digest를 배포한다. 서버에서는 실제 실행 버전·manifest·설정·백업·health를 확인한다. 서버와 CI가 같은 소스 검사기를 사용하므로 수동 배포·rollback으로 비교 기준이 달라져도 다시 검사한다. 검토 문구만으로 자동 차단을 우회하지 않는다.

## 데이터 보정과 로컬 자동 검사

`tools/agent_feedback.py final <작업 시작 SHA>`는 migration·OpenAPI·보호 Spring 설정·migration 검토 기록이 바뀌면 소스 호환성 검사를 자동 실행한다. 임시 Git 인덱스에 현재 파일을 반영하므로 작업 중 커밋·미커밋·새 파일·삭제를 포함하고 사용자 스테이징은 보존한다. 화면·일반 문서만 변경하면 생략한다. 로컬 기준은 작업 시작 SHA이며 마지막 운영 버전을 안다고 가정하지 않는다. CI의 마지막 성공 rollout 기준 비교는 유지한다.

자동 허용할 수 없는 데이터 보정은 `deploy/k3s/migration-reviews/<migration 파일명에서 .sql 제외>.json`에 `migration`, 원문 바이트의 `sha256`, `reason`, `scope`, `compatibility`, `recovery`, `verification`을 기록한다. 대상 조건·예상 범위·구버전 공존·실제 검증 결과·복구 절차를 구체적으로 적고 SQL과 같은 PR에서 검토한다. SQL이 바뀌면 해시가 불일치하여 재검증·재검토가 필요하다. 파일 존재만으로는 통과하지 않는다.

`phase` 없는 기존 데이터 보정 기록은 단일 테이블의 문자열 리터럴 대입과 문자열 값 일치 WHERE 조건인 UPDATE만 받는다. 테이블 이름에 따른 업무 예외는 없다. 확장·축소 전환은 아래의 별도 조건을 적용한다. DELETE·조건 없는 UPDATE·함수·서브쿼리·Java migration·기존 migration 수정은 두 경로 모두 차단한다.

CI가 확인하는 것은 SQL 형태·해시·대상 경로·근거 필드다. 문장에 적힌 업무 안전성이나 사람의 승인 여부를 자동으로 증명하지 않는다. PR 검토자는 대상 데이터와 검증 결과를 확인해야 하며, 승인 강제는 저장소의 브랜치 보호 규칙에서 관리한다. 검토 기록을 승인 토큰으로 취급하지 않는다. 앱 rollback은 데이터 변경을 역변환하지 않으므로 복구 근거에 이를 명시한다.

API·Worker 분리 모드의 구 Pod 종료와 유지보수 중지 조건은 [Worker 전환](worker.md)을 함께 따른다. 두 프로세스는 같은 PVC의 배포 잠금을 공유한다.

## Flyway 이력을 이용한 확장·축소

설계 근거는 [ADR-0051](../../docs/ADR/0051_단계별_DB_전환과_Flyway_검증/adr.md)이다. DB 변경 이력은 Flyway를 사용하고 별도 적용 이력 테이블을 만들지 않는다. 아래의 각 단계는 독립적으로 배포한다.

| 순서 | DB·애플리케이션 변경 | 다음 단계 조건 |
|---|---|---|
| 1. 확장 | 새 nullable 컬럼 추가, 기존·새 컬럼 함께 저장 | 모든 웹·배치가 동시 저장 버전으로 전환 |
| 2. 백필 | `UPDATE samples SET new_name=old_name WHERE new_name IS NULL` | Flyway 적용 성공과 전체 값 일치 검증 |
| 3. 사용 제거 | 새 컬럼 읽기로 전환하고 기존 컬럼의 읽기·쓰기를 제거 | 해당 버전의 배포 완료, 구버전 Pod·배치 템플릿 없음 |
| 4. 축소 | `ALTER TABLE samples DROP COLUMN old_name` | 이전 단계 이력·데이터·실행 버전이 모두 일치 |

백필과 축소는 해당 SQL과 같은 PR에 `migration-reviews/<SQL 파일명에서 .sql 제외>.json`을 추가한다. 예시는 설명용이며 운영 migration은 이 문서만으로 생성되지 않는다.

```json
{
  "migration": "bootstrap/src/main/resources/db/migration/V4__drop_old_name.sql",
  "sha256": "SQL 원문 바이트의 SHA-256 값으로 교체",
  "phase": "contract",
  "requires": [
    "bootstrap/src/main/resources/db/migration/V2__add_new_name.sql",
    "bootstrap/src/main/resources/db/migration/V3__backfill_new_name.sql"
  ],
  "compatible_source": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
  "checks": [
    {"kind": "columns_equal", "table": "samples", "left": "old_name", "right": "new_name"}
  ],
  "reason": "표시 이름 컬럼 전환 후 기존 컬럼을 정리한다.",
  "scope": "samples.old_name 한 컬럼을 제거한다.",
  "compatibility": "compatible_source는 기존 컬럼의 모든 읽기·쓰기를 제거하고 배포한 commit이다. 웹·배치·직접 SQL 사용처를 검토했다.",
  "recovery": "지정한 호환 commit 이후로만 이미지 rollback한다. 이전 스키마 복구에는 검증된 전체 백업과 데이터 대사가 필요하다.",
  "verification": "이전 스키마 업그레이드·값 이전·구버전 공존·실패 후 복구를 검사한 실제 결과와 근거를 기록한다."
}
```

`compatible_source`는 예시 SHA를 실제 40자리 commit SHA로 바꾼다. 백필에서는 동시 저장을 완료한 버전, 축소에서는 기존 컬럼을 사용하지 않는 버전이다. 해당 commit이 비교 기준의 조상이어야 하므로 같은 PR에서 호환 코드와 축소를 함께 추가할 수 없다. `requires`는 이전 소스에 존재하는 SQL migration 경로이며, 운영에서는 각 파일의 Flyway 정규화 버전·파일명·signed CRC32·성공 상태를 대조한다. 더 높은 버전 하나가 성공했다는 이유로 선행 SQL 누락을 허용하지 않는다. 실패한 Flyway 이력이 있으면 배포를 중단한다.

`phase=backfill`은 `UPDATE <table> SET <target>=<source> WHERE <target> IS NULL` 형태만 지원한다. 기존 값을 덮지 않으며 완료 시 원본·대상 전체 값의 일치를 검사한다. 대량·변환 백필은 앱 기동 migration 대신 진행 위치를 저장하는 별도 배치로 설계한다.

`phase=contract`는 단일 컬럼 DROP과 제한된 타입의 `MODIFY COLUMN ... NOT NULL`을 지원한다. DROP은 삭제 컬럼과 남길 컬럼의 값 일치 또는 빈 테이블 검증이 필요하다. 비교하는 두 컬럼을 함께 삭제할 수 없다. NOT NULL은 해당 컬럼의 NULL 개수가 0이고, 실제 DB의 타입·기본값·추가 속성·주석·문자 정렬을 바꾸지 않는 경우만 허용한다. 지원 타입은 `VARCHAR(n)`, `BIGINT`, `INT`, `SMALLINT`, `TINYINT`, `DECIMAL(p,s)`, `DATETIME[(n)]`이며 기본값·추가 속성·주석이 있는 컬럼이나 테이블 기본값과 다른 collation은 별도 설계가 필요하다.

검증 조건은 `no_nulls`(table·column), `columns_equal`(table·left·right), `empty_table`(table) 중 하나이며 결과 COUNT가 0이어야 한다. 값 비교는 NULL을 구분하고 대소문자를 포함해 바이트 단위로 검사한다. 임의 검증 SQL·함수·식별자 삽입은 받지 않는다. DB 조회는 읽기 전용 transaction과 SELECT 실행 제한 10초를 사용한다. 원문 SQL 해시는 CRLF를 포함하고, Flyway CRC32는 공식 계산처럼 UTF-8 BOM과 줄바꿈만 제외한다.

운영 준비 단계는 Deployment·StatefulSet·DaemonSet·Job·CronJob·Pod의 앱 이미지와 공유 DB 설정을 확인한다. 종료 중인 구 Pod, 재개할 수 있는 구 배치 템플릿, source SHA/digest가 없는 DB 작업도 차단한다. 클러스터 밖의 직접 DB 접속과 코드의 업무 의미는 자동 증명할 수 없으므로 PR 검토에 포함한다. 모든 writer가 동시 저장·필수값 저장 조건을 지켜야 배포 전후에도 데이터 검증 결과가 유지된다.

app Deployment가 없는 첫 설치에서 전환 기록이 포함된 전체 migration을 실행할 때는 DB가 비어 있어야 한다. 기존 DB가 있으면 앱 부재를 첫 설치로 간주하지 않고 current release와 실행 기준을 복원하도록 중단한다.

적용 전 release 디렉터리에 `schema-transition-plan.json`, release 상태 루트에 `schema-rollback-barriers.json`을 600 권한으로 저장한다. 호스트 실행기는 후보 스크립트를 실행하기 전에 호환 하한을 검사하므로 구버전 후보로도 우회할 수 없다. 직접 rollback도 배포 잠금·진행 중 GitOps 여부·호환 하한을 확인한다. `cicd.md`의 호스트 설치 목록에 추가된 `schema_guard.py`를 첫 전환 전에 설치한다. 수동 rollback은 최신 운영 도구를 사용한다.

재시도는 미적용 SQL의 선행 이력·실행 버전·데이터를 다시 검사한다. 이미 적용된 축소는 삭제된 컬럼을 다시 조회하지 않는다. 완료 단계는 대상 SQL의 적용 이력과 백필 결과를 확인한 뒤 current를 갱신한다. MySQL DDL은 일부만 적용될 수 있으므로 실패나 적용 전 취소도 호환 하한을 자동 해제하지 않는다. 제한 파일이 유실되면 보존한 release 계획에서도 하한을 복원해 검사한다. 두 기록을 보존하며, 전체 DB 복원 후에는 실제 복원 스키마와 이미지의 호환성을 확인한 뒤 복원 상태에 맞게 제한 기록을 대사한다. Flyway 이력의 `repair`나 제한 파일 삭제만으로 부분 적용을 복구한 것으로 간주하지 않는다.
