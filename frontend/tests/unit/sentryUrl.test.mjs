import assert from "node:assert/strict";
import test from "node:test";

import {
  sanitizeTelemetryHeaders,
  sanitizeTelemetryEvent,
  sanitizeTelemetryPath,
  sanitizeTelemetrySpan,
  sanitizeStreamedSpan,
  sanitizeTelemetryUrl,
  telemetrySampleRate,
  telemetryTraceTargets,
} from "../../src/shared/lib/sentryUrl.ts";

test("관리자 검색 URL의 개인정보 query와 fragment를 제거한다", () => {
  assert.equal(
    sanitizeTelemetryUrl(
      "/api/v1/admin/bookings/search?keyword=01096355608#result",
      "https://happygallery.example",
    ),
    "https://happygallery.example/api/v1/admin/bookings/search",
  );
});

test("추적 헤더는 같은 origin의 API에만 전달하고 외부 제공자·유사 경로는 제외한다", () => {
  const targets = telemetryTraceTargets("https://happy-gallery.com");
  const matches = (url) => targets.some((target) => target.test(url));
  for (const url of ["/api/v1/orders", "/api?test=1", "https://happy-gallery.com/api/v1/orders"]) {
    assert.equal(matches(url), true, url);
  }
  for (const url of [
    "https://api.tosspayments.com/api/v1/payments",
    "https://happy-gallery.com.evil.test/api/v1/orders",
    "https://happy-galleryXcom/api/v1/orders",
    "http://happy-gallery.com/api/v1/orders",
    "//other.test/api/v1/orders",
    "/api-other", "/products",
  ]) {
    assert.equal(matches(url), false, url);
  }
});

test("트랜잭션과 자식 span은 query·본문·인증 헤더를 제거하고 연결 식별자를 유지한다", () => {
  const event = {
    type: "transaction",
    transaction: "GET /payments/success?paymentKey=secret#done",
    request: {
      url: "https://happy-gallery.com/payments/success?paymentKey=secret",
      query_string: "paymentKey=secret", data: "private-body", cookies: "session-cookie",
      headers: { Authorization: "Bearer secret", Accept: "application/json" },
    },
    contexts: { trace: { trace_id: "trace-1", data: { "http.query": "keyword=private-search" } } },
    spans: [{
      start_timestamp: 1, trace_id: "trace-1", span_id: "span-1",
      description: "GET https://happy-gallery.com/api/v1/orders?keyword=private-search#result",
      data: {
        "url.full": "https://happy-gallery.com/api/v1/orders?keyword=private-search",
        "http.query": "keyword=private-search", "url.fragment": "private-fragment",
        "http.request.header.authorization": "Bearer private-header",
        "http.request.body": "private-body",
        "http.request.cookies": "session-cookie",
        "http.response.status_code": 200,
      },
    }],
  };
  sanitizeTelemetryEvent(event, "https://happy-gallery.com");
  const serialized = JSON.stringify(event);
  for (const secret of ["secret", "private-body", "session-cookie", "private-search", "private-fragment", "private-header"]) {
    assert.equal(serialized.includes(secret), false, secret);
  }
  assert.equal(event.transaction, "GET /payments/success");
  assert.equal(event.spans[0].description, "GET https://happy-gallery.com/api/v1/orders");
  assert.equal(event.spans[0].data["http.response.status_code"], 200);
  assert.equal(event.contexts.trace.trace_id, "trace-1");
  assert.equal(event.spans[0].span_id, "span-1");
});

test("개별 span 전송도 상대 URL의 결제 query와 fragment를 제거한다", () => {
  const span = sanitizeTelemetrySpan({
    data: { "http.url": "/api/v1/orders?paymentKey=private#done" },
    description: "GET /api/v1/orders?paymentKey=private#done",
  });
  assert.equal(span.description, "GET /api/v1/orders");
  assert.equal(span.data["http.url"], "/api/v1/orders");
});

test("추적 수집 비율은 0부터 1까지 허용하고 미설정·잘못된 값은 기본 10%로 처리한다", () => {
  for (const value of [undefined, "", " ", "invalid", "-1", "1.1", "Infinity"]) {
    assert.equal(telemetrySampleRate(value), 0.1);
  }
  for (const value of ["0", "0.25", "1"]) {
    assert.equal(telemetrySampleRate(value), Number(value));
  }
});

test("절대 URL도 경로만 보존한다", () => {
  assert.equal(
    sanitizeTelemetryUrl(
      "https://happygallery.example/payments/success?paymentKey=secret&orderId=42#done",
      "https://happygallery.example",
    ),
    "https://happygallery.example/payments/success",
  );
});

test("Sentry API 태그에는 query가 없는 상대 경로만 남긴다", () => {
  assert.equal(
    sanitizeTelemetryPath(
      "/admin/bookings/search?keyword=01096355608#result",
      "https://happygallery.example",
    ),
    "/admin/bookings/search",
  );
});

test("Referer는 경로만 남기고 인증 헤더는 제거한다", () => {
  assert.deepEqual(
    sanitizeTelemetryHeaders(
      {
        Referer:
          "https://happygallery.example/admin/orders?keyword=01096355608#result",
        Authorization: "Bearer secret",
        Cookie: "HG_SESSION=secret",
        "X-Access-Token": "guest-secret",
        "X-Payment-Status-Token": "payment-secret",
        "X-XSRF-TOKEN": "csrf-secret",
        "X-Bot-Token": "turnstile-secret",
        Accept: "application/json",
      },
      "https://happygallery.example",
    ),
    {
      Referer: "https://happygallery.example/admin/orders",
      Accept: "application/json",
    },
  );
});

test("Sentry 11 span 이름과 속성에서 결제 키와 요청 헤더를 제거한다", () => {
  const span = sanitizeStreamedSpan({
    name: "GET /orders?paymentKey=private",
    attributes: {
      "url.full": "/orders?paymentKey=private#done",
      "http.request.header.authorization": "secret",
      "url.query": "paymentKey=private",
      "http.response.status_code": 200,
    },
  });
  assert.equal(span.name, "GET /orders");
  assert.deepEqual(span.attributes, { "url.full": "/orders", "http.response.status_code": 200 });
});
