package com.personal.happygallery.adapter.out.persistence.dashboard.adapter;

import com.personal.happygallery.adapter.out.persistence.dashboard.mapper.SalesStatsMapper;
import com.personal.happygallery.domain.time.Clocks;
import java.time.Clock;
import java.time.LocalDate;
import java.time.LocalDateTime;
import java.time.ZonedDateTime;
import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Tag;
import org.junit.jupiter.api.Test;
import org.mockito.ArgumentCaptor;

import static org.assertj.core.api.Assertions.assertThat;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.verify;

@Tag("policy")
class MyBatisSalesStatsAdapterPolicyTest {

    @Test
    @DisplayName("개요 조회는 업무 시각과 DB 생성 시각에 같은 서울 날짜 경계를 사용한다")
    void findOverviewUsesInjectedClockForTodayRange() {
        SalesStatsMapper mapper = mock(SalesStatsMapper.class);
        Clock fixedClock = Clock.fixed(
                ZonedDateTime.of(2026, 3, 5, 10, 0, 0, 0, Clocks.SEOUL).toInstant(),
                Clocks.SEOUL);
        MyBatisSalesStatsAdapter adapter = new MyBatisSalesStatsAdapter(fixedClock, mapper);

        adapter.findOverview(LocalDate.of(2026, 3, 1), LocalDate.of(2026, 3, 31));

        ArgumentCaptor<LocalDateTime> rangeCaptor = ArgumentCaptor.forClass(LocalDateTime.class);
        verify(mapper).findOverview(
                rangeCaptor.capture(), rangeCaptor.capture(),
                rangeCaptor.capture(), rangeCaptor.capture());
        assertThat(rangeCaptor.getAllValues()).containsExactly(
                LocalDateTime.of(2026, 3, 5, 0, 0),
                LocalDateTime.of(2026, 3, 6, 0, 0),
                LocalDateTime.of(2026, 3, 1, 0, 0),
                LocalDateTime.of(2026, 4, 1, 0, 0));
    }
}
