package com.personal.happygallery.application.payment;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.scheduling.annotation.Async;
import org.springframework.stereotype.Component;
import org.springframework.transaction.event.TransactionPhase;
import org.springframework.transaction.event.TransactionalEventListener;

@Component
class RefundExecutionEventListener {

    private static final Logger log = LoggerFactory.getLogger(RefundExecutionEventListener.class);

    private final boolean backgroundEnabled;
    private final RefundDispatcher refundDispatcher;

    RefundExecutionEventListener(RefundDispatcher refundDispatcher,
                                 @Value("${app.background.enabled:true}") boolean backgroundEnabled) {
        this.backgroundEnabled = backgroundEnabled;
        this.refundDispatcher = refundDispatcher;
    }

    @Async("refundExecutor")
    @TransactionalEventListener(phase = TransactionPhase.AFTER_COMMIT)
    public void executeAfterCommit(RefundExecutionRequestedEvent event) {
        if (!backgroundEnabled) {
            return; // DB에 저장한 환불 요청은 Worker의 복구 배치가 회수한다.
        }
        try {
            refundDispatcher.dispatch(event.refundId(), event.target());
        } catch (Exception e) {
            log.error("환불 비동기 실행 실패 [refundId={} type={}]",
                    event.refundId(), e.getClass().getSimpleName(), e);
        }
    }
}

record RefundExecutionRequestedEvent(Long refundId, String target) {}
