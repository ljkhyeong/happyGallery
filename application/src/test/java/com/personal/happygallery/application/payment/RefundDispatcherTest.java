package com.personal.happygallery.application.payment;

import com.personal.happygallery.application.common.port.out.DispatchAdmission;
import com.personal.happygallery.application.payment.RefundTransactionService.RefundCall;
import com.personal.happygallery.application.payment.port.out.PaymentPort;
import com.personal.happygallery.application.payment.port.out.RefundPort;
import com.personal.happygallery.application.payment.port.out.RefundResult;
import com.personal.happygallery.domain.booking.Refund;
import com.personal.happygallery.domain.payment.RefundStatus;
import java.time.Clock;
import java.time.Instant;
import java.time.LocalDateTime;
import java.time.ZoneOffset;
import java.util.List;
import java.util.Optional;
import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;

import static org.assertj.core.api.Assertions.assertThat;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.anyLong;
import static org.mockito.ArgumentMatchers.anyInt;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.never;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.verifyNoInteractions;
import static org.mockito.Mockito.when;

class RefundDispatcherTest {

    @DisplayName("용량이 없으면 환불 선점과 복구 시도 횟수를 변경하지 않고 현재 요청을 유지한다")
    @Test
    void saturationDefersBeforeClaimOrRecoveryAttempt() {
        PaymentPort paymentPort = mock(PaymentPort.class);
        RefundTransactionService transactions = mock(RefundTransactionService.class);
        Refund pending = mock(Refund.class);
        when(transactions.getRefund(7L)).thenReturn(pending);
        RefundDispatcher dispatcher = new RefundDispatcher(paymentPort, transactions, Optional::empty);

        assertThat(dispatcher.dispatch(7L, "환불 요청")).isSameAs(pending);
        assertThat(dispatcher.dispatchRecovery(7L, "환불 복구")).isEmpty();

        verify(transactions, never()).claimRefundCall(anyLong());
        verify(transactions, never()).claimRefundCallForRecovery(anyLong());
        verifyNoInteractions(paymentPort);
    }

    @DisplayName("포화로 미룬 환불은 복구 배치에서 실패로 집계하지 않는다")
    @Test
    void recoveryDoesNotCountDeferredRefundAsFailure() {
        var refundPort = mock(RefundPort.class);
        RefundDispatcher dispatcher = mock(RefundDispatcher.class);
        when(refundPort.findRecoverableIds(any(), any(), anyInt()))
                .thenReturn(List.of(7L));
        when(dispatcher.dispatchRecovery(7L, "recovery refundId=7")).thenReturn(Optional.empty());

        var result = new DefaultRefundRecoveryService(refundPort, dispatcher, Clock.systemUTC())
                .recoverPendingRefunds();

        assertThat(result.successCount()).isZero();
        assertThat(result.failureCount()).isZero();
    }

    @DisplayName("PG 취소액이 없는 환불은 결제사를 호출하지 않고 로컬 성공 처리한다")
    @Test
    void dispatch_localOnlyRefund_skipsPaymentProvider() {
        PaymentPort paymentPort = mock(PaymentPort.class);
        RefundTransactionService transactionService = mock(RefundTransactionService.class);
        Refund expected = mock(Refund.class);
        RefundCall.LocalOnlyRequired refundCall =
                new RefundCall.LocalOnlyRequired(7L, "processing-token");
        when(transactionService.claimRefundCall(7L)).thenReturn(refundCall);
        when(transactionService.markLocallySucceeded(7L, "processing-token"))
                .thenReturn(expected);

        Refund actual = new RefundDispatcher(paymentPort, transactionService, DispatchAdmission.unlimited())
                .dispatch(7L, "로컬 환불 단위 테스트");

        assertThat(actual).isSameAs(expected);
        verify(paymentPort, never()).refund(
                any(), anyLong(), any());
        verify(transactionService).markLocallySucceeded(7L, "processing-token");
    }

    @DisplayName("PG 구현이 잘못된 성공 결과를 만들면 성공 저장 대신 상태 확인 대상으로 격리한다")
    @Test
    void dispatch_malformedSuccessResult_requiresReconciliation() {
        PaymentPort paymentPort = mock(PaymentPort.class);
        RefundTransactionService transactionService = mock(RefundTransactionService.class);
        Refund expected = mock(Refund.class);
        RefundCall.CancelRequired refundCall = new RefundCall.CancelRequired(
                7L, "payment-key", 10_000L, "idempotency-key", "processing-token");
        when(transactionService.claimRefundCall(7L)).thenReturn(refundCall);
        when(paymentPort.refund("payment-key", 10_000L, "idempotency-key"))
                .thenAnswer(invocation -> RefundResult.success(" "));
        when(transactionService.markReconciliationRequired(
                7L, "processing-token", "PG 호출 결과를 확인할 수 없습니다."))
                .thenReturn(expected);

        Refund actual = new RefundDispatcher(paymentPort, transactionService, DispatchAdmission.unlimited())
                .dispatch(7L, "단위 테스트");

        assertThat(actual).isSameAs(expected);
        verify(transactionService, never()).markSucceeded(7L, "processing-token", " ");
        verify(transactionService).markReconciliationRequired(
                7L, "processing-token", "PG 호출 결과를 확인할 수 없습니다.");
    }

    @Test
    @DisplayName("기한 밖 수동 재처리는 거래 조회만 허용하며 미환불이어도 자동 재시도를 예약하지 않는다")
    void manualRetryAfterExpiryOnlyLooksUp() {
        Clock clock = Clock.fixed(Instant.parse("2026-12-18T00:00:00Z"), ZoneOffset.UTC);
        LocalDateTime now = LocalDateTime.now(clock);
        Refund refund = Refund.forOrder(1L, 10_000L, "payment-key");
        String first = refund.startProcessing(now.minusDays(16), now.minusDays(17));
        refund.markFailed(first, "실패");
        RefundPort port = mock(RefundPort.class);
        when(port.findByIdForUpdate(7L)).thenReturn(Optional.of(refund));
        var transactions = new RefundTransactionService(port, null, null, null, null, null,
                null, null, null, null, clock);

        transactions.requestManualRetry(7L);
        RefundCall call = transactions.claimRefundCall(7L);
        assertThat(call).isInstanceOf(RefundCall.LookupRequired.class);
        var lookup = (RefundCall.LookupRequired) call;
        assertThat(lookup.idempotencyKey()).isEqualTo(refund.getIdempotencyKey());
        transactions.markRetryable(7L, lookup.processingToken(), "PG 미환불 확인");
        assertThat(refund.getStatus()).isEqualTo(RefundStatus.FAILED);
        assertThat(refund.getNextAttemptAt()).isNull();
    }
}
