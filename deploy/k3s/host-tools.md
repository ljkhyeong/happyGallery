# PostSync 운영 도구 전환

배포용 Worktree는 준비 단계에서 다음 버전으로 바뀐다. 배포 전 백업은 기존 운영 도구로 끝내고, 검증이 성공한 PostSync에서 다음 작업이 쓸 도구를 전환한다. 별도 타이머와 Git 저장소는 필요 없다.

| 경로 | 역할 |
|---|---|
| `/opt/happygallery` | 기존 Git 저장소. 이 작업으로 checkout을 바꾸지 않는다. |
| `~/.local/state/happygallery/cd/gitops-source` | 배포 후보. 배포 전용 스크립트와 수동 설정 파일을 확인하는 위치다. |
| `~/.local/state/happygallery/releases/current` | 실행 이미지에 맞는 백업 메타데이터. 공개 HTTPS 검증이 실패해도 실제 이미지와 맞아야 한다. |
| `/opt/happygallery-ops/current` | 검증이 끝난 백업·보존 정리·실패 알림·IndexNow 실행 파일과 의존 파일만 제공한다. |
| `/opt/happygallery-ops/previous` | 바로 전 운영 도구 버전. 애플리케이션 배포 횟수와 무관하다. |

GitOps 게시 시 [허용 목록](scripts/sync_host_tools.py)의 상대 경로와 파일 내용으로 SHA-256을 계산해 app Deployment의 metadata에 기록한다. Pod 템플릿은 변경하지 않는다. complete 단계에서 같은 값이면 설치와 버전 디렉터리 생성을 생략한다. 새 버전은 배포 계정이 파일 내용을 표준 입력으로 전달한다. root 설치기는 실행 이미지와 클러스터의 기준 해시를 대조하고 문법을 검사한 후 링크를 원자적으로 바꾼다. 설치 실패 시 기존 링크를 유지하고 PostSync를 실패 처리한다. 이미 전환된 앱은 자동으로 롤백되지 않는다.

각 서비스가 시작한 디렉터리에 공유 잠금을 잡는다. 전환할 때 현재·직전 버전은 유지하고 사용 중인 구버전은 다음 전환 때 다시 정리한다. 백업과 보존 정리는 하나의 잠금 안에서 실행한다. R2 업로드 캐시 도구도 포함한다. 새 의존 파일을 추가하면 허용 목록과 호스트 설치기를 함께 갱신한다.

백업 예약은 [서버 설정 YAML](host-settings.yml)에서 관리한다. 변경 로그 스크립트와 예약 파일도 배포 해시에 포함한다. 설정이 달라지면 관리자가 사전 설치한 로컬 Ansible이 실행된다. [허용값과 검증 절차](../ansible/README.md#배포-시-자동-반영하는-설정)를 따른다.

## 최초 설치

기존 Ubuntu 서버는 아래 선행 조건을 확인한 후 [Ansible 초기 전환](../ansible/README.md#기존-서버의-백업-도구-최초-전환)으로 설치 단계 2~4를 실행할 수 있다. IndexNow나 서버별 변경이 있으면 수동 전환 절차로 확인한다.

기존 [호스트 실행기](cicd.md#3-호스트-실행기-설치)가 동작하는 Ubuntu 서버에서 진행한다. 예시 계정은 ronaldo다. root 서비스가 이 코드를 실행하므로 main·gitops-production과 **happygallery 네임스페이스의 app Deployment 변경 권한**을 운영 관리자와 승인된 자동화로 제한한다. root 소유 설치 경로, sudoers, systemd unit은 자동 교체하지 않는다.

1. 먼저 이 변경이 포함된 버전을 기존 설정으로 정상 배포한다. 배포와 백업이 끝나면 검토한 소스 루트에서 아래 작업을 한다. Worktree를 쓴다면 `cd ~/.local/state/happygallery/cd/gitops-source` 후 `git status --short`와 `git rev-parse HEAD`로 변경이 없고 배포한 SHA가 맞는지 확인한다. 초기 설정 도중에는 다른 배포를 시작하지 않는다.

2. 아래 명령은 기존 /usr/local/lib/happygallery의 설치본과 새 버전을 비교하고 검토한 뒤 실행한다. 기존 sudoers는 유지한다. 별도 파일로 고정된 명령 하나만 허용한다.

```bash
# 서버에 변경 로그 예약이 한 건 있고 바로 위에 #Ansible: happygallery-binlog 주석이 있어야 한다.
sudo apt-get install ansible-core
sudo install -d -o root -g root -m 755 /opt/happygallery-ops /usr/local/lib/happygallery
sudo install -o root -g root -m 644 deploy/ansible/backup-schedule.yml /usr/local/lib/happygallery/
sudo install -o root -g root -m 644 deploy/k3s/scripts/{gitops_control,sync_host_tools}.py /usr/local/lib/happygallery/
sudo visudo -cf deploy/k3s/examples/host-tools-sudoers.example &&
  sudo install -o root -g root -m 440 deploy/k3s/examples/host-tools-sudoers.example /etc/sudoers.d/happygallery-host-tools
sudo visudo -c
```

3. [기존 complete 재실행](cicd.md#4-배포-상태와-재시도)으로 이미 배포된 이미지와 공개 경로를 다시 확인하고 첫 도구를 설치한다. GitOps 호스트 실행기는 요청마다 시작된다.

```bash
sudo -u ronaldo python3 -c 'import json; request = json.load(open("/home/ronaldo/.local/state/happygallery/cd/gitops-request.json")); print(json.dumps(dict(request, phase="complete")))' |
  sudo -u ronaldo env HOME=/home/ronaldo python3 /usr/local/lib/happygallery/gitops_control.py
readlink -e /opt/happygallery-ops/current
sudo k3s kubectl -n happygallery get deployment app -o go-template='{{index .metadata.annotations "happygallery.io/host-tools-sha256"}}{{println}}'
```

응답이 **ok=true**이고 링크 경로의 마지막 디렉터리 이름이 출력된 해시와 일치해야 한다. 누락·불일치 시 서비스 경로를 변경하지 않는다. GitOps 배포 기록·실행 이미지·설치기 버전을 확인한다.

4. 사용 중인 unit만 변경한다. `systemctl cat`으로 서버별 변경과 drop-in을 확인한다. 아래는 기존 기본 예시를 사용 중인 경우다. 직접 수정한 unit은 기존 옵션을 보존하고 새 예시의 WorkingDirectory와 ExecStart, 백업용 ExecStartPost를 반영한다.

```bash
(
  set -eu
  cd deploy/k3s/systemd
  for unit in happygallery-backup.service happygallery-backup-failure@.service happygallery-indexnow.service; do
    file="/etc/systemd/system/$unit"
    sudo test -f "$file" || continue
    sudo cp -an "$file" "$file.before-tools"
    sudo install -m 644 "$unit.example" "$file"
    sudo install -d -m 755 "$file.d"
    sudo install -m 644 host-tools.conf.example "$file.d/20-host-tools.conf"
  done
  sudo systemctl daemon-reload
)
sudo systemctl show happygallery-backup.service -p WorkingDirectory -p ExecStart -p ExecStartPost
```

작업 디렉터리와 공유 잠금 명령을 확인한다. 다음 백업 후 journal과 R2의 새 recovery.env를 확인한다. 이후 배포는 `~/.local/state/happygallery/cd/gitops.log`에서 변경 생략 또는 전환을 확인한다.

## 장애 대응

- HTTPS 검사나 설치가 실패하면 먼저 원인을 해결하고 동일한 요청의 complete를 재시도한다. 해시가 없는 구버전으로 복귀하면서 운영 도구까지 변경해야 한다면 먼저 아래 절차로 자동 전환을 해제한다.
- 링크만 수동으로 바꾸면 예약 설정은 유지된다. 변경 로그 스크립트가 없는 버전을 가리키면 예약이 실패하므로 먼저 해당 파일과 cron 경로를 확인한다. 긴급히 이전 도구로 돌아가려면 배포를 멈추고 previous 대상이 정상인지 확인한 후 아래 명령을 실행한다. 다음 complete는 배포된 버전을 다시 선택한다.

```bash
cd /opt/happygallery-ops
sudo test -d previous && sudo ln -s "$(readlink -e previous)" restore-link && sudo mv -Tf restore-link current
```

- 기존 방식으로 복구할 때는 /opt/happygallery의 스크립트가 현재 앱과 호환되는지 확인한다. 배포·백업이 없는 동안 각 unit의 20-host-tools.conf만 제거하고 .before-tools 사본을 원래 이름으로 복원한 뒤 `sudo systemctl daemon-reload`를 실행한다. 이전 호스트 실행기를 복원하고 전용 sudoers 파일을 제거한다. 다른 drop-in, 환경 파일과 백업 데이터는 유지한다.
