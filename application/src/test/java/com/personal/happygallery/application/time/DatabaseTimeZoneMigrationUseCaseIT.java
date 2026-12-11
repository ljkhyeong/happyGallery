package com.personal.happygallery.application.time;

import com.personal.happygallery.bootstrap.config.FlywayTimeZoneCallback;
import com.personal.happygallery.support.SharedTestContainers;
import java.sql.Connection;
import java.sql.DriverManager;
import java.sql.SQLException;
import org.flywaydb.core.Flyway;
import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Tag;
import org.junit.jupiter.api.Test;

import static org.assertj.core.api.Assertions.assertThat;

@Tag("usecase")
class DatabaseTimeZoneMigrationUseCaseIT {

    @Test
    @DisplayName("기존 UTC 생성 시각만 서울 시각으로 변환하고 이용권과 수정한 공방 시각은 보존한다")
    void migrateExistingDatabase_preservesBusinessTimes() throws Exception {
        var database = SharedTestContainers.newDatabase();
        flyway(database, "1").migrate();
        try (var connection = connect(database); var statement = connection.createStatement()) {
            statement.execute("SET SESSION time_zone = '+00:00'");
            statement.executeUpdate("""
                    INSERT INTO notices (title, content, created_at)
                    VALUES ('시간대 전환', '이전 생성 시각', '2026-11-19 16:30:00')
                    """);
            statement.executeUpdate("""
                    INSERT INTO users (id, name_enc, name_hmac, created_at)
                    VALUES (1, 'migration-test', REPEAT('a', 64), '2026-11-19 16:30:00')
                    """);
            statement.executeUpdate("""
                    INSERT INTO pass_purchases
                        (user_id, purchased_at, expires_at, plan_code, total_credits, remaining_credits)
                    VALUES (1, '2026-11-20 01:30:00', '2027-02-18 00:00:00', 'REGULAR_CRAFT_4', 4, 4)
                    """);
            statement.executeUpdate("""
                    UPDATE workshop_profiles SET version = 1, updated_at = '2026-11-20 01:30:00' WHERE id = 1
                    """);
        }

        flyway(database, "latest").migrate();

        try (var connection = connect(database)) {
            assertThat(value(connection, "SELECT created_at FROM notices"))
                    .startsWith("2026-11-20 01:30:00");
            assertThat(value(connection, "SELECT created_at FROM users"))
                    .startsWith("2026-11-20 01:30:00");
            assertThat(value(connection, "SELECT purchased_at FROM pass_purchases"))
                    .startsWith("2026-11-20 01:30:00");
            assertThat(value(connection, "SELECT expires_at FROM pass_purchases"))
                    .startsWith("2027-02-18 00:00:00");
            assertThat(value(connection, "SELECT updated_at FROM workshop_profiles"))
                    .startsWith("2026-11-20 01:30:00");
        }
    }

    @Test
    @DisplayName("빈 DB 초기화와 이후 기본 생성 시각은 서울 기준이며 동기화 초기값에 9시간을 중복 적용하지 않는다")
    void migrateFreshDatabase_usesSeoulDefaults() throws Exception {
        var database = SharedTestContainers.newDatabase();
        flyway(database, "latest").migrate();

        try (var connection = connect(database); var statement = connection.createStatement()) {
            statement.executeUpdate("INSERT INTO notices (title, content) VALUES ('새 공지', '서울 시각')");
            assertThat(value(connection, "SELECT @@session.time_zone")).isIn("+09:00", "Asia/Seoul");
            assertThat(value(connection, "SELECT TIMESTAMPDIFF(HOUR, UTC_TIMESTAMP(), NOW())"))
                    .isEqualTo("9");
            assertRecent(connection, "notices", "created_at");
            assertRecent(connection, "workshop_profiles", "updated_at");
            assertRecent(connection, "smartstore_order_sync_state", "last_changed_from");
        }
    }

    private static Flyway flyway(SharedTestContainers.Database database, String target) {
        return Flyway.configure()
                .dataSource(database.jdbcUrl(), database.username(), database.password())
                .locations("classpath:db/migration")
                .callbacks(new FlywayTimeZoneCallback())
                .target(target)
                .load();
    }

    private static Connection connect(SharedTestContainers.Database database) throws SQLException {
        return DriverManager.getConnection(database.jdbcUrl(), database.username(), database.password());
    }

    private static String value(Connection connection, String sql) throws SQLException {
        try (var statement = connection.createStatement(); var rows = statement.executeQuery(sql)) {
            assertThat(rows.next()).isTrue();
            return rows.getString(1);
        }
    }

    private static void assertRecent(Connection connection, String table, String column) throws SQLException {
        assertThat(Long.parseLong(value(connection,
                "SELECT ABS(TIMESTAMPDIFF(SECOND, " + column + ", NOW())) FROM " + table)))
                .isLessThan(30);
    }
}
