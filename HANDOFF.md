# HANDOFF

## Production 검증 취소와 GitOps 게시 보호 (2026-12-12)

- 사용자 승인 범위는 최신 main 검증 우선 실행·GitOps 게시 보호의 구현·검증·커밋과 main 대상 PR 게시다. main 병합·운영 배포는 포함하지 않는다.
- 원격 기준은 main `3207bd272d0ac7aa2b0b02c2cb4d38524cde3934`다. 원본 저장소의 계약 폐기 수동 워크플로 등 미커밋 변경은 보존했다. 별도 작업 폴더 `/tmp/hg-ci-cancel-20261212`, 브랜치 `codex/work-production-validation-latest-20261212`에서 작업한다. 원격 기준 트리를 로컬 Git 객체로 구성한 시작 SHA는 `608fa4bc1d5f54c3e1d0199a71ec042f1fe26495`다.
- 취소는 호출부 `validate` 잡에만 적용하고 공용 CI의 실행 그룹을 run ID로 분리했다. 이미지 게시와 GitOps 승격은 각각 별도 그룹에서 진행 중 작업을 보호한다. 오래된 소스는 게시 전·승격 대기 후·push 직전에 확인해 정상 생략하며 조회·인증·push 오류는 실패로 유지한다. 운영 동작과 결과 판독은 [CI/CD 안내](deploy/k3s/cicd.md#검증-취소와-게시-순서)를 따른다.
- 검증: `PYTHONPATH=/tmp/hg-pythondeps bash deploy/k3s/scripts/validate.sh` 통과. Python 134건 중 132건 통과·Unix socket 제한 2건 skip, `/tmp/hg-ci-cancel-validate.log`. 신규 게시·경합·CLI 회귀를 포함한 GitOps 검사 12건 중 11건 통과·socket 1건 skip. `PYTHONPATH=/tmp/hg-pythondeps python3 -m unittest discover -s tools/tests` 19건 통과. 같은 코드·설정·환경이면 결과를 재사용한다. actionlint는 로컬 설치가 없어 PR CI에서 확인한다.
- 다음 행동: 종료 검사 후 PR을 게시하고 해당 PR의 CI와 actionlint를 확인한다. 실제 GitHub에서 연속 main 실행이 검증만 취소하는 동작은 main 반영 후 확인해야 한다. 이번 작업에서 진행 중 Argo CD 동기화를 취소하거나 운영 상태를 변경하지 않는다.
