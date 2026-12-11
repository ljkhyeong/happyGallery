package com.personal.happygallery.application.common.port.out;

import java.util.ArrayList;
import java.util.List;
import java.util.Optional;

/** DB 작업을 선점하기 전에 외부 호출의 대기 공간을 예약한다. 예약은 같은 스레드에서 사용·반납한다. */
public interface DispatchAdmission {

    Optional<Permit> tryAcquire();

    interface Permit extends AutoCloseable {
        @Override
        void close();
    }

    static DispatchAdmission unlimited() {
        return () -> Optional.of(() -> {});
    }

    /** fallback에 필요한 모든 채널을 예약하고, 하나라도 포화면 앞서 확보한 예약도 반환한다. */
    static DispatchAdmission allOf(List<DispatchAdmission> admissions) {
        List<DispatchAdmission> sources = List.copyOf(admissions);
        return () -> {
            List<Permit> acquired = new ArrayList<>();
            boolean complete = false;
            try {
                for (DispatchAdmission admission : sources) {
                    Optional<Permit> permit = admission.tryAcquire();
                    if (permit.isEmpty()) {
                        return Optional.empty();
                    }
                    acquired.add(permit.get());
                }
                complete = true;
                return Optional.of(() -> acquired.reversed().forEach(Permit::close));
            } finally {
                if (!complete) {
                    acquired.reversed().forEach(Permit::close);
                }
            }
        };
    }
}
