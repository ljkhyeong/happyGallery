package com.personal.happygallery.bootstrap.config;

import static org.assertj.core.api.Assertions.assertThat;
import static org.mockito.Mockito.mock;

import java.util.Map;
import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;
import org.springframework.context.annotation.AnnotationConfigApplicationContext;
import org.springframework.core.env.MapPropertySource;

class BackgroundSchedulingConfigTest {
    private static final String[] SCHEDULERS = {
            "com.personal.happygallery.application.batch.BatchScheduler",
            "com.personal.happygallery.application.notification.NotificationOutboxScheduler",
            "com.personal.happygallery.application.product.RestockAlertScheduler"
    };

    @Test
    @DisplayName("API 역할은 업무 스케줄러를 등록하지 않는다")
    void apiDoesNotRegisterBusinessSchedulers() throws Exception {
        verifySchedulers(Map.of("app.background.enabled", "false"), 0);
    }

    @Test
    @DisplayName("Worker 역할은 모든 업무 스케줄러를 등록한다")
    void workerRegistersBusinessSchedulers() throws Exception {
        verifySchedulers(Map.of("app.background.enabled", "true"), 1);
    }

    @Test
    @DisplayName("미전환 환경은 기존 합본 실행을 유지한다")
    void defaultsToCombinedExecution() throws Exception {
        verifySchedulers(Map.of(), 1);
    }

    private void verifySchedulers(Map<String, Object> properties, int expected) throws Exception {
        for (String name : SCHEDULERS) {
            Class<?> scheduler = Class.forName(name);
            try (var context = new AnnotationConfigApplicationContext()) {
                context.getEnvironment().getPropertySources().addFirst(new MapPropertySource("role", properties));
                for (Class<?> dependency : scheduler.getDeclaredConstructors()[0].getParameterTypes()) {
                    registerMock(context, dependency);
                }
                context.register(scheduler);
                context.refresh();
                assertThat(context.getBeansOfType(scheduler)).hasSize(expected);
            }
        }
    }

    private <T> void registerMock(AnnotationConfigApplicationContext context, Class<T> type) {
        context.registerBean(type, () -> mock(type));
    }
}
