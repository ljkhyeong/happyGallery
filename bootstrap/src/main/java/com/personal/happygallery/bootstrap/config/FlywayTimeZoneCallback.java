package com.personal.happygallery.bootstrap.config;

import java.sql.SQLException;
import org.flywaydb.core.api.FlywayException;
import org.flywaydb.core.api.MigrationVersion;
import org.flywaydb.core.api.callback.Callback;
import org.flywaydb.core.api.callback.Context;
import org.flywaydb.core.api.callback.Event;
import org.springframework.stereotype.Component;

/** 변경할 수 없는 V1의 UTC 초기값을 보존하고, 이후 migration은 서울 시각으로 실행한다. */
@Component
public final class FlywayTimeZoneCallback implements Callback {

    @Override
    public boolean supports(Event event, Context context) {
        return event == Event.BEFORE_EACH_MIGRATE || event == Event.AFTER_MIGRATE;
    }

    @Override
    public boolean canHandleInTransaction(Event event, Context context) {
        return true;
    }

    @Override
    public void handle(Event event, Context context) {
        boolean legacyBaseline = event == Event.BEFORE_EACH_MIGRATE
                && MigrationVersion.fromVersion("1").equals(context.getMigrationInfo().getVersion());
        String timeZone = legacyBaseline ? "+00:00" : "+09:00";
        try (var statement = context.getConnection().createStatement()) {
            statement.execute("SET SESSION time_zone = '" + timeZone + "'");
        } catch (SQLException exception) {
            throw new FlywayException("마이그레이션 DB 시간대를 설정하지 못했습니다.", exception);
        }
    }

    @Override
    public String getCallbackName() {
        return "database-time-zone";
    }
}
