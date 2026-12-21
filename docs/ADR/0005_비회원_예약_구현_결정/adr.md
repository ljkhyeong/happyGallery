# ADR-0005: §5.2 게스트 예약 구현 결정

- **날짜**: 2026-02-22
- **최종 갱신**: 2026-08-08
- **상태**: 채택

---

## 배경

비회원(게스트)이 체험 슬롯을 예약하는 §5.2를 구현하면서 다음 설계 결정이 필요했다.

---

## 결정 1 — 휴대폰 번호 해시로 비회원 조회·등록

**선택**: `phone_hmac` UNIQUE 제약과 원자적 get-or-create를 사용해 동일 전화번호의 기존 Guest를 재사용한다.

**이유**:
- 재예약 시 guest row 중복 생성 방지
- 예약은 회원·비회원 모두 활성 예약 소유자의 현재 `owner_phone_hmac`을 저장하고
  `(slot_id, owner_phone_hmac)` 고유 제약으로 같은 전화번호의 중복 예약을 차단함.
  회원 번호 변경 시 활성 예약 키를 같은 트랜잭션에서 갱신하고 예약 종결 시 제거함
- 한 게스트의 예약 이력 조회가 단순해짐
- `guests.phone` 평문 컬럼 없이도 동일 전화번호 동등 검색을 유지할 수 있음
- 선조회와 INSERT 사이의 경쟁에서도 Guest 중복 생성을 DB가 최종 차단함

**트레이드오프**: 기존 Guest가 있으면 새 요청의 이름과 암호문으로 덮어쓰지 않고 기존 이력 소유자를 유지한다.

---

## 결정 2 — PhoneVerification을 domain 모듈에 위치

**선택**: [`PhoneVerification.java`](../../../domain/src/main/java/com/personal/happygallery/domain/booking/PhoneVerification.java)

**이유**:
- 프로젝트 관례상 JPA 엔티티는 domain 모듈에 위치
- CLAUDE.md: "domain ← 도메인 모델·열거형만. JPA API만 허용."
- 기술적 인프라 관심사(OTP)이지만 현재 모듈 경계상 domain이 가장 적합

**트레이드오프**: 순수 도메인 의미가 약한 엔티티가 domain에 포함됨 — 이후 별도 `verification` 도메인으로 분리 가능.

---

## 결정 3 — 접근 토큰 해시를 bookings 컬럼으로 관리

**선택**: 비회원 예약의 신규 접근 토큰은 HMAC-SHA256 서명과 만료 시각을 포함하고, `bookings.access_token`에는 서명 토큰 전체의 SHA-256 해시만 저장한다. 결제 confirm 응답 유실 뒤 동일 요청을 재현하기 위해 원문 토큰은 `payment_attempt.fulfilled_access_token_enc`에 AES-GCM 암호문으로 저장한다.

**이유**:
- 개별 예약 조회는 요청 토큰을 해시한 뒤 예약 ID와 토큰 해시를 함께 검증하므로 별도 토큰 테이블이 필요하지 않다.
- 휴대폰 번호 인증으로 발급한 복구 토큰은 같은 비회원의 여러 예약에 공유될 수 있다. 따라서 토큰 자체를 UNIQUE로 제한하지 않고 예약 ID와 함께 소유권을 확인한다.
- 전체 복구 이력은 `(access_token, created_at DESC, id DESC)` 비유일 인덱스로 커서 조회한다.

**형식**: 토큰은 `base64url(nonce:expiry).base64url(signature)` 형식이다. 서명 없는 토큰은 허용하지 않는다. 현재 발급·검증 기준은 ADR-0024를 따른다.

---

## 결정 4 — 인증 코드는 SMS로 발송한다

**선택**: 운영은 NHN Cloud SMS 기반 `PhoneVerificationSender`, 비운영은 코드 원문을 노출하지 않는 fake sender를 사용한다.

**이유**:
- 인증 코드를 API 응답과 로그에서 제거한다.
- 비회원 주문·예약과 회원가입 휴대폰 번호 인증이 같은 발급·만료·소비 정책을 사용한다.
- 개발/테스트에서 코드 확인이 필요하면 local 전용 관리자 API로 암호문을 복호화한다.

**트레이드오프**: SMS 장애 시 인증 코드 발급 API는 `503 SERVICE_UNAVAILABLE`을 반환하며, 저장과 외부 발송의 실패 경계를 별도로 관리해야 한다.

**실행 순서**: 인증 코드는 짧은 `REQUIRES_NEW` 트랜잭션으로 먼저 커밋하고 SMS는 활성 트랜잭션 없이 호출한다. NHN이 발송 요청을 정상 접수한 뒤 상위 트랜잭션 롤백으로 코드가 사라지는 경우를 막는다. 요청 실패 시 저장된 코드는 `delivered=false`로 남아 인증에 사용할 수 없고 클라이언트는 `503`을 받는다. 접수 성공 기록은 ID로 행을 잠금 재조회한 뒤 수행하고, 현재 ID보다 이전인 미소모 코드만 무효화한다. 따라서 먼저 발급한 요청의 접수 완료가 늦게 돌아와도 최신 발급 코드를 되살리거나 폐기하지 않는다. 가입·복구·비회원 빈자리 알림 신청은 각 소유 트랜잭션에서 코드를 소비하고, 유료 비회원 주문·예약은 결제 prepare 트랜잭션에서 소비한다. 결제 경로는 원 코드를 저장하지 않고 결제 context·orderId·정규화 전화번호에 귀속된 HMAC 증거를 저장해 fulfillment에서 재검증한다. 모든 코드 소비는 비관적 잠금으로 한 번만 허용한다.

---

## 결정 5 — 결제 confirm 트랜잭션에서 예약 정원과 엔티티를 함께 확정

**선택**: 유료 비회원 예약 생성은 결제 prepare에서 고객·슬롯·인원·금액을 확정하고, confirm의
`BookingFulfiller` 트랜잭션에서 `SlotCapacitySupport.reserveCapacity(slotId, participantCount)`와 예약 저장을 함께 수행한다.

**이유**: ADR-0003 준수. `booked_count` 증가와 Booking 생성이 별도 트랜잭션이면 실패 시 정원 또는 booking row만 남을 수 있다.

**구현**: `SlotCapacitySupport`는 `MANDATORY` 전파 속성으로 호출자 트랜잭션 참여를 강제한다.
과거 직접 게스트 예약 생성 API는 제거했고, 운영자 수기 예약은 별도 관리자 유스케이스가 같은 정원 경계를 사용한다.

---

## 결정 6 — GlobalExceptionHandler에 DataIntegrityViolationException 핸들러 추가

**선택**: 활성 회원/게스트 소유자 제약과 `(slot_id, active_owner_phone_hmac)` UNIQUE 제약 위반만 409 `DUPLICATE_BOOKING`으로 반환한다.

**이유**: TOCTOU 경쟁 조건에서 애플리케이션 수준 중복 체크를 통과해도 DB UNIQUE 제약이 최후 방어선 역할을 해야 한다. 취소·완료·결석 예약은 UNIQUE 대상에서 제외해 취소 후 동일 슬롯 재예약을 허용한다.

**트레이드오프**: 예외 변환 계층이 Hibernate 제약 이름을 확인하므로 알려진 예약 제약 이름을 마이그레이션과 함께 유지해야 한다. 다른 FK/CHECK/UNIQUE 위반은 400 `INVALID_INPUT`으로 처리한다.

---

## 새 오류 코드

| 코드 | HTTP | 발생 상황 |
|------|------|-----------|
| `DUPLICATE_BOOKING` | 409 | 동일 전화번호 + 동일 슬롯 중복 예약 |
| `SLOT_NOT_AVAILABLE` | 409 | 비활성화된 슬롯 예약 시도 |
| `PHONE_VERIFICATION_FAILED` | 400 | 인증 코드 불일치 또는 만료 |
