package com.personal.happygallery.bootstrap.logging;

import io.sentry.SentryLogEvent;
import io.sentry.SentryLogEventAttributeValue;
import io.sentry.SentryOptions;
import java.util.HashMap;
import java.util.Map;
import java.util.Set;
import org.springframework.stereotype.Component;

/** 콘솔 encoder를 거치지 않는 Sentry Logs에도 마스킹을 적용하고 원본 메시지 인자를 제거한다. */
@Component
public class SentryLogSanitizer implements SentryOptions.Logs.BeforeSendLogCallback {

    private static final Set<String> SAFE_ATTRIBUTES = Set.of(
            "requestId", "logger.name", "thread.name", "thread.id",
            "sentry.environment", "sentry.release", "sentry.sdk.name", "sentry.sdk.version",
            "sentry.origin", "server.address");

    @Override
    public SentryLogEvent execute(SentryLogEvent event) {
        event.setBody(SensitiveLogMasker.mask(event.getBody()));
        Map<String, SentryLogEventAttributeValue> attributes = new HashMap<>();
        event.getAttributes().forEach((key, attribute) -> {
            String attributeName = "mdc.requestId".equals(key) ? "requestId" : key;
            if (SAFE_ATTRIBUTES.contains(attributeName)) {
                Object value = attribute.getValue();
                attributes.put(attributeName, value instanceof String text
                        ? new SentryLogEventAttributeValue(attribute.getType(), SensitiveLogMasker.mask(text)) : attribute);
            }
        });
        event.setAttributes(attributes);
        return event;
    }
}
