package com.personal.happygallery.adapter.in.web.monitoring;

import com.personal.happygallery.adapter.in.web.GlobalExceptionHandler;
import com.personal.happygallery.bootstrap.logging.SentryLogSanitizer;
import io.sentry.Breadcrumb;
import io.sentry.Hint;
import io.sentry.ISpan;
import io.sentry.ITransportFactory;
import io.sentry.Sentry;
import io.sentry.SentryEnvelope;
import io.sentry.SentryItemType;
import io.sentry.SentryOptions;
import io.sentry.SentryAttribute;
import io.sentry.SentryAttributes;
import io.sentry.SentryLogLevel;
import io.sentry.logger.SentryLogParameters;
import io.sentry.spring.boot4.SentryAutoConfiguration;
import io.sentry.transport.ITransport;
import io.sentry.transport.RateLimiter;
import io.sentry.util.UrlUtils;
import jakarta.servlet.Filter;
import jakarta.servlet.http.Cookie;
import java.io.ByteArrayOutputStream;
import java.nio.charset.StandardCharsets;
import java.util.Comparator;
import java.util.List;
import java.util.Map;
import java.util.concurrent.CopyOnWriteArrayList;
import java.util.concurrent.atomic.AtomicReference;
import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;
import org.springframework.boot.autoconfigure.AutoConfigurations;
import org.springframework.boot.test.context.runner.WebApplicationContextRunner;
import org.springframework.boot.web.servlet.AbstractFilterRegistrationBean;
import org.springframework.context.ApplicationContext;
import org.springframework.boot.logging.LoggingInitializationContext;
import org.springframework.boot.logging.LoggingSystem;
import org.springframework.core.env.MapPropertySource;
import org.springframework.core.env.StandardEnvironment;
import org.slf4j.LoggerFactory;
import org.slf4j.MDC;
import org.springframework.test.web.servlet.MockMvc;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.RestController;

import static org.assertj.core.api.SoftAssertions.assertSoftly;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.get;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;
import static org.springframework.test.web.servlet.setup.MockMvcBuilders.standaloneSetup;

class SentryEventSanitizerTest {

    private static final String ACCESS_TOKEN = "guest-access-token-raw";
    private static final String PAYMENT_STATUS_TOKEN = "payment-status-token-raw";
    private static final String BOT_TOKEN = "turnstile-bot-token-raw";
    private static final String BEARER_TOKEN = "admin-bearer-token-raw";
    private static final String SESSION_ID = "member-session-raw";
    private static final String SEARCH_KEYWORD = "01055551234";
    private static final String PAYMENT_KEY = "toss-payment-key-raw";
    private static final String SERVICE_KEY = "korea-post-service-key-raw";
    private static final String USER_AGENT = "happygallery-sentry-test";
    private static final String EXTERNAL_URL = "https://external.example/track";

    private final List<SentryEnvelope> envelopes = new CopyOnWriteArrayList<>();
    private final AtomicReference<SentryOptions> sentryOptions = new AtomicReference<>();
    private final WebApplicationContextRunner contextRunner = new WebApplicationContextRunner()
            .withConfiguration(AutoConfigurations.of(SentryAutoConfiguration.class))
            .withBean(SentryEventSanitizer.class)
            .withBean(SentryLogSanitizer.class)
            .withBean(ITransportFactory.class, () -> (options, requestDetails) -> {
                sentryOptions.set(options);
                return new CapturingTransport(envelopes);
            })
            .withPropertyValues(
                    "sentry.dsn=https://public@sentry.invalid/1",
                    "sentry.send-default-pii=false",
                    "sentry.logs.enabled=true",
                    "sentry.context-tags=requestId",
                    "sentry.traces-sample-rate=1.0");

    @AfterEach
    void closeSentry() {
        Sentry.close();
        MDC.clear();
    }

    @DisplayName("검색용 로그는 메시지와 속성의 민감정보를 제거하고 RequestId를 유지한다")
    @Test
    void capturedLogs_excludeSensitiveArgumentsAndKeepRequestId() {
        contextRunner.run(context -> {
            Sentry.logger().log(SentryLogLevel.INFO,
                    SentryLogParameters.create(SentryAttributes.of(
                            SentryAttribute.stringAttribute("mdc.requestId", "req-log-1"),
                            SentryAttribute.stringAttribute("private.extra", PAYMENT_KEY))),
                    "연락처 %s Bearer admin-secret-token GET /api/orders?paymentKey=private-query",
                    SEARCH_KEYWORD);
            Sentry.flush(3000);

            String logs = serializedEnvelope(SentryItemType.Log);
            assertSoftly(softly -> {
                softly.assertThat(logs).contains("010-****-****", "Bearer ***", "req-log-1", "requestId");
                softly.assertThat(logs).doesNotContain(
                        SEARCH_KEYWORD, "admin-secret-token", "private-query", PAYMENT_KEY,
                        "sentry.message.parameter", "private.extra");
            });
        });
    }

    @DisplayName("운영 Logback에서 검색용 로그를 끄면 오류 이벤트만 수집한다")
    @Test
    void capturedLogsDisabled_keepsErrorEvents() {
        var logsDisabled = contextRunner.withPropertyValues("sentry.logs.enabled=false");
        withProductionLogback(() -> logsDisabled.run(context -> {
            LoggerFactory.getLogger("com.personal.happygallery.payment").warn("수집하지 않는 검색용 로그");
            Sentry.captureException(new IllegalStateException("테스트 오류"));
            Sentry.flush(3000);
            assertSoftly(softly -> {
                softly.assertThat(envelopes.stream().anyMatch(envelope -> hasItem(envelope, SentryItemType.Log)))
                        .isFalse();
                softly.assertThat(envelopes.stream().anyMatch(envelope -> hasItem(envelope, SentryItemType.Event)))
                        .isTrue();
            });
        }));
    }

    @DisplayName("운영 Logback은 지정 수준 이상의 애플리케이션 로그만 보내고 오류 이슈를 중복 생성하지 않는다")
    @Test
    void productionLogback_respectsThresholdAndKeepsTrace() {
        withProductionLogback(() -> contextRunner.run(context -> {
            var transaction = Sentry.startTransaction("POST /api/orders", "http.server");
            Sentry.configureScope(scope -> scope.setTransaction(transaction));
            String traceId = transaction.getSpanContext().getTraceId().toString();
            try (var ignored = MDC.putCloseable("requestId", "req-logback-1")) {
                var logger = LoggerFactory.getLogger("com.personal.happygallery.payment");
                logger.info("excluded-info");
                logger.warn("연락처 {}", SEARCH_KEYWORD);
                logger.error("처리 실패 X-Bot-Token={}", BOT_TOKEN);
                LoggerFactory.getLogger("org.hibernate.SQL").warn("excluded-framework");
            }
            transaction.finish();
            Sentry.flush(3000);
            String logs = serializedEnvelope(SentryItemType.Log);
            assertSoftly(softly -> {
                softly.assertThat(logs).contains("010-****-****", "X-Bot-Token=***", "req-logback-1", traceId);
                softly.assertThat(logs).doesNotContain(SEARCH_KEYWORD, BOT_TOKEN, "excluded-info", "excluded-framework");
                softly.assertThat(envelopes.stream().anyMatch(envelope -> hasItem(envelope, SentryItemType.Event)))
                        .isFalse();
            });
        }));
    }

    private void withProductionLogback(Runnable test) {
        LoggingSystem logging = LoggingSystem.get(getClass().getClassLoader());
        StandardEnvironment environment = new StandardEnvironment();
        environment.setActiveProfiles("prod");
        environment.getPropertySources().addFirst(new MapPropertySource("sentry-log-test",
                Map.of("sentry.logging.minimum-level", "WARN")));
        // 앞선 테스트의 초기화 표식 때문에 WARN 설정을 건너뛰지 않도록 정리한다.
        logging.cleanUp();
        logging.beforeInitialize();
        try {
            logging.initialize(new LoggingInitializationContext(environment), "classpath:logback-spring.xml", null);
            test.run();
        } finally {
            logging.cleanUp();
        }
    }

    @DisplayName("서버 오류 이벤트와 트랜잭션은 비회원 token 헤더와 요청·Referer·외부 호출 query를 전송하지 않는다")
    @Test
    void capturedEvents_excludeSensitiveRequestData() {
        contextRunner.run(context -> {
            MockMvc mockMvc = standaloneSetup(new FailingOrderController())
                    .setControllerAdvice(new GlobalExceptionHandler())
                    .addFilters(sentryFilters(context))
                    .build();

            mockMvc.perform(get("/api/v1/orders/{id}", 1)
                            .queryParam("keyword", SEARCH_KEYWORD)
                            .header("X-Access-Token", ACCESS_TOKEN)
                            .header("X-Payment-Status-Token", PAYMENT_STATUS_TOKEN)
                            .header("X-Bot-Token", BOT_TOKEN)
                            .header("Authorization", "Bearer " + BEARER_TOKEN)
                            .header("Referer", "https://shop.example/payments/success?paymentKey=" + PAYMENT_KEY)
                            .header("User-Agent", USER_AGENT)
                            .cookie(new Cookie("HG_SESSION", SESSION_ID)))
                    .andExpect(status().isInternalServerError());

            String event = serializedEnvelope(SentryItemType.Event);
            String transaction = serializedEnvelope(SentryItemType.Transaction);
            assertSoftly(softly -> {
                for (String payload : List.of(event, transaction)) {
                    softly.assertThat(payload)
                            .contains(USER_AGENT)
                            .doesNotContain(ACCESS_TOKEN, PAYMENT_STATUS_TOKEN, BOT_TOKEN, BEARER_TOKEN,
                                    SESSION_ID, SEARCH_KEYWORD, PAYMENT_KEY, SERVICE_KEY);
                }
                softly.assertThat(event)
                        .contains("http://localhost/api/v1/orders/1")
                        .contains("https://shop.example/payments/success")
                        .contains(EXTERNAL_URL);
                softly.assertThat(transaction).contains("http.client");
            });
        });
    }

    private static Filter[] sentryFilters(ApplicationContext context) {
        return context.getBeansOfType(AbstractFilterRegistrationBean.class).values().stream()
                .sorted(Comparator.comparingInt(AbstractFilterRegistrationBean::getOrder))
                .map(AbstractFilterRegistrationBean::getFilter)
                .toArray(Filter[]::new);
    }

    private String serializedEnvelope(SentryItemType type) throws Exception {
        SentryEnvelope envelope = envelopes.stream()
                .filter(candidate -> hasItem(candidate, type))
                .findFirst()
                .orElseThrow(() -> new AssertionError(type + " envelope가 전송되지 않았습니다."));
        ByteArrayOutputStream output = new ByteArrayOutputStream();
        sentryOptions.get().getSerializer().serialize(envelope, output);
        return output.toString(StandardCharsets.UTF_8);
    }

    private static boolean hasItem(SentryEnvelope envelope, SentryItemType type) {
        for (var item : envelope.getItems()) {
            if (item.getHeader().getType() == type) {
                return true;
            }
        }
        return false;
    }

    @RestController
    static class FailingOrderController {

        /** 외부 API 호출 계측(SentrySpanClientHttpRequestInterceptor)과 같은 방식으로 query를 남긴 뒤 실패한다. */
        @GetMapping("/api/v1/orders/{id}")
        String order(@PathVariable Long id) {
            String externalUrl = EXTERNAL_URL + "?serviceKey=" + SERVICE_KEY;
            Sentry.addBreadcrumb(Breadcrumb.http(externalUrl, "GET"));
            ISpan span = Sentry.getSpan().startChild("http.client", "GET " + EXTERNAL_URL);
            UrlUtils.parse(externalUrl).applyToSpan(span);
            span.finish();
            throw new IllegalStateException("주문 조회 실패");
        }
    }

    private record CapturingTransport(List<SentryEnvelope> envelopes) implements ITransport {

        @Override
        public void send(SentryEnvelope envelope, Hint hint) {
            envelopes.add(envelope);
        }

        @Override
        public void flush(long timeoutMillis) {
        }

        @Override
        public RateLimiter getRateLimiter() {
            return null;
        }

        @Override
        public void close(boolean isRestarting) {
        }

        @Override
        public void close() {
        }
    }
}
