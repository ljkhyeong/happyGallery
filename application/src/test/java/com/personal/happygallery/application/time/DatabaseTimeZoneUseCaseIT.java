package com.personal.happygallery.application.time;

import com.personal.happygallery.bootstrap.config.FlywayTimeZoneCallback;
import com.personal.happygallery.support.UseCaseIT;
import org.flywaydb.core.Flyway;
import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.jdbc.core.JdbcTemplate;

import static org.assertj.core.api.Assertions.assertThat;

@UseCaseIT
class DatabaseTimeZoneUseCaseIT {

    @Autowired Flyway flyway;
    @Autowired JdbcTemplate jdbc;

    @Test
    @DisplayName("실제 앱은 시간대 callback을 등록하고 서울 DB 연결과 올바른 초기 동기화 시각을 사용한다")
    void applicationContext_usesSeoulDatabaseAndBaselineCallback() {
        assertThat(flyway.getConfiguration().getCallbacks())
                .anyMatch(callback -> callback instanceof FlywayTimeZoneCallback);
        assertThat(jdbc.queryForObject("SELECT @@session.time_zone", String.class))
                .isIn("+09:00", "Asia/Seoul");
        assertThat(jdbc.queryForObject(
                "SELECT TIMESTAMPDIFF(HOUR, UTC_TIMESTAMP(), NOW())", Integer.class))
                .isEqualTo(9);
        assertThat(jdbc.queryForObject("""
                SELECT ABS(TIMESTAMPDIFF(SECOND, last_changed_from, NOW()))
                FROM smartstore_order_sync_state WHERE id = 1
                """, Long.class))
                .isLessThan(3600);
    }
}
