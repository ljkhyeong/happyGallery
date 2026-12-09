package com.personal.happygallery.application.notification;

import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.verifyNoInteractions;

import com.personal.happygallery.domain.notification.NotificationRequestedEvent;
import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;

class NotificationExecutionRoleTest {
    @Test
    @DisplayName("API도 알림 요청을 outbox에 저장하고 직접 발송은 하지 않는다")
    void apiPersistsOutboxWithoutDispatch() {
        var service = mock(NotificationOutboxService.class);
        var dispatcher = mock(NotificationOutboxDispatcher.class);
        var listener = new NotificationEventListener(service, dispatcher, false);
        var event = new NotificationRequestedEvent.ForUser(1L, null, null, 42L, "test-key");
        listener.handle(event);
        listener.dispatchAfterCommit(new NotificationOutboxEnqueuedEvent());
        verify(service).enqueue(event);
        verifyNoInteractions(dispatcher);
    }

    @Test
    @DisplayName("합본 또는 Worker 역할은 커밋 후 즉시 알림 발송을 시도한다")
    void backgroundRoleDispatches() {
        var dispatcher = mock(NotificationOutboxDispatcher.class);
        var listener = new NotificationEventListener(mock(NotificationOutboxService.class), dispatcher, true);
        listener.dispatchAfterCommit(new NotificationOutboxEnqueuedEvent());
        verify(dispatcher).dispatchPending();
    }
}
