# HANDOFF

## 관리자 계정 등록 정리와 MFA 화면 개선 (2026-12-12)

- 사용자 승인: 최초 관리자 설정 API 제거, MFA 등록 QR 코드 추가, 인증 앱 연결 실패 안내 추가. 원격 작업 브랜치 게시와 main 대상 PR 생성까지 추가 승인했다. 병합·운영 배포는 요청하지 않았다. 시작 SHA `33e44da760ec57caab6d1392ae4da84e1fdfc2cf`, 시작 시 미커밋 변경 없음.
- 최초 설정 Controller·DTO·service·port·잠금 adapter·전용 테스트·토큰/처리율 설정·운영 스크립트를 제거했다. 계정은 BCrypt 해시로 DB에 직접 등록한다. 기존 로그인·MFA와 Flyway 이력은 유지하며 `admin_setup_lock`은 이전 배포 호환성을 위해 사용하지 않은 채 보존한다. [운영 절차](deploy/k3s/README.md#관리자-계정-등록), PRD-0001·0004와 관련 ADR에 반영했다.
- `frontend/src/features/admin-auth/AdminMfaSettings.tsx`에 로컬 생성 QR(`AuthenticatorQrCode.tsx`)와 직접 입력 안내를 추가했다. `qrcode@1.5.4`의 공식 배포 tarball 캐시로 의존성·lock을 생성했으며 기존 패키지 버전/무결성은 유지했다. `path-exists`의 dev 전용 표식만 런타임 의존성에 맞춰 제거됐다. 비밀키는 외부 QR 서비스로 보내지 않는다.
- `authenticatorApp.ts`는 otpauth 연결 후 2.5초 동안 창 전환이 없으면 “인증 앱을 열지 못했습니다”로 시작하는 alert를 띄운다. 설치 여부를 단정하지 않고 앱 설치 확인·QR·등록 키 입력을 안내한다. blur·pagehide·숨김·등록 완료/화면 해제 시 취소한다. 브라우저가 설치 여부를 직접 제공하지 않아 실패 판정은 추정이며, QR·직접 입력을 항상 대체 경로로 제공한다.
- Java 검증: Java 25 javac로 운영 소스 1,455개 컴파일 통과. 선택한 REST Docs·처리율·MFA·정책 테스트는 `/tmp/hg-admin-setup-tests/RunSelectedTests`로 직접 실행해 108건 통과, `LayerDependencyPolicyTest`는 11건 통과. 정식 Gradle은 기본 cache lock 쓰기 제한, 별도 GRADLE_USER_HOME에서는 소켓 생성 EPERM으로 빌드 시작 전에 중단됐다. 직접 실행은 캐시 JAR classpath를 사용했으므로 정식 Gradle/CI 결과로 보고하지 않는다.
- OpenAPI: Gradle 대신 `/tmp/hg-admin-setup-tests/GenerateOpenApiWithoutDb.java`에서 현재 운영 Controller 89개·Springdoc·기존 `OpenApiSpecGenerator.generateOpenApi`를 사용해 생성했다. 기존 명세와 비교해 setup 경로 2개·스키마 2개만 제거됐고 다른 경로·스키마·metadata는 일치했다. `npm run api:generate` 성공, 생성 client diff 없음.
- 프런트 검증: `node --test tests/unit/authenticatorApp.test.mjs` 8건, 변경 파일 ESLint, `npm run build` 통과. 같은 코드·의존성·설정이면 재실행하지 않는다. `npx --no-install playwright test tests/e2e/admin-auth-mfa.spec.ts --project=admin-mfa`는 fixture 서버 listen EPERM(127.0.0.1:3001)으로 준비 단계 실패. 실제 QR 스캔·앱 연결·390/1280px 화면은 미확인이다.
- 최초 작업의 지역/종료 검사는 PyYAML 미설치로 중단됐으나, CI 복구 세션에서 고정 버전 PyYAML 6.0.2 공식 소스를 Git blob SHA로 검증해 `/tmp/hg-pythondeps`에 준비했다. 이후 `PYTHONPATH=/tmp/hg-pythondeps`로 지역·종료 검사를 실행할 수 있다. 기존 Java 전체 범위의 정식 Gradle 제약은 별도 CI에서 확인한다.
- 원본 `.git` 쓰기가 제한돼 작업 브랜치 생성이 실패했다. 변경은 현재 작업 폴더에도 남기고 `/tmp/hg-admin-enrollment-20261212`의 별도 로컬 사본, 브랜치 `codex/work-admin-enrollment-20261212`에서 관리한다. 커밋 SHA와 상태는 이 사본에서 확인한다.
- 후속 문구 수정: [PR #203](https://github.com/ljkhyeong/happyGallery/pull/203)에 앱 설치 여부를 단정하지 않는 연결 실패 안내를 반영한다. 문구 변경의 `npm run typecheck`·변경 파일 ESLint·diff 검사는 통과했으며 기존 동작 검사 결과는 재사용한다.
- CI 복구: 실행 `48902158301`은 최초 설정 경로 2개·전용 schema 2개·`app.admin.setup` 삭제를 Rolling Compatibility가 차단해 후속 빌드가 실행되지 않았다. `contract-retirement.json`에 기준 커밋·삭제 항목 해시·운영 전제를 고정하고, 기록이 추가·교체된 전환에만 해당 삭제를 반영한다. 다른 API 삭제·MFA 설정 변경·SQL 검사는 유지한다. [ADR-0052](docs/ADR/0052_검토한_계약_폐기_전환/adr.md)와 [실행 규칙](deploy/k3s/rolling-deployments.md#의도된-계약-폐기) 참고.
- CI 복구 검증: `PYTHONPATH=/tmp/hg-pythondeps python3 -m unittest discover -s deploy/k3s/scripts/python_tests` 117건 중 115건 통과, 2건은 Unix socket bind 제한으로 skip. 새 폐기 회귀 15건을 포함한다. 작업 사본에서 `tools/check_working_compatibility.py 33e44da760ec57caab6d1392ae4da84e1fdfc2cf`는 검토한 5개 항목만 적용해 통과했고, `tools/agent_feedback.py final dd07187d3f7a99901ec85c84d143a88a9913f24b`도 통과했다. 같은 코드·환경이면 결과를 재사용한다.
- 다음 행동: 원격 작업 브랜치의 PR에서 정식 Gradle·브라우저 검증 CI를 확인한다. 로컬 환경 제한이 해제되면 `./gradlew --no-daemon :application:architectureTest :adapter-in-web:openapi3`와 위 MFA E2E, `python3 tools/agent_feedback.py final 33e44da760ec57caab6d1392ae4da84e1fdfc2cf`를 확인한다. 정식 OpenAPI가 바뀌면 client 재생성·diff 확인 후 필요한 검사만 다시 실행한다.

## 미병합 PR 재정리 (2026-12-11)

- 사용자 승인: main 기준 필요한 변경 선별·구현·검증·커밋·작업 브랜치 게시와 PR 정리. main 병합·운영 배포는 요청하지 않았다.
- 시작 SHA `613759641e9c6d705ed082ad462c6a2aaacd555f`, 원본 작업 트리는 변경 없음. 원본 `.git` 쓰기 제한으로 별도 사본 `/tmp/hg-branch-audit-20261211.git`의 작업 폴더를 사용했고 기존 작업 폴더의 미커밋 변경을 보존했다.
- #179는 최신 main에서 런타임 갱신만 재작성한 #201로 대체해 닫았다. 최종 범위는 Spring Boot 플러그인/BOM 4.1.2다. Java Sentry 8.65.0은 별도 호환성 검증을 완료하지 못해 제외했고 현재 8.25.0을 유지한다. CI에서 드러난 공유 Logback 초기화 표식 누락은 #201에서 테스트 시작 전 cleanUp으로 수정했다. 작업 폴더 `/tmp/hg-pr-resolution-20261211`, 원격 브랜치 `codex/work-dependency-runtime-20261211`.
- #200은 보류 이유를 남겨 닫았다. 현재 UTC/서울 변환 경로를 유지한다. 데이터 일괄 변환·앱 중지·복구가 필요한 작업이므로 구체적인 요구가 확인되면 별도 전환 설계로 재개한다. 원본 브랜치는 보존했다.
- #183은 #202로 대체해 닫았다. 742개 파일을 분류하고 현재 디자인을 유지하며 접근성 3건만 추출했다. 원본 브랜치는 보존한다. [판단·미확인 범위·후속 후보](docs/Review/0001_PR_183_재검토/review.md), [파일 분류](docs/Review/0001_PR_183_재검토/files.csv) 참고. 작업 폴더 `/tmp/hg-accessibility-extract-20261211`, 브랜치 `codex/work-accessibility-extract-20261211`.
- 홈·작품·클래스·이벤트 비교 자료는 실제 양쪽 SSR 소스로 생성했다. 8개 응답 200. 로컬 listen 제한과 브라우저의 로컬 파일 열기 차단으로 스크린샷·반응형 최종 확인은 미실행이다. 현재 main 유지가 기본이며 비교 후 취향이 갈리는 디자인만 선택한다.
- 접근성 검증: production build·지역 검사 통과. 프런트 단위 74건 중 72건 통과, 서버 필요 2건은 listen EPERM으로 준비 단계 실패. 원격 CI `48718979722`의 검사 15개·Browser Smoke E2E 22건이 통과했다. 회원/비회원 예약 변경 2건과 빈자리 알림 창 이름 검사를 포함한다. 코드·설정·의존성·환경이 같으면 이 통과 결과를 재사용한다.
- #201 검증: 지역 diff 검사 통과. 로컬 종료 검사는 Gradle 배포본 lock 쓰기 권한으로 architectureTest 실행 전에 중단. 초기 SDK 갱신의 오류 수집 유지 검증과 Boot 패치의 INFO 로그 유입을 분리했다. 상세 실패 로그·공식 LogbackLoggingSystem의 초기화 표식 검사로 테스트 환경을 다시 읽지 않던 구조를 확인해 cleanUp 후 초기화하도록 고쳤다. 수준·마스킹·추적·중복 이벤트 방지 단정은 유지한다. 최신 head의 CI 상태는 #201 본문에서 확인한다.
- 기존 #182·#199는 CI 15개 통과·검토 가능 상태다. 이번 작업에서는 병합하지 않았다. 정기 Trivy 이슈 추적은 #197로 main에 반영됐으며 실제 이슈 쓰기·알림 수신 확인은 운영 후속으로 남아 있다. 관련 경로 `.github/workflows/security-scan.yml`, `deploy/k3s/dependency-updates.md`.
- 다음 행동: #201·#202의 최신 필수 CI 상태는 각 PR 본문에서 확인한다. 접근성 코드의 브라우저 검증은 통과했으며, 작성자용 `happygallery-design-comparison.html`을 열어 취향이 갈리는 디자인만 선택한다. 브라우저로 확인하지 않은 디자인을 완성 판정하지 않는다.
