# 단일 Ubuntu 운영 서버 설정

새 장비는 [서버 재구축](rebuild.md)부터 시작한다. 아래는 Ubuntu 24.04에 배포 계정 `ronaldo`, 기존 Mac SSH 별칭 `home-server`와 [k3s 운영 환경](../k3s/README.md)이 준비된 경우에 쓴다. 서버에는 Python 3와 python3-apt가 필요하다. SSH 설정, sudoers, 방화벽, DB, 인증 파일, Kubernetes 리소스는 변경하지 않는다. 단일 서버의 전원·디스크·회선 장애 시 서비스 전체가 중단될 수 있다.

## Mac에서 점검

저장소 루트에서 실행한다. 처음 설치할 때와 requirements.txt가 변경됐을 때만 pip 설치를 실행한다.

```bash
python3 -m venv ~/.codex/venvs/hg-ansible
source ~/.codex/venvs/hg-ansible/bin/activate
python -m pip install -r deploy/ansible/requirements.txt
export ANSIBLE_PIPELINING=True
ansible-playbook -i deploy/ansible/inventory.yml deploy/ansible/site.yml --check
```

기존 SSH 설정으로 접속한다. 키와 비밀번호를 인벤토리에 쓰지 않는다. 점검은 패키지·경로·스크립트·서비스·사용자 예약을 비교한다. 수동 관리 파일의 차이는 메시지로만 보고하므로 `changed=0`이어도 확인한다. 권한이 없거나 필수 파일이 누락되면 선행 설치를 확인한다. 새 서버에서는 각 단계 적용 후 다음 단계의 점검을 반복한다.

## 적용 범위

태그 없이 실제 변경을 요청하면 중단한다. 검토한 리비전에서 배포와 백업이 진행 중이지 않을 때 필요한 범위만 선택한다.

| 태그 | 대상 | 명령 |
|---|---|---|
| host | 기존 패키지 유지, 누락 패키지 설치, 디렉터리, 정기 백업·알림 도구, systemd 정의 6개 | `ansible-playbook -i deploy/ansible/inventory.yml deploy/ansible/site.yml --tags host -K` |
| binlog | 사용자 스크립트와 변경 로그 예약 | `ansible-playbook -i deploy/ansible/inventory.yml deploy/ansible/site.yml --tags binlog` |
| activate | cron, GitOps 소켓, 복구 경로 감시, 전체 백업 타이머 | `ansible-playbook -i deploy/ansible/inventory.yml deploy/ansible/site.yml --tags activate -K` |
| schedule | 기존 두 백업 예약만 변경 | 아래 변경 절차 참조 |
| rebuild | 새 장비 최초 구축 | [전용 인벤토리 필수](rebuild.md) |
| audit | 수동 관리 파일 비교 | `ansible-playbook -i deploy/ansible/inventory.yml deploy/ansible/site.yml --tags audit --check` |

관리자 변경은 `-K`로 sudo 비밀번호를 Mac 터미널에서 입력한다. 기존 제한된 sudo 권한을 확대하지 않는다. 서비스 정의 변경 시 systemd가 설정을 다시 읽는다. 전체 백업 시각이 바뀌면 실행 중인 타이머만 다시 시작한다. 진행 중인 백업 서비스는 재시작하지 않는다. 예약을 처음 켜면 밀린 백업이나 남아 있는 복구 요청이 즉시 실행될 수 있다. 활성화 전에 아래 조건을 확인한다.

1. [호스트 실행기](../k3s/cicd.md)와 [백업 환경](../k3s/r2-backups.md)의 k3s, rclone, sudo 권한, 백업 서비스와 알림, GitHub 인증을 먼저 구성한다. 복구 요청과 배포 진행 표식을 확인한다. 서버의 별도 drop-in은 보존한다.
2. `/etc/happygallery`의 backup-recipient.txt, cd-backup.env, recovery-smtp.env, recovery-alert.env는 서버에서 별도 관리한다. binlog 단계에서는 배포 계정 소유와 0600 권한만 검사한다. 예약은 기존 한 줄과 일치하면 관리 주석을 붙인다. 중복되거나 미등록 상태에서 명령이 달라지면 수동 확인 전까지 중단한다.
3. `gitops_recovery.py`, `schema_guard.py`, `happygallery-backup.service`, `happygallery-backup-failure@.service`는 설치 버전에 따라 함께 바뀌어야 하므로 감사만 한다. [운영 도구 전환](../k3s/host-tools.md) 전에 `systemctl show happygallery-backup.service -p WorkingDirectory -p DropInPaths`로 실제 경로를 확인한다. `/opt/happygallery`를 사용하는 환경은 PostSync 자동 전환을 전제로 하지 않는다.
4. 적용 후 전체 점검을 반복하고 `systemctl is-active cron happygallery-gitops.socket happygallery-recovery.path happygallery-daily-backup.timer`와 `journalctl -t happygallery-binlog -n 3`을 확인한다.

변경한 파일은 Ansible이 남긴 시간 표시 백업과 이전 Git 리비전을 비교해 복구한다. 서비스 파일을 복구하면 `sudo systemctl daemon-reload`를 실행한다. 수동 예약 관리로 돌아갈 때는 `crontab -e`에서 해당 작업 바로 위의 `#Ansible: happygallery-binlog` 한 줄만 제거하고 예약은 유지한다. 다른 작업이나 cursor.json을 지우지 않는다.

## 백업 예약 변경

[예약 전용 Application](../k3s/argocd/schedule-application.yaml)을 한 번 설치하면 [host-settings.yml](../k3s/host-settings.yml)의 두 값을 PR로 변경한다. 예를 들어 전체 백업을 04시로 바꾸려면 `daily_backup_time: "04:00"`으로 수정한다. 병합 후 CI가 성공하면 Production이 `gitops-production/schedule/`에 게시한다. Argo CD가 이 경로를 동기화한다. 예약만 바꾸면 앱 빌드·재배포와 Mac 실행이 필요 없다. 서버에 Ansible이나 별도 점검 타이머를 설치하지 않는다.

### 최초 등록

기존 GitOps 소켓과 cron, 전체 백업 타이머가 실행 중이어야 한다. `crontab -l`에서 변경 로그 예약 바로 위에 `#Ansible: happygallery-binlog` 표식이 없으면 먼저 위 binlog 단계를 실행한다. 이 기능이 main에 병합되고 Production이 `gitops-production` 브랜치에 `schedule/`을 게시한 뒤 Mac에서 최신 main을 받아 저장소 루트에서 실행한다. 기존 서버는 sudo 비밀번호를 Mac 터미널에 한 번 입력한다.

```bash
source ~/.codex/venvs/hg-ansible/bin/activate
ansible-playbook -i deploy/ansible/inventory.yml deploy/ansible/schedule-gitops.yml --check
ansible-playbook -i deploy/ansible/inventory.yml deploy/ansible/schedule-gitops.yml -K
```

점검은 기존 서비스·실행기 버전·관리 표식을 확인한다. 설치 시 main과 로컬 설치 파일, 운영 브랜치의 예약 파일을 대조한다. 배포·복구 중이거나 파일이 다르면 중단한다. 관리자 소유의 예약 적용기, 해당 명령만 추가로 허용하는 sudo 규칙, 기존 소켓 실행기와 예약을 보존하는 앱 복구 모듈을 설치하고 전용 Namespace·AppProject·Application을 등록한다. 다음 소켓 요청부터 적용된다. 이전 main 감시 방식이 이미 설치되어 있다면 먼저 예약 Application만 자동 동기화를 중지하고 이 설치 명령을 다시 실행한다. 등록 직후 마지막으로 CI를 통과해 게시된 예약이 반영되므로 아래에서 확인한다. 실행기나 적용기 코드가 바뀌면 관리자 검토 후 별도로 갱신한다.

### 변경 범위

| 키 | 허용값 | 적용 대상 |
|---|---|---|
| binlog_interval_minutes | 정수 5, 6, 10, 12, 15, 20, 30 | 배포 계정의 happygallery-binlog 한 건 |
| daily_backup_time | 따옴표로 감싼 한국 시간 HH:MM | happygallery-daily-backup.timer의 40-schedule.conf |

변경 로그 전송 제한은 270초다. 5분보다 짧은 주기는 허용하지 않는다. 간격을 늘리면 서버 손실 시 미전송 거래도 늘어날 수 있다. 전체 백업 시각을 바꾸기 전에 다른 배포 및 백업 시간과 겹치는지 확인한다. systemd의 Persistent 설정으로 누락된 예약이 실행될 수 있다.

### 서버에서 적용 확인과 장애 대응

```bash
sudo k3s kubectl -n argocd get application happygallery-schedule \
  -o 'custom-columns=SYNC:.status.sync.status,RESULT:.status.operationState.phase,REVISION:.status.sync.revision'
systemctl show -p TimersCalendar --value happygallery-daily-backup.timer
crontab -l | grep binlog_archive.py
journalctl -t happygallery-binlog -n 3
```

SYNC가 Synced이고 RESULT가 Succeeded인지, 실제 두 예약이 일치하는지 확인한다. 실패 시 `sudo k3s kubectl -n happygallery-schedule logs job/apply-backup-schedule`로 확인한다. 성공한 Job은 삭제된다. Git 조회·검증 실패나 중복 예약은 변경 전에 거절한다. 적용 중 실패하면 이전 두 예약의 복원을 시도한다. 기존 앱 동기화와 백업 작업은 별도다.

일시 오류는 제한된 재시도 후 Argo CD에서 happygallery-schedule만 전체 Sync한다. 잘못된 값은 Git에서 되돌린다. 서버에서만 변경한 예약은 주기적으로 감지하지 않는다. Git을 사용할 수 없는 긴급 상황에서는 해당 Application의 자동 동기화를 일시 중지하고 Mac에서 검토한 버전으로 `ansible-playbook -i deploy/ansible/inventory.yml deploy/ansible/site.yml --tags schedule -K`를 실행한다. CI를 거쳐 운영 브랜치와 일치시킨 뒤 자동 동기화를 재개하고 전체 Sync한다.

## 배포와 자동 검사

일반 애플리케이션 릴리스에는 Ansible 실행이나 코드 수정이 필요 없다. 같은 경로의 스크립트와 서비스 예시를 그대로 사용한다. 설치 대상, 권한, 경로가 바뀔 때 작업 정의를 조정한다. 새 파일을 추가하면 verify.sh의 빌드 입력과 워크플로 경로도 확인한다.

관련 PR에서는 [Host configuration](../../.github/workflows/ansible.yml)이 `bash deploy/ansible/verify.sh`를 실행한다. 이미지 빌드에는 인터넷이 필요하다. 검증 컨테이너는 네트워크 없이 가짜 설정으로 초기 설치, 기존 예약 인수, 반복 적용, 중복 거절을 확인한다. 실제 systemd 기동과 운영 인증은 검증 범위 밖이다. GitHub에는 운영 SSH 키를 등록하지 않는다.

## 기존 서버의 백업 도구 최초 전환

`site.yml`의 audit에서 과거 버전 4개가 확인된 운영 서버만 대상으로 한다. [권한과 선행 조건](../k3s/host-tools.md#최초-설치)을 확인한다. 배포·백업·복구가 없는 시간대를 확보한다. 기존에 별도 drop-in을 사용하거나 IndexNow가 운영 중이면 해당 서비스는 별도로 검토한다. 훈련에서 사용하는 가짜 k3s와 인증 파일은 운영에 설치하지 않는다.

```bash
source ~/.codex/venvs/hg-ansible/bin/activate
ansible-playbook -i deploy/ansible/inventory.yml deploy/ansible/postsync.yml --check
ansible-playbook -i deploy/ansible/inventory.yml deploy/ansible/postsync.yml -K
ansible-playbook -i deploy/ansible/inventory.yml deploy/ansible/site.yml --check
```

도구 전환 자체는 예약을 바꾸지 않는다. 다음 예약 적용에서 current에 변경 로그 스크립트가 있으면 해당 경로를 사용한다. Git에서 검토한 코드와 동일한 버전으로 실행한다. 점검 범위는 계정과 설치된 제어기·복구 모듈·백업 서비스의 파일 버전이다. 실제 적용 시 전용 sudo 규칙이 설치기 한 개의 실행을 허용한다. 현재 release의 complete 단계를 재실행해 앱과 공개 HTTPS 및 도구 해시를 확인한다. 백업과 실패 알림의 실행 경로만 current로 전환한다. 초기 전환 후에도 관리자용 설치기, sudoers, systemd 파일 및 복구 모듈은 PostSync에서 자동 갱신되지 않는다.

명령 실패 시 최초 전환 스크립트가 새 sudo 규칙과 설치기, 서비스 drop-in을 제거하고 이전 파일을 복원하도록 시도한다. 강제 종료나 서버 장애가 발생하면 출력된 `/root/hg-before-postsync.*` 경로에서 이전 Python 모듈 두 개와 서비스 두 개를 확인한다. 서버에서 `systemctl show happygallery-backup.service -p WorkingDirectory -p DropInPaths`, `sudo visudo -c`와 [전환 확인](../k3s/host-tools.md)을 따른다. 실패 시 남은 도구 버전 디렉터리를 확인 없이 삭제하지 않는다.

## 격리 훈련

- `bash deploy/ansible/verify.sh`는 신규 서버에서 기존 설치 거절, 모의 Argo CD 실패 후 재개, 복원 대상 선별과 앱 중지를 검사하고 다른 일회용 Ubuntu에서 해시 불일치 거부, 이전 설정 복구, 정상 전환과 재실행을 점검한다. k3s와 systemd의 응답 및 외부 HTTPS는 모의 처리한다. 실제 서비스 정의는 systemd-analyze로 검사한다.
- `bash deploy/ansible/restore-drill.sh`는 Mac의 Docker, age, age-keygen, mysqlbinlog와 로컬에 준비된 운영 버전의 MySQL 이미지를 사용한다. 네트워크가 차단된 원본 DB와 복원 DB에서 합성 주문을 사용한다. 전체 덤프와 변경 로그를 임시 키로 암호화하고 지정한 로그 위치까지만 재생한다. 운영 R2, 분할 로그 내려받기, 실제 스키마와 미디어 복구는 [별도 훈련](../k3s/r2-backups.md)으로 확인한다.
