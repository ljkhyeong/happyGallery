package com.personal.happygallery.application.notification;

import com.personal.happygallery.application.common.port.out.DispatchAdmission;
import java.util.Optional;
import java.util.concurrent.atomic.AtomicBoolean;
import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;

import static org.assertj.core.api.Assertions.assertThat;
import static org.mockito.ArgumentMatchers.anyInt;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.verifyNoInteractions;
import static org.mockito.Mockito.when;

class NotificationOutboxDispatcherTest {

    @DisplayName("발송 용량이 없으면 DB를 선점하거나 실패를 기록하지 않고 다음 실행에서 재개한다")
    @Test
    void defersBeforeClaimAndResumesWhenCapacityReturns() {
        var transactions = mock(NotificationOutboxTransactionService.class);
        var notifications = mock(NotificationService.class);
        AtomicBoolean available = new AtomicBoolean();
        AtomicBoolean reserved = new AtomicBoolean();
        DispatchAdmission admission = () -> available.get()
                ? Optional.of(() -> reserved.set(false))
                : Optional.empty();
        var dispatcher = new NotificationOutboxDispatcher(transactions, notifications, () -> {
            var permit = admission.tryAcquire();
            reserved.set(permit.isPresent());
            return permit;
        });

        var deferred = dispatcher.dispatchPending();

        assertThat(deferred.failureCount()).isZero();
        verifyNoInteractions(transactions, notifications);

        available.set(true);
        when(transactions.reserveNextDispatchable(anyInt())).thenAnswer(invocation -> {
            assertThat(reserved.get()).isTrue();
            return Optional.empty();
        });
        assertThat(dispatcher.dispatchPending().failureCount()).isZero();
        verify(transactions).reserveNextDispatchable(anyInt());
        assertThat(reserved.get()).isFalse();
    }
}
