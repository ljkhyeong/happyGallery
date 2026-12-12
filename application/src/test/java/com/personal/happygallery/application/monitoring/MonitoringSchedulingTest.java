package com.personal.happygallery.application.monitoring;

import static org.assertj.core.api.Assertions.assertThat;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.verifyNoInteractions;
import static org.mockito.Mockito.when;

import com.personal.happygallery.application.batch.ScheduledExecutionGuardAspect;
import com.personal.happygallery.application.batch.port.out.BatchExecutionLeasePort;
import com.personal.happygallery.application.booking.port.out.BookingCancellationTaskBacklogSummary;
import com.personal.happygallery.application.booking.port.out.BookingCancellationTaskPort;
import com.personal.happygallery.application.media.port.out.ImageMediaStoragePort;
import com.personal.happygallery.application.notification.port.out.NotificationOutboxPort;
import com.personal.happygallery.application.order.port.out.OrderApprovalBacklogSummary;
import com.personal.happygallery.application.order.port.out.OrderReaderPort;
import com.personal.happygallery.application.order.port.out.SmartStoreOrderActionBacklogSummary;
import com.personal.happygallery.application.order.port.out.SmartStoreOrderActionHistoryPort;
import com.personal.happygallery.application.payment.port.out.PaymentAttemptBacklogSummary;
import com.personal.happygallery.application.payment.port.out.PaymentAttemptReaderPort;
import com.personal.happygallery.application.payment.port.out.RefundPort;
import io.micrometer.core.instrument.simple.SimpleMeterRegistry;
import java.time.Clock;
import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;
import org.springframework.aop.aspectj.annotation.AspectJProxyFactory;

class MonitoringSchedulingTest {

    @Test
    @DisplayName("배포 보호가 활성화돼도 인스턴스의 여섯 backlog 스냅샷을 갱신한다")
    void refreshesBacklogWithoutDeploymentLease() {
        var leases = mock(BatchExecutionLeasePort.class);
        var refundPort = mock(RefundPort.class);
        var outboxPort = mock(NotificationOutboxPort.class);
        var paymentReader = mock(PaymentAttemptReaderPort.class);
        var orderReader = mock(OrderReaderPort.class);
        var cancellationPort = mock(BookingCancellationTaskPort.class);
        var smartStorePort = mock(SmartStoreOrderActionHistoryPort.class);
        when(paymentReader.summarizeReconciliationRequiredBacklog())
                .thenReturn(new PaymentAttemptBacklogSummary(0, null));
        when(orderReader.summarizePendingApprovalBacklog())
                .thenReturn(new OrderApprovalBacklogSummary(0, null));
        when(cancellationPort.summarizePendingBacklog())
                .thenReturn(new BookingCancellationTaskBacklogSummary(0, null));
        when(smartStorePort.summarizeUnresolvedBacklog(any()))
                .thenReturn(new SmartStoreOrderActionBacklogSummary(0, null));

        var registry = new SimpleMeterRegistry();
        try {
            var target = new OperationalBacklogMetrics(refundPort, outboxPort, paymentReader,
                    orderReader, cancellationPort, smartStorePort, registry, Clock.systemUTC());

            guarded(target, leases).refresh();

            verify(paymentReader).summarizeReconciliationRequiredBacklog();
            verify(orderReader).summarizePendingApprovalBacklog();
            verify(cancellationPort).summarizePendingBacklog();
            verify(smartStorePort).summarizeUnresolvedBacklog(any());
            verify(refundPort).summarizeUnresolvedBacklog();
            verify(outboxPort).summarizeUnresolvedBacklog();
            assertThat(registry.get("happygallery.operational.backlog.refresh.failures")
                    .counters()).allSatisfy(counter -> assertThat(counter.count()).isZero());
        } finally {
            registry.close();
        }
        verifyNoInteractions(leases);
    }

    @Test
    @DisplayName("배포 보호가 활성화돼도 인스턴스의 이미지 저장소 용량을 갱신한다")
    void refreshesMediaUsageWithoutDeploymentLease() {
        var leases = mock(BatchExecutionLeasePort.class);
        var storage = mock(ImageMediaStoragePort.class);
        var metrics = mock(AppMetrics.class);
        when(storage.usedBytes()).thenReturn(1024L);

        guarded(new MediaStorageUsageMonitor(storage, metrics), leases).refresh();

        verify(metrics).recordMediaStorageUsage(1024L);
        verifyNoInteractions(leases);
    }

    private <T> T guarded(T target, BatchExecutionLeasePort leases) {
        var factory = new AspectJProxyFactory(target);
        factory.addAspect(new ScheduledExecutionGuardAspect(leases, true));
        return factory.getProxy();
    }
}
