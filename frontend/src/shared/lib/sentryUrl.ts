import type { Event } from "@sentry/react";

type SerializedSpan = NonNullable<Event["spans"]>[number];

export function sanitizeTelemetryUrl(url: string, origin: string): string {
  try {
    const parsed = new URL(url, origin);
    parsed.search = "";
    parsed.hash = "";
    return parsed.toString();
  } catch {
    return url.replace(/[?#].*$/, "");
  }
}

export function sanitizeTelemetryPath(url: string, origin: string): string {
  try {
    return new URL(url, origin).pathname;
  } catch {
    return url.replace(/[?#].*$/, "");
  }
}

const SENSITIVE_HEADERS = new Set([
  "authorization",
  "cookie",
  "x-access-token",
  "x-payment-status-token",
  "x-xsrf-token",
  "x-bot-token",
]);
const REFERRER_HEADERS = new Set(["referer", "referrer"]);

export function sanitizeTelemetryHeaders(
  headers: Record<string, string>,
  origin: string,
): Record<string, string> {
  return Object.fromEntries(
    Object.entries(headers).flatMap(([name, value]) => {
      const normalizedName = name.toLowerCase();
      if (SENSITIVE_HEADERS.has(normalizedName)) {
        return [];
      }
      if (REFERRER_HEADERS.has(normalizedName)) {
        return [[name, sanitizeTelemetryUrl(value, origin)]];
      }
      return [[name, value]];
    }),
  );
}
/** 계측된 HTTP·리소스 span의 설명과 URL 속성에서도 결제 키·검색어를 제거한다. */
export function sanitizeTelemetrySpan(span: SerializedSpan): SerializedSpan {
  if (span.description) span.description = withoutTelemetryQuery(span.description);
  span.data = sanitizeTelemetrySpanData(span.data);
  return span;
}

export function sanitizeStreamedSpan<T extends { name: string; attributes: Record<string, unknown> }>(span: T): T {
  span.name = withoutTelemetryQuery(span.name);
  span.attributes = sanitizeTelemetrySpanData(span.attributes);
  return span;
}

function sanitizeTelemetrySpanData<T>(data: Record<string, T>) {
  return Object.fromEntries(
    Object.entries(data).flatMap<[string, T | string]>(([key, value]) => {
      if (/^(?:http|url)\.(?:query|fragment)$/.test(key)
        || key.startsWith("http.request.header.")
        || key.startsWith("http.request.body")
        || key === "http.request.cookies") {
        return [];
      }
      return [[key, typeof value === "string" ? withoutTelemetryQuery(value) : value]];
    }),
  );
}

function withoutTelemetryQuery(text: string): string {
  return text.replace(/((?:https?:\/\/|\/)[^\s?#"'<>]*)[?#][^\s"'<>]*/g, "$1");
}

export function sanitizeTelemetryEvent<T extends Event>(event: T, origin: string): T {
  const request = event.request;
  if (request?.url) request.url = sanitizeTelemetryUrl(request.url, origin);
  if (request?.headers) request.headers = sanitizeTelemetryHeaders(request.headers, origin);
  if (request) {
    delete request.query_string;
    delete request.cookies;
    delete request.data;
  }
  if (event.transaction) event.transaction = withoutTelemetryQuery(event.transaction);
  const trace = event.contexts?.trace;
  if (trace?.data) {
    trace.data = sanitizeTelemetrySpanData(trace.data);
  }
  event.spans?.forEach(sanitizeTelemetrySpan);
  return event;
}

/** 같은 origin의 API에만 추적 헤더를 전달한다. SDK·결제사·소셜 제공자는 제외한다. */
export function telemetryTraceTargets(origin: string): RegExp[] {
  const escapedOrigin = origin.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
  return [/^\/api(?:\/|\?|$)/, new RegExp(`^${escapedOrigin}/api(?:/|\\?|$)`)];
}

export function telemetrySampleRate(value: string | undefined): number {
  if (!value?.trim()) return 0.1;
  const rate = Number(value);
  return Number.isFinite(rate) && rate >= 0 && rate <= 1 ? rate : 0.1;
}
