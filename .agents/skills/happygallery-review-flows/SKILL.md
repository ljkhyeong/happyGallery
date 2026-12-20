---
name: happygallery-review-flows
description: happyGallery에서 상품·클래스 후기, 신고·숨김·답글, 공용 이미지 정제·접근·삭제를 변경할 때 사용한다. 코드 리뷰와 상품 Q&A는 제외한다.
---

# happyGallery 후기·이미지 미디어

이미지 업로드·공개 판정·참조 테이블·삭제가 바뀌면 [공용 이미지 처리와 접근 제어](references/image-media.md)를 먼저 확인한다. 후기 외 상품·클래스·이벤트 이미지에도 적용한다.

## 규칙

- `application/src/main/java/com/personal/happygallery/application/review/`와 `media/`, PRD-0001 3.5, ADR-0043·0044를 확인한다.
- 작성 근거는 세션 회원이 소유한 주문 품목 또는 예약이다. 완료 판단은 `OrderStatus`·`BookingStatus`의 `requireReviewable`을 재사용하고, 완료 상태 정의는 order·booking 스킬에서 바꾼다.
- 원천 점유 조건 `deleted_at IS NULL OR recreation_blocked`를 생성 열 `reserved_*`의 UNIQUE, `find*SourceReservation`, 작성 기회 조회에서 같게 유지한다. 사전 조회는 오류 구분용이고, 동시 작성은 `saveAndFlush`의 UNIQUE 위반을 `REVIEW_ALREADY_EXISTS`로 바꿔 막는다.
- 작성자 삭제는 이미지 참조를 먼저 제거한 뒤 `softDelete`로 본문·별점·답글·현재 숨김 정보를 지운다. tombstone을 재활성화하지 않고 재작성은 새 행으로 만든다.
- `recreation_blocked`는 첫 숨김에서 true가 되고 재공개·삭제로 지우지 않는다. 숨김 이력이 있는 tombstone은 원천을 계속 점유해 `REVIEW_RECREATION_BLOCKED`를 반환한다.
- 공개 목록·평균·분포·후기 수·공개 이미지 판정은 `PUBLISHED`이고 삭제되지 않은 후기만 쓴다. 분포는 필터와 무관한 전체 기준, 필터 결과 수는 별도 값이다. 공개 cursor는 정렬·별점 필터 일치까지 검증한다.
- 관리자 상태 변경은 잠근 후기에서 `expectedContentRevision`·`expectedVersion`을 모두 비교한다. 실제 전이일 때만 변경 전 증거 스냅샷 → 상태 변경 → append-only `ReviewModerationAction` → 알림 순서로 저장하고, 같은 상태 요청은 감사 행을 만들지 않는다.
- `contentRevision`은 회원 본문·별점 수정과 사진 추가·삭제에서만 올린다. 회원 수정은 `expectedContentRevision`, 공식 답글은 `expectedVersion`만 비교하며 두 값을 서로 대체하지 않는다.
- 신고는 자동 숨김하지 않는다. 신고·도움돼요는 `requirePublicInteraction`(공개·미삭제·타인 후기)을 통과해야 하고, 중복은 신고 UNIQUE 변환과 도움돼요 `ON DUPLICATE KEY` 멱등 처리로 막는다.
- 공개 응답은 모든 방문자에게 같은 값만 담고 작성자명은 `MaskingUtil`로 가린다. 회원별 반응·`ownedByMe`·`canInteract`는 `/api/v1/me/reviews/reactions`에서만 준다.
- 후기 요청(배송·픽업·수강 완료, 비회원 이력 가져오기)·숨김·재공개·최초 답글 알림은 `ReviewNotificationPublisher`로 트랜잭션 안에서 저장한다. 발송 직전 현재 상태는 `ReviewNotificationEligibility`가 다시 확인한다.
- 미결 신고 증거는 만료가 없고 결정 시 3년 보존을 시작한다. 보존 배치는 심사 이력 → 종결 신고 → 증거 → 30일 tombstone 순서와 건수 제한을 지키며, 자식 기록이 남은 후기는 FK `RESTRICT`로 보호한다.
## 검증

- 도메인 불변식·작성 가능 상태: `./gradlew :application:policyTest --tests "*ReviewPolicyTest"`. 이미지 참조 형식은 `*ImageReferencePolicyTest`를 추가한다.
- 작성·중복·삭제·숨김 감사·집계·cursor·신고·도움돼요·이미지 공개 경계·보존 배치: `./gradlew --no-daemon :application:useCaseTest --tests "*ReviewUseCaseIT"`.
- 사진 처리: `./gradlew :application:test --tests "*ReviewImageUploadServiceTest" --tests "*ReviewImageAttachmentServiceTest" --tests "*UntrustedImageSanitizerTest"`. 파일 삭제는 `*ImageMediaRetentionServiceTest`·`*ImageMediaReferenceRemovedListenerTest`·`*ReviewEvidenceRetentionServiceTest`, 보호 조회는 `*ReviewImageMediaServiceTest`·`*ReviewEvidenceMediaServiceTest`·`*PublicImageMediaServiceTest`를 선택한다.
- 참조 SQL: `./gradlew --no-daemon :application:useCaseTest --tests "*JdbcImageMediaReferenceReaderAdapterUseCaseIT" --tests "*ImagePublicReferenceUseCaseIT"`. 후기 알림 조건은 `*ReviewNotificationEligibilityUseCaseIT`, 증거·tombstone 스키마는 `*ReviewUseCaseIT`.
- HTTP는 `api-contract`를 적용하고 `:adapter-in-web:restDocsTest`에서 `CustomerApiRestDocsTest`·`PublicApiRestDocsTest`·`AdminDashboardContentApiRestDocsTest`(관리자 후기·신고)·`ReviewImageMediaApiRestDocsTest`·`AdminReviewEvidenceMediaApiRestDocsTest`·`AdminAuthCatalogApiRestDocsTest`(관리자 미디어) 중 담당 클래스를 선택한다. 사진 업로드 처리율은 `:adapter-in-web:test --tests "*MeReviewControllerRateLimitTest"`.
