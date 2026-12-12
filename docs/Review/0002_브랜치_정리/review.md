# 2026-12-12 브랜치 정리

기준 main은 `3207bd272d0ac7aa2b0b02c2cb4d38524cde3934`다. 사용자의 삭제·PR 게시 요청에 따라 브랜치와 실제 코드, 닫힌 PR을 대조했다. main 병합·운영 배포는 수행하지 않는다.

## 원격 정리

| 삭제한 브랜치 | 판단 | 복구 근거 |
|---|---|---|
| `codex/work-contract-retirement-generator-20261212` | #205 병합 완료, main의 조상 | PR #205·main 이력 |
| `codex/work-social-login-back-navigation` | #204 병합 완료, main의 조상 | PR #204·main 이력 |
| `codex/work-20261016-dependabot-fixes` | #179 종료, Boot 갱신은 #201로 대체. 오래된 묶음은 최신 보안 버전과 충돌하므로 재게시하지 않음 | `archive/20261212/remote/codex/work-20261016-dependabot-fixes` |
| `codex/work-20261030-design-review` | #183 종료, 접근성은 #202로 추출. 미채택 디자인·리팩토링은 일괄 게시하지 않음 | `archive/20261212/remote/codex/work-20261030-design-review` |
| `codex/work-20261120-kst-time` | #200 종료. 데이터 변환·중지·복구가 필요한 보류 전환 | `archive/20261212/remote/codex/work-20261120-kst-time` |

보류 원본 세 개는 원격 태그 게시 성공을 확인한 뒤 삭제했다. 원격 삭제는 확인한 SHA에 대한 lease와 atomic push를 사용했다. `main`과 운영용 `gitops-production`은 유지한다.

## 로컬 정리

| 삭제한 브랜치 | 현재 main과 대조한 판단 |
|---|---|
| `claude/affectionate-tu-c76192` | 관리자 API별 기본 응답 fixture가 남아 있어 최신 main에 맞춰 별도 PR로 추출 |
| `claude/happygallery-frontend-e2e-failures-f5ec6d` | 회원 혜택 mock·상품 fixture·쿠폰 선택자 수정은 현재 코드로 대체됨. 미정의 요청 일괄 차단은 미채택 원본으로 보존 |
| `claude/nice-nightingale-478321` | 상품·재고·스마트스토어의 400 입력 오류 처리는 #182에 반영. 저장 전 검증 순서 등의 차이는 원본 보존 |
| `claude/upbeat-mccarthy-23c2c9` | 이용권 결제 선택·예약 취소 상태·후기 mock·비회원 안내 검증이 현재 코드로 대체됨 |
| `codex/work-20261016-dependabot-fixes` | 원격 보류 작업과 동일, 위 원격 태그로 보존 |
| `codex/work-20261017-gradlew-bat-eol` | 실제 수정은 #199에 동일 패치로 반영, 나머지는 지난 인계 |
| `codex/work-20261030-admin-input-400` | #182 병합 완료, main의 조상 |
| `codex/work-20261030-design-review` | 로컬과 원격의 끝 커밋이 달라 각각 태그로 보존 |
| `codex/work-20261120-kst-time` | 로컬과 원격의 끝 커밋이 달라 각각 태그로 보존 |
| `codex/work-sentry-observability` | 주요 운영 코드·로그·브라우저 추적은 #192 반영. 현재 CI·배포 설정을 이전 내용으로 되돌리지 않음 |
| `worktree-agent-ad79642efacb5c73c` | 옛 디자인 계열 작업. 미채택 리팩토링은 원본 태그로 보존 |

11개 모두 삭제 전 `archive/20261212/local/<원래 브랜치명>` 로컬 태그를 만들었다. 연결된 worktree 8개는 같은 HEAD의 detached 상태로 바꿨다. 파일은 삭제하지 않았으며, 기존 `gradlew.bat` 줄바꿈 차이도 보존했다. 병합된 #121·#158의 로컬 조회용 `refs/remotes/pr/121`·`refs/remotes/pr/158`도 제거했다.

원격 보류 원본은 `git fetch origin tag <위 태그>` 후 `git switch -c codex/work-<새 이름> <태그>`로 복구한다. 로컬 원본은 fetch 없이 해당 로컬 태그에서 복구한다. 정리 전 전체 ref의 추가 백업은 `/tmp/hg-branch-cleanup-20261212.bundle`이며 bundle 검증을 통과했다. 임시 파일은 영구 보관 수단으로 간주하지 않는다.

## 게시할 변경과 검증

관리자 E2E 네 spec에서 시나리오별 충돌·실패·재시도 단정은 유지하고, 주변 조회의 기본 응답을 공용 fixture로 추출했다. 응답은 생성 API 반환 타입으로 검사하며 등록되지 않은 경로·GET 이외 요청은 오류로 처리한다. 정산 응답의 기간은 요청 query를 따른다. HTTP 계약·운영 코드·화면은 바꾸지 않는다.

- `npm run typecheck`와 변경 TypeScript의 지역 ESLint 검사 통과.
- `PLAYWRIGHT_SKIP_MFA_WEB_SERVER=1 npx playwright test tests/e2e/admin-content-recovery.spec.ts tests/e2e/event-coupon-admin.spec.ts tests/e2e/history-pagination.spec.ts tests/e2e/picker-resilience.spec.ts --project app --grep '@admin|관리자 상품별 Q&A'`: 9건 통과, 첫 시나리오는 Vite 의존성 캐시의 `504 Outdated Optimize Dep`로 로딩 실패.
- trace에서 위 캐시 오류를 확인했다. 캐시가 준비된 후 같은 명령의 대상을 `admin-content-recovery.spec.ts --grep P8-CONTENT-1`로 좁혀 1건 통과. 관련 시나리오 10건을 모두 확인했다.
- 서버 DB를 사용하지 않는 API mock 시나리오다. SSR upstream의 백엔드 미기동 로그는 업무 통합 테스트 성공으로 해석하지 않는다. 백엔드·결제 실연동 검증은 이번 테스트 변경 범위에 포함하지 않는다.
