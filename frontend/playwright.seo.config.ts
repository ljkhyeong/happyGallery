import { defineConfig } from "@playwright/test";

const port = Number(process.env.PLAYWRIGHT_FRONTEND_PORT ?? 3000);
const upstreamPort = Number(process.env.PLAYWRIGHT_SSR_UPSTREAM_PORT ?? port + 1);
const upstream = `http://127.0.0.1:${upstreamPort}`;

// 실제 production SSR 빌드를 검사한다. fixture API를 사용하므로 Java·DB·Chromium이 필요 없다.
export default defineConfig({
  testDir: "./tests/e2e",
  testMatch: /(?:ssr-root-document|seo-contract)\.spec\.ts/,
  workers: 1,
  fullyParallel: false,
  retries: 0,
  timeout: 30_000,
  reporter: process.env.CI ? [["html", { outputFolder: "seo-report", open: "never" }], ["list"]] : "list",
  use: { baseURL: `http://127.0.0.1:${port}` },
  webServer: [
    { command: "node tests/e2e/ssr-upstream.mjs", env: { PLAYWRIGHT_SSR_UPSTREAM_PORT: String(upstreamPort) },
      url: `${upstream}/__e2e/health`, reuseExistingServer: false },
    { command: "npm run start", env: { PORT: String(port), INTERNAL_API_ORIGIN: upstream },
      url: `http://127.0.0.1:${port}/healthz`, reuseExistingServer: false, timeout: 120_000 },
  ],
});
