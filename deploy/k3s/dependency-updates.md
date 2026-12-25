# Renovate 업데이트 운영

호스팅형 Mend Renovate GitHub App을 사용한다. PR 생성은 Renovate로 통합하고 Dependency Review·Dependabot alerts·npm audit·Trivy 검사는 유지한다. 저장소에 설정을 추가하는 것만으로 앱이 설치되지는 않는다.

## 연결 순서

1. 이 브랜치의 CI를 통과한 뒤 main에 반영한다. GitHub 저장소의 Dependency graph와 Dependabot alerts를 켠다.
2. [Renovate GitHub App](https://github.com/apps/renovate)을 설치하고 `happyGallery` 저장소만 선택한다. 별도의 자체 호스팅용 토큰은 만들지 않는다. 앱의 권한 요청을 확인한다.
3. Dependency Dashboard에서 설정과 Gradle·npm·Docker·Kubernetes·Actions·Python 의존성 추출을 확인한다. 호스팅 앱은 무료로 사용할 수 있다. [공식 안내](https://docs.renovatebot.com/getting-started/installing-onboarding/)
4. GitHub main 브랜치 보호/ruleset에 PR과 `CI Gate`를 필수로 지정한다. 관리자·봇 우회는 허용하지 않는다. `Dependency Update Policy`는 CI Gate에 포함돼 있다. 이 보호 설정을 확인하기 전에는 자동병합을 운영하지 않는다. 자동병합은 앱이 CI 완료를 확인한 뒤 수행하며 플랫폼 자동병합 큐는 사용하지 않는다.
5. Renovate PR 생성이 확인되면 GitHub Settings → Code security의 **Dependabot security updates**를 끈다. **Dependabot alerts는 켜 둔다.** 기존 `dependabot.yml` 삭제는 정기 버전 PR만 중지한다. 기존 Dependabot PR은 중복 여부를 확인해 정리한다.
6. 첫 보안 PR에서 Dependency Update Policy·전체 CI 성공, 봇 병합, Production과 Argo CD의 실제 동기화 결과를 확인한다. 자동병합 중지 시 `.github/renovate.json`의 모든 `automerge: true`를 false로 바꾼다.

## PR 리베이스 기준

[`rebaseWhen: auto`](https://docs.renovatebot.com/configuration-options/#rebasewhen)를 사용한다. 현재처럼 최신 main 반영이 필수가 아니면 수동 병합 PR은 충돌이 생길 때 리베이스한다. main에 다른 PR이 병합될 때마다 모든 수동 검토 브랜치에서 CI와 CodeQL이 다시 실행되는 일을 줄이기 위해서다.

자동병합 대상은 main보다 뒤처지면 리베이스한다. 브랜치 보호 규칙에서 병합 전 최신 main 반영을 요구하면 수동 병합 PR에도 같은 기준이 적용된다. 수동 검토 중 최신 main과의 통합 검증이 필요하면 해당 PR만 업데이트한다.

## npm override 갱신

`overrides`로 지정한 간접 의존성은 `rangeStrategy: bump`로 버전 범위와 잠금 파일을 함께 갱신한다. 잠금 파일만 갱신할 때 Renovate가 해당 패키지를 직접 설치하면 npm이 `EOVERRIDE`로 거부할 수 있다. 이 경우 설정 반영 후 Dashboard에서 해당 PR의 재생성을 요청하고 `npm ci` 결과를 확인한다.

## 검토 주기와 자동병합

[Renovate 설정](../../.github/renovate.json)의 일반 업데이트는 한국 시간 기준으로 아래 일정에 PR을 만든다. 기본 출시 대기 기간은 7일이다. 일정은 앱이 실행될 때 브랜치를 만들 수 있는 시간대다. 자동병합은 필수 CI 통과 후에만 진행한다. Renovate가 만든 운영 인프라 PR은 매일 한국 시간 00시 이상 04시 미만에만 자동 병합한다.

| 대상 | PR 생성·검토 시점 | 병합 방식 |
| --- | --- | --- |
| 일반 Gradle·npm 정식 패치 | 매주 월요일 00~06시 | 1.0 이상이면 자동, 0.x는 별도 수동 검토 |
| Docker 태그를 유지하는 digest 최초 고정·갱신 | 매주 월요일 00~06시 | 자동 |
| MySQL·Redis·Prometheus·Alertmanager·Grafana, JDK·Node·Nginx 이미지 패치 | 매주 월요일 00~06시 | 자동 |
| 일반 마이너 | 매월 1일 | 수동 |
| Spring Boot 플러그인·BOM, Hibernate·Spring Data JPA·MyBatis | 패치는 매주 월요일 00~06시, 마이너는 1·4·7·10월 1일 | 수동 |
| Springdoc·Swagger, Orval | 매월 1일 | Java 생성 도구와 npm 생성 도구를 별도 PR로 수동 검토 |
| 모든 메이저 | 1·4·7·10월 1일 검토 | Dependency Dashboard에서 승인한 뒤 PR을 만들고 수동 병합 |

패치와 마이너는 별도 PR로 나눈다. API 생성 도구는 같은 생태계의 패치와 마이너를 함께 검토한다. Springdoc과 Swagger를 갱신할 때는 `./gradlew --no-daemon :adapter-in-web:verifyOpenApi`로 명세 차이를 확인한다. Orval 갱신 시에는 `frontend`에서 `npm run api:generate`로 클라이언트를 재생성하고 변경 내용과 빌드를 확인한다. 호환성 검사가 실패하면 기존 API 동작과 변경된 제약을 대조한다.

운영 이미지 다섯 종은 구성 요소별 브랜치로 분리한다. 기존 일괄 고정 PR은 정책 병합 후 Renovate가 다시 계산한 변경 범위를 확인한다. Docker 태그에 패치 번호가 없으면 패치 자동화를 기대할 수 없으며 digest 고정·갱신 규칙을 적용한다. [전환 시간과 복구 조건](cicd.md#실패한-이미지-배포-자동-복구)을 확인한다.

### 보안 갱신

보안 알림은 정기 일정·7일 대기·Dashboard 승인을 생략하고 수정 가능한 최소 버전을 제안한다. 일반 패치 자동병합 규칙을 그대로 적용하지 않는다. 아래 조건을 모두 만족할 때만 자동병합한다.

- HIGH 또는 CRITICAL 알림을 받은 Gradle·npm의 1.0 이상 정식 패치이며 위 표에서 수동 검토 대상으로 분류한 프레임워크나 API 생성 도구가 아니거나, 같은 심각도의 운영 인프라 이미지 패치다.
- 공식 `renovate[bot]`이 같은 저장소에서 만든 보안 PR이며 버전·잠금 파일 외 실행 코드 변경이 없다.
- 보안 PR 변경 범위 검사와 전체 CI Gate를 통과했다.

심각도 누락, LOW/MODERATE, minor/major, 0.x는 수동 검토한다. 변경 범위 검사가 막으면 허용 범위를 넓히지 말고 별도 일반 PR로 수정·검증한다. Renovate가 받지 못한 Trivy·npm 감사 결과는 아래 자동 이슈로 추적한다.

### Java·npm 보안 패치 연결

- main에서 Gradle 설정이 바뀌면 [Gradle Dependency Submission](../../.github/workflows/gradle-dependencies.yml)이 실제로 해석된 간접 의존성까지 GitHub에 제출한다. 첫 병합 후 Actions에서 성공 여부와 Insights → Dependency graph의 tomcat-embed-core 버전을 확인한다. 실패하면 main에서 같은 워크플로를 수동 실행한다. 경보 생성에는 GitHub가 검토한 해당 버전의 보안 권고가 필요하다.
- Renovate가 루트 build.gradle의 Tomcat·Netty·HttpCore 5·Jackson 2/3 고정 버전을 Maven 패키지로 읽는다. 이들 패치와 frontend/package.json의 정식 패치는 패키지별로 분리한다. 보안 경보를 직접 받은 경우 위의 예외가 적용된다.
- 매일 03:30 [Security Scan](../../.github/workflows/security-scan.yml)이 백엔드 Trivy와 npm audit 결과를 [공식 Dashboard](https://github.com/ljkhyeong/happyGallery/issues/198)와 대조한다. HIGH·CRITICAL 중 같은 계열의 수정 버전 이상인 일정 대기 패치만 체크한다. npm은 루트에 설치된 직접 선언 또는 override만 대상이다. npm이 수정 가능 여부만 알려주면 동일 계열 패치를 요청하고 PR의 npm audit로 해결 여부를 검사한다.
- 일정 요청은 다음 Renovate 실행에서 처리한다. 일반 패치의 출시 후 7일 대기와 PR 수 제한을 유지한다. 목록에 후보가 없거나 승인이 필요한 경우에는 요청하지 않는다. 자동 처리가 막히면 검사 이슈와 #198의 경고를 확인하고 긴급 패치를 별도 검토한다. Java·npm PR 생성과 병합은 Renovate가 담당한다.

### Trivy와 Renovate 인프라 패치 연결

- Security Scan은 [#215](https://github.com/ljkhyeong/happyGallery/issues/215)와 실행 요약에 직전 유효 결과와 비교한 신규·증가·기존·해소 건수를 남긴다. 미해결 위험이 있으면 기존 실패 판정은 유지한다.
- [공식 Dashboard #198](https://github.com/ljkhyeong/happyGallery/issues/198)에 표시된 다섯 인프라의 단일 패치가 대상이다. GitOps와 main의 이미지 참조가 일치해야 하며 같은 저장소·버전 계열·변형의 후보만 검사한다. 전체 HIGH·CRITICAL 수 증가, 신규 CRITICAL·OS 지원 종료·비밀값 탐지가 있으면 요청하지 않는다.
- 일반 패치는 위험 항목이 줄어든 일정 대기(Awaiting Schedule) 항목만 앞당긴다. 기존 CRITICAL ID가 하나 이상 후보의 모든 등급과 패키지에서 사라지면 PR 제한(Rate-Limited)이나 출시 후 7일 대기 등 상태 검사 대기(Pending Status Checks) 중에도 해당 패치의 PR 생성을 요청한다. 수동 승인 대기와 중복 항목은 건드리지 않는다.
- 검사 중 main·GitOps·Dashboard가 바뀌면 다음 검사로 미룬다. 후보 검사에 실패하면 해당 후보만 제외하고 검사 실패를 기록한다. 전용 앱이 꺼져 있으면 Renovate가 다음 실행에서 요청을 처리한다. 필수 CI와 배포 호환성 검사, 한국 시간 00~04시 자동 병합 조건은 유지한다. Dashboard 형식이 달라지면 [연동 코드](scripts/infra_security.py)를 확인한다.
- 인프라별 패치 PR은 기준 브랜치의 코드로 이미지 한 줄과 고정 digest를 확인하고 기존·후보 이미지를 다시 검사한다. 위험 항목 수 증가, 신규 CRITICAL, 신규 OS 지원 종료, 비밀값 탐지, 검사 실패는 CI 통과를 막는다. HIGH가 새로 생겨도 전체 건수가 늘지 않으면 통과할 수 있으므로 요약의 신규 건수를 확인한다. 다른 마이너 버전으로 올리거나 의존성을 직접 바꾸는 일은 이 단계에서 수행하지 않는다.

### CRITICAL 인프라 패치 즉시 처리

1. 전용 GitHub App을 이 저장소에만 설치하고 Contents와 Pull requests 쓰기 권한을 부여한다. `codex/work-critical-*`에만 앱의 브랜치 생성이 가능하도록 별도 생성 제한 규칙을 먼저 구성한다. 기존 `hg-branches`의 해당 패턴을 분리할 때 갱신 제한도 유지한다. main과 GitOps 보호 규칙은 그대로 둔다.
2. `security-patch` 환경의 배포 브랜치를 main으로 제한하고 환경 Secret `PATCH_APP_PRIVATE_KEY`를 등록한다. 마지막으로 저장소 변수 `PATCH_APP_CLIENT_ID`를 설정한다. 이 변수를 제거하면 기존 Renovate 요청으로 돌아간다.
3. [Security Scan](../../.github/workflows/security-scan.yml)이 Dashboard에서 찾은 인프라 패치의 digest를 고정하고, CRITICAL 해소가 확인되면 전용 앱이 같은 실행에서 PR을 만든다. 앱 설정 오류는 실행 실패 이슈에서 확인한다. 일반 패치는 기존 정책을 따른다.
4. [Critical Image Merge](../../.github/workflows/critical-merge.yml)는 CI 성공 후 main의 코드로 작성자·커밋·단일 이미지 변경을 검증하고 고정 이미지를 다시 검사한다. 통과하면 시간 제한 없이 해당 SHA로 병합을 요청한다. main이 먼저 변경되면 자동 병합을 중단하므로 최신 main에서 Security Scan을 다시 실행한다.
5. 병합 후 기존 Production과 GitOps 승격 조건을 적용한다. 운영 반영은 [CI/CD 안내](cicd.md)에 따라 확인한다. 패치 후보가 없으면 긴급 이슈에서 수동 대응한다.

## 소스 분석

GitHub 기본 CodeQL 분석이 활성화돼 있으면 그대로 유지한다. 고급 설정을 사용할 저장소에서는 기본 분석과 중복되지 않는지 확인한 뒤 저장소 변수 `CODEQL_ADVANCED=true`를 설정한다. Java·JavaScript/TypeScript·Actions 분석은 main 대상 PR, 일요일 01:30 KST, 수동 실행에 적용한다. 결과는 Code scanning에서 확인하며 현재 CI Gate와 분리한다. 매일 실행하는 Trivy 소스 검사는 체크아웃한 현재 파일만 대상으로 한다. 전체 Git 이력과 push protection은 GitHub Secret scanning 설정에서 별도 확인한다.

## 정기 npm 감사 이슈

정기·수동 Security Scan의 `audit` 잡은 프론트 잠금 파일을 검사해 HIGH 이상이면 실패한다. `report` 잡은 같은 실행의 `npm-audit-report`를 읽어 모든 심각도의 권고를 별도 이슈에서 추적한다. 패키지 합계에는 간접 영향도 포함하며 중복 알림은 패키지와 권고 번호로 구분한다.

보고서가 없거나 집계와 실행 결과가 다르면 기존 npm 이슈를 보존하고 보고 잡을 실패 처리한다. 정상 검사에서 권고가 모두 해소되면 npm 이슈만 종료한다. 이미지 이슈의 판정에는 영향을 주지 않는다.

## 정기 Trivy 검사 이슈

`Security Scan`은 매일 03:30 KST 또는 main의 수동 실행에서 전체 CI와 독립적으로 npm audit, 현재 소스의 Trivy Secret 검사, 최신 후보 app·frontend 빌드 검사, GitOps 이미지 재검사를 병렬 실행한다. 후보 이미지는 게시하지 않는다. GitOps 검사는 `release.json`의 app·frontend digest와 같은 커밋의 manifest에서 추출한 MySQL·Redis·Grafana·Prometheus·Alertmanager 참조를 사용한다. 태그로 선언된 인프라는 검사 시점의 태그가 가리키는 이미지를 검사한다. Pod의 실제 imageID는 별도로 확인한다. 후속 `report` 잡이 같은 실행의 JSON 보고서와 검사 완료 상태를 읽고 GitHub 이슈를 관리한다. PR과 Production에서는 기존 검사·차단만 수행하고 별도 이슈를 생성하지 않는다. 일반 버전 변경 PR은 Renovate가 담당한다.

| 결과 | 자동 처리 |
| --- | --- |
| 소스 비밀값·npm·후보·GitOps 검사 또는 보고·긴급 PR 생성 작업 실패 | 독립된 `scan-status` 작업이 `[보안 검사] Security Scan 실행 실패`에 실패 작업명과 실행 링크를 기록한다. 같은 실패에는 중복 댓글을 달지 않고 정상 실행 후 종료한다. |
| HIGH·CRITICAL 취약점·비밀값 또는 OS 지원 종료 최초 발견 | `[보안 검사] GitOps·후보 이미지의 미해결 취약점` 이슈 생성 |
| GitOps 이미지에서 CRITICAL 발견 | 패치 유무와 관계없이 별도 긴급 이슈로 추적한다. 수정 버전이 없으면 즉시 노출 범위와 완화책을 검토한다. GitOps 검사 미완료 시 기존 긴급 이슈를 보존한다. |
| 같은 발견사항이 반복됨 | 같은 이슈의 본문·최신 실행 링크만 갱신하며 중복 댓글을 남기지 않음 |
| 새 항목·심각도 상승·발견 건수 증가 | 기존 이슈에 댓글을 한 번 남김 |
| 일부 항목 해소 | 본문에서 제외하며 나머지 항목은 계속 추적 |
| 전체 이미지의 검사가 정상 완료되고 추적 대상이 없음 | 이슈 종료. 이후 재발하면 같은 이슈를 다시 엶 |
| 보고서 누락·파손·실행 출처 불일치·검사 실패 | `[보안 검사] 정기 이미지 검사 미완료` 이슈로 구분하고 기존 취약점 이슈를 보존 |

실행 취소나 이슈 API 장애로 상태 기록 자체가 실패한 경우 Actions 실행 내역을 확인한다.

이미지 이슈에는 이미지·CVE·패키지·설치 버전·수정 버전·심각도·건수·실행 링크를 기록한다. 비밀값은 규칙과 건수만 표시하며 원문·소스 줄은 게시하지 않는다. 수정판이 없는 취약점도 유지한다.

발견 항목이 200개를 넘어도 하나의 이슈에서 전체 항목을 추적한다. 이미지별 CRITICAL·HIGH 합계는 중복을 합친 항목 수이며 OS 지원 종료는 HIGH에 포함한다. 상세 표는 CRITICAL부터 최대 100개까지 본문 크기에 맞춰 표시한다. 생략한 항목은 실행 보고서에서 확인한다.

자동 비교 기록은 본문에 압축해 저장하고 크기가 크면 같은 이슈의 상태 댓글에 나눠 저장한다. 본문의 상태 표식과 상태 댓글을 수정·삭제·복제하지 않는다.

오래된 검사 결과가 새 상태를 덮지 않도록 소스가 현재 main과 다르거나 더 최신 정기 실행이 이미 반영됐으면 갱신을 건너뛴다. 취약점 이슈의 종료는 **검사한 후보와 GitOps 선언 이미지에서 추적 대상이 사라졌다는 뜻**이며, 실제 운영 반영 여부는 Production·Argo CD에서 따로 확인한다. 검사 도중 main이 갱신돼 건너뛴 결과는 다음 정기 검사 또는 main의 수동 실행으로 다시 확인한다.

`issues: write`는 정기 검사의 후속 보고 잡에만 부여한다. 이슈 생성·댓글·종료 알림의 수신은 저장소 Watch 또는 해당 이슈의 Subscribe와 개인 알림 설정을 따른다. GitHub 알림 설정의 Actions에서 이메일·웹 알림과 실패한 workflow만 알림받기를 선택하면, 이슈 보고 자체가 실패한 경우도 확인할 수 있다. 별도 메일 발송 서버나 Renovate 실행 서버는 추가하지 않는다.

## 관리 범위

| 대상 | 자동화 범위 | 병합·적용 |
| --- | --- | --- |
| Spring Boot·Security·JDBC·Gradle 의존성, npm | 버전 갱신·지원되는 보안 수정 PR | 위 검토 주기와 보안 갱신 기준 적용 |
| Gradle Wrapper·GitHub Actions·Python 도구 | 버전·SHA 갱신 PR | 수동 검토 |
| Dockerfile의 JDK·Node·OS 기반 이미지 | 다단계 이미지 태그·digest PR | JDK·Node·Nginx 패치와 digest 자동병합 |
| 저장소의 DB·모니터링·Kubernetes 이미지 | manifest 태그·digest PR | 운영 5종의 패치와 digest 자동병합. 다른 태그 변경은 별도 전환 |
| 실행 중인 k3s·Ingress·호스트 커널·SSH·OS 패키지 | 현재 저장소에 설치 버전 선언이 없어 Renovate가 직접 갱신하지 않음 | OS 보안 업데이트·노드 점검과 재부팅은 별도 운영 |
| DB 내부 pgvector 확장 | JDBC/컨테이너 버전 갱신과 별개 | 확장 호환성·SQL upgrade 절차 별도 검토 |

Java·npm 갱신은 Renovate에서 관리한다. `security_update.py`는 Trivy 보고서의 지원되는 동일 계열 Java 수정 버전을 **읽기 전용으로 제안**하는 수동 보조 도구다. 자동 배포·파일 변경을 하지 않는다.

## 검증

`python3 -m unittest discover -s deploy/k3s/scripts/python_tests`, `bash deploy/k3s/scripts/validate.sh`, `actionlint`로 저장소 변경을 확인한다. Renovate 설정은 공식 `renovate-config-validator --strict .github/renovate.json`으로 검증한다. 앱 설치·브랜치 보호·첫 PR 자동병합과 실제 운영 배포는 GitHub·운영 서버에서 별도로 확인한다.
