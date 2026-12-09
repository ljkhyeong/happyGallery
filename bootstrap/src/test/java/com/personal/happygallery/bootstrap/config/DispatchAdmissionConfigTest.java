package com.personal.happygallery.bootstrap.config;

import com.personal.happygallery.adapter.out.external.resilience.BoundedExecutorFactory;
import com.personal.happygallery.application.common.port.out.DispatchAdmission;
import io.micrometer.core.instrument.simple.SimpleMeterRegistry;
import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;
import org.springframework.boot.task.ThreadPoolTaskExecutorBuilder;
import org.springframework.boot.test.context.runner.ApplicationContextRunner;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;
import org.springframework.context.annotation.Profile;
import org.springframework.scheduling.concurrent.ThreadPoolTaskExecutor;

import static org.assertj.core.api.Assertions.assertThat;

class DispatchAdmissionConfigTest {

    private final ApplicationContextRunner contextRunner = new ApplicationContextRunner()
            .withUserConfiguration(DispatchAdmissionConfig.class, ExecutorsConfig.class);

    @Test
    @DisplayName("운영의 알림은 두 채널을 함께 예약하고 환불은 결제 실행기의 용량을 공유한다")
    void productionUsesExternalExecutorCapacity() {
        contextRunner.withInitializer(context -> context.getEnvironment().setActiveProfiles("prod"))
                .run(context -> {
                    assertThat(context).hasNotFailed();
                    DispatchAdmission notifications = context.getBean(
                            "notificationDispatchAdmission", DispatchAdmission.class);
                    DispatchAdmission refunds = context.getBean("refundDispatchAdmission", DispatchAdmission.class);
                    try (var permit = notifications.tryAcquire().orElseThrow()) {
                        assertThat(context.getBean("alimtalkNotificationTimeoutExecutor", DispatchAdmission.class)
                                .tryAcquire()).isEmpty();
                        assertThat(context.getBean("smsNotificationTimeoutExecutor", DispatchAdmission.class)
                                .tryAcquire()).isEmpty();
                        try (var refundPermit = refunds.tryAcquire().orElseThrow()) {
                            assertThat(context.getBean("paymentTimeoutExecutor", DispatchAdmission.class)
                                    .tryAcquire()).isEmpty();
                        }
                    }
                });
    }

    @Test
    @DisplayName("개발 환경은 외부 알림 실행기 없이도 알림을 처리하고 환불 용량 제한은 유지한다")
    void developmentDoesNotRequireProductionNotificationExecutors() {
        contextRunner.run(context -> {
            assertThat(context).hasNotFailed().doesNotHaveBean("alimtalkNotificationTimeoutExecutor");
            DispatchAdmission notifications = context.getBean("notificationDispatchAdmission", DispatchAdmission.class);
            try (var permit = notifications.tryAcquire().orElseThrow()) {
                assertThat(permit).isNotNull();
            }
            DispatchAdmission refunds = context.getBean("refundDispatchAdmission", DispatchAdmission.class);
            try (var permit = refunds.tryAcquire().orElseThrow()) {
                assertThat(refunds.tryAcquire()).isEmpty();
            }
        });
    }

    @Configuration(proxyBeanMethods = false)
    static class ExecutorsConfig {

        @Bean
        SimpleMeterRegistry meterRegistry() {
            return new SimpleMeterRegistry();
        }

        @Bean
        BoundedExecutorFactory executorFactory(SimpleMeterRegistry meterRegistry) {
            return new BoundedExecutorFactory(new ThreadPoolTaskExecutorBuilder(), meterRegistry, task -> task);
        }

        @Bean
        ThreadPoolTaskExecutor paymentTimeoutExecutor(BoundedExecutorFactory factory) {
            return factory.create(1, 1, "payment-", "payment.rejected", "결제 거절 횟수");
        }

        @Bean
        @Profile("prod")
        ThreadPoolTaskExecutor alimtalkNotificationTimeoutExecutor(BoundedExecutorFactory factory) {
            return factory.create(1, 1, "alimtalk-", "alimtalk.rejected", "알림 거절 횟수");
        }

        @Bean
        @Profile("prod")
        ThreadPoolTaskExecutor smsNotificationTimeoutExecutor(BoundedExecutorFactory factory) {
            return factory.create(1, 1, "sms-", "sms.rejected", "SMS 거절 횟수");
        }
    }
}
