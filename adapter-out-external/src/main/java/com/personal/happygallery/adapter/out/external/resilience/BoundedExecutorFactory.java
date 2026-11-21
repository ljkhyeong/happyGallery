package com.personal.happygallery.adapter.out.external.resilience;

import com.personal.happygallery.application.common.port.out.DispatchAdmission;
import io.micrometer.core.instrument.Counter;
import io.micrometer.core.instrument.MeterRegistry;
import java.time.Duration;
import java.util.Optional;
import java.util.concurrent.Callable;
import java.util.concurrent.ArrayBlockingQueue;
import java.util.concurrent.BlockingQueue;
import java.util.concurrent.RejectedExecutionHandler;
import java.util.concurrent.Future;
import java.util.concurrent.FutureTask;
import java.util.concurrent.Semaphore;
import java.util.concurrent.ThreadPoolExecutor;
import java.util.concurrent.atomic.AtomicBoolean;
import org.springframework.beans.factory.annotation.Qualifier;
import org.springframework.boot.task.ThreadPoolTaskExecutorBuilder;
import org.springframework.core.task.TaskDecorator;
import org.springframework.scheduling.concurrent.ThreadPoolTaskExecutor;
import org.springframework.stereotype.Component;

@Component
public final class BoundedExecutorFactory {

    /*
     * executor.* standard meters are intentionally owned by Spring Boot's task executor binder.
     * This factory only owns the application-specific rejection counters.
     */

    private static final Duration SHUTDOWN_TIMEOUT = Duration.ofSeconds(2);

    private final ThreadPoolTaskExecutorBuilder builder;
    private final MeterRegistry meterRegistry;
    private final TaskDecorator taskDecorator;

    public BoundedExecutorFactory(
            ThreadPoolTaskExecutorBuilder builder,
            MeterRegistry meterRegistry,
            @Qualifier("asyncContextTaskDecorator") TaskDecorator taskDecorator) {
        this.builder = builder;
        this.meterRegistry = meterRegistry;
        this.taskDecorator = taskDecorator;
    }

    public ThreadPoolTaskExecutor create(int poolSize,
                                         int queueCapacity,
                                         String threadNamePrefix,
                                         String rejectedMetricName,
                                         String rejectedMetricDescription) {
        Counter rejectedCounter = Counter.builder(rejectedMetricName)
                .description(rejectedMetricDescription)
                .register(meterRegistry);
        RejectedExecutionHandler abortPolicy = new ThreadPoolExecutor.AbortPolicy();
        RejectedExecutionHandler countingAbortPolicy = (task, executor) -> {
            rejectedCounter.increment();
            abortPolicy.rejectedExecution(task, executor);
        };

        BoundedThreadPoolTaskExecutor executor = builder
                .corePoolSize(poolSize)
                .maxPoolSize(poolSize)
                .queueCapacity(queueCapacity)
                .threadNamePrefix(threadNamePrefix)
                .taskDecorator(taskDecorator)
                .awaitTermination(true)
                .awaitTerminationPeriod(SHUTDOWN_TIMEOUT)
                .additionalCustomizers(taskExecutor -> {
                    taskExecutor.setDaemon(true);
                    taskExecutor.setRejectedExecutionHandler(countingAbortPolicy);
                })
                .build(BoundedThreadPoolTaskExecutor.class);
        executor.deferredCounter = Counter.builder(rejectedMetricName.replace(".rejected", ".deferred"))
                .description("DB 작업 선점 전 외부 호출 용량 부족으로 처리를 미룬 횟수")
                .register(meterRegistry);
        return executor;
    }

    public static final class BoundedThreadPoolTaskExecutor extends ThreadPoolTaskExecutor
            implements DispatchAdmission {

        private final ThreadLocal<Reservation> currentReservation = new ThreadLocal<>();
        private Semaphore submissionSlots;
        private Counter deferredCounter;

        @Override
        protected BlockingQueue<Runnable> createQueue(int queueCapacity) {
            submissionSlots = new Semaphore(queueCapacity);
            return new ArrayBlockingQueue<>(queueCapacity);
        }

        @Override
        public Optional<Permit> tryAcquire() {
            if (getThreadPoolExecutor().isShutdown() || !submissionSlots.tryAcquire()) {
                deferredCounter.increment();
                return Optional.empty();
            }
            Reservation previous = currentReservation.get();
            Reservation reserved = new Reservation();
            currentReservation.set(reserved);
            AtomicBoolean closed = new AtomicBoolean();
            return Optional.of(() -> {
                if (closed.compareAndSet(false, true)) {
                    if (previous == null) {
                        currentReservation.remove();
                    } else {
                        currentReservation.set(previous);
                    }
                    if (!reserved.submitted) {
                        reserved.release();
                    }
                }
            });
        }

        @Override
        public Future<?> submit(Runnable task) {
            FutureTask<Void> future = new FutureTask<>(task, null);
            execute(future);
            return future;
        }

        @Override
        public <T> Future<T> submit(Callable<T> task) {
            FutureTask<T> future = new FutureTask<>(task);
            execute(future);
            return future;
        }

        @Override
        public void execute(Runnable task) {
            Reservation reserved = currentReservation.get();
            if (reserved == null || reserved.submitted) {
                if (!submissionSlots.tryAcquire()) {
                    getThreadPoolExecutor().getRejectedExecutionHandler()
                            .rejectedExecution(task, getThreadPoolExecutor());
                    return;
                }
                reserved = new Reservation();
            }
            Reservation submitted = reserved;
            submitted.submitted = true;
            try {
                super.execute(() -> {
                    // 대기 슬롯은 실행 스레드로 인계할 때 반환한다. timeout 후에도 실행 스레드는
                    // 실제 호출이 끝날 때까지 점유되므로 대기·실행 작업의 총량은 제한된다.
                    submitted.release();
                    task.run();
                });
            } catch (RuntimeException | Error e) {
                submitted.release();
                throw e;
            }
        }

        private final class Reservation {
            private final AtomicBoolean released = new AtomicBoolean();
            private boolean submitted;

            private void release() {
                if (released.compareAndSet(false, true)) {
                    submissionSlots.release();
                }
            }
        }

        @Override
        public void shutdown() {
            super.shutdown();
            ThreadPoolExecutor executor = getThreadPoolExecutor();
            if (!executor.isTerminated()) {
                executor.shutdownNow();
            }
        }
    }
}
