package com.personal.happygallery.bootstrap.config;

import com.personal.happygallery.application.common.port.out.DispatchAdmission;
import java.util.List;
import org.springframework.beans.factory.annotation.Qualifier;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;
import org.springframework.context.annotation.Profile;
import org.springframework.scheduling.concurrent.ThreadPoolTaskExecutor;

@Configuration(proxyBeanMethods = false)
public class DispatchAdmissionConfig {

    @Bean
    DispatchAdmission refundDispatchAdmission(
            @Qualifier("paymentTimeoutExecutor") ThreadPoolTaskExecutor executor) {
        return ((DispatchAdmission) executor)::tryAcquire;
    }

    @Bean
    @Profile("prod")
    DispatchAdmission notificationDispatchAdmission(
            @Qualifier("alimtalkNotificationTimeoutExecutor") ThreadPoolTaskExecutor alimtalk,
            @Qualifier("smsNotificationTimeoutExecutor") ThreadPoolTaskExecutor sms) {
        return DispatchAdmission.allOf(List.of((DispatchAdmission) alimtalk, (DispatchAdmission) sms));
    }

    @Bean(name = "notificationDispatchAdmission")
    @Profile("!prod")
    DispatchAdmission stubNotificationDispatchAdmission() {
        return DispatchAdmission.unlimited();
    }
}
