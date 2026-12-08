import * as Sentry from "@sentry/react";
import {
  sanitizeTelemetryEvent,
  sanitizeTelemetrySpan,
  sanitizeTelemetryUrl,
  telemetrySampleRate,
  telemetryTraceTargets,
} from "@/shared/lib/sentryUrl";

const dsn = import.meta.env.VITE_SENTRY_DSN?.trim();
const environment = import.meta.env.VITE_SENTRY_ENVIRONMENT?.trim() || import.meta.env.MODE;
const release = import.meta.env.VITE_SENTRY_RELEASE?.trim() || undefined;

export function initSentry() {
  if (!dsn) return;

  Sentry.init({
    dsn,
    environment,
    release,
    integrations: [Sentry.browserTracingIntegration()],
    tracePropagationTargets: telemetryTraceTargets(window.location.origin),
    tracesSampleRate: telemetrySampleRate(import.meta.env.VITE_SENTRY_TRACES_SAMPLE_RATE),
    sendDefaultPii: false,
    beforeSend(event) {
      return sanitizeTelemetryEvent(event, window.location.origin);
    },
    beforeSendTransaction(event) {
      return sanitizeTelemetryEvent(event, window.location.origin);
    },
    beforeSendSpan: sanitizeTelemetrySpan,
    beforeBreadcrumb(breadcrumb) {
      if (breadcrumb.data?.url && typeof breadcrumb.data.url === "string") {
        breadcrumb.data.url = sanitizeTelemetryUrl(
          breadcrumb.data.url,
          window.location.origin,
        );
      }
      if (breadcrumb.data?.from && typeof breadcrumb.data.from === "string") {
        breadcrumb.data.from = sanitizeTelemetryUrl(
          breadcrumb.data.from,
          window.location.origin,
        );
      }
      if (breadcrumb.data?.to && typeof breadcrumb.data.to === "string") {
        breadcrumb.data.to = sanitizeTelemetryUrl(
          breadcrumb.data.to,
          window.location.origin,
        );
      }
      return breadcrumb;
    },
  });
}
