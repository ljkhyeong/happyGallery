import assert from "node:assert/strict";
import test from "node:test";
import { QueryClient, QueryObserver } from "@tanstack/react-query";
import { watchPageRestore } from "../../src/shared/api/pageRestore.ts";
import { queryKeys } from "../../src/shared/api/queryKeys.ts";

test("뒤로 가기 복원은 활성 잔여석만 재조회하고 비활성 주문은 다음 조회 대상으로 남긴다", async (t) => {
  const target = new EventTarget();
  globalThis.window = target;
  t.after(() => { delete globalThis.window; });
  const client = new QueryClient();
  const slots = queryKeys.slotAvailability.upcoming.byClass(1, 14);
  const orders = queryKeys.member.orders.all;
  client.setQueryData(slots, 1);
  client.setQueryData(orders, []);
  client.setQueryData(queryKeys.workshop, {});
  let reads = 0;
  const observer = new QueryObserver(client, {
    queryKey: slots, staleTime: Infinity, queryFn: async () => { reads++; return 0; },
  });
  const unsubscribe = observer.subscribe(() => {});
  t.after(() => { unsubscribe(); client.clear(); });
  const stop = watchPageRestore(client);
  target.dispatchEvent(new Event("pageshow"));
  assert.equal(reads, 0);
  const restored = Object.assign(new Event("pageshow"), { persisted: true });
  target.dispatchEvent(restored);
  await new Promise((resolve) => setImmediate(resolve));
  assert.equal(client.getQueryData(slots), 0);
  assert.equal(client.getQueryState(orders).isInvalidated, true);
  assert.equal(client.getQueryState(queryKeys.workshop).isInvalidated, false);
  stop();
  target.dispatchEvent(restored);
  assert.equal(reads, 1);
});
