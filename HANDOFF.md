# HANDOFF

## 소셜 로그인 뒤로가기 버튼 복구 (2026-12-12)

- 시작 SHA `613759641e9c6d705ed082ad462c6a2aaacd555f`, 시작 시 미커밋 변경 없음. `SocialLoginButtons`가 `pageshow`에서 연결 중 상태를 해제하도록 수정했다. 로그인·회원가입 모두 적용하며 기준 PRD에 복귀·재시도 동작을 반영했다.
- `frontend/tests/e2e/social-login-return.spec.ts`에 로그인·회원가입별 실제 뒤로가기와 `persisted: true` 이벤트를 이용한 캐시 복원 회귀 4건을 추가했다. 캐시 복원 검사는 204 응답으로 문서를 유지해 비활성 상태를 만든 뒤 이벤트를 보낸다. 버튼 재활성화·다른 제공자 재시도·원래 목적지 보존을 확인한다.
- 검증: `frontend`에서 `npm run typecheck`, 변경 TSX·spec ESLint, Playwright `--list`(4건) 통과. 지역 검사에는 `PYTHONPATH=/Users/lim/.codex/venvs/skill-validation/lib/python3.14/site-packages`를 지정했다. 코드·설정·환경이 같으면 통과 결과를 재사용한다.
- 미확인: `PLAYWRIGHT_SKIP_MFA_WEB_SERVER=1 npx playwright test tests/e2e/social-login-return.spec.ts --project=app`는 테스트 서버 `127.0.0.1:3001` 바인딩이 `EPERM`으로 차단돼 테스트 본문을 실행하지 못했다. 로컬 서버 실행이 허용되는 환경에서 해당 4건을 실행해야 한다.
- 커밋·푸시: 사용자 요청에 따라 변경 4개 파일을 `codex/work-social-login-back-navigation` 브랜치로 게시한다. 로컬 `.git/refs/heads/...lock` 생성은 `Operation not permitted`로 차단돼 GitHub 연결에서 시작 SHA를 부모로 하는 커밋과 원격 브랜치를 생성한다. 로컬 작업 트리는 `main`의 미커밋 변경 상태이므로 Git 쓰기가 허용되는 환경에서 원격 브랜치를 받아 연결해야 한다. PR·병합은 요청하지 않았다.
- 다음 경로: `frontend/src/features/customer-auth/SocialLoginButtons.tsx`, `frontend/tests/e2e/social-login-return.spec.ts`, `docs/PRD/0001_기준_스펙/spec.md`. 아래 Trivy 후속 확인은 별도 작업으로 보존한다.

## 정기 Trivy 검사 이슈 추적 (2026-12-10)

- 사용자 승인 범위는 정기 Trivy 실패의 이슈·알림 추적 구현·검증·커밋과 추가 요청한 작업 브랜치 푸시·main 대상 PR 게시다. 병합·운영 반영은 요청하지 않았다. 기존 CI 개선 PR #196은 main에 반영됐다.
- 작업 폴더 `/tmp/hg-security-issues-20261210`, 브랜치 `codex/work-security-scan-issues-20261210`, 시작 SHA `7801c6659185f1e18ac77c2cb3c0cc8389a2a980`. 원본 작업 트리의 홈 제목·PRD·인계 변경은 보존했다.
- 정기 Security Scan의 후속 잡이 같은 실행의 두 후보 이미지 보고서·검사 완료 상태를 확인한다. 미해결 발견사항은 한 이슈로 추적하며 동일 결과는 본문만 갱신한다. 새 항목·심각도 상승·건수 증가·재발 때 댓글을 남기고 두 이미지의 완료된 재검사로 해소를 확인해야 종료한다. 검사 장애는 별도 이슈로 관리하며 기존 취약점 이슈를 보존한다. 정책·수신 설정은 `deploy/k3s/dependency-updates.md`를 따른다.
- `issues: write`는 정기 검사의 보고 잡에만 부여한다. PR·Production은 기존 검사만 유지한다. 자동 이슈는 GitHub Actions 봇이 작성한 전용 표식의 이슈만 관리한다. 소스가 현재 main과 다르거나 더 최신 실행이 반영됐으면 갱신하지 않는다. 비밀값 원문·소스 줄은 이슈로 보내지 않는다. 이슈 종료는 후보 이미지 기준이며 실제 배포 완료를 의미하지 않는다.
- 검증: `PYTHONPATH=/tmp/hg-pyyaml bash deploy/k3s/scripts/validate.sh` 통과. Python 102건 중 100건 통과·환경 제한 2건 생략, `/tmp/hg-trivy-issues-validate.log`. 신규 이슈 수명주기·누락/파손 보고서·재시도·출처·원문 비공개 등 13건 포함, 별도 기록 `/tmp/hg-trivy-issues-focused.log`. workflow 4개 actionlint 통과. 같은 코드·설정·환경이면 재사용한다.
- 실제 성공한 Security Scan `48224047720`의 두 JSON artifact로 SchemaVersion·ArtifactType·후보 이미지 이름과 파서 호환성을 확인했다. 발견사항 0·검사 오류 0이었다. 실제 GitHub main ref·봇 이슈 페이지 조회도 읽기 전용으로 통과했다. workflow 토큰의 실제 이슈 쓰기와 알림 수신 검증은 남았다.
- 종료 검사: `PYTHONPATH=/tmp/hg-pyyaml python3 tools/agent_feedback.py final 7801c6659185f1e18ac77c2cb3c0cc8389a2a980` 통과, `/tmp/hg-trivy-issues-final.log`. 새 파일을 포함한 전체 diff에서 기존 검사 유지·보고 권한·중복 알림·불완전 검사에 의한 잘못된 종료를 검토했다.
- 남은 확인: main 반영 후 수동 또는 다음 정기 Security Scan에서 실제 GitHub 이슈 생성·갱신·종료와 알림 수신을 확인한다. 로컬에서는 GitHub API 대역으로 검증했으며 실제 이슈를 게시하지 않았다. 이메일·웹 알림 수신은 Watch/Subscribe와 개인 GitHub 알림 설정을 따른다.
- 다음 경로: `.github/workflows/security-scan.yml`, `.github/actions/scan-images/action.yml`, `deploy/k3s/scripts/trivy_issues.py`, `scripts/python_tests/test_trivy_issues.py`, `deploy/k3s/dependency-updates.md`.
