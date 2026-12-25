package com.personal.happygallery.domain.time;

import java.time.Duration;
import java.util.concurrent.ThreadLocalRandom;

/** 첫 실패는 30~60초, 이후에는 상한을 두 배씩 늘려 재시도 시점을 분산한다. */
public final class RetryDelay {
    private RetryDelay() {}

    public static Duration afterFailure(int previousFailures) {
        long ceiling = Math.min(1800L, 60L << Math.clamp(previousFailures, 0, 5));
        return Duration.ofSeconds(ThreadLocalRandom.current().nextLong(ceiling / 2, ceiling + 1));
    }
}
