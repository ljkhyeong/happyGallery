# 단일 Ubuntu 운영 서버 설정

Ubuntu 24.04에 배포 계정 `ronaldo`, 기존 Mac SSH 별칭 `home-server`와 [k3s 운영 환경](../k3s/README.md)이 준비된 경우에 쓴다. 서버에는 Python 3와 python3-apt가 필요하다. SSH 설정, sudoers, 방화벽, DB, 인증 파일, Kubernetes 리소스는 변경하지 않는다. 단일 서버의 전원·디스크·회선 장애 시 서비스 전체가 중단될 수 있다.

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
| binlog | 사용자 스크립트와 5분 예약 | `ansible-playbook -i deploy/ansible/inventory.yml deploy/ansible/site.yml --tags binlog` |
| activate | cron, GitOps 소켓, 복구 경로 감시, 매일 03시 백업 타이머 | `ansible-playbook -i deploy/ansible/inventory.yml deploy/ansible/site.yml --tags activate -K` |
| audit | 수동 관리 파일 비교 | `ansible-playbook -i deploy/ansible/inventory.yml deploy/ansible/site.yml --tags audit --check` |

관리자 변경은 `-K`로 sudo 비밀번호를 Mac 터미널에서 입력한다. 기존 제한된 sudo 권한을 확대하지 않는다. 서비스 정의 변경 시 systemd가 설정을 다시 읽는다. 실행 중인 서비스는 강제 재시작하지 않는다. 예약을 처음 켜면 밀린 백업이나 남아 있는 복구 요청이 즉시 실행될 수 있다. 활성화 전에 아래 조건을 확인한다.

1. [호스트 실행기](../k3s/cicd.md)와 [백업 환경](../k3s/r2-backups.md)의 k3s, rclone, sudo 권한, 백업 서비스와 알림, GitHub 인증을 먼저 구성한다. 복구 요청과 배포 진행 표식을 확인한다. 서버의 별도 drop-in은 보존한다.
2. `/etc/happygallery`의 backup-recipient.txt, cd-backup.env, recovery-smtp.env, recovery-alert.env는 서버에서 별도 관리한다. binlog 단계에서는 배포 계정 소유와 0600 권한만 검사한다. 예약은 기존 한 줄과 일치하면 관리 주석을 붙인다. 중복되거나 미등록 상태에서 명령이 달라지면 수동 확인 전까지 중단한다.
3. `gitops_recovery.py`, `schema_guard.py`, `happygallery-backup.service`, `happygallery-backup-failure@.service`는 설치 버전에 따라 함께 바뀌어야 하므로 감사만 한다. [운영 도구 전환](../k3s/host-tools.md) 전에 `systemctl show happygallery-backup.service -p WorkingDirectory -p DropInPaths`로 실제 경로를 확인한다. `/opt/happygallery`를 사용하는 환경은 PostSync 자동 전환을 전제로 하지 않는다.
4. 적용 후 전체 점검을 반복하고 `systemctl is-active cron happygallery-gitops.socket happygallery-recovery.path happygallery-daily-backup.timer`와 `journalctl -t happygallery-binlog -n 3`을 확인한다.

변경한 파일은 Ansible이 남긴 시간 표시 백업과 이전 Git 리비전을 비교해 복구한다. 서비스 파일을 복구하면 `sudo systemctl daemon-reload`를 실행한다. 수동 예약 관리로 돌아갈 때는 `crontab -e`에서 해당 작업 바로 위의 `#Ansible: happygallery-binlog` 한 줄만 제거하고 예약은 유지한다. 다른 작업이나 cursor.json을 지우지 않는다.

## 배포와 자동 검사

일반 애플리케이션 릴리스에는 Ansible 실행이나 코드 수정이 필요 없다. 같은 경로의 스크립트와 서비스 예시를 그대로 사용한다. 설치 대상, 권한, 경로, 실행 주기가 바뀔 때만 작업 정의를 조정한다. 새 파일을 추가하면 verify.sh의 빌드 입력과 워크플로 경로도 확인한다.

관련 PR에서는 [Host configuration](../../.github/workflows/ansible.yml)이 `bash deploy/ansible/verify.sh`를 실행한다. 이미지 빌드에는 인터넷이 필요하다. 검증 컨테이너는 네트워크 없이 가짜 설정으로 초기 설치, 기존 예약 인수, 반복 적용, 중복 거절을 확인한다. 실제 systemd 기동과 운영 인증은 검증 범위 밖이다. GitHub에는 운영 SSH 키를 등록하지 않는다.
