# 공용 이미지 처리와 접근 제어

- 회원 사진은 `UntrustedImageSanitizer`로 JPEG/PNG 실제 형식·픽셀 상한·EXIF 방향을 확인해 재인코딩한 바이트만 저장한다. 관리자 자산의 WebP 허용 경로를 회원 업로드에 쓰지 않고, 디코딩 포화는 대기 없이 429로 거절한다.
- 후기 사진 업로드는 트랜잭션 밖에서 정제·파일 저장 후 짧은 트랜잭션으로 후기를 잠가 연결한다. 연결 실패는 `deleteIfUnreferenced`로 보상 삭제하고, 남은 파일은 7일 고아 정리가 회수한다.
- 참조 해제 트랜잭션은 행 삭제 후 `ImageMediaReferenceRemovedEvent`만 발행한다. 파일 삭제는 커밋 후 전역 미디어 잠금 아래 최신 참조와 백업 진행 여부를 재확인해 처리하고, 삭제 실패로 요청을 되돌리지 않는다.
- 이미지를 참조하는 테이블을 추가하면 `JdbcImageMediaReferenceReaderAdapter`의 전체 참조 UNION(`utf8mb4_bin`)과 필요한 공개 판정 조건에 넣는다. 참조 저장 전에는 `ImageMediaReferenceGuard.validateAssignment`로 같은 잠금에서 파일 존재를 확인한다.
- 공개 미디어 경로는 공개 참조가 아니면 404다. 숨김 후기 사진은 소유 회원·관리자 경로, 증거 사진은 관리자 evidence 경로로만 제공하고 모든 이미지 응답에 `no-store`를 붙인다.
