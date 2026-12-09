# Renovate 업데이트 운영

호스팅형 Mend Renovate GitHub App을 사용한다. PR 생성은 Renovate로 통합하고 Dependency Review·Dependabot alerts·npm audit·Trivy 검사는 유지한다. 저장소에 설정을 추가하는 것만으로 앱이 설치되지는 않는다.

## 연결 순서

1. 이 브랜치의 CI를 통과한 뒤 main에 반영한다. GitHub 저장소의 Dependency graph와 Dependabot alerts를 켠다.
2. [Renovate GitHub App](https://github.com/apps/renovate)을 설치하고 `happyGallery` 저장소만 선택한다. 별도의 자체 호스팅용 토큰은 만들지 않는다. 앱의 권한 요청을 확인한다.
3. Dependency Dashboard에서 설정과 Gradle·npm·Docker·Kubernetes·Actions·Python 의존성 추출을 확인한다. 호스팅 앱은 무료로 사용할 수 있다. [공식 안내](https://docs.renovatebot.com/getting-started/installing-onboarding/)
4. GitHub main 브랜치 보호/ruleset에 PR과 `CI Gate`를 필수로 지정한다. 관리자·봇 우회는 허용하지 않는다. `Dependency Update Policy`는 CI Gate에 포함돼 있다. 이 보호 설정을 확인하기 전에는 자동병합을 운영하지 않는다. 자동병합은 앱이 CI 완료를 확인한 뒤 수행하며 플랫폼 자동병합 큐는 사용하지 않는다.
5. Renovate PR 생성이 확인되면 GitHub Settings → Code security의 **Dependabot security updates**를 끈다. **Dependabot alerts는 켜 둔다.** 기존 `dependabot.yml` 삭제는 정기 버전 PR만 중지한다. 기존 Dependabot PR은 중복 여부를 확인해 정리한다.
6. 첫 보안 PR에서 Dependency Update Policy·전체 CI 성공, 봇 병합, Production과 Argo CD의 실제 동기화 결과를 확인한다. 자동병합 중지 시 `.github/renovate.json`의 모든 `automerge: true`를 false로 바꾼다.

## 자동병합 조건

아래 조건을 **모두** 만족해야 한다.

- Renovate가 받은 취약점 정보에 HIGH 또는 CRITICAL 심각도가 있고 수정 버전을 확인했다.
- Gradle/npm의 정식 버전이며 현재 버전이 1.0 이상이다. 같은 major.minor의 patch 증가만 허용한다.
- 공식 `renovate[bot]`이 같은 저장소에서 만든 보안 PR이고, 버전·잠금 파일 외 실행 코드 변경이 없다.
- 변경 범위 검사·의존성 검사·백엔드·프론트·브라우저 smoke·컨테이너 보안 검사 등 CI Gate가 통과했다.

보안 PR은 일반 업데이트의 월요일 일정·7일 대기를 적용하지 않는다. 심각도 누락, LOW/MODERATE, minor/major, 0.x, 간접 의존성 구조 변경, 설치 스크립트 변경, BOM 등으로 인해 허용 경로 밖 파일을 바꾸는 업데이트는 검토 후 수동 병합한다. 보안 PR의 변경 범위 검사가 막으면 허용 범위를 억지로 넓히지 말고 별도 일반 PR로 수정·검증한다. Renovate의 취약점 정보가 모든 Trivy 결과를 포함하지는 않는다. 일일 npm/이미지 스캔 실패는 별도 확인한다.

## 관리 범위

| 대상 | 자동화 범위 | 병합·적용 |
| --- | --- | --- |
| Spring Boot·Security·JDBC·Gradle 의존성, npm | 버전 갱신·지원되는 보안 수정 PR | 위 조건의 보안 patch만 자동병합 |
| Gradle Wrapper·GitHub Actions·Python 도구 | 버전·SHA 갱신 PR | 수동 검토 |
| Dockerfile의 JDK·Node·OS 기반 이미지 | 다단계 이미지 태그·digest PR | 수동 검토 후 기존 이미지 빌드·스캔·배포 |
| 저장소의 DB·모니터링·Kubernetes 이미지 | manifest 태그·digest PR | 수동 검토, DB 업그레이드·백업 확인 |
| 실행 중인 k3s·Ingress·호스트 커널·SSH·OS 패키지 | 현재 저장소에 설치 버전 선언이 없어 Renovate가 직접 갱신하지 않음 | OS 보안 업데이트·노드 점검과 재부팅은 별도 운영 |
| DB 내부 pgvector 확장 | JDBC/컨테이너 버전 갱신과 별개 | 확장 호환성·SQL upgrade 절차 별도 검토 |

보안 스캔이 직접 수정 PR을 만들던 중복 workflow는 제거했다. `security_update.py`는 Trivy 보고서의 지원되는 동일 계열 Java 수정 버전을 **읽기 전용으로 제안**하는 수동 보조 도구다. 자동 배포·파일 변경을 하지 않는다.

## 검증

`python3 -m unittest discover -s deploy/k3s/scripts/python_tests`, `bash deploy/k3s/scripts/validate.sh`, `actionlint`로 저장소 변경을 확인한다. Renovate 설정은 공식 `renovate-config-validator --strict .github/renovate.json`으로 검증한다. 앱 설치·브랜치 보호·첫 PR 자동병합과 실제 운영 배포는 GitHub·운영 서버에서 별도로 확인한다.
