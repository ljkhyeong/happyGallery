# HANDOFF

## CI 캐시와 병렬 실행 개선 (2026-12-10)

- 사용자 승인 범위는 Docker 캐시 → 배포 구성 검사 분리 → 운영 이미지 준비 병렬화의 구현·검증·커밋과, 추가 요청한 작업 브랜치 푸시·main 대상 PR 게시다. 병합·운영 반영은 요청하지 않았다.
- 작업 폴더 `/tmp/hg-ci-parallel-20261210`, 브랜치 `codex/work-ci-parallel-20261210`, 시작 SHA `df9ca0adf0bf0cc6e3c4039bd8abc60055cc2530`(Worker 활성화가 반영된 main). 원본 작업 트리의 기존 미커밋 변경은 보존했다.
- app/frontend는 공통 Bake 정의와 구성요소별 GitHub Actions 캐시를 사용한다. 기본 이미지 조회·OS 패치 단계 재실행·JAR 읽기·취약점 검사는 유지한다. 배포 구성 검사는 독립 잡으로 실행하며 CI Gate에 포함했다. 운영 이미지는 테스트와 병렬로 빌드·검사하고, 전체 CI 성공 후 같은 실행의 이미지 archive를 재빌드 없이 게시한다. 원문은 `deploy/k3s/cicd.md`를 따른다.
- 검증 통과: `PYTHONPATH=/tmp/hg-pyyaml python3 -m unittest discover -s tools/tests` 16건(`/tmp/hg-ci-tools-tests.log`), `PYTHONPATH=/tmp/hg-pyyaml bash deploy/k3s/scripts/validate.sh` 89건 중 환경 제한 2건 생략·실패 0(`/tmp/hg-ci-deploy-validate.log`). 이후 sample rate 기본값 수정은 해당 prepare 출력 검사·ShellCheck로 재검증했다. 관련 입력이 같으면 결과를 재사용한다.
- workflow 4개 actionlint·변경 Shell의 ShellCheck·실제 Buildx Bake 설정 파싱 통과. ci/candidate/production 태그·CPU·출처·OS 갱신 설정, 잘못된 출처·SHA·운영 설정·누락 JAR 거절 7건, Sentry sample rate의 빈 값 기본값과 명시 0 보존을 확인했다. 종료 검사 명령은 `PYTHONPATH=/tmp/hg-pyyaml python3 tools/agent_feedback.py final df9ca0adf0bf0cc6e3c4039bd8abc60055cc2530`(`/tmp/hg-ci-final.log`)다.
- 남은 확인: 로컬 Docker socket 권한 제한으로 실제 이미지 빌드·실행·save/load·GitHub 캐시 적중은 미확인이다. Docker 사용 가능한 환경 또는 요청 후 게시한 PR CI에서 확인한다. 실제 단축 시간은 새 Production 실행에서 측정하며 현재 개선 수치를 단정하지 않는다.
- 다음 경로: `.github/actions/build-images/action.yml`, `.github/workflows/ci.yml`, `production.yml`, `deploy/k3s/images/docker-bake.hcl`, `scripts/ci-images.sh`, `tools/tests/test_ci_gate.py`.
