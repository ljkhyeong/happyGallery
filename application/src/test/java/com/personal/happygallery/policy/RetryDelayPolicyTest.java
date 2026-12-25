package com.personal.happygallery.policy;

import com.personal.happygallery.domain.time.RetryDelay;
import java.time.Duration;
import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Tag;
import org.junit.jupiter.api.Test;

import static org.assertj.core.api.Assertions.assertThat;

@Tag("policy")
class RetryDelayPolicyTest {
    @Test
    @DisplayName("초기 실패는 1분 이내 재시도하고 연속 장애에도 최대 30분을 넘지 않는다")
    void boundedDelay() {
        assertThat(RetryDelay.afterFailure(0)).isBetween(Duration.ofSeconds(30), Duration.ofMinutes(1));
        assertThat(RetryDelay.afterFailure(2)).isBetween(Duration.ofMinutes(2), Duration.ofMinutes(4));
        assertThat(RetryDelay.afterFailure(Integer.MAX_VALUE))
                .isBetween(Duration.ofMinutes(15), Duration.ofMinutes(30));
    }
}
