package com.personal.happygallery.adapter.out.external.resilience;

import com.personal.happygallery.application.common.port.out.DispatchAdmission;
import io.github.resilience4j.circuitbreaker.CircuitBreaker;
import io.github.resilience4j.timelimiter.TimeLimiter;
import io.micrometer.core.instrument.simple.SimpleMeterRegistry;
import java.time.Duration;
import java.util.List;
import java.util.concurrent.CompletableFuture;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.Executors;
import java.util.concurrent.RejectedExecutionException;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicInteger;
import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;
import org.springframework.boot.task.ThreadPoolTaskExecutorBuilder;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;
import static org.awaitility.Awaitility.await;

class DispatchBackpressureTest {

    private final SimpleMeterRegistry metrics = new SimpleMeterRegistry();
    private final BoundedExecutorFactory factory = new BoundedExecutorFactory(
            new ThreadPoolTaskExecutorBuilder(), metrics, task -> () -> task.run());
    private final BoundedExecutorFactory.BoundedThreadPoolTaskExecutor executor = executor("test");
    private final CountDownLatch release = new CountDownLatch(1);

    @AfterEach
    void tearDown() {
        release.countDown();
        executor.shutdown();
        metrics.close();
    }

    @DisplayName("선점한 대기 슬롯은 다른 요청이 빼앗지 못하고 작업 시작 전까지 유지된다")
    @Test
    void reservationProtectsQueueCapacityFromOtherRequests() throws Exception {
        CountDownLatch started = new CountDownLatch(1);
        executor.execute(() -> {
            started.countDown();
            awaitRelease();
        });
        assertThat(started.await(2, TimeUnit.SECONDS)).isTrue();

        CompletableFuture<Integer> queued;
        try (var permit = executor.tryAcquire().orElseThrow()) {
            CompletableFuture.runAsync(() -> assertThatThrownBy(() -> executor.submit(() -> 0))
                    .isInstanceOf(RejectedExecutionException.class)).get(2, TimeUnit.SECONDS);
            queued = CompletableFuture.supplyAsync(() -> 42, executor);
        }

        assertThat(executor.getQueueSize()).isEqualTo(1);
        assertThat(executor.tryAcquire()).isEmpty();
        assertThat(metrics.counter("test.rejected").count()).isEqualTo(1);
        assertThat(metrics.counter("test.deferred").count()).isEqualTo(1);

        release.countDown();
        assertThat(queued.get(2, TimeUnit.SECONDS)).isEqualTo(42);
        try (var permit = executor.tryAcquire().orElseThrow()) {
            assertThat(executor.submit(() -> 43).get(2, TimeUnit.SECONDS)).isEqualTo(43);
        }
    }

    @DisplayName("fallback 채널이 포화면 다른 채널의 예약도 반납하고 여유가 생기면 다시 확보한다")
    @Test
    void compositeRollsBackPartialReservation() {
        var sms = executor("sms");
        DispatchAdmission admission = DispatchAdmission.allOf(List.of(executor, sms));
        try {
            try (var occupied = sms.tryAcquire().orElseThrow()) {
                assertThat(admission.tryAcquire()).isEmpty();
                try (var returned = executor.tryAcquire().orElseThrow()) {
                    assertThat(returned).isNotNull();
                }
            }
            try (var permit = admission.tryAcquire().orElseThrow()) {
                assertThat(executor.tryAcquire()).isEmpty();
                assertThat(sms.tryAcquire()).isEmpty();
            }
            try (var reused = admission.tryAcquire().orElseThrow()) {
                assertThat(reused).isNotNull();
            }
        } finally {
            sms.shutdown();
        }
    }

    @DisplayName("DB 선점 전에 예외가 발생해도 사용하지 않은 슬롯을 반납한다")
    @Test
    void releasesUnusedReservationAfterException() {
        assertThatThrownBy(() -> {
            try (var permit = executor.tryAcquire().orElseThrow()) {
                throw new IllegalStateException("DB 선점 실패");
            }
        }).isInstanceOf(IllegalStateException.class);
        try (var permit = executor.tryAcquire().orElseThrow()) {
            assertThat(permit).isNotNull();
        }
    }

    @DisplayName("여러 디스패처가 동시에 선점해도 예약 수가 대기열 용량을 넘지 않는다")
    @Test
    void concurrentReservationsStayBounded() throws Exception {
        CountDownLatch attempted = new CountDownLatch(8);
        AtomicInteger admitted = new AtomicInteger();
        try (var callers = Executors.newFixedThreadPool(8)) {
            try {
                for (int index = 0; index < 8; index++) {
                    callers.submit(() -> {
                        try (var permit = executor.tryAcquire().orElse(null)) {
                            if (permit != null) {
                                admitted.incrementAndGet();
                            }
                            attempted.countDown();
                            awaitRelease();
                        }
                    });
                }
                assertThat(attempted.await(2, TimeUnit.SECONDS)).isTrue();
                assertThat(admitted.get()).isEqualTo(1);
            } finally {
                release.countDown();
            }
        }
        try (var permit = executor.tryAcquire().orElseThrow()) {
            assertThat(permit).isNotNull();
        }
    }

    @DisplayName("호출자가 timeout돼도 실행 중 작업과 취소된 대기 작업은 큐 한도를 우회하지 못한다")
    @Test
    void timeoutDoesNotFreeCapacityOfQueuedOrRunningTasks() throws Exception {
        CountDownLatch started = new CountDownLatch(1);
        AtomicInteger calls = new AtomicInteger();
        ResilientExternalCall call = new ResilientExternalCall(
                CircuitBreaker.ofDefaults("timeout"),
                TimeLimiter.of(Duration.ofMillis(100)), executor, Duration.ofMillis(100));
        String first = call.execute("첫 호출", () -> {
            calls.incrementAndGet();
            started.countDown();
            awaitRelease();
            return "완료";
        }, (failure, cause) -> failure.name());
        assertThat(started.await(2, TimeUnit.SECONDS)).isTrue();
        assertThat(first).isEqualTo("TIMEOUT");

        try (var permit = executor.tryAcquire().orElseThrow()) {
            String queued = call.execute("대기 호출", () -> {
                calls.incrementAndGet();
                return "완료";
            }, (failure, cause) -> failure.name());
            assertThat(queued).isEqualTo("TIMEOUT");
        }
        assertThat(executor.tryAcquire()).isEmpty();
        assertThat(executor.getQueueSize()).isEqualTo(1);
        assertThat(calls.get()).isEqualTo(1);

        release.countDown();
        await().atMost(Duration.ofSeconds(2)).untilAsserted(() -> {
            assertThat(executor.getActiveCount()).isZero();
            assertThat(executor.getQueueSize()).isZero();
        });
        try (var permit = executor.tryAcquire().orElseThrow()) {
            assertThat(permit).isNotNull();
        }
    }

    private BoundedExecutorFactory.BoundedThreadPoolTaskExecutor executor(String name) {
        var result = (BoundedExecutorFactory.BoundedThreadPoolTaskExecutor) factory.create(
                1, 1, name + "-", name + ".rejected", "거절 횟수");
        result.initialize();
        return result;
    }

    private void awaitRelease() {
        try {
            if (!release.await(5, TimeUnit.SECONDS)) {
                throw new IllegalStateException("테스트 작업 해제 시간 초과");
            }
        } catch (InterruptedException e) {
            Thread.currentThread().interrupt();
        }
    }
}
