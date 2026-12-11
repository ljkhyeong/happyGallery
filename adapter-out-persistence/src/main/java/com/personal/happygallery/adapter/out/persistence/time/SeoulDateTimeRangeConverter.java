package com.personal.happygallery.adapter.out.persistence.time;

import java.time.LocalDate;
import java.time.LocalDateTime;

/**
 * 서울 날짜를 DB 열의 저장 기준에 맞는 {@link LocalDateTime} 반개구간으로 변환한다.
 *
 * <p>DB 생성 시각과 업무 시각 모두 서울 기준이다. {@code [start, end)} 범위로 조회해
 * 날짜 함수로 컬럼을 감싸지 않고 인덱스를 사용한다.
 */
public final class SeoulDateTimeRangeConverter {

    private SeoulDateTimeRangeConverter() {}

    public static LocalDateTime toLocalStart(LocalDate seoulDate) {
        return seoulDate.atStartOfDay();
    }

    public static LocalDateTime toLocalExclusiveEnd(LocalDate seoulDate) {
        return seoulDate.plusDays(1).atStartOfDay();
    }
}
