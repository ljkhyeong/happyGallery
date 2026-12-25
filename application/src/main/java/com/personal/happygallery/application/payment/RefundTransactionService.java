package com.personal.happygallery.application.payment;

import com.personal.happygallery.application.booking.port.out.BookingReaderPort;
import com.personal.happygallery.application.coupon.port.in.CouponRedemptionUseCase;
import com.personal.happygallery.application.order.port.out.OrderReaderPort;
import com.personal.happygallery.application.order.port.out.OrderClaimPort;
import com.personal.happygallery.application.payment.port.out.RefundPort;
import com.personal.happygallery.application.payment.port.out.PaymentAttemptReaderPort;
import com.personal.happygallery.application.pass.port.out.PassPurchaseReaderPort;
import com.personal.happygallery.application.reward.RewardBenefitService;
import com.personal.happygallery.domain.booking.Refund;
import com.personal.happygallery.domain.error.ErrorCode;
import com.personal.happygallery.domain.error.HappyGalleryException;
import com.personal.happygallery.domain.error.NotFoundException;
import com.personal.happygallery.domain.notification.NotificationAggregateType;
import com.personal.happygallery.domain.notification.NotificationEventType;
import com.personal.happygallery.domain.notification.NotificationRequestedEvent;
import com.personal.happygallery.domain.payment.RefundStatus;
import com.personal.happygallery.domain.time.RetryDelay;
import java.time.Clock;
import java.time.Duration;
import java.time.LocalDateTime;
import org.springframework.context.ApplicationEventPublisher;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Propagation;
import org.springframework.transaction.annotation.Transactional;
import org.springframework.util.StringUtils;

@Service
class RefundTransactionService {

    static final Duration PROCESSING_TIMEOUT = Duration.ofMinutes(1);
    private static final int MAX_FAILURE_REASON_LENGTH = 500;
    private static final String MISSING_PAYMENT_KEY_REASON =
            "paymentKey가 없어 PG 환불을 실행할 수 없습니다.";

    private final RefundPort refundPort;
    private final PaymentAttemptReaderPort paymentAttemptReader;
    private final BookingReaderPort bookingReader;
    private final OrderReaderPort orderReader;
    private final OrderClaimPort orderClaimPort;
    private final PassPurchaseReaderPort passPurchaseReader;
    private final CouponRedemptionUseCase couponRedemptionUseCase;
    private final RewardBenefitService rewardBenefitService;
    private final OrderPaymentBenefitReservationService benefitReservationService;
    private final ApplicationEventPublisher eventPublisher;
    private final Clock clock;

    RefundTransactionService(RefundPort refundPort,
                             PaymentAttemptReaderPort paymentAttemptReader,
                             BookingReaderPort bookingReader,
                             OrderReaderPort orderReader,
                             OrderClaimPort orderClaimPort,
                             PassPurchaseReaderPort passPurchaseReader,
                             CouponRedemptionUseCase couponRedemptionUseCase,
                             RewardBenefitService rewardBenefitService,
                             OrderPaymentBenefitReservationService benefitReservationService,
                             ApplicationEventPublisher eventPublisher,
                             Clock clock) {
        this.refundPort = refundPort;
        this.paymentAttemptReader = paymentAttemptReader;
        this.bookingReader = bookingReader;
        this.orderReader = orderReader;
        this.orderClaimPort = orderClaimPort;
        this.passPurchaseReader = passPurchaseReader;
        this.couponRedemptionUseCase = couponRedemptionUseCase;
        this.rewardBenefitService = rewardBenefitService;
        this.benefitReservationService = benefitReservationService;
        this.eventPublisher = eventPublisher;
        this.clock = clock;
    }

    @Transactional(propagation = Propagation.REQUIRES_NEW)
    public RefundCall claimRefundCall(Long refundId) {
        return claimRefundCall(refundId, false);
    }

    @Transactional(propagation = Propagation.REQUIRES_NEW, readOnly = true)
    public Refund getRefund(Long refundId) {
        return refundPort.findById(refundId).orElseThrow(NotFoundException.supplier("환불"));
    }

    @Transactional(propagation = Propagation.REQUIRES_NEW)
    public RefundCall claimRefundCallForRecovery(Long refundId) {
        return claimRefundCall(refundId, true);
    }

    private RefundCall claimRefundCall(Long refundId, boolean recovery) {
        Refund refund = findRefundForUpdate(refundId);
        RefundStatus statusBeforeClaim = refund.getStatus();
        LocalDateTime now = LocalDateTime.now(clock);
        String processingToken = refund.startProcessing(now, now.minus(PROCESSING_TIMEOUT));
        if (processingToken == null) {
            return new RefundCall.Skipped(refund);
        }
        if (recovery) {
            refund.recordRecoveryAttempt(now);
        }
        if (!refund.requiresPgCancellation()) {
            return new RefundCall.LocalOnlyRequired(refund.getId(), processingToken);
        }
        if (!StringUtils.hasText(refund.getPaymentKey())) {
            refund.markFailed(processingToken, MISSING_PAYMENT_KEY_REASON);
            markPaymentAttemptCompensationFailed(refund, MISSING_PAYMENT_KEY_REASON);
            return new RefundCall.Skipped(refund);
        }
        if (statusBeforeClaim == RefundStatus.RECONCILIATION_REQUIRED
                || statusBeforeClaim == RefundStatus.PROCESSING
                || refund.pgRetryWindowExpired(now)) {
            return new RefundCall.LookupRequired(
                    refund.getId(),
                    refund.getPaymentKey(),
                    refund.getAmount(),
                    refund.getIdempotencyKey(),
                    processingToken);
        }
        return new RefundCall.CancelRequired(
                refund.getId(), refund.getPaymentKey(), refund.getAmount(), refund.getIdempotencyKey(), processingToken);
    }

    @Transactional(propagation = Propagation.REQUIRES_NEW)
    public void requestManualRetry(Long refundId) {
        Refund refund = findRefundForUpdate(refundId);
        try {
            refund.requestRetry(LocalDateTime.now(clock));
        } catch (IllegalStateException e) {
            throw new HappyGalleryException(ErrorCode.INVALID_INPUT,
                    "조치 필요 상태 환불만 재시도 가능합니다. (현재: " + refund.getStatus() + ")");
        }
    }

    @Transactional(propagation = Propagation.REQUIRES_NEW)
    public Refund markSucceeded(Long refundId, String processingToken, String refundTransactionKey) {
        Refund refund = findRefundForUpdate(refundId);
        if (!refund.markSucceeded(processingToken, refundTransactionKey, LocalDateTime.now(clock))) {
            return refund;
        }
        return completeSuccessfulRefund(refund);
    }

    @Transactional(propagation = Propagation.REQUIRES_NEW)
    public Refund markLocallySucceeded(Long refundId, String processingToken) {
        Refund refund = findRefundForUpdate(refundId);
        if (!refund.markLocallySucceeded(processingToken, LocalDateTime.now(clock))) {
            return refund;
        }
        return completeSuccessfulRefund(refund);
    }

    @Transactional(propagation = Propagation.REQUIRES_NEW)
    public Refund markFailed(Long refundId, String processingToken, String reason) {
        Refund refund = findRefundForUpdate(refundId);
        String resolvedReason = failureReason(reason);
        if (refund.markFailed(processingToken, resolvedReason)) {
            markPaymentAttemptCompensationFailed(refund, resolvedReason);
        }
        return refund;
    }

    @Transactional(propagation = Propagation.REQUIRES_NEW)
    public Refund markRetryable(Long refundId, String processingToken, String reason) {
        Refund refund = findRefundForUpdate(refundId);
        LocalDateTime now = LocalDateTime.now(clock);
        if (refund.pgRetryWindowExpired(now)) {
            String expired = "PG 멱등키 안전 기간 경과로 자동 취소 중단. PG 거래 내역 확인 필요";
            if (refund.markFailed(processingToken, expired)) {
                markPaymentAttemptCompensationFailed(refund, expired);
            }
            return refund;
        }
        refund.markRetryable(
                processingToken,
                failureReason(reason),
                now.plus(RetryDelay.afterFailure(refund.getAttemptCount() - 1)));
        return refund;
    }

    @Transactional(propagation = Propagation.REQUIRES_NEW)
    public Refund markReconciliationRequired(Long refundId, String processingToken, String reason) {
        Refund refund = findRefundForUpdate(refundId);
        refund.markReconciliationRequired(
                processingToken,
                failureReason(reason),
                LocalDateTime.now(clock).plus(RetryDelay.afterFailure(refund.getAttemptCount() - 1)));
        return refund;
    }

    private Refund findRefundForUpdate(Long refundId) {
        return refundPort.findByIdForUpdate(refundId)
                .orElseThrow(NotFoundException.supplier("환불"));
    }

    private String failureReason(String reason) {
        String resolved = StringUtils.hasText(reason)
                ? reason
                : "PG 환불 처리 결과를 확인할 수 없습니다.";
        return resolved.length() <= MAX_FAILURE_REASON_LENGTH
                ? resolved
                : resolved.substring(0, MAX_FAILURE_REASON_LENGTH);
    }

    private void markPaymentAttemptCompensated(Refund refund) {
        if (refund.getPaymentAttemptId() == null) {
            return;
        }
        var attempt = paymentAttemptReader.findByIdForUpdate(refund.getPaymentAttemptId())
                .orElseThrow(NotFoundException.supplier("결제 시도"));
        attempt.markCompensated();
        benefitReservationService.release(attempt, LocalDateTime.now(clock));
    }

    private Refund completeSuccessfulRefund(Refund refund) {
        markPaymentAttemptCompensated(refund);
        restoreOrderBenefits(refund);
        markOrderClaimCompleted(refund);
        publishRefundSucceededNotification(refund);
        return refund;
    }

    private void restoreOrderBenefits(Refund refund) {
        if (refund.getOrderId() == null) {
            return;
        }
        var order = orderReader.findByIdForUpdate(refund.getOrderId())
                .orElseThrow(NotFoundException.supplier("주문"));
        LocalDateTime now = LocalDateTime.now(clock);
        if (order.getUserId() != null) {
            rewardBenefitService.restoreUsed(
                    order.getId(),
                    refund.getRewardRestoreAmount(),
                    "reward:restore:refund:" + refund.getId(),
                    now);
            rewardBenefitService.revokeEarned(
                    order.getUserId(),
                    order.getId(),
                    refund.getRewardRevokeAmount(),
                    "reward:revoke:refund:" + refund.getId());
        }
        if (refund.isRestoreCoupon()) {
            couponRedemptionUseCase.restoreAfterFullCancellation(
                    order.getIssuedCouponId(), order.getId(), now);
        }
    }

    private void markOrderClaimCompleted(Refund refund) {
        if (refund.getOrderClaimId() == null) {
            return;
        }
        var claim = orderClaimPort.findByIdForUpdate(refund.getOrderClaimId())
                .orElseThrow(NotFoundException.supplier("주문 클레임"));
        claim.completeRefund(LocalDateTime.now(clock));
    }

    private void markPaymentAttemptCompensationFailed(Refund refund, String reason) {
        if (refund.getPaymentAttemptId() == null) {
            return;
        }
        var attempt = paymentAttemptReader.findByIdForUpdate(refund.getPaymentAttemptId())
                .orElseThrow(NotFoundException.supplier("결제 시도"));
        attempt.markCompensationFailed(reason);
    }

    private void publishRefundSucceededNotification(Refund refund) {
        if (refund.getBookingId() != null) {
            publishBookingRefunded(refund);
        } else if (refund.getOrderId() != null) {
            publishOrderRefunded(refund);
        } else if (refund.getPassPurchaseId() != null) {
            publishPassRefunded(refund);
        }
    }

    private void publishBookingRefunded(Refund refund) {
        bookingReader.findById(refund.getBookingId()).ifPresent(booking -> {
            if (booking.getUserId() != null) {
                eventPublisher.publishEvent(NotificationRequestedEvent.forUser(
                        booking.getUserId(),
                        NotificationEventType.DEPOSIT_REFUNDED,
                        NotificationAggregateType.REFUND,
                        refund.getId()));
            } else {
                eventPublisher.publishEvent(NotificationRequestedEvent.forGuest(
                        booking.getGuest().getId(),
                        NotificationEventType.DEPOSIT_REFUNDED,
                        NotificationAggregateType.REFUND,
                        refund.getId()));
            }
        });
    }

    private void publishOrderRefunded(Refund refund) {
        orderReader.findById(refund.getOrderId()).ifPresent(order -> {
            if (order.getUserId() != null) {
                eventPublisher.publishEvent(NotificationRequestedEvent.forUser(
                        order.getUserId(),
                        NotificationEventType.ORDER_REFUNDED,
                        NotificationAggregateType.REFUND,
                        refund.getId()));
            } else {
                eventPublisher.publishEvent(NotificationRequestedEvent.forGuest(
                        order.getGuestId(),
                        NotificationEventType.ORDER_REFUNDED,
                        NotificationAggregateType.REFUND,
                        refund.getId()));
            }
        });
    }

    private void publishPassRefunded(Refund refund) {
        passPurchaseReader.findById(refund.getPassPurchaseId()).ifPresent(pass ->
                eventPublisher.publishEvent(NotificationRequestedEvent.forUser(
                        pass.getUserId(),
                        NotificationEventType.PASS_REFUNDED,
                        NotificationAggregateType.REFUND,
                        refund.getId())));
    }

    sealed interface RefundCall permits RefundCall.CancelRequired, RefundCall.LookupRequired,
            RefundCall.LocalOnlyRequired, RefundCall.Skipped {

        record CancelRequired(Long refundId,
                              String paymentKey,
                              long amount,
                              String idempotencyKey,
                              String processingToken) implements RefundCall {}

        record LookupRequired(Long refundId,
                              String paymentKey,
                              long amount,
                              String idempotencyKey,
                              String processingToken) implements RefundCall {}

        record LocalOnlyRequired(Long refundId, String processingToken) implements RefundCall {}

        record Skipped(Refund refund) implements RefundCall {}
    }
}
