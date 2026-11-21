package com.personal.happygallery.application.notification;

import com.personal.happygallery.application.common.port.out.DispatchAdmission;
import com.personal.happygallery.application.customer.GuestPersonalDataProtector;
import com.personal.happygallery.application.customer.port.out.GuestReaderPort;
import com.personal.happygallery.application.customer.port.out.UserReaderPort;
import com.personal.happygallery.application.notification.port.out.NotificationLogStorePort;
import com.personal.happygallery.application.notification.port.out.NotificationSendOutcome;
import com.personal.happygallery.application.notification.port.out.NotificationSendResult;
import com.personal.happygallery.application.notification.port.out.NotificationSenderPort;
import com.personal.happygallery.application.monitoring.AppMetrics;
import com.personal.happygallery.domain.booking.Guest;
import com.personal.happygallery.domain.notification.NotificationChannel;
import com.personal.happygallery.domain.notification.NotificationEventType;
import com.personal.happygallery.domain.notification.NotificationLog;
import com.personal.happygallery.domain.notification.NotificationLogStatus;
import com.personal.happygallery.domain.notification.NotificationRecipientType;
import com.personal.happygallery.domain.time.Clocks;
import com.personal.happygallery.domain.user.User;
import java.time.Clock;
import java.time.Instant;
import java.time.LocalDateTime;
import java.util.List;
import java.util.Optional;
import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.ValueSource;
import org.mockito.ArgumentCaptor;

import static org.assertj.core.api.SoftAssertions.assertSoftly;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.anyInt;
import static org.mockito.ArgumentMatchers.anyLong;
import static org.mockito.ArgumentMatchers.anyString;
import static org.mockito.Mockito.inOrder;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.never;
import static org.mockito.Mockito.times;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.verifyNoInteractions;
import static org.mockito.Mockito.when;

class NotificationServiceTest {

    private static final String IDEMPOTENCY_KEY = "notification-key";
    private static final Clock CLOCK = Clock.fixed(
            Instant.parse("2026-06-27T00:00:00Z"),
            Clocks.SEOUL
    );

    @DisplayName("첫 알림 채널이 성공하면 성공 로그를 남기고 다음 채널은 시도하지 않는다")
    @Test
    void deliver_firstChannelSucceeds_savesSuccessLogAndStopsFallback() {
        NotificationSenderPort kakaoSender = mock(NotificationSenderPort.class);
        NotificationSenderPort smsSender = mock(NotificationSenderPort.class);
        NotificationLogStorePort logStore = mock(NotificationLogStorePort.class);
        GuestReaderPort guestReader = mock(GuestReaderPort.class);
        UserReaderPort userReader = mock(UserReaderPort.class);
        NotificationService service = service(List.of(kakaoSender, smsSender), logStore, guestReader, userReader);
        when(userReader.findById(10L)).thenReturn(Optional.of(member()));
        when(kakaoSender.send(
                IDEMPOTENCY_KEY, "01012345678", "회원", NotificationEventType.BOOKING_CONFIRMED))
                .thenReturn(NotificationSendOutcome.immediate(NotificationSendResult.SUCCESS));
        when(kakaoSender.channel()).thenReturn(NotificationChannel.KAKAO);

        NotificationSendResult result = service.deliver(
                NotificationRecipientType.USER,
                null,
                10L,
                NotificationEventType.BOOKING_CONFIRMED,
                IDEMPOTENCY_KEY,
                null).result();

        ArgumentCaptor<NotificationLog> captor = ArgumentCaptor.forClass(NotificationLog.class);
        verify(kakaoSender).send(
                IDEMPOTENCY_KEY, "01012345678", "회원", NotificationEventType.BOOKING_CONFIRMED);
        verify(logStore).save(captor.capture());
        verifyNoInteractions(smsSender);
        assertSoftly(softly -> {
            NotificationLog saved = captor.getValue();
            softly.assertThat(result).isEqualTo(NotificationSendResult.SUCCESS);
            softly.assertThat(saved.getGuestId()).isNull();
            softly.assertThat(saved.getUserId()).isEqualTo(10L);
            softly.assertThat(saved.getChannel()).isEqualTo(NotificationChannel.KAKAO);
            softly.assertThat(saved.getEventType()).isEqualTo(NotificationEventType.BOOKING_CONFIRMED);
            softly.assertThat(saved.getStatus()).isEqualTo(NotificationLogStatus.SUCCESS);
            softly.assertThat(saved.getFailReason()).isNull();
            softly.assertThat(saved.getSentAt()).isEqualTo(LocalDateTime.of(2026, 6, 27, 9, 0));
        });
    }

    @DisplayName("첫 알림 채널이 영구 거절되어도 실패 로그를 남기고 다음 채널을 시도한다")
    @Test
    void deliver_firstChannelFails_fallsBackAndSavesEachResult() {
        NotificationSenderPort kakaoSender = mock(NotificationSenderPort.class);
        NotificationSenderPort smsSender = mock(NotificationSenderPort.class);
        NotificationLogStorePort logStore = mock(NotificationLogStorePort.class);
        GuestReaderPort guestReader = mock(GuestReaderPort.class);
        UserReaderPort userReader = mock(UserReaderPort.class);
        GuestPersonalDataProtector protector = mock(GuestPersonalDataProtector.class);
        NotificationService service = service(
                List.of(kakaoSender, smsSender), logStore, guestReader, userReader, protector);
        Guest guest = new Guest("name-enc", "name-hmac", "phone-enc", "phone-hmac");
        when(guestReader.findById(20L)).thenReturn(Optional.of(guest));
        when(protector.decryptPhone(guest)).thenReturn("01087654321");
        when(protector.decryptName(guest)).thenReturn("게스트");
        when(kakaoSender.send(IDEMPOTENCY_KEY, "01087654321", "게스트", NotificationEventType.REMINDER_D1))
                .thenReturn(NotificationSendOutcome.immediate(NotificationSendResult.PERMANENT_FAILURE));
        when(kakaoSender.channel()).thenReturn(NotificationChannel.KAKAO);
        when(smsSender.send(IDEMPOTENCY_KEY, "01087654321", "게스트", NotificationEventType.REMINDER_D1))
                .thenReturn(NotificationSendOutcome.immediate(NotificationSendResult.SUCCESS));
        when(smsSender.channel()).thenReturn(NotificationChannel.SMS);

        NotificationSendResult result = service.deliver(
                NotificationRecipientType.GUEST,
                20L,
                null,
                NotificationEventType.REMINDER_D1,
                IDEMPOTENCY_KEY,
                null).result();

        var senderOrder = inOrder(kakaoSender, smsSender);
        senderOrder.verify(kakaoSender).send(
                IDEMPOTENCY_KEY, "01087654321", "게스트", NotificationEventType.REMINDER_D1);
        senderOrder.verify(smsSender).send(
                IDEMPOTENCY_KEY, "01087654321", "게스트", NotificationEventType.REMINDER_D1);
        ArgumentCaptor<NotificationLog> captor = ArgumentCaptor.forClass(NotificationLog.class);
        verify(logStore, times(2)).save(captor.capture());
        assertSoftly(softly -> {
            NotificationLog kakaoLog = captor.getAllValues().getFirst();
            NotificationLog smsLog = captor.getAllValues().get(1);
            softly.assertThat(result).isEqualTo(NotificationSendResult.SUCCESS);
            softly.assertThat(kakaoLog.getGuestId()).isEqualTo(20L);
            softly.assertThat(kakaoLog.getUserId()).isNull();
            softly.assertThat(kakaoLog.getChannel()).isEqualTo(NotificationChannel.KAKAO);
            softly.assertThat(kakaoLog.getEventType()).isEqualTo(NotificationEventType.REMINDER_D1);
            softly.assertThat(kakaoLog.getStatus()).isEqualTo(NotificationLogStatus.FAILED);
            softly.assertThat(kakaoLog.getFailReason()).isEqualTo("PERMANENT_FAILURE");
            softly.assertThat(kakaoLog.getSentAt()).isEqualTo(LocalDateTime.of(2026, 6, 27, 9, 0));
            softly.assertThat(smsLog.getGuestId()).isEqualTo(20L);
            softly.assertThat(smsLog.getUserId()).isNull();
            softly.assertThat(smsLog.getChannel()).isEqualTo(NotificationChannel.SMS);
            softly.assertThat(smsLog.getEventType()).isEqualTo(NotificationEventType.REMINDER_D1);
            softly.assertThat(smsLog.getStatus()).isEqualTo(NotificationLogStatus.SUCCESS);
            softly.assertThat(smsLog.getFailReason()).isNull();
            softly.assertThat(smsLog.getSentAt()).isEqualTo(LocalDateTime.of(2026, 6, 27, 9, 0));
        });
    }

    @DisplayName("알림 발송 예외나 결과 불명 응답은 다음 채널을 호출하지 않는다")
    @ParameterizedTest
    @ValueSource(booleans = {true, false})
    void deliver_unknownDelivery_stopsFallback(boolean throwsException) {
        NotificationSenderPort sender = mock(NotificationSenderPort.class);
        NotificationSenderPort fallbackSender = mock(NotificationSenderPort.class);
        NotificationLogStorePort logStore = mock(NotificationLogStorePort.class);
        GuestReaderPort guestReader = mock(GuestReaderPort.class);
        UserReaderPort userReader = mock(UserReaderPort.class);
        NotificationService service = service(
                List.of(sender, fallbackSender), logStore, guestReader, userReader);
        when(userReader.findById(10L)).thenReturn(Optional.of(member()));
        when(sender.channel()).thenReturn(NotificationChannel.SMS);
        var response = when(sender.send(IDEMPOTENCY_KEY, "01012345678", "회원",
                NotificationEventType.BOOKING_CONFIRMED));
        if (throwsException) {
            response.thenThrow(new IllegalStateException("phone=01012345678 recipient=회원"));
        } else {
            response.thenReturn(NotificationSendOutcome.immediate(NotificationSendResult.DELIVERY_UNKNOWN));
        }

        NotificationSendResult result = service.deliver(
                NotificationRecipientType.USER,
                null,
                10L,
                NotificationEventType.BOOKING_CONFIRMED,
                IDEMPOTENCY_KEY,
                null).result();

        ArgumentCaptor<NotificationLog> captor = ArgumentCaptor.forClass(NotificationLog.class);
        verify(logStore).save(captor.capture());
        verifyNoInteractions(fallbackSender);
        assertSoftly(softly -> {
            NotificationLog saved = captor.getValue();
            softly.assertThat(result).isEqualTo(NotificationSendResult.DELIVERY_UNKNOWN);
            softly.assertThat(saved.getStatus()).isEqualTo(NotificationLogStatus.FAILED);
            softly.assertThat(saved.getFailReason())
                    .isEqualTo(throwsException ? "DELIVERY_EXCEPTION" : "DELIVERY_UNKNOWN");
        });
    }

    @DisplayName("회원 수신자를 찾지 못하면 SYSTEM 실패 로그를 남기고 실제 채널 발송은 시도하지 않는다")
    @Test
    void deliver_userNotFound_savesSystemFailureLog() {
        NotificationSenderPort sender = mock(NotificationSenderPort.class);
        NotificationLogStorePort logStore = mock(NotificationLogStorePort.class);
        GuestReaderPort guestReader = mock(GuestReaderPort.class);
        UserReaderPort userReader = mock(UserReaderPort.class);
        NotificationService service = service(List.of(sender), logStore, guestReader, userReader);
        when(userReader.findById(10L)).thenReturn(Optional.empty());

        NotificationSendResult result = service.deliver(
                NotificationRecipientType.USER,
                null,
                10L,
                NotificationEventType.PASS_EXPIRY_SOON,
                IDEMPOTENCY_KEY,
                null).result();

        ArgumentCaptor<NotificationLog> captor = ArgumentCaptor.forClass(NotificationLog.class);
        verify(logStore).save(captor.capture());
        verifyNoInteractions(sender);
        assertSoftly(softly -> {
            NotificationLog saved = captor.getValue();
            softly.assertThat(result).isEqualTo(NotificationSendResult.PERMANENT_FAILURE);
            softly.assertThat(saved.getUserId()).isEqualTo(10L);
            softly.assertThat(saved.getGuestId()).isNull();
            softly.assertThat(saved.getChannel()).isEqualTo(NotificationChannel.SYSTEM);
            softly.assertThat(saved.getEventType()).isEqualTo(NotificationEventType.PASS_EXPIRY_SOON);
            softly.assertThat(saved.getStatus()).isEqualTo(NotificationLogStatus.FAILED);
            softly.assertThat(saved.getFailReason()).isEqualTo("RECIPIENT_NOT_FOUND");
            softly.assertThat(saved.getSentAt()).isEqualTo(LocalDateTime.of(2026, 6, 27, 9, 0));
        });
    }

    @DisplayName("게스트 수신자를 찾지 못하면 SYSTEM 실패 로그를 남기고 실제 채널 발송은 시도하지 않는다")
    @Test
    void deliver_guestNotFound_savesSystemFailureLog() {
        NotificationSenderPort sender = mock(NotificationSenderPort.class);
        NotificationLogStorePort logStore = mock(NotificationLogStorePort.class);
        GuestReaderPort guestReader = mock(GuestReaderPort.class);
        UserReaderPort userReader = mock(UserReaderPort.class);
        NotificationService service = service(List.of(sender), logStore, guestReader, userReader);
        when(guestReader.findById(20L)).thenReturn(Optional.empty());

        NotificationSendResult result = service.deliver(
                NotificationRecipientType.GUEST,
                20L,
                null,
                NotificationEventType.REMINDER_D1,
                IDEMPOTENCY_KEY,
                null).result();

        ArgumentCaptor<NotificationLog> captor = ArgumentCaptor.forClass(NotificationLog.class);
        verify(logStore).save(captor.capture());
        verifyNoInteractions(sender);
        assertSoftly(softly -> {
            NotificationLog saved = captor.getValue();
            softly.assertThat(result).isEqualTo(NotificationSendResult.PERMANENT_FAILURE);
            softly.assertThat(saved.getGuestId()).isEqualTo(20L);
            softly.assertThat(saved.getUserId()).isNull();
            softly.assertThat(saved.getChannel()).isEqualTo(NotificationChannel.SYSTEM);
            softly.assertThat(saved.getEventType()).isEqualTo(NotificationEventType.REMINDER_D1);
            softly.assertThat(saved.getStatus()).isEqualTo(NotificationLogStatus.FAILED);
            softly.assertThat(saved.getFailReason()).isEqualTo("RECIPIENT_NOT_FOUND");
            softly.assertThat(saved.getSentAt()).isEqualTo(LocalDateTime.of(2026, 6, 27, 9, 0));
        });
    }

    @DisplayName("모든 채널의 영구 실패는 outbox 재시도 없이 최종 실패로 기록한다")
    @Test
    void dispatchPending_permanentFailure_marksFinalFailure() {
        NotificationOutboxTransactionService transactionService =
                mock(NotificationOutboxTransactionService.class);
        NotificationService notificationService = mock(NotificationService.class);
        NotificationOutboxDispatcher dispatcher =
                newDispatcher(transactionService, notificationService);
        var reservation = new NotificationOutboxReservation(99L, "processing-token");
        var delivery = new NotificationOutboxDeliveryRequest(
                NotificationRecipientType.USER,
                null,
                10L,
                NotificationEventType.BOOKING_CONFIRMED,
                IDEMPOTENCY_KEY);
        when(transactionService.reserveNextDispatchable(1))
                .thenReturn(Optional.of(reservation), Optional.empty());
        when(transactionService.prepareDelivery(99L, "processing-token"))
                .thenReturn(NotificationOutboxDeliveryPreparation.ready(delivery));
        when(notificationService.deliver(
                NotificationRecipientType.USER,
                null,
                10L,
                NotificationEventType.BOOKING_CONFIRMED,
                IDEMPOTENCY_KEY,
                null))
                .thenReturn(NotificationDeliveryAttempt.immediate(
                        NotificationSendResult.PERMANENT_FAILURE));
        when(transactionService.markPermanentFailure(
                99L, "processing-token", "PERMANENT_DELIVERY_FAILURE"))
                .thenReturn(true);

        var result = dispatcher.dispatchPending();

        verify(transactionService).markPermanentFailure(
                99L, "processing-token", "PERMANENT_DELIVERY_FAILURE");
        verify(transactionService, times(2)).reserveNextDispatchable(1);
        verify(transactionService, never()).markDeliveryFailed(
                anyLong(), anyString(), anyString(), anyInt());
        assertSoftly(softly -> {
            softly.assertThat(result.successCount()).isZero();
            softly.assertThat(result.failureCount()).isOne();
        });
    }

    @DisplayName("발송 결과를 확인할 수 없으면 자동 재시도 없이 운영 확인 대상으로 남긴다")
    @Test
    void dispatchPending_deliveryUnknown_marksFinalFailure() {
        NotificationOutboxTransactionService transactionService =
                mock(NotificationOutboxTransactionService.class);
        NotificationService notificationService = mock(NotificationService.class);
        NotificationOutboxDispatcher dispatcher =
                newDispatcher(transactionService, notificationService);
        var reservation = new NotificationOutboxReservation(99L, "processing-token");
        when(transactionService.reserveNextDispatchable(1))
                .thenReturn(Optional.of(reservation), Optional.empty());
        when(transactionService.prepareDelivery(99L, "processing-token")).thenReturn(
                NotificationOutboxDeliveryPreparation.ready(new NotificationOutboxDeliveryRequest(
                        NotificationRecipientType.USER,
                        null,
                        10L,
                        NotificationEventType.BOOKING_CONFIRMED,
                        IDEMPOTENCY_KEY)));
        when(notificationService.deliver(
                NotificationRecipientType.USER,
                null,
                10L,
                NotificationEventType.BOOKING_CONFIRMED,
                IDEMPOTENCY_KEY,
                null))
                .thenReturn(NotificationDeliveryAttempt.immediate(
                        NotificationSendResult.DELIVERY_UNKNOWN));
        when(transactionService.markPermanentFailure(
                99L, "processing-token", "DELIVERY_RESULT_UNKNOWN"))
                .thenReturn(true);

        var result = dispatcher.dispatchPending();

        verify(transactionService).markPermanentFailure(
                99L, "processing-token", "DELIVERY_RESULT_UNKNOWN");
        verify(transactionService, never()).markDeliveryFailed(
                anyLong(), anyString(), anyString(), anyInt());
        assertSoftly(softly -> {
            softly.assertThat(result.successCount()).isZero();
            softly.assertThat(result.failureCount()).isOne();
        });
    }

    @DisplayName("외부 발송 성공 후 감사 로그 저장이 실패해도 outbox를 재발송하지 않고 경고와 함께 완료한다")
    @Test
    void dispatchPending_deliverySucceedsButAuditFails_marksSentWithoutFallback() {
        NotificationSenderPort kakaoSender = mock(NotificationSenderPort.class);
        NotificationSenderPort smsSender = mock(NotificationSenderPort.class);
        NotificationLogStorePort logStore = mock(NotificationLogStorePort.class);
        GuestReaderPort guestReader = mock(GuestReaderPort.class);
        UserReaderPort userReader = mock(UserReaderPort.class);
        AppMetrics metrics = mock(AppMetrics.class);
        NotificationOutboxTransactionService transactionService =
                mock(NotificationOutboxTransactionService.class);
        NotificationService service = new NotificationService(
                List.of(kakaoSender, smsSender),
                logStore,
                guestReader,
                userReader,
                mock(GuestPersonalDataProtector.class),
                metrics,
                CLOCK);
        NotificationOutboxDispatcher dispatcher =
                newDispatcher(transactionService, service);
        User user = new User("audit@example.com", "hash", "회원", "01012345678");
        var reservation = new NotificationOutboxReservation(99L, "processing-token");
        when(transactionService.reserveNextDispatchable(1))
                .thenReturn(Optional.of(reservation), Optional.empty());
        when(transactionService.prepareDelivery(99L, "processing-token")).thenReturn(
                NotificationOutboxDeliveryPreparation.ready(new NotificationOutboxDeliveryRequest(
                        NotificationRecipientType.USER,
                        null,
                        10L,
                        NotificationEventType.BOOKING_CONFIRMED,
                        IDEMPOTENCY_KEY)));
        when(userReader.findById(10L)).thenReturn(Optional.of(user));
        when(kakaoSender.channel()).thenReturn(NotificationChannel.KAKAO);
        when(kakaoSender.send(IDEMPOTENCY_KEY, "01012345678", "회원", NotificationEventType.BOOKING_CONFIRMED))
                .thenReturn(NotificationSendOutcome.immediate(NotificationSendResult.SUCCESS));
        when(transactionService.markSentWithAuditFailure(
                99L, "processing-token", "AUDIT_LOG_PERSISTENCE_FAILED"))
                .thenReturn(true);
        when(logStore.save(any(NotificationLog.class)))
                .thenThrow(new IllegalStateException("database unavailable"));

        var result = dispatcher.dispatchPending();

        verify(transactionService).markSentWithAuditFailure(
                99L, "processing-token", "AUDIT_LOG_PERSISTENCE_FAILED");
        verify(transactionService, never()).markDeliveryFailed(
                anyLong(), anyString(), anyString(), anyInt());
        verifyNoInteractions(smsSender);
        verify(metrics).incrementNotificationLogPersistenceFailure();
        assertSoftly(softly -> {
            softly.assertThat(result.successCount()).isOne();
            softly.assertThat(result.failureCount()).isZero();
        });
    }

    @DisplayName("발송 결과 불명과 감사 로그 실패가 겹치면 재발송 없이 두 사유를 함께 기록한다")
    @Test
    void dispatchPending_deliveryUnknownAndAuditFails_marksFinalFailure() {
        NotificationSenderPort sender = mock(NotificationSenderPort.class);
        NotificationLogStorePort logStore = mock(NotificationLogStorePort.class);
        UserReaderPort userReader = mock(UserReaderPort.class);
        NotificationOutboxTransactionService transactionService =
                mock(NotificationOutboxTransactionService.class);
        NotificationService service = new NotificationService(
                List.of(sender),
                logStore,
                mock(GuestReaderPort.class),
                userReader,
                mock(GuestPersonalDataProtector.class),
                mock(AppMetrics.class),
                CLOCK);
        NotificationOutboxDispatcher dispatcher =
                newDispatcher(transactionService, service);
        User user = new User("unknown-audit@example.com", "hash", "회원", "01012345678");
        var reservation = new NotificationOutboxReservation(99L, "processing-token");
        when(transactionService.reserveNextDispatchable(1))
                .thenReturn(Optional.of(reservation), Optional.empty());
        when(transactionService.prepareDelivery(99L, "processing-token")).thenReturn(
                NotificationOutboxDeliveryPreparation.ready(new NotificationOutboxDeliveryRequest(
                        NotificationRecipientType.USER,
                        null,
                        10L,
                        NotificationEventType.BOOKING_CONFIRMED,
                        IDEMPOTENCY_KEY)));
        when(userReader.findById(10L)).thenReturn(Optional.of(user));
        when(sender.channel()).thenReturn(NotificationChannel.SMS);
        when(sender.send(
                IDEMPOTENCY_KEY, "01012345678", "회원", NotificationEventType.BOOKING_CONFIRMED))
                .thenReturn(NotificationSendOutcome.immediate(NotificationSendResult.DELIVERY_UNKNOWN));
        when(logStore.save(any(NotificationLog.class)))
                .thenThrow(new IllegalStateException("database unavailable"));
        when(transactionService.markPermanentFailure(
                99L,
                "processing-token",
                "DELIVERY_RESULT_UNKNOWN:AUDIT_LOG_PERSISTENCE_FAILED"))
                .thenReturn(true);

        var result = dispatcher.dispatchPending();

        verify(transactionService).markPermanentFailure(
                99L,
                "processing-token",
                "DELIVERY_RESULT_UNKNOWN:AUDIT_LOG_PERSISTENCE_FAILED");
        verify(transactionService, never()).markDeliveryFailed(
                anyLong(), anyString(), anyString(), anyInt());
        assertSoftly(softly -> {
            softly.assertThat(result.successCount()).isZero();
            softly.assertThat(result.failureCount()).isOne();
        });
    }

    private static NotificationOutboxDispatcher newDispatcher(
            NotificationOutboxTransactionService transactionService,
            NotificationService notificationService) {
        return new NotificationOutboxDispatcher(transactionService, notificationService, DispatchAdmission.unlimited());
    }

    private static NotificationService service(List<NotificationSenderPort> senders,
                                               NotificationLogStorePort logStore,
                                               GuestReaderPort guestReader,
                                               UserReaderPort userReader) {
        return service(senders, logStore, guestReader, userReader, mock(GuestPersonalDataProtector.class));
    }

    private static NotificationService service(List<NotificationSenderPort> senders,
                                               NotificationLogStorePort logStore,
                                               GuestReaderPort guestReader,
                                               UserReaderPort userReader,
                                               GuestPersonalDataProtector protector) {
        return new NotificationService(
                senders,
                logStore,
                guestReader,
                userReader,
                protector,
                mock(AppMetrics.class),
                CLOCK
        );
    }

    private static User member() {
        return new User("member@example.com", "hash", "회원", "01012345678");
    }
}
