# HANDOFF

## 배포 중 운영 지표 갱신 유지 (2026-12-12)

- 사용자 승인: 운영 지표 갱신 수정·검증·커밋에 이어 작업 브랜치 게시와 main 대상 PR 생성을 요청했다. main 병합·운영 배포는 요청하지 않았다.
- 사용자 증상: 배포할 때마다 `OperationalBacklogRefreshStalled` critical 6종이 발생한다. 배포 후 `.deployment-in-progress/owner`는 없었고 최근 30분의 갱신 실패·배치 잠금 오류 검색 결과도 없었다. 운영 접속 설정이 없어 배포 시점 지표·로그의 직접 대조는 미확인이다.
- `ScheduledExecutionGuardAspect`가 조회 전용 모니터링까지 실행 보류하던 경로를 수정했다. `application.monitoring`의 정기 조회는 인스턴스별로 배포 중에도 실행한다. 업무 배치의 실행 보류·공유 잠금과 실제 DB 조회 실패·지연 경보는 유지한다. ADR-0015와 롤링 배포 안내에 적용 범위를 반영했다.
- 시작 SHA `3207bd272d0ac7aa2b0b02c2cb4d38524cde3934`. 원본의 기존 프런트 E2E 변경 5개는 보존했고, `.git` 쓰기 제한으로 `/tmp/hg-backlog-monitoring-20261212`의 `codex/work-backlog-monitoring-20261212`에서 변경을 관리한다. 원격 게시 전 상태이며 운영 배포는 실행하지 않았다.
- 검증: 준비된 의존성으로 운영 Java 소스 1,455개와 선택한 테스트를 Java 25로 컴파일했다. JUnit Launcher 직접 실행으로 `MonitoringSchedulingTest` 2건, `ScheduledExecutionGuardAspectTest` 3건, `OperationalBacklogMetricsTest` 1건, `LayerDependencyPolicyTest` 11건 등 17건 통과. 수정 전 aspect에서는 신규 회귀 2건이 갱신 차단으로 실패하는 것을 확인했다. 기록은 작업 폴더 `.gradle/backlog-verification/`의 `main.args`, `test.args`, `test-command.json`, `tests.log`, `before-tests.log`다.
- Gradle 실행은 전역 배포본 lock 쓰기 권한과 별도 `GRADLE_USER_HOME`의 소켓 생성 제한으로 준비 단계에서 실패했다. 지역 검사 공백 확인은 통과했으나 Gradle 태스크를 통과로 보고하지 않는다. 정상 환경에서 `./gradlew :application:test --tests '*MonitoringSchedulingTest' --tests '*ScheduledExecutionGuardAspectTest' --tests '*OperationalBacklogMetricsTest'`와 `PYTHONPATH=<프로젝트 Python 의존성> python3 tools/agent_feedback.py final 3207bd272d0ac7aa2b0b02c2cb4d38524cde3934`를 실행한다. 코드·의존성이 같으면 직접 실행 검사는 재사용한다.
- 다음 행동: 원격 작업 브랜치와 main 대상 PR을 게시하고 해당 PR의 CI에서 정식 Gradle 검사를 확인한다. main 병합·운영 배포는 추가 요청 전 진행하지 않는다. 운영 적용 뒤 다음 배포에서 여섯 backlog 지표가 계속 갱신되고 해당 경보가 재발하지 않는지 확인한다. 현재 진행 중인 경보를 배포 전 코드 수정만으로 해소한 것은 아니다.
- 다음 경로: `application/src/main/java/com/personal/happygallery/application/batch/ScheduledExecutionGuardAspect.java`, `application/src/test/java/com/personal/happygallery/application/monitoring/MonitoringSchedulingTest.java`, `docs/ADR/0015_Observability_로깅과_비즈니스_예외/adr.md`, `deploy/k3s/rolling-deployments.md`.

## 계약 폐기 기록 생성 명령 (2026-12-12)

- 사용자 지적: 계약 폐기 JSON의 기준 커밋·키 경로·해시를 사람이 직접 쓰기 불편하다. 생성 명령으로 기계적 필드를 채우고 사람은 검토 근거만 답하도록 개선했다. 이후 브랜치 정리 요청으로 이 변경의 작업 브랜치 게시·main 대상 PR 생성이 승인됐다.
- 기준은 실제 원격 main `8a585c3bb04da5873d57a03f7e1029c5b482bfe4`다. 기존 PR #203은 병합됐으며 CI `48904530254`의 검사 15개가 통과했다. 원본 작업 폴더도 같은 main으로 동기화됐다. 생성 도구 변경은 작업 중 동기화와 분리해 별도 사본에 보존한다. Git 쓰기가 가능한 `/tmp/hg-admin-enrollment-20261212`의 `codex/work-contract-retirement-generator-20261212`에서 이번 변경만 관리한다.
- `deploy/k3s/scripts/prepare_contract_retirement.py --name <전환명>`은 기본 `origin/main`과 현재 OpenAPI·설정을 비교해 삭제된 전체 경로·schema·보호 설정을 찾고, 기준 SHA·서울 날짜 ID·해시·범위를 생성한다. 사람은 이유·호출자/구버전 영향·복구·검증의 네 질문에 답한다. 구체적 사용법은 [롤링 배포 안내](deploy/k3s/rolling-deployments.md#의도된-계약-폐기), 설계는 [ADR-0052](docs/ADR/0052_검토한_계약_폐기_전환/adr.md)를 따른다.
- 생성기는 기존 검토 중 파일을 기본 보존하고 `--overwrite`가 있어야 교체한다. 입력 취소·대상 변경·참조 잔존·범위 밖 비호환 변경이면 저장하지 않는다. 기존 폐기 검증기와 보호 설정 판정을 재사용하며 CI 허용 범위를 바꾸지 않는다.
- 검증: `PYTHONPATH=/tmp/hg-pythondeps python3 -m unittest discover -s deploy/k3s/scripts/python_tests` 128건 중 126건 통과, Unix socket bind 제한으로 2건 skip. 생성 명령 회귀 11건을 포함하며 실제 CLI 입력→JSON 저장→기존 소스 검사 연동을 검증했다. 현재 프로젝트의 최초 설정 폐기 5개 항목도 자동 탐지했고 기존 기록의 경로·해시와 일치했다. 코드·의존성·환경이 같으면 결과를 재사용한다.
- Python 의존성은 `deploy/k3s/scripts/requirements.txt`에 고정돼 있다. 현재 도구 환경은 PyYAML 6.0.2 공식 소스를 blob SHA로 검증한 `/tmp/hg-pythondeps`를 `PYTHONPATH`로 지정한다. 일반 터미널은 프로젝트 Python 의존성을 설치한 환경을 사용한다.
- 다음 행동: 위 최신 main 기준 작업 브랜치를 PR로 게시하고 해당 PR의 CI를 확인한다. main 병합·운영 배포는 이번 브랜치 정리에 포함하지 않는다. 실제 휴대폰 QR 스캔·네이티브 인증 앱 전환 확인은 별도로 남아 있다.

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
