package com.personal.happygallery.application.payment;

import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.verifyNoInteractions;

import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;

class RefundExecutionRoleTest {
    @Test
    @DisplayName("API의 환불 요청은 Worker 복구 배치가 회수하도록 직접 실행하지 않는다")
    void apiDoesNotDispatch() {
        var dispatcher = mock(RefundDispatcher.class);
        new RefundExecutionEventListener(dispatcher, false)
                .executeAfterCommit(new RefundExecutionRequestedEvent(42L, "refund"));
        verifyNoInteractions(dispatcher);
    }

    @Test
    @DisplayName("합본 또는 Worker 역할은 커밋 후 환불을 실행한다")
    void backgroundRoleDispatches() {
        var dispatcher = mock(RefundDispatcher.class);
        new RefundExecutionEventListener(dispatcher, true)
                .executeAfterCommit(new RefundExecutionRequestedEvent(42L, "refund"));
        verify(dispatcher).dispatch(42L, "refund");
    }
}
