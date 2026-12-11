-- V1과 기존 앱은 아래 DB 기본값 컬럼을 UTC로 생성했다. 업무·명시 저장 시각은 이미 서울 시각이다.
-- 앱을 중지한 상태에서 적용하고, V2 적용 뒤에는 이전 이미지로 단독 rollback하지 않는다.
SET SESSION time_zone = '+09:00';
START TRANSACTION;

UPDATE `admin_user` SET `created_at` = DATE_ADD(`created_at`, INTERVAL 9 HOUR);
UPDATE `booking_calendar_settings` SET `updated_at` = DATE_ADD(`updated_at`, INTERVAL 9 HOUR);
UPDATE `booking_cancellation_tasks` SET `created_at` = DATE_ADD(`created_at`, INTERVAL 9 HOUR);
UPDATE `booking_day_overrides` SET `created_at` = DATE_ADD(`created_at`, INTERVAL 9 HOUR), `updated_at` = DATE_ADD(`updated_at`, INTERVAL 9 HOUR);
UPDATE `booking_history` SET `created_at` = DATE_ADD(`created_at`, INTERVAL 9 HOUR);
UPDATE `booking_time_blocks` SET `created_at` = DATE_ADD(`created_at`, INTERVAL 9 HOUR);
UPDATE `booking_vacancy_alerts` SET `created_at` = DATE_ADD(`created_at`, INTERVAL 9 HOUR), `updated_at` = DATE_ADD(`updated_at`, INTERVAL 9 HOUR);
UPDATE `bookings` SET `created_at` = DATE_ADD(`created_at`, INTERVAL 9 HOUR);
UPDATE `classes` SET `created_at` = DATE_ADD(`created_at`, INTERVAL 9 HOUR);
UPDATE `email_verifications` SET `created_at` = DATE_ADD(`created_at`, INTERVAL 9 HOUR);
UPDATE `events` SET `created_at` = DATE_ADD(`created_at`, INTERVAL 9 HOUR);
UPDATE `guests` SET `created_at` = DATE_ADD(`created_at`, INTERVAL 9 HOUR);
UPDATE `inquiry` SET `created_at` = DATE_ADD(`created_at`, INTERVAL 9 HOUR);
UPDATE `inventory` SET `updated_at` = DATE_ADD(`updated_at`, INTERVAL 9 HOUR);
UPDATE `notices` SET `created_at` = DATE_ADD(`created_at`, INTERVAL 9 HOUR);
UPDATE `notification_outbox` SET `created_at` = DATE_ADD(`created_at`, INTERVAL 9 HOUR);
UPDATE `order_approvals` SET `decided_at` = DATE_ADD(`decided_at`, INTERVAL 9 HOUR);
UPDATE `order_claims` SET `created_at` = DATE_ADD(`created_at`, INTERVAL 9 HOUR), `updated_at` = DATE_ADD(`updated_at`, INTERVAL 9 HOUR);
UPDATE `orders` SET `created_at` = DATE_ADD(`created_at`, INTERVAL 9 HOUR);
UPDATE `pass_ledger` SET `created_at` = DATE_ADD(`created_at`, INTERVAL 9 HOUR);
UPDATE `payment_attempt` SET `created_at` = DATE_ADD(`created_at`, INTERVAL 9 HOUR);
UPDATE `payment_settlements` SET `created_at` = DATE_ADD(`created_at`, INTERVAL 9 HOUR), `updated_at` = DATE_ADD(`updated_at`, INTERVAL 9 HOUR);
UPDATE `phone_verifications` SET `created_at` = DATE_ADD(`created_at`, INTERVAL 9 HOUR);
UPDATE `product_option_groups` SET `created_at` = DATE_ADD(`created_at`, INTERVAL 9 HOUR), `updated_at` = DATE_ADD(`updated_at`, INTERVAL 9 HOUR);
UPDATE `product_option_values` SET `created_at` = DATE_ADD(`created_at`, INTERVAL 9 HOUR), `updated_at` = DATE_ADD(`updated_at`, INTERVAL 9 HOUR);
UPDATE `product_qna` SET `created_at` = DATE_ADD(`created_at`, INTERVAL 9 HOUR);
UPDATE `product_variants` SET `created_at` = DATE_ADD(`created_at`, INTERVAL 9 HOUR), `updated_at` = DATE_ADD(`updated_at`, INTERVAL 9 HOUR);
UPDATE `products` SET `created_at` = DATE_ADD(`created_at`, INTERVAL 9 HOUR);
UPDATE `refunds` SET `created_at` = DATE_ADD(`created_at`, INTERVAL 9 HOUR), `updated_at` = DATE_ADD(`updated_at`, INTERVAL 9 HOUR);
UPDATE `reward_ledger` SET `created_at` = DATE_ADD(`created_at`, INTERVAL 9 HOUR);
UPDATE `reward_lots` SET `created_at` = DATE_ADD(`created_at`, INTERVAL 9 HOUR);
UPDATE `reward_reservations` SET `created_at` = DATE_ADD(`created_at`, INTERVAL 9 HOUR);
UPDATE `smartstore_order_sync_state` SET `updated_at` = DATE_ADD(`updated_at`, INTERVAL 9 HOUR);
UPDATE `smartstore_product_orders` SET `created_at` = DATE_ADD(`created_at`, INTERVAL 9 HOUR), `updated_at` = DATE_ADD(`updated_at`, INTERVAL 9 HOUR);
UPDATE `smartstore_settlement_entries` SET `created_at` = DATE_ADD(`created_at`, INTERVAL 9 HOUR), `updated_at` = DATE_ADD(`updated_at`, INTERVAL 9 HOUR);
UPDATE `smartstore_stock_mappings` SET `created_at` = DATE_ADD(`created_at`, INTERVAL 9 HOUR), `updated_at` = DATE_ADD(`updated_at`, INTERVAL 9 HOUR);
UPDATE `smartstore_stock_syncs` SET `created_at` = DATE_ADD(`created_at`, INTERVAL 9 HOUR), `updated_at` = DATE_ADD(`updated_at`, INTERVAL 9 HOUR);
UPDATE `user_social_accounts` SET `created_at` = DATE_ADD(`created_at`, INTERVAL 9 HOUR);
UPDATE `users` SET `created_at` = DATE_ADD(`created_at`, INTERVAL 9 HOUR);

-- 공방 정보는 최초 DB 기본값만 UTC이고, 수정(version > 0) 시각은 앱이 서울 시각으로 기록했다.
UPDATE `workshop_profiles` SET `updated_at` = DATE_ADD(`updated_at`, INTERVAL 9 HOUR) WHERE `version` = 0;

COMMIT;
