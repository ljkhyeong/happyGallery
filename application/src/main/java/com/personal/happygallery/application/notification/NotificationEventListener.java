package com.personal.happygallery.application.notification;

import com.personal.happygallery.domain.notification.NotificationRequestedEvent;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.context.event.EventListener;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.scheduling.annotation.Async;
import org.springframework.stereotype.Component;
import org.springframework.transaction.event.TransactionPhase;
import org.springframework.transaction.event.TransactionalEventListener;

@Component
class NotificationEventListener {

    private static final Logger log = LoggerFactory.getLogger(NotificationEventListener.class);

    private final boolean backgroundEnabled;
    private final NotificationOutboxService outboxService;
    private final NotificationOutboxDispatcher outboxDispatcher;

    NotificationEventListener(NotificationOutboxService outboxService,
                              NotificationOutboxDispatcher outboxDispatcher,
                              @Value("${app.background.enabled:true}") boolean backgroundEnabled) {
        this.backgroundEnabled = backgroundEnabled;
        this.outboxService = outboxService;
        this.outboxDispatcher = outboxDispatcher;
    }

    @EventListener
    public void handle(NotificationRequestedEvent event) {
        outboxService.enqueue(event);
    }

    @Async("notificationExecutor")
    @TransactionalEventListener(phase = TransactionPhase.AFTER_COMMIT, fallbackExecution = true)
    public void dispatchAfterCommit(NotificationOutboxEnqueuedEvent event) {
        if (!backgroundEnabled) {
            return; // API는 outbox 저장까지만 담당한다. Worker가 주기적으로 회수한다.
        }
        try {
            outboxDispatcher.dispatchPending();
        } catch (Exception e) {
            log.warn("[알림 outbox] 비동기 dispatch 실패 [type={}]",
                    e.getClass().getSimpleName(), e);
        }
    }
}

record NotificationOutboxEnqueuedEvent() {}
