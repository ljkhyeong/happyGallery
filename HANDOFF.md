# HANDOFF

## CI/CD 개선

- 기준 main `7379a366`에 #207·#208·#209가 병합됐다. [Production](https://github.com/ljkhyeong/happyGallery/actions/runs/48945298770)은 GitOps `2d51e7c4` 게시까지 성공했다. 당시 실제 rollout과 backlog 6종 경보 해소는 미확인이다.
- [CI/CD 안내](deploy/k3s/cicd.md)와 [보안 검사](deploy/k3s/dependency-updates.md)를 따른다. 새 PR에서 actionlint·promtool·실제 Docker 검사와 Chromium 캐시를 확인한다. 이후 main에서 Security Scan과 Weekly Regression을 수동 검증한다.
- 운영 반영 후 Argo CD 메트릭과 경보를 확인한다. GitHub 상태 연동은 별도 Secret·Notifications 설정, CodeQL 고급 설정은 중복 여부 확인이 필요하다. 실제 R2 복구 훈련은 별도 장비에서 진행한다.
- 기존 미확인 항목은 #209 계약 폐기 수동 실행용 Secret과 실제 휴대폰 QR·인증 앱 전환이다.
