import { expect, test } from "@playwright/test";
import { clearSsrUpstreamFixtures, homeSsrFixtures, replaceSsrUpstreamFixtures, ssrApiFixture } from "./ssr-upstream-fixture";

import { productDetailFixture } from "./mock-support";

const origin = "https://happy-gallery.com";
const product = productDetailFixture({ name: "SEO 검사 상품", description: "검색 결과에 전달할 상품 설명" });

test.beforeEach(async () => {
  await replaceSsrUpstreamFixtures(
    ...homeSsrFixtures({ workshop: { name: "해피갤러리" }, products: [product] }),
    ssrApiFixture("/products/42", product),
    { ...ssrApiFixture("/products/999999", { code: "NOT_FOUND" }), status: 404 },
  );
});
test.afterEach(clearSsrUpstreamFixtures);

test("@seo 상품 상세의 첫 HTML에 본문·메타·canonical·JSON-LD가 있다", async ({ request }) => {
  const response = await request.get("/products/42");
  expect(response.status()).toBe(200);
  const html = await response.text();
  expect(html).toContain(product.name);
  expect(html).toMatch(/<title>[^<]*SEO 검사 상품/);
  expect(html).toMatch(/<meta name="description" content="[^"]+"/);
  expect(html).toContain(`<link rel="canonical" href="${origin}/products/42"`);
  expect(html).toContain('application/ld+json');
  expect(html).toContain('"@type":"Product"');
  expect(html).not.toMatch(/name="robots" content="[^"]*noindex/);
});

test("@seo robots와 sitemap은 대표 origin과 공개 경로만 제공한다", async ({ request }) => {
  const robots = await request.get("/robots.txt");
  expect(robots.status()).toBe(200);
  expect(await robots.text()).toContain(`Sitemap: ${origin}/sitemap.xml`);
  const sitemap = await request.get("/sitemap.xml");
  expect(sitemap.status()).toBe(200);
  expect(sitemap.headers()["content-type"]).toContain("application/xml");
  const xml = await sitemap.text();
  expect(xml).toContain(`<loc>${origin}/products/42</loc>`);
  expect(xml).not.toMatch(/localhost|127\.0\.0\.1|\/admin|\/my(?:<|\/)/);
});

test("@seo 검색 조건은 목록 canonical로 통합한다", async ({ request }) => {
  // 조건별 API 응답은 이 검사의 관심사가 아니므로 빈 공개 응답을 고정한다.
  await replaceSsrUpstreamFixtures(ssrApiFixture("/products?keyword=컵", []), ssrApiFixture("/products/categories", []));
  const response = await request.get("/products?keyword=컵");
  expect(response.status()).toBe(200);
  expect(await response.text()).toContain(`<link rel="canonical" href="${origin}/products"`);
});

test("@seo 잘못된 상세와 없는 경로는 404·noindex이고 개인 화면은 noindex다", async ({ request }) => {
  for (const path of ["/products/invalid", "/products/999999", "/__seo_missing__"]) {
    const response = await request.get(path);
    expect(response.status(), path).toBe(404);
    expect(await response.text(), path).toMatch(/name="robots" content="[^"]*noindex/);
  }
  for (const path of ["/my", "/admin", "/signup"]) {
    const response = await request.get(path);
    expect(await response.text(), path).toMatch(/name="robots" content="[^"]*noindex/);
  }
});

test("@seo 공개 API 장애는 정상 빈 페이지로 바뀌지 않고 noindex를 반환한다", async ({ request }) => {
  await replaceSsrUpstreamFixtures({ ...ssrApiFixture("/products/42", { code: "UNAVAILABLE" }), status: 503 });
  const response = await request.get("/products/42");
  expect(response.status()).toBeGreaterThanOrEqual(500);
  expect(await response.text()).toMatch(/name="robots" content="[^"]*noindex/);
});
