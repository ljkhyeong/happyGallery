import { expect, test } from "@playwright/test";
import type { AdminOrderPageResponse } from "../../src/generated/api/adminOrder";
import { adminCard, loginAdmin, openAdminView } from "./support";

test("관리자 주문 1,000건 누적 렌더링의 긴 작업을 측정한다", async ({ page, browserName }, info) => {
  test.skip(process.env.MEASURE_ADMIN_ORDERS !== "1" || browserName !== "chromium", "수동 성능 측정");
  test.setTimeout(180_000);
  await loginAdmin(page);
  await page.route(/\/api\/v1\/admin\/orders(\?.*)?$/, async (route) => {
    const params = new URL(route.request().url()).searchParams;
    const start = Number(params.get("cursor") ?? 0);
    const size = Math.min(Number(params.get("size") ?? 20), 1000 - start);
    const hasMore = start + size < 1000;
    const json: AdminOrderPageResponse = {
      hasMore, nextCursor: hasMore ? String(start + size) : null,
      content: Array.from({ length: size }, (_, i) => ({
        orderId: start + i + 1, orderNumber: `TEST-${start + i + 1}`, status: "COMPLETED",
        approvalDeadlineAt: null, createdAt: "2026-01-01T09:00:00", fulfillmentType: "SHIPPING",
        paidAt: null, shippingFee: 0, totalAmount: 10000,
        items: [{
          productId: 1, productName: "시험 상품", productType: "READY_STOCK", qty: 1,
          unitPrice: 10000, basePrice: 10000, options: [], productVariantId: null,
          variantPriceAdjustment: 0, textOptionPriceAdjustment: 0, careInstructions: null,
          productionLeadDays: null, specification: null,
        }],
      })),
    };
    await route.fulfill({ json });
  });
  await openAdminView(page, "주문");
  const card = adminCard(page, "주문 목록");
  const rows = card.locator("tbody tr");
  await expect(rows).toHaveCount(20);
  const finish = await page.evaluateHandle(() => {
    if (!PerformanceObserver.supportedEntryTypes.includes("longtask")) throw Error("Long Task 미지원");
    const durations: number[] = [];
    const observer = new PerformanceObserver(list => durations.push(...list.getEntries().map(e => e.duration)));
    observer.observe({ type: "longtask" });
    return () => {
      durations.push(...observer.takeRecords().map(e => e.duration));
      observer.disconnect();
      return { count: durations.length, maxMs: Math.max(0, ...durations), durations };
    };
  });
  for (let count = 40; count <= 1000; count += 20) {
    await card.getByRole("button", { name: "더보기", exact: true }).click();
    await expect(rows).toHaveCount(count);
  }
  await info.attach("admin-order-long-tasks.json", {
    body: JSON.stringify(await finish.evaluate(read => read())), contentType: "application/json",
  });
});
