# 새 Ubuntu 서버 재구축

운영 서버를 교체할 때만 사용한다. 기존 서버의 설정 변경은 [평상시 절차](README.md)를 따른다. 아래 두 플레이북은 **Mac 저장소 루트**에서 실행한다. 새 서버에는 Ansible을 설치하지 않는다.

## 1. 새 장비와 복구 자료 준비

- [노트북 준비](../laptop/README.md)에 따라 Ubuntu Server 24.04 amd64를 설치한다. 운영 계정은 `ronaldo`, 홈은 `/home/ronaldo`로 정한다. Python 3, python3-apt, sudo, OpenSSH와 키 접속을 준비한다. 고정 IP, 방화벽, 전원·절전 정책과 시간 동기화를 확인한다. DNS와 공유기 전달 대상은 아직 변경하지 않는다.
- SSH를 제외한 외부 인바운드를 차단한 관리망에서 작업한다. 패키지와 이미지 다운로드가 필요하다. 복구 검증 중에는 PG·문자·메일 등 실제 발송 경로를 차단한다. 이전 서버와 새 서버가 동시에 거래나 배치를 처리하지 않도록 한다.
- Mac의 기존 운영 SSH 설정은 유지한다. `~/.ssh/config`에 아래 별칭을 **새 장비 주소**로 추가한다. 장비 콘솔의 SSH 호스트 키 지문과 대조한다.

```sshconfig
Host hg-rebuild
    HostName 새서버의관리망주소
    User ronaldo
    IdentityFile ~/.ssh/id_ed25519_ronaldo
    IdentitiesOnly yes
```

- 운영 기기의 디스크 외부에서 [R2 전체 백업과 변경 로그](../k3s/r2-backups.md), age 복호화 키, 원래 사용한 DB·Redis 인증정보와 앱 암호화 키, 외부 서비스 설정을 확보한다. 키를 저장소나 명령행 인수로 전달하지 않는다. 무손실 이전이 필요하면 최종 쓰기를 차단하고 거래 내역과 마지막 백업 좌표를 대조한다.
- [Mac 가상환경 설치](README.md#mac에서-점검)까지만 진행한다. 기본 inventory는 기존 운영 서버를 가리킨다.

## 2. Mac에서 기본 환경 구축

```bash
source ~/.codex/venvs/hg-ansible/bin/activate
ssh hg-rebuild 'hostnamectl; id; df -h /'
ansible-playbook -i deploy/ansible/rebuild-inventory.yml deploy/ansible/site.yml --tags rebuild -K
```

새 서버 sudo 비밀번호를 Mac에서 입력한다. 설치 전 기존 k3s와 운영 경로가 있으면 중단한다. 패키지 설치부터 실패한 경우 해당 서버의 원인을 해결하고 같은 명령을 다시 실행한다. 중단 표식 `/root/.happygallery-rebuilding`은 성공 시 제거된다. 완료한 장비를 다시 초기화하지 않는다. 기존 서버를 강제로 통과시키려고 표식을 만들지 않는다.

- [설치 목록](rebuild.yml)의 SHA256과 일치하는 k3s, 설치 스크립트, cert-manager, Argo CD를 사용한다. 버전을 바꿀 때는 출처와 해시를 같이 검토한다.
- Docker·rclone·age, 운영 Git 저장소, 배포·복구·백업 도구, systemd 정의와 전체 백업 시각을 설치한다. 초기 백업은 root 소유의 `/opt/happygallery-install`을 사용한다. 백업과 GitOps 실행기는 아직 켜지지 않는다.
- k3s Secret 저장 암호화, 관리자 전용 kubeconfig, Traefik 설정, cert-manager, Argo CD를 구성한다. 운영 Application, 공개 Ingress, 인증정보와 실제 데이터는 이 단계에서 생성하지 않는다.

## 3. 새 서버에서 인증정보와 권한 복원

아래는 **새 서버 터미널**에서 실행한다. 운영 계정의 Docker 그룹과 [배포 sudo 규칙](../k3s/examples/cd-sudoers.example)은 관리자 수준 권한이다. 파일을 검토하고 해당 계정만 허용한다.

```bash
cd /opt/happygallery
sudo k3s secrets-encrypt status
sudo k3s kubectl get nodes
sudo k3s kubectl -n argocd get pods
sudo visudo -cf deploy/k3s/examples/cd-sudoers.example &&
  sudo install -o root -g root -m 440 deploy/k3s/examples/cd-sudoers.example /etc/sudoers.d/happygallery-cd
sudo visudo -c
sudo usermod -aG docker ronaldo
```

다시 로그인한다. [Secret 준비](../k3s/README.md#2-secret-준비)와 [백업 설정](../k3s/r2-backups.md)에 따라 이전 키와 환경 파일을 안전하게 복원한다. 새 키 생성 시 기존 암호문을 읽지 못할 수 있다. 배포 계정의 파일은 0600, 관리자 서비스용 backup.env와 backup-alert.env는 root 전용으로 둔다. R2와 GitHub 인증, 복구 알림 설정도 별도로 복원한다.

```bash
cd /opt/happygallery
export KUBECTL_BIN=/usr/local/libexec/happygallery-kubectl
./deploy/k3s/scripts/create-secrets.sh /etc/happygallery/{mysql,redis,app,alertmanager}.env
```

## 4. Mac에서 복원용 리소스 준비

신뢰한 복구 묶음을 새 서버의 비공개 경로로 가져오고 출처와 무결성을 확인한다. 체크섬만으로 출처가 증명되지는 않는다. 아래 경로는 실제 복구 묶음의 RELEASE_DIR 안에 있는 파일로 바꾼다. 같은 위치에 manifests.yaml.sha256이 있어야 한다.

```bash
ansible-playbook -i deploy/ansible/rebuild-inventory.yml deploy/ansible/prepare-restore.yml \
  -e release_manifest=/mnt/recovery/release/manifests.yaml
```

기존 Argo CD Application이나 워크로드·PVC가 있으면 중단한다. 허용한 저장소·내부 서비스·앱 설정·워크로드만 서버에서 사전 검증 후 생성한다. MySQL과 Redis만 기동하고 app·worker·frontend는 0개로 둔다. 부분 생성 실패 시 리소스를 삭제하지 말고 상태와 이벤트를 확인한다. 이미지가 없으면 복구 묶음의 이미지부터 반입한다.

## 5. 데이터 검증 후 전환

1. 새 서버에서 같은 KUBECTL_BIN을 유지하고 [복원 절차](../k3s/README.md#8-복원-훈련)에 따라 전체 DB와 미디어를 복원한다. 필요한 [시점 복구](../k3s/r2-backups.md)와 결제·알림·개인정보 요청 대사를 완료한다. 기존 서버의 쓰기와 배치를 중지하고 중복 실행이 없는지 확인한다.
2. 복원 절차의 호환 release 활성화를 마친 뒤 `sudo k3s kubectl -n happygallery scale deployment/frontend --replicas=1`을 실행한다. 내부에서 앱·DB·이미지와 백업 경로를 검증한다. 이전 서버의 변경 로그 커서를 새 DB에 그대로 복사하지 않는다.
3. Mac에서 아래 명령으로 변경 로그 보관과 실제 백업·복구 서비스를 켠다. 밀린 전체 백업이 바로 실행될 수 있다. 새 서버에서 첫 전체 백업과 변경 로그의 R2 검증을 확인한다.

```bash
ansible-playbook -i deploy/ansible/rebuild-inventory.yml deploy/ansible/site.yml --tags binlog,activate -K
```

4. [GitOps 설정](../k3s/cicd.md)에서 저장소 인증과 알림 설정을 복구한다. gitops-production이 복원한 DB와 호환되는지 확인한다. 새 서버에서 `sudo k3s kubectl apply -f /opt/happygallery/deploy/k3s/argocd/application.yaml`로 자동 동기화를 시작한다. 공개 HTTPS 검증에 맞춰 DNS·공유기·TLS를 전환하고 Argo CD 동기화, 외부 접속, 배치와 경보를 점검한다. Mac의 home-server 별칭도 새 장비로 전환한다. [백업 예약 전용 Application](README.md#최초-등록)을 등록하고 두 예약을 확인한다.
