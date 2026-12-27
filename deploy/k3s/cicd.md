# GitHub Actions CI와 Argo CD 배포

`main` → 호환성 검사 → CI와 운영 이미지 준비 병렬 실행 → 전체 검사 통과 → GHCR 게시 → `gitops-production` 브랜치 갱신 → Argo CD 동기화 순서다. GitHub Actions는 검증한 이미지와 희망 상태를 게시한다. 실제 배포 결과는 Argo CD의 `Synced`·`Healthy`와 마지막 `PostSync` 성공으로 확인한다.

| 단계 | 담당과 통과 조건 |
| --- | --- |
| 소스 호환성 | PR 대상 또는 마지막 GitOps 승격 소스와 API·migration·설정 비교 |
| CI | 기존 백엔드·웹 계약·프런트·브라우저 smoke·운영 구성 검사 |
| 이미지 | 동일 실행에서 만든 이미지를 취약점 검사 후 재빌드 없이 GHCR에 게시 |
| GitOps 승격 | 최신 main만 app/frontend digest·manifest·훅을 같은 commit으로 `gitops-production`에 게시 |
| PreSync | 실제 운영 manifest 기준 호환성, 단계별 DB 전환의 Flyway 이력·데이터·실행 버전, [DB·계약 전환 시 신규 백업](r2-backups.md#db-변경과-시점-복구), 그 외 조건부 30분 이내 백업 재사용과 R2 검증, 이미지 출처·digest, 정적 파일 보존, 배치 일시정지 |
| Sync | Argo CD가 공통 리소스 → app → 활성 Worker → frontend 순서로 적용하고 health 확인 |
| PostSync | 실제 이미지·구 Pod 종료·온라인 백업 표식·인증서·공개 경로 확인, current 기록과 배치 재개 |
| SyncFail | 진행 중 release와 혼합 상태의 배치 일시정지 표식을 보존 |

배포 manifest·CSP·운영 스크립트 검사는 `Deployment Configuration` 잡에서 독립 실행한다. 프런트 빌드와 분리하지만 CI Gate의 필수 검사로 유지한다. 백엔드 JAR와 프런트 검사가 끝나면 `Container Security`가 이미지 빌드와 보안 검사를 시작하며, 백엔드 통합 테스트·브라우저 smoke 완료를 기다리지 않는다.

공통 액션은 [shared-workflows](https://github.com/ljkhyeong/shared-workflows)의 커밋 SHA로 고정한다. Bake 빌드와 적재, 이미지별 Trivy 검사, GHCR 게시를 각각 호출한다. 프로필 검사, JAR 준비, 앱 권한 검사, 두 보고서 집계와 최신 소스 확인은 이 저장소에서 담당한다. 게시 전 공통 액션은 복원한 이미지의 OCI source와 revision을 호출 저장소 및 커밋과 대조한다. 공통 버전을 변경할 때는 두 로컬 액션과 production.yml의 참조를 함께 검토한다.

CI 이미지 빌드는 `.github/actions/build-images`와 `deploy/k3s/images/docker-bake.hcl`을 사용한다. app/frontend별 `type=gha` 캐시에 중간 계층까지 보관하고, 기본 이미지를 매번 조회한다. 두 이미지 모두 파일 복사와 의존성 설치를 마친 뒤 마지막 `os-updates` 단계에서 `apk upgrade`를 캐시 없이 실행한다. 이후에 복사·설치 단계를 추가하면 이전 OS 계층이 캐시에서 복원될 수 있으므로 실행 사용자와 진입점만 설정한다. 프런트 `npm ci`는 release SHA 주입 전에 실행해 잠금 파일이 같으면 재사용한다. 캐시가 없으면 전체 빌드하고, 캐시 저장 실패는 빌드·보안 검사를 생략하지 않는다. 로컬 빌드는 기존 `ci-images.sh build <프로필>` 진입점에서 같은 Bake 정의를 사용한다.

운영 설정(`CD_ENABLED=true`)이면 보안 검사를 통과한 두 이미지를 `verified-production-images` artifact에 1일 보관한다. 전체 CI가 성공한 뒤 게시 잡이 같은 실행의 archive를 불러와 재빌드 없이 GHCR에 게시한다. 테스트·배포 구성·이미지 검사 중 하나라도 실패하면 게시와 GitOps 승격을 실행하지 않는다. PR·정기 보안 검사·배포 비활성 실행은 운영 게시용 archive를 만들지 않는다. 잡 간 이미지 전달 시간과 캐시 적중에 따른 실제 단축 시간은 GitHub Actions에서 확인한다.

### 검사 범위와 캐시

[변경 범위 검사](scripts/ci_compatibility.py)는 PR에서는 대상 브랜치와 병합 후보를, `main` 푸시에서는 마지막 GitOps 게시 소스와 현재 커밋을 비교한다. 파일 이름이 바뀌면 이전 경로와 새 경로를 모두 검사한다. 직전 검증이 취소돼 게시하지 못한 코드가 남아 있으면 후속 문서 커밋도 배포 대상이 된다.

변경 파일이 모두 아래에 해당하면 호환성·개발 도구·의존성 정책·PR Dependency Review·CI Gate 검사는 유지하고 앱 빌드·E2E·이미지 검사·앱 배포를 생략한다. 예약 변경은 별도로 검증하고 게시한다.

- 저장소 루트의 `README.md`, `HANDOFF.md`, `AGENTS.md`, `CLAUDE.md`, `plan.md`, `simple-idea.md`
- `docs/`, `deploy/`, `.agents/skills/` 아래의 Markdown 파일(`.md`)
- [백업 예약 설정](host-settings.yml). [예약 전용 Argo CD 앱 등록](../ansible/README.md#백업-예약-변경) 후 main 병합 → CI 성공 → `gitops-production` 게시 순으로 자동 반영된다.
- 스킬별 메타데이터 `.agents/skills/<스킬명>/agents/openai.yaml`

배포 설정, 실행 스크립트, OpenAPI JSON 등 목록 밖의 파일이 하나라도 있으면 전체 검사를 실행한다. 수동 실행·정기 회귀 검사·최초 게시에는 전체 검사를 실행한다. 앱 기준 차이가 없어도 실제 게시된 예약이 다르면 예약만 게시한다.

- Gradle 빌드 파일·속성·잠금 파일 또는 `gradle/` 변경 시 application 전체와 웹 검사를 한 실행기에서 수행한다(최대 45분). 그 외에는 application 두 그룹과 웹 검사를 분리한다(각 20분). 패키징은 별도로 실행한다.
- 백엔드 병렬 작업 전에 `resolveCiDependencies`로 컴파일·테스트·실행 의존성을 받는다. 같은 실행의 `gradle-modules` 아티팩트(7일 보관)를 패키징과 테스트에서 복원해 Gradle을 `--offline`으로 실행한다. 아티팩트가 만료되면 준비 작업부터 다시 실행한다. 의존성 준비 중 Maven Central이 HTTP 429를 반환하면 60~75초 후 한 번만 재시도한다. 테스트 실패는 재시도하지 않는다.
- JDK 25와 Node.js 22는 [공통 빌드 환경 액션](https://github.com/ljkhyeong/shared-workflows)으로 준비한다. Gradle은 의존성 준비와 정기 이미지 검사에서 기본 캐시를 사용한다. 패키징·테스트와 계약 폐기 검증에서는 캐시를 끄고 Wrapper 검증은 유지한다. 브라우저 검사와 의존성 제출에서는 JDK만 준비한다. npm 캐시는 frontend/package-lock.json을 명시한 작업만 사용한다.
- Gradle, npm, pip와 BuildKit 캐시는 기존 방식으로 유지한다. Chromium은 Ubuntu 24.04·CPU 아키텍처·npm lockfile 해시로 Actions Cache를 분리한다. 캐시가 있어도 Playwright 설치 명령으로 필요한 브라우저와 OS 의존성을 확인한다. JAR·운영 이미지는 해당 실행의 artifact로 전달한다.
- Deployment Configuration은 렌더링된 GitOps manifest와 배포 훅·DDNS의 Trivy 설정 검사 결과를 `k8s-trivy`로 7일 보관한다. HIGH·CRITICAL 발견은 초기 보고 대상이다. 도구 자체의 실행 오류는 CI를 차단한다. 예외 검토 후 차단할 때는 config 검사 exit-code를 1로 변경한다. 실패 시에도 생성된 보고서를 업로드한다.
- 운영 빌드에서는 검사한 두 이미지의 CycloneDX 목록을 `sbom-<소스 SHA>`로 최대 90일 보관한다. GHCR digest는 동일 실행의 게시 요약에서 확인한다.
- 매일 03:30 KST [보안 검사](dependency-updates.md)를 실행한다. 매주 일요일 02:10 KST `Weekly Regression`은 전체 CI와 Playwright 전체 시나리오를 실행한다. SEO는 production SSR에서 한 번만 실행한다. E2E 성공 후 테스트 DB 덤프를 네트워크가 없는 별도 MySQL의 임시 파일시스템에 복원해 테이블과 Flyway 이력을 검사한다. 이 검사는 실제 R2 백업·복호화 키·미디어 복구를 검증하지 않는다.
- 실제 백업은 [R2 다운로드](r2-backups.md)로 무결성을 확인하고 신뢰할 수 있는 별도 복구 장비에서 `age -d -i "$IDENTITY" "$DB_BACKUP" | bash deploy/k3s/scripts/rehearse-mysql.sh`로 DB를 점검할 수 있다. Bash의 `set -o pipefail`을 사용한다. 임시 DB는 2GiB 이내의 happygallery 덤프용이다. 키와 덤프를 Actions에 올리지 않는다. 전체 복원 훈련은 [기존 절차](README.md#8-복원-훈련)를 따른다.

### 검증 취소와 게시 순서

Production 전체를 한 concurrency 그룹으로 묶지 않는다. 새 main 실행은 이전 `validate` 잡만 취소하고 최신 소스를 검증한다. 호출부가 취소를 관리할 때 공용 CI는 `github.run_id`별 그룹을 사용해 게시 단계까지 남은 이전 실행의 잠금과 충돌하지 않는다. PR은 기존 PR별 취소 정책을 유지하고 정기 Security Scan은 이 옵션을 사용하지 않는다.

| 단계 | 새 main 실행의 처리 |
| --- | --- |
| `validate` | `production-validate-main`에서 이전 검증을 취소하고 최신 검증 시작 |
| `publish` | `production-images-main`에서 실행 중 이미지 게시를 완료. 대기 뒤 최신 main을 확인하고 같은 실행의 검사 이미지 게시 |
| `promote` | `production-gitops-main`에서 실행 중 GitOps 게시를 완료. 대기 뒤와 push 직전에 최신 main 재확인 |
| Argo CD | Actions 취소와 별개로 기존 진행 중 release 보호·PreSync·PostSync 절차 유지 |

이미지 게시와 GitOps 게시의 대기 실행은 더 최신 대기로 대체될 수 있다. 모든 중간 커밋의 순차 배포를 보장하지 않는다. 검증이 취소·실패하면 게시 잡도 실행하지 않는다. 검증이 끝난 이전 실행이 이미 게시 중이면 새 검증 때문에 중단하지 않는다.

`publish_gitops.py --check-source`의 `current=false` 또는 게시 명령의 `promoted=false`는 소스가 최신 main으로 대체돼 정상 생략됐다는 뜻이다. 원격 SHA 조회 실패·인증 실패·push 오류는 계속 실패로 처리한다. Actions 실행이 성공해도 게시를 생략했을 수 있으므로 Step Summary의 `GitOps 게시 완료`와 `promoted=true`를 확인한다.

push 직전 확인을 통과한 뒤 새 main이 도착하면 다음 검증·게시에서 최신 revision으로 수렴한다. 이미 게시된 GitOps commit이나 진행 중 Argo CD 동기화는 Actions 취소로 되돌리지 않는다.

## 1. 운영 전환 준비

현재 온라인 백업과 수동 배포가 정상인 기존 단일 노드 k3s에 전환한다. `rolling-deployments.md`의 스키마 초기화 등 미완료 전환이 있으면 먼저 해당 절차를 마친다. Argo CD의 PreSync에도 기존 호환성 검사가 적용된다.

1. GitHub 저장소 변수 `CD_ENABLED=false`로 새 이미지 게시·승격을 잠시 멈춘다. 이미 실행 중인 Production과 기존 SSH 배포가 끝났는지 확인한다.
2. 이 변경을 반영한 서버 checkout과 호스트 실행기를 설치한다. 원격 반영은 저장소의 푸시·병합 절차를 따른다.
3. 기존 `/etc/happygallery/release.env`의 `ACME_EMAIL`을 GitHub `production` environment 변수 `PRODUCTION_ACME_EMAIL`에 등록한다. 값이 다르면 manifest 비교에서 적용 전에 중단한다.
4. 아래 Argo CD 설치와 실행기 설치를 마친다. 기존 app/frontend와 runtime Secret·PVC·TLS는 준비돼 있어야 한다.
5. 최초 배포 브랜치가 없는 경우 아래 5절의 `INITIAL_RELEASE_SHA`를 준비한다. main 반영 후 `CD_ENABLED=true`로 설정하고 Production을 실행해 첫 배포 브랜치를 만든다. Application을 등록해 자동 동기화를 시작한다.
6. Actions의 `promoted=true`와 Step Summary의 `GitOps 게시 완료`, Argo CD의 PreSync·Sync·PostSync 성공과 `Synced`·`Healthy`, 실제 HTTPS 경로를 확인한다. 최신 소스로 대체돼 생략된 Actions 성공을 게시 완료로 간주하지 않는다.
7. 전환 성공 후 GitHub의 `CD_SSH_PRIVATE_KEY`·`CD_SSH_KNOWN_HOSTS`·`CD_HOST`·`CD_PORT`·`CD_USER`와 서버의 기존 배포 전용 authorized_keys 행을 정리한다.

운영 Secret 원문은 Git에 넣지 않는다. `production` environment는 main만 허용한다. Actions 기본 권한은 읽기이며 GitOps 승격 job에만 `contents:write`, 이미지 게시 job에만 `packages:write`를 부여한다. 브랜치 보호로 main의 PR·CI Gate를 요구하고 `gitops-production`은 배포 실행 권한이 있는 운영자와 게시 workflow만 변경한다.

## 2. Argo CD 설치

공식 non-HA 설치 manifest의 확인한 release를 사용한다. 아래는 전환 작성 시 확인한 `v3.6.1`이다. 노트북 자원 여유와 k3s 버전의 지원 범위를 확인하고 설치한다. 관리 UI는 ClusterIP와 port-forward로 접근한다.

```bash
kubectl create namespace argocd --dry-run=client -o yaml | kubectl apply -f -
kubectl apply --server-side -n argocd -f https://raw.githubusercontent.com/argoproj/argo-cd/v3.6.1/manifests/install.yaml
kubectl -n argocd rollout status deployment/argocd-repo-server --timeout=5m
kubectl -n argocd rollout status deployment/argocd-server --timeout=5m
kubectl -n argocd rollout status statefulset/argocd-application-controller --timeout=5m
kubectl -n argocd port-forward service/argocd-server 8443:443
```

첫 배포 브랜치가 만들어진 뒤 Application과 전용 AppProject를 등록한다.

```bash
kubectl apply -f deploy/k3s/argocd/application.yaml
kubectl -n argocd get application happygallery
kubectl -n happygallery get jobs,pods
```

앱용 `happygallery` Application은 `gitops-production`의 `production/*.yaml`만 읽는다. 이미지·소스 정보인 `release.json`은 Kubernetes 리소스로 읽지 않는다. `prune=false`·`allowEmpty=false`로 시작하고 `selfHeal=true`로 Git과의 차이를 복구한다. Namespace·StorageClass·PVC·MySQL StatefulSet·ClusterIssuer는 삭제 방지 annotation도 갖는다. 리소스 제거가 필요하면 Git diff와 영속 데이터 영향을 확인해 별도 운영 작업으로 처리한다.

## 3. 호스트 실행기 설치

백업·이미지 반입·정적 파일 보존·배치 잠금은 기존 호스트 스크립트를 재사용한다. 훅 Job은 검증된 frontend 이미지의 Node로 `/run/happygallery-gitops/control.sock`에 제한된 JSON 요청을 보낸다. socket은 로컬 파일시스템으로만 접근한다.

아래 예시는 기존 운영 계정 `ronaldo`와 `/home/ronaldo`를 따른다. 다른 계정이면 service의 User·HOME과 기존 sudoers·백업의 release 상태 경로를 같은 계정으로 맞춘다. `cd-kubectl.sh`와 `examples/cd-sudoers.example`의 k3s·백업 실행 권한을 사용한다.

```bash
sudo install -d -m 755 /usr/local/lib/happygallery
sudo apt-get install python3 python3-yaml
python3 -c 'import yaml; import sys; assert sys.version_info >= (3, 10)'
sudo install -o root -g root -m 644 \
  deploy/k3s/scripts/gitops_control.py deploy/k3s/scripts/gitops_release.py \
  deploy/k3s/scripts/ops_common.py deploy/k3s/scripts/gitops_hook.js \
  deploy/k3s/scripts/schema_guard.py \
  /usr/local/lib/happygallery/
sudo install -o root -g root -m 755 deploy/k3s/scripts/cd-kubectl.sh /usr/local/libexec/happygallery-kubectl
sudo install -o root -g root -m 644 deploy/k3s/systemd/happygallery-gitops.socket.example /etc/systemd/system/happygallery-gitops.socket
sudo install -o root -g root -m 644 deploy/k3s/systemd/happygallery-gitops@.service.example /etc/systemd/system/happygallery-gitops@.service
sudo systemctl daemon-reload
sudo systemctl enable --now happygallery-gitops.socket
sudo systemctl status happygallery-gitops.socket
```

호스트에는 기존 Docker·k3s·Git·Python 3.10 이상·PyYAML·flock·백업 도구가 필요하다. 운영 계정은 HTTPS origin에서 소스를 받을 수 있어야 한다. 실행기는 main에 포함된 소스와 현재 GitOps 브랜치의 release가 일치할 때만 준비한다. 요청은 단계·소스 SHA·두 digest·ACME 이메일·manifest 해시로 제한하고 임의 명령은 받지 않는다.

단계별 DB 전환을 처음 배포하기 전에 위 설치 목록의 `gitops_control.py`와 `schema_guard.py`도 갱신한다. 호스트가 구버전 후보의 스크립트를 실행하기 전에 보존된 DB 전환 롤백 하한을 검사한다. 전환 JSON과 데이터 검증·재시도·복구 절차는 [롤링 배포 문서](rolling-deployments.md#flyway-이력을-이용한-확장축소)를 따른다.

socket mode는 UID 101인 훅 Job이 접속하도록 `0666`, 부모 디렉터리는 `0755`다. 훅은 해당 디렉터리만 read-only hostPath로 마운트하고 API token·Secret·호스트 root 권한을 받지 않는다. 이 socket에 접근할 수 있는 호스트 사용자와 Pod는 게시된 release의 배포를 요청할 수 있으므로, 이 hostPath 사용 권한은 배포 운영 권한으로 관리한다. 노드 공용 `/run`이나 container runtime socket을 마운트하지 않는다.

GitOps manifest와 release 메타데이터는 `ghcr.io/ljkhyeong/happygallery-<구성요소>:<소스 SHA>@<digest>`를 사용한다. app·frontend·정적 파일·미디어 helper는 `IfNotPresent`로 kubelet이 registry 이미지와 CRI 캐시를 처리하게 한다. Docker의 image label·OS·CPU·원격 digest·JAR 검사와 containerd 사전 반입·복구 archive 보존은 함께 수행한다. localhost 별칭이 containerd에 있어도 OCI index의 CRI 조회에서 누락될 수 있어 GitOps workload는 GHCR 주소를 직접 참조한다.

[운영 도구 자동 갱신](host-tools.md)을 활성화하면 PostSync 검증 후 systemd용 파일이 변경된 경우에만 운영 도구를 전환한다.

### 백업 예약 동기화

두 Application은 `gitops-production`만 감시한다. 앱은 `production/`, 백업 예약은 `schedule/`을 사용한다. main 병합 후 Production의 validate가 [예약값](host-settings.yml)과 [Kustomize](kustomization.yaml) 렌더링을 포함한 해당 CI 검사를 통과해야 한다. CD가 비활성화되어 있거나 CI가 실패·취소되면 게시하지 않는다.

| 변경 | 게시 방식 |
|---|---|
| 문서만 | 게시할 변경이 없으면 생략 |
| 예약값만 | 이미지 작업을 건너뛰고 `schedule/`만 갱신 |
| 앱만 | 검증된 이미지로 `production/`만 갱신 |
| 앱과 예약 | 이미지 게시 성공 후 두 경로를 한 커밋에 반영 |

앱 변경은 마지막 앱 소스 SHA, 예약 변경은 실제 게시한 예약 파일 네 개와 비교한다. 이전 실행이 취소돼 남은 변경도 포함한다. 예약 Job·실행 코드 변경은 전체 CI 대상이다. GitOps 게시 대기열은 하나이며 push 직전 최신 main을 재확인한다. 충돌 시 강제로 덮어쓰지 않는다.

`happygallery-schedule`은 예약 ConfigMap과 PostSync Job만 생성한다. Job은 API 토큰 없이 기존 Unix 소켓에 `{"phase":"schedule"}`만 전달한다. 실행기는 `gitops-production:schedule/host-settings.yml`과 실제 ConfigMap이 일치할 때만 변경 로그 간격과 전체 백업 시각을 적용한다. 소켓을 마운트하는 Job과 Kustomize 설정도 운영 권한이 있는 코드로 검토한다.

한 커밋으로 게시해도 두 Application은 독립적으로 동기화한다. 적용 순서가 중요하면 PR을 나눈다. 앱 자동 롤백은 최신 예약을 유지한다. [설치·결과 확인·실패 대응](../ansible/README.md#백업-예약-변경)을 참고한다.

## 4. 배포 상태와 재시도

- Actions의 `promoted=true`와 `GitOps 게시 완료` 확인 뒤 실제 배포는 Argo CD에서 추적한다. 최신 소스에 의한 게시 생략은 실패나 배포 완료가 아니다. 훅 실패는 Job 로그와 서버의 `~/.local/state/happygallery/cd/gitops.log`를 확인한다.
- 호스트의 `releases/gitops-active`와 `cd/gitops-request.json`은 준비 중인 release를 기록한다. 같은 요청의 재시도는 준비 상태를 이어받는다. 이미 적용된 Pod를 수동으로 이전 이미지로 바꾸지 않는다.
- 공개 경로 검사 실패 뒤에는 실행 이미지에 맞게 current가 갱신되며 완료 재시도로 검사를 다시 수행한다. 구 Pod가 남은 혼합 상태에서는 배치 일시정지를 유지한다.
- 새 revision이 이전 동기화 도중 도착하면 먼저 진행 중 release를 완료한다. 이전 요청의 PostSync가 끝나기 전에 다른 release가 그 상태를 덮지 못하게 한다.
- 훅은 전체 sync에서 실행한다. 운영 Application은 리소스를 선택한 selective sync로 배포하지 않는다. Argo CD 공식 동작상 selective sync에서는 훅이 실행되지 않는다.
- GitOps 도입 후 수동 배포·복원·이미지 롤백·Secret 회전은 먼저 Application 자동 동기화를 중지하고 진행한다. 재개 전 Git의 희망 상태를 실제 복구 상태와 일치시킨다. DB 복구는 기존 별도 절차를 따른다.

진행 중 요청을 완료해야 할 때는 먼저 Argo CD의 현재 작업을 종료하고 자동 동기화를 끈다. 준비한 이미지가 아직 적용되지 않았거나 혼합 상태라면 Application의 targetRevision을 해당 요청이 담긴 이전 GitOps commit으로 고정하고 전체 Sync를 실행한다. 같은 요청의 PreSync가 준비 상태를 이어받아 적용·완료한다. 성공 후 targetRevision을 `gitops-production`으로 복구해 다음 release를 동기화한다.

준비한 app/frontend 이미지가 이미 실행 중이면 구 Pod 종료 상태를 확인한 뒤 아래와 같이 저장된 요청의 complete 단계만 다시 실행할 수도 있다. 수동으로 진행 표식이나 배치 잠금 파일을 삭제하지 않는다.

```bash
sudo -u ronaldo python3 -c 'import json; request = json.load(open("/home/ronaldo/.local/state/happygallery/cd/gitops-request.json")); print(json.dumps(dict(request, phase="complete")))' |
  sudo -u ronaldo env HOME=/home/ronaldo python3 /usr/local/lib/happygallery/gitops_control.py
```

응답 `ok=true`와 실제 검증 성공을 확인하고 Application의 자동 동기화를 재개한다. 48시간이 지난 준비 상태나 적용되지 않은 서로 다른 이미지가 섞인 실패는 상태를 진단한 뒤 기존 복구 절차로 처리한다.

### 실패한 이미지 배포 자동 복구

PR과 main 검사는 MySQL·Redis·Prometheus·Alertmanager·Grafana의 기본 YAML에서 운영 검사와 동일한 보호 필드를 비교한다. 저장소·메이저·마이너·배포판이 같으면 SHA-256 digest 최초 고정과 갱신, digest를 지정한 패치 상승을 허용한다. 태그만 바꾸거나 digest를 제거하는 변경, 다운그레이드, 다른 보호 필드 변경은 별도 전환이 필요하다.

운영 이미지 교체는 단일 인스턴스가 재시작되는 점검 배포다. 앱의 롤링 배포 중에도 DB 연결이 끊기거나 Redis 세션과 제한 상태가 초기화될 수 있다. 이미지 교체 사전 검사는 시간대와 관계없이 실행한다. 일반 인프라 PR의 Renovate 자동 병합은 한국 시간 00~04시로 유지하며, [CRITICAL 보안 패치 예외](dependency-updates.md)를 적용한다. 수동 병합이나 긴급 배포 전에는 서비스 중단 영향을 확인한다.

기존 백업·복구본 검사와 다섯 워크로드의 rollout 상태 검사를 유지한다. 인프라가 바뀌면 아래 앱 이미지 자동 복구의 동일 manifest 조건을 만족하지 않는다. 실패 시 서비스와 PVC 상태를 확인하고 MySQL 데이터 복구는 [복구 절차](r2-backups.md)를 따른다. 이전 DB 이미지를 기존 PVC에 강제로 적용하지 않는다.

리소스와 기존 probe의 값 조정은 허용한다. 렌더링 결과에 대한 서버 검사도 유지한다.

#### 설치와 활성화

1. 이 버전이 먼저 정상 배포되어야 한다. 자동 복구는 다음 배포부터 사용할 수 있다. 기존 호스트 도구 자동 갱신에는 복구 실행기나 path unit 설치가 포함되지 않는다.
2. 운영 계정 ronaldo의 읽기용 Git 접근을 유지한다. 복구 service에만 HTTPS 자격 증명 도우미를 연결하고 저장소 규칙으로 `gitops-production`의 일반 push만 허용한다. main·다른 브랜치 쓰기, 삭제, 강제 push를 허용하지 않는다. 해당 격리를 검증하기 전에는 timer를 활성화하지 않는다. 원격 URL에 토큰을 넣지 않는다.
3. `/etc/happygallery/recovery-alert.env`는 ronaldo 소유 0600으로 준비한다. SMTP는 `ALERT_PROVIDER=smtp`, `ALERT_EMAIL_TO`를 지정하고 별도 0600 `recovery-smtp.env`에 EMAIL_VERIFICATION_SMTP_HOST, EMAIL_VERIFICATION_SMTP_PORT, EMAIL_VERIFICATION_FROM, EMAIL_VERIFICATION_SMTP_USERNAME, EMAIL_VERIFICATION_SMTP_PASSWORD만 둔다. Telegram은 ALERT_PROVIDER=telegram, TELEGRAM_BOT_TOKEN, TELEGRAM_CHAT_ID만 알림 파일에 설정한다. 전체 app.env 접근 권한을 주지 않는다.
4. 배포·복구가 없는 시간에 검토한 소스 루트에서 설치한다. 기본 계정 경로를 바꿨다면 path unit의 PathExists도 맞춘다. 감시를 켜기 전에 남은 recovery-request.json이 있는지 확인한다. 요청 파일이 있으면 즉시 처리가 시작된다. 기존 호스트 실행기를 보관하고 [호스트 도구](host-tools.md)의 설치본과 차이를 먼저 확인한다.

```bash
sudo install -m 644 deploy/k3s/scripts/{gitops_control,gitops_recovery,gitops_release,ops_common,schema_guard,alert_delivery}.py /usr/local/lib/happygallery/
# 기존 실험용 timer를 사용 중이면 먼저 중지한다.
sudo systemctl disable --now happygallery-recovery.timer 2>/dev/null || true
for unit in happygallery-recovery.service happygallery-recovery.path; do
  sudo install -m 644 "deploy/k3s/systemd/$unit.example" "/etc/systemd/system/$unit"
done
sudo systemctl daemon-reload
sudo systemctl enable --now happygallery-recovery.path
systemctl status happygallery-recovery.path
journalctl -u happygallery-recovery.service -n 30
```

#### 판정과 검증

- 평상시 복구 실행기는 동작하지 않는다. SyncFail 훅이 배포 요청과 대조한 뒤 `~/.local/state/happygallery/cd/recovery-request.json`을 기록한다. systemd path unit이 이 파일을 감지하면 별도 서비스가 시작된다. 훅은 복구 종료를 기다리지 않는다.
- 요청이 있을 때만 15초 간격으로 Argo CD 상태를 확인한다. 재시도가 성공하거나 대상이 바뀌면 롤백하지 않는다. 1시간 내 결론을 내리지 못하면 지연을 알린다. 복구 중에는 PostSync 또는 SyncFail도 다시 확인을 요청한다. 훅이 아예 실행되지 못한 장애는 기존 Alertmanager 경보를 보고 수동 대응한다.
- 자동 동기화가 활성화된 gitops-production의 실패가 확정되고 진행 중인 요청이 없어야 한다. 준비 단계에서 중단되어 적용 기록이 없으면 알림만 보낸다.
- 직전 성공 이력과 PreSync 직전 서버의 매니페스트, 실패한 요청과 Git HEAD, 조상 관계와 DB 호환 하한을 검사한다. 48시간이 지난 준비 상태, DB migration·계약 폐기 기록 변경, 이미지와 Sentry 버전 이외의 매니페스트 변경은 운영자가 확인한다. DB와 미디어는 복원하지 않는다.
- 최신 GitOps 커밋에서 `production/`만 직전 성공 이력으로 교체한다. 실패 이후 `schedule/`만 바뀌었다면 해당 변경을 유지한 채 복구한다. 동시 게시 충돌은 강제로 덮어쓰지 않는다. Argo CD 전체 Sync와 기존 훅으로 복구하며 복구 중 다른 요청은 거부한다.
- PostSync에서 앱·Worker·프런트·정적 파일 서버 각각 단일 Ready Pod와 고정 이미지, 공개 HTTPS를 확인한다. 해당 배포가 만든 잠금만 해제한다. 3분 동안 결제 확정·결제 만료·환불 복구의 성공 시각이 모두 해제 이후로 갱신되는지 검사한다. 검증 후 current, release.env, 요청 기록을 정상 버전으로 맞춘다. 새 버전은 별도 수정 PR로 다시 배포한다.
- 기존 Alertmanager 장애·해소 알림은 유지한다. 복구 실행기는 별도로 복구 시작·보류·실패·지연을 알리고, 검증과 Argo CD Succeeded·Synced·Healthy가 모두 확인된 뒤 완료를 알린다. 동일한 마지막 알림은 반복하지 않는다.

#### 중단과 수동 대응

`sudo systemctl stop happygallery-recovery.path`로 신규 판단을 멈춘 뒤 실행 중인 서비스와 Argo CD 작업 종료를 확인한다. 이미 게시된 복구 커밋은 감시를 멈춰도 유지된다. `~/.local/state/happygallery/cd/recovery.json`의 failed·previous·commit, 원격 HEAD, 실제 Pod 이미지, GitOps 훅 로그를 대조한다. 게시 응답이 유실됐으면 먼저 원격 HEAD를 확인한다. 게시되지 않았고 실패한 SHA가 여전히 HEAD라면 권한 문제 해결 후 검토한 복구 커밋을 일반 push한다. 다른 SHA가 게시됐으면 자동 덮어쓰기를 중단하고 운영자가 전환 방향을 결정한다.

복구 중 검증 실패는 같은 복구 revision으로 전체 Sync를 재시도한다. resumed가 기록됐다면 잠금은 이미 해제됐으므로 Worker와 Prometheus를 확인한다. 임의로 표식을 지우거나 반복 롤백하지 않는다. 성공 기록은 cd/recovered.json에 남는다. 설치 전 격리 환경에서 신규 앱 기동 실패, Git 쓰기 거절, 배치 미실행, 알림 수신을 훈련한다.

### Argo CD 경보와 GitHub 상태 연결

운영 Prometheus는 `argocd-metrics.argocd.svc:8082`에서 happygallery의 `argocd_app_info`를 수집한다. 동기화 Failed·Error, 비정상 health 3분, 상태 수집 누락 5분, 동기화·배포 지연 20분을 Alertmanager로 전달한다. 설정과 경보가 바뀌면 Pod 템플릿 해시가 바뀐다. 단일 Prometheus가 Recreate되는 동안 일시적인 수집 공백이 있다. 배포 후 Prometheus에서 `up{job="argocd"}`와 `argocd_app_info{name="happygallery"}`를 확인한다.

아래 패치 파일은 수동 설정용이다. 정상 배포 후 배포 계정의 `~/.local/state/happygallery/cd/gitops-source`에서 배포된 SHA와 파일을 확인하고 실행한다. 기존 `/opt/happygallery` 작업 트리는 자동으로 갱신되지 않는다.

GitHub 연동은 선택 사항이다. Production 성공은 GitOps 게시 단계까지만 의미한다. 다음 설정은 `gitops-production`의 해당 커밋에 `Argo CD / production` 상태를 기록한다. GitHub Deployments 이력과 main PR 필수 검사에는 등록하지 않는다.

1. Argo CD Notifications 컨트롤러가 실행 중인지 확인한다. 이 저장소의 Commit statuses 쓰기 권한만 가진 토큰을 `argocd` 네임스페이스의 `argocd-notifications-secret`에 `happygallery-github-token` 키로 추가한다. 기존 키는 보존한다.
2. 아래 명령을 서버의 저장소 루트에서 실행한다. 다른 알림 설정을 보존하도록 merge patch를 쓴다.

```bash
sudo k3s kubectl -n argocd patch configmap argocd-notifications-cm --type merge --patch-file deploy/k3s/argocd/notifications-patch.yaml
sudo k3s kubectl -n argocd annotate application happygallery notifications.argoproj.io/subscribe.happygallery-rollout.happygallery-github="" --overwrite
```

3. 다음 Sync에서 실제 syncResult revision과 GitHub 상태 대상이 같은지 확인한다. 실행 중 pending, 실패 시 failure, 같은 revision에서 Succeeded·Synced·Healthy를 모두 만족하면 success다. revision 확인 전 실패는 Prometheus와 Argo CD 작업 기록에서 확인한다. 연결 해제는 구독 annotation을 제거하고 토큰을 폐기한다.

## 5. 호환성·검증

CI의 Rolling Compatibility는 PR 대상 또는 마지막 GitOps 승격 소스와 비교한다. 첫 전환에서 배포 브랜치가 없을 때만 저장소 변수 `INITIAL_RELEASE_SHA`에 실제 운영 중인 소스의 40자리 SHA를 지정한다. 최초 승격 직후 변수를 제거한다. 브랜치가 있는데 release 정보가 잘못되면 검사를 중단한다. CI와 별도로 PreSync가 현재 운영 manifest와 실제 실행 이미지를 대조하고 전체 누적 소스 차이를 검사한다.

```bash
LANG=ko_KR.UTF-8 bash deploy/k3s/scripts/validate.sh
actionlint
```

`validate.sh`에는 기존 백업·복구·롤링 검사와 GitOps 요청 검증·게시 이력·실패 후 재시도 검사가 포함된다. 실제 systemd socket 연결·GHCR 반입·Argo CD sync·백업·공개 HTTPS 경로는 운영 전환에서 추가 확인한다.

## 참고

- [Argo CD 자동 동기화](https://argo-cd.readthedocs.io/en/stable/user-guide/auto_sync/)
- [Argo CD 배포 훅과 wave](https://argo-cd.readthedocs.io/en/stable/user-guide/sync-waves/)
- [Argo CD 설치](https://argo-cd.readthedocs.io/en/stable/operator-manual/installation/)
- [Argo CD v3.6.1](https://github.com/argoproj/argo-cd/releases/tag/v3.6.1)

API·Worker 전환은 [worker.md](worker.md)를 따른다. 비활성화할 Worker는 app보다 먼저 축소한다. 실행 역할이 다른 release 간 이미지 롤백은 사용하지 않는다.

### 중앙 GitOps 전환 시 호스트 설정

기존 게시 브랜치는 중앙 저장소에 반영할 후보를 만든다. 실제 승격은 gitops에서 원본 SHA를 검증한 PR을 병합해 수행한다. 기존 브랜치 게시 성공만으로 운영 반영을 판단하지 않는다.

1. Argo CD와 호스트에 각각 gitops 전용 읽기 키를 등록한다. 호스트의 `~/.local/state/happygallery/central/repo.git`은 별도 bare 저장소로 초기화하고, 로컬 core.sshCommand에 전용 키와 검증한 github.com 호스트 키를 지정한다. 키를 저장소에 넣지 않는다.
2. 실행 중인 배포·복구가 없는지 확인하고 기존 실행기를 보관한다. `gitops_recovery.py`와 `gitops_control.py`를 함께 설치한다. 전환 파일이 없으면 기존 경로가 유지된다.
3. 자동 동기화를 멈추고 기존 Application·AppProject를 보관한다. `/etc/happygallery/central-gitops` 파일을 생성하면 다음 훅부터 중앙 조회가 활성화된다. 인프라의 수동 전환안을 적용해 두 소스와 앱·예약 diff를 확인한다. 삭제 없이 동기화하고 훅, 이미지, 백업 예약을 검증한 뒤 자동 동기화와 selfHeal을 재개한다.
4. 전환 실패 시 진행 중인 훅과 복구 기록부터 확인한다. 자동 동기화를 중지하고 전환 파일을 제거한 후 기존 등록과 검증한 배포 리비전을 복원한다. 예약 설정과 이미지가 일치할 때 자동 동기화를 재개한다.

중앙 모드의 자동 복구는 앱 Application만 직전 정상 커밋에 고정한다. 예약은 main을 유지한다. 이전 정상 이력도 중앙 저장소에 있어야 하며 기반 이미지 변경이나 새 배포는 자동 복구를 차단한다. 복구 후에는 실패 원인을 수정하고 중앙 main의 변경 내용과 DB 호환성을 검토한 뒤 앱의 targetRevision을 main으로 되돌린다. 패치 응답이 유실되면 recovery.json과 실제 targetRevision을 대조하기 전까지 새 배포를 중지한다.

### 공용 관측 전환

운영 호스트의 /etc/happygallery/shared-monitoring 파일이 있으면 배포 검사, 자동 복구의 배치 확인과 백업 무음 설정은 monitoring을 사용한다. 파일이 없으면 기존 네임스페이스를 사용한다. 서버에 별도로 설치된 복구기와 systemd 백업 도구도 함께 확인한다. 공용 Alertmanager의 발송 설정은 monitoring의 happygallery-alertmanager Secret을 사용한다.

중앙 GitOps에서 앱 전용 배포본을 만들 때 공통 관측 객체를 제외한다. 이전 버전 복구를 위한 원본 manifest와 이미지 목록은 유지한다. 복귀 시 기존 볼륨과 발송 경로를 확인하고 중복 발송을 차단한 뒤 전환 파일을 제거한다.
