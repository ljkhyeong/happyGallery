# HANDOFF

## 로컬 변경 main 통합 (2026-12-09)

- 사용자 요청은 로컬에 남은 변경의 원격 main 반영·PR 검사·병합까지다. 통합 폴더 `/tmp/hg-release-20261209`, 브랜치 `codex/work-local-updates-20261209`. 기준 원격 main `55612a22`와 로컬 `8b06ca76`의 tree가 같다. 원본 Mac checkout과 개별 작업 폴더는 보존한다.
- 통합 대상: Renovate·Python 운영 도구(`61d9ef99`), SEO 검사 분리(`4019a73a`), API/Worker 실행 역할(`e52f250f`), Flyway 이력 기반 DB 전환(`72c12797`, 통합 `cbacedb1`). 원본 폴더의 소셜 가입 등 19개 잔여 파일은 이미 main과 같고, 이전 Ruby Argo CD 대안은 최신 구현으로 대체됐다. checkout 생성 때의 `gradlew.bat` 줄바꿈 차이는 제외한다.
- Worker 기본 설정은 false로 합본을 유지한다. 실제 DB 변경 migration은 추가하지 않았다. 실행·설치·한계는 `deploy/k3s/cicd.md`, `worker.md`, `seo-checks.md`, `dependency-updates.md`, `rolling-deployments.md`와 ADR-0051을 따른다.
- 통합 검증: `PYTHONPATH=/tmp/hg-pyyaml bash deploy/k3s/scripts/validate.sh` 성공(89건 실행·실패 0, Unix socket·실제 MySQL 검사 클래스는 환경 제한으로 생략), `/tmp/hg-release-validate.log`. workflow 4개 actionlint 통과. 프론트 typecheck 성공(`/tmp/hg-release-typecheck.log`). 기존 동일 Java 코드의 역할 검사·운영 guard·배포 잠금·architectureTest, 프론트 build·SEO 검사 결과는 `/tmp/hg-worker-*.log`를 재사용한다.
- 종료 검사에서 소스 호환성·문법 검사를 진행했으나 현재 Mac의 Gradle 잠금용 소켓 생성 권한 때문에 architectureTest 준비가 막혔다(`/tmp/hg-release-final.log`). 코드 회귀로 판단하지 않는다. 원격 PR CI에서 백엔드 전체·Prometheus 규칙·실제 MySQL 검사를 확인한 뒤 병합한다.
- 남은 행동: GitHub 연결 도구로 통합 브랜치 게시·PR 생성, 해당 head의 필수 CI 확인, main 병합. 로컬 Git/gh는 DNS·인증 접근 제한으로 직접 게시하지 못한다. main 병합 시 CD_ENABLED가 true이면 Production이 실행된다. 호스트 Python 실행기 설치(`schema_guard.py` 포함), Renovate 앱 연결·필수 CI Gate 설정, 운영 Sentry 수신·제공자 약관 설정은 별도 운영 작업이다.
