import { expect, test } from "@playwright/test";
import { TERMS_POLICY_VERSION, PRIVACY_POLICY_VERSION } from "../../src/features/policy-consent/policyVersions";
import { fulfillJson } from "./mock-support";
import { clearSsrUpstreamFixtures, homeSsrFixtures, replaceSsrUpstreamFixtures } from "./ssr-upstream-fixture";

test.afterEach(async () => { await clearSsrUpstreamFixtures(); });

for (const action of ["로그인", "회원가입"] as const) {
  for (const cached of [false, true]) {
    test(`@smoke @identity ${action} 소셜 인증에서 ${cached ? "캐시 복원" : "뒤로가기"} 후 모든 버튼으로 재시도한다`, async ({ page }) => {
      await replaceSsrUpstreamFixtures(...homeSsrFixtures({ workshop: { name: "해피갤러리" } }));
      const returnTo = "/bookings/new?classId=42";
      const path = `${action === "로그인" ? "/login" : "/signup"}?${new URLSearchParams({ redirect: returnTo })}`;
      const authorizations: string[] = [];
      await page.route("**/api/v1/**", async (route) => {
        const { pathname } = new URL(route.request().url());
        if (pathname.startsWith("/api/v1/auth/social/authorization/")) {
          authorizations.push(pathname.split("/").at(-1)!);
          // 204로 문서를 유지해 캐시 복원 직전의 React 상태를 결정적으로 재현한다.
          if (cached) return route.fulfill({ status: 204 });
          return route.fulfill({
            status: 302,
            headers: { location: "https://social-consent.example.test/authorize" },
          });
        }
        if (pathname === "/api/v1/me") return fulfillJson(route, { code: "UNAUTHORIZED" }, 401);
        if (pathname === "/api/v1/workshop") return fulfillJson(route, { name: "해피갤러리" });
        if (pathname === "/api/v1/policies/current") return fulfillJson(route, {
          terms: { version: TERMS_POLICY_VERSION, documentPath: `/terms/${TERMS_POLICY_VERSION}` },
          privacy: { version: PRIVACY_POLICY_VERSION, documentPath: `/privacy/${PRIVACY_POLICY_VERSION}` },
        });
        throw new Error(`예상하지 못한 API 요청: ${route.request().method()} ${pathname}`);
      });
      await page.route("https://social-consent.example.test/**", (route) => route.fulfill({
        contentType: "text/html",
        body: "<!doctype html><html lang='ko'><title>소셜 인증</title><h1>제공자 동의 화면</h1></html>",
      }));

      await page.goto(path);
      await page.getByRole("button", { name: `네이버로 ${action}`, exact: true }).click();
      if (cached) {
        await expect.poll(() => authorizations.length).toBe(1);
        for (const name of ["네이버 연결 중...", `Google로 ${action}`, `카카오로 ${action}`]) {
          await expect(page.getByRole("button", { name, exact: true })).toBeDisabled();
        }
        await page.evaluate(() => {
          window.dispatchEvent(new PageTransitionEvent("pageshow", { persisted: true }));
        });
      } else {
        await expect(page.getByRole("heading", { name: "제공자 동의 화면" })).toBeVisible();
        await page.goBack();
      }

      await expect(page).toHaveURL(new URL(path, page.url()).toString());
      for (const provider of ["Google", "네이버", "카카오"]) {
        await expect(page.getByRole("button", { name: `${provider}로 ${action}`, exact: true })).toBeEnabled();
      }
      expect(await page.evaluate(() => sessionStorage.getItem("social_login_return_to"))).toBe(returnTo);
      await page.getByRole("button", { name: `Google로 ${action}`, exact: true }).click();
      await expect.poll(() => authorizations).toEqual(["naver", "google"]);
      if (!cached) await expect(page.getByRole("heading", { name: "제공자 동의 화면" })).toBeVisible();
    });
  }
}
