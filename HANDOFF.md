# HANDOFF

## stash 정리와 수동 계약 폐기 워크플로 (2026-12-12)

- 사용자 승인: stash의 중복·불필요 변경 삭제와 필요한 변경의 별도 커밋. 앞선 브랜치 정리의 PR 게시 범위는 유지하며 main 병합·운영 배포는 요청하지 않았다.
- 세션 시작 SHA `4b8b84aac983285da29927b893f113a6caa4641d`, 작업 트리 변경 없음. 기존 E2E PR #206과 분리하려고 최신 main `3207bd272d0ac7aa2b0b02c2cb4d38524cde3934`에서 `codex/work-stash-contract-workflow-20261212`를 만들었다.
- `7d7701d6`에 수동 GitHub Actions 입력 화면·생성/게시 검증 도구·회귀 검사·운영 안내·ADR을 커밋했다. 사용법은 [롤링 배포 안내](deploy/k3s/rolling-deployments.md#github-입력-화면에서-생성), 설계는 [ADR-0052](docs/ADR/0052_검토한_계약_폐기_전환/adr.md)를 따른다. 기존 CLI 생성기와 보호 규칙은 바꾸지 않는다.
- stash 5개를 모두 정리했다. 기존 #203·#205에 반영된 관리자 설정/생성기와 #204에 반영된 소셜 인증 복귀, gradlew.bat 줄바꿈, 오래된 Claude 개인 권한 설정은 삭제했다. 미반영 원본 `292ec7e6`은 `archive/20261212/stash-contract-workflow` 로컬 태그로 보존하고, 필요한 파일 5개가 위 커밋과 같은 blob인지 확인한 뒤 마지막 stash를 삭제했다.
- 검증: `PYTHONPATH=/tmp/hg-pythondeps ./deploy/k3s/scripts/validate.sh` 통과. manifest 49개, Python 146건 중 144건 통과·소켓 제한 2건 skip, MySQL 자격증명 회전·Secret 허용 키 검사를 포함한다. 수동 워크플로 회귀 18건은 전체 146건에 포함되며 Git 임시 원격 경합·입력·산출물 변조·CLI를 검증했다. 같은 코드·의존성·환경이면 결과를 재사용한다.
- 실제 수동 워크플로 실행은 아직 하지 않았다. main에 워크플로 병합과 `CONTRACT_RETIREMENT_PUSH_TOKEN` Secret 등록 후 실행한다. 이번 작업은 Secret 생성·운영 설정 변경·main 병합을 포함하지 않는다.
- 다음 행동: 이 작업 브랜치의 draft PR CI를 확인하고 리뷰한다. 기존 [PR #206](https://github.com/ljkhyeong/happyGallery/pull/206)은 별도 draft이며 CI `48933091644`의 검사 15개가 통과했다. 이전 브랜치 정리 판단·복구 태그는 #206의 검토 문서에 있다.
- 별도 운영 후속: 실제 휴대폰 QR 스캔·네이티브 인증 앱 전환 확인은 남아 있다. 구현·기존 검증은 #203을 따른다.
