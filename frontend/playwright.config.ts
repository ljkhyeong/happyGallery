import { defineConfig } from "@playwright/test";

const frontendPort = Number(process.env.PLAYWRIGHT_FRONTEND_PORT ?? 3000);
const baseURL = process.env.PLAYWRIGHT_BASE_URL ?? `http://127.0.0.1:${frontendPort}`;
const frontendHealthUrl = new URL("/healthz", baseURL).toString();
const mfaFrontendPort = Number(
  process.env.PLAYWRIGHT_MFA_FRONTEND_PORT ?? frontendPort + 2,
);
const mfaBaseURL = process.env.PLAYWRIGHT_MFA_BASE_URL
  ?? `http://127.0.0.1:${mfaFrontendPort}`;
const mfaFrontendHealthUrl = new URL("/healthz", mfaBaseURL).toString();
const skipMfaWebServer = process.env.PLAYWRIGHT_SKIP_MFA_WEB_SERVER === "1";
const ssrUpstreamPort = Number(
  process.env.PLAYWRIGHT_SSR_UPSTREAM_PORT ?? frontendPort + 1,
);
const ssrUpstreamOrigin = process.env.PLAYWRIGHT_SSR_UPSTREAM_ORIGIN
  ?? `http://127.0.0.1:${ssrUpstreamPort}`;
const backendOrigin = new URL(
  process.env.PLAYWRIGHT_BACKEND_URL ?? "http://127.0.0.1:8080/api/v1",
).origin;

const ssrUpstreamServer = {
  command: "node tests/e2e/ssr-upstream.mjs",
  env: {
    ...process.env,
    PLAYWRIGHT_SSR_UPSTREAM_PORT: String(ssrUpstreamPort),
    PLAYWRIGHT_BACKEND_ORIGIN: backendOrigin,
  },
  url: `${ssrUpstreamOrigin}/__e2e/health`,
  reuseExistingServer: !process.env.CI,
  stdout: "ignore" as const,
  stderr: "pipe" as const,
  timeout: 120_000,
};

const sharedWebServer = {
  command: `npm run dev -- --host 127.0.0.1 --port ${frontendPort}`,
  env: {
    ...process.env,
    PLAYWRIGHT_VITE_CACHE: `node_modules/.vite-playwright-${frontendPort}`,
    INTERNAL_API_ORIGIN: ssrUpstreamOrigin,
    VITE_API_TARGET: ssrUpstreamOrigin,
    VITE_TOSS_CLIENT_KEY: process.env.VITE_TOSS_CLIENT_KEY ?? "test_ck_e2e",
  },
  url: frontendHealthUrl,
  reuseExistingServer: !process.env.CI,
  stdout: "ignore" as const,
  stderr: "pipe" as const,
  timeout: 120_000,
};

const mfaWebServer = {
  command: `npm run dev -- --host 127.0.0.1 --port ${mfaFrontendPort}`,
  env: {
    ...process.env,
    PLAYWRIGHT_VITE_CACHE: `node_modules/.vite-playwright-${mfaFrontendPort}`,
    INTERNAL_API_ORIGIN: ssrUpstreamOrigin,
    VITE_API_TARGET: ssrUpstreamOrigin,
    VITE_TOSS_CLIENT_KEY: process.env.VITE_TOSS_CLIENT_KEY ?? "test_ck_e2e",
    VITE_REQUIRE_ADMIN_MFA_ENROLLMENT: "true",
  },
  url: mfaFrontendHealthUrl,
  reuseExistingServer: false,
  stdout: "ignore" as const,
  stderr: "pipe" as const,
  timeout: 120_000,
};

export default defineConfig({
  testDir: "./tests/e2e",
  testMatch: /.*\.spec\.ts/,
  timeout: 120_000,
  expect: {
    timeout: 10_000,
  },
  fullyParallel: false,
  workers: 1,
  retries: process.env.CI ? 1 : 0,
  reporter: process.env.CI ? [["html", { open: "never" }], ["list"]] : "list",
  projects: [
    {
      name: "app",
      testIgnore: /admin-auth-mfa\.spec\.ts/,
    },
    {
      name: "admin-mfa",
      testMatch: /admin-auth-mfa\.spec\.ts/,
      use: { baseURL: mfaBaseURL },
    },
  ],
  use: {
    baseURL,
    trace: "retain-on-failure",
    screenshot: "only-on-failure",
    video: "retain-on-failure",
  },
  webServer: process.env.PLAYWRIGHT_SKIP_WEB_SERVER === "1"
    ? undefined
    : skipMfaWebServer
      ? [ssrUpstreamServer, sharedWebServer]
      : [ssrUpstreamServer, sharedWebServer, mfaWebServer],
});
